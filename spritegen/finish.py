import glob, colorsys
from pathlib import Path
from PIL import Image
import numpy as np
from patharg import path_arg

def defringe(im, grow=1):
    a = np.array(im.convert("RGBA")).astype(int)
    alpha = a[..., 3]
    # shrink alpha by 1 px to drop the magenta rim
    from PIL import ImageFilter
    m = Image.fromarray(alpha.astype("uint8")).filter(ImageFilter.MinFilter(2 * grow + 1))
    a[..., 3] = np.array(m)
    # pull remaining magenta-ish pixels toward neighbors: desaturate them
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    mag = (r > g + 40) & (b > g + 40)
    gray = ((r + g + b) // 3)
    for c in range(3):
        a[..., c] = np.where(mag, gray, a[..., c])
    return Image.fromarray(a.astype("uint8"), "RGBA")

def mirror(im, side="left"):
    w, h = im.size
    if side == "left":
        half = im.crop((0, 0, w // 2, h))
        out = im.copy(); out.paste(half.transpose(Image.FLIP_LEFT_RIGHT), (w - w // 2, 0))
    else:
        half = im.crop((w - w // 2, 0, w, h))
        out = im.copy(); out.paste(half.transpose(Image.FLIP_LEFT_RIGHT), (0, 0))
    return out

def hueshift(im, deg):
    a = np.array(im).astype(float) / 255
    hsv = np.array([[colorsys.rgb_to_hsv(*px[:3]) for px in row] for row in a])
    hsv[..., 0] = (hsv[..., 0] + deg / 360) % 1.0
    hsv[..., 1] = np.clip(hsv[..., 1] * 1.8, 0, 1)      # gray ships need extra saturation
    rgb = np.array([[colorsys.hsv_to_rgb(*px) for px in row] for row in hsv])
    out = np.dstack([rgb, a[..., 3]])
    return Image.fromarray((out * 255).astype("uint8"), "RGBA")

src = path_arg(1)                                 # folder with cutouts/ship_*.png
Path(src + "/final").mkdir(exist_ok=True)
for f in sorted(glob.glob(src + "/cutouts/ship_*.png")):
    im = defringe(Image.open(f))
    im = mirror(im, "left")                         # use "right" if the right half is better
    stem = Path(f).stem
    im.save(f"{src}/final/{stem}.png")
    for name, deg in [("red", 0), ("green", 100), ("blue", 210), ("gold", 45)]:
        hueshift(im, deg).save(f"{src}/final/{stem}_{name}.png")