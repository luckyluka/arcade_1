from PIL import Image
from patharg import path_arg
src, canvas, dst = path_arg(1), int(path_arg(2)), path_arg(3)
im = Image.open(src).convert("RGBA")
bg = Image.new("RGBA", (canvas, canvas), (255, 0, 255, 255))
bg.alpha_composite(im, ((canvas - im.width) // 2, canvas - im.height - 2))  # same feet baseline every frame
bg.resize((512, 512), Image.NEAREST).convert("RGB").save(dst)