#!/usr/bin/env python3
"""prep_art.py - spritegen output -> games/flyover art strips + assets.json.

Sources (all gitignored spritegen output, owner art):
    ships   spritegen/out/ships/cutouts/ship_*.png   keyed RGBA cutouts
    fx      spritegen/out/fx/...                     procedural glow, RGBA
    terrain spritegen/out/terrain/forest_00.png      canopy, keyed gaps
                                                     (the tree, card 11.3)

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
import math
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
    # ground structure parts (GST roles) — spritegen/flyover_pack.py output.
    # All share bank 4 (freed by merging needle into bank 3).
    ("runway",   "spritegen/out/flyover_pack/ground/runway.png",   1, 8,  "gpart"),
    ("parked",   "spritegen/out/flyover_pack/ground/parked.png",   1, 14, "gpart"),
    ("flank",    "spritegen/out/flyover_pack/ground/flank.png",    1, 22, "gpart"),
    ("core",     "spritegen/out/flyover_pack/ground/core.png",     1, 30, "gpart"),
    ("radar_dish","spritegen/out/flyover_pack/ground/radar_dish.png",1, 24, "gpart"),
    ("bunker",   "spritegen/out/flyover_pack/ground/bunker.png",   1, 20, "gpart"),
    ("convoy",   "spritegen/out/flyover_pack/ground/convoy.png",   1, 16, "gpart"),
    # sky cloud puffs (bank 13) — drawn full-precision via sprite4 instead
    # of RGB565 rect rows in draw_clouds().
    ("cloud_puff",  "spritegen/out/flyover_pack/ground/cloud_puff.png",  1, 32, "cloud"),
    ("cloud_bank",  "spritegen/out/flyover_pack/ground/cloud_bank.png",  1, 48, "cloud"),
    # ground-field texture sprites (8 shades, bank 12) — drawn full-precision
    # via the 32-bit palette instead of RGB565 arcade1_rect() in draw_ground().
    # Source images are generated procedurally by gen_gfield.py.
    ("gfield_0", "spritegen/out/flyover_pack/ground/gfield_0.png", 1, 16, "gfield"),
    ("gfield_1", "spritegen/out/flyover_pack/ground/gfield_1.png", 1, 16, "gfield"),
    ("gfield_2", "spritegen/out/flyover_pack/ground/gfield_2.png", 1, 16, "gfield"),
    ("gfield_3", "spritegen/out/flyover_pack/ground/gfield_3.png", 1, 16, "gfield"),
    ("gfield_4", "spritegen/out/flyover_pack/ground/gfield_4.png", 1, 16, "gfield"),
    ("gfield_5", "spritegen/out/flyover_pack/ground/gfield_5.png", 1, 16, "gfield"),
    ("gfield_6", "spritegen/out/flyover_pack/ground/gfield_6.png", 1, 16, "gfield"),
    ("gfield_7", "spritegen/out/flyover_pack/ground/gfield_7.png", 1, 16, "gfield"),
    # card 11.3: the boss (the widest unused cutout, 126x128 natural ->
    # 94x96) and the forest canopy (a disc cut from forest_00, see
    # make_tree_frame). The tree is not a ship: kind "tree" means no
    # key_ship pass (its source is RGB, keyed by colour family below).
    ("boss",   "spritegen/out/ships/cutouts/ship_072.png", 1, 96, "ship"),
    ("tree",   "spritegen/out/terrain/forest_00.png", 1, 40, "tree"),
]

# 16 banks total. Bank 3 is shared by bolt+needle (projectiles, simple
# palettes); bank 4 is freed for the 7 ground-structure part sprites which
# all share one multi-colour palette; bank 11 is shared by the three orbs
# (pickups, similar glow families); bank 12 holds the 8 ground-field
# texture sprites drawn full-precision via the 32-bit palette.
BANKS = {"player": 0, "foe_a": 1, "foe_b": 2, "bolt": 3, "needle": 3,
         "boom_s": 5, "boom_b": 6,
         "sentry": 7, "dart": 8, "tank": 9, "ace": 10,
         "orb_p": 11, "orb_s": 11, "orb_b": 11,
         "boss": 14, "tree": 15,
         "runway": 4, "parked": 4, "flank": 4, "core": 4,
         "radar_dish": 4, "bunker": 4, "convoy": 4,
         "gfield_0": 12, "gfield_1": 12, "gfield_2": 12, "gfield_3": 12,
         "gfield_4": 12, "gfield_5": 12, "gfield_6": 12, "gfield_7": 12,
         "cloud_puff": 13, "cloud_bank": 13}

# Sprites that share one device bank (one combined palette uploaded once).
SHARED_BANKS = {3: ["bolt", "needle"],
                4: ["runway", "parked", "flank", "core", "radar_dish",
                    "bunker", "convoy"],
                11: ["orb_p", "orb_s", "orb_b"],
                12: ["gfield_0", "gfield_1", "gfield_2", "gfield_3",
                     "gfield_4", "gfield_5", "gfield_6", "gfield_7"],
                13: ["cloud_puff", "cloud_bank"]}

PROV_SHIP = {"tool": "agent-authored", "model": "stable-diffusion-v1-5 + lcm-lora",
             "prompt": "top-down sci-fi spaceship (spritegen owner batch)",
             "seed": 0, "licence": "owner to confirm"}
PROV_FX = {"tool": "procedural", "model": "",
           "prompt": "spritegen/fx.py glow fx", "seed": 0,
           "licence": "owner to confirm"}
PROV_TERRAIN = {"tool": "local-ingest", "model": "",
                "prompt": "crop of spritegen/out/terrain/forest_00.png "
                          "(owner art, canopy disc)",
                "seed": 0, "licence": "owner to confirm"}


def xrgb8888(r, g, b):
    return (r << 16) | (g << 8) | b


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


def build_palette(frames, n=15, min_count=1):
    """Farthest-first palette over the surviving pixels' RGB565 colours.

    Median cut starved the art's rare accents: the player ship's 13
    bright-red pixels (of 547) lost their bin to the dominant blue-grey
    cloud and landed 125 units from the nearest palette entry. Greedy
    farthest-first always reserves the next slot for the colour farthest
    from the chosen set, so accents, extremes and outliers survive while
    the dominant cloud still gets most of the bins.

    Deterministic: candidates in first-seen order, strict > tie-breaking.
    """
    seen = {}                                # xrgb8888 -> [count, (r, g, b)]
    for f in frames:
        a = f.split()[3].getdata()
        for (r, g, b, _), av in zip(f.getdata(), a):
            if not av:
                continue
            k = xrgb8888(r, g, b)
            if k == xrgb8888(*KEY):
                continue
            if k in seen:
                seen[k][0] += 1
            else:
                seen[k] = [1, (r, g, b)]
    if not seen:
        return [(128, 128, 128)]
    cands = [(v[1], v[0]) for v in seen.values()]   # first-seen order
    # Frequency floor (for soft-glow fx): skip single-pixel outliers unless
    # too few colours remain.
    if min_count > 1:
        freq_cands = [t for t in cands if t[1] >= min_count]
        if len(freq_cands) >= n:
            cands = freq_cands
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
    if kind == "gpart":
        return [0, 0, w, h]
    return None


# --- the tree (card 11.3) -------------------------------------------------
#
# forest_00 is canopy art with keyed-out gaps: magenta #DC00F8 and the
# purple edge family #7100BD/#A700DB. Key them by colour family (red and
# blue high, green low) rather than key_ship's distance-to-magenta: the
# purple sits 208 units from (255,0,255) and would survive.

def tree_is_keyed(r, g, b):
    return r > 90 and b > 90 and g < 70


def pick_tree_window(src, size=96, step=16):
    """The window of forest_00 with the most canopy and the least keyed
    gap: scan every (step, step) offset, score = unkeyed fraction x
    distinct-colour count (capped so a noisy flat patch cannot win on
    variety alone), strict > keeps the first -- deterministic."""
    px = src.load()
    n = (size // 2) ** 2                    # sampled pixels per window
    best, best_score = (0, 0), -1
    for y in range(0, src.height - size + 1, step):
        for x in range(0, src.width - size + 1, step):
            keyed, cols = 0, set()
            for yy in range(y, y + size, 2):
                for xx in range(x, x + size, 2):
                    r, g, b = px[xx, yy]
                    if tree_is_keyed(r, g, b):
                        keyed += 1
                    else:
                        cols.add(xrgb8888(r, g, b))
            score = (n - keyed) * min(len(cols), 40)
            if score > best_score:
                best, best_score = (x, y), score
    return best


def add_outline(frame, col=(16, 20, 32, 255)):
    """Add a 1-px dark outline on transparent 4-neighbors of opaque pixels."""
    w, h = frame.size
    src = frame.load()
    out = frame.copy()
    dst = out.load()
    for y in range(h):
        for x in range(w):
            if src[x, y][3] != 0:
                continue
            for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                nx, ny = x + dx, y + dy
                if 0 <= nx < w and 0 <= ny < h and src[nx, ny][3] != 0:
                    dst[x, y] = col
                    break
    return out


def make_tree_frame(src, size=96):
    """A round canopy crown: the best window of forest_00, its keyed gaps
    cut out, then masked to a lumpy disc -- a tree reads as a circle from
    straight above, which is the view this game has of the ground."""
    x0, y0 = pick_tree_window(src, size)
    sp = src.load()
    out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    op = out.load()
    c = (size - 1) / 2.0
    for y in range(size):
        for x in range(size):
            dx, dy = x - c, y - c
            if (dx * dx + dy * dy) ** 0.5 > \
               44.0 * (0.90 + 0.10 * math.sin(5.0 * math.atan2(dy, dx) + 0.7)):
                continue
            r, g, b = sp[x0 + x, y0 + y]
            if tree_is_keyed(r, g, b):
                continue
            op[x, y] = (r, g, b, 255)
    print("     tree window (%d,%d) from forest_00" % (x0, y0))
    return out


def main():
    art_dir = HERE / "art"
    art_dir.mkdir(exist_ok=True)
    manifest = {"format": 1, "palettes": {}, "sprites": [],
                "roles": {}, "animations": [], "maps": []}

    # name -> (src, frames_n, target_h, kind)
    sprite_info = {}
    for name, src, frames_n, target_h, kind in SPRITES:
        sprite_info[name] = (src, frames_n, target_h, kind)

    # Names that live in a shared bank (combined palette).
    shared_names = set()
    for _bank, names in SHARED_BANKS.items():
        shared_names.update(names)

    # --- Pass 1: load, key, trim, scale, save strips; collect frames -----
    all_frames = {}   # name -> list of PIL frames
    sprite_kind = {}  # name -> kind
    for name, (src, frames_n, target_h, kind) in sprite_info.items():
        is_ship = kind in ("ship",)
        if kind == "tree":
            frames = [make_tree_frame(Image.open(ROOT / src).convert("RGB"))]
        else:
            frames = split_strip(str(ROOT / src), frames_n)
            # gpart sources are already keyed RGBA from flyover_pack.py:
            # binarise alpha only, don't touch RGB (key_ship would poison
            # red/crimson art near magenta).
            keyer = key_ship if is_ship else \
                    key_fx if kind == "gpart" else key_fx
            frames = [keyer(f) for f in frames]
        frames = scale(trim(frames), target_h)
        if is_ship:
            frames = [add_outline(f) for f in frames]
        w, h = frames[0].size
        strip = Image.new("RGBA", (w * frames_n, h))
        for i, f in enumerate(frames):
            strip.paste(f, (i * w, 0))
        strip.save(art_dir / ("%s.png" % name))
        all_frames[name] = frames
        sprite_kind[name] = kind
        print("     processed %s: %d frame(s) %dx%d" % (name, frames_n, w, h))

    # --- Pass 2: build palettes (per-sprite, or combined per shared bank)
    palettes = {}  # name -> list of (r, g, b)
    for bank, names in SHARED_BANKS.items():
        combined = []
        for name in names:
            combined.extend(all_frames[name])
        pal = build_palette(combined, min_count=1)
        for name in names:
            palettes[name] = pal

    for name, frames in all_frames.items():
        if name in palettes:
            continue
        kind = sprite_kind[name]
        palettes[name] = build_palette(frames,
                                       min_count=2 if kind is None else 1)

    # --- Pass 3: write manifest -----------------------------------------
    for name, src, frames_n, target_h, kind in SPRITES:
        frames = all_frames[name]
        w, h = frames[0].size
        pal = palettes[name]
        is_ship = kind in ("ship",)
        prov = PROV_SHIP if is_ship else \
               PROV_TERRAIN if kind == "tree" else PROV_FX
        entry = {"name": name, "file": "art/%s.png" % name, "palette": name,
                 "frames": frames_n, "quantize": "nearest",
                 "provenance": prov}
        box = collision_box(kind, w, h)
        if box:
            entry["collision"] = box
        if kind is None:
            manifest["roles"][name] = "effect"
        manifest["sprites"].append(entry)
        manifest["palettes"][name] = {
            "bank": BANKS[name],
            "colors": ["#%02X%02X%02X" % KEY] +
                      ["#%02X%02X%02X" % c for c in pal]}
        print("%-7s %2d frame(s) %3dx%-3d palette %2d colours bank %d"
              % (name, frames_n, w, h, len(pal), BANKS[name]))

    (HERE / "assets.json").write_text(json.dumps(manifest, indent=1) + "\n")
    print("wrote %s" % (HERE / "assets.json"))


if __name__ == "__main__":
    main()
