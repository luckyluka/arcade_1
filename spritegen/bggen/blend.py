import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image

from .config import Stage, load_stage


def srgb_to_lab(rgb: np.ndarray) -> np.ndarray:
    rgb = rgb.astype(np.float32) / 255.0
    cutoff = rgb <= 0.04045
    linear = np.where(cutoff, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4)
    matrix = np.array([
        [0.4124564, 0.3575761, 0.1804375],
        [0.2126729, 0.7151522, 0.0721750],
        [0.0193339, 0.1191920, 0.9503041],
    ], dtype=np.float32)
    xyz = linear @ matrix.T
    xyz /= np.array([0.95047, 1.00000, 1.08883], dtype=np.float32)
    delta = 6.0 / 29.0
    f = np.where(xyz > delta ** 3,
                 xyz ** (1.0 / 3.0),
                 xyz / (3.0 * delta ** 2) + (4.0 / 29.0))
    lab = np.empty_like(f)
    lab[..., 0] = 116.0 * f[..., 1] - 16.0
    # a* = 500 (fx - fy). It used to read (fx - fz), which is not what
    # lab_to_srgb inverts, so the round trip shifted every blended tile.
    lab[..., 1] = 500.0 * (f[..., 0] - f[..., 1])
    lab[..., 2] = 200.0 * (f[..., 1] - f[..., 2])
    return lab


def lab_to_srgb(lab: np.ndarray) -> np.ndarray:
    fy = (lab[..., 0] + 16.0) / 116.0
    fx = fy + lab[..., 1] / 500.0
    fz = fy - lab[..., 2] / 200.0
    delta = 6.0 / 29.0
    xyz = np.stack((
        np.where(fx > delta, fx ** 3, 3.0 * delta ** 2 * (fx - 4.0 / 29.0)),
        np.where(fy > delta, fy ** 3, 3.0 * delta ** 2 * (fy - 4.0 / 29.0)),
        np.where(fz > delta, fz ** 3, 3.0 * delta ** 2 * (fz - 4.0 / 29.0)),
    ), axis=-1)
    xyz *= np.array([0.95047, 1.00000, 1.08883], dtype=np.float32)
    matrix = np.array([
        [3.2404542, -1.5371385, -0.4985314],
        [-0.9692660, 1.8760108, 0.0415560],
        [0.0556434, -0.2040259, 1.0572252],
    ], dtype=np.float32)
    linear = xyz @ matrix.T
    cutoff = linear <= 0.0031308
    srgb = np.where(cutoff,
                    12.92 * linear,
                    1.055 * (np.maximum(linear, 0.0) ** (1.0 / 2.4)) - 0.055)
    return np.clip(srgb * 255.0, 0.0, 255.0).astype(np.uint8)


def match_lab_mean_std(tile: np.ndarray, base: np.ndarray) -> np.ndarray:
    tile_lab = srgb_to_lab(tile)
    base_lab = srgb_to_lab(base)
    matched = np.empty_like(tile_lab)
    eps = 1e-6
    for channel in range(3):
        tile_mean = float(tile_lab[..., channel].mean())
        tile_std = float(tile_lab[..., channel].std())
        base_mean = float(base_lab[..., channel].mean())
        base_std = float(base_lab[..., channel].std())
        matched[..., channel] = (
            (tile_lab[..., channel] - tile_mean)
            * (base_std / max(tile_std, eps))
            + base_mean
        )
    return lab_to_srgb(matched)


def cosine_weight(shape: tuple[int, int], canvas_size: tuple[int, int],
                  position: tuple[int, int], feather: int = 64) -> np.ndarray:
    h, w = shape
    x, y = position
    canvas_h, canvas_w = canvas_size
    weight = np.ones((h, w), dtype=np.float32)

    for axis, length in ((0, h), (1, w)):
        if axis == 0:
            fade = min(feather, length)
            if y > 0:
                weight[:fade, :] *= np.linspace(0.0, 1.0, fade, dtype=np.float32)[:, None]
            if y + h < canvas_h:
                weight[-fade:, :] *= np.linspace(1.0, 0.0, fade, dtype=np.float32)[:, None]
        else:
            fade = min(feather, length)
            if x > 0:
                weight[:, :fade] *= np.linspace(0.0, 1.0, fade, dtype=np.float32)[None, :]
            if x + w < canvas_w:
                weight[:, -fade:] *= np.linspace(1.0, 0.0, fade, dtype=np.float32)[None, :]
    # Raised cosine gives a smooth overlap while retaining flat 1.0 centres.
    weight = weight * weight * (3.0 - 2.0 * weight)
    weight = np.maximum(weight, 1e-6)
    return weight


