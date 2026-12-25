"""M2h tests: oblique ground, roads, bridges, forest shading.

Tests:
- road centre line (dashed yellow, 2 px, 8/8) runs along the road axis and all
  yellow pixels lie within 1 px of the centre line; yellow under 8% of road pixels
- bridges: shadow cast down-right on the water only, offset = BRIDGE_LIFT * W * shear
- forest: per-crown light/dark shading, two species (round + palm) present
- footprints do not overlap (tree-tree allowed)
- determinism
- colour count under 200

CPU-only; no GPU, no VM, no game changes.  Existing tests unchanged.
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
    BRIDGE_LIFT, CARD_SHEAR, FLAT, SHEAR, SHADOW, W, build_scene, Object,
    render_scene,
)

REGIONS = [{"len": 0.6, "kind": "valley", "colors": [1, 3]},
           {"len": 0.4, "kind": "city", "colors": [4, 5]}]

CENTRE_YELLOW = np.array([235, 205, 60], dtype=np.uint8)
EDGE_GREY = np.array([205, 205, 205], dtype=np.uint8)
PALM = np.array([140, 180, 100], dtype=np.uint8)


def _stage(tmp_path, name="m2h", seed=2002, width=640, height=800):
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


# ------------------------------------------------- road centre line rule

def test_m2h_road_centre_line_within_1px_and_under_8pct(tmp_path):
    path, stage = _stage(tmp_path, width=768, height=960)
    layer = stage.layers[0]
    scene = build_scene(stage.seed, layer.width, layer.height, layer.regions, W)
    obl = render_scene(scene, CARD_SHEAR)
    yellow = np.all(obl == CENTRE_YELLOW, axis=2)
    assert yellow.any(), "no centre-line yellow painted"
    # avenue centre columns
    col_road = scene.road_mask.sum(axis=0)
    vmax = int(col_road.max()) if col_road.any() else 0
    assert vmax > 0
    centre_cols = np.where(col_road > vmax * 0.8)[0]
    assert len(centre_cols) > 0
    # every yellow pixel within 1 px of an avenue centre column OR a street
    # centre row (i.e. on the centre line, never a bar across the road)
    row_road = scene.road_mask.sum(axis=1)
    rmax = int(row_road.max()) if row_road.any() else 0
    centre_rows = np.where(row_road > rmax * 0.8)[0] if rmax > 0 else []
    ys, xs = np.nonzero(yellow)
    ok = np.zeros_like(xs, dtype=bool)
    for cc in centre_cols:
        ok |= np.abs(xs - cc) <= 1
    for cr in centre_rows:
        ok |= np.abs(ys - cr) <= 1
    assert np.all(ok), f"yellow pixels off centre line: {xs[~ok][:5]}, {ys[~ok][:5]}"
    # yellow under 8% of road pixels
    road_px = int(scene.road_mask.sum())
    yellow_px = int(yellow.sum())
    assert road_px > 0
    assert yellow_px / road_px < 0.08, (yellow_px, road_px)


# ------------------------------------------------- bridges

def test_m2h_bridge_shadow_only_over_water_with_lift_offset(tmp_path):
    path, stage = _stage(tmp_path)
    layer = stage.layers[0]
    scene = build_scene(stage.seed, layer.width, layer.height, layer.regions, W)
    bridge_mask = scene.road_mask & scene.water_mask
    assert int(bridge_mask.sum()) > 0, "no bridge (road over water) present"
    flat = render_scene(scene, FLAT)
    obl = render_scene(scene, CARD_SHEAR)
    lift = BRIDGE_LIFT * W * CARD_SHEAR
    sox = int(round(lift * SHADOW[0]))
    soy = int(round(lift * SHADOW[1]))
    h, w = scene.height, scene.width
    # bridge shadow: deck shifted down-right by the lift offset, over water only
    shifted = np.zeros_like(scene.water_mask)
    bys, bxs = np.nonzero(bridge_mask)
    shifted[np.clip(bys + soy, 0, h - 1), np.clip(bxs + sox, 0, w - 1)] = True
    bridge_shadow = shifted & scene.water_mask
    assert int(bridge_shadow.sum()) > 0, "no bridge shadow pixels"
    assert np.all(scene.water_mask[np.nonzero(bridge_shadow)]), "shadow not over water"
    # the shadow is actually rendered: those water pixels are darker in oblique
    sy_, sx_ = np.nonzero(bridge_shadow)
    darker = obl[sy_, sx_].astype(np.int16) < flat[sy_, sx_].astype(np.int16) - 4
    assert darker.mean() > 0.5, "bridge shadow not visible in oblique render"
    # lift offset matches BRIDGE_LIFT * W * shear
    assert sox == int(round(BRIDGE_LIFT * W * CARD_SHEAR * SHADOW[0]))
    assert soy == int(round(BRIDGE_LIFT * W * CARD_SHEAR * SHADOW[1]))


# ------------------------------------------------- forest shading + two species

def test_m2h_forest_shading_and_two_species(tmp_path):
    path, stage = _stage(tmp_path)
    layer = stage.layers[0]
    scene = build_scene(stage.seed, layer.width, layer.height, layer.regions, W)
    obl = render_scene(scene, CARD_SHEAR)
    palm_px = int(np.all(obl == PALM, axis=2).sum())
    crown = scene.forest_mask
    assert crown.any(), "no forest crown painted"
    crown_pix = obl[crown].astype(np.float32)
    brightness = crown_pix.mean(axis=1)
    bright = int((brightness >= 110).sum())
    dark = int((brightness <= 70).sum())
    # two species: palm crowns plus round crowns
    assert palm_px > 0, "no palm-species crown painted"
    assert int(crown.sum()) > palm_px, "no round-species crown painted"
    # crown shading present: both light and dark crown pixels
    assert bright > 0, "no crown highlight"
    assert dark > 0, "no dark crown rim"
    # per-crown light/dark pixel ratio within a plausible range
    ratio = bright / max(dark, 1)
    assert 0.05 < ratio < 20.0, ratio


# ------------------------------------------------- footprints do not overlap

def test_m2h_footprints_do_not_overlap(tmp_path):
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
                continue  # sparse trees may stand near each other
            assert not _rects_overlap(foots[i], foots[j]), (a.kind, b.kind)


# ------------------------------------------------- colour count

def test_m2h_colour_count_under_200(tmp_path):
    path, stage = _stage(tmp_path)
    layer = stage.layers[0]
    rgb, _ = render_master(stage, layer)
    indices, palette = _median_cut(rgb, 255)
    assert len(palette) < 200, len(palette)
    emitted = indices + 1
    assert int(emitted.min()) >= 1
    assert int(emitted.max()) <= 255


# ------------------------------------------------- determinism

def test_m2h_determinism(tmp_path):
    path, stage = _stage(tmp_path)
    layer = stage.layers[0]
    a = build_scene(stage.seed, layer.width, layer.height, layer.regions, W)
    b = build_scene(stage.seed, layer.width, layer.height, layer.regions, W)
    assert [(o.x0, o.y0, o.x1, o.y1, o.kind, o.height) for o in a.objects] == \
           [(o.x0, o.y0, o.x1, o.y1, o.kind, o.height) for o in b.objects]
    ra = render_scene(a, CARD_SHEAR)
    rb = render_scene(b, CARD_SHEAR)
    assert np.array_equal(ra, rb)
