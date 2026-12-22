#!/usr/bin/env python3
"""ddp_ship.py - DoDonPachi-style player ship for ARCADE-1 (spec v0.5).

  python ddp_ship.py sil  --n 16                      # preview silhouettes
  python ddp_ship.py gen  --n 8                       # SD img2img candidates
  python ddp_ship.py pack out/ddp/cands/raw_003.png   # -> 8-bpp frames + palette banks + header

Spec v0.5 facts this script uses:
  * SPRITE8 = 8 bpp, 1 byte per pixel, 0 transparent, 1..255 colours
    -> ALL frames of one ship are quantised to ONE shared palette bank.
  * Palette bank = 256 XRGB8888 entries (entry 0 = transparent placeholder).
  * FLAGS bit0 = hflip   -> only the LEFT bank frames are stored; right = hflip.
  * PAL_BANK recolours   -> player-2, hit-flash and shadow are palette banks, zero extra pixels.
  * per-sprite alpha     -> the shadow bank is the ship drawn dark at low alpha.
  * width must be even   -> canvas widths are forced even.
"""
import argparse, colorsys, random, sys
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageEnhance

MAGENTA = (255, 0, 255)
S = 512

# ----------------------------------------------------------------- silhouettes
def ddp_silhouette(seed):
    r = random.Random(seed)
    cx = 256
    top, bot = r.randint(40, 70), r.randint(440, 470)
    s = r.randint(24, 36)                         # fuselage half-width
    y1 = r.randint(200, 250)                      # wing root leading edge
    tip = r.randint(120, 190)
    ytip = y1 + r.randint(70, 120)
    cw = r.randint(30, 50)
    fin = r.randint(70, 110)                      # rear fin / pod outer edge
    pts = [(0, top), (s * .6, top + r.randint(60, 90))]
    if r.random() < .6:                           # canards
        cy = top + r.randint(90, 130); ct = s + r.randint(30, 55)
        pts += [(s, cy - 10), (ct, cy + 14), (ct - 4, cy + 30), (s, cy + 36)]
    pts += [(s, y1), (tip, ytip), (tip - 8, ytip + cw), (s + 14, ytip + cw - 18)]
    ytail = ytip + cw + r.randint(10, 40)
    pts += [(fin, ytail), (fin - 6, bot), (s * .9, bot - 6),
            (s * .5, bot - r.randint(10, 26)), (0, bot - r.randint(10, 26))]
    pts = [(max(0, x), min(max(y, 6), 506)) for x, y in pts]
    im = Image.new("RGB", (S, S), MAGENTA)
    d = ImageDraw.Draw(im)
    d.polygon([(cx + x, y) for x, y in pts], fill=(150, 150, 160))
    d.polygon([(cx - x, y) for x, y in pts], fill=(150, 150, 160))
    return tint(im)

def tint(im):
    """colour scheme + surface detail so img2img has something to repaint:
    white fuselage, blue wings, red tips, shading, panel lines, cockpit, noise."""
    a = np.array(im).astype(float)
    mask = ~((a[..., 0] > 200) & (a[..., 1] < 60) & (a[..., 2] > 200))
    y, x = np.mgrid[0:S, 0:S]
    dx = np.abs(x - 256)
    span = dx[mask].max(); ytop = y[mask].min(); ybot = y[mask].max()
    out = a.copy()
    out[mask] = (55, 105, 205)
    out[mask & (dx < 34)] = (235, 235, 242)
    out[mask & (dx > span * .82)] = (210, 50, 55)
    # shading: darker toward the edges and the tail
    shade = 1 - .30 * (dx / span) ** 1.5 - .18 * ((y - ytop) / max(ybot - ytop, 1))
    out *= np.clip(shade, .4, 1)[..., None]
    # panel lines (thin dark bands) inside the hull
    for yy in range(ytop + 90, ybot - 20, 38):
        out[mask & (np.abs(y - yy) < 2)] *= .55
    out[mask & (np.abs(dx - 34) < 2)] *= .55
    # cockpit canopy
    cock = ((x - 256) / 15.0) ** 2 + ((y - (ytop + 105)) / 30.0) ** 2 < 1
    out[mask & cock] = (70, 200, 255)
    # engine glow at the tail
    eng = (dx < 22) & (np.abs(y - (ybot - 6)) < 9)
    out[mask & eng] = (255, 170, 60)
    out[mask] += np.random.default_rng(7).normal(0, 14, (int(mask.sum()), 3))
    out[~mask] = a[~mask]
    img = Image.fromarray(np.clip(out, 0, 255).astype("uint8"))
    soft = img.filter(ImageFilter.GaussianBlur(1.2))
    keep = Image.fromarray((mask * 255).astype("uint8"))
    img.paste(soft, mask=keep)
    return img

