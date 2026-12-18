#!/usr/bin/env python3
"""kid2ship -- turn a hand-drawn top-down ship into an ArcForge ship.

Prototype/reference implementation.

The important differences from the first prototype are:
  * cleanup is conservative: thin connected fins/legs are no longer destroyed by
    a large erosion/opening pass;
  * symmetry is inferred from paired cell evidence, with a ``balanced`` mode
    that preserves strong one-sided features without copying tiny scribbles;
  * the pixel silhouette is kept as the primary source of truth instead of
    letting morphology redraw it afterwards;
  * preview colours come from the selected ArcForge ramp instead of a hardcoded
    red palette;
  * the detected colour family is reported explicitly, and a compatible ramp
    is selected from the installed style pack when available.

Usage:
  python3 kid2ship.py drawing.svg --name red_kid
  python3 kid2ship.py drawing.svg --name red_kid --root /path/to/arcforge --install

Dependencies: numpy + Pillow; SVG input additionally needs cairosvg.
"""

import argparse
import colorsys
import glob
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
from collections import deque

import numpy as np
from PIL import Image, ImageDraw


# ---------------------------------------------------------------------------
# basic array helpers

def shift(m, dy, dx, fill=False):
    out = np.full_like(m, fill)
    h, w = m.shape
    ys, yd = ((slice(dy, h), slice(0, h - dy)) if dy >= 0
              else (slice(0, h + dy), slice(-dy, h)))
    xs, xd = ((slice(dx, w), slice(0, w - dx)) if dx >= 0
              else (slice(0, w + dx), slice(-dx, w)))
    out[ys, xs] = m[yd, xd]
    return out


def dilate(m, r):
    if r <= 0:
        return m.copy()
    out = m.copy()
    for dy in range(-r, r + 1):
        for dx in range(-r, r + 1):
            out |= shift(m, dy, dx)
    return out


def erode(m, r):
    if r <= 0:
        return m.copy()
    return ~dilate(~m, r)


def close(m, r=1):
    return erode(dilate(m, r), r)


def components(m, conn=8):
    h, w = m.shape
    lab = np.zeros((h, w), np.int32)
    n = 0
    sizes = [0]
    nb = [(1, 0), (-1, 0), (0, 1), (0, -1)]
    if conn == 8:
        nb += [(1, 1), (1, -1), (-1, 1), (-1, -1)]
    for y in range(h):
        for x in range(w):
            if m[y, x] and not lab[y, x]:
                n += 1
                q = deque([(y, x)])
                lab[y, x] = n
                c = 0
                while q:
                    cy, cx = q.popleft()
                    c += 1
                    for dy, dx in nb:
                        ny, nx = cy + dy, cx + dx
                        if (0 <= ny < h and 0 <= nx < w and
                                m[ny, nx] and not lab[ny, nx]):
                            lab[ny, nx] = n
                            q.append((ny, nx))
                sizes.append(c)
    return lab, sizes


def largest(m):
    lab, sizes = components(m, 8)
    if len(sizes) < 2:
        return m.copy()
    return lab == (1 + int(np.argmax(sizes[1:])))


def remove_small_components(m, min_area):
    lab, sizes = components(m, 8)
    if len(sizes) < 2:
        return m.copy()
    keep = np.zeros(len(sizes), dtype=bool)
    keep[1:] = np.asarray(sizes[1:]) >= int(min_area)
    return m & keep[lab]


def keep_main_and_nearby(m, min_area=3, near_radius=10):
    """Keep the main hull plus meaningful nearby appendages.

    A separate black engine/foot can be disconnected from a coloured hull.
    Keeping only the largest component loses it. We instead retain secondary
    components that are physically close to the main drawing, while rejecting
    distant paper scribbles.
    """
    lab, sizes = components(m, 8)
    if len(sizes) < 2:
        return m.copy(), 1
    main_id = 1 + int(np.argmax(sizes[1:]))
    main = lab == main_id
    near = dilate(main, near_radius)
    keep = np.zeros(len(sizes), dtype=bool)
    keep[main_id] = True
    count = 1
    for i in range(1, len(sizes)):
        if i == main_id or sizes[i] < min_area:
            continue
        comp = lab == i
        if np.any(near & comp):
            keep[i] = True
            count += 1
    return m & keep[lab], count


# A mask that grows by at least this factor under fill_holes is being filled
# because of a drawn page frame, not because of the ship (measured over the
# 30 line drawings of assests_ai_ff/: framed 4.76 and 5.68 against the
# post-close mask, largest legit 3.81; red_kid/green_kid 1.00), and the strip
# is accepted only if the filled area then collapses to this fraction of the
# pre-strip fill. See cut_out below and
# docs/experiments/kid2ship-line-art-paint.md §5.
FRAME_FILL_RATIO = 4.5
FRAME_COLLAPSE = 0.70


def fill_holes(m):
    h, w = m.shape
    seen = np.zeros_like(m)
    q = deque()
    for y in range(h):
        for x in (0, w - 1):
            if not m[y, x] and not seen[y, x]:
                seen[y, x] = True
                q.append((y, x))
    for x in range(w):
        for y in (0, h - 1):
            if not m[y, x] and not seen[y, x]:
                seen[y, x] = True
                q.append((y, x))
    while q:
        y, x = q.popleft()
        for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            ny, nx = y + dy, x + dx
            if (0 <= ny < h and 0 <= nx < w and not m[ny, nx]
                    and not seen[ny, nx]):
                seen[ny, nx] = True
                q.append((ny, nx))
    return ~seen


def rgb2hsv(a):
    r = a[..., 0] / 255.0
    g = a[..., 1] / 255.0
    b = a[..., 2] / 255.0
    mx = np.maximum(np.maximum(r, g), b)
    mn = np.minimum(np.minimum(r, g), b)
    d = mx - mn
    h = np.zeros_like(mx)
    k = d > 1e-9
    rc = k & (mx == r)
    gc = k & (mx == g) & ~rc
    bc = k & ~rc & ~gc
    h[rc] = ((g - b)[rc] / d[rc]) % 6
    h[gc] = (b - r)[gc] / d[gc] + 2
    h[bc] = (r - g)[bc] / d[bc] + 4
    return h * 60.0, np.where(mx > 0, d / np.maximum(mx, 1e-9), 0), mx


def circular_distance(a, b):
    return np.abs((a - b + 180.0) % 360.0 - 180.0)


def make_dark_mask(arr, value=0.56, saturation=0.58):
    """Detect genuinely black/grey drawing marks independently of hue.

    This is deliberately separate from the foreground mask. A black pencil
    detail inside a red hull should survive even when its cell coverage is too
    small to influence the hull silhouette. Bright paper is excluded by the
    value threshold, while low-saturation dark marks capture graphite/black
    crayon and the grey-black engine area.
    """
    _, sat, val = rgb2hsv(arr)
    # Black/graphite is primarily low-value + low-saturation. Do not treat
    # dark saturated green/red paint as black merely because it is dark.
    return (val <= value) & (sat <= saturation * 0.72)


# ---------------------------------------------------------------------------
# image input / foreground extraction

def load_image(path, size=1024):
    if path.lower().endswith(".svg"):
        try:
            import cairosvg
        except ImportError:
            sys.exit("SVG input needs: pip install cairosvg  (or rasterise it yourself and pass a PNG)")
        fd, tmp = tempfile.mkstemp(suffix=".png")
        os.close(fd)
        try:
            cairosvg.svg2png(url=path, write_to=tmp,
                             output_width=size, output_height=size)
            im = Image.open(tmp)
            im.load()
        finally:
            try:
                os.remove(tmp)
            except OSError:
                pass
    else:
        im = Image.open(path)
        im.load()
    if im.mode in ("RGBA", "LA"):
        bg = Image.new("RGBA", im.size, (255, 255, 255, 255))
        bg.alpha_composite(im.convert("RGBA"))
        im = bg
    return im.convert("RGB")


