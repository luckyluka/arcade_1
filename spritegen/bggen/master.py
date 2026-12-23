import argparse
from pathlib import Path

import numpy as np
from PIL import Image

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


def _smoothstep(x: np.ndarray) -> np.ndarray:
    x = np.clip(x, 0.0, 1.0)
    return x * x * (3.0 - 2.0 * x)


def _light(height_field: np.ndarray, scale: float) -> np.ndarray:
    gy, gx = np.gradient(height_field)
    gain = scale * 2.0
    light = np.clip((-gx - gy) * 0.45 * gain + 0.5, 0.0, 1.0)
    return light


def _sky_gradient(height: int, width: int) -> np.ndarray:
    yy = np.linspace(0.0, 1.0, height, dtype=np.float32)[:, None]
    field = np.repeat(0.35 + 0.65 * yy, width, axis=1)
    return field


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
        density = float(np.clip(density, 0.0, 1.0))
        threshold = float(np.quantile(field, 1.0 - density))
        soft = 0.08
        x = np.clip((field - threshold) / soft + 0.5, 0.0, 1.0)
        coverage = _smoothstep(x)
        cloud_pair = region.cloud if region.cloud else colours
        sky_pair = region.sky if region.sky else None
        cloud_rgb = _ramp(stage, cloud_pair, height, width, field)
        sky_field = _sky_gradient(height, width)
        if sky_pair is not None and len(sky_pair) >= 2:
            sky_rgb = _ramp(stage, sky_pair, height, width, sky_field)
        elif len(cloud_pair) >= 2:
            sky_rgb = _ramp(stage, cloud_pair[::-1], height, width, sky_field)
        else:
            sky_rgb = _ramp(stage, cloud_pair, height, width, sky_field)
        rgb = sky_rgb * (1.0 - coverage[..., None]) + cloud_rgb * coverage[..., None]
        if region.coverage_alpha:
            mask = np.clip(coverage * 255.0, 0.0, 255.0).astype(np.uint8)
        else:
            mask = np.full((height, width), 255, dtype=np.uint8)
        return np.clip(rgb, 0, 255).astype(np.uint8), mask

    if kind == "mountains":
        scale = width / max(1, region.ridges or 3)
        field = fbm(seed, (height, width), octaves=5, persistence=0.55,
                    scale=scale, periodic_y=periodic_y)
        lo_p, hi_p = float(np.percentile(field, 5)), float(np.percentile(field, 95))
        field = np.clip((field - lo_p) / max(hi_p - lo_p, 1e-6), 0.0, 1.0)
        ridges = 1.0 - np.abs(field * 2.0 - 1.0)
        ridges = np.clip(ridges * ridges, 0.0, 1.0)
        shade = _light(field, scale)
        height_field = np.clip(field * 0.75 + shade * 0.25, 0.0, 1.0)
        rgb = _ramp(stage, colours, height, width, height_field)
        if region.snow:
            snow = np.clip((height_field - 0.72) / 0.28, 0.0, 1.0)
            snow_colour = np.array([235.0, 242.0, 248.0], dtype=np.float32)
            rgb = rgb * (1.0 - snow[..., None]) + snow_colour * snow[..., None]
        return np.clip(rgb, 0, 255).astype(np.uint8), np.full((height, width), 255, dtype=np.uint8)

    if kind == "valley":
        scale = max(10.0, width / 6.0)
        field = fbm(seed, (height, width), octaves=5, persistence=0.5,
                    scale=scale, periodic_y=periodic_y)
        shade = _light(field, scale)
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
        ci = [max(0, min(n - 1, int(c))) for c in colours] if colours else [0]
        wall = _hex_colour(stage.palette[ci[0]])
        roof = (_hex_colour(stage.palette[ci[1]]) if len(ci) >= 2 else np.clip(wall * 1.25, 0.0, 255.0))
        park = (_hex_colour(stage.palette[ci[2]]) if len(ci) >= 3 else np.clip(wall * 0.55 + 0.45 * np.array([34.0, 139.0, 34.0]), 0.0, 255.0))
        road_colour = wall * 0.55
        road = wall * 0.55

        yy, xx = np.mgrid[0:height, 0:width]
        spacing = max(6, width // 10)
        road_w = max(1, spacing // 5)
        angle = 0.06
        ca, sa = float(np.cos(angle)), float(np.sin(angle))
        xr = xx * ca + yy * sa
        yr = -xx * sa + yy * ca
        mx = np.mod(xr, spacing)
        my = np.mod(yr, spacing)
        road = ((mx < road_w) | (mx > spacing - road_w) |
                (my < road_w) | (my > spacing - road_w))

        field = fbm(seed, (height, width), octaves=4, persistence=0.5,
                    scale=max(8.0, width / 6.0), periodic_y=periodic_y)
        park_mask = (field > 0.75) & (~road)
        inner = ((~road) & (mx > road_w + 1) & (mx < spacing - road_w - 1) &
                 (my > road_w + 1) & (my < spacing - road_w - 1))

        rgb = np.empty((height, width, 3), dtype=np.float32)
        rgb[:] = road_colour
        rgb[~road] = wall
        rgb[inner] = roof
        rgb[park_mask] = park
        mask = np.clip(field * 255.0, 0.0, 255.0).astype(np.uint8)
        return np.clip(rgb, 0, 255).astype(np.uint8), mask

    raise ValueError(f"unsupported master region kind: {kind}")


def render_master(stage: Stage, layer: Layer) -> tuple[np.ndarray, np.ndarray | None]:
    width = max(1, layer.width // layer.master_scale)
    height = max(1, layer.height // layer.master_scale)
    band = max(2, int(round(height * 0.05)))
    half = band // 2

    rgb_acc = np.zeros((height, width, 3), dtype=np.float64)
    wsum = np.zeros((height, width, 1), dtype=np.float64)
    has_alpha = any(r.coverage_alpha for r in layer.regions)
    mask_acc = None
    mask_wsum = None
    if has_alpha:
        mask_acc = np.zeros((height, width), dtype=np.float64)
        mask_wsum = np.zeros((height, width), dtype=np.float64)

    # Edges from play-order cumulative lengths; region 0 sits at the BOTTOM rows.
    edges = [0.0]
    cumulative = 0.0
    for region in layer.regions:
        cumulative += region.len
        edges.append(cumulative)
    total = edges[-1] if edges[-1] > 0 else 1.0
    edges = [e / total for e in edges]

    base_seed = stage.seed + sum(ord(c) * (j + 1) for j, c in enumerate(layer.name))
    for i, region in enumerate(layer.regions):
        lo = edges[i]
        hi = edges[i + 1]
        top = height - int(round(hi * height))
        bottom = height - int(round(lo * height))
        bottom = max(top + 1, min(height, bottom))
        top = min(bottom - 1, max(0, top))

        rtop = max(0, top - half)
        rbottom = min(height, bottom + half)
        if rbottom <= rtop:
            rbottom = min(height, rtop + 1)

        region_rgb, region_mask = render_region(
            stage,
            layer,
            region,
            (rbottom - rtop, width),
            base_seed + i * 100003,
        )

        y = np.arange(height, dtype=np.float64)[:, None]
        if top == 0:
            up = np.ones((height, 1), dtype=np.float64)
        else:
            up = _smoothstep((y - (top - half)) / band)
        if bottom == height:
            dn = np.ones((height, 1), dtype=np.float64)
        else:
            dn = _smoothstep(((bottom + half) - y) / band)
        w = up * dn
        w_region = w[rtop:rbottom, None]

        rgb_acc[rtop:rbottom] += region_rgb.astype(np.float64) * w_region
        wsum[rtop:rbottom] += w_region

        if has_alpha and region_mask is not None:
            m = region_mask.astype(np.float64)
            mask_acc[rtop:rbottom] += m * w_region[:, 0]
            mask_wsum[rtop:rbottom] += w_region[:, 0]

    np.divide(rgb_acc, wsum, out=rgb_acc, where=wsum > 0)
    rgb = np.clip(rgb_acc, 0, 255).astype(np.uint8)

    mask = None
    if has_alpha:
        np.divide(mask_acc, mask_wsum, out=mask_acc, where=mask_wsum > 0)
        mask = np.clip(mask_acc, 0, 255).astype(np.uint8)
    return rgb, mask


def _checkerboard(width: int, height: int, tile: int = 16) -> np.ndarray:
    yy, xx = np.mgrid[0:height, 0:width]
    c = ((xx // tile) + (yy // tile)) % 2
    out = np.where(c[..., None] == 0, 235, 210).astype(np.uint8)
    return np.broadcast_to(out, (height, width, 3)).copy()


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
            mask_path = stage_dir / layer.name / "mask.png"
            if not master_path.exists():
                continue
            master = Image.open(master_path).convert("RGB")
            if mask_path.exists():
                alpha = Image.open(mask_path).convert("L")
                cb = Image.fromarray(_checkerboard(master.width, master.height), mode="RGB")
                comp = Image.composite(master, cb, alpha)
                thumbs.append(comp)
            else:
                thumbs.append(master)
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
