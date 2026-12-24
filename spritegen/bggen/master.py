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


def _light(height_field: np.ndarray, scale: float,
           periodic_y: bool = False) -> np.ndarray:
    if periodic_y:
        # A loop layer wraps row_last -> row0: the one-sided edge gradient
        # would light the top and bottom rows from different heights and put
        # a shading seam at the wrap.  Use the wrapped neighbour instead.
        gy = np.empty_like(height_field)
        gy[1:-1] = (height_field[2:] - height_field[:-2]) * 0.5
        gy[0] = (height_field[1] - height_field[-1]) * 0.5
        gy[-1] = (height_field[0] - height_field[-2]) * 0.5
        gx = np.gradient(height_field, axis=1)
    else:
        gy, gx = np.gradient(height_field)
    gain = scale * 2.0
    light = np.clip((-gx - gy) * 0.45 * gain + 0.5, 0.0, 1.0)
    return light


def _sky_gradient(height: int, width: int, periodic: bool = False) -> np.ndarray:
    yy = np.linspace(0.0, 1.0, height, dtype=np.float32)[:, None]
    if periodic:
        # A loop layer wraps row_last -> row0, so a monotonic ramp would put a
        # hard line across the screen every lap.  Keep only a small swing
        # ( +/-0.10 around the mid value ) so scrolling never drags a bright
        # band across the view either.
        field = 0.5 - 0.10 * np.cos(2.0 * np.pi * yy)
    else:
        field = 0.35 + 0.65 * yy
    return np.repeat(field, width, axis=1)


def _block_axis(length: int, seed: int, base: float,
                periodic: bool = False) -> np.ndarray:
    """Boundaries of variable-size blocks covering [0, length] along one axis.

    The sizes come from a 1-D fbm run, so every block gets its own footprint
    instead of one fixed spacing (M8 problem list item 3).

    With `periodic`, the blocks are sized to close the ring exactly at
    `length`, so block 0 starts where the last one ends: a loop layer wraps
    row_last -> row0 with the same street width on both sides.
    """
    field = fbm(seed, (1, 4096), octaves=3, persistence=0.5, scale=64.0).reshape(-1)
    if periodic:
        count = max(2, int(round(length / base)))
        sizes = np.array(
            [base * (0.70 + 0.90 * float(field[(i * 37) % field.size]))
             for i in range(count)],
            dtype=np.float64,
        )
        sizes *= float(length) / sizes.sum()
        bounds = np.concatenate(([0.0], np.cumsum(sizes)))
        bounds[-1] = float(length)
        return bounds
    bounds = [0.0]
    index = 0
    while bounds[-1] < float(length):
        size = base * (0.70 + 0.90 * float(field[index % field.size]))
        bounds.append(bounds[-1] + max(2.0, size))
        index += 1
        if index > 100000:
            break
    bounds.append(bounds[-1] + base * 2.0)
    return np.array(bounds, dtype=np.float64)


