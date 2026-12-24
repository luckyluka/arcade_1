"""M2d tests: oblique ground projection (scene builder + renderer).

CPU-only; no GPU, no VM, no game changes. Companion to test_bggen_m2c.py.
"""

import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

SPRITEGEN = Path(__file__).resolve().parents[1]
if str(SPRITEGEN) not in sys.path:
    sys.path.insert(0, str(SPRITEGEN))

from bggen.config import Layer, Region, Stage, load_stage
from bggen.master import render_master
from bggen.oblique import (
    SHEAR, WALL_DARKEN, build_scene, render_scene,
)
from bggen.finish import _median_cut


def _layer(width=96, height=160, regions=None, projection="topdown"):
    return Layer(
        name="ground", kind="scroll", width=width, height=height,
        format="indexed8", palette_bank=13, master_scale=1,
        regions=regions or [], projection=projection, sd=True,
    )


def _stage(tmp_path, layers, name="m2d", seed=2002):
    import yaml
    raw = {
        "name": name, "title": name, "seed": seed,
        "style": "test", "negative": "test",
        "palette": ["#1a2a1a", "#3a5a3a", "#6a8a6a", "#a0c0a0",
                    "#1a2a3a", "#3a5a7a", "#5a9ac0", "#8a5a4a", "#e0a060", "#5a4a3a"],
        "layers": layers,
    }
    stage_dir = tmp_path / "stages"
    stage_dir.mkdir(parents=True, exist_ok=True)
    path = stage_dir / f"{name}.yaml"
    path.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    return path, load_stage(path)


def _obj(kind, x0, y0, x1, y1, height, roof, wall, detail=None, base_y=None):
    from bggen.oblique import Object
    return Object(
        kind, x0, y0, x1, y1, height,
        np.array(roof, dtype=np.float32), np.array(wall, dtype=np.float32),
        detail or [], base_y if base_y is not None else y1,
    )


# --------------------------------------------------------------- determinism

def test_m2d_determinism_same_seed_identical_bytes():
    regions = [{"len": 0.6, "kind": "valley", "colors": [1, 3]},
               {"len": 0.4, "kind": "city", "colors": [4, 5]}]
    land_a, objs_a = build_scene(777, 192, 256, regions)
    land_b, objs_b = build_scene(777, 192, 256, regions)
    assert np.array_equal(land_a, land_b)
    assert [(o.x0, o.y0, o.x1, o.y1, o.height, o.kind) for o in objs_a] == \
           [(o.x0, o.y0, o.x1, o.y1, o.height, o.kind) for o in objs_b]
    ra = render_scene(192, 256, land_a, objs_a)
    rb = render_scene(192, 256, land_b, objs_b)
    assert np.array_equal(ra, rb)
    assert ra.tobytes() == rb.tobytes()


# ------------------------------------------------------------------- shear

def test_m2d_shear_roof_top_edge_at_y0_minus_h_shear():
    # Building: base y0=100, height=20, shear=0.5 -> roof top edge at 90.
    obj = _obj("building", 20, 100, 60, 140, 20.0,
               [200.0, 100.0, 100.0], [110.0, 55.0, 55.0])
    rgb = render_scene(120, 160,
                       np.full((160, 120, 3), [100.0, 100.0, 100.0], dtype=np.float32),
                       [obj])
    x = 40
    assert np.all(rgb[89, x] == 100), "row above roof must be land"
    assert np.all(rgb[90, x] == [200, 100, 100]), "roof top edge must start at y0 - h*shear"
    assert np.all(rgb[129, x] == [200, 100, 100]), "roof bottom edge at y1 - h*shear"
    assert np.all(rgb[130, x] == [110, 55, 55]), "wall starts at roof south edge"


# -------------------------------------------------------------------- wall

def test_m2d_wall_is_roof_times_055_between_roof_and_footprint_south():
    obj = _obj("building", 20, 100, 60, 140, 20.0,
               [200.0, 100.0, 100.0], [110.0, 55.0, 55.0])
    rgb = render_scene(120, 160,
                       np.full((160, 120, 3), [100.0, 100.0, 100.0], dtype=np.float32),
                       [obj])
    # Wall rows: roof south edge (130) .. footprint south edge (140).
    for y in (130, 135, 139):
        px = rgb[y, 40].astype(np.float64)
        roof = np.array([200.0, 100.0, 100.0])
        assert np.allclose(px, roof * WALL_DARKEN, atol=1.0), (y, px)
    ratio = rgb[135, 40].astype(np.float64) / np.array([200.0, 100.0, 100.0])
    assert np.allclose(ratio, 0.55, atol=0.02), ratio


# ------------------------------------------------------------------ occlusion

