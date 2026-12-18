import sys
from PIL import Image
src, canvas, dst = sys.argv[1], int(sys.argv[2]), sys.argv[3]
im = Image.open(src).convert("RGBA")
bg = Image.new("RGBA", (canvas, canvas), (255, 0, 255, 255))
bg.alpha_composite(im, ((canvas - im.width) // 2, canvas - im.height - 2))  # same feet baseline every frame
bg.resize((512, 512), Image.NEAREST).convert("RGB").save(dst)