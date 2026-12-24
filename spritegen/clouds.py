import argparse
from pathlib import Path
import numpy as np
from PIL import Image

_parser = argparse.ArgumentParser(
    prog="clouds.py",
    description="generate cloud tiles and sky gradients",
)
_parser.add_argument(
    "outdir",
    nargs="?",
    default="out/bg",
    help="output directory (default: out/bg); must not start with '-'",
)
OUT = Path(_parser.parse_args().outdir)
OUT.mkdir(parents=True, exist_ok=True)

def tile_noise(w, h, cells, seed):
    """value noise that wraps in both axes."""
    rng = np.random.default_rng(seed)
    g = rng.random((cells, cells))
    g3 = np.tile(g, (3, 3))
    im = Image.fromarray((g3 * 255).astype("uint8")).resize((w * 3, h * 3), Image.BICUBIC)
    return np.array(im)[h:2 * h, w:2 * w] / 255.0

def fbm(w, h, seed, base=4):
    acc, amp, tot = np.zeros((h, w)), 1.0, 0.0
    for o in range(5):
        acc += amp * tile_noise(w, h, base * 2 ** o, seed + o); tot += amp; amp *= .5
    return acc / tot

def smooth(x, a, b):
    t = np.clip((x - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)

def cloud_tile(w=512, h=512, seed=1, cover=.55, tint=(1.0, 1.0, 1.0), shadow=(.62, .70, .85)):
    n = fbm(w, h, seed)
    alpha = smooth(n, 1 - cover, 1 - cover + .18)
    dy, dx = np.gradient(tile_noise(w, h, 6, seed + 50) * .65 + tile_noise(w, h, 14, seed + 51) * .35)
    shade = np.clip(.62 + (dx + dy) * 22, 0, 1)             # light from the top-left
    top, sh = np.array(tint), np.array(shadow)
    rgb = sh[None, None, :] * (1 - shade[..., None]) + top[None, None, :] * shade[..., None]
    rgb = rgb * (.80 + .20 * smooth(n, .5, .85))[..., None]
    return Image.fromarray((np.dstack([np.clip(rgb, 0, 1), alpha]) * 255).astype("uint8"), "RGBA")

def sky_gradient(w, h, top, bottom):
    t = np.linspace(0, 1, h)[:, None, None]
    a, b = np.array(top) / 255, np.array(bottom) / 255
    col = a * (1 - t) + b * t
    return Image.fromarray((np.repeat(col, w, axis=1) * 255).astype("uint8"), "RGB")

if __name__ == "__main__":
    layers = {"far": (1, .45, (.92, .95, 1.0)), "mid": (2, .55, (1, 1, 1)), "near": (3, .62, (1, 1, 1))}
    for name, (seed, cover, tint) in layers.items():
        cloud_tile(512, 512, seed, cover, tint).save(OUT / f"clouds_{name}.png")
    bands = {"stratosphere": ((10, 20, 60), (40, 80, 160)), "high": ((40, 90, 190), (120, 180, 235)),
             "mid": ((90, 160, 225), (170, 210, 240)), "low": ((140, 195, 235), (215, 230, 240)),
             "ground": ((170, 205, 230), (230, 235, 225))}
    for name, (t, b) in bands.items():
        sky_gradient(16, 512, t, b).resize((480, 512)).save(OUT / f"sky_{name}.png")
    sky = sky_gradient(1024, 1024, (90, 160, 225), (170, 210, 240)).convert("RGBA")
    c = Image.open(OUT / "clouds_mid.png")
    for x in (0, 512):
        for y in (0, 512): sky.alpha_composite(c, (x, y))
    sky.save(OUT / "clouds_check_2x2.png")
    print("wrote", OUT)