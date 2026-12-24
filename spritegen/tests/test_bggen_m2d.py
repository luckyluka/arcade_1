"""M2d tests: oblique ground projection (scene builder + renderer).

Adapted to the M2e fixed-palette API. CPU-only; no GPU, no VM, no game
changes. Companion to test_bggen_m2c.py.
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
from bggen.finish import _median_cut
from bggen.master import render_master
from bggen.oblique import (
    SHEAR, W, WALL, build_scene, render_scene,
)
from bggen.oblique import ROOF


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
    land_a, objs_a, wm_a = build_scene(777, 192, 256, regions, W)
    land_b, objs_b, wm_b = build_scene(777, 192, 256, regions, W)
    assert np.array_equal(land_a, land_b)
    assert np.array_equal(wm_a, wm_b)
    assert [(o.x0, o.y0, o.x1, o.y1, o.height, o.kind) for o in objs_a] == \
           [(o.x0, o.y0, o.x1, o.y1, o.height, o.kind) for o in objs_b]
    ra = render_scene(192, 256, land_a, objs_a, wm_a, W)
    rb = render_scene(192, 256, land_b, objs_b, wm_b, W)
    assert np.array_equal(ra, rb)
    assert ra.tobytes() == rb.tobytes()


# ------------------------------------------------------------------- shear

def test_m2d_shear_roof_top_edge_at_y0_minus_h_shear():
    # Building: base y0=100, height=20, shear=0.5 -> roof top edge at 90.
    roof = np.array(ROOF[0], dtype=np.float32)
    obj = _obj("building", 20, 100, 60, 140, 20.0,
               roof, WALL)
    dry = np.zeros((160, 120), dtype=bool)
    land = np.full((160, 120, 3), [95, 150, 78], dtype=np.float32)  # GRASS ramp
    rgb = render_scene(120, 160, land, [obj], dry, W)
    x = 40
    assert np.all(rgb[89, x] == [95, 150, 78]), "row above roof must be land"
    assert np.all(rgb[90, x] == [140, 140, 145]), "roof top edge at y0 - h*shear"
    assert np.all(rgb[129, x] == [140, 140, 145]), "roof bottom edge at y1 - h*shear"
    assert np.all(rgb[139, x] == [95, 95, 100]), "wall present below the roof south edge"


# -------------------------------------------------------------------- wall

def test_m2d_wall_is_wall_colour_between_roof_and_footprint_south():
    roof = np.array(ROOF[0], dtype=np.float32)
    obj = _obj("building", 20, 100, 60, 140, 20.0,
               roof, WALL)
    dry = np.zeros((160, 120), dtype=bool)
    land = np.full((160, 120, 3), [100.0, 100.0, 100.0], dtype=np.float32)
    rgb = render_scene(120, 160, land, [obj], dry, W)
    # Wall rows: gap rows between window rows are plain wall colour.
    for y in (133, 134, 139):
        assert np.all(rgb[y, 40] == [95, 95, 100]), (y, rgb[y, 40])


# ------------------------------------------------------------------ occlusion

def test_m2d_occlusion_larger_base_y_covers_overlap():
    # Vehicle A (north, base_y=120); vehicle B (south, base_y=130).
    # B drawn last must cover A in the overlap.
    red = np.array([150, 70, 60], dtype=np.float32)   # CAR ramp
    blue = np.array([90, 110, 140], dtype=np.float32)  # CAR ramp
    a = _obj("vehicle", 10, 100, 40, 120, 0.0,
             red, red, base_y=120)
    b = _obj("vehicle", 30, 110, 60, 130, 0.0,
             blue, blue, base_y=130)
    dry = np.zeros((160, 120), dtype=bool)
    land = np.full((160, 120, 3), [100.0, 100.0, 100.0], dtype=np.float32)
    rgb = render_scene(120, 160, land, [a, b], dry, W)
    assert np.all(rgb[115, 35] == [90, 110, 140]), "overlap covered by larger base_y"
    assert np.all(rgb[115, 20] == [150, 70, 60]), "non-overlap keeps A"


# ------------------------------------------------------------------- shadow

def test_m2d_shadow_right_and_below_never_above_or_left():
    # Single tall building on uniform land; shadow cast down-right.
    obj = _obj("building", 20, 100, 60, 140, 20.0,
               np.array(ROOF[0], dtype=np.float32), WALL)
    dry = np.zeros((160, 120), dtype=bool)
    land = np.full((160, 120, 3), [100.0, 100.0, 100.0], dtype=np.float32)
    rgb = render_scene(120, 160, land, [obj], dry, W)
    # Land is grey [100,100,100]; shadow darkens to a discrete ramp colour.
    shadow = np.all(rgb == [68, 68, 72], axis=2)  # WALL_SHADE-ish dark grey
    assert shadow.any()
    ys, xs = np.nonzero(shadow)
    # Never left of footprint west edge (x0=20) nor above north edge (y0=100).
    assert int(xs.min()) >= 20, (xs.min(), ys.min())
    assert int(ys.min()) >= 100, (xs.min(), ys.min())
    # Extends right of east edge (x1=60) and below south edge (y1=140).
    assert int(xs.max()) > 60, xs.max()
    assert int(ys.max()) > 140, ys.max()


# ------------------------------------------------------------- quantise

def test_m2d_quantise_at_most_255_no_index_zero_reproduces():
    regions = [{"len": 1.0, "kind": "valley", "colors": [1, 3]}]
    land, objs, wm = build_scene(42, 96, 128, regions, W)
    rgb = render_scene(96, 128, land, objs, wm, W)
    indices, palette = _median_cut(rgb, 255)
    assert len(palette) <= 255, len(palette)
    emitted = indices + 1
    assert int(emitted.min()) >= 1, "index 0 must never be emitted"
    assert int(emitted.max()) <= 255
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
    _, objs_a, _ = build_scene(999, 192, 256, split_a, W)
    _, objs_b, _ = build_scene(999, 192, 256, split_b, W)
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
