import glob
from pathlib import Path
from PIL import Image, ImageFilter
import numpy as np
from patharg import path_arg

def frame(path, size, palette_img, key=(255, 0, 255)):
    im = Image.open(path).convert("RGB")
    a = np.array(im).astype(int)
    mask = Image.fromarray(((np.abs(a - np.array(key)).sum(axis=2) > 120) * 255).astype("uint8"))
    im = im.resize((size, size), Image.BOX)
    mask = mask.resize((size, size), Image.BOX).point(lambda v: 255 if v > 127 else 0)
    pal = Image.open(palette_img).convert("P")
    # mode-filter the palette indices, not the RGB: PIL's ModeFilter works
    # per channel on RGB and would mix colours that are not in the palette
    im = im.quantize(palette=pal, dither=Image.Dither.NONE)
    im = im.filter(ImageFilter.ModeFilter(3)).convert("RGB")
    out = im.convert("RGBA"); out.putalpha(mask)
    return out

if __name__ == "__main__":
    d, size = path_arg(1), int(path_arg(2))
    Path(d + "/sprites").mkdir(exist_ok=True)
    for f in sorted(glob.glob(d + "/raw_*.png")):
        frame(f, size, "palette.png").save(f"{d}/sprites/{Path(f).stem.replace('raw', 'spr')}.png")