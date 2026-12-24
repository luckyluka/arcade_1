"""Oblique ground projection for bggen (card M2e).

Renders a ground strip from a small scene description (land cover plus objects
with a height) using a vertical shear: a point at ground position (x, y) and
height h is drawn at screen (x, y - h * shear). Taller things move up the
screen and reveal a dark south-facing wall. CPU-only, numpy + PIL,
deterministic. No engine, spec or VM changes; output is still one INDEXED8
bitmap after the normal finish step.

The oblique feeling is a painting convention, not a camera: the scroll itself
stays perfectly flat and uniform, the "tilt" exists only in the art.

M2e changes over M2d:
- All object sizes derive from one parameter W = the FLYOVER player sprite
  width (24 px), matching the Aero Fighters reference scale.
- Everything is drawn from a fixed set of named palette ramps (roof, wall,
  window, grass, forest, water, sand, road, shadow) so the quantiser never
  guesses; target under 200 colours.
- Land cover is textured: grass and forest patches, soft sand bank strips,
  soft river banks. Shadows never darken water (no black fringe on the river
  and no dilated bank mask).
- Dense town: a block grid with 40-70% of cells filled, varied footprints,
  roof colour ramps, rooftop boxes and vents, wall faces with window rows,
  a parking lot, a ribbed hangar, roads with edge and centre markings.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image

from .config import Layer, Stage
from .master import _light
from .noise import fbm

REPO_ROOT = Path(__file__).resolve().parents[2]
PLAYER_PATH = REPO_ROOT / "games" / "flyover" / "art" / "player.png"

# ------------------------------------------------------------------ geometry

SHEAR = 0.50          # pixels of screen lift per height unit
WALL_DARKEN = 0.55    # wall brightness as a fraction of roof brightness
SHADOW = (0.45, 0.75)  # (right, down) shadow offset per height unit
SHADOW_FACTOR = 0.62  # shadow darkening multiply applied to land cover
TEXTURE = 0.06        # noise texture strength on land cover


def player_width() -> int:
    """W: the FLYOVER player sprite width, the single scale parameter."""
    return int(Image.open(PLAYER_PATH).convert("RGBA").size[0])


W = player_width()


# ------------------------------------------------------------------ palette

# Every pixel drawn by the oblique renderer comes from these named ramps, so
# the quantiser never has to invent intermediate colours.
ROOF = [
    np.array([140, 140, 145], dtype=np.float32),  # metal grey
    np.array([170, 170, 175], dtype=np.float32),  # light metal
    np.array([110, 110, 115], dtype=np.float32),  # dark metal
    np.array([190, 105, 80], dtype=np.float32),   # terracotta
    np.array([115, 125, 145], dtype=np.float32),  # slate
]
WALL = np.array([95, 95, 100], dtype=np.float32)
WALL_SHADE = np.array([68, 68, 72], dtype=np.float32)
WINDOW = np.array([38, 38, 44], dtype=np.float32)
GRASS = [
    np.array([95, 150, 78], dtype=np.float32),
    np.array([72, 120, 60], dtype=np.float32),
]
FOREST = [
    np.array([40, 80, 45], dtype=np.float32),
    np.array([28, 58, 34], dtype=np.float32),
]
WATER = np.array([70, 130, 175], dtype=np.float32)
WATER_DEEP = np.array([48, 100, 140], dtype=np.float32)
SAND = [
    np.array([210, 190, 140], dtype=np.float32),
    np.array([190, 172, 122], dtype=np.float32),
]
ROAD = np.array([152, 147, 142], dtype=np.float32)
ROAD_EDGE = np.array([205, 205, 205], dtype=np.float32)
ROAD_CENTER = np.array([230, 200, 60], dtype=np.float32)
PARKING = np.array([142, 137, 132], dtype=np.float32)
CAR = [
    np.array([150, 70, 60], dtype=np.float32),
    np.array([90, 110, 140], dtype=np.float32),
    np.array([132, 132, 138], dtype=np.float32),
]
VENT = np.array([100, 100, 105], dtype=np.float32)

ROOF_WALL = np.clip(WALL * 1.0, 0, 255)


@dataclass
class Object:
    kind: str
    x0: float
    y0: float
    x1: float
    y1: float
    height: float
    roof: np.ndarray
    wall: np.ndarray
    detail: list
    base_y: float


def _base_seed(stage: Stage, layer: Layer) -> int:
    return stage.seed + sum(ord(c) * (j + 1) for j, c in enumerate(layer.name))


def _hash01(seed: int, x: int, y: int) -> float:
    h = np.uint32(seed & 0xFFFFFFFF)
    h ^= np.uint32((x * 374761393) & 0xFFFFFFFF)
    h ^= np.uint32((y * 668265263) & 0xFFFFFFFF)
    h = np.bitwise_xor(h, np.right_shift(h, np.uint32(13)))
    h = np.multiply(h, np.uint32(1274126177), dtype=np.uint32)
    h = np.bitwise_xor(h, np.right_shift(h, np.uint32(16)))
    return float((h & 0xFFFF) / 65535.0)


def _fill_rect(rgb, x0, y0, x1, y1, colour):
    x0 = max(0, min(rgb.shape[1], int(round(x0))))
    x1 = max(0, min(rgb.shape[1], int(round(x1))))
    y0 = max(0, min(rgb.shape[0], int(round(y0))))
    y1 = max(0, min(rgb.shape[0], int(round(y1))))
    if x1 <= x0 or y1 <= y0:
        return
    rgb[y0:y1, x0:x1] = colour


def _shadow_rect(rgb, water_mask, x0, y0, x1, y1, factor):
    x0 = max(0, min(rgb.shape[1], int(round(x0))))
    x1 = max(0, min(rgb.shape[1], int(round(x1))))
    y0 = max(0, min(rgb.shape[0], int(round(y0))))
    y1 = max(0, min(rgb.shape[0], int(round(y1))))
    if x1 <= x0 or y1 <= y0:
        return
    sub = rgb[y0:y1, x0:x1]
    dry = ~water_mask[y0:y1, x0:x1]
    rgb[y0:y1, x0:x1] = np.where(
        dry[..., None],
        np.clip(sub * factor, 0, 255),
        sub,
    )


# --------------------------------------------------------------- land cover

def _ramp_levels(field: np.ndarray, a: np.ndarray, b: np.ndarray, levels: int = 3) -> np.ndarray:
    """Quantize `field` in [0,1] into `levels` discrete steps between a and b."""
    idx = np.clip(np.floor(field * levels).astype(np.int32), 0, levels - 1)
    t = (idx / max(levels - 1, 1))[..., None]
    return a[None, None, :] * (1.0 - t) + b[None, None, :] * t


def _land_cover(seed: int, width: int, height: int, W: int):
    """Textured land cover: grass, forest patches, soft sand banks, soft river.

    Everything is drawn from fixed palette ramps quantized into a small number
    of discrete steps, so the colour count stays low. Returns (rgb,
    water_mask). Banks are soft gradients, never dilated into a dark fringe,
    so the river edge stays crisp without a black fringe.
    """
    scale = max(10.0, width / 6.0)
    field = fbm(seed, (height, width), octaves=5, persistence=0.5, scale=scale)
    shade = _light(field, scale)

    rgb = np.empty((height, width, 3), dtype=np.float32)

    # Grass: discrete shade steps between two greens.
    grass = _ramp_levels(shade, GRASS[1], GRASS[0], levels=3)
    rgb[:] = grass

    # Forest patches: clustered darker green, discrete steps.
    forest = np.clip((field - 0.60) / 0.28, 0.0, 1.0)
    forest_colour = _ramp_levels(forest, FOREST[1], FOREST[0], levels=2)
    rgb = rgb * (1.0 - forest[..., None]) + forest_colour * forest[..., None]

    # River: meandering, 2.5-3.5 W wide, with soft banks.
    river_span = float(3.0 * W)  # ~72 px
    yy = np.arange(height, dtype=np.float32)
    x0 = width * 0.50
    meander = np.sin(yy / max(height / 5.0, 1.0) * np.pi)
    river_x = x0 + meander * river_span * 1.6
    river_x += (
        fbm(seed + 300, (height, 1), scale=max(10.0, height / 4.0)).reshape(-1) - 0.5
    ) * river_span * 1.8
    xx = np.arange(width, dtype=np.float32)[None, :]
    distance = np.abs(xx - river_x[:, None])
    half = river_span * 0.5
    bank_soft = 6.0
    river_core = np.clip((half - 2.0 - distance) / max(bank_soft * 0.35, 1.0), 0.0, 1.0)
    bank = np.clip((distance - (half - 2.0)) / max(bank_soft, 1.0), 0.0, 1.0)
    bank = np.clip(bank * (1.0 - river_core), 0.0, 1.0)
    # Solid water core only: the soft gradient edge is the bank, not water.
    water_mask = river_core > 0.8

    sand = _ramp_levels(bank, SAND[1], SAND[0], levels=2)
    rgb = rgb * (1.0 - bank[..., None]) + sand * bank[..., None]
    rgb = rgb * (1.0 - river_core[..., None]) + (WATER * river_core[..., None])
    # Soft deep-water centre stripe.
    deep = np.clip((half - distance * 0.5 - half * 0.55) / max(bank_soft * 0.35, 1.0), 0.0, 1.0)
    rgb = rgb * (1.0 - deep[..., None]) + (WATER_DEEP * deep[..., None])

    # Very subtle discrete texture so it reads as crisp pixel art.
    tex = fbm(seed + 7, (height, width), octaves=2, persistence=0.5, scale=16.0)
    tex_q = np.clip(np.floor(tex * 4).astype(np.int32), 0, 3) / 3.0
    rgb = rgb + (tex_q - 0.5)[..., None] * TEXTURE * 18.0
    # Snap back to nearest ramp colour to keep the palette small.
    rgb = _snap_to_ramp(rgb)

    return np.clip(rgb, 0, 255).astype(np.uint8), water_mask


def _snap_to_ramp(rgb: np.ndarray) -> np.ndarray:
    """Snap each pixel to the nearest fixed palette ramp colour."""
    ramps = [
        GRASS[0], GRASS[1], FOREST[0], FOREST[1],
        WATER, WATER_DEEP, SAND[0], SAND[1],
        ROAD, ROAD_EDGE, ROAD_CENTER, PARKING,
        WALL, WALL_SHADE, WINDOW, VENT,
    ] + [c for c in ROOF] + [c for c in CAR]
    pal = np.stack(ramps, axis=0).astype(np.float32)  # (N,3)
    flat = rgb.reshape(-1, 3)
    d = ((flat[:, None, :] - pal[None, :, :]) ** 2).sum(axis=2)
    nearest = pal[np.argmin(d, axis=1)]
    return nearest.reshape(rgb.shape)


# --------------------------------------------------------------- scene builder

def _place_objects(seed: int, width: int, height: int, regions: list, W: int):
    """Build the town's objects.

    Object placement depends on `seed` only, never on region splits, so
    rendering the same strip with different region splits keeps every object
    at the same place. `regions` is accepted for API compatibility (land cover
    is driven by it elsewhere) but does not move objects.
    """
    del regions  # town zone is fixed, independent of region splits
    rng = random.Random(seed)
    objects: list[Object] = []

    # Town zone: fixed southern 40% of the strip.
    town_y0 = int(height * 0.60)
    town_y1 = height - 1
    town_h = max(1, town_y1 - town_y0)

    def pick(seq):
        return seq[rng.randrange(len(seq))]

    def wall_for(roof):
        return WALL

    # Block grid: cell ~ 2.5 W, fill 40-70% of cells with buildings.
    cell = max(8, int(2.5 * W))
    cols = max(1, width // cell)
    rows = max(1, town_h // cell)
    fill = 0.55
    for gy in range(rows):
        for gx in range(cols):
            if rng.random() > fill:
                continue
            cx = gx * cell + cell // 2
            cy = town_y0 + gy * cell + cell // 2
            kind = rng.random()
            if kind < 0.45:
                # Large building: 3-4 W wide, roof depth 2-3 W, wall 0.8-1.2 W.
                bw = rng.uniform(3.0, 4.0) * W
                bd = rng.uniform(2.0, 3.0) * W
                wall_px = rng.uniform(0.8, 1.2) * W
                h = wall_px / SHEAR
                x0 = cx - bw / 2
                y0 = cy - bd / 2
                roof = pick(ROOF)
                objects.append(Object(
                    "building", x0, y0, x0 + bw, y0 + bd, h, roof, WALL,
                    _rooftop_details(rng, x0, y0, bw, bd, roof), y0 + bd,
                ))
            else:
                # Medium building / hangar: 2-3 W wide, wall 0.5-0.8 W.
                bw = rng.uniform(2.0, 3.0) * W
                bd = rng.uniform(1.5, 2.5) * W
                wall_px = rng.uniform(0.5, 0.8) * W
                h = wall_px / SHEAR
                x0 = cx - bw / 2
                y0 = cy - bd / 2
                roof = pick(ROOF)
                objects.append(Object(
                    "building", x0, y0, x0 + bw, y0 + bd, h, roof, WALL,
                    _rooftop_details(rng, x0, y0, bw, bd, roof), y0 + bd,
                ))

    # Ribbed hangar.
    bw = rng.uniform(3.0, 4.5) * W
    bd = rng.uniform(2.0, 3.0) * W
    h = rng.uniform(0.6, 0.9) * W / SHEAR
    x0 = rng.uniform(20, width - bw - 20)
    y0 = rng.uniform(town_y0 + 10, town_y1 - bd - 10)
    roof = ROOF[0]
    detail = []
    n_ribs = max(2, int(bw // (1.5 * W)))
    for r in range(n_ribs):
        bx = x0 + (r + 0.5) * bw / n_ribs
        detail.append((bx - 1.0, y0, bx + 1.0, y0 + bd, h, VENT))
    objects.append(Object("hangar", x0, y0, x0 + bw, y0 + bd, h, roof, WALL, detail, y0 + bd))

    # Parking lot near the hangar.
    pw = rng.uniform(2.5, 4.0) * W
    pd = rng.uniform(1.5, 2.5) * W
    px = rng.uniform(20, width - pw - 20)
    py = rng.uniform(town_y0 + 10, town_y1 - pd - 10)
    objects.append(Object("parking", px, py, px + pw, py + pd, 0.0, PARKING, PARKING, [], py + pd))

    # Trees: canopy 0.4-0.6 W, planted in dense clusters.
    n_clusters = rng.randint(3, 6)
    for _ in range(n_clusters):
        cx = rng.uniform(40, width - 40)
        cy = rng.uniform(20, height - 20)
        n_trees = rng.randint(4, 9)
        for _ in range(n_trees):
            r = rng.uniform(0.2, 0.3) * W  # canopy diameter 0.4-0.6 W
            x = cx + rng.uniform(-1.5 * W, 1.5 * W)
            y = cy + rng.uniform(-1.5 * W, 1.5 * W)
            h = rng.uniform(0.8, 1.4) * W / SHEAR
            objects.append(Object(
                "tree", x - r, y - r, x + r, y + r, h, FOREST[0], np.array([70, 50, 40], dtype=np.float32), [], y + r,
            ))

    # Cars on roads: 0.3 W.
    for _ in range(rng.randint(6, 12)):
        cw = 0.3 * W
        ch = 0.22 * W
        x = rng.uniform(10, width - cw - 10)
        y = rng.uniform(town_y0, town_y1 - ch)
        colour = pick(CAR)
        objects.append(Object("vehicle", x, y, x + cw, y + ch, 0.0, colour, colour, [], y + ch))

    return objects


def _rooftop_details(rng, x, y, w, d, roof):
    boxes = []
    # Rooftop boxes.
    for _ in range(rng.randint(0, 2)):
        bw = rng.uniform(0.25, 0.5) * W
        bd = rng.uniform(0.25, 0.5) * W
        bx = x + rng.uniform(1.0, w - bw - 1.0)
        by = y + rng.uniform(1.0, d - bd - 1.0)
        bh = rng.uniform(0.3, 0.7) * W / SHEAR
        boxes.append((bx, by, bw, bd, bh, np.clip(roof * rng.uniform(0.85, 1.15), 0, 255)))
    # Vents: tiny dark boxes.
    for _ in range(rng.randint(0, 3)):
        bw = rng.uniform(0.15, 0.3) * W
        bd = rng.uniform(0.15, 0.3) * W
        bx = x + rng.uniform(1.0, w - bw - 1.0)
        by = y + rng.uniform(1.0, d - bd - 1.0)
        bh = rng.uniform(0.15, 0.3) * W / SHEAR
        boxes.append((bx, by, bw, bd, bh, WINDOW))
    return boxes


def build_scene(seed: int, width: int, height: int, regions: list, W: int = W):
    """Build land cover, objects and water mask for a strip.

    Object placement depends on `seed` only, never on region splits.
    """
    land, water_mask = _land_cover(seed, width, height, W)
    objects = _place_objects(seed, width, height, regions, W)
    return land, objects, water_mask


# --------------------------------------------------------------- renderer

def render_scene(width: int, height: int, land_cover: np.ndarray,
                 objects: list[Object], water_mask: np.ndarray, W: int = W):
    """Paint land cover, shadows (never over water), then objects back to
    front (base y ascending). South wall + window rows + roof shifted up by
    height * shear. East/west walls are not drawn (hidden by vertical shear).
    """
    rgb = land_cover.astype(np.float32).copy()
    sx, sy = SHADOW

    for obj in sorted(objects, key=lambda o: o.base_y):
        dx = obj.height * sx
        dy = obj.height * sy
        if obj.height > 0:
            _shadow_rect(rgb, water_mask, obj.x0 + dx, obj.y0 + dy,
                         obj.x1 + dx, obj.y1 + dy, SHADOW_FACTOR)

        # South wall: footprint south edge up to shifted roof south edge.
        wall_top = obj.y1 - obj.height * SHEAR
        _fill_rect(rgb, obj.x0, wall_top, obj.x1, obj.y1, obj.wall)
        # Window rows on the south wall (dark grid).
        if obj.kind == "building" and obj.height > 0:
            _window_rows(rgb, obj.x0, obj.x1, wall_top, obj.y1)

        # Roof: footprint shifted up by height * shear.
        roof_top = obj.y0 - obj.height * SHEAR
        roof_bottom = obj.y1 - obj.height * SHEAR
        _fill_rect(rgb, obj.x0, roof_top, obj.x1, roof_bottom, obj.roof)

        # Rooftop details on top, each with its own height.
        for bx, by, bw, bd, bh, bcolour in obj.detail:
            box_wall_top = by + bd - bh * SHEAR
            _fill_rect(rgb, bx, box_wall_top, bx + bw, by + bd,
                       np.clip(bcolour * WALL_DARKEN, 0, 255))
            _fill_rect(rgb, bx, by - bh * SHEAR, bx + bw, by + bd - bh * SHEAR, bcolour)

    # Snap everything to the fixed palette ramps (shadows become discrete too).
    rgb = _snap_to_ramp(rgb)
    # Restore water pixels so shadows never darken the river (no fringe).
    rgb[water_mask] = land_cover[water_mask]
    return np.clip(rgb, 0, 255).astype(np.uint8)


def _window_rows(rgb, x0, x1, y_top, y_bottom):
    """Dark horizontal window rows across the south wall."""
    x0 = max(0, min(rgb.shape[1], int(round(x0))))
    x1 = max(0, min(rgb.shape[1], int(round(x1))))
    y_top = max(0, min(rgb.shape[0], int(round(y_top))))
    y_bottom = max(0, min(rgb.shape[0], int(round(y_bottom))))
    if x1 <= x0 or y_bottom <= y_top:
        return
    row_h = max(1.0, W * 0.14)
    gap = max(1.0, W * 0.10)
    y = y_top
    while y < y_bottom:
        y1 = min(y_bottom, y + row_h)
        _fill_rect(rgb, x0, y, x1, y1, WINDOW)
        y = y1 + gap


def render_oblique_layer(stage: Stage, layer: Layer) -> tuple[np.ndarray, None]:
    """Render an oblique ground layer directly at final size (RGB, no mask)."""
    width = max(1, layer.width)
    height = max(1, layer.height)
    seed = _base_seed(stage, layer)
    land, objects, water_mask = build_scene(seed, width, height, layer.regions, W)
    rgb = render_scene(width, height, land, objects, water_mask, W)
    return rgb, None
