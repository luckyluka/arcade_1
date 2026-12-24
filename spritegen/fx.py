import argparse
import colorsys
import math
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw, ImageEnhance

_parser = argparse.ArgumentParser(
    prog="fx.py",
    description="generate the projectile, explosion and effect sprite sets",
)
_parser.add_argument(
    "outdir",
    nargs="?",
    default="out/fx",
    help="output directory (default: out/fx); must not start with '-'",
)
OUT = Path(_parser.parse_args().outdir)

# ------------------------------------------------------------ helpers
def fbm(size, seed, octaves=(4, 8, 16, 32), weights=(.5, .3, .15, .05)):
    rng = np.random.default_rng(seed)
    acc = np.zeros((size, size))
    for o, w in zip(octaves, weights):
        g = Image.fromarray((rng.random((o, o)) * 255).astype("uint8"))
        acc += w * np.array(g.resize((size, size), Image.BICUBIC)) / 255.0
    return np.clip(acc, 0, 1)

def grid(size):
    c = (size - 1) / 2
    y, x = np.mgrid[0:size, 0:size]
    return (x - c) / (size / 2), (y - c) / (size / 2)

def to_rgba(light):
    """light: HxWx3 float 0..1 of emitted light -> straight-alpha RGBA."""
    a = np.clip(light.max(axis=2), 0, 1)
    rgb = np.where(a[..., None] > 1e-4, light / np.maximum(a[..., None], 1e-4), 0)
    return Image.fromarray((np.dstack([np.clip(rgb, 0, 1), a]) * 255).astype("uint8"), "RGBA")

def seg_dist(x, y, ax, ay, bx, by):
    px, py, dx, dy = x - ax, y - ay, bx - ax, by - ay
    t = np.clip((px * dx + py * dy) / max(dx * dx + dy * dy, 1e-9), 0, 1)
    return np.hypot(px - t * dx, py - t * dy)

COLORS = {
    "cyan":   np.array([0.25, 0.80, 1.00]),
    "red":    np.array([1.00, 0.25, 0.20]),
    "green":  np.array([0.40, 1.00, 0.35]),
    "orange": np.array([1.00, 0.60, 0.15]),
}
WHITE = np.array([1.0, 1.0, 1.0])

# ------------------------------------------------------------ projectiles (64x64, pointing up)
def bolt(size, col, k, n=4):
    x, y = grid(size); pulse = 1 + .10 * math.sin(2 * math.pi * k / n)
    d = seg_dist(x, y, 0, -.45, 0, .45)
    glow = np.exp(-(d / (.20 * pulse)) ** 2)
    core = np.exp(-(d / .07) ** 2)
    return glow[..., None] * col * .9 + core[..., None] * WHITE

def needle(size, col, k, n=4):
    x, y = grid(size); pulse = 1 + .08 * math.sin(2 * math.pi * k / n)
    d = seg_dist(x, y, 0, -.8, 0, .8)
    glow = np.exp(-(d / (.10 * pulse)) ** 2)
    core = np.exp(-(d / .035) ** 2)
    taper = np.clip(1 - np.abs(y) * .5, 0, 1)
    return (glow[..., None] * col * .9 + core[..., None] * WHITE) * taper[..., None]

def orb(size, col, k, n=4):
    x, y = grid(size); r = np.hypot(x, y)
    pulse = 1 + .10 * math.sin(2 * math.pi * k / n)
    nz = fbm(size, 100 + k, octaves=(3, 6, 12), weights=(.5, .3, .2))
    glow = np.exp(-(r / (.50 * pulse)) ** 2)
    body = np.clip(1 - r / (.30 * pulse * (.85 + .3 * nz)), 0, 1)
    core = np.exp(-(r / .12) ** 2)
    return glow[..., None] * col * .8 + body[..., None] * (col * .5 + .5) + core[..., None] * WHITE

def tracer(size, col, k, n=4):             # head with a fading tail
    x, y = grid(size)
    d = seg_dist(x, y, 0, -.35, 0, .85)
    tail = np.clip((y + .35) / 1.2, 0, 1)
    glow = np.exp(-(d / (.13 * (.4 + .6 * (1 - tail)))) ** 2) * (1 - tail) ** 1.3
    head = np.exp(-(np.hypot(x, y + .35) / .13) ** 2)
    return glow[..., None] * col + head[..., None] * WHITE

