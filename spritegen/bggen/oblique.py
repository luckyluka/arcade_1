"""Oblique ground projection for bggen (card M2d).

Renders a ground strip from a small scene description (land cover plus objects
with a height) using a vertical shear: a point at ground position (x, y) and
height h is drawn at screen (x, y - h * shear). Taller things move up the
screen and reveal a dark south-facing wall. CPU-only, numpy + PIL,
deterministic. No engine, spec or VM changes; output is still one INDEXED8
bitmap after the normal finish step.

The oblique feeling is a painting convention, not a camera: the scroll itself
stays perfectly flat and uniform, the "tilt" exists only in the art.
"""

from __future__ import annotations

import random
from dataclasses import dataclass

import numpy as np

from .config import Layer, Stage
from .master import _light
from .noise import fbm

SHEAR = 0.50          # pixels per height unit
WALL_DARKEN = 0.55    # wall brightness as a fraction of roof brightness
SHADOW = (0.45, 0.75)  # (right, down) shadow offset per height unit
SHADOW_FACTOR = 0.62  # shadow darkening multiply applied to land cover
TEXTURE = 0.05        # noise texture strength on land cover

# Fixed light direction (top-left). Shadow is cast in the opposite direction
# (down-right), so shadow pixels lie right of and below every footprint.
LIGHT = (-0.6, -0.5)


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


def _land_cover(seed: int, width: int, height: int, regions: list) -> np.ndarray:
    """Flat land cover: grass, forest, river, sand banks and roads.

    Reuses the valley river/banks/forest fields; roads are meandering ribbons.
    Everything is deterministic from `seed`; region splits only change land
    cover bands, never object placement.
    """
    scale = max(10.0, width / 6.0)
    field = fbm(seed, (height, width), octaves=5, persistence=0.5, scale=scale)
    shade = _light(field, scale)
    grass = np.array([88.0, 144.0, 72.0], dtype=np.float32)
    forest_colour = np.array([36.0, 76.0, 41.0], dtype=np.float32)
    river_colour = np.array([66.0, 126.0, 171.0], dtype=np.float32)
    sand_colour = np.array([208.0, 188.0, 138.0], dtype=np.float32)
    road_colour = np.array([150.0, 145.0, 140.0], dtype=np.float32)

    rgb = np.empty((height, width, 3), dtype=np.float32)
    rgb[:] = grass * shade[..., None]

    forest = np.clip((field - 0.58) / 0.30, 0.0, 1.0)
    rgb = rgb * (1.0 - forest[..., None]) + forest_colour * forest[..., None]

    yy = np.arange(height, dtype=np.float32)
    river_width = 0.06
    river_span = river_width * width
    x0 = width * 0.50
    meander = np.sin(yy / max(height / 5.0, 1.0) * np.pi)
    river_x = x0 + meander * river_span * 2.0
    river_x += (
        fbm(seed + 300, (height, 1), scale=max(10.0, height / 4.0)).reshape(-1) - 0.5
    ) * river_span * 2.5
    xx = np.arange(width, dtype=np.float32)[None, :]
    distance = np.abs(xx - river_x[:, None])
    half = river_span * 0.5
    river = np.clip((half - distance) / max(half * 0.4, 1.0), 0.0, 1.0)
    bank = np.clip((distance - half) / max(half * 0.6, 1.0), 0.0, 1.0)
    bank = np.clip(bank * (1.0 - river), 0.0, 1.0)
    rgb = rgb * (1.0 - bank[..., None]) + sand_colour * bank[..., None]
    rgb = rgb * (1.0 - river[..., None]) + river_colour * river[..., None]

    # Meandering road ribbons.
    for i in range(2):
        road_x = width * (0.22 + 0.56 * (i + _hash01(seed + 101 + i, 0, 0)))
        road_meander = np.sin(yy / max(height / 6.0, 1.0) * np.pi * 1.4)
        road_x = road_x + road_meander * width * 0.09
        road_x += (
            fbm(seed + 1000 + i, (height, 1), scale=max(10.0, height / 3.0)).reshape(-1)
            - 0.5
        ) * width * 0.05
        dist2 = np.abs(xx - road_x[:, None])
        road = np.clip((3.0 - dist2) / 3.0, 0.0, 1.0)
        rgb = rgb * (1.0 - road[..., None]) + road_colour * road[..., None]

    # Crisp noise texture so it reads as pixel art.
    tex = fbm(seed + 7, (height, width), octaves=2, persistence=0.5, scale=16.0)
    rgb = rgb + (tex - 0.5)[..., None] * TEXTURE * 36.0
    return np.clip(rgb, 0, 255).astype(np.uint8)


