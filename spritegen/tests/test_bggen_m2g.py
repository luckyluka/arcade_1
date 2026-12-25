"""M2g tests: oblique ground, projection visible everywhere.

Tests the single-scene dual-projection renderer extended for M2g:
- building / structure footprints do not overlap (tree-tree overlap allowed:
  that is the dense-forest look)
- tree canopy is lifted by h * shear in the oblique view
- no cross-tick colour appears in road pixels
- bridges exist where roads meet the river
- colour count under 200
- determinism

CPU-only; no GPU, no VM, no game changes.  Companion to test_bggen_m2f.py.
Existing tests (test_bggen_m2d.py, test_bggen_m2f.py) are unchanged.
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
    FLAT, SHEAR, CARD_SHEAR, W, Scene, build_scene, Object, render_scene,
    snap_to_palette,
)

REGIONS = [{"len": 0.6, "kind": "valley", "colors": [1, 3]},
           {"len": 0.4, "kind": "city", "colors": [4, 5]}]


def _stage(tmp_path, name="m2g", seed=2002, width=640, height=800):
    import yaml
    raw = {
        "name": name, "title": name, "seed": seed,
        "style": "t", "negative": "t",
        "palette": ["#1a2a1a", "#3a5a3a", "#6a8a6a", "#a0c0a0",
                    "#1a2a3a", "#3a5a7a", "#5a9ac0", "#8a5a4a",
                    "#e0a060", "#5a4a3a"],
        "layers": [{
            "name": "ground", "kind": "scroll", "width": width, "height": height,
            "format": "indexed8", "palette_bank": 13, "master_scale": 1,
            "projection": "oblique", "sd": False,
            "regions": REGIONS,
            "quantize": {"colors": 255, "dither": "fs"},
        }],
    }
    stage_dir = tmp_path / "stages"
    stage_dir.mkdir(parents=True, exist_ok=True)
    path = stage_dir / f"{name}.yaml"
    path.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    return path, load_stage(path)


def _rects_overlap(a, b):
    return not (a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1])


# ------------------------------------------------- footprints do not overlap

def test_m2g_footprints_do_not_overlap(tmp_path):
    path, stage = _stage(tmp_path)
    layer = stage.layers[0]
    scene = build_scene(stage.seed, layer.width, layer.height, layer.regions, W)
    objs = scene.objects
    foots = [(int(round(o.x0)), int(round(o.y0)), int(round(o.x1)), int(round(o.y1)))
             for o in objs]
    for i in range(len(foots)):
        for j in range(i + 1, len(foots)):
            a, b = objs[i], objs[j]
            if a.kind == "tree" and b.kind == "tree":
                continue  # dense forest: canopy circles may overlap
            assert not _rects_overlap(foots[i], foots[j]), (a.kind, b.kind)


# ------------------------------------------------- tree canopy offset = h * shear

def test_m2g_tree_canopy_offset_equals_h_shear():
    # Single tree on plain grass; canopy centre must lift by h * shear.
    r = 0.25 * W
    cx, cy = 200.0, 300.0
    h = 1.0 * W / SHEAR
    tree = Object(
        "tree", cx - r, cy - r, cx + r, cy + r, h,
        np.array([60, 120, 65], dtype=np.float32),
        np.array([70, 50, 40], dtype=np.float32),
        [], cy + r,
        radius=r, trunk_len=0.2 * W, trunk_w=0.1 * W,
        trunk_colour=np.array([70, 50, 40], dtype=np.float32),
        canopy_colour=np.array([40, 90, 50], dtype=np.float32),
    )
    land = np.full((400, 400, 3), [100, 150, 80], dtype=np.float32)
    scene = Scene(400, 400, W, land,
                  np.zeros((400, 400), dtype=bool),
                  np.zeros((400, 400), dtype=bool), [tree])
    canopy = np.array([40, 90, 50], dtype=np.float32)
    snapped = snap_to_palette(canopy.reshape(1, 1, 3))[0, 0]

    def canopy_centroid(rgb):
        mask = np.all(rgb == snapped, axis=2)
        ys, xs = np.nonzero(mask)
        return float(ys.mean()), float(xs.mean()), int(mask.sum())

    fy, fx, n = canopy_centroid(render_scene(scene, FLAT))
    oy, ox, n2 = canopy_centroid(render_scene(scene, CARD_SHEAR))
    assert n > 0 and n2 > 0, (n, n2)
    assert abs(oy - fy - (-h * CARD_SHEAR)) < 3.0, (fy, oy, h, CARD_SHEAR)


# ------------------------------------------------- no cross-tick colour in roads

def test_m2g_no_cross_tick_colour_in_roads(tmp_path):
    path, stage = _stage(tmp_path)
    layer = stage.layers[0]
    scene = build_scene(stage.seed, layer.width, layer.height, layer.regions, W)
    obl = render_scene(scene, CARD_SHEAR)
    road_px = obl[scene.road_mask].astype(np.int16)
    # cross-tick colour: a bright magenta that is never used for markings
    cross_tick = np.array([255, 0, 255], dtype=np.int16)
    assert not np.any(np.all(road_px == cross_tick, axis=1))
    # markings are present: edge grey and centre yellow (runway white may
    # also appear on the runway, which is part of road_mask)
    edge = int(np.all(obl == [205, 205, 205], axis=2).sum())
    center = int(np.all(obl == [235, 205, 60], axis=2).sum())
    assert edge + center > 0


# ------------------------------------------------- bridges where roads meet water

def test_m2g_bridges_exist_where_roads_meet_water(tmp_path):
    path, stage = _stage(tmp_path)
    layer = stage.layers[0]
    scene = build_scene(stage.seed, layer.width, layer.height, layer.regions, W)
    assert int((scene.road_mask & scene.water_mask).sum()) > 0


# ------------------------------------------------- colour count under 200

def test_m2g_colour_count_under_200(tmp_path):
    path, stage = _stage(tmp_path)
    layer = stage.layers[0]
    rgb, _ = render_master(stage, layer)
    indices, palette = _median_cut(rgb, 255)
    assert len(palette) < 200, len(palette)
    emitted = indices + 1
    assert int(emitted.min()) >= 1
    assert int(emitted.max()) <= 255


# ------------------------------------------------- determinism

def test_m2g_determinism(tmp_path):
    path, stage = _stage(tmp_path)
    layer = stage.layers[0]
    a = build_scene(stage.seed, layer.width, layer.height, layer.regions, W)
    b = build_scene(stage.seed, layer.width, layer.height, layer.regions, W)
    assert [(o.x0, o.y0, o.x1, o.y1, o.kind, o.height) for o in a.objects] == \
           [(o.x0, o.y0, o.x1, o.y1, o.kind, o.height) for o in b.objects]
    ra = render_scene(a, CARD_SHEAR)
    rb = render_scene(b, CARD_SHEAR)
    assert np.array_equal(ra, rb)