def thruster(size, col, k, n=4):           # flickering exhaust cone (top-pinned)
    x, y = grid(size)
    flick = 0.82 + 0.18 * math.sin(2 * math.pi * k / n)
    t = np.clip((y + 0.85) / (1.55 * flick), 0, 1)
    w = 0.34 * (1 - 0.65 * t)
    d = np.abs(x) / np.maximum(w, 1e-4)
    cone = np.exp(-(d ** 2)) * np.clip(1 - t, 0, 1) * (y > -0.88)
    core = np.exp(-((x / 0.14) ** 2 + ((y + 0.55) / 0.35) ** 2))
    return cone[..., None] * col + core[..., None] * WHITE

def mine(size, col, k, n=4):               # spiky pulsing hazard mine
    x, y = grid(size)
    r = np.hypot(x, y)
    ang = np.arctan2(y, x) + 0.25 * math.pi * (k / n)
    spikes = 0.42 + 0.18 * np.cos(6 * ang)
    pulse = 0.92 + 0.08 * math.sin(2 * math.pi * k / n)
    body = np.clip(1 - r / (spikes * pulse), 0, 1)
    glow = np.exp(-(r / 0.62) ** 2)
    core = np.exp(-(r / 0.18) ** 2)
    return glow[..., None] * col * 0.7 + body[..., None] * col + core[..., None] * WHITE

PROJ = {"bolt": bolt, "needle": needle, "orb": orb, "tracer": tracer,
        "thruster": thruster, "mine": mine}

def spark_frame(size, t):                  # crisp 4-frame hit/muzzle flash
    x, y = grid(size)
    r = np.hypot(x, y)
    ang = np.arctan2(y, x)
    rays = np.exp(-((np.abs(np.sin(4 * ang)) * r) / 0.07) ** 2)
    ring = np.exp(-((r - (0.15 + 0.65 * t)) / 0.08) ** 2)
    fade = 1 - 0.7 * t
    light = (rays * np.clip(1 - r, 0, 1) + ring * 0.8) * fade
    col = np.array([1.0, 0.85, 0.45])
    core = np.exp(-(r / (0.22 * (1 - 0.4 * t))) ** 2)
    return to_rgba(light[..., None] * col + core[..., None] * WHITE)

def shockwave_frame(size, t):              # expanding bomb/boss energy ring
    x, y = grid(size)
    r = np.hypot(x, y)
    rad = 0.12 + 0.82 * (1 - (1 - t) ** 2)
    ring = np.exp(-((r - rad) / 0.07) ** 2) * (1 - 0.85 * t)
    inner = np.exp(-((r - rad * 0.7) / 0.05) ** 2) * (1 - t) * 0.45
    col = np.array([0.45, 0.90, 1.0])
    return to_rgba(ring[..., None] * WHITE + inner[..., None] * col)

# ------------------------------------------------------------ explosion
RAMP_T = [0.0, 0.18, 0.42, 0.72, 1.0]
RAMP_C = np.array([[0, 0, 0], [90, 20, 10], [235, 75, 20], [255, 195, 70], [255, 252, 225]]) / 255.0

