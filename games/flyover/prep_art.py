#!/usr/bin/env python3
"""prep_art.py - spritegen output -> games/flyover art strips + assets.json.

Sources (all gitignored spritegen output, owner art):
    ships   spritegen/out/ships/cutouts/ship_*.png   keyed RGBA cutouts
    fx      spritegen/out/fx/...                     procedural glow, RGBA

Per sprite, deterministic steps (PIL only, no randomness):

  1. finish the key: for ships, pixels within 160 of magenta are
     background leftovers key.py left behind (and their RGB is poisoned
     with magenta, which LANCZOS would bleed into the resized edge) --
     they go transparent and their RGB is blacked;
  2. binarise alpha (the device's sprite4 has no partial alpha: 0 or
     drawn), then trim every frame to the union content bbox so a strip's
     frames stay aligned;
  3. scale to the target height with LANCZOS, re-threshold (ringing
     recreates partial alpha), even width (a 4-bit row is w/2 bytes -
     odd width draws NOTHING, silently);
  4. build a <=15-colour palette from the surviving pixels (median cut,
     frequency weighted), deduped by RGB565, key colour excluded.

assets.json declares every sprite with quantize "nearest" (the art is
continuous-tone; assetc maps each pixel to the palette's nearest entry)
and colors[0] as the never-drawn key slot.

Run from anywhere:  .venv/bin/python3 games/flyover/prep_art.py
"""
import json
from pathlib import Path
from PIL import Image

HERE = Path(__file__).resolve().parent          # games/flyover
ROOT = HERE.parent.parent                       # repo root
KEY = (255, 0, 255)                             # colors[0]: never drawn

# name, source (repo-relative), frames, target frame height, collision kind
#
# The six ships, chosen from the 100 cutouts for silhouette separation
# (card 11.1): player 010 and foes 003/016 were the prototype's three;
# sentry 060 is the wide red-striped gun platform, dart 045 the slim
# needle (12x28 after scaling -- a small target, hence 200 points),
# tank 052 the heavy multi-engine hull, ace 018 the green/gold rival
# (42x40, the player's exact size).
SPRITES = [
    ("player", "spritegen/out/ships/cutouts/ship_010.png", 1, 40, "ship"),
    ("foe_a",  "spritegen/out/ships/cutouts/ship_003.png", 1, 36, "ship"),
    ("foe_b",  "spritegen/out/ships/cutouts/ship_016.png", 1, 36, "ship"),
    ("sentry", "spritegen/out/ships/cutouts/ship_060.png", 1, 36, "ship"),
    ("dart",   "spritegen/out/ships/cutouts/ship_045.png", 1, 28, "ship"),
    ("tank",   "spritegen/out/ships/cutouts/ship_052.png", 1, 48, "ship"),
    ("ace",    "spritegen/out/ships/cutouts/ship_018.png", 1, 40, "ship"),
    ("bolt",   "spritegen/out/fx/projectiles/bolt_cyan_strip.png", 4, 20, "bolt"),
    ("needle", "spritegen/out/fx/projectiles/needle_red_strip.png", 4, 20, "needle"),
    ("boom_s", "spritegen/out/fx/explosion/boom_small_strip.png", 12, 32, None),
    ("boom_b", "spritegen/out/fx/explosion/boom_big_strip.png", 12, 64, None),
    # the three pickups (card 11.2): the orb strips' colours are the
    # labels -- P green, S cyan, B orange -- at 16x16
    ("orb_p",  "spritegen/out/fx/projectiles/orb_green_strip.png", 4, 16, "bolt"),
    ("orb_s",  "spritegen/out/fx/projectiles/orb_cyan_strip.png", 4, 16, "bolt"),
    ("orb_b",  "spritegen/out/fx/projectiles/orb_orange_strip.png", 4, 16, "bolt"),
]

# 16 banks total: 0..13 here, 14..15 free for cards 11.3+
BANKS = {"player": 0, "foe_a": 1, "foe_b": 2, "bolt": 3,
         "needle": 4, "boom_s": 5, "boom_b": 6,
         "sentry": 7, "dart": 8, "tank": 9, "ace": 10,
         "orb_p": 11, "orb_s": 12, "orb_b": 13}

PROV_SHIP = {"tool": "agent-authored", "model": "stable-diffusion-v1-5 + lcm-lora",
             "prompt": "top-down sci-fi spaceship (spritegen owner batch)",
             "seed": 0, "licence": "owner to confirm"}
PROV_FX = {"tool": "procedural", "model": "",
           "prompt": "spritegen/fx.py glow fx", "seed": 0,
           "licence": "owner to confirm"}


def rgb565(r, g, b):
    return ((r >> 3) << 11) | ((g >> 2) << 5) | (b >> 3)


def split_strip(path, frames):
    im = Image.open(path).convert("RGBA")
    if im.width % frames:
        raise SystemExit("%s: width %d not divisible into %d frames"
                         % (path, im.width, frames))
    fw = im.width // frames
    return [im.crop((i * fw, 0, (i + 1) * fw, im.height)) for i in range(frames)]


