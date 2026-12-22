#!/usr/bin/env python3
"""ddp_pack8.py - pack an SD ship image into an 8-bpp sprite kit (255 colours + transparent).

  python ddp_pack8.py out/ddp_r1/cands/raw_003.png --name ship8_003 --height 128

Proposed format (spec delta, not in v0.4): SPRITE8 = 1 byte/pixel, index 0 = transparent,
1..255 = colour from a 256-entry palette bank. 16 banks x 256 entries = 4096 palette entries.
Self-contained: needs only numpy + Pillow. Does not import ddp_ship.py.

Output (out/ddp_pack8/<name>/): <name>_c|l1|l2.bin (W*H bytes), <name>_flame0..3.bin,
<name>_assets.h (arrays + 256-entry palette banks), <name>_preview.png, per-frame PNGs.
Right-bank frames are the l1/l2 data drawn flipped (hflip).
"""
import argparse, colorsys
from pathlib import Path
import numpy as np
from PIL import Image, ImageEnhance, ImageFilter

# ------------------------------------------------------------------ keying
def flood_from_corners(cand):
    h, w = cand.shape
    bg = np.zeros_like(cand)
    for y, x in [(0, 0), (0, w - 1), (h - 1, 0), (h - 1, w - 1)]:
        if cand[y, x]: bg[y, x] = True
    while True:
        n = bg.copy()
        n[1:] |= bg[:-1]; n[:-1] |= bg[1:]; n[:, 1:] |= bg[:, :-1]; n[:, :-1] |= bg[:, 1:]
        n &= cand
        if (n == bg).all(): return bg
        bg = n

def key_corners(im):
    arr = np.array(im.convert("RGB")).astype(int)
    cand = ((arr[..., 0] - arr[..., 1]) > 60) & ((arr[..., 2] - arr[..., 1]) > 60)
    bg = flood_from_corners(cand)
    if not bg.any():
        raise SystemExit("no magenta background at the corners; pass --mask with a silhouette PNG")
    a = Image.fromarray(((~bg) * 255).astype("uint8")).filter(ImageFilter.MinFilter(5))
    gray = arr.mean(axis=2, keepdims=True).repeat(3, axis=2)
    arr = np.where(cand[..., None], gray, arr)
    out = Image.fromarray(arr.astype("uint8")).convert("RGBA"); out.putalpha(a)
    return out

def apply_mask(src, mask_path):
    m = np.array(Image.open(mask_path).convert("RGB").resize(src.size, Image.NEAREST)).astype(int)
    bg = (m[..., 0] > 200) & (m[..., 1] < 60) & (m[..., 2] > 200)
    alpha = Image.fromarray(((~bg) * 255).astype("uint8")).filter(ImageFilter.MinFilter(3))
    arr = np.array(src.convert("RGB")).astype(int)
    mag = (arr[..., 0] > arr[..., 1] + 40) & (arr[..., 2] > arr[..., 1] + 40)
    arr = np.where(mag[..., None], arr.mean(axis=2, keepdims=True).repeat(3, axis=2), arr)
    out = Image.fromarray(arr.astype("uint8")).convert("RGBA"); out.putalpha(alpha)
    return out

# ------------------------------------------------------------------ helpers
def lum(c): return .299 * c[0] + .587 * c[1] + .114 * c[2]

def hue_shift(rgb, deg):
    h, s, v = colorsys.rgb_to_hsv(*[c / 255 for c in rgb])
    if s < .25: return tuple(int(c) for c in rgb)             # leave whites / greys alone
    return tuple(int(round(c * 255)) for c in colorsys.hsv_to_rgb((h + deg / 360) % 1, s, v))

