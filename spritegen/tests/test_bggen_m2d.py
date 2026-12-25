"""M2d tests: oblique ground projection (scene builder + renderer).

Adapted to the M2f single-scene dual-projection API. CPU-only; no GPU, no VM,
no game changes. Companion to test_bggen_m2c.py.
"""

import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

SPRITEGEN = Path(__file__).resolve().parents[1]
if str(SPRITEGEN) not in sys.path:
    sys.path.insert(0, str(SPRITEGEN))

from bggen.config import Layer, load_stage
from bggen.finish import _median_cut
from bggen.master import render_master
from bggen.oblique import (
    FLAT, SHEAR, W, build_scene, Object, render_scene,
)

# Local named colours mirroring the palette ramps in bggen.oblique.
WALL = np.array([95, 95, 100], dtype=np.float32)
WINDOW = np.array([34, 34, 40], dtype=np.float32)
ROOF = [np.array(c, dtype=np.float32) for c in
        ([140, 140, 145], [190, 105, 80], [115, 125, 145], [170, 170, 175])]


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
    return Object(
        kind, x0, y0, x1, y1, height,
        np.array(roof, dtype=np.float32), np.array(wall, dtype=np.float32),
        detail or [], base_y if base_y is not None else y1,
    )


def _scene(width, height, objects, W=W):
    """Scene with flat grass land, no water, no roads."""
    land = np.full((height, width, 3), [95, 150, 78], dtype=np.float32)
    water_mask = np.zeros((height, width), dtype=bool)
    road_mask = np.zeros((height, width), dtype=bool)
    from bggen.oblique import Scene
    return Scene(width, height, W, land, water_mask, road_mask, list(objects))


def _regions(width=96, height=160):
    return [{"len": 0.6, "kind": "valley", "colors": [1, 3]},
            {"len": 0.4, "kind": "city", "colors": [4, 5]}]


# --------------------------------------------------------------- determinism

def test_m2d_determinism_same_seed_identical_bytes():
    regions = _regions(192, 256)
    a = build_scene(777, 192, 256, regions, W)
    b = build_scene(777, 192, 256, regions, W)
    assert [(o.x0, o.y0, o.x1, o.y1, o.height, o.kind) for o in a.objects] == \
           [(o.x0, o.y0, o.x1, o.y1, o.height, o.kind) for o in b.objects]
    ra = render_scene(a, FLAT)
    rb = render_scene(b, FLAT)
    assert np.array_equal(ra, rb)
    assert ra.tobytes() == rb.tobytes()


# ------------------------------------------------------------------- shear

def test_m2d_shear_roof_top_edge_at_y0_minus_h_shear():
    # Building: base y0=100, height=20, shear=0.5 -> roof top edge at 90.
    roof = np.array(ROOF[0], dtype=np.float32)
    obj = _obj("building", 20, 100, 60, 140, 20.0, roof, WALL)
    scene = _scene(120, 160, [obj], W)
    dry = np.zeros((160, 120), dtype=bool)
    scene.water_mask = dry
    r0 = render_scene(scene, FLAT)
    r1 = render_scene(scene, SHEAR)
    x = 40
    # Flat: roof sits at footprint level (y0=100).
    assert np.all(r0[99, x] == [100, 150, 80]), "row above flat roof is land"
    assert np.all(r0[100, x] == [140, 140, 145]), "flat roof top edge at y0"
    # Oblique: roof lifted by h * shear -> top edge at y0 - h*shear = 90.
    assert np.all(r1[89, x] == [100, 150, 80]), "row above oblique roof is land"
    assert np.all(r1[90, x] == [140, 140, 145]), "oblique roof at y0 - h*shear"
    assert np.all(r1[100, x] == [140, 140, 145]), "oblique roof still present"
    # Wall appears below the roof only in the oblique half, and is darker.
    wall_ob = r1[139, x].astype(np.float64)
    roof_px = r1[129, x].astype(np.float64)
    assert np.all(wall_ob < roof_px), (wall_ob, roof_px)
    assert np.all(r0[139, x] == [140, 140, 145]), "flat half fills footprint with roof, no wall"


