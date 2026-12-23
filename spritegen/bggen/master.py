import argparse
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from .config import Stage, Layer, load_stage
from .noise import fbm, ridged


def _hex_colour(value: str) -> np.ndarray:
    value = value.lstrip("#")
    if len(value) != 6:
        raise ValueError(f"invalid palette colour: #{value}")
    return np.array([int(value[0:2], 16), int(value[2:4], 16),
                     int(value[4:6], 16)], dtype=np.float32)


def _ramp(stage: Stage, indices: list[int], height: int, width: int,
          height_bias: np.ndarray) -> np.ndarray:
    if len(indices) >= 2:
        i0 = max(0, min(len(stage.palette) - 1, indices[0]))
        i1 = max(0, min(len(stage.palette) - 1, indices[1]))
        shadow = _hex_colour(stage.palette[i0])
        light = _hex_colour(stage.palette[i1])
    elif len(indices) == 1:
        colour = _hex_colour(stage.palette[max(0, min(len(stage.palette) - 1, indices[0]))])
        shadow = colour * 0.75
        light = colour * 1.10
    else:
        shadow = np.array([70.0, 100.0, 150.0], dtype=np.float32)
        light = np.array([220.0, 235.0, 245.0], dtype=np.float32)

    bias = np.clip(height_bias, 0.0, 1.0)[..., None]
    return shadow * (1.0 - bias) + light * bias


def _light(height_field: np.ndarray) -> np.ndarray:
    gy, gx = np.gradient(height_field)
    light = np.clip((-gx - gy) * 0.45 + 0.5, 0.0, 1.0)
    return light


def _blend_boundary(rgb: np.ndarray, start: int, height: int) -> np.ndarray:
    if height < 2 or start == 0:
        return rgb
    blend = min(height, max(1, int(round(height * 0.05))))
    if start + blend > rgb.shape[0]:
        return rgb
    weight = np.linspace(1.0, 0.0, blend, dtype=np.float32)[:, None, None]
    rgb[start:start + blend] = (
        rgb[start:start + blend] * weight
        + rgb[max(0, start - blend):start] .mean(axis=0, keepdims=True) * (1.0 - weight)
    )
    return rgb


