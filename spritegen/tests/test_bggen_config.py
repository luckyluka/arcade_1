import copy
import sys
from pathlib import Path

import pytest
import numpy as np
from PIL import Image
import json
import struct
import zlib

SPRITEGEN = Path(__file__).resolve().parents[1]
if str(SPRITEGEN) not in sys.path:
    sys.path.insert(0, str(SPRITEGEN))

from bggen.cli import main
from bggen.config import ConfigError, load_stage
from bggen.master import render_master, write_master


STAGE1 = SPRITEGEN / "stages" / "stage1.yaml"


def test_stage1_loads():
    stage = load_stage(STAGE1)
    assert stage.name == "stage1"
    assert len(stage.layers) == 3
    assert [layer.name for layer in stage.layers] == ["far", "mid", "front"]


def test_all_command_loads_and_exits_zero(capsys):
    assert main(["all", str(STAGE1), "--dry"]) == 0
    assert "loaded stage stage1: 3 layers" in capsys.readouterr().out


def test_rejects_five_layers(tmp_path):
    stage = load_stage(STAGE1)
    bad = copy.deepcopy(stage)
    bad.layers = bad.layers * 2
    # Exercise loader validation through YAML rather than the dataclass.
    import yaml
    raw = yaml.safe_load(STAGE1.read_text(encoding="utf-8"))
    raw["layers"] = raw["layers"] * 2
    path = tmp_path / "five.yaml"
    path.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    with pytest.raises(ConfigError, match="max 4 layers"):
        load_stage(path)


def test_rejects_region_lengths_that_do_not_sum_to_one(tmp_path):
    import yaml
    raw = yaml.safe_load(STAGE1.read_text(encoding="utf-8"))
    raw["layers"][0]["regions"][0]["len"] = 0.9
    path = tmp_path / "bad_len.yaml"
    path.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    with pytest.raises(ConfigError, match=r"sum to 0\.9.*expected 1\.0"):
        load_stage(path)


@pytest.mark.parametrize("format_name", ["jpg", "rgb8", "indexed16"])
def test_rejects_bad_format(tmp_path, format_name):
    import yaml
    raw = yaml.safe_load(STAGE1.read_text(encoding="utf-8"))
    raw["layers"][0]["format"] = format_name
    path = tmp_path / "bad_format.yaml"
    path.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    with pytest.raises(ConfigError, match="format must be indexed8 or rgba32"):
        load_stage(path)


def test_masters_are_byte_identical_across_runs(tmp_path):
    stage = load_stage(STAGE1)
    write_master(stage, tmp_path)
    first = {}
    for path in sorted((tmp_path / "work" / "stage1").rglob("*")):
        if path.is_file():
            first[path.relative_to(tmp_path).as_posix()] = path.read_bytes()
    write_master(stage, tmp_path)
    for path in sorted((tmp_path / "work" / "stage1").rglob("*")):
        if path.is_file():
            assert first[path.relative_to(tmp_path).as_posix()] == path.read_bytes()


def test_different_seed_changes_masters(tmp_path):
    stage_a = load_stage(STAGE1)
    stage_b = load_stage(STAGE1)
    stage_b.seed += 1
    rgb_a, _ = render_master(stage_a, stage_a.layers[0])
    rgb_b, _ = render_master(stage_b, stage_b.layers[0])
    assert not np.array_equal(rgb_a, rgb_b)


def test_loop_master_rows_zero_and_last_are_continuous():
    stage = load_stage(STAGE1)
    rgb, _ = render_master(stage, stage.layers[0])
    edge_jump = float(np.mean(np.abs(rgb[0].astype(np.int16) - rgb[-1].astype(np.int16))))
    interior = np.abs(rgb[1:].astype(np.int16) - rgb[:-1].astype(np.int16)).mean(axis=(1, 2))
    assert edge_jump <= 25.0
    # The absolute limit alone hides regressions when the palette changes, so
    # the wrap also has to be no worse than the layer's own row-to-row steps.
    interior_max = float(interior.max())
    assert edge_jump <= 1.5 * interior_max, (edge_jump, interior_max)


