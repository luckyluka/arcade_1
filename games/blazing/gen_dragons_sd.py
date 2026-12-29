#!/usr/bin/env python3
"""Cut out SD-generated dragon raw images and emit games/blazing/dragons.h.

Alpha is extracted by treating the dominant corner colour as background
(magenta-free SD output). Each sprite is cropped to its opaque bbox, then
letterboxed onto the target canvas. Deterministic.
"""
import sys, math, glob as _g
from pathlib import Path
import numpy as np
from PIL import Image, ImageFilter

ROOT = Path(__file__).resolve().parent
REPO = ROOT
ASSETS = ROOT / "assets"
OUT = ROOT / "dragons.h"

# (name, source glob or file, target w, target h, frames)
ASSET = {
    "spr_player":   "players/player-dragon-{i+1}-*.png",
    "spr_enemy":    "players/enemy-red-imp-1-*.png",
    "spr_boss":     "players/enemy-big-winged-demon-*.png",
    "spr_fireball": "effects/projectile-fire-orb-small-*.png",
    "spr_expl_l":   "effects/explosion-frame-1-*.png",
    "spr_pickup":   "effects/powerup-gold-star-*.png",
}
SPECS = [
    ("spr_player",   "players/player-dragon-{idx}-*.png", 48, 60, 4),
    ("spr_enemy",    "players/enemy-red-imp-1-*.png",      40, 46, 1),
    ("spr_boss",     "players/enemy-big-winged-demon-*.png", 96, 88, 1),
    ("spr_fireball", "effects/projectile-fire-orb-small-*.png", 6, 18, 1),
    ("spr_expl_l",   "effects/explosion-frame-1-*.png",   64, 64, 1),
    ("spr_pickup",   "effects/powerup-gold-star-*.png",    24, 24, 1),
]


def dominant_bg(a):
    """Most common colour among the four corners (background colour)."""
    h, w = a.shape[:2]
    corners = np.array([a[0, 0], a[0, w - 1], a[h - 1, 0], a[h - 1, w - 1]])
    # round to nearest 8 for grouping
    q = (corners // 8) * 8
    vals, counts = np.unique(q, axis=0, return_counts=True)
    return vals[counts.argmax()]


def cutout(im, tw, th):
    a = np.array(im.convert("RGB")).astype(int)
    bg = dominant_bg(a)
    dist = np.abs(a - bg).sum(axis=2)
    alpha = np.clip((dist - 60) * 255 / 120, 0, 255).astype(np.uint8)
    # solid mask for clean bbox
    solid = (alpha > 60).astype(np.uint8) * 255
    if solid.sum() == 0:
        alpha = np.full_like(alpha, 255)
    else:
        mask_img = Image.fromarray(solid)
        mask_img = mask_img.filter(ImageFilter.MinFilter(3)).filter(ImageFilter.MaxFilter(3))
        alpha = np.where(np.array(mask_img) > 0, alpha, 0).astype(np.uint8)
    rgba = np.dstack([a, alpha])
    im2 = Image.fromarray(rgba.astype(np.uint8), "RGBA")
    bbox = im2.getbbox()
    if bbox is None:
        bbox = (0, 0, im2.width, im2.height)
    im2 = im2.crop(bbox)
    # letterbox onto target canvas
    out = Image.new("RGBA", (tw, th), (0, 0, 0, 0))
    im2.thumbnail((tw, th), Image.LANCZOS)
    out.alpha_composite(im2, ((tw - im2.width) // 2, (th - im2.height) // 2))
    return out


def main():
    frames = []
    for name, pat, tw, th, nf in SPECS:
        for i in range(nf):
            fpattern = pat.format(idx=i + 1) if "{idx}" in pat else pat
            fpath = ASSETS / fpattern
            matches = sorted(_g.glob(str(fpath)))
            if not matches:
                print("MISSING", fpattern); sys.exit(1)
            f = Path(matches[0])
            if not f.exists():
                print("MISSING", f); sys.exit(1)
            im = cutout(Image.open(f), tw, th)
            arr = name if nf == 1 else f"{name}_{i}"
            frames.append((arr, im, tw, th))
    lines = [
        "// dragons.h — SD-generated dragon sprites for blazing (do not edit)",
        "#ifndef DRAGONS_H", "#define DRAGONS_H", "",
        "#include <stddef.h>", "",
    ]
    for arr, im, tw, th in frames:
        macro = arr.upper()
        data = im.tobytes()
        lines.append(f"#define {macro}_W {tw}")
        lines.append(f"#define {macro}_H {th}")
        lines.append(f"static const unsigned char {arr}_rgba[{len(data)}] = {{")
        for i in range(0, len(data), 12):
            chunk = data[i:i + 12]
            lines.append("    " + ", ".join(f"0x{b:02x}" for b in chunk) + ",")
        lines.append("};")
        lines.append("")
    lines.append("#endif")
    OUT.write_text("\n".join(lines) + "\n")
    print("wrote", OUT, "with", len(frames), "sprite frames")


if __name__ == "__main__":
    main()