def cmd_sil(a):
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    t, cols = 128, 8
    rows = (a.n + cols - 1) // cols
    sheet = Image.new("RGB", (cols * t, rows * t), (40, 40, 40))
    for i in range(a.n):
        im = ddp_silhouette(a.seed + i)
        sheet.paste(im.resize((t, t), Image.LANCZOS), ((i % cols) * t, (i // cols) * t))
    sheet.save(out / "sil_sheet.png")
    print("wrote", out / "sil_sheet.png", "(index = row-major position + --seed)")

# ----------------------------------------------------------------- SD candidates
PROMPT = ("single player fighter spacecraft seen directly from above, top-down view, "
          "vertical shooter sprite, nose pointing up, symmetrical, compact sleek hull, "
          "white and blue armor with red accents, glowing cockpit canopy, twin engine nozzles at the rear")
STYLE = "digital painting, concept art, crisp, high contrast, detailed shading"
BG = "isolated on a solid magenta background"
NEG = ("side view, front view, perspective, 3d, background glow, nebula, space, planet, stars, "
       "multiple ships, text, blurry, circle, badge, icon, frame, border")

def cmd_gen(a):
    import torch
    from diffusers import StableDiffusionImg2ImgPipeline, LCMScheduler
    pipe = StableDiffusionImg2ImgPipeline.from_pretrained(
        "stable-diffusion-v1-5/stable-diffusion-v1-5",
        torch_dtype=torch.float16, variant="fp16", safety_checker=None)
    pipe.scheduler = LCMScheduler.from_config(pipe.scheduler.config)
    pipe.load_lora_weights("latent-consistency/lcm-lora-sdv1-5", adapter_name="lcm")
    pipe.set_adapters(["lcm"], [1.0])
    if a.no_offload: pipe.to("cuda")
    else: pipe.enable_model_cpu_offload()
    pipe.enable_vae_slicing(); pipe.enable_attention_slicing()

    out = Path(a.out) / "cands"; out.mkdir(parents=True, exist_ok=True)
    prompt = f"{a.style}, {a.prompt}, {a.bg}"
    print("PROMPT:", prompt)
    sils = sorted(Path(a.sil_dir).glob("sil_*.png")) if a.sil_dir else None
    for i in range(a.n):
        dst = out / f"raw_{i:03d}.png"
        if dst.exists(): continue
        if sils: init = Image.open(sils[i % len(sils)]).convert("RGB").resize((a.size, a.size), Image.NEAREST)
        else:    init = ddp_silhouette(a.seed + i).resize((a.size, a.size), Image.NEAREST)
        init.save(out / f"sil_{i:03d}.png")
        g = torch.Generator("cpu").manual_seed(a.seed + i)
        img = pipe(prompt=prompt, negative_prompt=a.neg, image=init, strength=a.strength,
                   num_inference_steps=a.steps, guidance_scale=a.guidance, generator=g).images[0]
        img.save(dst); print("saved", dst, flush=True)

# ----------------------------------------------------------------- keying / helpers
def flood_from_corners(cand):
    """connected region of `cand` reachable from any corner (pure numpy, no Pillow floodfill)."""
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

def key_corners(im, thresh=45):
    """remove the magenta background even when it has a gradient/vignette:
    mark 'magenta-ish' pixels, keep only those connected to a corner."""
    rgb = im.convert("RGB")
    arr = np.array(rgb).astype(int)
    cand = ((arr[..., 0] - arr[..., 1]) > 60) & ((arr[..., 2] - arr[..., 1]) > 60)
    bg = flood_from_corners(cand)
    if not bg.any():
        raise SystemExit("could not find a magenta background at the image corners; use --mask with a silhouette")
    a = Image.fromarray(((~bg) * 255).astype("uint8"))
    a = a.filter(ImageFilter.MinFilter(5))                    # eat the magenta rim
    gray = arr.mean(axis=2, keepdims=True).repeat(3, axis=2)
    arr = np.where(cand[..., None], gray, arr)               # leftover pink inside the ship -> gray
    out = Image.fromarray(arr.astype("uint8")).convert("RGBA"); out.putalpha(a)
    return out

def apply_mask(src, mask_path):
    """clip an SD result to the init silhouette: the silhouette is the final authority on shape."""
    m = Image.open(mask_path).convert("RGB").resize(src.size, Image.NEAREST)
    mm = np.array(m).astype(int)
    bg = (mm[..., 0] > 200) & (mm[..., 1] < 60) & (mm[..., 2] > 200)
    alpha = Image.fromarray(((~bg) * 255).astype("uint8")).filter(ImageFilter.MinFilter(3))
    arr = np.array(src.convert("RGB")).astype(int)
    mag = (arr[..., 0] > arr[..., 1] + 40) & (arr[..., 2] > arr[..., 1] + 40)   # leftover pink inside the hull
    gray = arr.mean(axis=2, keepdims=True).repeat(3, axis=2)
    arr = np.where(mag[..., None], gray, arr)
    out = Image.fromarray(arr.astype("uint8")).convert("RGBA"); out.putalpha(alpha)
    return out

def hue_shift(rgb, deg):
    h, s, v = colorsys.rgb_to_hsv(*[c / 255 for c in rgb])
    return tuple(int(round(c * 255)) for c in colorsys.hsv_to_rgb((h + deg / 360) % 1, s, v))

def lum(c): return .299 * c[0] + .587 * c[1] + .114 * c[2]

def bank_transform(im, sx):
    """narrow the hi-res ship about its centre line (banking), keep the canvas."""
    w, h = im.size
    nw = max(2, round(w * sx))
    out = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    out.alpha_composite(im.resize((nw, h), Image.LANCZOS), ((w - nw) // 2, 0))
    return out

def mode_downscale(idx_hi, alpha_hi, k):
    """idx_hi: (th*k, tw*k) palette index 0..n-1 ; alpha_hi: bool. majority vote per cell."""
    H, W = idx_hi.shape; th, tw = H // k, W // k
    n = int(idx_hi.max()) + 1
    opaque = alpha_hi.reshape(th, k, tw, k).sum(axis=(1, 3)) > (k * k) / 2
    best = np.zeros((th, tw), int); bestc = np.full((th, tw), -1)
    for c in range(n):
        cnt = ((idx_hi == c) & alpha_hi).reshape(th, k, tw, k).sum(axis=(1, 3))
        better = cnt > bestc
        best[better] = c; bestc[better] = cnt[better]
    return np.where(opaque, best + 1, 0)                      # 0 = transparent, 1..n = colour

def pack8(idx):
    h, w = idx.shape
    return idx.astype("uint8").tobytes()

def render(idx, pal16, scale=1, flip=False):
    pal = np.array(pal16 + [(0, 0, 0)] * (16 - len(pal16)), dtype="uint8")
    rgba = np.zeros(idx.shape + (4,), "uint8")
    rgba[..., :3] = pal[idx]; rgba[..., 3] = np.where(idx > 0, 255, 0)
    im = Image.fromarray(rgba, "RGBA")
    if flip: im = im.transpose(Image.FLIP_LEFT_RIGHT)
    return im.resize((im.width * scale, im.height * scale), Image.NEAREST) if scale != 1 else im

def xrgb(c): return (c[0] << 16) | (c[1] << 8) | c[2]

# ----------------------------------------------------------------- flame (procedural, own bank)
FLAME_PAL = [(255, 255, 255), (255, 240, 150), (255, 200, 60), (255, 130, 30), (220, 60, 20), (120, 20, 20)]

def flame_frames(w=12, h=20, lengths=(16, 19, 14, 18)):
    frames = []
    for L in lengths:
        f = np.zeros((h, w), int)
        for y in range(h):
            if y >= L: continue
            t = y / L
            hw = 4.6 * (1 - t) ** .8
            for x in range(w):
                dx = abs(x - (w - 1) / 2)
                if dx <= hw:
                    c = dx / max(hw, .5)
                    v = min(max(.55 * t + .45 * c, 0), .999)
                    f[y, x] = 1 + int(v * len(FLAME_PAL))
        frames.append(f)
    return frames

# ----------------------------------------------------------------- pack
def cmd_pack(a):
    src = Image.open(a.image).convert("RGBA")
    amin = np.array(src)[..., 3].min()
    img_path = Path(a.image)
    auto = img_path.with_name(img_path.name.replace("raw_", "sil_"))      # raw_003.png -> sil_003.png
    mask_path = a.mask or (str(auto) if (not a.no_mask and auto != img_path and auto.exists()) else None)
    if mask_path:
        print("clipping to silhouette:", mask_path)
        keyed = apply_mask(src, mask_path)
    else:
        keyed = src if amin < 255 else key_corners(src)
    bb = keyed.getbbox()
    keyed = keyed.crop(bb)

    outline = not a.no_outline
    ih = a.height - (2 if outline else 0)
    iw = max(2, round(keyed.width * ih / keyed.height))
    k = 6
    center = keyed.resize((iw * k, ih * k), Image.LANCZOS)
    hi = {"c": center, "l1": bank_transform(center, a.bank1), "l2": bank_transform(center, a.bank2)}

    # flatten, then ONE shared palette from the centre frame
    def flat_rgb(im):
        rgb = im.convert("RGB").filter(ImageFilter.MedianFilter(5))
        return ImageEnhance.Color(rgb).enhance(a.saturate)
    ncol = a.colors - (1 if outline else 0)
    rgb_c = np.array(flat_rgb(center)); al_c = np.array(center)[..., 3] > 127
    px = rgb_c[al_c]
    q = Image.fromarray(px.reshape(-1, 1, 3).astype("uint8")).quantize(
        colors=ncol, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
    pal = np.array(q.getpalette()[:ncol * 3]).reshape(-1, 3)
    pal = np.unique(pal, axis=0)
    pal = pal[np.argsort([lum(c) for c in pal])]              # dark -> light
    n = len(pal)

    pad = 1 if outline else 0
    cw = iw + 2 * pad
    cw += cw % 2                                               # width must be even
    ch = ih + 2 * pad
    ol_idx = n + 1
    ol_col = tuple(int(c * .45) for c in pal[0])

    frames = {}
    for name, im in hi.items():
        rgb = np.array(flat_rgb(im)).astype(int); al = np.array(im)[..., 3] > 127
        d = ((rgb[:, :, None, :] - pal[None, None, :, :].astype(int)) ** 2).sum(axis=3)
        idx_hi = d.argmin(axis=2)
        idx = mode_downscale(idx_hi, al, k)                    # (ih, iw), 0 = transparent
        canvas = np.zeros((ch, cw), int)
        canvas[pad:pad + ih, pad:pad + iw] = idx
        if outline:
            m = canvas > 0
            dil = m.copy()
            dil[1:, :] |= m[:-1, :]; dil[:-1, :] |= m[1:, :]
            dil[:, 1:] |= m[:, :-1]; dil[:, :-1] |= m[:, 1:]
            canvas[dil & ~m] = ol_idx
        frames[name] = canvas

    # palette banks (16 entries each, entry 0 = transparent placeholder)
    base = [(0, 0, 0)] + [tuple(int(v) for v in c) for c in pal] + ([ol_col] if outline else [])
    base += [(0, 0, 0)] * (256 - len(base))
    banks = {
        "main":    base,
        "player2": [base[0]] + [hue_shift(c, a.p2_hue) for c in base[1:]],
        "flash":   [base[0]] + [tuple(int(c + (255 - c) * .85) for c in col) for col in base[1:]],
        "shadow":  [base[0]] + [tuple(int(c * .15) for c in col) for col in base[1:]],
    }

    out = Path(a.out) / a.name; out.mkdir(parents=True, exist_ok=True)
    flames = flame_frames()
    flame_pal = [(0, 0, 0)] + FLAME_PAL + [(0, 0, 0)] * (255 - len(FLAME_PAL))

    for name, idx in frames.items():
        (out / f"{a.name}_{name}.bin").write_bytes(pack8(idx))
        render(idx, banks["main"]).save(out / f"{a.name}_{name}.png")
    for i, f in enumerate(flames):
        (out / f"{a.name}_flame{i}.bin").write_bytes(pack8(f))

    # C header
    def carr(label, data):
        s = ", ".join(f"0x{b:02x}" for b in data)
        lines = [s[i:i + 96] for i in range(0, len(s), 96)]
        return f"static const unsigned char {label}[{len(data)}] = {{\n    " + "\n    ".join(lines) + "\n};\n"
    U = a.name.upper()
    H = ["/* GENERATED by ddp_ship.py - do not edit. 8 bpp, one byte per pixel, 0 = transparent. */",
         f"#define {U}_W {cw}", f"#define {U}_H {ch}",
         f"#define {U}_FLAME_W 12", f"#define {U}_FLAME_H 20", ""]
    for name in ("c", "l1", "l2"):
        H.append(f"/* frame '{name}' (right-bank = hflip of l1/l2) */")
        H.append(carr(f"{a.name}_{name}", pack8(frames[name])))
    for i, f in enumerate(flames):
        H.append(carr(f"{a.name}_flame{i}", pack8(f)))
    for bname, p in banks.items():
        H.append(f"static const unsigned int {a.name}_pal_{bname}[256] = {{ " +
                 ", ".join(f"0x{xrgb(c):06x}" for c in p) + " };")
    H.append(f"static const unsigned int {a.name}_pal_flame[256] = {{ " +
             ", ".join(f"0x{xrgb(c):06x}" for c in flame_pal) + " };")
    (out / f"{a.name}_assets.h").write_text("\n".join(H) + "\n")

    # preview: rows = banks, columns = c, l1, l2, l1 flipped, l2 flipped, then flame
    sc = 6
    cols = [("c", False), ("l1", False), ("l2", False), ("l1", True), ("l2", True)]
    gap = 10
    tile_w = cw * sc + gap; tile_h = ch * sc + gap
    sheet = Image.new("RGBA", (tile_w * 5 + 12 * sc * 4 + 40, tile_h * 4 + 10), (24, 26, 40, 255))
    for r, (bname, bp) in enumerate(banks.items()):
        for c, (fname, fl) in enumerate(cols):
            sheet.alpha_composite(render(frames[fname], bp, sc, fl), (c * tile_w + 5, r * tile_h + 5))
    for i, f in enumerate(flames):
        sheet.alpha_composite(render(f, flame_pal, sc), (tile_w * 5 + 20 + i * 12 * sc, 5))
    sheet.save(out / f"{a.name}_preview.png")

    print(f"{a.name}: frame {cw}x{ch}, {n} colours + {'outline + ' if outline else ''}transparent (8 bpp)")
    print("wrote", out)

# ----------------------------------------------------------------- cli
def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = p.add_subparsers(dest="cmd", required=True)

    s = sp.add_parser("sil"); s.add_argument("--n", type=int, default=16)
    s.add_argument("--seed", type=int, default=0); s.add_argument("--out", default="out/ddp")

    g = sp.add_parser("gen")
    g.add_argument("--n", type=int, default=8); g.add_argument("--seed", type=int, default=0)
    g.add_argument("--out", default="out/ddp"); g.add_argument("--sil-dir", default=None)
    g.add_argument("--prompt", default=PROMPT); g.add_argument("--style", default=STYLE)
    g.add_argument("--bg", default=BG); g.add_argument("--neg", default=NEG)
    g.add_argument("--strength", type=float, default=.72); g.add_argument("--steps", type=int, default=6)
    g.add_argument("--guidance", type=float, default=1.5); g.add_argument("--size", type=int, default=512)
    g.add_argument("--no-offload", action="store_true")

    k = sp.add_parser("pack"); k.add_argument("image")
    k.add_argument("--name", default="ddp_ship"); k.add_argument("--out", default="out/ddp_pack")
    k.add_argument("--height", type=int, default=48, help="frame height incl. outline")
    k.add_argument("--colors", type=int, default=255, help="max colours incl. outline (<=255)")
    k.add_argument("--mask", default=None, help="silhouette PNG to clip to (default: sil_NNN.png next to raw_NNN.png)")
    k.add_argument("--no-mask", action="store_true", help="key the background instead of clipping to the silhouette")
    k.add_argument("--no-outline", action="store_true")
    k.add_argument("--bank1", type=float, default=.80, help="x-scale of bank frame 1")
    k.add_argument("--bank2", type=float, default=.58, help="x-scale of bank frame 2")
    k.add_argument("--saturate", type=float, default=1.25, help="colour boost before quantising")
    k.add_argument("--p2-hue", type=float, default=150, help="hue shift of the player-2 bank")

    a = p.parse_args()
    {"sil": cmd_sil, "gen": cmd_gen, "pack": cmd_pack}[a.cmd](a)

if __name__ == "__main__":
    main()