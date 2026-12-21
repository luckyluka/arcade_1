#!/usr/bin/env python3
"""Generate 8 ground-field texture sprites (16x16, fully opaque, subtle
noise patterns) for the 32-bit palette bank 12. Outputs to
spritegen/out/flyover_pack/ground/gfield_N.png. Colours are distinct earth
families so the shared combined palette picks up a usable range."""
import os
import random
from PIL import Image

OUT = "spritegen/out/flyover_pack/ground"
os.makedirs(OUT, exist_ok=True)

# 8 earth colour families (r, g, b) — distinct enough for farthest-first
# palette selection to pick a usable spread.
BASES = [
    (34,  90,  40),   # dark green   (sky field 0)
    (62, 116,  51),   # light green  (sky field 1)
    (85, 140,  58),   # olive green  (sky field 2)
    (58,  83, 102),   # slate blue   (sky field 3)
    (120, 118,  84),  # moss         (sky field 4)
    (107,  83,  51),  # brown earth  (sky field 5)
    (43,  78,  99),   # deep blue    (sky field 6)
    (71, 107,  54),   # sage         (sky field 7)
]

rng = random.Random(12345)  # deterministic

for i, (br, bg, bb) in enumerate(BASES):
    im = Image.new("RGBA", (16, 16), (0, 0, 0, 0))
    px = im.load()
    for y in range(16):
        for x in range(16):
            # subtle per-pixel noise around the base colour
            nr = min(255, max(0, br + rng.randint(-12, 12)))
            ng = min(255, max(0, bg + rng.randint(-12, 12)))
            nb = min(255, max(0, bb + rng.randint(-12, 12)))
            # occasional darker speckle for texture
            if rng.random() < 0.15:
                nr = nr * 2 // 3
                ng = ng * 2 // 3
                nb = nb * 2 // 3
            px[x, y] = (nr, ng, nb, 255)
    im.save(os.path.join(OUT, "gfield_%d.png" % i))
    print("wrote gfield_%d.png  base=(%d,%d,%d)" % (i, br, bg, bb))