def render_region(stage: Stage, layer: Layer, region: dict, shape: tuple[int, int],
                  seed: int, row0: int = 0,
                  layer_height: int | None = None) -> tuple[np.ndarray, np.ndarray]:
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
        sky_field = _sky_gradient(height, width, periodic=periodic_y)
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
        shade = _light(field, scale, periodic_y=periodic_y)
        height_field = np.clip(field * 0.75 + shade * 0.25, 0.0, 1.0)
        rgb = _ramp(stage, colours, height, width, height_field)
        # Green band on the lowest slopes: the third tone, so the quantiser has
        # to keep rock, green and snow apart instead of blending greys.
        green = _smoothstep(np.clip((0.30 - height_field) / 0.30, 0.0, 1.0)) * 0.9
        green_colour = np.array([42.0, 74.0, 42.0], dtype=np.float32)
        rgb = rgb * (1.0 - green[..., None]) + green_colour * green[..., None]
        if region.snow:
            snow = np.clip((height_field - 0.72) / 0.28, 0.0, 1.0)
            if layer_height is not None:
                # Snow only in the last third of the scroll (the top of the layer).
                rows = np.arange(row0, row0 + height, dtype=np.float32)
                snow = snow * (rows < layer_height / 3.0)[:, None]
            snow_colour = np.array([235.0, 242.0, 248.0], dtype=np.float32)
            rgb = rgb * (1.0 - snow[..., None]) + snow_colour * snow[..., None]
        return np.clip(rgb, 0, 255).astype(np.uint8), np.full((height, width), 255, dtype=np.uint8)

    if kind == "valley":
        scale = max(10.0, width / 6.0)
        field = fbm(seed, (height, width), octaves=5, persistence=0.5,
                    scale=scale, periodic_y=periodic_y)
        shade = _light(field, scale, periodic_y=periodic_y)
        grass = _ramp(stage, colours, height, width, shade)
        yy = np.arange(height, dtype=np.float32)
        # river_width is a fraction of the layer width, so the river and its
        # meander both follow the layer when it grows (0.06 -> ~58 px at 960).
        river_width = float(region.river_width)
        river_span = river_width * width
        x0 = width * 0.50
        if periodic_y:
            # Whole number of meander cycles so the river reaches the wrap
            # at the same x with the same slope (the old 5*pi / height was
            # half a wave: same x, flipped slope, a kink at the seam).
            meander = np.sin(yy / max(height, 1.0) * 2.0 * np.pi * 2.0)
        else:
            meander = np.sin(yy / max(height / 5.0, 1.0) * np.pi)
        river_x = x0 + meander * river_span * 2.0
        river_x += (fbm(seed + 300, (height, 1), scale=max(10.0, height / 4.0),
                         periodic_y=periodic_y).reshape(-1) - 0.5) * river_span * 2.5
        xx = np.arange(width, dtype=np.float32)[None, :]
        distance = np.abs(xx - river_x[:, None])
        half = river_span * 0.5
        river = np.clip((half - distance) / max(half * 0.4, 1.0), 0.0, 1.0)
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
        # Roads are light lines between the blocks, not dark gutters.
        road_colour = np.clip(wall + (255.0 - wall) * 0.35, 0.0, 255.0)
        roof_dark = np.clip(roof * 0.78, 0.0, 255.0)
        roof_light = np.clip(roof * 1.20 + 20.0, 0.0, 255.0)

        yy, xx = np.mgrid[0:height, 0:width]
        base = max(6.0, width / 10.0)
        # A rotated grid cannot close on a vertical cylinder, so loop layers
        # stay axis-aligned (still jittered by the periodic fbm warp).
        angle = 0.0 if periodic_y else 0.06
        ca, sa = float(np.cos(angle)), float(np.sin(angle))
        # Jitter the grid so the roads wander instead of ruling straight lines.
        jitter_scale = max(8.0, width / 3.0)
        jx = (fbm(seed + 41, (height, width), octaves=3, persistence=0.5,
                  scale=jitter_scale, periodic_y=periodic_y) - 0.5) * base * 0.5
        jy = (fbm(seed + 42, (height, width), octaves=3, persistence=0.5,
                  scale=jitter_scale, periodic_y=periodic_y) - 0.5) * base * 0.5
        xr = xx * ca + yy * sa + jx
        yr = -xx * sa + yy * ca + jy

        x_bounds = _block_axis(width, seed + 43, base)
        y_bounds = _block_axis(height, seed + 44, base, periodic=periodic_y)
        if periodic_y:
            xr = np.mod(xr, width)
            yr = np.mod(yr, height)
        ix = np.clip(np.searchsorted(x_bounds, xr) - 1, 0, len(x_bounds) - 2)
        iy = np.clip(np.searchsorted(y_bounds, yr) - 1, 0, len(y_bounds) - 2)

        dx = np.minimum(xr - x_bounds[ix], x_bounds[ix + 1] - xr)
        dy = np.minimum(yr - y_bounds[iy], y_bounds[iy + 1] - yr)
        dist = np.minimum(dx, dy)
        road_w = max(1.0, base / 8.0)
        road = dist < road_w

        nb_x = max(2, len(x_bounds) - 1)
        nb_y = max(2, len(y_bounds) - 1)
        roof_field = fbm(seed + 45, (nb_y, nb_x), octaves=3, persistence=0.5, scale=1.5)
        park_field = fbm(seed + 46, (nb_y, nb_x), octaves=3, persistence=0.5, scale=1.5)
        tone = roof_field[iy, ix]
        block_w = np.minimum(
            x_bounds[ix + 1] - x_bounds[ix],
            y_bounds[iy + 1] - y_bounds[iy],
        )
        # Per-block margin: the footprint shrinks and grows block by block.
        footprint = dist >= (road_w + 0.5 + tone * block_w * 0.15)
        roof_rgb = roof_dark + (roof_light - roof_dark) * tone[..., None]
        park_mask = (park_field[iy, ix] > 0.62) & (~road)

        rgb = np.empty((height, width, 3), dtype=np.float32)
        rgb[:] = road_colour
        rgb[~road] = wall
        rgb[footprint] = roof_rgb[footprint]
        rgb[park_mask] = park
        return np.clip(rgb, 0, 255).astype(np.uint8), np.full((height, width), 255, dtype=np.uint8)

    raise ValueError(f"unsupported master region kind: {kind}")


def render_master(stage: Stage, layer: Layer) -> tuple[np.ndarray, np.ndarray | None]:
    if layer.projection == "oblique":
        from .oblique import render_oblique_layer

        return render_oblique_layer(stage, layer)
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
            row0=rtop,
            layer_height=height,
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
