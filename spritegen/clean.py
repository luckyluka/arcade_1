"""clean.py - raw_*.png -> keyed, palette-quantized sprites.

keying:    background = magenta-ish pixels + a region grown from the image
           border over locally-similar pixels (flat backgrounds of any
           colour), then everything except the main subject component
           (largest + every component >= 5% of it) is dropped.
downscale: majority colour per target cell (keeps flat runs intact;
           BOX averaging mushes continuous-tone raws).
palette:   palette.png by default, or the arcade_16 style pack with
           --palette arcade16.

Deterministic: numpy/PIL only, no randomness, stable tie-breaking.
"""
import argparse, glob, json
from collections import deque
from pathlib import Path
from PIL import Image, ImageFilter
import numpy as np

MAGENTA = (255, 0, 255)
SEED_T = 160   # sum-RGB distance for background seeds (magenta, border median);
               # 160 also eats the magenta<->subject anti-alias ring (dist ~127)
               # that otherwise quantizes to stray red specks
GROW_T = 48    # max step between neighbouring background pixels


def make_palette(hexes, path="palette.png"):
    flat = []
    for h in hexes:
        flat += [int(h[i:i+2], 16) for i in (0, 2, 4)]
    flat += flat[:3] * (256 - len(hexes))
    im = Image.new("P", (16, 16)); im.putpalette(flat); im.save(path)