def key_ship(im, a_min=128):
    """Magenta leftovers -> transparent+black; binarise the soft edge."""
    out = []
    for r, g, b, a in im.getdata():
        if abs(r - KEY[0]) + abs(g - KEY[1]) + abs(b - KEY[2]) <= 160:
            out.append((0, 0, 0, 0))
        else:
            out.append((r, g, b, 255 if a >= a_min else 0))
    im.putdata(out)
    return im


def key_fx(im, a_min=40):
    """Glow falloff -> binary alpha; fx.py already stores black under 0.
    40 keeps the explosion's fading tail (its last frames peak at alpha
    255, 159, 84 -- a 100 threshold empties frame 10 outright)."""
    im.putalpha(im.split()[3].point(lambda v: 255 if v >= a_min else 0))
    return im


def trim(frames):
    """Union content bbox across frames (a strip's frames stay aligned).
    A fully transparent frame -- the explosion's last one is -- joins the
    union as an empty crop instead of failing."""
    box = None
    for f in frames:
        b = f.split()[3].getbbox()          # alpha band only: rgb is full-frame
        if b is None:
            continue
        box = b if box is None else (min(box[0], b[0]), min(box[1], b[1]),
                                     max(box[2], b[2]), max(box[3], b[3]))
    if box is None:
        raise SystemExit("every frame empty after keying")
    return [f.crop(box) for f in frames]


def scale(frames, target_h):
    w0, h0 = frames[0].size
    w = max(2, round(w0 * target_h / h0))
    w -= w % 2                                  # even: 4-bit rows are w/2 bytes
    out = []
    for f in frames:
        f = f.resize((w, target_h), Image.LANCZOS)
        f.putalpha(f.split()[3].point(lambda v: 255 if v >= 110 else 0))
        out.append(f)
    return out


def build_palette(frames, n=15):
    """Farthest-first palette over the surviving pixels' RGB565 colours.

    Median cut starved the art's rare accents: the player ship's 13
    bright-red pixels (of 547) lost their bin to the dominant blue-grey
    cloud and landed 125 units from the nearest palette entry. Greedy
    farthest-first always reserves the next slot for the colour farthest
    from the chosen set, so accents, extremes and outliers survive while
    the dominant cloud still gets most of the bins.

    Deterministic: candidates in first-seen order, strict > tie-breaking.
    """
    seen = {}                                # rgb565 -> [count, (r, g, b)]
    for f in frames:
        a = f.split()[3].getdata()
        for (r, g, b, _), av in zip(f.getdata(), a):
            if not av:
                continue
            k = rgb565(r, g, b)
            if k == rgb565(*KEY):
                continue
            if k in seen:
                seen[k][0] += 1
            else:
                seen[k] = [1, (r, g, b)]
    if not seen:
        return [(128, 128, 128)]
    cands = [(v[1], v[0]) for v in seen.values()]   # first-seen order
    if len(cands) <= n:
        return [c for c, _ in cands]
    chosen = [max(cands, key=lambda t: t[1])[0]]    # seed: most frequent
    while len(chosen) < n:
        best, bestd = None, -1
        for c, _ in cands:
            if c in chosen:
                continue
            d = min(sum((x - y) ** 2 for x, y in zip(c, s)) for s in chosen)
            if d > bestd:
                best, bestd = c, d
        chosen.append(best)
    return chosen


def collision_box(kind, w, h):
    if kind == "ship":
        return [w // 4, h // 4, w - w // 4 * 2, h - h // 4 * 2]
    if kind == "bolt":
        return [w // 4, h // 4, w - w // 4 * 2, h - h // 4 * 2]
    if kind == "needle":
        return [w // 4, 0, w - w // 4 * 2, h]
    return None


def main():
    art_dir = HERE / "art"
    art_dir.mkdir(exist_ok=True)
    manifest = {"format": 1, "palettes": {}, "sprites": [],
                "roles": {}, "animations": [], "maps": []}
    for name, src, frames_n, target_h, kind in SPRITES:
        is_ship = kind in ("ship",)
        frames = split_strip(str(ROOT / src), frames_n)
        frames = [key_ship(f) if is_ship else key_fx(f) for f in frames]
        frames = scale(trim(frames), target_h)
        w, h = frames[0].size
        strip = Image.new("RGBA", (w * frames_n, h))
        for i, f in enumerate(frames):
            strip.paste(f, (i * w, 0))
        strip.save(art_dir / ("%s.png" % name))
        pal = build_palette(frames)
        manifest["palettes"][name] = {
            "bank": BANKS[name],
            "colors": ["#%02X%02X%02X" % KEY] +
                      ["#%02X%02X%02X" % c for c in pal]}
        entry = {"name": name, "file": "art/%s.png" % name, "palette": name,
                 "frames": frames_n, "quantize": "nearest",
                 "provenance": PROV_SHIP if is_ship else PROV_FX}
        box = collision_box(kind, w, h)
        if box:
            entry["collision"] = box
        if kind is None:
            manifest["roles"][name] = "effect"
        manifest["sprites"].append(entry)
        print("%-7s %2d frame(s) %3dx%-3d palette %2d colours"
              % (name, frames_n, w, h, len(pal)))
    (HERE / "assets.json").write_text(json.dumps(manifest, indent=1) + "\n")
    print("wrote %s" % (HERE / "assets.json"))


if __name__ == "__main__":
    main()
