import sys, math
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw

OUT = Path(sys.argv[1] if len(sys.argv) > 1 else "out/fx")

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

PROJ = {"bolt": bolt, "needle": needle, "orb": orb, "tracer": tracer}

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
    rows = []
    for name, fn in PROJ.items():
        for cname, col in COLORS.items():
            frames = [to_rgba(fn(64, col, k)) for k in range(4)]
            for k, f in enumerate(frames): f.save(OUT / "projectiles" / f"{name}_{cname}_{k}.png")
            strip(frames, OUT / "projectiles" / f"{name}_{cname}_strip.png")
            rows.append(frames)
    preview(rows, OUT / "projectiles_preview.png", scale=2)

    for variant, (size, seed) in {"big": (128, 7), "small": (64, 21)}.items():
        frames = [explosion_frame(size, i / 11, seed) for i in range(12)]
        for i, f in enumerate(frames): f.save(OUT / "explosion" / f"boom_{variant}_{i:02d}.png")
        strip(frames, OUT / "explosion" / f"boom_{variant}_strip.png")
    big = [Image.open(OUT / "explosion" / f"boom_big_{i:02d}.png") for i in range(12)]
    preview([big[:6], big[6:]], OUT / "explosion_preview.png")
    print("wrote", OUT)