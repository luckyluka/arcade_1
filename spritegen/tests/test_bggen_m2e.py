"""M2e tests: oblique ground, second pass at reference scale.

Tests the fixed-palette, W-scaled oblique renderer:
- no dark pixels outside shadow along the river edge (no river fringe),
- building widths / walls within the W-based reference ranges,
- colour count under 200 from the fixed palette,
- determinism.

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
    CAR, FOREST, SAND, SHEAR, W, WALL, WATER, WATER_DEEP, build_scene,
    render_scene,
)

REGIONS = [{"len": 0.6, "kind": "valley", "colors": [1, 3]},
           {"len": 0.4, "kind": "city", "colors": [4, 5]}]


def _stage(tmp_path, name="m2e", seed=2002):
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


# ------------------------------------------------------- river fringe / bank

def test_m2e_no_river_fringe_shadows_never_darken_water(tmp_path):
    path, stage = _stage(tmp_path)
    layer = stage.layers[0]
    land, objects, water_mask = build_scene(stage.seed, layer.width,
                                            layer.height, layer.regions, W)
    rgb = render_scene(layer.width, layer.height, land, objects,
                       water_mask, W)
    # Water pixels must be untouched by shadow (equal to land cover water).
    assert np.array_equal(rgb[water_mask], land[water_mask])
    # Water colours present are only the fixed water ramps (no darkened fringe).
    water_px = rgb[water_mask].reshape(-1, 3)
    ok = (np.all(water_px == WATER, axis=1) |
          np.all(water_px == WATER_DEEP, axis=1))
    assert bool(ok.all()), "water edge contains non-ramp / darkened pixels"


def test_m2e_bank_not_diluted_into_dark(tmp_path):
    """The soft bank strip beside the river stays sand-coloured, with no
    darkened (shadow) fringe dilated into it."""
    path, stage = _stage(tmp_path)
    layer = stage.layers[0]
    land, objects, water_mask = build_scene(stage.seed, layer.width,
                                            layer.height, layer.regions, W)
    rgb = render_scene(layer.width, layer.height, land, objects,
                       water_mask, W)

    def dilate(mask):
        m = mask.copy()
        d = m.copy()
        d[1:] |= m[:-1]; d[:-1] |= m[1:]
        d[:, 1:] |= m[:, :-1]; d[:, :-1] |= m[:, 1:]
        return d

    bank = dilate(water_mask) & ~water_mask  # one-pixel bank ring
    if bank.any():
        bank_px = rgb[bank].reshape(-1, 3).astype(np.float64)
        # No near-black fringe dilated into the bank edge.
        near_black = np.all(bank_px < 40, axis=1)
        assert not bool(near_black.any()), "black fringe on the river bank"
        # Bank edge stays bright (sand), not darkened like a shadow.
        assert float(bank_px.mean()) > 100.0, float(bank_px.mean())


# ------------------------------------------------------- sizes in W

def test_m2e_building_widths_and_walls_in_w_ranges(tmp_path):
    path, stage = _stage(tmp_path)
    layer = stage.layers[0]
    _, objects, _ = build_scene(stage.seed, layer.width, layer.height,
                                layer.regions, W)
    found = {"building": False, "hangar": False}
    for obj in objects:
        if obj.kind in ("building", "hangar"):
            found[obj.kind] = True
            w_px = obj.x1 - obj.x0
            wall_px = obj.height * SHEAR
            w_ratio = w_px / W
            wall_ratio = wall_px / W
            assert 2.0 <= w_ratio <= 4.0, (obj.kind, w_ratio)
            assert 0.5 <= wall_ratio <= 1.2, (obj.kind, wall_ratio)
    assert found["building"]
    assert found["hangar"]


def test_m2e_car_scale_in_w(tmp_path):
    path, stage = _stage(tmp_path)
    layer = stage.layers[0]
    _, objects, _ = build_scene(stage.seed, layer.width, layer.height,
                                layer.regions, W)
    cars = [o for o in objects if o.kind == "vehicle"]
    assert cars, "no cars placed"
    for c in cars:
        cw = (c.x1 - c.x0) / W
        assert 0.25 <= cw <= 0.35, cw  # 0.3 W cars


# ------------------------------------------------------- colour count

def test_m2e_colour_count_under_200(tmp_path):
    path, stage = _stage(tmp_path)
    layer = stage.layers[0]
    rgb, _ = render_master(stage, layer)
    indices, palette = _median_cut(rgb, 255)
    assert len(palette) < 200, len(palette)
    emitted = indices + 1
    assert int(emitted.min()) >= 1
    assert int(emitted.max()) <= 255


# ------------------------------------------------------- determinism

def test_m2e_determinism(tmp_path):
    path, stage = _stage(tmp_path)
    layer = stage.layers[0]
    a, _, _ = build_scene(stage.seed, layer.width, layer.height,
                          layer.regions, W)
    b, _, _ = build_scene(stage.seed, layer.width, layer.height,
                          layer.regions, W)
    assert np.array_equal(a, b)
    ra, _ = render_master(stage, layer)
    path2, stage2 = _stage(tmp_path, name="m2e2")
    rb, _ = render_master(stage2, stage2.layers[0])
    assert np.array_equal(ra, rb)