def _hash01(seed: int, x: int, y: int) -> float:
    h = np.uint32(seed & 0xFFFFFFFF)
    h ^= np.uint32((x * 374761393) & 0xFFFFFFFF)
    h ^= np.uint32((y * 668265263) & 0xFFFFFFFF)
    h = np.bitwise_xor(h, np.right_shift(h, np.uint32(13)))
    h = np.multiply(h, np.uint32(1274126177), dtype=np.uint32)
    h = np.bitwise_xor(h, np.right_shift(h, np.uint32(16)))
    return float((h & 0xFFFF) / 65535.0)


def _place_objects(seed: int, width: int, height: int, regions: list) -> list[Object]:
    """Place objects at absolute coordinates derived from `seed` only.

    Positions do not depend on region splits, so rendering the same strip
    with different region splits keeps every object at the same place.
    """
    rng = random.Random(seed)
    objects: list[Object] = []

    # Town zone: the southern 40% of the strip. Everything north of it is open
    # valley/forest; the town clusters buildings, a hangar and road traffic.
    town_y0 = int(height * 0.60)
    town_y1 = height - 1

    def roof_colour() -> np.ndarray:
        pick = rng.random()
        if pick < 0.35:
            return np.array([170.0, 90.0, 70.0], dtype=np.float32)  # terracotta
        if pick < 0.65:
            return np.array([110.0, 120.0, 140.0], dtype=np.float32)  # slate
        return np.array([190.0, 170.0, 110.0], dtype=np.float32)  # ochre

    def wall_colour(roof: np.ndarray) -> np.ndarray:
        return np.clip(roof * WALL_DARKEN, 0.0, 255.0)

    def building() -> Object:
        w = rng.uniform(22, 46)
        d = rng.uniform(18, 34)
        x = rng.uniform(20, width - w - 20)
        y = rng.uniform(town_y0, town_y1 - d)
        h = rng.uniform(6, 30)
        roof = roof_colour()
        return Object(
            "building", x, y, x + w, y + d, h, roof, wall_colour(roof),
            _rooftop_boxes(rng, x, y, w, h, roof), y + d,
        )

    def hangar() -> Object:
        w = rng.uniform(90, 140)
        d = rng.uniform(40, 60)
        x = rng.uniform(40, width - w - 40)
        y = rng.uniform(town_y0 + 20, town_y1 - d - 20)
        h = rng.uniform(10, 18)
        roof = np.array([130.0, 130.0, 135.0], dtype=np.float32)  # metal
        detail = []
        # Ribbed roof: darker ribs running north-south.
        n_ribs = max(2, int(w // 16))
        for r in range(n_ribs):
            bx = x + (r + 0.5) * w / n_ribs
            detail.append((bx - 1.0, y, bx + 1.0, y + d, h, np.array([90.0, 90.0, 95.0], dtype=np.float32)))
        return Object("hangar", x, y, x + w, y + d, h, roof, wall_colour(roof), detail, y + d)

    def tree() -> Object:
        r = rng.uniform(5, 10)
        x = rng.uniform(r + 2, width - r - 2)
        y = rng.uniform(20, height - 20)
        h = rng.uniform(4, 10)
        canopy = np.array([46.0, 96.0, 50.0], dtype=np.float32)
        trunk = np.array([70.0, 50.0, 40.0], dtype=np.float32)
        return Object(
            "tree", x - r, y - r, x + r, y + r, h, canopy, trunk, [], y + r,
        )

    def vehicle() -> Object:
        w = rng.uniform(8, 14)
        d = rng.uniform(5, 9)
        x = rng.uniform(10, width - w - 10)
        y = rng.uniform(town_y0, town_y1 - d)
        colour = np.array([120.0, 60.0, 50.0], dtype=np.float32)
        return Object("vehicle", x, y, x + w, y + d, 0.0, colour, colour, [], y + d)

    n_buildings = rng.randint(6, 12)
    for _ in range(n_buildings):
        objects.append(building())
    objects.append(hangar())
    for _ in range(rng.randint(14, 22)):
        objects.append(tree())
    for _ in range(rng.randint(4, 8)):
        objects.append(vehicle())
    return objects


def _rooftop_boxes(rng, x, y, w, d, roof):
    boxes = []
    for _ in range(rng.randint(0, 2)):
        bw = rng.uniform(4, 10)
        bd = rng.uniform(4, 10)
        bx = x + rng.uniform(2, w - bw - 2)
        by = y + rng.uniform(1, d - bd - 1)
        bh = rng.uniform(2, 6)
        colour = np.clip(roof * rng.uniform(0.8, 1.15), 0.0, 255.0)
        boxes.append((bx, by, bw, bd, bh, colour))
    return boxes


def _fill_rect(rgb, x0, y0, x1, y1, colour):
    x0 = max(0, min(rgb.shape[1], int(round(x0))))
    x1 = max(0, min(rgb.shape[1], int(round(x1))))
    y0 = max(0, min(rgb.shape[0], int(round(y0))))
    y1 = max(0, min(rgb.shape[0], int(round(y1))))
    if x1 <= x0 or y1 <= y0:
        return
    rgb[y0:y1, x0:x1] = colour


def render_scene(width: int, height: int, land_cover: np.ndarray,
                 objects: list[Object]) -> np.ndarray:
    """Paint land cover, shadows, then objects back to front (base y ascending).

    Each object casts a shadow down-right, then draws its south wall and the
    roof shifted up by height * shear. Roof details sit on top with their own
    heights. East and west walls are not drawn (hidden by vertical shear).
    """
    rgb = land_cover.astype(np.float32).copy()
    sx, sy = SHADOW

    for obj in sorted(objects, key=lambda o: o.base_y):
        # Shadow: footprint projected down-right by height * shadow vector.
        dx = obj.height * sx
        dy = obj.height * sy
        if obj.height > 0:
            _shadow_rect(rgb, obj.x0 + dx, obj.y0 + dy, obj.x1 + dx, obj.y1 + dy,
                         SHADOW_FACTOR)

        # South wall: footprint south edge up to the shifted roof south edge.
        wall_top = obj.y1 - obj.height * SHEAR
        _fill_rect(rgb, obj.x0, wall_top, obj.x1, obj.y1, obj.wall)

        # Roof: footprint shifted up by height * shear.
        roof_top = obj.y0 - obj.height * SHEAR
        roof_bottom = obj.y1 - obj.height * SHEAR
        _fill_rect(rgb, obj.x0, roof_top, obj.x1, roof_bottom, obj.roof)

        # Rooftop details on top, each with its own height.
        for bx, by, bw, bd, bh, bcolour in obj.detail:
            box_wall_top = by + bd - bh * SHEAR
            _fill_rect(rgb, bx, box_wall_top, bx + bw, by + bd, np.clip(bcolour * WALL_DARKEN, 0, 255))
            _fill_rect(rgb, bx, by - bh * SHEAR, bx + bw, by + bd - bh * SHEAR, bcolour)

    return np.clip(rgb, 0, 255).astype(np.uint8)


def _shadow_rect(rgb, x0, y0, x1, y1, factor):
    x0 = max(0, min(rgb.shape[1], int(round(x0))))
    x1 = max(0, min(rgb.shape[1], int(round(x1))))
    y0 = max(0, min(rgb.shape[0], int(round(y0))))
    y1 = max(0, min(rgb.shape[0], int(round(y1))))
    if x1 <= x0 or y1 <= y0:
        return
    rgb[y0:y1, x0:x1] = np.clip(rgb[y0:y1, x0:x1] * factor, 0, 255)


def build_scene(seed: int, width: int, height: int, regions: list) -> tuple[np.ndarray, list[Object]]:
    """Build land cover and objects for a strip; object placement depends on
    `seed` only, never on region splits."""
    land = _land_cover(seed, width, height, regions)
    objects = _place_objects(seed, width, height, regions)
    return land, objects


def render_oblique_layer(stage: Stage, layer: Layer) -> tuple[np.ndarray, None]:
    """Render an oblique ground layer directly at final size (RGB, no mask)."""
    width = max(1, layer.width)
    height = max(1, layer.height)
    seed = _base_seed(stage, layer)
    land = _land_cover(seed, width, height, layer.regions)
    objects = _place_objects(seed, width, height, layer.regions)
    rgb = render_scene(width, height, land, objects)
    return rgb, None
