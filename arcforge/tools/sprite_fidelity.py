#!/usr/bin/env python3
"""Silhouette fidelity between a reference picture and an ArcForge render.

CARD ART-T task 1 -- a reusable, deterministic metric.  The procedure and
its numbers are fixed by the card and must not change without owner
approval:

  * background colour = pixel ``background_sample`` of the reference; a
    pixel is foreground when the sum of absolute RGB differences to that
    colour exceeds ``foreground_threshold`` (60).
  * cell (x, y) of the WxH render maps to a block of reference pixels:
    scale S reference pixels per cell pixel, so a block spans 1/S
    reference pixels; reference column ``centre_column`` maps to cell
    column W/2 and reference row ``top_row`` (the top of the sprite)
    maps to cell row 1.  A cell's block is the half-open interval
    [c - 1/(2S), c + 1/(2S)) around that cell's reference point on both
    axes, snapped to integer pixel indices with ceil -- pixel i belongs
    to the block iff x0 <= i < x1 -- and clipped to the reference image.
  * a cell is foreground when STRICTLY more than half of its block is
    foreground; a block with no pixels at all is background.
  * render mask = alpha > 0 of base.png.
  * silhouette IoU = |ref AND render| / |ref OR render|.  Two empty
    masks are identical, so their IoU is 1.0.

Everything is integer/Fraction arithmetic: no floating-point rounding,
no randomness, no dict-order dependence, sorted iteration.  Running the
tool twice on the same inputs prints the same bytes.

Usage:
    python3 tools/sprite_fidelity.py --ref library_src/ship/fighter_red_ref.png \
        --transform library_src/ship/fighter_red_ref.transform.json \
        --render out/ship.fighter_red/base.png
"""
import argparse
import json
import math
import struct
import sys
import zlib
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_STYLE = ROOT / "registry" / "styles" / "arcade_16.style.json"

# PNG colour type -> samples per pixel in the file.
_CHANNELS = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}


class MetricError(Exception):
    """A user-facing failure: missing file, unsupported PNG, bad transform."""


# --------------------------------------------------------------------------
# PNG decoding (8-bit, non-interlaced; RGB/RGBA/grey/palette)
# --------------------------------------------------------------------------
def read_png(path):
    """Decode a PNG to (width, height, channels, pixels).

    Colour types 0 and 2 are expanded to RGB, 3 to RGBA through its
    palette (tRNS honoured), 4 to RGBA.  Anything the metric could only
    guess at (other bit depths, interlacing, unknown filter) is refused.
    """
    data = Path(path).read_bytes()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise MetricError("%s: not a PNG file" % path)
    pos, idat, plte, trns, hdr = 8, [], None, None, None
    while pos + 8 <= len(data):
        size, tag = struct.unpack(">I4s", data[pos:pos + 8])
        chunk = data[pos + 8:pos + 8 + size]
        if tag == b"IHDR":
            hdr = struct.unpack(">IIBBBBB", chunk)
        elif tag == b"PLTE":
            plte = chunk
        elif tag == b"tRNS":
            trns = chunk
        elif tag == b"IDAT":
            idat.append(chunk)
        elif tag == b"IEND":
            break
        pos += 12 + size
    if hdr is None or not idat:
        raise MetricError("%s: missing IHDR/IDAT" % path)
    w, h, depth, ctype, _comp, _filt, interlace = hdr
    if depth != 8 or interlace != 0 or ctype not in _CHANNELS:
        raise MetricError("%s: unsupported PNG (bit depth %d, colour type %d, "
                          "interlace %d)" % (path, depth, ctype, interlace))
    raw = zlib.decompress(b"".join(idat))
    nch = _CHANNELS[ctype]
    stride = w * nch
    out = bytearray(h * stride)
    prev = bytearray(stride)
    p = 0
    for y in range(h):
        filt = raw[p]
        p += 1
        line = bytearray(raw[p:p + stride])
        p += stride
        if filt == 1:
            for i in range(nch, stride):
                line[i] = (line[i] + line[i - nch]) & 0xFF
        elif filt == 2:
            for i in range(stride):
                line[i] = (line[i] + prev[i]) & 0xFF
        elif filt == 3:
            for i in range(stride):
                a = line[i - nch] if i >= nch else 0
                line[i] = (line[i] + ((a + prev[i]) >> 1)) & 0xFF
        elif filt == 4:
            for i in range(stride):
                a = line[i - nch] if i >= nch else 0
                b = prev[i]
                c = prev[i - nch] if i >= nch else 0
                pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                pred = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                line[i] = (line[i] + pred) & 0xFF
        elif filt != 0:
            raise MetricError("%s: unknown PNG filter %d" % (path, filt))
        out[y * stride:(y + 1) * stride] = line
        prev = line
    # Normalise to RGB (opaque) or RGBA.
    if ctype == 0:
        rgb = bytearray(w * h * 3)
        for i in range(w * h):
            g = out[i]
            rgb[3 * i] = rgb[3 * i + 1] = rgb[3 * i + 2] = g
        return w, h, 3, bytes(rgb)
    if ctype == 2:
        return w, h, 3, bytes(out)
    if ctype == 3:
        if plte is None:
            raise MetricError("%s: palette PNG without PLTE" % path)
        rgba = bytearray(w * h * 4)
        for i in range(w * h):
            idx = out[i] * 3
            if idx + 3 > len(plte):
                raise MetricError("%s: palette index %d out of range" % (path, out[i]))
            rgba[4 * i:4 * i + 3] = plte[idx:idx + 3]
            rgba[4 * i + 3] = trns[out[i]] if trns is not None and out[i] < len(trns) else 255
        return w, h, 4, bytes(rgba)
    if ctype == 4:
        rgba = bytearray(w * h * 4)
        for i in range(w * h):
            g = out[2 * i]
            rgba[4 * i] = rgba[4 * i + 1] = rgba[4 * i + 2] = g
            rgba[4 * i + 3] = out[2 * i + 1]
        return w, h, 4, bytes(rgba)
    return w, h, nch, bytes(out)