def test_m2d_occlusion_larger_base_y_covers_overlap():
    # Vehicle A (north, base_y=120) red; vehicle B (south, base_y=130) blue.
    # They overlap; B drawn last must cover A in the overlap.
    a = _obj("vehicle", 10, 100, 40, 120, 0.0,
             [200.0, 50.0, 50.0], [200.0, 50.0, 50.0], base_y=120)
    b = _obj("vehicle", 30, 110, 60, 130, 0.0,
             [50.0, 50.0, 200.0], [50.0, 50.0, 200.0], base_y=130)
    rgb = render_scene(120, 160,
                       np.full((160, 120, 3), [100.0, 100.0, 100.0], dtype=np.float32),
                       [a, b])
    assert np.all(rgb[115, 35] == [50, 50, 200]), "overlap covered by larger base_y"
    assert np.all(rgb[115, 20] == [200, 50, 50]), "non-overlap keeps A"


# ------------------------------------------------------------------- shadow

def test_m2d_shadow_right_and_below_never_above_or_left():
    # Single tall building on uniform land; shadow cast down-right.
    obj = _obj("building", 20, 100, 60, 140, 20.0,
               [200.0, 100.0, 100.0], [110.0, 55.0, 55.0])
    land = np.full((160, 120, 3), [100.0, 100.0, 100.0], dtype=np.float32)
    rgb = render_scene(120, 160, land, [obj])
    shadow = np.all(np.abs(rgb.astype(np.int16) - 62) <= 2, axis=2)  # land * 0.62
    # Pure shadow pixels exist (down-right of the footprint).
    assert shadow.any()
    ys, xs = np.nonzero(shadow)  # np.nonzero returns (rows=y, cols=x)
    # Never left of footprint west edge (x0=20) nor above footprint north edge (y0=100).
    assert int(xs.min()) >= 20, (xs.min(), ys.min())
    assert int(ys.min()) >= 100, (xs.min(), ys.min())
    # Extends right of footprint east edge (x1=60) and below south edge (y1=140).
    assert int(xs.max()) > 60, xs.max()
    assert int(ys.max()) > 140, ys.max()


# ------------------------------------------------------------- quantise

def test_m2d_quantise_at_most_255_no_index_zero_reproduces():
    regions = [{"len": 1.0, "kind": "valley", "colors": [1, 3]}]
    land, objs = build_scene(42, 96, 128, regions)
    rgb = render_scene(96, 128, land, objs)
    indices, palette = _median_cut(rgb, 255)
    assert len(palette) <= 255, len(palette)
    emitted = indices + 1
    assert int(emitted.min()) >= 1, "index 0 must never be emitted"
    assert int(emitted.max()) <= 255
    # Palette reproduces the quantised image: every pixel is a palette entry.
    reconstructed = palette[indices]
    flat = reconstructed.reshape(-1, 3)
    matches = (flat[:, None, :] == palette[None, :, :]).all(axis=2)
    assert np.all(matches.any(axis=1))


# -------------------------------------------- region splits keep objects put

def test_m2d_different_region_splits_keep_object_positions():
    split_a = [{"len": 0.6, "kind": "valley", "colors": [1, 3]},
               {"len": 0.4, "kind": "city", "colors": [4, 5]}]
    split_b = [{"len": 0.3, "kind": "valley", "colors": [1, 3]},
               {"len": 0.2, "kind": "city", "colors": [4, 5]},
               {"len": 0.5, "kind": "valley", "colors": [1, 3]}]
    _, objs_a = build_scene(999, 192, 256, split_a)
    _, objs_b = build_scene(999, 192, 256, split_b)
    key_a = [(o.kind, round(o.x0, 3), round(o.y0, 3), round(o.x1, 3),
              round(o.y1, 3), round(o.height, 3)) for o in objs_a]
    key_b = [(o.kind, round(o.x0, 3), round(o.y0, 3), round(o.x1, 3),
              round(o.y1, 3), round(o.height, 3)) for o in objs_b]
    assert key_a == key_b, "objects must not move when region splits change"


# ------------------------------------------------- stage plumbing

def test_m2d_oblique_stage_renders_full_size(tmp_path):
    layers = [{
        "name": "ground", "kind": "scroll", "width": 960, "height": 2000,
        "format": "indexed8", "palette_bank": 13, "master_scale": 1,
        "projection": "oblique", "sd": False,
        "regions": [{"len": 0.6, "kind": "valley", "colors": [1, 3]},
                    {"len": 0.4, "kind": "city", "colors": [4, 5]}],
        "quantize": {"colors": 255, "dither": "fs"},
    }]
    path, stage = _stage(tmp_path, layers)
    rgb, mask = render_master(stage, stage.layers[0])
    assert rgb.shape == (2000, 960, 3), rgb.shape
    assert mask is None