def arcade16_palette():
    """The project's 16 ramp tones from the arcade_16 style pack."""
    path = (Path(__file__).resolve().parent.parent
            / "arcforge/registry/styles/arcade_16.style.json")
    s = json.loads(path.read_text())
    flat = []
    for name in sorted(s["ramps"]):
        for tone in ("shadow", "base", "light"):
            if tone in s["ramps"][name]:
                flat += s["ramps"][name][tone]
    flat += flat[:3] * (256 - len(flat) // 3)
    im = Image.new("P", (1, 1)); im.putpalette(flat)
    return im


def background_mask(a, seed_t=SEED_T, grow_t=GROW_T):
    """True where the pixel is background.

    Seeds: magenta-ish pixels (the key colour, anywhere in the image)
    plus border pixels close to the border-median colour. The seed set
    is then grown through neighbours whose colour differs by <= grow_t
    (follows gradients) or that stay within seed_t of the border median
    (follows noisy flat backgrounds), which stops at the subject's
    outline.
    """
    h, w, _ = a.shape
    bg = np.abs(a - np.array(MAGENTA)).sum(axis=2) <= seed_t
    border = [(0, x) for x in range(w)] + [(h - 1, x) for x in range(w)] \
        + [(y, 0) for y in range(1, h - 1)] + [(y, w - 1) for y in range(1, h - 1)]
    med = np.median(np.array([a[y, x] for y, x in border]), axis=0)
    for y, x in border:
        if np.abs(a[y, x] - med).sum() <= seed_t:
            bg[y, x] = True
    q = deque()
    for y, x in zip(*np.where(bg)):
        q.append((int(y), int(x)))
    while q:
        y, x = q.popleft()
        c = a[y, x]
        for ny, nx in ((y + 1, x), (y - 1, x), (y, x + 1), (y, x - 1)):
            if 0 <= ny < h and 0 <= nx < w and not bg[ny, nx] and (
                    # local step: follows gradients and vignettes
                    np.abs(a[ny, nx] - c).sum() <= grow_t
                    # global rule: noisy flat backgrounds jump more than
                    # grow_t pixel-to-pixel but stay near the border median
                    or np.abs(a[ny, nx] - med).sum() <= seed_t):
                bg[ny, nx] = True
                q.append((ny, nx))
    return bg


def main_components(mask, rel_min=0.05, abs_min=64):
    """4-connected components; keep the largest + every comp >= rel_min of it."""
    h, w = mask.shape
    seen = np.zeros((h, w), bool)
    comps = []
    for sy in range(h):
        for sx in range(w):
            if mask[sy, sx] and not seen[sy, sx]:
                q = [(sy, sx)]
                seen[sy, sx] = True
                cells = []
                while q:
                    y, x = q.pop()
                    cells.append((y, x))
                    for ny, nx in ((y + 1, x), (y - 1, x), (y, x + 1), (y, x - 1)):
                        if 0 <= ny < h and 0 <= nx < w and mask[ny, nx] and not seen[ny, nx]:
                            seen[ny, nx] = True
                            q.append((ny, nx))
                comps.append(cells)
    if not comps:
        return mask
    biggest = max(len(c) for c in comps)
    thr = max(abs_min, int(rel_min * biggest))
    out = np.zeros((h, w), bool)
    for cells in comps:
        if len(cells) == biggest or len(cells) >= thr:
            for y, x in cells:
                out[y, x] = True
    return out


def resize_mode(im, m, target_h):
    """Resize to target_h (aspect preserved) taking the majority colour of
    each target cell instead of averaging it - flat areas stay flat."""
    w = max(1, round(im.width * target_h / im.height))
    a = np.array(im)
    ys = np.linspace(0, im.height, target_h + 1).astype(int)
    xs = np.linspace(0, im.width, w + 1).astype(int)
    out = np.empty((target_h, w, 3), np.uint8)
    for ty in range(target_h):
        for tx in range(w):
            cell = a[ys[ty]:ys[ty + 1], xs[tx]:xs[tx + 1]].reshape(-1, 3)
            q = (cell >> 3).astype(np.int64)          # group to 5 bits/channel
            key = (q[:, 0] << 10) | (q[:, 1] << 5) | q[:, 2]
            vals, counts = np.unique(key, return_counts=True)
            best = vals[counts.argmax()]              # lowest key wins ties
            out[ty, tx] = cell[key == best].mean(axis=0).round().astype(np.uint8)
    mm = m.resize((w, target_h), Image.BOX).point(lambda v: 255 if v > 127 else 0)
    return Image.fromarray(out), mm


def to_sprite(path, target_h, palette, seed_t=SEED_T, grow_t=GROW_T):
    im = Image.open(path).convert("RGB")
    a = np.array(im).astype(int)
    fg = main_components(~background_mask(a, seed_t, grow_t))
    if not fg.any():                     # fully keyed image: keep everything
        fg = np.ones_like(fg)
    ys, xs = np.where(fg)
    box = (int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1)
    im = im.crop(box)
    m = Image.fromarray((fg[box[1]:box[3], box[0]:box[2]] * 255).astype("uint8"))
    im, m = resize_mode(im, m, target_h)
    # mode-filter the palette indices, not the RGB: PIL's ModeFilter works
    # per channel on RGB and would mix colours that are not in the palette
    im = im.quantize(palette=palette, dither=Image.Dither.NONE)
    im = im.filter(ImageFilter.ModeFilter(3)).convert("RGB")
    out = im.convert("RGBA"); out.putalpha(m)
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="key + downscale + quantize raw_*.png")
    ap.add_argument("src", help="directory holding raw_*.png")
    ap.add_argument("target_h", type=int, help="sprite height in pixels")
    ap.add_argument("--palette", default="palette.png",
                    help="palette image path, or 'arcade16' for the style pack")
    args = ap.parse_args()
    if args.palette == "arcade16":
        pal = arcade16_palette()
    else:
        pal = Image.open(args.palette).convert("P")
    Path(args.src + "/sprites").mkdir(exist_ok=True)
    for f in sorted(glob.glob(args.src + "/raw_*.png")):
        name = Path(f).stem.replace("raw", "spr")
        spr = to_sprite(f, args.target_h, pal)
        # a sprite that is almost fully opaque was not keyed: the background
        # does not reach the border (scene or frame) - curate or discard
        op = (np.array(spr)[..., 3] > 0).mean()
        if op > 0.95:
            print(f"WARN {name}: {op:.0%} opaque - background likely not keyed")
        spr.save(f"{args.src}/sprites/{name}.png")
        print("ok", name)