def cut_out(img, work=256, thr=40.0, despur=1, keep_radius=10):
    """Return resized RGB array, conservative foreground mask and paper colour.

    The old version used erosion(dilation(...)) followed by another erosion/
    dilation opening. That could delete legitimate thin fins, legs and engines.
    Here we close tiny gaps, fill enclosed holes, keep the main component, and
    only remove genuinely tiny disconnected components.
    """
    w0, h0 = img.size
    sc = work / max(w0, h0)
    im = img.resize((max(1, round(w0 * sc)), max(1, round(h0 * sc))), Image.BOX)
    a = np.asarray(im).astype(np.float64)
    h, w, _ = a.shape
    r = max(2, int(0.03 * min(h, w)))
    ring = np.concatenate([
        a[:r].reshape(-1, 3), a[-r:].reshape(-1, 3),
        a[:, :r].reshape(-1, 3), a[:, -r:].reshape(-1, 3)
    ])
    bg = np.median(ring, axis=0)
    m = np.sqrt(((a - bg) ** 2).sum(axis=2)) > thr

    # One-pixel closing removes scanning gaps without eating thin appendages.
    m = close(m, 1)

    # A page frame -- the rectangle some sheets are drawn or scanned with --
    # encloses the SHEET, not the ship: fill_holes would turn the mask into
    # the whole page and the sprite would render as a blank rectangle
    # (docs/experiments/kid2ship-line-art-paint.md §5: A004/A007 expand
    # 4.76x/5.68x under the fill where the largest legitimate expansion in
    # the 30-drawing folder is 3.81x, and neither crayon drawing expands at
    # all, 1.00x). The frame is exactly the wall between an enclosed hole
    # (the paper inside the sheet) and the flood-reached outside -- pixels
    # that have both within reach -- so it can be removed without touching
    # the drawing: the ship's own outline separates two ENCLOSED regions and
    # is therefore never part of the wall. The reach is 2 px, not 1: the
    # frames in that folder are two work px thick (A004 rows 7-8 with the
    # paper at 9+, A007 rows 191-192 with paper at <=190 and outside at
    # >=193), and a 1-px reach only catches the frame row touching the
    # paper, leaving the other row as a full-width bar across the sprite.
    # Strip the wall, fill again, and require the filled area to actually
    # collapse; otherwise keep the old behaviour rather than eat the
    # drawing.
    filled0 = fill_holes(m)
    if filled0.sum() >= FRAME_FILL_RATIO * max(1.0, float(m.sum())):
        wall = m & dilate(filled0 & ~m, 2) & dilate(~filled0, 2)
        cand = close(m & ~wall, 1)
        filled1 = fill_holes(cand)
        if filled1.sum() <= FRAME_COLLAPSE * filled0.sum():
            m = filled1
        else:
            m = filled0
    else:
        m = filled0

    # Do NOT keep only the largest component. Black/dark feet, engines or
    # outlines can be disconnected from the coloured hull.
    min_area = max(3, int((despur * 2 + 1) ** 2 * 0.30)) if despur else 3
    m, kept_components = keep_main_and_nearby(
        m, min_area=min_area, near_radius=max(6, keep_radius))

    return a, m, bg, kept_components


# ---------------------------------------------------------------------------
# symmetry / pixel-grid reconstruction

def find_axis(m):
    ys, xs = np.nonzero(m)
    c = float(xs.mean())
    h, w = m.shape
    best = (-1.0, c)
    lo = max(0, int(2 * (c - 0.15 * w)))
    hi = min(2 * (w - 1), int(2 * (c + 0.15 * w)))
    for a2 in range(lo, hi + 1):
        axis = a2 / 2.0
        idx = np.rint(2 * axis - np.arange(w)).astype(int)
        ok = (idx >= 0) & (idx < w)
        f = np.zeros_like(m)
        f[:, ok] = m[:, idx[ok]]
        u = (m | f).sum()
        s = (m & f).sum() / u if u else 0
        if s > best[0]:
            best = (s, axis)
    return best[1], best[0]


def sample_cells(arr, mask, axis, y0, s, W, H, m, ss=5):
    """Return left/right cell coverage and a symmetric colour estimate."""
    A = axis + 0.5
    cx = np.arange(W)[:, None] + (np.arange(ss)[None, :] + 0.5) / ss
    cy = np.arange(H)[:, None] + (np.arange(ss)[None, :] + 0.5) / ss
    X = A + (cx - W / 2.0) / s
    Y = y0 + (cy - m) / s
    Xi = np.clip(np.floor(X).astype(int), 0, mask.shape[1] - 1)
    Yi = np.clip(np.floor(Y).astype(int), 0, mask.shape[0] - 1)
    inb = (X >= 0) & (X < mask.shape[1])
    inbY = (Y >= 0) & (Y < mask.shape[0])
    cov = np.zeros((H, W), dtype=float)
    col = np.zeros((H, W, 3), dtype=float)
    wsum = np.zeros((H, W), dtype=float)
    for iy in range(ss):
        for ix in range(ss):
            yy = Yi[:, iy][:, None]
            xx = Xi[:, ix][None, :]
            ok = inbY[:, iy][:, None] & inb[:, ix][None, :]
            mv = mask[yy, xx] & ok
            cov += mv
            col += arr[yy, xx] * mv[..., None]
            wsum += mv
    cov /= ss * ss
    col = np.where(wsum[..., None] > 0,
                   col / np.maximum(wsum[..., None], 1), 0)
    rcov = cov[:, ::-1]
    rcol = col[:, ::-1]
    wt = cov[..., None] + rcov[..., None]
    colS = np.where(
        wt > 0,
        (col * cov[..., None] + rcol * rcov[..., None]) /
        np.maximum(wt, 1e-9),
        0
    )
    return cov, rcov, colS


def infer_symmetric_coverage(left, right, mode="balanced"):
    """Infer intended symmetric coverage from two noisy halves.

    ``balanced`` is deliberately conservative:
      - pixels supported by both sides behave like normal averaging;
      - a strong feature on only one side is retained and mirrored;
      - weak one-sided marks are rejected.

    This is much closer to how a child's approximately symmetric drawing
    should be interpreted than simply averaging every pixel.
    """
    if mode == "avg":
        return (left + right) * 0.5
    if mode == "union":
        return np.maximum(left, right)
    if mode == "intersect":
        return np.minimum(left, right)

    mx = np.maximum(left, right)
    mn = np.minimum(left, right)
    both = mn >= 0.12
    strong_one = (mx >= 0.42) & ~both
    c = np.zeros_like(mx)
    c[both] = 0.5 * (mx[both] + mn[both])
    # A strong one-sided feature is likely a real hand-drawn appendage.
    c[strong_one] = mx[strong_one] * 0.94
    # Weaker evidence is retained enough for the thin-feature recovery pass.
    mid = ~(both | strong_one)
    c[mid] = mx[mid] * 0.58
    return c


def tidy(fg):
    """Very light pixel cleanup; preserve designed notches and protrusions."""
    # Remove isolated single pixels only.
    n = np.zeros_like(fg, dtype=np.int16)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if (dy, dx) != (0, 0):
                n += shift(fg, dy, dx).astype(np.int16)
    fg = fg & (n >= 1)

    # Fill a single-pixel pinhole, but do not perform broad hole filling here.
    n = np.zeros_like(fg, dtype=np.int16)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if (dy, dx) != (0, 0):
                n += shift(fg, dy, dx).astype(np.int16)
    fg = fg | (~fg & (n >= 8))
    return fg


def preserve_thin_features(fg, evidence, threshold, rounds=2):
    """Recover thin connected structures without reopening isolated noise."""
    out = fg.copy()
    for _ in range(rounds):
        n = np.zeros_like(out, dtype=np.int16)
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                if (dy, dx) != (0, 0):
                    n += shift(out, dy, dx).astype(np.int16)
        candidate = (~out) & (evidence >= threshold * 0.72) & (n >= 2)
        out |= candidate
    return out


# ---------------------------------------------------------------------------
# style / colour

STYLES_FALLBACK = {
    "arcade_16": {
        "steel": [112, 120, 140],
        "red": [230, 48, 54],
        "blue": [48, 110, 230],
        "gold": [230, 170, 40],
        # Only ramps that exist in a real arcade_16*.style.json may appear
        # here: this dict is what --colour uses when --root is not given, so
        # a ramp invented here would be offered to the archetype as if the
        # registry had it. (There is no green in arcade_16.)
    }
}


