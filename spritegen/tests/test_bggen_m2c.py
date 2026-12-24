"""M2c tests: region order, blend bands, clouds, mountains, dither, pack, SD tiles.

Companion to `test_bggen_config.py`; same layout and fixtures.
"""

import copy
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

SPRITEGEN = Path(__file__).resolve().parents[1]
if str(SPRITEGEN) not in sys.path:
    sys.path.insert(0, str(SPRITEGEN))

from bggen.config import ConfigError, load_stage
from bggen.master import render_master, write_master


DEFAULT_PALETTE = ["#101820", "#405060", "#708090", "#a0b0c0", "#205020", "#60a060"]


def _stage(tmp_path, name, layers, palette=None, seed=4242):
    """Write a stage yaml under tmp_path/stages and load it back."""
    import yaml
    raw = {
        "name": name,
        "title": name,
        "seed": seed,
        "style": "painted, soft clean shapes, top-down aerial view, game background, no text",
        "negative": "text, ui, characters, photo, frame, border, noise",
        "palette": palette or DEFAULT_PALETTE,
        "layers": layers,
    }
    stage_dir = tmp_path / "stages"
    stage_dir.mkdir(parents=True, exist_ok=True)
    path = stage_dir / f"{name}.yaml"
    path.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    return path, load_stage(path)


def _scroll(width=96, height=300, regions=None, **extra):
    layer = {
        "name": "ground", "kind": "scroll", "width": width, "height": height,
        "format": "indexed8", "palette_bank": 13, "master_scale": 1,
        "regions": regions or [],
    }
    layer.update(extra)
    return layer


def _dry(stage, root):
    from bggen.upscale import upscale_dry
    from bggen.blend import blend_tiles
    from bggen.finish import finish_layer
    write_master(stage, root)
    upscale_dry(stage, root)
    blend_tiles(stage, root)
    finish_layer(stage, root)


# ------------------------------------------------------------- region order

def test_m2c_region_order_bottom_matches_region_zero_alone(tmp_path):
    regions = [
        {"len": 0.5, "kind": "mountains", "ridges": 3, "colors": [4, 5]},
        {"len": 0.5, "kind": "mountains", "ridges": 7, "colors": [1, 3]},
    ]
    _, stage = _stage(tmp_path, "order", [_scroll(regions=regions)])
    layer = stage.layers[0]

    both, _ = render_master(stage, layer)
    solo_layer = copy.deepcopy(layer)
    solo_layer.regions = solo_layer.regions[:1]
    solo, _ = render_master(stage, solo_layer)

    height = both.shape[0]
    bottom = both[int(0.8 * height):].mean(axis=(0, 1))
    bottom_solo = solo[int(0.8 * height):].mean(axis=(0, 1))
    top = both[:int(0.2 * height)].mean(axis=(0, 1))

    # The bottom rows are region 0, so they match region 0 rendered on its own...
    assert np.abs(bottom - bottom_solo).max() <= 8.0, (bottom, bottom_solo)
    # ...and they are nothing like the top rows, which are region 1.
    assert np.abs(bottom - top).max() >= 30.0, (bottom, top)


# ------------------------------------------------------------- blend bands

