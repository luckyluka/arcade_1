import glob
from PIL import Image
from patharg import path_arg
d, s = path_arg(1), int(path_arg(2, "6"))
files = sorted(glob.glob(d + "/sprites/spr_*.png")) \
    or sorted(glob.glob(d + "/cutouts/ship_*.png"))   # key.py output
ims = [Image.open(f) for f in files]
w = max(i.width for i in ims); h = max(i.height for i in ims); cols = 4
rows = (len(ims) + cols - 1) // cols
sheet = Image.new("RGBA", (cols * (w*s + 8), rows * (h*s + 8)), (40, 40, 40, 255))
for k, im in enumerate(ims):
    im = im.resize((im.width*s, im.height*s), Image.NEAREST)
    sheet.alpha_composite(im, ((k % cols) * (w*s + 8) + 4, (k // cols) * (h*s + 8) + 4))
sheet.save(d + "/sheet.png")