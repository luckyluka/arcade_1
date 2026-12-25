"""Oblique ground projection for bggen (card M2h).

Single scene rendered twice: shear = 0 (flat) and shear > 0 (oblique).
Includes roads with dashed centre lines, bridges over the river, shaded
forest with a second palm species, and tall structures.

CPU-only, numpy + PIL, deterministic.  No engine, spec or VM changes;
output is still one INDEXED8 bitmap after the normal finish step.

The oblique feeling is a painting convention, not a camera: the scroll
stays perfectly flat and uniform, the "tilt" exists only in the art.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from PIL import Image

from .config import Layer, Stage
from .noise import fbm

REPO_ROOT = Path(__file__).resolve().parents[2]
PLAYER_PATH = REPO_ROOT / "games" / "flyover" / "art" / "player.png"

# ------------------------------------------------------------------ geometry

SHEAR = 0.50          # module shear (kept so existing tests are unaffected)
FLAT = 0.0            # shear for the flat half
CARD_SHEAR = 0.70     # M2h card / layer default shear
WALL_DARKEN = 0.55    # wall brightness as a fraction of roof brightness
SHADOW = (0.45, 0.75)  # (right, down) shadow offset per height unit
SHADOW_FACTOR = 0.62  # shadow darkening multiply applied to land/roads
TEXTURE = 0.05        # light dithering strength on land cover
TOWN_FRACTION = 0.60  # town sits in the southern 40% of the strip
BRIDGE_LIFT = 0.30    # bridge shadow offset = BRIDGE_LIFT * W * shear

STREET_W_FRAC = 0.80   # street width as fraction of W
BLOCK_PITCH_FRAC = 5.0  # block pitch as fraction of W


def player_width() -> int:
    """W: the FLYOVER player sprite width, the single scale parameter."""
    return int(Image.open(PLAYER_PATH).convert("RGBA").size[0])


W = player_width()


# ------------------------------------------------------------------ palette

# All explicit ramp colours.  Every pixel in both renders is either one of
# these or a shadow-snapped neighbour, so the total stays under ~140.


def _lerp(a, b, t):
    return a + (b - a) * t


def _ramp(start, end, n):
    """n discrete colours interpolating from start to end (inclusive)."""
    out = []
    for i in range(n):
        t = i / max(n - 1, 1)
        out.append(_lerp(np.array(start, dtype=np.float32),
                         np.array(end, dtype=np.float32), t))
    return out


PALETTE = []
# forest: 8 dark->lit greens
PALETTE += _ramp([14, 30, 18], [80, 140, 85], 8)
# grass: 8 light greens
PALETTE += _ramp([85, 135, 70], [140, 190, 105], 8)
# water: 6 blues
PALETTE += _ramp([30, 72, 115], [105, 165, 205], 6)
# sand: 6 tans
PALETTE += _ramp([172, 152, 102], [228, 207, 158], 6)
# asphalt road: two tones (5 greys + 1 second tone)
PALETTE += _ramp([52, 52, 58], [110, 108, 104], 5)
PALETTE.append(np.array([72, 70, 76], dtype=np.float32))  # asphalt tone 2
# road edge line: 1 light grey
PALETTE.append(np.array([205, 205, 205], dtype=np.float32))
# road centre line: 1 yellow
PALETTE.append(np.array([235, 205, 60], dtype=np.float32))
# railing: 1 dark grey
PALETTE.append(np.array([45, 45, 48], dtype=np.float32))
# runway / taxiway: 2 greys
PALETTE.append(np.array([150, 150, 155], dtype=np.float32))
PALETTE.append(np.array([245, 245, 245], dtype=np.float32))
# roofs: 4 hues x 3 tones = 12
for base in ([140, 140, 145], [190, 105, 80], [115, 125, 145], [170, 170, 175]):
    PALETTE += _ramp(np.array(base) * 0.75, np.array(base), 3)
# walls: 8
PALETTE += _ramp([60, 60, 64], [105, 105, 110], 8)
# windows / door: 3 dark
PALETTE.append(np.array([34, 34, 40], dtype=np.float32))
PALETTE.append(np.array([22, 22, 28], dtype=np.float32))
PALETTE.append(np.array([70, 50, 45], dtype=np.float32))
# cars: 3 colours x 2 tones = 6
for base in ([150, 70, 60], [90, 110, 140], [132, 132, 138]):
    PALETTE += _ramp(np.array(base) * 0.8, np.array(base), 2)
# parking lot: 2
PALETTE += _ramp([128, 123, 118], [150, 145, 140], 2)
# trunk / vent / pylon / chimney metal
PALETTE.append(np.array([70, 50, 40], dtype=np.float32))   # trunk
PALETTE.append(np.array([100, 100, 105], dtype=np.float32))  # vent
PALETTE.append(np.array([160, 160, 165], dtype=np.float32))  # metal
PALETTE.append(np.array([130, 130, 135], dtype=np.float32))  # pylon
# chimney brick + water-tower red + cliff
PALETTE.append(np.array([170, 90, 80], dtype=np.float32))   # chimney brick
PALETTE.append(np.array([190, 70, 70], dtype=np.float32))   # water-tower red
PALETTE.append(np.array([100, 85, 75], dtype=np.float32))   # cliff
# bank / sand step
PALETTE.append(np.array([140, 124, 84], dtype=np.float32))
# crown shading: dark rim, mid, highlight + palm
PALETTE.append(np.array([18, 42, 26], dtype=np.float32))    # crown dark rim
PALETTE.append(np.array([105, 175, 115], dtype=np.float32)) # crown highlight
PALETTE.append(np.array([140, 180, 100], dtype=np.float32)) # palm crown

PAL = np.stack(PALETTE, axis=0).astype(np.float32)  # (N,3)
N_PAL = PAL.shape[0]


def snap_to_palette(rgb: np.ndarray) -> np.ndarray:
    """Snap every pixel to the nearest explicit palette colour (uint8)."""
    h, w, _ = rgb.shape
    flat = rgb.reshape(-1, 3).astype(np.float32)
    out = np.empty_like(flat)
    CHUNK = 4096
    for s in range(0, flat.shape[0], CHUNK):
        chunk = flat[s:s + CHUNK]
        d = ((chunk[:, None, :] - PAL[None, :, :]) ** 2).sum(axis=2)
        out[s:s + CHUNK] = PAL[np.argmin(d, axis=1)]
    return np.clip(out, 0, 255).astype(np.uint8).reshape(h, w, 3)


# ------------------------------------------------------------------ helpers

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


def _circle_mask(cx, cy, r, h, w):
    yy, xx = np.mgrid[0:h, 0:w]
    return (xx - cx) ** 2 + (yy - cy) ** 2 <= r ** 2


def _rects_overlap(a, b):
    """True if axis-aligned rects a=(x0,y0,x1,y1) and b overlap (strictly)."""
    return not (a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1])


def _region_spans(regions, height):
    """Row spans (y0, y1) per region kind; region 0 sits at the BOTTOM."""
    spans = []
    cumulative = 0.0
    for region in regions:
        rlen = float(region["len"]) if isinstance(region, dict) else float(region.len)
        rkind = region["kind"] if isinstance(region, dict) else region.kind
        lo = cumulative
        cumulative += rlen
        hi = cumulative
        top = height - int(round(hi * height))
        bottom = height - int(round(lo * height))
        bottom = max(top + 1, min(height, bottom))
        top = min(bottom - 1, max(0, top))
        spans.append((rkind, top, bottom))
    return spans


# ------------------------------------------------------------------ land cover

def _land_cover(seed: int, width: int, height: int, W: int,
                period_y: int | None = None):
    """Textured land cover: per-crown shaded forest (round + palm species),
    grass clearings, sand banks, a meandering river with a stepped darker
    cliff on the south bank, and crown shadows cast down-right.

    Returns (rgb, water_mask, forest_mask).  When `period_y` is set the field
    and river are periodic with that period so the result tiles vertically."""
    rng = random.Random(seed)
    scale = max(10.0, width / 6.0)
    field = fbm(seed, (height, width), octaves=5, persistence=0.5, scale=scale,
                periodic_y=period_y is not None, period_y=period_y)
    shade = _light(field, scale)  # 0..1 lighting

    yy, xx = np.mgrid[0:height, 0:width]

    # Base: grass clearings with light dithering.
    noise = fbm(seed + 11, (height, width), octaves=2, persistence=0.5, scale=20.0,
                periodic_y=period_y is not None, period_y=period_y)
    grass_tone = np.clip(shade * 0.8 + noise * 0.2, 0.0, 1.0)
    rgb = _lerp(np.array([85, 135, 70], dtype=np.float32),
                np.array([140, 190, 105], dtype=np.float32),
                grass_tone[..., None])

    # River: meandering, 3.0 W wide, with soft sand banks.
    water_mask = np.zeros((height, width), dtype=bool)
    river_span = float(3.0 * W)
    yf = np.arange(height, dtype=np.float32)
    xc = width * 0.50
    if period_y:
        # Whole meander cycles over the period so the river reaches the wrap
        # at the same x with the same slope (no kink at the loop seam).
        meander = np.sin(yf / period_y * 2.0 * np.pi * 2.0)
    else:
        meander = np.sin(yf / max(height / 5.0, 1.0) * np.pi)
    river_x = xc + meander * river_span * 1.6
    river_x += (
        fbm(seed + 300, (height, 1), scale=max(10.0, height / 4.0),
            periodic_y=period_y is not None, period_y=period_y).reshape(-1) - 0.5
    ) * river_span * 1.8
    xf = np.arange(width, dtype=np.float32)[None, :]
    distance = np.abs(xf - river_x[:, None])
    half = river_span * 0.5
    bank_soft = 6.0
    river_core = np.clip((half - 2.0 - distance) / max(bank_soft * 0.35, 1.0), 0.0, 1.0)
    bank = np.clip((distance - (half - 2.0)) / max(bank_soft, 1.0), 0.0, 1.0)
    bank = np.clip(bank * (1.0 - river_core), 0.0, 1.0)
    water_mask = river_core > 0.8

    # Sand banks.
    sand = _lerp(np.array([228, 207, 158], dtype=np.float32),
                 np.array([172, 152, 102], dtype=np.float32),
                 bank[..., None])
    rgb = np.where(water_mask[..., None], rgb,
                   sand * bank[..., None] + rgb * (1.0 - bank[..., None]))
    deep = np.clip((half - distance * 0.5 - half * 0.55) / max(bank_soft * 0.35, 1.0), 0.0, 1.0)
    water_col = _lerp(np.array([30, 72, 115], dtype=np.float32),
                      np.array([105, 165, 205], dtype=np.float32), deep[..., None])
    rgb = np.where(water_mask[..., None], water_col, rgb)
    rgb = np.where((deep > 0.5)[..., None],
                   _lerp(rgb, np.array([48, 100, 140], dtype=np.float32),
                         np.clip((deep - 0.5) * 2.0, 0.0, 1.0)[..., None]),
                   rgb)

    # Bank relief: stepped darker cliff on the south bank of the river.
    edge_dist = np.clip((distance - (half - 2.0)) / max(bank_soft, 1.0), 0.0, 1.0)
    steps = np.floor(edge_dist * 4.0) / 4.0
    cliff_tone = np.clip(1.0 - steps, 0.0, 1.0)
    cliff_col = np.array([100, 85, 75], dtype=np.float32)
    cliff_mask = (edge_dist > 0.0) & (edge_dist < 0.75) & ~water_mask
    rgb = np.where(cliff_mask[..., None],
                   _lerp(rgb, cliff_col, cliff_tone[..., None]), rgb)

    # ---- forest: per-crown shaded crowns, ~15% palm species, crown shadows ----
    forest_mask = np.zeros((height, width), dtype=bool)
    crown_shadow = np.zeros((height, width), dtype=bool)  # pixels under a crown shadow
    non_water = ~water_mask
    cell = 1.75 * W
    fill = 0.85
    crowns = []  # (cx, cy, r, is_palm, base_tone)

    gy = 0.0
    while gy < height:
        gx = 0.0
        while gx < width:
            if rng.random() < fill:
                cx = gx + cell * 0.5 + rng.uniform(-0.35 * cell, 0.35 * cell)
                cy = gy + cell * 0.5 + rng.uniform(-0.35 * cell, 0.35 * cell)
                base_tone = rng.uniform(0.30, 0.70)
                is_palm = rng.random() < 0.15
                for _ in range(rng.randint(4, 7)):
                    r = rng.uniform(0.5, 0.9) * W
                    crowns.append((cx + rng.uniform(-0.35 * W, 0.35 * W),
                                   cy + rng.uniform(-0.35 * W, 0.35 * W),
                                   r, is_palm, base_tone))
            gx += cell
        gy += cell

    dark_rim = np.array([18, 42, 26], dtype=np.float32)
    mid_green = np.array([60, 110, 70], dtype=np.float32)
    highlight = np.array([105, 175, 115], dtype=np.float32)
    palm_col = np.array([140, 180, 100], dtype=np.float32)

    for (cx, cy, r, is_palm, base_tone) in crowns:
        r = max(r, 1.0)
        x0 = int(max(0, np.floor(cx - r))); x1 = int(min(width, np.ceil(cx + r)))
        y0 = int(max(0, np.floor(cy - r))); y1 = int(min(height, np.ceil(cy + r)))
        if x1 <= x0 or y1 <= y0:
            continue
        lx = (xx[y0:y1, x0:x1] - cx) / r
        ly = (yy[y0:y1, x0:x1] - cy) / r
        dist = np.sqrt(lx * lx + ly * ly)
        mx = dist <= 1.0
        if not mx.any():
            continue
        # radial: center bright, edge dark.  directional: top-left bright.
        radial = np.clip(1.0 - dist, 0.0, 1.0)
        direction = np.clip(0.35 - 0.65 * (lx + ly), 0.0, 1.0)
        intensity = np.clip(base_tone * (0.2 + 0.5 * radial + 0.3 * direction), 0.0, 1.0)
        ci = intensity[mx]  # intensity only on crown pixels
        if is_palm:
            base_col = palm_col
        else:
            base_col = mid_green
        col = np.empty((ci.shape[0], 3), dtype=np.float32)
        lo = ci < 0.45
        hi = ~lo
        col[lo] = _lerp(dark_rim, base_col, np.clip(ci[lo] * 2.2, 0, 1)[:, None])
        col[hi] = _lerp(base_col, highlight,
                        np.clip((ci[hi] - 0.45) / 0.55, 0, 1)[:, None])
        fy, fx = np.nonzero(mx)
        rgb[y0 + fy, x0 + fx] = col
        forest_mask[y0 + fy, x0 + fx] = True
        # crown shadow: down-right ellipse, darkens lower crowns and ground
        sh_r = r * 0.9
        sh_cx = cx + 0.45 * r
        sh_cy = cy + 0.45 * r
        sx0 = int(max(0, np.floor(sh_cx - sh_r))); sx1 = int(min(width, np.ceil(sh_cx + sh_r)))
        sy0 = int(max(0, np.floor(sh_cy - sh_r))); sy1 = int(min(height, np.ceil(sh_cy + sh_r)))
        if sx1 <= sx0 or sy1 <= sy0:
            continue
        slx = (xx[sy0:sy1, sx0:sx1] - sh_cx) / sh_r
        sly = (yy[sy0:sy1, sx0:sx1] - sh_cy) / sh_r
        sm = (slx * slx + sly * sly) <= 1.0
        if not sm.any():
            continue
        fsy, fsx = np.nonzero(sm)
        crown_shadow[sy0 + fsy, sx0 + fsx] = True

    # Apply crown shadow as a darkening on top of everything drawn so far.
    rgb = np.where(crown_shadow[..., None], np.clip(rgb * 0.62, 0, 255), rgb)

    # Light dithering on grass/forest so no large flat areas.
    dith = fbm(seed + 21, (height, width), octaves=2, persistence=0.5, scale=14.0,
              periodic_y=period_y is not None, period_y=period_y)
    rgb = rgb + (dith - 0.5)[..., None] * TEXTURE * 14.0

    return np.clip(rgb, 0, 255).astype(np.float32), water_mask, forest_mask

# Override _light to use master's (imported below).  Defined here for clarity
# but the real one is imported from .master at import time.


def _light(height_field, scale):
    gy, gx = np.gradient(height_field)
    gain = scale * 2.0
    return np.clip((-gx - gy) * 0.45 * gain + 0.5, 0.0, 1.0)


# ------------------------------------------------------------------ scene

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
    detail: list = field(default_factory=list)
    base_y: float = 0.0
    radius: float = 0.0
    trunk_len: float = 0.0
    trunk_w: float = 0.0
    trunk_colour: np.ndarray = None
    canopy_colour: np.ndarray = None


@dataclass
class Scene:
    width: int
    height: int
    W: int
    land_cover: np.ndarray
    water_mask: np.ndarray
    road_mask: np.ndarray
    objects: list
    forest_mask: np.ndarray = None
    intersection_boxes: list = None
    period_y: int | None = None


def _build_scene_periodic_tall(seed: int, width: int, P: int, W: int) -> Scene:
    """Build a P-tall scene that is periodic in y (tiles seamlessly).

    The layout is a grid whose pitch divides P, so every cell and street row
    tiles P exactly and the P boundary falls in a clean margin (no structure
    is cut at the loop seam).  Roads (avenues + horizontal streets), dense
    buildings, water towers/chimneys/pylons, forest, trees and cars are all
    placed within [0, P) with margins at the seam.  Bridges come from road
    crossing water (both periodic).  Land cover is periodic (see _land_cover).
    """
    land, water_mask, forest_mask = _land_cover(seed, width, P, W, period_y=P)

    town_y0 = 0
    town_y1 = P - 1

    street_w = max(2, int(STREET_W_FRAC * W))
    block_pitch = max(8, P // max(2, P // (5 * W)))  # divides P
    # horizontal street rows tile P exactly
    n_streets = max(1, P // max(1, block_pitch))
    street_pitch = P // n_streets

    road_mask = np.zeros((P, width), dtype=bool)
    intersection_boxes: list[tuple[int, int, int, int]] = []

    # vertical avenues (full height) + horizontal streets (periodic rows)
    avenue_pool = list(range(70, width - 70))
    n_avenues = 2 + (seed % 3)
    avenue_rng = random.Random(seed ^ 0xA5E5)
    avenue_x = sorted(avenue_rng.sample(avenue_pool, min(n_avenues, len(avenue_pool))))
    avenue_strips = []
    for ax in avenue_x:
        x0 = max(0, ax - street_w // 2)
        x1 = min(width, ax + street_w // 2)
        road_mask[:, x0:x1] = True
        avenue_strips.append((x0, x1))

    street_strips = []
    sy = 0
    while sy < P:
        y0 = max(0, int(sy - street_w // 2))
        y1 = min(P, int(sy + street_w // 2))
        # Wrap each street row modulo P so the seam is continuous (the row
        # at sy=0 and the row at sy=P-step are the same torus street).
        road_mask[y0:y1, :] = True
        if y0 == 0:
            road_mask[P - (y1 - y0):P, :] = True
        if y1 == P:
            road_mask[0:(y1 - y0), :] = True
        street_strips.append((y0, y1))
        sy += street_pitch

    for (ax0, ax1) in avenue_strips:
        for (sy0, sy1) in street_strips:
            intersection_boxes.append((ax0, sy0, ax1, sy1))

    objects: list[Object] = []
    placed: list[tuple[int, int, int, int]] = []

    def _try_place(x0, y0, bw, bd):
        x0 = int(round(x0)); y0 = int(round(y0))
        x1 = x0 + int(round(bw)); y1 = y0 + int(round(bd))
        if x1 > width or y1 > P:
            return None
        fp = (x0, y0, x1, y1)
        for pf in placed:
            if _rects_overlap(fp, pf):
                return None
        placed.append(fp)
        return fp

    # dense buildings on a grid that tiles P (block_pitch divides P)
    ny = P // block_pitch
    nx = width // block_pitch
    roof_hues = ([140, 140, 145], [190, 105, 80], [115, 125, 145], [170, 170, 175])
    rng = random.Random(seed ^ 0x5EED)
    for by in range(ny):
        for bx in range(nx):
            cx0 = bx * block_pitch
            cy0 = by * block_pitch
            n_bld = 2 + (rng.random() < 0.5)
            for _ in range(n_bld):
                block_w = block_pitch - street_w
                block_h = block_pitch - street_w
                if block_w < 8 or block_h < 8:
                    continue
                bw = min(rng.uniform(1.5, 3.0) * W, block_w * 0.85)
                bd = min(rng.uniform(1.0, 2.2) * W, block_h * 0.85)
                margin = street_w * 0.25
                x0 = cx0 + street_w + margin + rng.uniform(0, max(0, block_w - bw - 2 * margin))
                y0 = cy0 + street_w + margin + rng.uniform(0, max(0, block_h - bd - 2 * margin))
                x0 = max(x0, cx0 + street_w)
                y0 = max(y0, cy0 + street_w)
                fp = _try_place(x0, y0, bw, bd)
                if fp is None:
                    continue
                x0, y0, x1, y1 = fp
                lift = rng.uniform(1.0, 2.0) * W
                h = lift / SHEAR
                base = roof_hues[rng.randrange(len(roof_hues))]
                tone = rng.uniform(0.7, 1.0)
                roof = np.array(base, dtype=np.float32) * tone
                wall = np.clip(roof * WALL_DARKEN, 0, 255)
                objects.append(Object(
                    "building", float(x0), float(y0), float(x1), float(y1), h, roof, wall,
                    _rooftop_details(rng, x0, y0, x1 - x0, y1 - y0, roof, W), float(y1),
                ))

    # water towers / chimneys / pylons (tall structures, periodic grid)
    for _ in range(max(1, (nx * ny) // 6)):
        bw = 0.5 * W; bd = 0.5 * W
        x = rng.uniform(120, width - 120 - bw)
        y = rng.uniform(120, P - 120 - bd)
        if any(_rects_overlap((int(x), int(y), int(x + bw), int(y + bd)), pf) for pf in placed):
            continue
        placed.append((int(x), int(y), int(x + bw), int(y + bd)))
        h = rng.uniform(1.5, 2.0) * W / SHEAR
        objects.append(Object(
            "watertower", x, y, x + bw, y + bd, h,
            np.array([190, 70, 70], dtype=np.float32),
            np.array([160, 160, 165], dtype=np.float32), [], y + bd,
        ))
    for _ in range(max(1, (nx * ny) // 8)):
        bw = 0.35 * W; bd = 0.35 * W
        x = rng.uniform(120, width - 120 - bw)
        y = rng.uniform(120, P - 120 - bd)
        if any(_rects_overlap((int(x), int(y), int(x + bw), int(y + bd)), pf) for pf in placed):
            continue
        placed.append((int(x), int(y), int(x + bw), int(y + bd)))
        h = rng.uniform(1.2, 1.8) * W / SHEAR
        objects.append(Object(
            "chimney", x, y, x + bw, y + bd, h,
            np.array([160, 160, 165], dtype=np.float32),
            np.array([170, 90, 80], dtype=np.float32), [], y + bd,
        ))
    for _ in range(max(1, (nx * ny) // 10)):
        bw = 0.25 * W; bd = 0.25 * W
        x = rng.uniform(60, width - 60 - bw)
        y = rng.uniform(60, P - 60 - bd)
        if any(_rects_overlap((int(x), int(y), int(x + bw), int(y + bd)), pf) for pf in placed):
            continue
        placed.append((int(x), int(y), int(x + bw), int(y + bd)))
        h = rng.uniform(1.4, 2.0) * W / SHEAR
        objects.append(Object(
            "pylon", x, y, x + bw, y + bd, h,
            np.array([130, 130, 135], dtype=np.float32),
            np.array([130, 130, 135], dtype=np.float32), [], y + bd,
        ))

    # sparse trees on grass (periodic, away from the seam margin)
    grass_mask = (~water_mask) & (~forest_mask)
    gy_, gx_ = np.nonzero(grass_mask)
    margin = int(2 * W)
    for _ in range(2 + (seed % 5)):
        if len(gy_) == 0:
            break
        # pick a grass pixel away from the seam
        cand = np.where((gy_ > margin) & (gy_ < P - margin))[0]
        if len(cand) == 0:
            cand = np.arange(len(gy_))
        i = rng.choice(cand)
        cy = int(gy_[i]); cx = int(gx_[i])
        r = rng.uniform(0.2, 0.3) * W
        trunk_len = rng.uniform(0.15, 0.25) * W
        trunk_w = rng.uniform(0.08, 0.14) * W
        h = rng.uniform(0.8, 1.4) * W / SHEAR
        tfp = (int(round(cx - r)), int(round(cy - r)),
               int(round(cx + r)), int(round(cy + r)))
        if any(_rects_overlap(tfp, pf) for pf in placed):
            continue
        placed.append(tfp)
        objects.append(Object(
            "tree", cx - r, cy - r, cx + r, cy + r, h,
            np.array([60, 120, 65], dtype=np.float32),
            np.array([70, 50, 40], dtype=np.float32), [], cy + r,
            radius=r, trunk_len=trunk_len, trunk_w=trunk_w,
            trunk_colour=np.array([70, 50, 40], dtype=np.float32),
            canopy_colour=np.array([40, 90, 50], dtype=np.float32),
        ))

    # cars on roads (within the tiled region, away from the seam)
    n_cars = 8 + (seed % 9)
    cw = 0.3 * W; ch = 0.22 * W
    placed_cars = 0; attempts = 0
    while placed_cars < n_cars and attempts < n_cars * 6:
        attempts += 1
        ys, xs = np.nonzero(road_mask)
        if len(ys) == 0:
            break
        i = rng.randrange(len(ys))
        y = int(ys[i]); x = int(xs[i])
        x = min(max(x, 10), width - int(cw) - 10)
        y = min(max(y, margin), P - int(ch) - margin)
        x1 = x + cw; y1 = y + ch
        if any(_rects_overlap((int(x), int(y), int(x1), int(y1)), pf) for pf in placed):
            continue
        placed.append((int(x), int(y), int(x1), int(y1)))
        base = ([150, 70, 60], [90, 110, 140], [132, 132, 138])[rng.randrange(3)]
        tone = rng.uniform(0.85, 1.0)
        colour = np.array(base, dtype=np.float32) * tone
        objects.append(Object("vehicle", x, y, x1, y1, 0.0,
                              colour, colour, [], y1))
        placed_cars += 1

    # Keep every drawn extent inside a clean margin at the loop seam so the
    # base tiles without clipping: wrap the streets above, and drop any
    # structure whose roof/canopy/shadow would cross [0, P].
    margin = int(3.5 * W)

    def _extent(o: "Object"):
        if o.kind in ("building", "hangar", "watertower", "chimney", "pylon"):
            return o.y0 - o.height * SHEAR, o.y1
        if o.kind == "tree":
            cy = (o.y0 + o.y1) / 2.0
            return cy - o.height * SHEAR, cy + o.radius + o.trunk_len
        return o.y0, o.y1

    objects = [o for o in objects
               if _extent(o)[0] >= margin and _extent(o)[1] <= P - margin]

    return Scene(width, P, W, land, water_mask, road_mask, objects,
                 forest_mask=forest_mask, intersection_boxes=intersection_boxes,
                 period_y=P)


def build_scene(seed: int, width: int, height: int, regions: list, W: int = W,
                period_y: int | None = None) -> Scene:
    """Build one scene: land cover + road network + buildings + trees + cars +
    special structures.  Placement depends on `seed` only.

    When `period_y` is set the result is periodic with that period (tiles
    seamlessly vertically); `height` must be a multiple of `period_y` and the
    scene is the P-tall periodic scene tiled up to `height`."""
    if period_y is not None:
        if height % period_y != 0:
            raise ValueError("height must be a multiple of period_y")
        base = _build_scene_periodic_tall(seed, width, period_y, W)
        n = height // period_y
        if n == 1:
            return base
        land = np.tile(base.land_cover, (n, 1, 1))
        water = np.tile(base.water_mask, (n, 1))
        road = np.tile(base.road_mask, (n, 1))
        forest = (np.tile(base.forest_mask, (n, 1))
                  if base.forest_mask is not None else None)
        objects = list(base.objects)
        boxes = list(base.intersection_boxes or [])
        for t in range(1, n):
            off = t * period_y
            for o in base.objects:
                objects.append(Object(
                    o.kind, o.x0, o.y0 + off, o.x1, o.y1 + off, o.height,
                    o.roof, o.wall, list(o.detail), o.base_y + off,
                    o.radius, o.trunk_len, o.trunk_w, o.trunk_colour, o.canopy_colour))
            for (x0, y0, x1, y1) in (base.intersection_boxes or []):
                boxes.append((x0, y0 + off, x1, y1 + off))
        return Scene(width, height, W, land, water, road, objects,
                     forest_mask=forest, intersection_boxes=boxes,
                     period_y=period_y)
    # ---- non-periodic path (unchanged) ----
    rng = random.Random(seed)
    water_mask = np.zeros((height, width), dtype=bool)
    land, water_mask, forest_mask = _land_cover(seed, width, height, W)

    # Town zone: fixed southern 40% of the strip, independent of region splits.
    town_y0 = int(height * TOWN_FRACTION)
    town_y1 = height - 1

    street_w = max(2, int(STREET_W_FRAC * W))
    block_pitch = max(8, int(BLOCK_PITCH_FRAC * W))
    road_mask = np.zeros((height, width), dtype=bool)

    # ---- irregular street network ---------------------------------------
    # Vertical avenues (full height) + horizontal streets (in town).
    avenue_pool = list(range(70, width - 70))
    n_avenues = rng.randint(2, 4)
    avenue_x = sorted(rng.sample(avenue_pool, min(n_avenues, len(avenue_pool)))) if avenue_pool else []
    avenue_strips = []
    for ax in avenue_x:
        x0 = max(0, ax - street_w // 2)
        x1 = min(width, ax + street_w // 2)
        road_mask[:, x0:x1] = True
        avenue_strips.append((x0, x1))

    sy = float(town_y0 + street_w)
    street_strips = []
    while sy <= town_y1 - street_w:
        if rng.random() < 0.80:
            y0 = max(town_y0, int(sy - street_w // 2))
            y1 = min(town_y1 + 1, int(sy + street_w // 2))
            road_mask[y0:y1, :] = True
            street_strips.append((y0, y1))
        sy += rng.uniform(3.0, 5.2) * W

    # Intersection boxes: where an avenue crosses a street.
    intersection_boxes = []
    for (ax0, ax1) in avenue_strips:
        for (sy0, sy1) in street_strips:
            intersection_boxes.append((ax0, sy0, ax1, sy1))

    objects: list[Object] = []

    # ---- dense town: 2-4 buildings per block, tight spacing -------------
    # Roads are reserved first so buildings never sit in the street.
    placed_footprints: list[tuple[int, int, int, int]] = [
        (x0, 0, x1, height) for (x0, x1) in avenue_strips] + [
        (0, y0, width, y1) for (y0, y1) in street_strips]

    def _try_place(x0f, y0f, bw, bd):
        x0 = int(round(x0f)); y0 = int(round(y0f))
        x1 = x0 + int(round(bw)); y1 = y0 + int(round(bd))
        if x1 > width or y1 > height:
            return None
        fp = (x0, y0, x1, y1)
        for pf in placed_footprints:
            if _rects_overlap(fp, pf):
                return None
        placed_footprints.append(fp)
        return fp

    by = town_y0 + street_w
    while by + block_pitch <= town_y1:
        bx = 0
        while bx + block_pitch <= width:
            n_bld = rng.randint(2, 4)
            for _ in range(n_bld):
                block_w = block_pitch - street_w
                block_h = block_pitch - street_w
                bw = rng.uniform(1.5, 3.0) * W
                bd = rng.uniform(1.0, 2.2) * W
                bw = min(bw, block_w * 0.85)
                bd = min(bd, block_h * 0.85)
                margin = street_w * 0.25
                x0 = bx + street_w + margin + rng.uniform(0, block_w - bw - 2 * margin)
                y0 = by + street_w + margin + rng.uniform(0, block_h - bd - 2 * margin)
                x0 = max(x0, bx + street_w)
                y0 = max(y0, by + street_w)
                fp = _try_place(x0, y0, bw, bd)
                if fp is None:
                    continue
                x0, y0, x1, y1 = fp
                lift = rng.uniform(1.0, 2.0) * W
                h = lift / SHEAR
                roof_hues = ([140, 140, 145], [190, 105, 80], [115, 125, 145], [170, 170, 175])
                base = roof_hues[rng.randrange(len(roof_hues))]
                tone = rng.uniform(0.7, 1.0)
                roof = np.array(base, dtype=np.float32) * tone
                wall = np.clip(roof * WALL_DARKEN, 0, 255)
                objects.append(Object(
                    "building", float(x0), float(y0), float(x1), float(y1), h, roof, wall,
                    _rooftop_details(rng, x0, y0, x1 - x0, y1 - y0, roof, W), float(y1),
                ))
            bx += block_pitch
        by += block_pitch

    # ---- special structures: water tower, chimney, pylons --------------
    for _ in range(rng.randint(1, 2)):
        tw = 0.5 * W
        td = 0.5 * W
        x = rng.uniform(120, width - 120 - tw)
        y = rng.uniform(town_y0 + street_w, town_y1 - td)
        x1 = x + tw; y1 = y + td
        if any(_rects_overlap((int(x), int(y), int(x1), int(y1)), pf) for pf in placed_footprints):
            continue
        placed_footprints.append((int(x), int(y), int(x1), int(y1)))
        h = rng.uniform(1.5, 2.0) * W / SHEAR
        objects.append(Object(
            "watertower", x, y, x1, y1, h,
            np.array([190, 70, 70], dtype=np.float32),
            np.array([160, 160, 165], dtype=np.float32),
            [(x + tw * 0.25, y, x + tw * 0.75, y + td, h * 0.5,
              np.array([160, 160, 165], dtype=np.float32))], y1,
        ))

    for _ in range(rng.randint(1, 2)):
        cw = 0.35 * W
        cd = 0.35 * W
        x = rng.uniform(120, width - 120 - cw)
        y = rng.uniform(town_y0 + street_w, town_y1 - cd)
        x1 = x + cw; y1 = y + cd
        if any(_rects_overlap((int(x), int(y), int(x1), int(y1)), pf) for pf in placed_footprints):
            continue
        placed_footprints.append((int(x), int(y), int(x1), int(y1)))
        h = rng.uniform(1.2, 1.8) * W / SHEAR
        objects.append(Object(
            "chimney", x, y, x1, y1, h,
            np.array([160, 160, 165], dtype=np.float32),
            np.array([170, 90, 80], dtype=np.float32), [], y1,
        ))

    for _ in range(rng.randint(2, 4)):
        pw = 0.25 * W
        pd = 0.25 * W
        x = rng.uniform(60, width - 60 - pw)
        y = rng.uniform(town_y0 + street_w, town_y1 - pd)
        x1 = x + pw; y1 = y + pd
        if any(_rects_overlap((int(x), int(y), int(x1), int(y1)), pf) for pf in placed_footprints):
            continue
        placed_footprints.append((int(x), int(y), int(x1), int(y1)))
        h = rng.uniform(1.4, 2.0) * W / SHEAR
        objects.append(Object(
            "pylon", x, y, x1, y1, h,
            np.array([130, 130, 135], dtype=np.float32),
            np.array([130, 130, 135], dtype=np.float32), [], y1,
        ))

    # ---- ribbed hangar in a block --------------------------------------
    by = town_y0 + street_w
    placed_hangar = False
    while by + block_pitch <= town_y1 and not placed_hangar:
        bx = 0
        while bx + block_pitch <= width and not placed_hangar:
            if rng.random() < 0.5:
                bw = rng.uniform(3.5, 5.5) * W
                bd = rng.uniform(2.5, 4.0) * W
                block_w = block_pitch - street_w
                block_h = block_pitch - street_w
                if bw < block_w * 0.9 and bd < block_h * 0.9:
                    x0 = bx + street_w + rng.uniform(0, block_w - bw)
                    y0 = by + street_w + rng.uniform(0, block_h - bd)
                    x1 = x0 + bw; y1 = y0 + bd
                    if any(_rects_overlap((int(x0), int(y0), int(x1), int(y1)), pf) for pf in placed_footprints):
                        bx += block_pitch
                        continue
                    placed_footprints.append((int(x0), int(y0), int(x1), int(y1)))
                    h = rng.uniform(1.0, 1.6) * W / SHEAR
                    detail = []
                    n_ribs = max(3, int(bw // (1.25 * W)))
                    for r in range(n_ribs):
                        ribx = x0 + (r + 0.5) * bw / n_ribs
                        detail.append((ribx - 1.0, y0, ribx + 1.0, y0 + bd, h,
                                       np.array([100, 100, 105], dtype=np.float32)))
                    door_w = 1.6 * W
                    door_x = x0 + bw * 0.35
                    detail.append((door_x, y0, door_x + door_w, y0 + bd, h,
                                   np.array([70, 50, 45], dtype=np.float32)))
                    objects.append(Object("hangar", x0, y0, x1, y1, h,
                                          np.array([140, 140, 145], dtype=np.float32) * 0.85,
                                          np.array([95, 95, 100], dtype=np.float32), detail, y1))
                    placed_hangar = True
            bx += block_pitch
        by += block_pitch

    # ---- runway next to hangar ----------------------------------------
    if any(o.kind == "hangar" for o in objects):
        rw = 1.4 * W
        ry = town_y1 - int(2.2 * W)
        rx0 = int(width * 0.10)
        rx1 = int(width * 0.90)
        road_mask[ry:ry + int(rw), rx0:rx1] = True

    # ---- sparse edge/sparse trees with trunks (on grass, not forest) ---
    grass_mask = (~water_mask) & (~forest_mask)
    grass_ys, grass_xs = np.nonzero(grass_mask)
    n_sparse_trees = rng.randint(2, 6)
    for _ in range(n_sparse_trees):
        if len(grass_ys) == 0:
            break
        i = rng.randrange(len(grass_ys))
        cy = int(grass_ys[i]); cx = int(grass_xs[i])
        r = rng.uniform(0.2, 0.3) * W
        trunk_len = rng.uniform(0.15, 0.25) * W
        trunk_w = rng.uniform(0.08, 0.14) * W
        h = rng.uniform(0.8, 1.4) * W / SHEAR
        tfp = (int(round(cx - r)), int(round(cy - r)),
               int(round(cx + r)), int(round(cy + r)))
        if any(_rects_overlap(tfp, pf) for pf in placed_footprints):
            continue
        placed_footprints.append(tfp)
        objects.append(Object(
            "tree", cx - r, cy - r, cx + r, cy + r, h,
            np.array([60, 120, 65], dtype=np.float32),
            np.array([70, 50, 40], dtype=np.float32), [], cy + r,
            radius=r, trunk_len=trunk_len, trunk_w=trunk_w,
            trunk_colour=np.array([70, 50, 40], dtype=np.float32),
            canopy_colour=np.array([40, 90, 50], dtype=np.float32),
        ))

    # ---- cars on roads: clear 0.3 W rectangles -------------------------
    n_cars = rng.randint(8, 16)
    cw = 0.3 * W
    ch = 0.22 * W
    placed_cars = 0
    attempts = 0
    while placed_cars < n_cars and attempts < n_cars * 6:
        attempts += 1
        ys, xs = np.nonzero(road_mask)
        if len(ys) == 0:
            break
        i = rng.randrange(len(ys))
        y = int(ys[i]); x = int(xs[i])
        x = min(max(x, 10), width - int(cw) - 10)
        y = min(max(y, town_y0), town_y1 - int(ch))
        x1 = x + cw; y1 = y + ch
        if any(_rects_overlap((int(x), int(y), int(x1), int(y1)), pf) for pf in placed_footprints):
            continue
        placed_footprints.append((int(x), int(y), int(x1), int(y1)))
        base = ([150, 70, 60], [90, 110, 140], [132, 132, 138])[rng.randrange(3)]
        tone = rng.uniform(0.85, 1.0)
        colour = np.array(base, dtype=np.float32) * tone
        objects.append(Object("vehicle", x, y, x1, y1, 0.0,
                              colour, colour, [], y1))
        placed_cars += 1

    return Scene(width, height, W, land, water_mask, road_mask, objects,
                 forest_mask=forest_mask, intersection_boxes=intersection_boxes)


def _rooftop_details(rng, x, y, w, d, roof, W):
    boxes = []
    for _ in range(rng.randint(0, 2)):
        bw = rng.uniform(0.25, 0.5) * W
        bd = rng.uniform(0.25, 0.5) * W
        bx = x + rng.uniform(1.0, w - bw - 1.0)
        by = y + rng.uniform(1.0, d - bd - 1.0)
        bh = rng.uniform(0.3, 0.7) * W / SHEAR
        boxes.append((bx, by, bw, bd, bh,
                      np.clip(roof * rng.uniform(0.85, 1.15), 0, 255)))
    for _ in range(rng.randint(0, 3)):
        bw = rng.uniform(0.15, 0.3) * W
        bd = rng.uniform(0.15, 0.3) * W
        bx = x + rng.uniform(1.0, w - bw - 1.0)
        by = y + rng.uniform(1.0, d - bd - 1.0)
        bh = rng.uniform(0.15, 0.3) * W / SHEAR
        boxes.append((bx, by, bw, bd, bh,
                      np.array([34, 34, 40], dtype=np.float32)))
    return boxes


# ------------------------------------------------------------------ renderer

def _road_markings(rgb, road_mask, intersection_boxes, W):
    """Two-tone asphalt, edge lines (1-2 px light grey), dashed centre line
    (2 px wide, 8 px dashes / 8 px gaps) running ALONG the road axis, never
    across it, and no markings inside intersection boxes.  Optional stop
    lines at intersection edges."""
    h, w = road_mask.shape
    # two-tone asphalt base
    noise = fbm(12345, (h, w), octaves=2, persistence=0.5, scale=max(8.0, w / 4.0))
    a1 = np.array([82, 80, 86], dtype=np.float32)
    a2 = np.array([100, 98, 104], dtype=np.float32)
    asphalt = _lerp(a1, a2, np.clip(noise, 0, 1)[..., None])
    rgb[road_mask] = asphalt

    # edge lines: border of road (1 px light grey), excluded from intersection boxes
    inner = np.zeros_like(road_mask)
    inner[1:-1, 1:-1] = (
        road_mask[2:, 1:-1] & road_mask[:-2, 1:-1] &
        road_mask[1:-1, 2:] & road_mask[1:-1, :-2])
    border = road_mask & ~inner
    for (x0, y0, x1, y1) in intersection_boxes:
        border[max(0, y0):min(h, y1), max(0, x0):min(w, x1)] = False
    rgb[border] = np.array([205, 205, 205], dtype=np.float32)

    # centre line: dashed yellow along the road axis, not in intersection boxes
    step = int(8.0)          # 8 px dash
    gap = int(8.0)           # 8 px gap
    period = step + gap
    half_w = max(1, street_w_px := max(2, int(0.8 * W)) // 2)

    def _dash_line(fixed, lo, hi, along_axis, is_vertical):
        """Draw yellow dashes along `along_axis` coordinate in [lo, hi]."""
        ys = np.arange(lo, hi + 1)
        xs = np.arange(0, w)
        dash = ((ys % period) < step)
        if is_vertical:
            # vertical avenue: centre column fixed, dash along y
            for cx in (fixed - 1, fixed):
                if 0 <= cx < w:
                    col = rgb[lo:hi + 1, cx].copy()
                    col[dash] = np.array([235, 205, 60], dtype=np.float32)
                    rgb[lo:hi + 1, cx] = col
        else:
            # horizontal street: centre row fixed, dash along x
            for cy in (fixed - 1, fixed):
                if 0 <= cy < h:
                    row = rgb[cy, lo:hi + 1].copy()
                    row[dash] = np.array([235, 205, 60], dtype=np.float32)
                    rgb[cy, lo:hi + 1] = row

    # vertical avenues: centre column, full height, skip intersection boxes
    col_road = road_mask.sum(axis=0)
    vmax = int(col_road.max()) if col_road.any() else 0
    if vmax > 0:
        for cx in np.where(col_road > vmax * 0.8)[0]:
            runs = np.where(road_mask[:, cx])[0]
            if len(runs) == 0:
                continue
            y0, y1 = int(runs[0]), int(runs[-1])
            # split the run at intersection boxes
            segs = [(y0, y1)]
            for (bx0, by0, bx1, by1) in intersection_boxes:
                if bx0 <= cx < bx1:
                    new_segs = []
                    for (s0, s1) in segs:
                        if by1 <= s0 or by0 >= s1:
                            new_segs.append((s0, s1))
                        else:
                            if s0 < by0:
                                new_segs.append((s0, by0))
                            if by1 < s1:
                                new_segs.append((by1, s1))
                    segs = new_segs
            for (s0, s1) in segs:
                _dash_line(cx, s0, s1, None, True)

    # horizontal streets: centre row, skip intersection boxes
    row_road = road_mask.sum(axis=1)
    rmax = int(row_road.max()) if row_road.any() else 0
    if rmax > 0:
        for cy in np.where(row_road > rmax * 0.8)[0]:
            runs = np.where(road_mask[cy, :])[0]
            if len(runs) == 0:
                continue
            x0, x1 = int(runs[0]), int(runs[-1])
            segs = [(x0, x1)]
            for (bx0, by0, bx1, by1) in intersection_boxes:
                if by0 <= cy < by1:
                    new_segs = []
                    for (s0, s1) in segs:
                        if bx1 <= s0 or bx0 >= s1:
                            new_segs.append((s0, s1))
                        else:
                            if s0 < bx0:
                                new_segs.append((s0, bx0))
                            if bx1 < s1:
                                new_segs.append((bx1, s1))
                    segs = new_segs
            for (s0, s1) in segs:
                _dash_line(cy, s0, s1, None, False)

    # stop lines: short dark line across each road at intersection edges
    stop_col = np.array([90, 90, 96], dtype=np.float32)
    for (bx0, by0, bx1, by1) in intersection_boxes:
        # across vertical avenues at the street's north/south edge
        for (ax0, ax1) in avenue_strips_closure():
            pass  # placeholder, handled below
    return rgb


# avenue strips needed for stop lines; recompute via closure
_avenue_strips_cache = []


def avenue_strips_closure():
    return _avenue_strips_cache


def _draw_stop_lines(rgb, road_mask, intersection_boxes, avenue_strips, street_strips, W, h, w):
    stop_col = np.array([90, 90, 96], dtype=np.float32)
    line_thickness = 2
    # across each avenue at the north/south edge of each crossing street
    for (ax0, ax1) in avenue_strips:
        for (sy0, sy1) in street_strips:
            # stop line just north of the box (across the avenue)
            y_stop = max(0, sy0 - 1)
            _fill_rect(rgb, ax0, y_stop - line_thickness // 2, ax1,
                       y_stop + line_thickness // 2 + 1, stop_col)
            y_stop = min(h - 1, sy1)
            _fill_rect(rgb, ax0, y_stop - line_thickness // 2, ax1,
                       y_stop + line_thickness // 2 + 1, stop_col)
    # across each street at the west/east edge of each crossing avenue
    for (sy0, sy1) in street_strips:
        for (ax0, ax1) in avenue_strips:
            x_stop = max(0, ax0 - 1)
            _fill_rect(rgb, x_stop - line_thickness // 2, sy0,
                       x_stop + line_thickness // 2 + 1, sy1, stop_col)
            x_stop = min(w - 1, ax1)
            _fill_rect(rgb, x_stop - line_thickness // 2, sy0,
                       x_stop + line_thickness // 2 + 1, sy1, stop_col)
    return rgb


def _shadow_rect(rgb, water_mask, x0, y0, x1, y1, factor):
    x0 = max(0, min(rgb.shape[1], int(round(x0))))
    x1 = max(0, min(rgb.shape[1], int(round(x1))))
    y0 = max(0, min(rgb.shape[0], int(round(y0))))
    y1 = max(0, min(rgb.shape[0], int(round(y1))))
    if x1 <= x0 or y1 <= y0:
        return
    sub = rgb[y0:y1, x0:x1]
    dry = ~water_mask[y0:y1, x0:x1]
    rgb[y0:y1, x0:x1] = np.where(dry[..., None], np.clip(sub * factor, 0, 255), sub)


def _window_rows(rgb, x0, x1, y_top, y_bottom, W):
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
        _fill_rect(rgb, x0, y, x1, y1, np.array([34, 34, 40], dtype=np.float32))
        y = y1 + gap


def _render_scene_impl(scene: Scene, shear: float) -> np.ndarray:
    """Paint the scene with the given shear.  shear=0 -> flat roofs, no walls.
    Returns uint8 RGB already snapped to the explicit palette."""
    W = scene.W
    h, w = scene.height, scene.width
    rgb = scene.land_cover.copy()
    sx, sy = SHADOW
    lift = BRIDGE_LIFT * W * shear  # bridge deck lift / shadow offset
    boxes = scene.intersection_boxes or []

    # ---- roads: asphalt + edge + centre lines --------------------------
    noise = fbm(12345, (h, w), octaves=2, persistence=0.5, scale=max(8.0, w / 4.0),
                periodic_y=scene.period_y is not None, period_y=scene.period_y)
    a1 = np.array([82, 80, 86], dtype=np.float32)
    a2 = np.array([100, 98, 104], dtype=np.float32)
    asphalt = _lerp(a1, a2, np.clip(noise, 0, 1)[..., None])
    rgb[scene.road_mask] = asphalt[scene.road_mask]

    # bridge deck: lighter asphalt where road crosses water
    bridge_mask = scene.road_mask & scene.water_mask
    deck_col = np.array([110, 108, 114], dtype=np.float32)  # lighter deck
    rgb[bridge_mask] = deck_col

    # edge lines (light grey), excluded from intersection boxes
    rm = scene.road_mask
    if scene.period_y is not None:
        # cyclic in y so the loop seam is a normal interior row (non-cyclic
        # shifts would treat y=0/height-1 as edges and break the tile);
        # x stays non-cyclic (the loop axis is y).
        up = np.roll(rm, 1, axis=0)
        down = np.roll(rm, -1, axis=0)
        left = np.zeros_like(rm); left[:, 1:] = rm[:, :-1]
        right = np.zeros_like(rm); right[:, :-1] = rm[:, 1:]
        inner = up & down & left & right
    else:
        inner = np.zeros_like(rm)
        inner[1:-1, 1:-1] = (
            rm[2:, 1:-1] & rm[:-2, 1:-1] &
            rm[1:-1, 2:] & rm[1:-1, :-2])
    border = rm & ~inner
    for (x0, y0, x1, y1) in boxes:
        border[max(0, y0):min(h, y1), max(0, x0):min(w, x1)] = False
    rgb[border] = np.array([205, 205, 205], dtype=np.float32)

    # centre line: dashed yellow along the road axis, not in intersection boxes
    step = 8
    gap = 8
    period = step + gap

    # centre line: dashed yellow along the road axis, not in intersection boxes.
    # Drawn only on the centre column(s) of each avenue / street strip, never
    # across the road.
    step = 8
    gap = 8
    period = step + gap
    centre_yellow = np.array([235, 205, 60], dtype=np.float32)

    def _draw_centre_on_line(fixed, lo, hi, is_vertical):
        segs = [(lo, hi)]
        for (bx0, by0, bx1, by1) in boxes:
            if is_vertical:
                hit = bx0 <= fixed < bx1
            else:
                hit = by0 <= fixed < by1
            if not hit:
                continue
            new_segs = []
            for (s0, s1) in segs:
                if by1 <= s0 or by0 >= s1:
                    new_segs.append((s0, s1))
                else:
                    if s0 < by0:
                        new_segs.append((s0, by0))
                    if by1 < s1:
                        new_segs.append((by1, s1))
            segs = new_segs
        for (s0, s1) in segs:
            if s1 <= s0:
                continue
            if is_vertical:
                ys = np.arange(s0, s1 + 1)
                # Dash phase must repeat at the loop seam: anchor it to period_y
                # when the scene is periodic (absolute ys % 16 would not tile if
                # period_y is not a multiple of the dash period).
                if scene.period_y is not None:
                    dash = ((ys % scene.period_y) % period) < step
                else:
                    dash = (ys % period) < step
                for ccx in (fixed - 1, fixed):
                    if 0 <= ccx < w:
                        col = rgb[s0:s1 + 1, ccx].copy()
                        col[dash] = centre_yellow
                        rgb[s0:s1 + 1, ccx] = col
            else:
                xs = np.arange(s0, s1 + 1)
                dash = (xs % period) < step
                for ccy in (fixed - 1, fixed):
                    if 0 <= ccy < h:
                        row = rgb[ccy, s0:s1 + 1].copy()
                        row[dash] = centre_yellow
                        rgb[ccy, s0:s1 + 1] = row

    # vertical avenues: group contiguous road columns, centre line on centre col
    col_road = scene.road_mask.sum(axis=0)
    vmax = int(col_road.max()) if col_road.any() else 0
    if vmax > 0:
        high = col_road > vmax * 0.8
        idx = np.where(high)[0]
        if len(idx):
            for group in np.split(idx, np.where(np.diff(idx) > 1)[0] + 1):
                ccx = int((group[0] + group[-1]) // 2)
                runs = np.where(scene.road_mask[:, ccx])[0]
                if len(runs):
                    _draw_centre_on_line(ccx, int(runs[0]), int(runs[-1]), True)

    # horizontal streets: group contiguous road rows, centre line on centre row
    row_road = scene.road_mask.sum(axis=1)
    rmax = int(row_road.max()) if row_road.any() else 0
    if rmax > 0:
        high = row_road > rmax * 0.8
        idx = np.where(high)[0]
        if len(idx):
            for group in np.split(idx, np.where(np.diff(idx) > 1)[0] + 1):
                ccy = int((group[0] + group[-1]) // 2)
                runs = np.where(scene.road_mask[ccy, :])[0]
                if len(runs):
                    _draw_centre_on_line(ccy, int(runs[0]), int(runs[-1]), False)

    # Stop lines are optional markings and are drawn as absolute rects that
    # would cross the loop seam, so they are skipped on periodic scenes
    # (roads/edge/centre lines/bridges are periodic; stop lines are not).
    street_w = max(2, int(0.8 * W))
    hw = street_w // 2
    avenue_strips = []  # (x0, x1)
    col_road = scene.road_mask.sum(axis=0)
    if col_road.any():
        vmax = int(col_road.max())
        for cx in np.where(col_road > vmax * 0.8)[0]:
            avenue_strips.append((max(0, cx - hw), min(w, cx + hw)))
    street_strips = []  # (y0, y1)
    row_road = scene.road_mask.sum(axis=1)
    if row_road.any():
        rmax = int(row_road.max())
        for cy in np.where(row_road > rmax * 0.8)[0]:
            street_strips.append((max(0, cy - hw), min(h, cy + hw)))
    if scene.period_y is None:
        stop_col = np.array([90, 90, 96], dtype=np.float32)
        t = 2
        for (ax0, ax1) in avenue_strips:
            for (sy0, sy1) in street_strips:
                _fill_rect(rgb, ax0, max(0, sy0 - t - 1), ax1, sy0, stop_col)     # north
                _fill_rect(rgb, ax0, sy1, ax1, min(h, sy1 + t + 1), stop_col)     # south
        for (sy0, sy1) in street_strips:
            for (ax0, ax1) in avenue_strips:
                _fill_rect(rgb, max(0, ax0 - t - 1), sy0, ax0, sy1, stop_col)     # west
                _fill_rect(rgb, ax1, sy0, min(w, ax1 + t + 1), sy1, stop_col)     # east

    # ---- bridge railings: thin dark lines on both road edges, 1W beyond bank
    # They extend W past the bank and would not tile, so they are skipped on
    # periodic scenes (the deck and bridge shadow remain).
    if scene.period_y is None:
        railing_col = np.array([45, 45, 48], dtype=np.float32)
        rail_extend = W
        for (ax0, ax1) in avenue_strips:
            # sample water at the centre of the avenue strip
            cx = (ax0 + ax1) // 2
            col_water = scene.water_mask[:, cx]
            runs = np.where(col_water)[0]
            if len(runs) == 0:
                continue
            groups = []
            g0 = runs[0]; g1 = runs[0]
            for y in runs[1:]:
                if y == g1 + 1:
                    g1 = y
                else:
                    groups.append((g0, g1)); g0 = y; g1 = y
            groups.append((g0, g1))
            for (gy0, gy1) in groups:
                ry0 = max(0, gy0 - rail_extend)
                ry1 = min(h - 1, gy1 + rail_extend)
                for rx in (ax0, ax1 - 1):
                    if 0 <= rx < w:
                        rgb[ry0:ry1 + 1, rx] = railing_col

    # ---- bridge shadow on water down-right (offset = lift) -------------
    shadow_offset_x = int(round(lift * SHADOW[0]))
    shadow_offset_y = int(round(lift * SHADOW[1]))
    if shadow_offset_x != 0 or shadow_offset_y != 0:
        shifted = np.zeros_like(scene.water_mask)
        ys, xs = np.nonzero(bridge_mask)
        if len(ys):
            shifted[np.clip(ys + shadow_offset_y, 0, h - 1),
                    np.clip(xs + shadow_offset_x, 0, w - 1)] = True
        bridge_shadow = shifted & scene.water_mask
        rgb[bridge_shadow] = np.clip(rgb[bridge_shadow] * SHADOW_FACTOR, 0, 255)

    # ---- tall object shadows (skip water) ------------------------------
    for obj in sorted(scene.objects, key=lambda o: o.base_y):
        if obj.height <= 0:
            continue
        dx = obj.height * sx
        dy = obj.height * sy
        _shadow_rect(rgb, scene.water_mask, obj.x0 + dx, obj.y0 + dy,
                     obj.x1 + dx, obj.y1 + dy, SHADOW_FACTOR)

    # ---- crown shadows already applied in land_cover -------------------

    # ---- objects back to front (base y ascending) ----------------------
    for obj in sorted(scene.objects, key=lambda o: o.base_y):
        if obj.kind in ("building", "hangar", "watertower", "chimney", "pylon"):
            wall_top = obj.y1 - obj.height * shear
            if shear > 0:
                _fill_rect(rgb, obj.x0, wall_top, obj.x1, obj.y1, obj.wall)
                if obj.kind in ("building", "hangar"):
                    _window_rows(rgb, obj.x0, obj.x1, wall_top, obj.y1, W)
            roof_top = obj.y0 - obj.height * shear
            roof_bottom = obj.y1 - obj.height * shear
            _fill_rect(rgb, obj.x0, roof_top, obj.x1, roof_bottom, obj.roof)
            for bx, by, bw, bd, bh, bcolour in obj.detail:
                bwt = by + bd - bh * shear
                _fill_rect(rgb, bx, bwt, bx + bw, by + bd,
                           np.clip(bcolour * WALL_DARKEN, 0, 255))
                _fill_rect(rgb, bx, by - bh * shear, bx + bw, by + bd - bh * shear, bcolour)
        elif obj.kind == "tree":
            cy = (obj.y0 + obj.y1) / 2.0
            cx = (obj.x0 + obj.x1) / 2.0
            shift = obj.height * shear
            can_cy = cy - shift
            mask = _circle_mask(cx, can_cy, obj.radius, h, w)
            rgb[mask] = obj.canopy_colour
            t0 = can_cy + obj.radius
            t1 = t0 + obj.trunk_len
            tx0 = cx - obj.trunk_w / 2
            tx1 = cx + obj.trunk_w / 2
            _fill_rect(rgb, tx0, t0, tx1, t1, obj.trunk_colour)
        elif obj.kind in ("vehicle", "parking"):
            _fill_rect(rgb, obj.x0, obj.y0, obj.x1, obj.y1, obj.roof)

    # water keeps its land-cover colour except where a bridge deck or
    # bridge shadow is drawn.
    water_visible = scene.water_mask & ~bridge_mask
    rgb[water_visible] = scene.land_cover[water_visible]
    return snap_to_palette(rgb)


def render_scene(scene: Scene, shear: float) -> np.ndarray:
    """Render a scene.  When `scene.period_y` is set, the result is tiled
    from the periodic base (first `period_y` rows) so the output is byte-
    identical across its vertical period."""
    if scene.period_y is not None:
        P = scene.period_y
        base_objs = [o for o in scene.objects if o.y0 < P]
        base_boxes = [b for b in (scene.intersection_boxes or []) if b[1] < P]
        base_forest = (scene.forest_mask[:P]
                       if scene.forest_mask is not None else None)
        base_scene = Scene(scene.width, P, scene.W,
                           scene.land_cover[:P], scene.water_mask[:P],
                           scene.road_mask[:P], base_objs,
                           forest_mask=base_forest,
                           intersection_boxes=base_boxes, period_y=P)
        base_img = _render_scene_impl(base_scene, shear)
        n = scene.height // P
        if n <= 1:
            return base_img
        return np.tile(base_img, (n, 1, 1))
    return _render_scene_impl(scene, shear)


def render_flat(scene: Scene) -> np.ndarray:
    return render_scene(scene, FLAT)


def render_oblique(scene: Scene) -> np.ndarray:
    return render_scene(scene, SHEAR)


def render_oblique_layer(stage: Stage, layer: Layer) -> tuple[np.ndarray, None]:
    """Render an oblique ground layer directly at final size (RGB, no mask)."""
    width = max(1, layer.width)
    height = max(1, layer.height)
    seed = _base_seed(stage, layer)
    period_y = layer.height if layer.kind == "loop" else None
    scene = build_scene(seed, width, height, layer.regions, W, period_y=period_y)
    rgb = render_scene(scene, CARD_SHEAR)
    return rgb, None
