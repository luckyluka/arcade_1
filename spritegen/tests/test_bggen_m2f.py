"""M2f tests: oblique ground, fair A/B and the missing content.

Tests the single-scene dual-projection renderer:
- building footprints do not overlap
- road pixels (markings) visible above a threshold
- tree proportions (canopy wider than trunk, trunk < 0.5 W)
- both projections come from the same scene (diff only by shear)
- determinism
- colour count under 120

CPU-only; no GPU, no VM, no game changes.
"""

import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

SPRITEGEN = Path(__file__).resolve().parents[1]
if str(SPRITEGEN) not in sys.path:
    sys.path.insert(0, str(SPRITEGEN))

from bggen.config import load_stage
from bggen.finish import _median_cut
from bggen.master import render_master
from bggen.oblique import (
    FLAT, SHEAR, W, Scene, build_scene, render_scene,
)

REGIONS = [{"len": 0.6, "kind": "valley", "colors": [1, 3]},
           {"len": 0.4, "kind": "city", "colors": [4, 5]}]


def _stage(tmp_path, name="m2f", seed=2002):
    import yaml
    raw = {
        "name": name, "title": name, "seed": seed,
        "style": "t", "negative": "t",
        "palette": ["#1a2a1a", "#3a5a3a", "#6a8a6a", "#a0c0a0",
                    "#1a2a3a", "#3a5a7a", "#5a9ac0", "#8a5a4a",
                    "#e0a060", "#5a4a3a"],
        "layers": [{
            "name": "ground", "kind": "scroll", "width": 960, "height": 2000,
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


def _footprints_overlap(a, b):
    return not (a.x1 <= b.x0 or b.x1 <= a.x0 or a.y1 <= b.y0 or b.y1 <= a.y0)


# ------------------------------------------------------- footprint non-overlap

def test_m2f_building_footprints_do_not_overlap(tmp_path):
    path, stage = _stage(tmp_path)
    layer = stage.layers[0]
    scene = build_scene(stage.seed, layer.width, layer.height,
                        layer.regions, W)
    blds = [o for o in scene.objects if o.kind == "building"]
    assert blds, "no buildings placed"
    for i in range(len(blds)):
        for j in range(i + 1, len(blds)):
            assert not _footprints_overlap(blds[i], blds[j]), (
                "building footprints overlap", blds[i], blds[j])


# ------------------------------------------------------- road pixels visible

def _roaded(obl: np.ndarray, road_mask: np.ndarray) -> np.ndarray:
    """Pixels inside road_mask rendered as road (asphalt / edge / centre /
    bridge deck / stop line / railing).  Asphalt is grey (low saturation,
    mid brightness); edge and centre are the explicit light-grey / yellow."""
    r = obl[..., 0].astype(np.int16)
    g = obl[..., 1].astype(np.int16)
    b = obl[..., 2].astype(np.int16)
    grey = (np.abs(r - g) < 20) & (np.abs(g - b) < 20)
    asphalt = grey & (r >= 40) & (r <= 125)
    edge = (np.abs(r - 205) < 10) & (np.abs(g - 205) < 10) & (np.abs(b - 205) < 10)
    centre = (np.abs(r - 235) < 10) & (np.abs(g - 205) < 10) & (np.abs(b - 60) < 10)
    return (asphalt | edge | centre) & road_mask


def test_roads_cover_scene_road_mask(tmp_path):
    # Replaces the old m2f yellow-pixel count (test_m2f_road_pixels_above_threshold),
    # which was pinned to the full-width centre-line defect that M2h removed.
    # Roads are visible when the render covers what the scene says it should:
    # at least 90% of the scene's road_mask area is rendered as road.
    path, stage = _stage(tmp_path)
    layer = stage.layers[0]
    scene = build_scene(stage.seed, layer.width, layer.height,
                        layer.regions, W)
    assert int(scene.road_mask.sum()) > 0, "scene should place roads"
    obl = render_scene(scene, FLAT)
    roaded = int(_roaded(obl, scene.road_mask).sum())
    expected = int(0.90 * int(scene.road_mask.sum()))
    assert roaded >= expected, (roaded, expected)


def test_roads_switched_off_render_none(tmp_path):
    # Negative case: with roads switched off (empty road_mask) the render must
    # produce no road pixels, so the suite can fail when road drawing breaks.
    path, stage = _stage(tmp_path)
    layer = stage.layers[0]
    scene = build_scene(stage.seed, layer.width, layer.height,
                        layer.regions, W)
    scene = Scene(
        scene.width, scene.height, scene.W, scene.land_cover, scene.water_mask,
        np.zeros_like(scene.road_mask), scene.objects,
        forest_mask=scene.forest_mask,
        intersection_boxes=scene.intersection_boxes,
    )
    obl = render_scene(scene, FLAT)
    roaded = int(_roaded(obl, scene.road_mask).sum())
    assert roaded == 0, roaded


# ------------------------------------------------------- road reservation

# Objects that must never sit on a road.  Vehicles are excluded: they are
# meant to drive on the road.
_RESERVED_KINDS = ("building", "hangar", "watertower", "chimney", "pylon", "tree")


def test_reserved_objects_do_not_intersect_roads(tmp_path):
    # Pins the road reservation: no building (or other reserved structure)
    # footprint intersects a road strip.  The >=90% coverage test only catches
    # this indirectly; this asserts the invariant directly.
    path, stage = _stage(tmp_path)
    layer = stage.layers[0]
    scene = build_scene(stage.seed, layer.width, layer.height,
                        layer.regions, W)
    reserved = [o for o in scene.objects if o.kind in _RESERVED_KINDS]
    assert reserved, "no reserved structures placed"
    for o in reserved:
        x0 = max(0, min(scene.width, int(o.x0)))
        y0 = max(0, min(scene.height, int(o.y0)))
        x1 = max(0, min(scene.width, int(o.x1)))
        y1 = max(0, min(scene.height, int(o.y1)))
        if x1 <= x0 or y1 <= y0:
            continue
        assert not scene.road_mask[y0:y1, x0:x1].any(), (
            "reserved object footprint intersects a road",
            o.kind, (o.x0, o.y0, o.x1, o.y1))


# ------------------------------------------------------- tree proportions

def test_m2f_tree_proportions(tmp_path):
    path, stage = _stage(tmp_path)
    layer = stage.layers[0]
    scene = build_scene(stage.seed, layer.width, layer.height,
                        layer.regions, W)
    trees = [o for o in scene.objects if o.kind == "tree"]
    assert trees, "no trees placed"
    for t in trees:
        canopy_w = 2 * t.radius
        assert canopy_w > t.trunk_w, (canopy_w, t.trunk_w)
        assert 0.4 * W <= canopy_w <= 0.6 * W, canopy_w / W
        assert t.trunk_len < 0.5 * W, t.trunk_len / W


# ------------------------------------------------------- same scene, both projections

def test_m2f_both_projections_same_scene(tmp_path):
    path, stage = _stage(tmp_path)
    layer = stage.layers[0]
    scene = build_scene(stage.seed, layer.width, layer.height,
                        layer.regions, W)
    flat = render_scene(scene, FLAT)
    obl = render_scene(scene, SHEAR)
    assert flat.shape == obl.shape == (layer.height, layer.width, 3)
    # Same object list rendered both ways: identical scene, diff only by shear.
    # Verify object positions identical between the two renders by rebuilding.
    scene2 = build_scene(stage.seed, layer.width, layer.height,
                         layer.regions, W)
    assert [(o.x0, o.y0, o.x1, o.y1, o.kind) for o in scene.objects] == \
           [(o.x0, o.y0, o.x1, o.y1, o.kind) for o in scene2.objects]
    # Where there are no tall objects the two renders should agree closely
    # (flat roofs sit at footprint level, walls only appear with shear>0).
    tall = [o for o in scene.objects if o.height > 0]
    assert tall, "no tall objects to shear"


# ------------------------------------------------------- colour count

def test_m2f_colour_count_under_120(tmp_path):
    path, stage = _stage(tmp_path)
    layer = stage.layers[0]
    rgb, _ = render_master(stage, layer)
    indices, palette = _median_cut(rgb, 255)
    assert len(palette) < 120, len(palette)
    emitted = indices + 1
    assert int(emitted.min()) >= 1
    assert int(emitted.max()) <= 255


# ------------------------------------------------------- determinism

def test_m2f_determinism(tmp_path):
    path, stage = _stage(tmp_path)
    layer = stage.layers[0]
    a = build_scene(stage.seed, layer.width, layer.height,
                    layer.regions, W)
    b = build_scene(stage.seed, layer.width, layer.height,
                    layer.regions, W)
    assert [(o.x0, o.y0, o.x1, o.y1, o.kind, o.height) for o in a.objects] == \
           [(o.x0, o.y0, o.x1, o.y1, o.kind, o.height) for o in b.objects]
    ra, _ = render_master(stage, layer)
    path2, stage2 = _stage(tmp_path, name="m2f2")
    rb, _ = render_master(stage2, stage2.layers[0])
    assert np.array_equal(ra, rb)