def bank_transform(im, sx):
    w, h = im.size; nw = max(2, round(w * sx))
    out = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    out.alpha_composite(im.resize((nw, h), Image.LANCZOS), ((w - nw) // 2, 0))
    return out

def components(mask, conn8=True):
    h, w = mask.shape; seen = np.zeros((h, w), bool); comps = []
    nb = [(1, 0), (-1, 0), (0, 1), (0, -1)] + ([(1, 1), (1, -1), (-1, 1), (-1, -1)] if conn8 else [])
    for y in range(h):
        for x in range(w):
            if not mask[y, x] or seen[y, x]: continue
            comp = [(y, x)]; stack = [(y, x)]; seen[y, x] = True
            while stack:
                cy, cx = stack.pop()
                for dy, dx in nb:
                    ny, nx = cy + dy, cx + dx
                    if 0 <= ny < h and 0 <= nx < w and mask[ny, nx] and not seen[ny, nx]:
                        seen[ny, nx] = True; comp.append((ny, nx)); stack.append((ny, nx))
            comps.append(comp)
    return comps

def remove_stray(idx, min_px=8):
    comps = components(idx > 0)
    if len(comps) > 1:
        comps.sort(key=len, reverse=True)
        for c in comps[1:]:
            if len(c) < min_px:
                for p in c: idx[p] = 0
    return idx

def dilate(mask, n):
    m = mask.copy()
    for _ in range(n):
        d = m.copy()
        d[1:] |= m[:-1]; d[:-1] |= m[1:]; d[:, 1:] |= m[:, :-1]; d[:, :-1] |= m[:, 1:]
        d[1:, 1:] |= m[:-1, :-1]; d[1:, :-1] |= m[:-1, 1:]; d[:-1, 1:] |= m[1:, :-1]; d[:-1, :-1] |= m[1:, 1:]
        m = d
    return m

def xrgb(c): return (int(c[0]) << 16) | (int(c[1]) << 8) | int(c[2])

def render(idx, pal256, scale=1, flip=False):
    pal = np.array(pal256, dtype="uint8")
    rgba = np.zeros(idx.shape + (4,), "uint8")
    rgba[..., :3] = pal[idx]; rgba[..., 3] = np.where(idx > 0, 255, 0)
    im = Image.fromarray(rgba, "RGBA")
    if flip: im = im.transpose(Image.FLIP_LEFT_RIGHT)
    return im.resize((im.width * scale, im.height * scale), Image.NEAREST) if scale != 1 else im

# ------------------------------------------------------------------ flame (24x40, 32-step ramp)
FLAME_STOPS = [(255, 255, 255), (255, 240, 150), (255, 200, 60), (255, 130, 30), (220, 60, 20), (120, 20, 20)]

def flame_palette(steps=32):
    xs = np.linspace(0, len(FLAME_STOPS) - 1, steps)
    out = []
    for x in xs:
        i = min(int(x), len(FLAME_STOPS) - 2); t = x - i
        out.append(tuple(int(round(FLAME_STOPS[i][c] * (1 - t) + FLAME_STOPS[i + 1][c] * t)) for c in range(3)))
    return out

def flame_frames(w=24, h=40, lengths=(32, 38, 28, 36), steps=32):
    frames = []
    for L in lengths:
        f = np.zeros((h, w), int)
        for y in range(min(L, h)):
            t = y / L; hw = 9.2 * (1 - t) ** .8
            for x in range(w):
                dx = abs(x - (w - 1) / 2)
                if dx <= hw:
                    c = dx / max(hw, .5); v = min(max(.55 * t + .45 * c, 0), .999)
                    f[y, x] = 1 + int(v * steps)
        frames.append(f)
    return frames

# ------------------------------------------------------------------ main
def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("image"); p.add_argument("--name", default="ship8"); p.add_argument("--out", default="out/ddp_pack8")
    p.add_argument("--height", type=int, default=128, help="frame height incl. outline")
    p.add_argument("--colors", type=int, default=255, help="max colours incl. outline (<=255)")
    p.add_argument("--outline", type=int, default=1, help="outline thickness in px (0 = none)")
    p.add_argument("--dither", action="store_true", help="Floyd-Steinberg dithering (smoother gradients, noisier)")
    p.add_argument("--saturate", type=float, default=1.15)
    p.add_argument("--bank1", type=float, default=.80); p.add_argument("--bank2", type=float, default=.58)
    p.add_argument("--p2-hue", type=float, default=150)
    p.add_argument("--mask", default=None); p.add_argument("--no-mask", action="store_true")
    p.add_argument("--rgba", action="store_true", help="also write raw RGBA frames (for a 32-bit sprite format)")
    a = p.parse_args()

    ip = Path(a.image)
    src = Image.open(ip).convert("RGBA")
    auto = ip.with_name(ip.name.replace("raw_", "sil_"))
    mask_path = a.mask or (str(auto) if (not a.no_mask and auto != ip and auto.exists()) else None)
    if mask_path: print("clipping to silhouette:", mask_path); keyed = apply_mask(src, mask_path)
    else: keyed = src if np.array(src)[..., 3].min() < 255 else key_corners(src)
    keyed = keyed.crop(keyed.getbbox())

    pad = a.outline
    ih = a.height - 2 * pad
    iw = max(2, round(keyed.width * ih / keyed.height))
    work = keyed.resize((iw * 2, ih * 2), Image.LANCZOS)
    rgbw = ImageEnhance.Color(work.convert("RGB")).enhance(a.saturate)
    work = Image.merge("RGBA", (*rgbw.split(), work.split()[3]))
    hi = {"c": work, "l1": bank_transform(work, a.bank1), "l2": bank_transform(work, a.bank2)}
    rgba = {k: v.resize((iw, ih), Image.LANCZOS) for k, v in hi.items()}

    # one shared palette from the centre frame
    n = min(a.colors, 255) - (1 if pad else 0)
    c_rgb = np.array(rgba["c"].convert("RGB")); c_al = np.array(rgba["c"])[..., 3] > 127
    q = Image.fromarray(c_rgb[c_al].reshape(-1, 1, 3).astype("uint8")).quantize(
        colors=n, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
    pal = np.unique(np.array(q.getpalette()[:n * 3]).reshape(-1, 3), axis=0)
    pal = pal[np.argsort([lum(c) for c in pal])]
    n = len(pal)
    pimg = Image.new("P", (1, 1))
    pimg.putpalette([int(v) for v in pal.flatten()] + [int(v) for v in list(pal[0]) * (256 - n)])
    dith = Image.Dither.FLOYDSTEINBERG if a.dither else Image.Dither.NONE

    cw, ch = iw + 2 * pad, ih + 2 * pad
    cw += cw % 2   # width must be even
    ol_idx = n + 1
    ol_col = tuple(int(c * .45) for c in pal[0])
    frames = {}
    for name, im in rgba.items():
        al = np.array(im)[..., 3] > 127
        idx0 = np.array(im.convert("RGB").quantize(palette=pimg, dither=dith))
        idx0[idx0 >= n] = 0
        idx = np.where(al, idx0 + 1, 0)
        canvas = np.zeros((ch, cw), int)
        canvas[pad:pad + ih, pad:pad + iw] = idx
        canvas = remove_stray(canvas)
        if pad:
            m = canvas > 0
            canvas[dilate(m, pad) & ~m] = ol_idx
        frames[name] = canvas

    base = [(0, 0, 0)] + [tuple(int(v) for v in c) for c in pal] + ([ol_col] if pad else [])
    base += [(0, 0, 0)] * (256 - len(base))
    banks = {
        "main": base,
        "player2": [base[0]] + [hue_shift(c, a.p2_hue) for c in base[1:]],
        "flash": [base[0]] + [tuple(int(v + (255 - v) * .85) for v in c) for c in base[1:]],
        "shadow": [base[0]] + [tuple(int(v * .15) for v in c) for c in base[1:]],
    }
    fl_pal = [(0, 0, 0)] + flame_palette(); fl_pal += [(0, 0, 0)] * (256 - len(fl_pal))
    flames = flame_frames()

    out = Path(a.out) / a.name; out.mkdir(parents=True, exist_ok=True)
    for name, idx in frames.items():
        (out / f"{a.name}_{name}.bin").write_bytes(idx.astype("uint8").tobytes())
        render(idx, banks["main"]).save(out / f"{a.name}_{name}.png")
        if a.rgba:
            im = rgba[name]; canvas = Image.new("RGBA", (cw, ch), (0, 0, 0, 0)); canvas.alpha_composite(im, (pad, pad))
            (out / f"{a.name}_{name}.rgba").write_bytes(canvas.tobytes())
    for i, f in enumerate(flames):
        (out / f"{a.name}_flame{i}.bin").write_bytes(f.astype("uint8").tobytes())

    def carr(label, data):
        vals = [f"0x{b:02x}" for b in data]
        per = 12
        lines = [", ".join(vals[i:i + per]) for i in range(0, len(vals), per)]
        body = ",\n    ".join(lines)
        return f"static const unsigned char {label}[{len(data)}] = {{\n    {body}\n}};\n"
    def parr(label, pl):
        rows = [", ".join(f"0x{xrgb(c):06x}" for c in pl[i:i + 8]) for i in range(0, 256, 8)]
        return f"static const unsigned int {label}[256] = {{\n    " + ",\n    ".join(rows) + "\n};\n"
    U = a.name.upper()
    H = ["/* GENERATED by ddp_pack8.py - 8bpp: 1 byte/pixel, 0 = transparent, 1..255 = palette entry. */",
         f"#define {U}_W {cw}", f"#define {U}_H {ch}", "#define %s_FLAME_W 24" % U, "#define %s_FLAME_H 40" % U, ""]
    for name in ("c", "l1", "l2"):
        H.append(carr(f"{a.name}_{name}", frames[name].astype("uint8").tobytes()))
    for i, f in enumerate(flames):
        H.append(carr(f"{a.name}_flame{i}", f.astype("uint8").tobytes()))
    for bname, pl in banks.items(): H.append(parr(f"{a.name}_pal_{bname}", pl))
    H.append(parr(f"{a.name}_pal_flame", fl_pal))
    (out / f"{a.name}_assets.h").write_text("\n".join(H) + "\n")

    sc = 2 if a.height >= 96 else 6
    cols = [("c", False), ("l1", False), ("l2", False), ("l1", True), ("l2", True)]
    gap = 10; tw, th = cw * sc + gap, ch * sc + gap
    sheet = Image.new("RGBA", (tw * 5 + 24 * sc * 4 + 40, th * 4 + 10), (24, 26, 40, 255))
    for r, (bn, bp) in enumerate(banks.items()):
        for c, (fn, fl) in enumerate(cols):
            sheet.alpha_composite(render(frames[fn], bp, sc, fl), (c * tw + 5, r * th + 5))
    for i, f in enumerate(flames):
        sheet.alpha_composite(render(f, fl_pal, sc), (tw * 5 + 20 + i * 24 * sc, 5))
    sheet.save(out / f"{a.name}_preview.png")

    used = len(set(frames["c"].flatten()) - {0})
    size = sum(f.size for f in frames.values())
    print(f"{a.name}: frame {cw}x{ch}, {used} colours used in c-frame, {size/1024:.1f} KB for 3 ship frames (8bpp)")
    print("wrote", out)

if __name__ == "__main__":
    main()