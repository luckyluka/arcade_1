from PIL import Image
from pathlib import Path

src = Path("Dark Fantasy Dragon Sprite Atlas.png")
out = Path("reference/dark_fantasy_16")
out.mkdir(parents=True, exist_ok=True)

im = Image.open(src).convert("RGBA")
w, h = im.size
cw, ch = w // 4, h // 4

names = [
    "dragon_player", "bat_demon", "gargoyle", "wyvern",
    "eyeball", "winged_orc", "serpent", "winged_imp",
    "demon_boss", "dragon_boss", "fireball", "magic_orb",
    "small_explosion", "large_explosion", "powerup_crystal",
    "ruined_fortress",
]

for i, name in enumerate(names):
    row, col = divmod(i, 4)
    crop = im.crop((col*cw, row*ch, (col+1)*cw, (row+1)*ch))
    crop.save(out / f"{i+1:02d}_{name}.png")

print(f"Created {len(names)} sprites in {out}/")