def explosion_frame(size, t, seed=7, sparks=36):
    x, y = grid(size); r = np.hypot(x, y)
    e = 1 - (1 - t) ** 2
    R = .30 + .62 * e
    n = fbm(size, seed)
    dens = np.clip(1 - r / (R * (.70 + .70 * n)), 0, 1)
    heat = dens * (1.25 - 1.15 * t)
    rgb = np.dstack([np.interp(heat, RAMP_T, RAMP_C[:, c]) for c in range(3)])
    smoke = np.array([.22, .20, .20])
    m = np.clip((t - .35) / .65, 0, 1) * np.clip(1 - heat * 1.5, 0, 1)
    rgb = rgb * (1 - m[..., None]) + smoke * m[..., None]
    alpha = np.clip(dens * 1.7, 0, 1) * (1 - t ** 3)
    img = np.dstack([rgb, alpha])

    if t < .25:                                              # white flash
        f = np.exp(-(r / (.35 + .5 * t)) ** 2) * (1 - t / .25)
        img[..., :3] = np.clip(img[..., :3] + f[..., None], 0, 1)
        img[..., 3] = np.clip(img[..., 3] + f, 0, 1)
    if t < .7:                                               # shock ring
        ring = np.exp(-((r - (.12 + .85 * e)) / .04) ** 2) * (1 - t / .7) * .9
        img[..., :3] = np.clip(img[..., :3] + ring[..., None] * np.array([1, .9, .75]), 0, 1)
        img[..., 3] = np.clip(img[..., 3] + ring, 0, 1)

    rng = np.random.default_rng(seed + 1)                    # sparks
    layer = Image.new("RGBA", (size, size), (0, 0, 0, 0)); dr = ImageDraw.Draw(layer)
    for _ in range(sparks):
        a = rng.uniform(0, 2 * math.pi); v = rng.uniform(.35, 1.05); life = rng.uniform(.5, 1.0)
        if t > life: continue
        d0 = v * e; d1 = max(v * (e - .14), 0)
        cx = cy = (size - 1) / 2; s = size / 2
        p0 = (cx + math.cos(a) * d0 * s, cy + math.sin(a) * d0 * s)
        p1 = (cx + math.cos(a) * d1 * s, cy + math.sin(a) * d1 * s)
        fade = 1 - t / life
        dr.line([p1, p0], fill=(255, int(190 + 60 * fade), int(80 + 100 * fade), int(255 * fade)),
                width=max(2, size // 40))
    sp = np.array(layer).astype(float) / 255
    a_ = sp[..., 3:]
    img[..., :3] = img[..., :3] * (1 - a_) + sp[..., :3] * a_
    img[..., 3] = np.clip(img[..., 3] + sp[..., 3], 0, 1)
    return Image.fromarray((np.clip(img, 0, 1) * 255).astype("uint8"), "RGBA")

# ------------------------------------------------------------ v0.5: 8-bpp packing (M30)
def lum(c): return .299 * c[0] + .587 * c[1] + .114 * c[2]

def xrgb(c): return (int(c[0]) << 16) | (int(c[1]) << 8) | int(c[2])

def hue_shift(rgb, deg):
    h, s, v = colorsys.rgb_to_hsv(rgb[0] / 255, rgb[1] / 255, rgb[2] / 255)
    if s < .25: return tuple(int(round(v * 255)) for _ in rgb)
    r, g, b = colorsys.hsv_to_rgb((h + deg / 360) % 1, s, v)
    return (int(round(r * 255)), int(round(g * 255)), int(round(b * 255)))

def quantize8(rgba, max_colors=255):
    """Convert RGBA -> (idx HxW uint8, palette Nx3 uint8). Index 0 = transparent."""
    rgb = np.array(rgba.convert("RGB"))
    al = np.array(rgba)[..., 3] > 127
    n = min(max_colors, 255)
    src = rgb[al].reshape(-1, 1, 3).astype("uint8")
    if src.size == 0:
        return np.zeros(rgba.size[::-1], dtype=np.uint8), np.zeros((256, 3), dtype=np.uint8)
    q = Image.fromarray(src).quantize(
        colors=n, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
    pal = np.unique(np.array(q.getpalette()[:n * 3]).reshape(-1, 3), axis=0)
    pal = pal[np.argsort([lum(c) for c in pal])]
    n = len(pal)
    pimg = Image.new("P", (1, 1))
    pimg.putpalette([int(v) for v in pal.flatten()] + [0] * (256 - n) * 3)
    full = np.array(rgba.convert("RGB").quantize(palette=pimg, dither=Image.Dither.NONE))
    full[~al] = 0
    idx = np.where(al, full + 1, 0).astype(np.uint8)
    base = np.zeros((256, 3), dtype=np.uint8)
    base[1:n + 1] = pal
    return idx, base

def banks8(base_pal, p2_hue=150):
    """main / player2 / flash / shadow palette banks from a 256-entry base (idx 0 = black)."""
    base = [tuple(int(v) for v in c) for c in base_pal]
    return {
        "main": base,
        "player2": [base[0]] + [hue_shift(c, p2_hue) for c in base[1:]],
        "flash": [base[0]] + [tuple(int(min(255, v + (255 - v) * 85 // 100)) for v in c) for c in base[1:]],
        "shadow": [base[0]] + [tuple(int(v * 15 // 100) for v in c) for c in base[1:]],
    }

def carr(label, data):
    vals = [f"0x{b:02x}" for b in data]
    per = 12
    lines = [", ".join(vals[i:i + per]) for i in range(0, len(vals), per)]
    body = ",\n    ".join(lines)
    return f"static const unsigned char {label}[{len(data)}] = {{\n    {body}\n}};\n"

def parr(label, pl):
    rows = [", ".join(f"0x{xrgb(c):06x}" for c in pl[i:i + 8]) for i in range(0, 256, 8)]
    return f"static const unsigned int {label}[256] = {{\n    " + ",\n    ".join(rows) + "\n};\n"

def write_assets(out_dir, name, frames_idx, pal256, w, h, nframes, p2_hue=150):
    """Write .bin files + _assets.h for one effect variant (8-bpp, v0.5)."""
    out = Path(out_dir) / name
    out.mkdir(parents=True, exist_ok=True)
    banks = banks8(pal256, p2_hue=p2_hue)
    for i, idx in enumerate(frames_idx):
        (out / f"{name}_f{i:02d}.bin").write_bytes(idx.astype(np.uint8).tobytes())
    H = [f"/* GENERATED by fx.py - 8bpp: 1 byte/pixel, 0 = transparent, 1..255 = palette entry. */",
         f"#define {name.upper()}_W {w}", f"#define {name.upper()}_H {h}",
         f"#define {name.upper()}_FRAMES {nframes}", ""]
    for i in range(nframes):
        H.append(carr(f"{name}_f{i:02d}", frames_idx[i].astype(np.uint8).tobytes()))
    for bname, pl in banks.items():
        H.append(parr(f"{name}_pal_{bname}", pl))
    (out / f"{name}_assets.h").write_text("\n".join(H) + "\n")
    return banks

def render_idx(idx, pal, scale=1, flip=False):
    pal = np.array(pal, dtype="uint8")
    rgba = np.zeros(idx.shape + (4,), "uint8")
    rgba[..., :3] = pal[idx]; rgba[..., 3] = np.where(idx > 0, 255, 0)
    im = Image.fromarray(rgba, "RGBA")
    if flip: im = im.transpose(Image.FLIP_LEFT_RIGHT)
    return im

# ------------------------------------------------------------ output
def strip(frames, path):
    w, h = frames[0].size
    s = Image.new("RGBA", (w * len(frames), h), (0, 0, 0, 0))
    for i, f in enumerate(frames): s.paste(f, (i * w, 0))
    s.save(path)

def preview(rows, path, bg=(18, 20, 30), scale=1):
    w = max(sum(f.width for f in r) for r in rows); h = sum(r[0].height for r in rows)
    sh = Image.new("RGBA", (w * scale, h * scale), bg + (255,)); y = 0
    for r in rows:
        x = 0
        for f in r:
            f2 = f.resize((f.width * scale, f.height * scale), Image.LANCZOS) if scale != 1 else f
            sh.alpha_composite(f2, (x, y)); x += f2.width
        y += r[0].height * scale
    sh.save(path)

if __name__ == "__main__":
    (OUT / "projectiles").mkdir(parents=True, exist_ok=True)
    (OUT / "explosion").mkdir(parents=True, exist_ok=True)
    (OUT / "effects").mkdir(parents=True, exist_ok=True)
    rows = []
    for name, fn in PROJ.items():
        for cname, col in COLORS.items():
            frames = [to_rgba(fn(64, col, k)) for k in range(4)]
            # --- v0.5: 8-bpp pack
            idxs, pal = quantize8(frames[0], max_colors=255)
            all_idx = [quantize8(f, max_colors=255)[0] for f in frames]
            write_assets(OUT / "projectiles", f"{name}_{cname}", all_idx, pal, 64, 64, 4)
            for k, f in enumerate(frames): f.save(OUT / "projectiles" / f"{name}_{cname}_{k}.png")
            strip(frames, OUT / "projectiles" / f"{name}_{cname}_strip.png")
            rows.append(frames)
    preview(rows, OUT / "projectiles_preview.png", scale=2)

    for variant, (size, seed) in {"big": (128, 7), "small": (64, 21)}.items():
        frames = [explosion_frame(size, i / 11, seed) for i in range(12)]
        idxs, pal = quantize8(frames[0], max_colors=255)
        all_idx = [quantize8(f, max_colors=255)[0] for f in frames]
        write_assets(OUT / "explosion", f"boom_{variant}", all_idx, pal, size, size, 12)
        for i, f in enumerate(frames): f.save(OUT / "explosion" / f"boom_{variant}_{i:02d}.png")
        strip(frames, OUT / "explosion" / f"boom_{variant}_strip.png")
    big = [Image.open(OUT / "explosion" / f"boom_big_{i:02d}.png") for i in range(12)]
    preview([big[:6], big[6:]], OUT / "explosion_preview.png")

    (OUT / "effects").mkdir(parents=True, exist_ok=True)
    sparks = [spark_frame(32, i / 3) for i in range(4)]
    idxs, pal = quantize8(sparks[0], max_colors=255)
    all_idx = [quantize8(f, max_colors=255)[0] for f in sparks]
    write_assets(OUT / "effects", "spark", all_idx, pal, 32, 32, 4)
    strip(sparks, OUT / "effects" / "spark_strip.png")
    waves = [shockwave_frame(96, i / 7) for i in range(8)]
    idxs, pal = quantize8(waves[0], max_colors=255)
    all_idx = [quantize8(f, max_colors=255)[0] for f in waves]
    write_assets(OUT / "effects", "shockwave", all_idx, pal, 96, 96, 8)
    strip(waves, OUT / "effects" / "shockwave_strip.png")
    print("wrote", OUT)