# -------------------------------------------------------------------- wall

def test_m2d_wall_darker_than_roof_between_roof_and_footprint_south():
    roof = np.array(ROOF[0], dtype=np.float32)
    obj = _obj("building", 20, 100, 60, 140, 20.0, roof, WALL)
    scene = _scene(120, 160, [obj], W)
    scene.water_mask = np.zeros((160, 120), dtype=bool)
    rgb = render_scene(scene, SHEAR)
    # Wall rows (gap between window rows) are a single colour, darker than the roof.
    wall = None
    for y in (133, 134, 139):
        c = rgb[y, 40]
        if wall is None:
            wall = c
        assert np.all(rgb[y, 40] == wall), (y, rgb[y, 40], wall)
    roof_px = rgb[129, 40].astype(np.float64)
    wall_px = wall.astype(np.float64)
    assert np.all(wall_px < roof_px), (wall_px, roof_px)
    wall_px = rgb[139, 40].astype(np.float64)
    assert np.all(wall_px < roof_px), (wall_px, roof_px)


# ------------------------------------------------------------------ occlusion

def test_m2d_occlusion_larger_base_y_covers_overlap():
    red = np.array([150, 70, 60], dtype=np.float32)   # CAR ramp
    blue = np.array([90, 110, 140], dtype=np.float32)  # CAR ramp
    a = _obj("vehicle", 10, 100, 40, 120, 0.0,
             red, red, base_y=120)
    b = _obj("vehicle", 30, 110, 60, 130, 0.0,
             blue, blue, base_y=130)
    scene = _scene(120, 160, [a, b], W)
    scene.water_mask = np.zeros((160, 120), dtype=bool)
    rgb = render_scene(scene, SHEAR)
    assert np.all(rgb[115, 35] == [90, 110, 140]), "overlap covered by larger base_y"
    assert np.all(rgb[115, 20] == [150, 70, 60]), "non-overlap keeps A"


# ------------------------------------------------------------------- shadow

def test_m2d_shadow_right_and_below_never_above_or_left():
    obj = _obj("building", 20, 100, 60, 140, 20.0,
               np.array(ROOF[0], dtype=np.float32), WALL)
    scene = _scene(120, 160, [obj], W)
    scene.water_mask = np.zeros((160, 120), dtype=bool)
    with_shadow = render_scene(scene, SHEAR)
    # Same scene but height 0 -> no shadow, no wall, flat roof at footprint.
    flat_obj = _obj("building", 20, 100, 60, 140, 0.0,
                    np.array(ROOF[0], dtype=np.float32), WALL)
    scene0 = _scene(120, 160, [flat_obj], W)
    scene0.water_mask = np.zeros((160, 120), dtype=bool)
    no_shadow = render_scene(scene0, SHEAR)
    darker = with_shadow.astype(np.int16) - no_shadow.astype(np.int16)
    shadow = np.all(darker < -2, axis=2)  # shadow pixel: darkened in all channels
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
    regions = _regions(96, 128)
    scene = build_scene(42, 96, 128, regions, W)
    rgb = render_scene(scene, SHEAR)
    indices, palette = _median_cut(rgb, 255)
    assert len(palette) < 120, len(palette)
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
    scene_a = build_scene(999, 192, 256, split_a, W)
    scene_b = build_scene(999, 192, 256, split_b, W)
    key_a = [(o.kind, round(o.x0, 3), round(o.y0, 3), round(o.x1, 3),
              round(o.y1, 3), round(o.height, 3)) for o in scene_a.objects]
    key_b = [(o.kind, round(o.x0, 3), round(o.y0, 3), round(o.x1, 3),
              round(o.y1, 3), round(o.height, 3)) for o in scene_b.objects]
    assert key_a == key_b, "objects must not move when region splits change"