def _rgb(pixels, channels, w, x, y):
    i = (y * w + x) * channels
    return pixels[i], pixels[i + 1], pixels[i + 2]


# --------------------------------------------------------------------------
# Transform
# --------------------------------------------------------------------------
def load_transform(path):
    """Read the per-sprite transform JSON next to the reference picture.

    Every reference-space value becomes an exact Fraction, so the block
    edges do not depend on binary floating point.
    """
    doc = json.loads(Path(path).read_text())
    for key in ("image", "scale_ref_per_cell", "centre_column", "top_row"):
        if key not in doc:
            raise MetricError("%s: missing %r" % (path, key))
    try:
        scale = Fraction(str(doc["scale_ref_per_cell"]))
        centre = Fraction(str(doc["centre_column"]))
        top = Fraction(str(doc["top_row"]))
        threshold = int(doc.get("foreground_threshold", 60))
        sample = tuple(int(v) for v in doc.get("background_sample", (5, 5)))
    except (ValueError, TypeError) as exc:
        raise MetricError("%s: bad transform value (%s)" % (path, exc))
    if scale <= 0:
        raise MetricError("%s: scale_ref_per_cell must be > 0" % path)
    if len(sample) != 2:
        raise MetricError("%s: background_sample must be [x, y]" % path)
    size = doc.get("image_size")
    return {
        "image": doc["image"],
        "image_size": tuple(size) if size else None,
        "scale": scale,
        "block": 1 / scale,
        "centre_column": centre,
        "top_row": top,
        "background_sample": sample,
        "foreground_threshold": threshold,
    }


def cell_block(transform, cell_w, cell_h, x, y):
    """Reference-pixel interval [x0, x1) x [y0, y1) of cell (x, y)."""
    half = transform["block"] / 2
    cx = transform["centre_column"] + (Fraction(x) - Fraction(cell_w, 2)) * transform["block"]
    cy = transform["top_row"] + Fraction(y) * transform["block"]
    # ceil on both edges: pixel i belongs iff x0 <= i < x1.
    return (math.ceil(cx - half), math.ceil(cx + half),
            math.ceil(cy - half), math.ceil(cy + half))


# --------------------------------------------------------------------------
# Masks
# --------------------------------------------------------------------------
def reference_masks(ref_path, transform, cell_w, cell_h):
    """(image-space foreground count, per-cell mask over cell_w x cell_h)."""
    w, h, channels, pixels = read_png(ref_path)
    if transform["image_size"] and tuple(transform["image_size"]) != (w, h):
        raise MetricError("%s: image_size %s but the file is %dx%d"
                          % (ref_path, list(transform["image_size"]), w, h))
    bx, by = transform["background_sample"]
    if not (0 <= bx < w and 0 <= by < h):
        raise MetricError("%s: background_sample outside the image" % ref_path)
    bg = _rgb(pixels, channels, w, bx, by)
    threshold = transform["foreground_threshold"]
    # Integral image of the foreground mask: one pass, O(1) per block.
    stride = w + 1
    integ = [0] * (stride * (h + 1))
    foreground_px = 0
    for y in range(h):
        row_sum = 0
        base = y * w * channels
        for x in range(w):
            i = base + x * channels
            if (abs(pixels[i] - bg[0]) + abs(pixels[i + 1] - bg[1])
                    + abs(pixels[i + 2] - bg[2])) > threshold:
                row_sum += 1
            integ[(y + 1) * stride + (x + 1)] = integ[y * stride + (x + 1)] + row_sum
    foreground_px = integ[h * stride + w]

    def block_sum(x0, x1, y0, y1):
        x0, y0 = max(0, x0), max(0, y0)
        x1, y1 = min(w, x1), min(h, y1)
        if x1 <= x0 or y1 <= y0:
            return 0, 0
        total = (integ[y1 * stride + x1] - integ[y0 * stride + x1]
                 - integ[y1 * stride + x0] + integ[y0 * stride + x0])
        return total, (x1 - x0) * (y1 - y0)

    cells = [0] * (cell_w * cell_h)
    for yy in range(cell_h):
        row = yy * cell_w
        for xx in range(cell_w):
            x0, x1, y0, y1 = cell_block(transform, cell_w, cell_h, xx, yy)
            fg, total = block_sum(x0, x1, y0, y1)
            # strictly more than half of the block
            if total and 2 * fg > total:
                cells[row + xx] = 1
    return foreground_px, cells, (w, h), bg