def render_region(stage: Stage, layer: Layer, region: dict, shape: tuple[int, int],
                  seed: int) -> tuple[np.ndarray, np.ndarray]:
    height, width = shape
    periodic_y = layer.kind == "loop"
    kind = region.kind
    colours = region.colors

    if kind == "clouds":
        field = fbm(seed, (height, width), octaves=5, persistence=0.52,
                    scale=max(8.0, width / 8.0), periodic_y=periodic_y)
        density = region.density if region.density is not None else 0.5
        threshold = 1.0 - float(np.clip(density, 0.0, 1.0))
        coverage = np.clip((field - threshold) / max(0.05, 1.0 - threshold), 0.0, 1.0)
        if periodic_y:
            shade = np.clip(0.5 + (field - 0.5) * 0.30, 0.0, 1.0)
            sky_field = np.full((height, width), 0.55, dtype=np.float32)
        else:
            yy = np.linspace(0.0, 1.0, height, dtype=np.float32)[:, None]
            sky_field = 0.35 + 0.65 * yy
            sky_field = np.repeat(sky_field, width, axis=1)
            shade = _light(field)
        rgb = _ramp(stage, colours, height, width, shade)
        sky = _ramp(stage, colours[::-1] if len(colours) >= 2 else colours,
                    height, width, sky_field)
        rgb = sky * (1.0 - coverage[..., None]) + rgb * coverage[..., None]
        if region.coverage_alpha:
            coverage = np.clip(coverage * coverage * (3.0 - 2.0 * coverage), 0.0, 1.0)
            mask = (coverage * 255.0).astype(np.uint8)
        else:
            mask = np.full((height, width), 255, dtype=np.uint8)
        return np.clip(rgb, 0, 255).astype(np.uint8), mask

    if kind == "mountains":
        field = ridged(seed, (height, width), octaves=5, persistence=0.55,
                       scale=max(10.0, height / (region.ridges or 3)), periodic_y=periodic_y)
        shade = _light(field)
        height_field = np.clip(field * 0.75 + shade * 0.25, 0.0, 1.0)
        rgb = _ramp(stage, colours, height, width, height_field)
        if region.snow:
            snow = np.clip((height_field - 0.72) / 0.28, 0.0, 1.0)
            snow_colour = np.array([235.0, 242.0, 248.0], dtype=np.float32)
            rgb = rgb * (1.0 - snow[..., None]) + snow_colour * snow[..., None]
        return np.clip(rgb, 0, 255).astype(np.uint8), np.full((height, width), 255, dtype=np.uint8)

    if kind == "valley":
        field = fbm(seed, (height, width), octaves=5, persistence=0.5,
                    scale=max(10.0, width / 6.0), periodic_y=periodic_y)
        shade = _light(field)
        grass = _ramp(stage, colours, height, width, shade)
        yy = np.arange(height, dtype=np.float32)
        x0 = width * 0.50
        river_x = x0 + np.sin(yy / max(height / 5.0, 1.0) * np.pi) * width * 0.12
        river_x += (fbm(seed + 300, (height, 1), scale=max(10.0, height / 4.0),
                         periodic_y=periodic_y).reshape(-1) - 0.5) * width * 0.15
        xx = np.arange(width, dtype=np.float32)[None, :]
        distance = np.abs(xx - river_x[:, None])
        river = np.clip((width * 0.10 - distance) / max(width * 0.04, 1.0), 0.0, 1.0)
        forest = np.clip((field - 0.58) / 0.30, 0.0, 1.0)
        forest_colour = np.array([35.0, 75.0, 40.0], dtype=np.float32)
        river_colour = np.array([65.0, 125.0, 170.0], dtype=np.float32)
        rgb = grass * (1.0 - forest[..., None]) + forest_colour * forest[..., None]
        rgb = rgb * (1.0 - river[..., None]) + river_colour * river[..., None]
        return np.clip(rgb, 0, 255).astype(np.uint8), np.full((height, width), 255, dtype=np.uint8)

    if kind == "city":
        n = len(stage.palette) if stage.palette else 1
        c0 = max(0, min(n - 1, colours[0])) if colours else 0
        c1 = max(0, min(n - 1, colours[1])) if len(colours) >= 2 else c0
        csky = max(0, min(n - 1, (c0 + 2) % n))
        wall = _hex_colour(stage.palette[c0])
        roof = np.clip(_hex_colour(stage.palette[c1]) * 1.25, 0.0, 255.0)
        sky = _hex_colour(stage.palette[csky])
        field = fbm(seed, (height, width), octaves=3, persistence=0.6,
                    scale=max(8.0, width / 6.0))
        col_h = np.clip(field.mean(axis=0), 0.0, 1.0)
        rgb = np.empty((height, width, 3), dtype=np.float32)
        rgb[:] = sky
        rng = np.random.default_rng(seed)
        for x in range(width):
            bh = max(1, int(col_h[x] * height * 0.85))
            top = height - bh
            rgb[top:height, x] = wall
            rgb[top, x] = roof
            for _ in range(int(rng.integers(0, 4))):
                wy = int(rng.integers(top + 2, height - 1))
                if 0 <= wy < height:
                    rgb[wy, x] = roof * 0.55 + wall * 0.45
        return np.clip(rgb, 0, 255).astype(np.uint8), np.full((height, width), 255, dtype=np.uint8)

    raise ValueError(f"unsupported master region kind: {kind}")


