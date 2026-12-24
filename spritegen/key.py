import glob
from pathlib import Path
from PIL import Image, ImageFilter
import numpy as np
from patharg import path_arg

d, size = path_arg(1), int(path_arg(2))          # e.g. out/ship_vector 128
Path(d + "/cutouts").mkdir(exist_ok=True)
for f in sorted(glob.glob(d + "/raw_*.png")):
    im = Image.open(f).convert("RGB")
    a = np.array(im).astype(int)
    dist = np.abs(a - np.array([255, 0, 255])).sum(axis=2)
    alpha = np.clip((dist - 100) * 255 / 120, 0, 255).astype("uint8")   # soft edge
    # solid subject mask: alpha > 40 with isolated specks opened off. It
    # drives both the crop (a handful of frame-edge noise dots would stretch
    # getbbox() to the full frame) and the alpha (background dots die).
    solid = Image.fromarray(((alpha > 40) * 255).astype("uint8"))
    solid = solid.filter(ImageFilter.MinFilter(3)).filter(ImageFilter.MaxFilter(3))
    alpha = np.where(np.array(solid) > 0, alpha, 0).astype("uint8")
    out = im.convert("RGBA"); out.putalpha(Image.fromarray(alpha))
    out = out.crop(out.getbbox())
    out.thumbnail((size, size), Image.LANCZOS)
    out.save(f"{d}/cutouts/{Path(f).stem.replace('raw', 'ship')}.png")