def load_styles(root):
    out = {}
    if root:
        for f in sorted(glob.glob(os.path.join(
                root, "registry", "styles", "arcade_16*.style.json"))):
            with open(f, encoding="utf-8") as fh:
                d = json.load(fh)
            n = d["style_pack"]
            if n.endswith("min3"):
                continue
            # Generated by --colour drawn for one specific drawing: a
            # derived pack, not a candidate. Letting it back in would make
            # `--colour ramp` (and the next drawn run) able to pick another
            # drawing's measured colour as its base style.
            if "_drawn_" in n:
                continue
            out[n] = {
                r: d["ramps"][r]["base"]
                for r in d["ramps"]
                if "base" in d["ramps"][r]
            }
    return out or STYLES_FALLBACK


def dominant_hue(col, fg):
    h, sat, v = rgb2hsv(col)
    sel = fg & (sat > 0.20) & (v > 0.12)
    if sel.sum() < max(4, 0.10 * fg.sum()):
        return None
    hist = np.zeros(36)
    for hh, ww in zip(h[sel], (sat * v)[sel]):
        hist[int(hh // 10) % 36] += ww
    # Smooth a little so crayon texture doesn't create a false narrow peak.
    hist = hist + np.roll(hist, 1) + np.roll(hist, -1)
    return float((np.argmax(hist) * 10 + 5) % 360)


def hue_of_rgb(c):
    h, s, v = colorsys.rgb_to_hsv(c[0] / 255.0, c[1] / 255.0, c[2] / 255.0)
    return h * 360.0, s, v


def pick_style(mean_rgb, hue0, styles, forced):
    cands = []
    for sn, ramps in styles.items():
        if forced and sn != forced:
            continue
        for rn, c in ramps.items():
            h, sa, va = hue_of_rgb(c)
            cands.append((sn, rn, h, sa, va, c))

    if not cands:
        return "arcade_16", "steel"

    if hue0 is None:
        steels = [x for x in cands if x[1] == "steel"]
        return (steels[0][0], steels[0][1]) if steels else (cands[0][0], cands[0][1])

    coloured = [x for x in cands if x[1] != "steel" and x[3] > 0.15]
    pool = coloured or cands

    def key(t):
        sn, rn, h, sa, va, c = t
        dh = float(circular_distance(h, hue0))
        rgbdist = sum((float(a) - float(b)) ** 2 for a, b in zip(mean_rgb, c))
        return (round(dh / 10.0), dh, rgbdist)

    best = min(pool, key=key)

    # Tie-break toward arcade_16, the plain documented default pack. A
    # variant pack (dusk, mint, ...) often sits a degree or two closer to
    # the dominant hue purely because its ramps were tuned around it, and
    # that is not a reason to re-paint a red ship in dusk's orange-red.
    # Only when arcade_16 can actually match the hue (within 15 degrees)
    # does it get the vote; otherwise the variant wins on merit.
    a16 = [t for t in pool if t[0] == "arcade_16"]
    if a16:
        b16 = min(a16, key=key)
        if float(circular_distance(b16[2], hue0)) <= 15.0:
            return b16[0], b16[1]
    return best[0], best[1]


def ramp_colour(styles, style, ramp):
    return tuple(int(x) for x in styles.get(style, {}).get(
        ramp, STYLES_FALLBACK["arcade_16"].get(ramp, [128, 128, 128])))


def make_ramp_palette(base):
    """Create stable light/base/shadow colours from an ArcForge base ramp."""
    h, s, v = colorsys.rgb_to_hsv(base[0] / 255.0, base[1] / 255.0, base[2] / 255.0)
    # Keep hue/saturation; only alter value. This works for green/blue/red/etc.
    def rgb(vv):
        r, g, b = colorsys.hsv_to_rgb(h, s, max(0.0, min(1.0, vv)))
        return (round(r * 255), round(g * 255), round(b * 255))
    return {"shadow": rgb(v * 0.62), "base": tuple(base), "light": rgb(min(1.0, v * 1.30 + 0.03))}


def make_source_palette(hue0, sat0, val0):
    """Build a restrained palette from the actual child's colour.

    The old version artificially boosted saturation/value, which made a
    photographed crayon drawing look like a neon game sprite. Keep the
    measured colour family and only add modest light/shadow separation.

    An achromatic source gets an achromatic palette. The saturation floor
    (>= 0.38) used to apply to everything, and on a pen-and-ink line
    drawing -- where the measured saturation is ~0.00 and the hue is the
    circular mean of JPEG noise -- it manufactured a colour the page does
    not have: every greyscale ship in the batch came back green or pink.
    """
    if hue0 is None:
        return {"shadow": (55, 60, 68), "base": (125, 130, 140), "light": (195, 200, 210)}
    s_raw = float(sat0) if sat0 is not None else 0.58
    v_raw = float(val0) if val0 is not None else 0.62
    if s_raw < 0.10:
        # No hue to keep: shade the measured value and stop there.
        v = max(0.35, min(0.94, v_raw))

        def g(vv):
            x = int(round(max(0.0, min(1.0, vv)) * 255))
            return (x, x, x)

        return {"shadow": g(v * 0.58), "base": g(v),
                "light": g(min(0.98, v * 1.12))}
    h = hue0 / 360.0
    s = max(0.38, min(0.88, s_raw))
    v = max(0.40, min(0.82, v_raw))
    def rgb(vv, ss):
        r, g, b = colorsys.hsv_to_rgb(h, max(0.0, min(1.0, ss)), max(0.0, min(1.0, vv)))
        return tuple(round(x * 255) for x in (r, g, b))
    return {
        "shadow": rgb(v * 0.62, min(0.92, s * 1.05)),
        "base": rgb(v, s),
        "light": rgb(min(0.94, v * 1.20), min(0.82, s * 0.90)),
    }


def median_colour(colS, mask):
    """Per-channel median of the sampled cell colours under ``mask``.

    The mean is dragged toward the paper by anti-aliased and lightly
    covered cells, so it reports a washed-out version of the colour the
    child actually drew. The median is not.
    """
    if not mask.any():
        return np.array([128.0, 128.0, 128.0])
    return np.median(colS[mask], axis=0)


def pigment_colour(arr, m, bg, fill_cells, y0, s, axis, mg, W, H, quantile=0.5):
    """The colour the child actually laid down, measured at WORK resolution.

    ``median_colour`` above works on cell colours, and a cell colour is the
    average of its subsamples -- so every cell that is only partly covered
    (and every anti-aliased edge) averages in paper and pulls the result
    toward the sheet. On red_kid that is the difference between the crayon
    pigment (~148,50,45) and a dusty rose (172,94,91).

    Work-resolution pixels are not averaged over anything. Which half of
    them is the fill depends on what the page is made of, and both halves
    are taken over ``fill_cells`` -- the cells the caller considers "not a
    mark", which for a line drawing is deliberately stricter than the cells
    it will PAINT as the fill (see build()): a cell that is 40 % ink still
    belongs to the hull, but it must not be allowed to drag the measured
    sheet colour toward the ink:

    * a crayon drawing is a colour with some marks in it -- take the pixels
      whose distance from the paper is at or above the ``quantile`` (0.5 =
      the strongest half, i.e. drop the palest, most washed-out half);
    * a line drawing is paper with some marks on it -- take the OTHER half,
      at or below the ``quantile``. The strongest half of a line drawing's
      body is the ink, and filling the hull with ink is how a white ship
      became a black blob (see ``line_art`` below).

    Returns ``(pigment, ink, line_art)``:

    * ``pigment`` -- the fill colour above, or None if there is nothing;
    * ``ink`` -- the median of the farthest 5 % from the paper, over EVERY
      drawing pixel (the page, not just the body): the darkest mark actually
      on the sheet. On a crayon drawing that is the crayon pressed hard; on
      a line drawing it is the pen line;
    * ``line_art`` -- True when the sheet itself sits inside ``fill_cells``:
      the median distance from the paper is under a tenth of the darkest
      mark, so neither half separates mark from paper the way it does on a
      crayon drawing. The fill is then the sheet (the inside of the outline
      is paper), which is correct -- but it must not be mistaken for the
      colour that was drawn with -- hence ``ink``.
    """
    ys, xs = np.nonzero(m)
    if ys.size == 0:
        return None, None, False
    # Inverse of sample_cells' forward map: cell = f(work pixel).
    A = axis + 0.5
    cx = np.floor(W / 2.0 + (xs - A) * s).astype(int)
    cy = np.floor(mg + (ys - y0) * s).astype(int)
    ok = (cx >= 0) & (cx < W) & (cy >= 0) & (cy < H)
    sel = np.zeros(ys.size, dtype=bool)
    sel[ok] = fill_cells[cy[ok], cx[ok]]
    if sel.sum() < 32:
        # Degenerate mapping (or a body that never materialised): fall back
        # to every drawing pixel rather than returning nothing.
        sel = np.ones(ys.size, dtype=bool)
    px = arr[ys[sel], xs[sel]]
    d = np.sqrt(((px - np.asarray(bg, dtype=float)) ** 2).sum(axis=1))

    # The ink is a property of the PAGE, not of the body: a line drawing's
    # darkest marks are its outlines, and those are often classified as trim
    # or dark detail rather than body, so restricting this to the body mask
    # would report the paper as the ink. It is measured first because
    # ``line_art`` decides which half of the body is the fill.
    px_all = arr[ys, xs]
    d_all = np.sqrt(((px_all - np.asarray(bg, dtype=float)) ** 2).sum(axis=1))
    dmax = float(d_all.max())
    ink = None
    line_art = False
    if dmax > 0.0:
        tail = px_all[d_all >= np.quantile(d_all, 0.95)]
        if tail.size:
            ink = np.median(tail, axis=0)
        line_art = bool(np.median(d) < 0.12 * dmax)

    if line_art:
        # The sheet is the fill, so the fill is the PALE half of the body.
        pick = px[d <= np.quantile(d, quantile)]
    else:
        pick = px[d >= np.quantile(d, quantile)]
    if pick.size == 0:
        pick = px
    pig = np.median(pick, axis=0)
    if ink is None:
        ink = pig
    return pig, ink, line_art


def differs_from_steel(rgb, steel, hue_gap=30.0, min_sat=0.18):
    """True when a measured colour is clearly not the steel ramp.

    Hue alone is not enough: a desaturated grey has an essentially random
    hue, so a grey trim would look like a mismatch against grey-blue steel
    purely by noise. Require real saturation before trusting the hue gap.
    """
    th, ts, _tv = hue_of_rgb(rgb)
    sh, _ss, _sv = hue_of_rgb(steel)
    return ts > min_sat and circular_distance(th, sh) > hue_gap


def write_drawn_style(root, name, base_pack, drawn, drawn_trim):
    """Copy the chosen base pack and add the measured ramps to a NEW file.

    The base pack itself is never touched: this reads it, deep-copies the
    whole document (so every schema-required field is carried over
    verbatim), and writes arcade_16_drawn_<name>.style.json alongside.
    """
    src = os.path.join(root, "registry", "styles", "%s.style.json" % base_pack)
    with open(src, encoding="utf-8") as fh:
        base = json.load(fh)
    doc = json.loads(json.dumps(base))
    doc["style_pack"] = "arcade_16_drawn_%s" % name
    doc["description"] = (
        "%s plus the 'drawn' ramp measured from %s (strongest-half median of "
        "the body's work-resolution drawing pixels, value-only shading). "
        "Generated by kid2ship --colour drawn."
    ) % (base.get("description", base_pack), name)
    ramps = dict(doc.get("ramps") or {})
    ramps["drawn"] = drawn
    if drawn_trim:
        ramps["drawn_trim"] = drawn_trim
    doc["ramps"] = ramps
    out = os.path.join(root, "registry", "styles",
                       "%s.style.json" % doc["style_pack"])
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, indent=1)
        fh.write("\n")
    return doc["style_pack"], out, doc


# ---------------------------------------------------------------------------
# shapes / anchors

def rect_runs(mask, role, layer, tone, fill_name, W):
    shapes = []
    left = mask[:, :W // 2] & (tone[:, :W // 2] == tone)
    # This function is replaced below; kept separate conceptually.
    return shapes


def make_shapes(body, trim, tone, W, H):
    shapes, k = [], W // 2
    for role, mask, layer in (("body", body, "body"), ("trim", trim, "foreground")):
        for tn in ("shadow", "base", "light"):
            # W is odd, so k = W // 2 is a real pixel: mirror:"x" reflects
            # about floor($W/2) (LANGUAGE.md:127), so only the columns left
            # of k may be mirrored; k itself is emitted once, unmirrored.
            for cols, mir in ((range(0, k), True), (range(k, k + 1), False)):
                sel = mask & (tone == tn)
                runs = {}
                for y in range(H):
                    x = cols[0]
                    while x <= cols[-1]:
                        if sel[y, x]:
                            x2 = x
                            while x2 + 1 <= cols[-1] and sel[y, x2 + 1]:
                                x2 += 1
                            runs[(y, x, x2 - x + 1)] = 1
                            x = x2 + 1
                        else:
                            x += 1
                done = set()
                for key in sorted(runs):
                    if key in done: continue
                    y, x, ww = key; hgt = 1; done.add(key)
                    while (y + hgt, x, ww) in runs:
                        done.add((y + hgt, x, ww)); hgt += 1
                    rn = "$body_ramp" if role == "body" else "$trim_ramp"
                    sh = {"shape": "rect", "layer": layer, "x": int(x), "y": int(y), "w": int(ww), "h": int(hgt), "fill": "%s.%s" % (rn, tn)}
                    if mir: sh["mirror"] = "x"
                    shapes.append(sh)
    return shapes


def estimate_anchors(fg, W, H):
    ys2, xs2 = np.nonzero(fg)
    top, bot = int(ys2.min()), int(ys2.max())
    L = bot - top + 1
    mid = W // 2

    ext = np.zeros(H, dtype=float)
    for y in range(H):
        xx = np.nonzero(fg[y])[0]
        if len(xx):
            ext[y] = np.max(np.abs(xx + 0.5 - W / 2.0))

    nz = ext[ext > 0]
    fw = float(np.percentile(nz, 30)) if len(nz) else 1.0
    emax = float(ext.max()) if len(ext) else fw
    tip_rows = np.nonzero(ext >= emax - 0.01)[0]
    ytip = int(np.median(tip_rows)) if len(tip_rows) else top
    tip_xs = np.nonzero(fg[ytip])[0]
    xl = int(tip_xs.min()) if len(tip_xs) else mid

    # Find where the silhouette first becomes substantially wider than the
    # central fuselage. This is more stable than assuming a fixed 40% row.
    lead = np.nonzero(ext > max(fw * 1.45, fw + 2))[0]
    yroot = int(lead.min()) if len(lead) else int(top + 0.4 * L)

    def snap(x, y):
        best = None
        for dy in range(-4, 5):
            for dx in range(-4, 5):
                yy, xx = y + dy, x + dx
                if 0 <= yy < H and 0 <= xx < W and fg[yy, xx]:
                    d = dy * dy + dx * dx
                    if best is None or d < best[0]:
                        best = (d, xx, yy)
        return (best[1], best[2]) if best else (x, y)

    wing_y = int(round(yroot + (ytip - yroot) * 0.50))
    wing_x = int(round(W // 2 - (fw + (emax - fw) * 0.50)))
    engine_y = int(bot - max(2, round(0.06 * L)))
    engine_x = int(round(W // 2 - 0.5 * fw))
    wl = snap(wing_x, wing_y)
    el = snap(engine_x, engine_y)

    return {
        "origin": ("root", [mid, int(top + round(0.86 * L))]),
        "nose": ("hull", [mid, int(top + 1)]),
        "cockpit": ("hull", [mid, int(top + round(0.30 * L))]),
        "wing_l": ("hull", [wl[0], wl[1]]),
        "wing_r": ("hull", [W - 1 - wl[0], wl[1]]),
        "tip_l": ("hull", [xl, ytip]),
        "tip_r": ("hull", [W - 1 - xl, ytip]),
        "engine_l": ("hull", [el[0], el[1]]),
        "engine_r": ("hull", [W - 1 - el[0], el[1]]),
        "tail": ("hull", [mid, int(bot - 1)]),
    }, (top, bot, L, fw)


# ---------------------------------------------------------------------------
# main build

def build(args):
    img = load_image(args.input)
    arr, m, bg, kept_components = cut_out(
        img, args.work, args.thr, args.despur, args.keep_radius)
    axis, axis_score = find_axis(m)
    ys, xs = np.nonzero(m)
    y0, y1 = int(ys.min()), int(ys.max())

    hw = max(abs(float(xs.min()) - axis), abs(float(xs.max()) - axis)) + 1
    mg = args.margin
    s = args.length / (y1 - y0 + 1.0)
    half = int(math.ceil(hw * s))
    # Odd width: floor(W/2) must be an actual pixel so the mirror axis
    # lands on one (mirror:"x" reflects about floor($W/2)).
    W = 2 * (half + mg) + 1
    H = args.length + 2 * mg

    left_cov, right_cov, colS = sample_cells(
        arr, m, axis, y0, s, W, H, mg, args.work_samples)
    c = infer_symmetric_coverage(left_cov, right_cov, args.sym)

    # Detect dark/black drawing evidence separately from the hull mask. This
    # is the important distinction: black dots and the black lower engine area
    # are colour features, but they are still drawing geometry.
    dark_work = make_dark_mask(arr, args.dark_value, args.dark_saturation)
    dark_left, dark_right, _ = sample_cells(
        arr, dark_work, axis, y0, s, W, H, mg, args.work_samples)
    dark_cov = np.maximum(dark_left, dark_right)

    fg = c >= args.coverage
    fg = preserve_thin_features(fg, c, args.thin_coverage)

    # Recover dark structures even when they occupy less than one normal cell.
    # Only accept them near the inferred hull, so paper scribbles remain out.
    near_hull = dilate(fg, args.dark_attach_radius)
    dark_feature = (dark_cov >= args.dark_coverage) & near_hull
    fg |= dark_feature
    fg = tidy(fg)

    # Exact mirror symmetry after feature recovery.
    fg = fg | fg[:, ::-1]

    # Remove tiny disconnected output noise, but deliberately keep a dark
    # component if it is substantial enough to be a real structural feature.
    lab, sizes = components(fg, 8)
    min_out = max(2, int(args.min_output_component))
    keep = np.zeros(len(sizes), dtype=bool)
    keep[1:] = np.asarray(sizes[1:]) >= min_out
    if len(sizes) > 1:
        keep[1 + int(np.argmax(sizes[1:]))] = True
    # A component containing meaningful dark evidence is also kept.
    for i in range(1, len(sizes)):
        if sizes[i] < min_out:
            continue
        comp = lab == i
        if np.any(comp & (dark_cov >= args.dark_coverage)):
            keep[i] = True
    fg = fg & keep[lab]

    # ---- colour roles ------------------------------------------------------
    h, sat, v = rgb2hsv(colS)
    hue0 = dominant_hue(colS, fg)
    # With no dominant hue there is no colour to tell the fill apart from the
    # marks, so body = the whole silhouette and the ONLY evidence left is how
    # much of a cell the marks cover. That is the pen-and-ink case: hue0 is
    # None in all 30 line drawings of assests_ai_ff/ and in neither crayon
    # drawing (hue 5 / 165), which is also exactly what pigment_colour's
    # line_art flag says -- measured 32/32. line_art itself cannot be used
    # here: it is measured on the body, and this is what creates the body.
    no_hue = hue0 is None
    if no_hue:
        body = fg.copy()
        # ...but the FILL is not measured on that body. body is what gets
        # PAINTED, and with no hue to separate them it keeps every cell the
        # marks do not dominate -- up to ~30 % ink at the default threshold
        # -- which drags the measured
        # sheet colour down toward the ink (a015: 182 instead of the sheet's
        # 254) and flips line_art off, leaving the trim on the steel ramp.
        # Measure on the cells where the marks are only a detail instead.
        fill_cells = (dark_cov < args.dark_region_coverage) & fg
    else:
        dh = circular_distance(h, hue0)
        body = fg & (dh <= args.body_hue_width) & (sat > 0.15)
        # Crayon drawings keep the hue-based body: this is what the pigment
        # has always been measured on, and it is why red_kid/green_kid come
        # out byte-identical.
        fill_cells = body

    # Dark regions are inferred as regions, not isolated black pixels. Closing
    # and connected-component retention lets the entire blackish bottom area
    # remain blackish instead of turning into a handful of black dots.
    #
    # The threshold that says "this cell is a mark" is not the same one for
    # both cases. 0.18 exists to catch a black engine area INSIDE a coloured
    # hull, where hue has already done most of the separating. On a line
    # drawing it fires on every cell a single line passes through -- 41-50 %
    # of the silhouette -- and the whole hull came out painted with the ink
    # ramp while the paper survived as scattered holes. 0.50 was the other
    # extreme: it kept only cells the ink fills completely, so every panel
    # line in the 0.18-0.5 band went back to the paper-painted body and the
    # ships became blank blobs (measured 13-39 % of the silhouette per
    # drawing). ~0.30 is the middle: a line crossing a cell counts as a
    # mark, a cell the line merely grazes does not.
    region_cov = (args.ink_cell_coverage if no_hue
                  else args.dark_region_coverage)
    dark_detail = (dark_cov >= region_cov) & fg
    dark_detail = close(dark_detail, 1)
    dark_detail &= fg
    dark_detail = remove_small_components(
        dark_detail, max(1, int(args.min_dark_region_cells)))

    trim = fg & ~body
    trim |= dark_detail
    body &= ~dark_detail

    # If a dark region sits inside a coloured body, keep the region's full
    # connected shape. Do not classify it cell-by-cell from hue alone.
    if dark_detail.any():
        trim = trim | dark_detail

    if trim.sum() < max(3, 0.015 * fg.sum()):
        body = fg & ~dark_detail
        trim = fg & dark_detail
    else:
        trim = remove_small_components(trim, max(1, int(args.min_trim_component)))
        # Never let this cleanup remove the intentionally recovered dark region.
        trim |= dark_detail

    styles = load_styles(args.root)
    mean_body = colS[body].mean(axis=0) if body.any() else np.array([128, 128, 128])
    # `ramp` keeps the historical mean so its behaviour is untouched.
    drawn_mode = args.colour == "drawn"
    # Old estimator, kept in the report for comparison: the per-channel
    # median of the body CELLS, which is paper-washed by construction.
    body_cell_col = median_colour(colS, body)
    # `drawn` measures the PIGMENT at work resolution instead -- the colour
    # that is actually on the paper, not the cell average of it.
    pig, ink, line_art = pigment_colour(arr, m, bg, fill_cells, y0, s, axis, mg, W, H,
                                        args.pigment_quantile)
    body_col = body_cell_col if pig is None else pig
    style, ramp = pick_style(body_col if drawn_mode else mean_body, hue0, styles,
                             None if args.style == "auto" else args.style)

    # Source-derived preview palette: keep the child's hue/character instead
    # of repainting it with an unrelated saturated registry base.
    if body.any():
        body_h = h[body]
        body_sat = sat[body]
        body_val = v[body]
        # Circular mean for hue.
        ang = np.deg2rad(body_h)
        hue_source = float((np.rad2deg(np.arctan2(np.sin(ang).mean(), np.cos(ang).mean())) + 360.0) % 360.0)
        sat_source = float(np.quantile(body_sat, 0.65))
        val_source = float(np.quantile(body_val, 0.65))
    else:
        hue_source, sat_source, val_source = hue0, 0.60, 0.65
    source_pal = make_source_palette(hue_source, sat_source, val_source)

    # ---- `drawn` colour mode --------------------------------------------
    # Build the ramp from the measured median, changing VALUE ONLY so the
    # hue and saturation the child drew survive into shadow and light.
    drawn_ramp = None
    drawn_trim = None
    drawn_pack = None
    trim_col = median_colour(colS, trim)
    if drawn_mode:
        base_rgb = tuple(int(round(float(v))) for v in body_col)
        drawn_ramp = make_ramp_palette(base_rgb)
        steel_rgb = ramp_colour(styles, style, "steel")
        if line_art and ink is not None and trim.any():
            # Monochrome line art: the ink IS the trim colour. It has no hue
            # for differs_from_steel to defend (that saturation guard exists
            # to stop a grey trim looking mismatched against steel on hue
            # noise), and steel blue-grey is a colour the page does not
            # contain -- black on white is what was actually drawn.
            drawn_trim = make_ramp_palette(
                tuple(int(round(float(x))) for x in ink))
        elif trim.any() and differs_from_steel(trim_col, steel_rgb):
            drawn_trim = make_ramp_palette(
                tuple(int(round(float(v))) for v in trim_col))
        if args.root:
            drawn_pack, style_path, _doc = write_drawn_style(
                args.root, args.name, style, drawn_ramp, drawn_trim)
        else:
            # No pack, no drawn ramp: the archetype falls back to the picked
            # registry ramp below, which is what this message has always
            # promised ("keeping pack ...").
            print("kid2ship: --colour drawn needs --root to write "
                  "registry/styles/arcade_16_drawn_%s.style.json; "
                  "keeping pack %s and its ramp body_ramp=%s"
                  % (args.name, style, ramp), file=sys.stderr)

    # ---- shading -----------------------------------------------------------
    tone = np.full(fg.shape, "base", dtype=object)
    up = shift(fg, 1, 0)
    dn = shift(fg, -1, 0)
    lf = shift(fg, 0, 1)
    rt = shift(fg, 0, -1)

    if args.shade == "geometric":
        edge_low = fg & (~dn | ~lf | ~rt)
        edge_top = fg & ~up
        tone[edge_top] = "light"
        tone[edge_low] = "shadow"
        cxs = np.arange(W)[None, :]
        spine = ((cxs == W // 2) & fg & ~edge_low)
        tone[spine] = "light"
    else:
        vv = v.copy()
        q1, q2 = np.quantile(vv[body], [0.33, 0.66]) if body.any() else (0, 0)
        tone[vv <= q1] = "shadow"
        tone[vv >= q2] = "light"

    if trim.any():
        q1, q2 = np.quantile(v[trim], [0.33, 0.66])
        tt = np.full(fg.shape, "base", dtype=object)
        tt[v <= q1] = "shadow"
        tt[v >= q2] = "light"
        tone[trim] = tt[trim]

    # A detected black/graphite region is intentional material, not ordinary
    # steel shading. Force it to a tone the drawing actually contains: for a
    # crayon drawing the darkest tone (so the black engine area and the black
    # dots in the fuselage remain visibly black), for line art the ramp's
    # BASE -- which is the ink itself. The shadow of an ink ramp is 0.62x the
    # ink, a colour the page does not contain, and every dark cell would then
    # paint that invented tone while the colour score compares the render
    # against the ink (a013: modal 19 vs ink 31 = euclid 20.78, target 20;
    # docs/experiments/kid2ship-line-art-paint.md §3).
    tone[dark_detail] = "shadow" if not line_art else "base"

    # ---- anchors -----------------------------------------------------------
    anchors, geom = estimate_anchors(fg, W, H)
    top, bot, L, fw = geom

    # ---- ArcForge output ---------------------------------------------------
    shapes = make_shapes(body, trim, tone, W, H)
    name = args.name
    an = "ship_" + name

    # `drawn`/`drawn_trim` exist ONLY inside the pack write_drawn_style
    # just produced, and that needs --root. Offering them when there is no
    # pack behind them writes an archetype whose body_ramp names a ramp the
    # style does not carry, and validate rejects that with E_PARAM_ENUM on
    # every single drawing -- so the offer is gated on the pack existing,
    # not on the mode being on.
    have_drawn = bool(drawn_mode and drawn_pack)

    available_ramps = set(styles.get(style, {}).keys())
    if not available_ramps:
        # Mirrors STYLES_FALLBACK: only ramps a real arcade_16 pack has.
        available_ramps = {"steel", "red", "blue", "gold"}
    if have_drawn:
        # The new pack carries these; they must be legal values for the
        # params or validate rejects the default outright.
        available_ramps = set(available_ramps) | {"drawn"}
        if drawn_trim:
            available_ramps.add("drawn_trim")
    body_allow = sorted(available_ramps)
    # Trim is a small accent, so it only ever gets the saturated ramps that
    # really exist -- never a ramp invented for the fallback.
    trim_allow = sorted(available_ramps & {"steel", "gold", "blue", "red"})
    if "steel" not in trim_allow:
        trim_allow.append("steel")
    if have_drawn and drawn_trim and "drawn_trim" not in trim_allow:
        trim_allow.append("drawn_trim")
    body_default = "drawn" if have_drawn else ramp
    trim_default = ("drawn_trim"
                    if (have_drawn and drawn_trim) else "steel")

    arch = {
        "archetype": an,
        "version": "1.0.0",
        "description": (
            "Imported by kid2ship from %s: conservative cleanup, inferred "
            "symmetry, %d px long, nose up. Anchors are ESTIMATED -- check "
            "them in the Composer."
        ) % (os.path.basename(args.input), args.length),
        "view": "top",
        "canvas": {"default": [W, H], "supported": [[W, H]]},
        "params": {
            "body_ramp": {
                "type": "ramp", "default": body_default,
                "allow": body_allow
            },
            "trim_ramp": {
                "type": "ramp", "default": trim_default,
                "allow": trim_allow
            },
        },
        "layers": ["back", "body", "foreground", "fx"],
        "parts": {"root": {"shapes": []}, "hull": {"shapes": shapes}},
        "anchors": {k: {"part": p, "at": at} for k, (p, at) in anchors.items()},
        "animations": {"idle": {"fps": 8, "loop": True, "frames": [{"offsets": {}}]}},
        "collision": {
            "hurtbox": {
                "rect": [
                    int(W / 2 - 0.8 * fw),
                    int(top + 0.1 * L),
                    int(1.6 * fw),
                    int(0.8 * L),
                ]
            }
        },
    }

    asset = {
        "arcforge": "2.0",
        "asset": {
            "id": "ship.%s" % name,
            "type": "character",
            "version": "1.0.0",
            "description": "kid2ship import of %s" % os.path.basename(args.input),
        },
        "target": {"profile": "arcade1-draft", "canvas": [W, H]},
        # `drawn` writes its own pack carrying the measured colour, so the
        # asset must point at that file -- validate resolves style_pack
        # against registry/styles/*.style.json and fails if it is missing.
        "style_pack": drawn_pack if (drawn_mode and drawn_pack) else style,
        "archetype": {"name": an, "params": {}},
        "features": [],
        "animations": {"idle": {"template": "idle"}},
    }

    # Compare against an unsymmetrised thresholded cell grid.
    raw = left_cov >= args.coverage
    k_ = W // 2
    raw = np.concatenate([raw[:, :k_], raw[:, k_:k_ + 1], raw[:, :k_][:, ::-1]], axis=1)
    fid = (fg & raw).sum() / max(1, (fg | raw).sum())

    rep = {
        "input": os.path.basename(args.input),
        "paper_rgb": [round(float(x), 1) for x in bg],
        "cell": [W, H],
        "length": args.length,
        "sym_mode": args.sym,
        "axis_x_work": round(float(axis), 2),
        "axis_symmetry_iou_before": round(float(axis_score), 4),
        "fidelity_iou_vs_left_half_symmetry": round(float(fid), 4),
        "foreground_cells": int(fg.sum()),
        "body_cells": int(body.sum()),
        "trim_cells": int(trim.sum()),
        "dominant_hue_deg": None if hue0 is None else int(round(hue0)),
        "source_preview_base_rgb": list(source_pal["base"]),
        "source_preview_shadow_rgb": list(source_pal["shadow"]),
        "source_preview_light_rgb": list(source_pal["light"]),
        "input_components_kept": int(kept_components),
        "style_pack": drawn_pack if (drawn_mode and drawn_pack) else style,
        "colour_mode": args.colour,
        # Old estimator, for comparison: per-channel median of the body cells.
        "body_median_rgb": [int(round(x)) for x in body_cell_col],
        # New estimator: strongest-half per-channel median of the body's
        # work-resolution drawing pixels (the crayon pigment itself).
        "pigment_rgb": None if pig is None else [int(round(x)) for x in pig],
        # The darkest mark on the page (farthest 5 % from the paper, over
        # every drawing pixel). On a line drawing this -- not pigment_rgb --
        # is the colour the drawing was made with; see line_art.
        "ink_rgb": None if ink is None else [int(round(x)) for x in ink],
        "line_art": bool(line_art),
        "pigment_quantile": args.pigment_quantile,
        "paper_rgb_work": [round(float(x), 1) for x in bg],
        "drawn_ramp": drawn_ramp,
        "drawn_trim": drawn_trim,
        "trim_median_rgb": [int(round(x)) for x in trim_col],
        "body_ramp": body_default,
        "body_mean_rgb": [int(round(x)) for x in mean_body],
        "shapes": len(shapes),
        "shade": args.shade,
        "anchors_estimated": {k: v[1] for k, v in anchors.items()},
        "cleanup": {
            "threshold": args.thr,
            "despur": args.despur,
            "keep_radius": args.keep_radius,
            "coverage": args.coverage,
            "thin_coverage": args.thin_coverage,
            "min_output_component": args.min_output_component,
            "work_samples": args.work_samples,
            "dark_value": args.dark_value,
            "dark_saturation": args.dark_saturation,
            "dark_coverage": args.dark_coverage,
            "dark_region_coverage": args.dark_region_coverage,
            # What the role split actually used: dark_region_coverage for a
            # drawing with a hue, ink_cell_coverage when there is none.
            "ink_cell_coverage": args.ink_cell_coverage,
            "region_coverage_used": region_cov,
            "dark_attach_radius": args.dark_attach_radius,
            "min_dark_region_cells": args.min_dark_region_cells,
            "min_trim_component": args.min_trim_component,
        },
    }

    return arch, asset, rep, (img, m, fg, body, tone, anchors, W, H, styles, style, ramp, source_pal)


# ---------------------------------------------------------------------------
# ArcForge checks

def run(bin_, root, *a):
    p = subprocess.run([bin_] + list(a), cwd=root,
                       capture_output=True, text=True, timeout=120)
    try:
        return json.loads(p.stdout)
    except Exception:
        return {
            "status": "ERROR",
            "diagnostics": [{
                "code": "E_TOOL",
                "message": (p.stderr or p.stdout)[:200]
            }]
        }


# ---------------------------------------------------------------------------
# preview

_NEAREST = getattr(Image, "Resampling", Image).NEAREST


def modal_opaque(path):
    """Most frequent non-transparent colour of a rendered PNG, or None.

    This is what the sprite is actually painted in, as opposed to what the
    style file claims: the two can differ, and the whole point of the
    colour check is to compare the drawing against the former.
    """
    try:
        with Image.open(path) as im:
            got = im.convert("RGBA").getcolors(maxcolors=1 << 24)
    except (OSError, ValueError):
        return None
    if not got:
        return None
    hist = {}
    for n, c in got:
        if c[3] >= 16:
            hist[c[:3]] = hist.get(c[:3], 0) + n
    if not hist:
        return None
    return list(max(hist.items(), key=lambda kv: kv[1])[0])


def make_preview(img, fg, body, tone, anchors, W, H, styles, style, ramp,
                 source_pal, out, render_png=None):
    S = 8
    sp = Image.new("RGB", (W * S, H * S), (216, 216, 216))
    px = sp.load()

    # The right panel is the REAL ArcForge render when one exists. When it
    # does not, the panel is a source-colour mock-up -- and it has to say
    # so, because a mock-up that looks like a render is how "the colours
    # are wrong" gets misdiagnosed as an ArcForge bug.
    body_pal = source_pal
    # Dark/black pencil details should stay neutral rather than unexpectedly
    # turning blue simply because the registry's steel ramp is blue-grey.
    trim_pal = {
        "shadow": (38, 40, 46),
        "base": (82, 86, 96),
        "light": (142, 146, 156),
    }

    use_render = bool(render_png) and os.path.exists(render_png)
    if not use_render:
        for y in range(H):
            for x in range(W):
                if fg[y, x]:
                    pal = body_pal if body[y, x] else trim_pal
                    c = pal[str(tone[y, x])]
                    for dy in range(S):
                        for dx in range(S):
                            px[x * S + dx, y * S + dy] = c

        # Anchor markers are deliberately small and white, matching the old
        # diagnostic preview. They are kid2ship's own overlay, so they go on
        # the mock-up only -- never on top of the real render.
        d = ImageDraw.Draw(sp)
        for _, (_, (ax, ay)) in anchors.items():
            if 0 <= ax < W and 0 <= ay < H:
                d.rectangle(
                    [ax * S + 2, ay * S + 2, ax * S + S - 3, ay * S + S - 3],
                    fill=(255, 255, 255),
                )

    oh = H * S
    ow = max(1, round(img.width * oh / img.height))
    orig = img.resize((ow, oh))

    if use_render:
        with Image.open(render_png) as rim:
            rp = rim.convert("RGBA").resize((sp.width, oh), _NEAREST)
        sheet_rgb = Image.new("RGBA", rp.size, (60, 60, 70, 255))
        panel = Image.alpha_composite(sheet_rgb, rp).convert("RGB")
        label = "ArcForge render"
    else:
        panel = sp
        label = "source colours, not the ArcForge render"

    sheet = Image.new("RGB", (ow + panel.width + 20, oh), (60, 60, 70))
    sheet.paste(orig, (0, 0))
    sheet.paste(panel, (ow + 20, 0))
    ImageDraw.Draw(sheet).text((ow + 24, 4), label, fill=(255, 255, 255))
    sheet.save(out)


def main():
    ap = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("input")
    ap.add_argument("--name", required=True)
    ap.add_argument("--out", default="kid2ship_out")
    ap.add_argument("--root", help="arcforge dir (for styles + checks)")
    ap.add_argument(
        "--install", action="store_true",
        help="copy archetype into root/registry/archetypes and run validate/test/render"
    )
    ap.add_argument("--length", type=int, default=60,
                    help="ship length in output pixels (default 60)")
    ap.add_argument("--margin", type=int, default=2)
    ap.add_argument("--work", type=int, default=256)
    ap.add_argument("--thr", type=float, default=40.0,
                    help="colour distance from paper that counts as drawing")
    ap.add_argument("--despur", type=int, default=1,
                    help="small-component cleanup scale (0=off)")
    ap.add_argument("--keep-radius", type=int, default=10,
                    help="work-pixel radius for retaining nearby secondary components")
    ap.add_argument(
        "--sym", choices=["balanced", "avg", "union", "intersect"],
        default="balanced",
        help="symmetry inference mode (default: balanced)"
    )
    ap.add_argument("--coverage", type=float, default=0.38,
                    help="normal cell coverage needed for foreground (default 0.38)")
    ap.add_argument("--thin-coverage", type=float, default=0.30,
                    help="coverage used to recover connected thin features")
    ap.add_argument("--min-output-component", type=int, default=2,
                    help="minimum final pixel component size")
    ap.add_argument("--work-samples", type=int, default=5,
                    help="subsamples per pixel cell (default 5)")
    ap.add_argument("--dark-value", type=float, default=0.56,
                    help="maximum HSV value considered black/grey drawing")
    ap.add_argument("--dark-saturation", type=float, default=0.58,
                    help="maximum saturation for dark/grey detection")
    ap.add_argument("--dark-coverage", type=float, default=0.08,
                    help="minimum dark-cell coverage for thin black features")
    ap.add_argument("--dark-region-coverage", type=float, default=0.18,
                    help="coverage at which dark cells form a contiguous black region "
                         "(drawings WITH a dominant hue)")
    ap.add_argument("--ink-cell-coverage", type=float, default=0.30,
                    help="same test for a drawing with no dominant hue (line art): how much "
                         "of a cell the marks must cover before it is trim (default 0.30; "
                         "0.18 floods the hull with ink, 0.50 erases the panel lines)")
    ap.add_argument("--dark-attach-radius", type=int, default=1,
                    help="output-cell radius within which dark features may attach to hull")
    ap.add_argument("--min-dark-region-cells", type=int, default=1,
                    help="minimum cells retained in a dark region")
    ap.add_argument("--min-trim-component", type=int, default=1,
                    help="minimum trim component size")
    ap.add_argument("--body-hue-width", type=float, default=42.0,
                    help="degrees around dominant hue treated as body colour")
    ap.add_argument("--shade", choices=["geometric", "colour"], default="geometric")
    ap.add_argument("--style", default="auto")
    ap.add_argument(
        "--colour", choices=["drawn", "ramp"], default="drawn",
        help="drawn (default): measure the drawing's own body colour as the "
             "PIGMENT (the strongest half of the body's work-resolution "
             "drawing pixels for a crayon drawing, the palest half -- the "
             "sheet -- for a line drawing), build shadow/base/light by "
             "changing value only, and write registry/styles/"
             "arcade_16_drawn_<name>.style.json carrying it as a new ramp; "
             "ramp: pick a registry ramp (the original behaviour)")
    ap.add_argument(
        "--pigment-quantile", type=float, default=0.5,
        help="paper-distance quantile that cuts the fill away from the marks "
             "before the pigment median is taken, for --colour drawn "
             "(default 0.5 = keep the strongest half of a crayon drawing / "
             "the palest half of a line drawing)")
    args = ap.parse_args()

    if args.length < 8:
        ap.error("--length must be >= 8")
    if args.work_samples < 1:
        ap.error("--work-samples must be >= 1")
    if not (0.0 < args.coverage <= 1.0):
        ap.error("--coverage must be in (0,1]")
    if not (0.0 < args.thin_coverage <= 1.0):
        ap.error("--thin-coverage must be in (0,1]")
    if not (0.0 < args.ink_cell_coverage <= 1.0):
        ap.error("--ink-cell-coverage must be in (0,1]")
    if not (0.0 < args.pigment_quantile <= 1.0):
        ap.error("--pigment-quantile must be in (0,1]")

    arch, asset, rep, aux = build(args)
    d = os.path.join(args.out, args.name)
    os.makedirs(d, exist_ok=True)

    ap_ = os.path.join(d, "ship_%s.archetype.json" % args.name)
    as_ = os.path.join(d, "%s.asset.json" % args.name)
    with open(ap_, "w", encoding="utf-8") as f:
        json.dump(arch, f, indent=1)
    with open(as_, "w", encoding="utf-8") as f:
        json.dump(asset, f, indent=1)

    install_failed = False
    # Where `arcforge render --out` puts its PNGs. abspath: run() executes
    # with cwd=args.root, so a relative path would land in <root>/kid2ship_out.
    render_dir = os.path.abspath(os.path.join(d, "render"))
    base_png = os.path.join(render_dir, "ship.%s" % args.name, "base.png")
    if args.root and args.install:
        # abspath: run() executes this with cwd=args.root, so a relative
        # --root would otherwise be applied twice (arcforge/arcforge/...).
        bin_ = os.path.abspath(os.path.join(args.root, "build", "arcforge"))
        dest = os.path.join(args.root, "registry", "archetypes",
                            os.path.basename(ap_))
        os.makedirs(os.path.dirname(dest), exist_ok=True)

        # validate/test/render resolve the archetype by name, so it has to
        # be in the registry BEFORE they run (E_UNKNOWN_ARCHETYPE otherwise).
        # That means a failing check would leave a half-installed file
        # behind, so remember what was there and put it back on failure.
        prior = None
        if os.path.exists(dest):
            with open(dest, encoding="utf-8") as fh:
                prior = fh.read()
        shutil.copy(ap_, dest)

        rep["checks"] = {}
        for c in ("validate", "test", "render"):
            extra = (["--out", render_dir, "--scale", "1"]
                     if c == "render" else [])
            r = run(bin_, args.root, c, os.path.abspath(as_), *extra)
            rep["checks"][c] = {
                "status": r.get("status"),
                "diagnostics": [
                    (x.get("code"), x.get("message", "")[:90])
                    for x in r.get("diagnostics", [])
                ][:4],
            }

        # E_PALETTE_BUDGET counts the colours the COMPILED result actually
        # renders against the pack's max_colors, so report exactly that pair:
        # unique RGB triples in the rendered atlas vs the declared budget.
        sp_name = asset["style_pack"]
        sp_path = os.path.join(args.root, "registry", "styles",
                               "%s.style.json" % sp_name)
        try:
            with open(sp_path, encoding="utf-8") as fh:
                max_colors = json.load(fh).get("max_colors")
        except (OSError, ValueError):
            max_colors = None
        seen = set()
        for p in sorted(glob.glob(os.path.join(render_dir, "**", "*.png"),
                                  recursive=True)):
            with Image.open(p) as im:
                got = im.convert("RGB").getcolors(maxcolors=1 << 24)
                if got:
                    seen.update(c for _n, c in got)
        rep["palette"] = {
            "style_pack": sp_name,
            "colours_used": len(seen),
            "max_colors": max_colors,
            "budget_ok": (max_colors is None or len(seen) <= max_colors),
        }
        rep["palette_budget_fired"] = any(
            code == "E_PALETTE_BUDGET"
            for c in rep["checks"].values()
            for code, _m in c.get("diagnostics", [])
        )

        # The acceptance metric: the PIGMENT measured from the SOURCE image
        # against the modal opaque colour the render actually paints.
        # Deliberately not drawn_ramp.base -- comparing the render with the
        # style file the tool just wrote only proves the report agrees with
        # itself, which is how a 68-point error reported as 0.00 slipped in.
        def _err(a, b):
            if not a or not b:
                return None
            dd = [abs(float(x) - float(y)) for x, y in zip(a, b)]
            return {
                "mean_abs": round(sum(dd) / 3.0, 2),
                "euclid": round(math.sqrt(sum(x * x for x in dd)), 2),
            }

        rend = modal_opaque(base_png)
        pig_e = _err(rep.get("pigment_rgb"), rend)
        ink_e = (_err(rep.get("ink_rgb"), rend)
                 if rep.get("line_art") else None)
        # A line drawing puts TWO colours on the page: the paper the shape is
        # filled with and the ink it is drawn with, and which of them ends up
        # dominating the render depends on which covers more cells. Score the
        # drawing against whichever the render actually resembles. On a crayon
        # drawing there is only one colour on the page and this reduces to the
        # pigment, unchanged.
        drawn = rep.get("colour_mode") == "drawn"
        scored = [(n, e) for n, e in (("pigment", pig_e), ("ink", ink_e)) if e]
        ref_name, ref_e = (min(scored, key=lambda kv: kv[1]["euclid"])
                           if scored else (None, None))
        # The target belongs to `drawn`: that mode promises to repaint the
        # drawing in the drawing's own colour. `ramp` promises to use a
        # registry ramp, so its distance is reported for information only --
        # mint on a green ship is the point of that mode, not a failure.
        rep["colour_error"] = {
            "pigment_rgb": rep.get("pigment_rgb"),
            "ink_rgb": rep.get("ink_rgb") if rep.get("line_art") else None,
            "cell_median_rgb": rep.get("body_median_rgb"),
            "render_base_rgb": rend,
            "pigment_vs_render": pig_e,
            "ink_vs_render": ink_e,
            "cell_median_vs_render": _err(rep.get("body_median_rgb"), rend),
            "reference": ref_name,
            "target_euclid": 20 if drawn else None,
            "within_target": (bool(ref_e and ref_e["euclid"] <= 20)
                              if drawn else None),
            "measured_on": "source image vs render base.png (modal opaque "
                           "colour), not against the style file",
        }

        bad = [c for c, v in rep["checks"].items() if v.get("status") != "PASS"]
        if bad:
            if prior is None:
                os.remove(dest)
                outcome = "removed; the registry did not have it"
            else:
                with open(dest, "w", encoding="utf-8") as fh:
                    fh.write(prior)
                outcome = "restored to its previous contents"
            print("kid2ship: install FAILED (%s) -- %s: %s"
                  % (", ".join(bad), outcome, dest), file=sys.stderr)
            install_failed = True
        else:
            print("kid2ship: installed %s (validate %s, style_pack %s)"
                  % (dest, rep["checks"]["validate"]["status"],
                     rep["style_pack"]), file=sys.stderr)

    with open(os.path.join(d, "report.json"), "w", encoding="utf-8") as f:
        json.dump(rep, f, indent=1)

    img, m, fg, body, tone, anchors, W, H, styles, style, ramp, source_pal = aux
    preview_path = os.path.join(d, "preview_internal.png")
    make_preview(img, fg, body, tone, anchors, W, H,
                 styles, style, ramp, source_pal, preview_path,
                 render_png=base_png if args.root else None)

    print(json.dumps({
        k: rep[k] for k in rep
        if k not in ("anchors_estimated", "checks")
    }, indent=1))

    # A failed install must be loud: it already rolled the registry back,
    # and a zero exit would hide that from a script or a CI step.
    if install_failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