def render_master(stage: Stage, layer: Layer) -> tuple[np.ndarray, np.ndarray | None]:
    width = max(1, layer.width // layer.master_scale)
    height = max(1, layer.height // layer.master_scale)
    rgb = np.empty((height, width, 3), dtype=np.uint8)
    mask = np.empty((height, width), dtype=np.uint8) if any(
        r.coverage_alpha for r in layer.regions
    ) else None

    # The stage's first region is at the bottom. Region lengths divide the
    # master in play order, from bottom to top.
    spans: list[tuple[int, int, object]] = []
    cumulative = 0.0
    for i, region in enumerate(layer.regions):
        start = int(round(cumulative * height))
        cumulative += region.len
        end = height if i == len(layer.regions) - 1 else int(round(cumulative * height))
        end = max(start + 1, min(height, end))
        spans.append((start, end, region))

    for i, (start, end, region) in enumerate(spans):
        span_height = end - start
        region_rgb, region_mask = render_region(
            stage,
            layer,
            region,
            (span_height, width),
            stage.seed + sum(ord(c) * (j + 1) for j, c in enumerate(layer.name))
            + i * 100003,
        )
        rgb[start:end] = region_rgb
        if mask is not None:
            if region.coverage_alpha:
                mask[start:end] = region_mask
            else:
                mask[start:end] = 255

    # 5% boundary gradient: cross-fade a small overlap across each region join.
    boundaries = [end for _, end, _ in spans[:-1]]
    for boundary in boundaries:
        blend = max(1, int(round(height * 0.05)))
        lo = max(0, boundary - blend // 2)
        hi = min(height, boundary + blend // 2)
        if hi - lo < 2:
            continue
        weight = np.linspace(0.0, 1.0, hi - lo, dtype=np.float32)[:, None, None]
        left = np.repeat(rgb[max(0, lo - 1):lo + 1].mean(axis=0, keepdims=True),
                         hi - lo, axis=0)
        right = np.repeat(rgb[max(lo, hi - 1):hi].mean(axis=0, keepdims=True),
                          hi - lo, axis=0)
        rgb[lo:hi] = (left * (1.0 - weight) + right * weight).astype(np.uint8)

    if mask is not None:
        for boundary in boundaries:
            blend = max(1, int(round(height * 0.05)))
            lo = max(0, boundary - blend // 2)
            hi = min(height, boundary + blend // 2)
            if hi - lo < 2:
                continue
            weight = np.linspace(0.0, 1.0, hi - lo, dtype=np.float32)[:, None]
            left = np.repeat(
                mask[max(0, lo - 1):lo + 1].mean(axis=0, keepdims=True),
                hi - lo,
                axis=0,
            )
            right = np.repeat(
                mask[max(lo, hi - 1):hi].mean(axis=0, keepdims=True),
                hi - lo,
                axis=0,
            )
            mask[lo:hi] = (left * (1.0 - weight) + right * weight).astype(np.uint8)
    return rgb, mask


def write_master(stage: Stage, root: Path, layer_names: set[str] | None = None) -> list[Path]:
    stage_dir = root / "work" / stage.name
    output_paths: list[Path] = []
    for layer in stage.layers:
        if layer_names and layer.name not in layer_names:
            continue
        rgb, mask = render_master(stage, layer)
        layer_dir = stage_dir / layer.name
        layer_dir.mkdir(parents=True, exist_ok=True)
        master_path = layer_dir / "master.png"
        Image.fromarray(rgb, mode="RGB").save(master_path)
        output_paths.append(master_path)
        if mask is not None:
            mask_path = layer_dir / "mask.png"
            Image.fromarray(mask, mode="L").save(mask_path)
            output_paths.append(mask_path)

    if output_paths:
        thumbs = []
        for layer in stage.layers:
            if layer_names and layer.name not in layer_names:
                continue
            master_path = stage_dir / layer.name / "master.png"
            if master_path.exists():
                thumbs.append(Image.open(master_path).convert("RGB"))
        if thumbs:
            max_width = max(image.width for image in thumbs)
            total_height = sum(image.height for image in thumbs)
            sheet = Image.new("RGB", (max_width, total_height), (0, 0, 0))
            y = 0
            for image in thumbs:
                sheet.paste(image, ((max_width - image.width) // 2, y))
                y += image.height
            sheet.save(stage_dir / "contact.png")
    return output_paths


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="bggen master")
    parser.add_argument("stage")
    parser.add_argument("--layer")
    args = parser.parse_args(argv)
    stage = load_stage(args.stage)
    names = {args.layer} if args.layer else None
    write_master(stage, Path(args.stage).resolve().parent.parent, names)
    return 0
