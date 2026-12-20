import glob
from PIL import Image
fs = sorted(glob.glob("silhouettes/sil_*.png"), key=lambda f: int(f.split("_")[-1].split(".")[0]))
t, cols = 128, 10
rows = (len(fs) + cols - 1) // cols
sheet = Image.new("RGB", (cols * t, rows * t), (40, 40, 40))
for k, f in enumerate(fs):
    sheet.paste(Image.open(f).resize((t, t), Image.LANCZOS), ((k % cols) * t, (k // cols) * t))
sheet.save("silhouettes/_sheet.png")
print(len(fs), "silhouettes ->", "silhouettes/_sheet.png")