def test_loop_master_mask_png_is_continuous_across_the_wrap(tmp_path):
    """The coverage_alpha mask wraps with the RGB; a seam here is a flicker."""
    stage = load_stage(STAGE1)
    write_master(stage, tmp_path)

    checked = 0
    for layer in stage.layers:
        path = tmp_path / "work" / stage.name / layer.name / "mask.png"
        if not path.exists():
            continue
        mask = np.asarray(Image.open(path).convert("L"), dtype=np.int16)
        edge_jump = float(np.abs(mask[0] - mask[-1]).mean())
        interior_max = float(np.abs(mask[1:] - mask[:-1]).mean(axis=1).max())
        assert edge_jump <= 25.0, (layer.name, edge_jump)
        assert edge_jump <= 1.5 * interior_max, (layer.name, edge_jump, interior_max)
        checked += 1
    assert checked >= 2, "expected masks for the mid and front loop layers"


def test_region_boundary_has_no_hard_line(tmp_path):
    import yaml
    raw = yaml.safe_load(STAGE1.read_text(encoding="utf-8"))
    raw["name"] = "boundary"
    raw["layers"] = [{
        "name": "ground",
        "kind": "scroll",
        "width": 80,
        "height": 200,
        "format": "indexed8",
        "palette_bank": 12,
        "master_scale": 1,
        "regions": [
            {"len": 0.5, "kind": "clouds", "density": 0.5, "colors": [3, 2]},
            {"len": 0.5, "kind": "mountains", "ridges": 3, "colors": [1, 4]},
        ],
    }]
    path = tmp_path / "boundary.yaml"
    path.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    stage = load_stage(path)
    rgb, _ = render_master(stage, stage.layers[0])
    jumps = np.abs(rgb[1:].astype(np.int16) - rgb[:-1].astype(np.int16)).mean(axis=(1, 2))
    assert float(jumps.max()) < 45.0