def blend_tiles(stage: Stage, root: Path, layer_names: set[str] | None = None) -> list[Path]:
    outputs: list[Path] = []
    stage_dir = root / "work" / stage.name
    for layer in stage.layers:
        if layer_names and layer.name not in layer_names:
            continue
        layer_dir = stage_dir / layer.name
        base_path = layer_dir / "base.png"
        master_path = layer_dir / "master.png"
        if not base_path.exists() or not master_path.exists():
            raise FileNotFoundError(
                f"missing base/master for {stage.name}/{layer.name}; run master/upscale first"
            )

        master = np.asarray(Image.open(master_path).convert("RGB"), dtype=np.uint8)
        base_full = np.asarray(Image.open(base_path).convert("RGB"), dtype=np.uint8)
        manifest_path = layer_dir / "tiles" / "manifest.json"

        if manifest_path.exists():
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            loop_offset = int(manifest.get("loop_offset", 0))
            padded_h = int(base_full.shape[0]) + (2 * loop_offset if layer.kind == "loop" else 0)
            padded_w = int(base_full.shape[1])
            if layer.kind == "loop":
                base_full_rgb = Image.fromarray(base_full, mode="RGB")
                top = base_full_rgb.crop((0, base_full_rgb.height - loop_offset,
                                          base_full_rgb.width, base_full_rgb.height))
                bottom = base_full_rgb.crop((0, 0, base_full_rgb.width, loop_offset))
                padded_base = Image.new("RGB", (padded_w, padded_h))
                padded_base.paste(top, (0, 0))
                padded_base.paste(base_full_rgb, (0, loop_offset))
                padded_base.paste(bottom, (0, loop_offset + base_full_rgb.height))
                padded_base_arr = np.asarray(padded_base, dtype=np.uint8)
            else:
                padded_base_arr = base_full
            canvas = np.zeros((padded_h, padded_w, 3), dtype=np.float32)
            weight_sum = np.zeros((padded_h, padded_w, 1), dtype=np.float32)
            tile_dir = manifest_path.parent

            for item in manifest["tiles"]:
                x = int(item["x"])
                y = int(item["y"])
                w = int(item["width"])
                h = int(item["height"])
                tile_path = tile_dir / item["file"]
                tile = np.asarray(Image.open(tile_path).convert("RGB"), dtype=np.uint8)
                if y >= 0 and y + h <= padded_h and x >= 0 and x + w <= padded_w:
                    base_crop = padded_base_arr[y:y + h, x:x + w]
                    tile = match_lab_mean_std(tile, base_crop)
                    weight = cosine_weight(
                        (h, w),
                        (padded_h, padded_w),
                        (x, y),
                    )[..., None]
                    canvas[y:y + h, x:x + w] += tile.astype(np.float32) * weight
                    weight_sum[y:y + h, x:x + w] += weight

            if np.all(weight_sum > 0.0):
                blended = np.rint(canvas / weight_sum).astype(np.uint8)
            else:
                blended = base_full
            if layer.kind == "loop":
                # Seam closure after tiled SD.  Crop row 0 comes from the
                # top tile and crop row H-1 from the bottom tile, so their
                # colours differ slightly even after LAB matching.  The
                # padded canvas already carries a continuation copy of rows
                # 0..offset at its bottom (adjacent to row H-1); crossfade
                # the top `offset` rows from that copy into the main crop
                # so the loop wraps without a step (128 rows at 960x540).
                height = layer.height
                offset = loop_offset
                main = blended[offset:offset + height].copy()
                if offset > 0 and offset <= height:
                    t = (np.arange(offset, dtype=np.float32) /
                         float(offset))[:, None, None]
                    continuation = blended[offset + height:
                                          offset + height + offset]
                    main[:offset] = np.rint(
                        continuation.astype(np.float32) * (1.0 - t) +
                        main[:offset].astype(np.float32) * t
                    ).astype(np.uint8)
                blended = main
            elif blended.shape[:2] != (layer.height, layer.width):
                blended = np.asarray(
                    Image.fromarray(blended).resize(
                        (layer.width, layer.height),
                        Image.Resampling.BICUBIC,
                    ),
                    dtype=np.uint8,
                )
        else:
            blended = base_full

        blended_path = layer_dir / "full.png"
        Image.fromarray(blended, mode="RGB").save(blended_path)
        outputs.append(blended_path)
    return outputs


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="bggen blend")
    parser.add_argument("stage")
    parser.add_argument("--layer")
    args = parser.parse_args(argv)
    stage = load_stage(args.stage)
    names = {args.layer} if args.layer else None
    root = Path(args.stage).resolve().parent.parent
    blend_tiles(stage, root, names)
    return 0
