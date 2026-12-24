import argparse
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

from .config import Stage, load_stage


def _median_cut(rgb: np.ndarray, colour_count: int) -> tuple[np.ndarray, np.ndarray]:
    pixels = rgb.reshape(-1, 3).astype(np.int32)
    if pixels.size == 0:
        return np.zeros((0, 3), dtype=np.uint8), np.zeros((1, 3), dtype=np.uint8)
    unique, inverse, counts = np.unique(pixels, axis=0, return_inverse=True, return_counts=True)
    boxes = [(unique, counts)]
    while len(boxes) < colour_count:
        candidate = max(
            enumerate(boxes),
            key=lambda item: (
                float(np.ptp(item[1][0], axis=0).max()) * int(item[1][1].sum()),
                -item[0],
            ),
        )[0]
        colours, box_counts = boxes.pop(candidate)
        if len(colours) <= 1:
            boxes.append((colours, box_counts))
            break
        ranges = np.ptp(colours, axis=0)
        axis = int(np.argmax(ranges))
        order = np.argsort(colours[:, axis], kind="stable")
        split = int(box_counts.sum() // 2)
        accumulated = np.cumsum(box_counts[order])
        position = int(np.searchsorted(accumulated, max(1, split), side="left"))
        position = min(max(position, 1), len(colours) - 1)
        left = order[:position]
        right = order[position:]
        boxes.append((colours[left], box_counts[left]))
        boxes.append((colours[right], box_counts[right]))

    palette = np.empty((len(boxes), 3), dtype=np.uint8)
    for i, (colours, box_counts) in enumerate(boxes):
        weights = box_counts.astype(np.float64)
        palette[i] = np.rint((colours.astype(np.float64) * weights[:, None]).sum(axis=0)
                             / weights.sum()).astype(np.uint8)

    # Chunked nearest-colour search using np.unique's inverse.
    unique, inverse = np.unique(pixels, axis=0, return_inverse=True)
    n_unique = len(unique)
    nearest = np.empty(n_unique, dtype=np.int64)
    chunk = 100000
    for start in range(0, n_unique, chunk):
        part = unique[start:start + chunk].astype(np.int32)
        d = ((part[:, None, :].astype(np.int32) - palette[None, :, :].astype(np.int32)) ** 2).sum(axis=2)
        nearest[start:start + chunk] = np.argmin(d, axis=1)
    indices = nearest[inverse].reshape(rgb.shape[:2])
    if palette.shape[0] > 255:
        raise RuntimeError("median-cut produced more than 255 colours")
    return indices.astype(np.uint8), palette


def finish_layer(stage: Stage, root: Path, layer_names: set[str] | None = None) -> list[Path]:
    outputs: list[Path] = []
    stage_dir = root / "work" / stage.name
    for layer in stage.layers:
        if layer_names and layer.name not in layer_names:
            continue
        layer_dir = stage_dir / layer.name
        full_path = layer_dir / "full.png"
        if not full_path.exists():
            raise FileNotFoundError(f"missing bicubic/full image: {full_path}")
        full = np.asarray(Image.open(full_path).convert("RGB"), dtype=np.uint8)

        if layer.format == "indexed8":
            colour_count = int(layer.quantize.get("colors", 255))
            colour_count = min(255, max(1, colour_count))
            dither = layer.quantize.get("dither", "none")
            if dither not in ("none", "fs"):
                raise ValueError(f"{layer.name}: quantize.dither must be none or fs")
            indices, palette = _median_cut(full, colour_count)
            if dither == "fs":
                source = full.astype(np.int32).copy()
                output = np.zeros(full.shape[:2], dtype=np.uint8)
                palette_i = palette.astype(np.int32)
                h, w = output.shape
                for y in range(h):
                    for x in range(w):
                        old = source[y, x].copy()
                        index = int(np.argmin(((palette_i - old) ** 2).sum(axis=1)))
                        output[y, x] = index
                        error = old - palette_i[index]
                        if x + 1 < w:
                            source[y, x + 1] += error * 7 // 16
                        if y + 1 < h:
                            if x > 0:
                                source[y + 1, x - 1] += error * 3 // 16
                            source[y + 1, x] += error * 5 // 16
                            if x + 1 < w:
                                source[y + 1, x + 1] += error * 1 // 16
                indices = output
                palette_offset = palette
            else:
                palette_offset = palette

            indices = indices.astype(np.uint8) + 1
            data = indices.tobytes(order="C")
            data_path = layer_dir / "final.indexed8.bin"
            data_path.write_bytes(data)
            palette_u32 = np.zeros(256, dtype=np.uint32)
            for i, colour in enumerate(palette_offset, start=1):
                r, g, b = (int(c) for c in colour)
                palette_u32[i] = (r << 16) | (g << 8) | b
            palette_path = layer_dir / "final.palette.bin"
            palette_path.write_bytes(palette_u32.astype("<u4").tobytes())

            final_rgb = np.zeros_like(full)
            for i, colour in enumerate(palette_offset, start=1):
                final_rgb[indices == i] = colour
            final_path = layer_dir / "final.png"
            Image.fromarray(final_rgb, mode="RGB").save(final_path)
            outputs.extend([data_path, palette_path, final_path])
        else:
            # Default alpha is a full-height plane: `np.dstack` cannot stack a
            # scalar, and an RGBA32 layer with no `alpha:` key and no mask
            # used to crash here.
            alpha = np.full(full.shape[:2], 255, dtype=np.uint8)
            mask_path = layer_dir / "full_mask.png"
            if mask_path.exists():
                alpha = np.asarray(
                    Image.open(mask_path).convert("L").filter(ImageFilter.GaussianBlur(1.0)),
                    dtype=np.uint8,
                )
            elif layer.alpha is not None:
                alpha = np.full(full.shape[:2], layer.alpha, dtype=np.uint8)

            rgba = np.dstack((full, alpha)).astype(np.uint8)
            rgb = rgba[:, :, :3].copy()
            a_mask = rgba[:, :, 3]
            transparent = a_mask == 0
            alpha_padded = np.pad(a_mask, ((1, 1), (1, 1)), mode="edge")
            for _ in range(3):
                padded = np.pad(rgb, ((1, 1), (1, 1), (0, 0)), mode="edge")
                neighbour_sum = np.zeros_like(rgb, dtype=np.int32)
                neighbour_count = np.zeros((rgb.shape[0], rgb.shape[1]), dtype=np.int32)
                for dy in range(3):
                    for dx in range(3):
                        if dy == 1 and dx == 1:
                            continue
                        candidate = padded[dy:dy + rgb.shape[0], dx:dx + rgb.shape[1]]
                        candidate_alpha = alpha_padded[dy:dy + rgb.shape[0], dx:dx + rgb.shape[1]]
                        has_alpha = candidate_alpha > 0
                        neighbour_sum += candidate.astype(np.int32) * has_alpha[:, :, None]
                        neighbour_count += has_alpha.astype(np.int32)
                fill = transparent & (neighbour_count > 0)
                rgb[fill] = (
                    neighbour_sum[fill] // np.maximum(neighbour_count[fill], 1)[:, None]
                ).astype(np.uint8)
            rgba[:, :, :3] = rgb
            data_path = layer_dir / "final.rgba32.bin"
            data_path.write_bytes(rgba.tobytes(order="C"))
            final_path = layer_dir / "final.png"
            Image.fromarray(rgba, mode="RGBA").save(final_path)
            outputs.extend([data_path, final_path])
    return outputs


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="bggen finish")
    parser.add_argument("stage")
    parser.add_argument("--layer")
    args = parser.parse_args(argv)
    stage = load_stage(args.stage)
    names = {args.layer} if args.layer else None
    root = Path(args.stage).resolve().parent.parent
    finish_layer(stage, root, names)
    return 0