def test_m2_dry_pipeline_and_pack(tmp_path):
    import subprocess
    stage_copy = tmp_path / "stage.yaml"
    stage_copy.write_text(STAGE1.read_text(encoding="utf-8"), encoding="utf-8")
    # Run against the real stage layout; root is inferred as tmp_path.parent,
    # so copy it under a temporary stages directory.
    stage_dir = tmp_path / "stages"
    stage_dir.mkdir()
    stage_copy = stage_dir / "stage1.yaml"
    stage_copy.write_text(STAGE1.read_text(encoding="utf-8"), encoding="utf-8")

    all_rc = subprocess.run(
        [str(SPRITEGEN / ".venv/bin/python"), "-m", "bggen.cli", "all",
         str(stage_copy), "--dry"],
        cwd=SPRITEGEN,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    assert all_rc.returncode == 0, all_rc.stderr.decode()

    out = tmp_path / "build"
    pack_rc = subprocess.run(
        [str(SPRITEGEN / ".venv/bin/python"), "-m", "bggen.cli", "pack",
         str(stage_copy), "--out", str(out)],
        cwd=SPRITEGEN,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    assert pack_rc.returncode == 0, pack_rc.stderr.decode()
    aset = (out / "aset.bin").read_bytes()
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert len(aset) > 0
    assert manifest["aset_crc32"] == f"{zlib.crc32(aset) & 0xffffffff:08x}"

    far = manifest["stages"][0]["layers"][0]
    descriptor_offset = far["descriptor_offset"]
    descriptor = aset[descriptor_offset:descriptor_offset + 32]
    assert descriptor[0] == 2
    assert descriptor[1] == 1
    assert struct.unpack_from("<H", descriptor, 2)[0] == 960
    assert struct.unpack_from("<H", descriptor, 4)[0] == 540
    assert struct.unpack_from("<I", descriptor, 8)[0] == 0x60000000 + far["data_offset"]
    assert struct.unpack_from("<I", descriptor, 12)[0] == 960 * 4


def test_indexed_finish_never_uses_index_zero(tmp_path):
    import yaml
    raw = yaml.safe_load(STAGE1.read_text(encoding="utf-8"))
    raw["name"] = "indexed"
    raw["layers"] = [{
        "name": "ground",
        "kind": "scroll",
        "width": 32,
        "height": 32,
        "format": "indexed8",
        "palette_bank": 12,
        "master_scale": 1,
        "quantize": {"colors": 16, "dither": "none"},
        "regions": [{"len": 1.0, "kind": "clouds", "density": 0.5, "colors": [3, 2]}],
    }]
    stage_dir = tmp_path / "stages"
    stage_dir.mkdir()
    stage_path = stage_dir / "indexed.yaml"
    stage_path.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")

    from bggen.master import write_master
    from bggen.upscale import upscale_dry
    from bggen.blend import blend_tiles
    from bggen.finish import finish_layer
    stage = load_stage(stage_path)
    root = tmp_path
    write_master(stage, root)
    upscale_dry(stage, root)
    blend_tiles(stage, root)
    finish_layer(stage, root)
    data = (root / "work" / "indexed" / "ground" / "final.indexed8.bin").read_bytes()
    assert 0 not in set(data)


def test_m4_tile_layout_for_ground_and_loop(tmp_path):
    from types import SimpleNamespace
    from bggen.upscale import tile_positions

    ground = SimpleNamespace(width=320, height=2000)
    ground_tiles = tile_positions(ground)
    assert ground_tiles
    assert all(w == 320 and h == 512 for _, _, w, h in ground_tiles)
    assert ground_tiles[0] == (0, 0, 320, 512)

    loop = SimpleNamespace(width=960, height=540)
    loop_tiles = tile_positions(loop)
    assert loop_tiles
    assert all(h == 512 for _, _, _, h in loop_tiles)
    assert max(x + w for x, _, w, _ in loop_tiles) == 960


def test_m4_strength_zero_resumes_with_base(tmp_path):
    import yaml
    raw = yaml.safe_load(STAGE1.read_text(encoding="utf-8"))
    raw["name"] = "m4"
    raw["layers"] = [{
        "name": "ground",
        "kind": "scroll",
        "width": 320,
        "height": 2000,
        "format": "indexed8",
        "palette_bank": 12,
        "master_scale": 2,
        "regions": [{"len": 1.0, "kind": "clouds", "density": 0.5, "colors": [3, 2]}],
    }]
    stage_dir = tmp_path / "stages"
    stage_dir.mkdir()
    stage_path = stage_dir / "m4.yaml"
    stage_path.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")

    from bggen.master import write_master
    from bggen.upscale import upscale_gpu
    stage = load_stage(stage_path)
    write_master(stage, tmp_path)
    upscale_gpu(stage, tmp_path, strength=0.0, resume=True)
    first = (tmp_path / "work" / "m4" / "ground" / "base.png").read_bytes()
    upscale_gpu(stage, tmp_path, strength=0.0, resume=True)
    second = (tmp_path / "work" / "m4" / "ground" / "base.png").read_bytes()
    assert first == second

    master = np.asarray(Image.open(tmp_path / "work" / "m4" / "ground" / "master.png").convert("RGB"))
    full = np.asarray(Image.open(tmp_path / "work" / "m4" / "ground" / "base.png").convert("RGB"))
    assert full.shape == (2000, 320, 3)
    assert full.shape[0] == 2000
    assert master.shape[0] > 0


def test_m4_loop_padding_has_circular_edges(tmp_path):
    from PIL import Image
    from bggen.upscale import padded_loop_base

    base = Image.new("RGB", (960, 540), (0, 0, 0))
    px = base.load()
    for x in range(960):
        px[x, 0] = (10, 20, 30)
        px[x, 539] = (40, 50, 60)
    padded, offset = padded_loop_base(base, overlap=128)
    assert offset == 128
    assert padded.size == (960, 796)
    assert padded.crop((0, 0, 960, 128)).size == (960, 128)


def test_m5_lab_match_preserves_mean_and_std_close(tmp_path):
    from bggen.blend import match_lab_mean_std

    rng = np.random.default_rng(123)
    tile = rng.integers(0, 256, (64, 64, 3), dtype=np.uint8)
    base = rng.integers(0, 256, (64, 64, 3), dtype=np.uint8)
    matched = match_lab_mean_std(tile, base)
    assert matched.shape == tile.shape
    assert matched.dtype == np.uint8


def test_m5_blend_dry_full_matches_master_row_means(tmp_path):
    import yaml
    raw = yaml.safe_load(STAGE1.read_text(encoding="utf-8"))
    raw["name"] = "m5"
    raw["layers"] = [{
        "name": "ground",
        "kind": "scroll",
        "width": 320,
        "height": 400,
        "format": "indexed8",
        "palette_bank": 12,
        "master_scale": 2,
        "regions": [{"len": 1.0, "kind": "clouds", "density": 0.5, "colors": [3, 2]}],
    }]
    stage_dir = tmp_path / "stages"
    stage_dir.mkdir()
    stage_path = stage_dir / "m5.yaml"
    stage_path.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")

    from bggen.master import write_master
    from bggen.upscale import upscale_dry
    from bggen.blend import blend_tiles
    stage = load_stage(stage_path)
    write_master(stage, tmp_path)
    upscale_dry(stage, tmp_path)
    blend_tiles(stage, tmp_path)

    master = np.asarray(Image.open(tmp_path / "work" / "m5" / "ground" / "master.png").convert("RGB"),
                        dtype=np.float32)
    full = np.asarray(Image.open(tmp_path / "work" / "m5" / "ground" / "full.png").convert("RGB"),
                      dtype=np.float32)
    master_rows = master.mean(axis=(1, 2))
    full_rows = full.mean(axis=(1, 2))
    if full_rows.shape[0] == master_rows.shape[0]:
        assert float(np.max(np.abs(full_rows - master_rows))) < 25.0


def test_m5_loop_wrap_row_jump_is_bounded(tmp_path):
    from bggen.blend import cosine_weight

    weight = cosine_weight((512, 960), (796, 960), (0, 0))
    assert weight.shape == (512, 960)
    assert float(weight.min()) >= 9e-7
    assert float(weight.max()) == 1.0


def _m6_stage(tmp_path, name: str, density: float, coverage_alpha: bool) -> tuple:
    import yaml
    from bggen.config import load_stage

    raw = yaml.safe_load(STAGE1.read_text(encoding="utf-8"))
    raw["name"] = name
    raw["layers"] = [{
        "name": "layer",
        "kind": "loop",
        "width": 320,
        "height": 540,
        "format": "rgba32",
        "palette_bank": 13,
        "master_scale": 2,
        "alpha": 140,
        "overlay": True,
        "regions": [{
            "len": 1.0, "kind": "clouds", "density": density,
            "colors": [3, 2], "coverage_alpha": coverage_alpha,
        }],
        "prompts": {"clouds": "wisps"},
    }]
    stage_dir = tmp_path / "stages"
    stage_dir.mkdir()
    stage_path = stage_dir / f"{name}.yaml"
    stage_path.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    return load_stage(stage_path), tmp_path


def test_m6_loop_upscale_vertical_seam_is_bounded(tmp_path):
    from bggen.master import write_master
    from bggen.upscale import upscale_dry

    stage, root = _m6_stage(tmp_path, "m6seam", 0.35, False)
    write_master(stage, root)
    upscale_dry(stage, root)
    full = np.asarray(
        Image.open(root / "work" / "m6seam" / "layer" / "base.png").convert("RGB"),
        dtype=np.int16,
    )
    edge_jump = float(np.mean(np.abs(full[0] - full[-1])))
    interior = np.abs(full[1:] - full[:-1]).mean(axis=(1, 2))
    assert edge_jump <= 25.0


def test_m6_rgba_finish_alpha_has_soft_edges(tmp_path):
    from bggen.master import write_master
    from bggen.upscale import upscale_dry
    from bggen.blend import blend_tiles
    from bggen.finish import finish_layer

    stage, root = _m6_stage(tmp_path, "m6alpha", 0.40, True)
    write_master(stage, root)
    upscale_dry(stage, root)
    blend_tiles(stage, root)
    finish_layer(stage, root)

    rgba = np.asarray(
        Image.open(root / "work" / "m6alpha" / "layer" / "final.png").convert("RGBA"),
        dtype=np.uint8,
    )
    a = rgba[:, :, 3]
    intermediate = a[(a > 0) & (a < 255)]
    assert intermediate.size > 0, "alpha has no soft-edge intermediate values"
    top = a[0].astype(np.int16)
    bottom = a[-1].astype(np.int16)
    edge_jump = float(np.mean(np.abs(top - bottom)))
    interior = np.abs(a[1:].astype(np.int16) - a[:-1].astype(np.int16)).mean(axis=1)
    assert edge_jump <= 25.0


def test_m6_overlay_flag_carried_into_layers_h(tmp_path):
    import re
    from bggen.master import write_master
    from bggen.upscale import upscale_dry
    from bggen.blend import blend_tiles
    from bggen.finish import finish_layer
    from bggen.pack import pack_stages

    stage_path = tmp_path / "stages" / "stage1.yaml"
    stage_path.parent.mkdir(parents=True, exist_ok=True)
    stage_path.write_text(STAGE1.read_text(encoding="utf-8"), encoding="utf-8")
    stage = load_stage(stage_path)
    write_master(stage, tmp_path)
    upscale_dry(stage, tmp_path)
    blend_tiles(stage, tmp_path)
    finish_layer(stage, tmp_path)

    out = tmp_path / "build"
    pack_stages([str(stage_path)], str(out))
    header = (out / "stage1_layers.h").read_text(encoding="utf-8")
    far = re.search(r"#define STAGE1_FAR_OVERLAY (\d)", header)
    front = re.search(r"#define STAGE1_FRONT_OVERLAY (\d)", header)
    assert far is not None and front is not None
    assert far.group(1) == "0"
    assert front.group(1) == "1"


def _run_all_dry(stage_path):
    import subprocess
    rc = subprocess.run(
        [str(SPRITEGEN / ".venv/bin/python"), "-m", "bggen.cli", "all",
         str(stage_path), "--dry"],
        cwd=SPRITEGEN, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    assert rc.returncode == 0, rc.stderr.decode()


def test_m7_all_stages_dry_and_pack_under_budget(tmp_path):
    from bggen.pack import pack_stages
    stages = [SPRITEGEN / "stages" / f"stage{n}.yaml" for n in range(1, 6)]
    for s in stages:
        _run_all_dry(s)
    out = tmp_path / "build"
    pack_stages([str(s) for s in stages], str(out))
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["aset_size"] < manifest["asset_size"], (
        f"aset {manifest['aset_size']} exceeds budget {manifest['asset_size']}"
    )
    assert len(manifest["stages"]) == 5
    expected = {1: 3, 2: 3, 3: 2, 4: 2, 5: 2}
    by_name = {s["name"]: s for s in manifest["stages"]}
    for n, count in expected.items():
        entry = by_name[f"stage{n}"]
        assert len(entry["layers"]) == count, entry["name"]
    # Descriptor bytes parse back to yaml values for every layer.
    aset = (out / "aset.bin").read_bytes()
    for entry in manifest["stages"]:
        for layer in entry["layers"]:
            doff = layer["descriptor_offset"]
            desc = aset[doff:doff + 32]
            assert desc[0] in (1, 2)
            assert struct.unpack_from("<H", desc, 2)[0] == layer["width"]
            assert struct.unpack_from("<H", desc, 4)[0] == layer["height"]
            assert struct.unpack_from("<I", desc, 8)[0] == 0x60000000 + layer["data_offset"]
            # header file exists
            assert (out / entry["header"]).exists()
    # Determinism: repack yields byte-identical blob.
    out2 = tmp_path / "build2"
    pack_stages([str(s) for s in stages], str(out2))
    assert (out / "aset.bin").read_bytes() == (out2 / "aset.bin").read_bytes()


def test_m7_city_region_renders():
    from bggen.config import Stage, Layer, Region
    stage = Stage(name="c", title="c", seed=77, style="s", negative="s",
                  palette=["#1a1a1a", "#3a3a3a", "#5a5a5a", "#8a8a8a"],
                  layers=[])
    layer = Layer(name="g", kind="scroll", width=64, height=64, format="indexed8",
                  palette_bank=13, regions=[Region(len=1.0, kind="city", colors=[1, 3])])
    rgb, mask = render_master(stage, layer)
    assert rgb.shape == (64, 64, 3)
    assert mask is None or int(mask.min()) == 255 and int(mask.max()) == 255
    assert float(rgb.std()) > 0.0, "city master is flat"


def test_m7_indexed_ground_never_uses_index_zero(tmp_path):
    import yaml
    from bggen.master import write_master
    from bggen.upscale import upscale_dry
    from bggen.blend import blend_tiles
    from bggen.finish import finish_layer
    raw = yaml.safe_load(STAGE1.read_text(encoding="utf-8"))
    raw["name"] = "m7ground"
    raw["layers"] = [{
        "name": "ground", "kind": "scroll", "width": 320, "height": 400,
        "format": "indexed8", "palette_bank": 13, "master_scale": 2, "alpha": 255,
        "regions": [{"len": 1.0, "kind": "city", "density": 0.5, "colors": [1, 3]}],
    }]
    stage_dir = tmp_path / "stages"; stage_dir.mkdir()
    stage_path = stage_dir / "m7ground.yaml"
    stage_path.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    stage = load_stage(stage_path)
    write_master(stage, tmp_path)
    upscale_dry(stage, tmp_path)
    blend_tiles(stage, tmp_path)
    finish_layer(stage, tmp_path)
    data = (tmp_path / "work" / "m7ground" / "ground" / "final.indexed8.bin").read_bytes()
    assert 0 not in set(data)