def render_mask(render_path):
    """(alpha>0 cell mask, size, foreground cells)."""
    w, h, channels, pixels = read_png(render_path)
    cells = [0] * (w * h)
    for i in range(w * h):
        if channels == 3 or pixels[i * channels + 3] > 0:
            cells[i] = 1
    return cells, (w, h)


def silhouette_iou(a, b):
    """(IoU, intersection, union) of two 0/1 masks of equal length."""
    if len(a) != len(b):
        raise MetricError("mask length mismatch: %d vs %d" % (len(a), len(b)))
    inter = union = 0
    for x, y in zip(a, b):
        if x or y:
            union += 1
            if x and y:
                inter += 1
    if not union:
        return 1.0, 0, 0          # two empty masks are identical
    return inter / union, inter, union


def opaque_colours(w, h, channels, pixels):
    """Sorted list of distinct RGB triples of the non-transparent pixels."""
    cols = set()
    for i in range(w * h):
        o = i * channels
        if channels == 4 and pixels[o + 3] == 0:
            continue
        cols.add((pixels[o], pixels[o + 1], pixels[o + 2]))
    return sorted(cols)


def ramp_tones(colours, style_doc):
    """(sorted style-pack tones used, sorted colours outside the pack)."""
    lookup = {}
    ramps = style_doc.get("ramps", {})
    for ramp in sorted(ramps):
        for tone in sorted(ramps[ramp]):
            rgb = ramps[ramp][tone]
            if isinstance(rgb, list) and len(rgb) == 3:
                lookup.setdefault(tuple(rgb), "%s.%s" % (ramp, tone))
    used, unmapped = set(), []
    for rgb in colours:
        name = lookup.get(rgb)
        if name is None:
            unmapped.append(list(rgb))
        else:
            used.add(name)
    return sorted(used), sorted(unmapped)


# --------------------------------------------------------------------------
# Measurement
# --------------------------------------------------------------------------
def measure(ref_path, transform_path, render_path, style_path=DEFAULT_STYLE):
    """Run the whole metric and return a JSON-ready report."""
    transform = load_transform(transform_path)
    ref_cells_px, ref_mask, ref_size, bg = reference_masks(
        ref_path, transform, *_render_size(render_path))
    render_cells, render_size = render_mask(render_path)
    if len(ref_mask) != len(render_cells):
        raise MetricError("cell grid mismatch: reference %s vs render %s"
                          % (ref_size, render_size))
    iou, inter, union = silhouette_iou(ref_mask, render_cells)
    w, h, channels, pixels = read_png(render_path)
    colours = opaque_colours(w, h, channels, pixels)
    style_doc = json.loads(Path(style_path).read_text())
    tones, unmapped = ramp_tones(colours, style_doc)
    return {
        "reference": {
            "path": str(ref_path),
            "size": list(ref_size),
            "background": list(bg),
            "foreground_px": ref_cells_px,
        },
        "transform": {
            "image": transform["image"],
            "image_size": list(transform["image_size"] or ref_size),
            "scale_ref_per_cell": float(transform["scale"]),
            "block_ref_px": float(transform["block"]),
            "centre_column": int(transform["centre_column"]),
            "top_row": int(transform["top_row"]),
            "background_sample": list(transform["background_sample"]),
            "foreground_threshold": transform["foreground_threshold"],
        },
        "render": {
            "path": str(render_path),
            "size": list(render_size),
            "foreground_cells": sum(render_cells),
            "distinct_opaque_colours": len(colours),
            "ramp_tones_used": tones,
            "colours_outside_style_pack": unmapped,
        },
        "masks": {
            "reference_cells": sum(ref_mask),
            "render_cells": sum(render_cells),
            "intersection": inter,
            "union": union,
        },
        "silhouette_iou": iou,
    }


def _render_size(render_path):
    w, h, _c, _p = read_png(render_path)
    return w, h


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Silhouette IoU between a reference picture and a render.")
    ap.add_argument("--ref", required=True, help="reference picture (PNG)")
    ap.add_argument("--transform", required=True,
                    help="transform JSON next to the picture")
    ap.add_argument("--render", required=True, help="base.png of the render")
    ap.add_argument("--style", default=str(DEFAULT_STYLE),
                    help="style pack used to name the ramp tones")
    args = ap.parse_args(argv)
    try:
        report = measure(args.ref, args.transform, args.render, args.style)
    except (MetricError, OSError, ValueError) as exc:
        print("sprite_fidelity: %s" % exc, file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