def test_m2c_blend_band_columns_keep_variance(tmp_path):
    regions = [
        {"len": 0.5, "kind": "clouds", "density": 0.5, "colors": [3, 2],
         "sky": [1, 2], "cloud": [3, 3]},
        {"len": 0.5, "kind": "mountains", "ridges": 4, "colors": [1, 3]},
    ]
    _, stage = _stage(tmp_path, "bands", [_scroll(width=128, height=400, regions=regions)])
    rgb, _ = render_master(stage, stage.layers[0])

    height = rgb.shape[0]
    boundary = height // 2
    band = max(2, int(round(height * 0.05)))
    half = band // 2
    window = band

    def column_variance(rows):
        block = rgb[rows[0]:rows[1]].astype(np.float64)
        return float(np.var(block, axis=0).mean())

    band_var = column_variance((boundary - half, boundary - half + window))
    interior_top = column_variance((height // 4 - window // 2, height // 4 + window // 2))
    interior_bottom = column_variance((3 * height // 4 - window // 2, 3 * height // 4 + window // 2))
    interior = min(interior_top, interior_bottom)

    assert interior > 0.0
    # A streaked band is one whose columns stop varying: that must not happen.
    assert band_var >= 0.1 * interior, (band_var, interior)


# ------------------------------------------------------------------- clouds

def test_m2c_cloud_coverage_and_sky_contrast(tmp_path):
    regions = [{
        "len": 1.0, "kind": "clouds", "density": 0.35, "colors": [3, 2],
        "sky": [1, 2], "cloud": [3, 3], "coverage_alpha": True,
    }]
    _, stage = _stage(tmp_path, "clouds", [_scroll(width=256, height=400, regions=regions)])
    rgb, mask = render_master(stage, stage.layers[0])

    assert mask is not None
    coverage = mask.astype(np.float64) / 255.0
    assert abs(float(coverage.mean()) - 0.35) < 0.05, float(coverage.mean())

    cloud_px = rgb[coverage > 0.75].astype(np.float64)
    sky_px = rgb[coverage < 0.25].astype(np.float64)
    assert cloud_px.size and sky_px.size
    contrast = np.abs(cloud_px.mean(axis=0) - sky_px.mean(axis=0)).mean()
    assert contrast > 30.0, contrast


# ---------------------------------------------------------------- mountains

def test_m2c_mountains_shade_std_above_point_one(tmp_path):
    regions = [{"len": 1.0, "kind": "mountains", "ridges": 4, "colors": [0, 3]}]
    _, stage = _stage(tmp_path, "ridge", [_scroll(width=192, height=240, regions=regions)])
    rgb, _ = render_master(stage, stage.layers[0])
    shade = rgb.astype(np.float64).mean(axis=2) / 255.0
    assert float(shade.std()) > 0.1, float(shade.std())


def test_m2c_mountains_snow_only_in_last_third(tmp_path):
    regions = [{"len": 1.0, "kind": "mountains", "ridges": 4,
                "colors": [1, 3], "snow": True}]
    _, stage = _stage(tmp_path, "snow", [_scroll(width=128, height=300, regions=regions)])
    rgb, _ = render_master(stage, stage.layers[0])
    height = rgb.shape[0]

    def white_fraction(rows):
        block = rgb[rows[0]:rows[1]]
        white = (block[..., 0] > 200) & (block[..., 1] > 200) & (block[..., 2] > 200)
        return float(white.mean())

    last_third = white_fraction((0, height // 3))
    earlier = white_fraction((height // 3, 2 * height // 3))
    assert last_third > 0.008, last_third
    assert last_third > 5.0 * max(earlier, 1e-6), (last_third, earlier)


# -------------------------------------------------------------------- dither

def test_m2c_dither_indices_and_palette_reproduce_image(tmp_path):
    regions = [{"len": 1.0, "kind": "clouds", "density": 0.5, "colors": [3, 2],
                "sky": [1, 2], "cloud": [3, 3]}]
    _, stage = _stage(
        tmp_path, "dither",
        [_scroll(width=64, height=96, regions=regions,
                 quantize={"colors": 64, "dither": "fs"})],
    )
    _dry(stage, tmp_path)

    layer_dir = tmp_path / "work" / "dither" / "ground"
    indices = np.frombuffer((layer_dir / "final.indexed8.bin").read_bytes(), dtype=np.uint8)
    assert indices.size == 64 * 96
    assert int(indices.min()) >= 1, "index 0 must never be emitted"
    assert int(indices.max()) <= 255

    palette = np.frombuffer((layer_dir / "final.palette.bin").read_bytes(), dtype="<u4")
    assert palette.size == 256
    colours = np.stack([
        (palette >> 16) & 0xFF, (palette >> 8) & 0xFF, palette & 0xFF,
    ], axis=1).astype(np.uint8)

    final = np.asarray(Image.open(layer_dir / "final.png").convert("RGB"), dtype=np.uint8)
    reproduced = colours[indices.reshape(final.shape[:2])]
    assert np.array_equal(reproduced, final), "palette[indices] must rebuild final.png"


# ------------------------------------------------------- GPU path (strength 0)

def test_m2c_strength_zero_writes_outputs_and_blend_reads_base(tmp_path):
    from bggen.upscale import upscale_gpu
    from bggen.blend import blend_tiles

    regions = [{
        "len": 1.0, "kind": "clouds", "density": 0.4, "colors": [3, 2],
        "sky": [1, 2], "cloud": [3, 3], "coverage_alpha": True,
    }]
    _, stage = _stage(
        tmp_path, "gpupath",
        [dict(
            name="layer", kind="loop", width=64, height=540, format="indexed8",
            palette_bank=13, master_scale=2, regions=regions,
            quantize={"colors": 32, "dither": "none"},
        )],
    )
    root = tmp_path
    write_master(stage, root)
    upscale_gpu(stage, root, strength=0.0, resume=True)

    layer_dir = root / "work" / "gpupath" / "layer"
    for name in ("base.png", "pasted.png", "full_mask.png"):
        assert (layer_dir / name).exists(), f"{name} missing"

    blend_tiles(stage, root)
    full = np.asarray(Image.open(layer_dir / "full.png").convert("RGB"), dtype=np.uint8)
    base = np.asarray(Image.open(layer_dir / "base.png").convert("RGB"), dtype=np.uint8)
    assert full.shape == base.shape
    # strength 0: the tiles are the base itself, so blending must land on it
    # within one level per channel (float32 rounding in the LAB match).
    assert int(np.abs(full.astype(np.int16) - base.astype(np.int16)).max()) <= 1

    # blend must fail loudly when base.png is gone, not invent an image.
    (layer_dir / "base.png").unlink()
    with pytest.raises(FileNotFoundError, match="base/master"):
        blend_tiles(stage, root)


def test_m2c_lab_round_trip_is_identity():
    from bggen.blend import srgb_to_lab, lab_to_srgb

    rng = np.random.default_rng(20261224)
    random_rgb = rng.integers(0, 256, (128, 128, 3), dtype=np.uint8)
    explicit = [
        [0, 0, 0], [255, 255, 255],
        [128, 128, 128], [160, 176, 192],
        [255, 0, 0], [0, 255, 0], [0, 0, 255],
        [255, 255, 0], [0, 255, 255], [255, 0, 255],
    ]
    for image in (random_rgb, np.array(explicit, dtype=np.uint8).reshape(-1, 1, 3)):
        back = lab_to_srgb(srgb_to_lab(image))
        assert int(np.abs(back.astype(np.int16) - image.astype(np.int16)).max()) <= 1


def test_m2c_blend_flat_tile_stays_flat(tmp_path):
    """A flat base blended from an identical flat tile must come back unchanged."""
    import yaml
    regions = [{"len": 1.0, "kind": "clouds", "density": 0.4, "colors": [3, 2]}]
    _, stage = _stage(
        tmp_path, "flat",
        [_scroll(width=64, height=64, regions=regions,
                 quantize={"colors": 32, "dither": "none"})],
    )
    layer_dir = tmp_path / "work" / "flat" / "ground"
    layer_dir.mkdir(parents=True)
    flat = np.full((64, 64, 3), [160, 176, 192], dtype=np.uint8)
    Image.fromarray(flat, mode="RGB").save(layer_dir / "master.png")
    Image.fromarray(flat, mode="RGB").save(layer_dir / "base.png")
    tile_dir = layer_dir / "tiles"
    tile_dir.mkdir()
    Image.fromarray(flat, mode="RGB").save(tile_dir / "tile_0000_0000_0000.png")
    (tile_dir / "manifest.json").write_text(
        json.dumps({
            "stage": "flat", "layer": "ground", "loop_offset": 0,
            "params_hash": "0" * 16,
            "tiles": [{"index": 0, "x": 0, "y": 0, "width": 64, "height": 64,
                       "file": "tile_0000_0000_0000.png"}],
        }, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    from bggen.blend import blend_tiles
    blend_tiles(stage, tmp_path)
    full = np.asarray(Image.open(layer_dir / "full.png").convert("RGB"), dtype=np.uint8)
    assert int(np.abs(full.astype(np.int16) - flat.astype(np.int16)).max()) <= 1


# ------------------------------------------------------ tile manifest / resume

def test_m2c_tile_manifest_hash_and_resume(tmp_path):
    from bggen.upscale import upscale_gpu

    regions = [{"len": 1.0, "kind": "clouds", "density": 0.5, "colors": [3, 2]}]
    _, stage = _stage(
        tmp_path, "resume",
        [dict(name="ground", kind="scroll", width=64, height=200,
              format="indexed8", palette_bank=13, master_scale=1, regions=regions)],
    )
    root = tmp_path
    write_master(stage, root)
    upscale_gpu(stage, root, strength=0.0, resume=True, steps=5)

    manifest_path = root / "work" / "resume" / "ground" / "tiles" / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    params_hash = manifest.get("params_hash", "")
    assert re.fullmatch(r"[0-9a-f]{16}", params_hash), params_hash
    assert manifest["tiles"], "no tiles recorded"

    tile_path = root / "work" / "resume" / "ground" / "tiles" / manifest["tiles"][0]["file"]
    stale = 1_000_000_000
    os.utime(tile_path, (stale, stale))
    before = tile_path.stat().st_mtime_ns

    # Same parameters: the tile is skipped, the file is not touched.
    upscale_gpu(stage, root, strength=0.0, resume=True, steps=5)
    assert tile_path.stat().st_mtime_ns == before

    # Different parameters: the hash no longer matches, so the tile is redone.
    upscale_gpu(stage, root, strength=0.0, resume=True, steps=7)
    changed = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert changed["params_hash"] != params_hash
    assert tile_path.stat().st_mtime_ns != before


# --------------------------------------------------------------------- pack

def _no_float(text: str) -> str:
    """Strip C comments so `16.16` in a comment is not read as a literal."""
    text = re.sub(r"/\*.*?\*/", " ", text, flags=re.S)
    return re.sub(r"//.*?$", " ", text, flags=re.M)


def test_m2c_generated_headers_have_no_float_and_table_compiles(tmp_path):
    regions = [
        {"len": 0.5, "kind": "clouds", "density": 0.4, "colors": [3, 2]},
        {"len": 0.5, "kind": "mountains", "ridges": 3, "colors": [1, 3]},
    ]
    path, stage = _stage(tmp_path, "hdr", [
        _scroll(width=64, height=120, regions=regions,
                quantize={"colors": 32, "dither": "fs"}),
        dict(name="loop", kind="loop", width=64, height=540, format="rgba32",
             palette_bank=13, master_scale=4, alpha=255,
             regions=[{"len": 1.0, "kind": "clouds", "density": 0.3,
                       "colors": [3, 2], "coverage_alpha": True}]),
    ])
    _dry(stage, tmp_path)

    from bggen.pack import pack_stages
    out = tmp_path / "build"
    pack_stages([str(path)], str(out))

    headers = sorted(out.glob("*.h"))
    assert [h.name for h in headers] == ["hdr_layers.h", "stages_table.h"]
    for header in headers:
        text = _no_float(header.read_text(encoding="utf-8"))
        assert not re.search(r"\bfloat\b", text), header.name
        assert not re.search(r"\d+\.\d+", text), header.name
        assert not re.search(r"\d+f\b", text), header.name

    cc = shutil.which("cc") or shutil.which("gcc")
    if not cc:
        pytest.skip("no host C compiler")
    main_c = tmp_path / "table_main.c"
    main_c.write_text(
        '#include "stages_table.h"\n'
        "#include <stdio.h>\n"
        "int main(void)\n"
        "{\n"
        "    const bggen_stage_t *s = &BGGEN_STAGES[0];\n"
        '    printf("%u %u %u\\n", (unsigned) BGGEN_STAGE_COUNT,\n'
        "           (unsigned) s->count, (unsigned) s->layers[0].pal_bank);\n"
        "    return 0;\n"
        "}\n",
        encoding="utf-8",
    )
    exe = tmp_path / "table_main"
    rc = subprocess.run(
        [cc, "-std=c99", "-pedantic", "-Wall", "-o", str(exe), str(main_c), f"-I{out}"],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False,
    )
    assert rc.returncode == 0, rc.stderr.decode()
    assert rc.stderr.decode() == "", rc.stderr.decode()
    run = subprocess.run([str(exe)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
    assert run.returncode == 0
    assert run.stdout.decode().strip() == "1 2 13"


def test_m2c_ground_at_960_reports_x_offset_zero(tmp_path):
    regions = [{"len": 1.0, "kind": "clouds", "density": 0.4, "colors": [3, 2]}]
    # No x_offset key: the default for a 960-wide scroll layer is 0.
    path, stage = _stage(tmp_path, "wide", [
        _scroll(width=960, height=600, regions=regions,
                quantize={"colors": 32, "dither": "none"}),
    ])
    assert stage.layers[0].x_offset == 0
    _dry(stage, tmp_path)

    from bggen.pack import pack_stages
    out = tmp_path / "build"
    pack_stages([str(path)], str(out))
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    layer = manifest["stages"][0]["layers"][0]
    assert layer["width"] == 960
    assert layer["x_offset"] == 0
    header = (out / "wide_layers.h").read_text(encoding="utf-8")
    assert "#define WIDE_GROUND_X_OFFSET 0" in header
    assert (out / "aset.bin").stat().st_size >= 960 * 600


def test_m2c_pack_rejects_shared_and_reserved_palette_banks(tmp_path):
    from bggen.pack import pack_stages

    regions = [{"len": 1.0, "kind": "clouds", "density": 0.4, "colors": [3, 2]}]
    clash_a = dict(name="a", kind="scroll", width=64, height=64, format="indexed8",
                   palette_bank=13, master_scale=1, regions=regions)
    clash_b = dict(name="b", kind="scroll", width=64, height=64, format="indexed8",
                   palette_bank=13, master_scale=1, regions=regions)
    clash_path, _ = _stage(tmp_path, "clash", [clash_a, clash_b])
    with pytest.raises(ConfigError, match="both use palette bank 13"):
        pack_stages([str(clash_path)], str(tmp_path / "build1"))

    reserved = dict(name="g", kind="scroll", width=64, height=64, format="indexed8",
                    palette_bank=15, master_scale=1, regions=regions)
    reserved_path, _ = _stage(tmp_path, "reserved", [reserved])
    with pytest.raises(ConfigError, match="palette bank 15 is reserved"):
        pack_stages([str(reserved_path)], str(tmp_path / "build2"))

    # RGBA32 layers ignore palette_bank, so stage1-style banks are fine.
    rgba = dict(name="loop", kind="loop", width=64, height=540, format="rgba32",
                palette_bank=15, master_scale=4,
                regions=[{"len": 1.0, "kind": "clouds", "density": 0.3, "colors": [3, 2]}])
    rgba_path, rgba_stage = _stage(tmp_path, "rgba_ok", [rgba])
    _dry(rgba_stage, tmp_path)
    assert pack_stages([str(rgba_path)], str(tmp_path / "build3"))["stages"]


def test_m2c_pack_stages_must_agree_on_reserved_banks(tmp_path):
    from bggen.pack import pack_stages
    regions = [{"len": 1.0, "kind": "clouds", "density": 0.4, "colors": [3, 2]}]
    plain = dict(name="g", kind="scroll", width=64, height=64, format="indexed8",
                 palette_bank=13, master_scale=1, regions=regions)
    a_path, _ = _stage(tmp_path, "plain", [plain])
    b_path, _ = _stage(tmp_path, "custom", [plain], seed=99)

    import yaml
    raw = yaml.safe_load(b_path.read_text(encoding="utf-8"))
    raw["reserved_banks"] = [13]
    b_path.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")

    with pytest.raises(ConfigError, match="disagree on reserved_banks"):
        pack_stages([str(a_path), str(b_path)], str(tmp_path / "build"))


# ------------------------------------------------------------------- hygiene

def test_m2c_fx_help_prints_usage_and_creates_no_directory(tmp_path):
    rc = subprocess.run(
        [sys.executable, str(SPRITEGEN / "fx.py"), "--help"],
        cwd=tmp_path, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False,
    )
    assert rc.returncode == 0, rc.stderr.decode()
    assert "usage:" in rc.stdout.decode()
    assert list(tmp_path.iterdir()) == [], "fx.py --help must not create files"


def test_m2c_fx_rejects_option_like_output_path(tmp_path):
    rc = subprocess.run(
        [sys.executable, str(SPRITEGEN / "fx.py"), "-not-a-path"],
        cwd=tmp_path, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False,
    )
    assert rc.returncode != 0
    assert list(tmp_path.iterdir()) == [], "a rejected path must not create files"
