#!/usr/bin/env python3
"""gen_bg_tiles.py - generate FLYOVER's 32-bit RGBA tile backgrounds.

Writes games/flyover/bg_tiles_assets.h: four biomes of 32x32 RGBA tiles,
30x68 tile maps (960x2160 px, vertically looping), plus transparent cloud
overlay tiles for the stratosphere.  The game draws the visible 30x18
tiles through SPRITE_RGBA_BATCH (GFX_CMD_SPRITE_RGBA_BATCH), using the
batch layout from gfx.h: 16 bytes per instance, little-endian pixel words
0xAABBGGRR so memory order is R,G,B,A.

T1a exports live beside the header and are generated from the same tile
data: tile_registry.json (stable name -> id, never renumbered), tileset.png
(atlas in id order), tileset.tsx (Tiled tileset with names/properties),
tiles.h (C ids/names), and contact_sheet_<biome>.png.  Files in
games/flyover/art/tiles/<name>.png (RGBA, active tile size) override the
generated tile of that name after size and alpha validation.

Everything is procedural and deterministic (integer hashes, no randomness,
no timestamps, no external inputs).  Run from anywhere:

    python3 games/flyover/gen_bg_tiles.py
    python3 games/flyover/gen_bg_tiles.py --check
    python3 games/flyover/gen_bg_tiles.py --tile-size 32
"""
import argparse, json, math, struct, sys, zlib
from pathlib import Path

import jungle_tiles

TS = 32
COLS = 30
ROWS = 68
BIOMES = ("sky", "farm", "forest", "strat")

HERE = Path(__file__).resolve().parent
OUT = HERE / "bg_tiles_assets.h"
DEFAULT_REGISTRY = HERE / "tile_registry.json"
DEFAULT_OVERRIDE_DIR = HERE / "art" / "tiles"

ATLAS_COLS = 16
CONTACT_COLS = 10
CONTACT_GAP = 2

TERRAIN_LABELS = {
    "sky": {0: "valley", 1: "woodland", 2: "crop", 3: "plough", 4: "river"},
    "farm": {0: "field", 1: "copse", 2: "crop", 3: "plough", 4: "creek"},
    "forest": {0: "floor", 1: "canopy", 4: "clearing", 5: "river"},
    "strat": {0: "sky"},
}

def clamp(v, lo=0.0, hi=1.0):
    return lo if v < lo else hi if v > hi else v

def mix(a, b, t):
    return (a[0] + (b[0]-a[0])*t, a[1] + (b[1]-a[1])*t, a[2] + (b[2]-a[2])*t)

def mul(a, k):
    return (a[0]*k, a[1]*k, a[2]*k)

def smooth(t):
    t = clamp(t)
    return t*t*(3.0-2.0*t)

def hash2(x, y, seed):
    h = (x * 374761393 + y * 668265263 + seed * 1442695043) & 0xffffffff
    h = ((h ^ (h >> 13)) * 1274126177) & 0xffffffff
    h = h ^ (h >> 16)
    return (h & 0xffffff) / 16777215.0

def pnoise(u, v, px, py, seed):
    iu = math.floor(u); fu = u - iu; iu %= px
    iv = math.floor(v); fv = v - iv; iv %= py
    su = smooth(fu); sv = smooth(fv)
    a = hash2(iu, iv, seed)
    b = hash2((iu+1) % px, iv, seed)
    c = hash2(iu, (iv+1) % py, seed)
    d = hash2((iu+1) % px, (iv+1) % py, seed)
    ab = a + (b-a)*su
    cd = c + (d-c)*su
    return ab + (cd-ab)*sv

def fbm(u, v, px, py, seed, octaves=3, gain=0.5):
    total = 0.0; amp = 1.0; norm = 0.0
    for o in range(octaves):
        f = 1 << o
        total += pnoise(u*f, v*f, px*f, py*f, seed + o*101) * amp
        norm += amp; amp *= gain
    return total / norm

def tnoise(x, y, px, py, seed, octaves=3):
    return fbm((x+0.5)/TS*px, (y+0.5)/TS*py, px, py, seed, octaves)

def n1(coord, freq, seed):
    return pnoise((coord+0.5)/TS*freq, 0.5, freq, 1, seed)

def gridnoise(c, r, px, py, seed, octaves=3):
    return fbm((c+0.5)/COLS*px, (r+0.5)/ROWS*py, px, py, seed, octaves)

def bump(x, y, px, py, seed, octaves=3):
    """Height field with a little top-left lighting (all periodic)."""
    h = tnoise(x, y, px, py, seed, octaves)
    hx = tnoise(x + 1.2, y, px, py, seed, octaves) - tnoise(x - 1.2, y, px, py, seed, octaves)
    hy = tnoise(x, y + 1.2, px, py, seed, octaves) - tnoise(x, y - 1.2, px, py, seed, octaves)
    lit = clamp(0.5 - 2.6 * (hx + hy))
    return h, lit

# ---------- biome art ----------

def base_sky(x, y):
    h, lit = bump(x, y, 3, 3, 11)
    c = mix((48, 96, 43), (94, 143, 61), 0.15 + 0.65*h + 0.18*(lit-0.5))
    return mul(c, 0.94 + 0.10*tnoise(x, y, 8, 8, 19, 2))

def feat_sky(t, x, y, v=0):
    so = v * 131
    if t == 1: # woodland canopy
        h, lit = bump(x, y, 3, 3, 31 + so, 4)
        c = mix((15, 44, 25), (42, 92, 42), h)
        c = mix(c, (95, 150, 70), clamp((h - 0.55) * 1.6))
        c = mix(c, (12, 34, 20), clamp((0.42 - h) * 1.5))
        return mul(c, 0.80 + 0.42*lit * (0.65 + 0.35*h))
    if t == 2: # bright crop field
        wav = tnoise(x, y, 2, 2, 47 + so, 2)
        row = 0.5 + 0.5*math.sin((x + 2.4*wav)/6.5*math.pi*2)
        grain = tnoise(x, y, 6, 6, 43 + so, 2)
        c = mix((105, 149, 63), (167, 195, 92), 0.28 + 0.38*row + 0.34*grain)
        return mul(c, 0.93 + 0.11*tnoise(x, y, 12, 12, 49 + so, 2))
    if t == 3: # ploughed earth field
        wav = tnoise(x, y, 2, 2, 55 + so, 2)
        row = 0.5 + 0.5*math.sin((x + 1.6*wav + 0.8*math.sin(y/6.0))/7.0*math.pi*2)
        soil = tnoise(x, y, 6, 6, 53 + so, 2)
        c = mix((92, 68, 42), (149, 112, 65), 0.22 + 0.46*row + 0.32*soil)
        return mul(c, 0.93 + 0.10*tnoise(x, y, 12, 12, 59 + so, 2))
    if t == 4: # river
        h, lit = bump(x, y, 3, 4, 61 + so, 4)
        c = mix((26, 79, 132), (76, 150, 194), clamp(0.15 + 0.7*h + 0.2*(lit-0.5)))
        glint = tnoise(x, y, 10, 6, 67 + so, 2)
        if glint > 0.70 and h > 0.36:
            c = mix(c, (188, 226, 238), clamp((glint-0.70)*3.4))
        return c
    return base_sky(x, y)

def base_farm(x, y):
    h, lit = bump(x, y, 3, 3, 211)
    wave = 0.5 + 0.5*math.sin((y + 1.8*tnoise(x, y, 2, 2, 219, 2))/7.0*math.pi*2)
    c = mix((178, 142, 64), (222, 186, 95), 0.28 + 0.36*h + 0.18*wave + 0.15*(lit-0.5))
    return mul(c, 0.95 + 0.08*tnoise(x, y, 10, 10, 223, 2))

def feat_farm(t, x, y, v=0):
    so = v * 137
    if t == 1: # copse
        h, lit = bump(x, y, 3, 3, 231 + so, 4)
        c = mix((17, 48, 28), (51, 103, 47), h)
        c = mix(c, (101, 151, 73), clamp((h - 0.58) * 1.5))
        c = mix(c, (14, 39, 24), clamp((0.42 - h) * 1.6))
        return mul(c, 0.82 + 0.39*lit * (0.65 + 0.35*h))
    if t == 2: # green crop rows
        wav = tnoise(x, y, 2, 2, 247 + so, 2)
        row = 0.5 + 0.5*math.sin((y + 1.8*wav)/6.6*math.pi*2)
        grain = tnoise(x, y, 6, 6, 243 + so, 2)
        c = mix((52, 108, 45), (119, 164, 73), 0.22 + 0.42*row + 0.34*grain)
        return mul(c, 0.93 + 0.12*tnoise(x, y, 12, 12, 249 + so, 2))
    if t == 3: # ploughed rows
        wav = tnoise(x, y, 2, 2, 255 + so, 2)
        row = 0.5 + 0.5*math.sin((y + 1.3*wav)/7.0*math.pi*2)
        grain = tnoise(x, y, 6, 6, 253 + so, 2)
        c = mix((86, 61, 38), (148, 109, 64), 0.20 + 0.48*row + 0.32*grain)
        return mul(c, 0.93 + 0.10*tnoise(x, y, 12, 12, 259 + so, 2))
    if t == 4: # creek
        h, lit = bump(x, y, 3, 4, 261 + so, 4)
        c = mix((30, 91, 126), (88, 157, 184), clamp(0.15 + 0.7*h + 0.2*(lit-0.5)))
        glint = tnoise(x, y, 10, 6, 267 + so, 2)
        if glint > 0.71 and h > 0.36:
            c = mix(c, (200, 231, 236), clamp((glint-0.71)*3.3))
        return c
    return base_farm(x, y)

def base_forest(x, y):
    h, lit = bump(x, y, 3, 3, 311)
    c = mix((24, 60, 34), (49, 92, 47), 0.20 + 0.62*h + 0.18*(lit-0.5))
    return mul(c, 0.93 + 0.10*tnoise(x, y, 9, 9, 319, 2))

def feat_forest(t, x, y, v=0):
    so = v * 151
    if t == 1: # canopy
        h, lit = bump(x, y, 3, 3, 331 + so, 4)
        palettes = [
            ((11, 37, 22), (40, 88, 43), (86, 139, 66)),
            ((13, 41, 24), (46, 96, 47), (94, 148, 71)),
            ((10, 34, 21), (36, 82, 41), (78, 131, 61)),
            ((15, 44, 26), (52, 104, 51), (103, 156, 78)),
        ]
        p0, p1, p2 = palettes[v % 4]
        c = mix(p0, p1, h)
        c = mix(c, p2, clamp((h - 0.57) * 1.7))
        c = mix(c, p0, clamp((0.42 - h) * 1.5))
        return mul(c, 0.80 + 0.42*lit * (0.65 + 0.35*h))
    if t == 4: # clearing / bank grass
        h, lit = bump(x, y, 3, 3, 361 + so, 3)
        c = mix((48, 98, 49), (104, 150, 78), 0.15 + 0.70*h + 0.15*(lit-0.5))
        c = mix(c, (163, 181, 96), clamp((tnoise(x, y, 10, 10, 367 + so, 2) - 0.70) * 2.4))
        return mul(c, 0.94 + 0.10*lit)
    if t == 5: # forest river
        h, lit = bump(x, y, 3, 4, 371 + so, 4)
        c = mix((22, 73, 97), (83, 149, 160), clamp(0.15 + 0.7*h + 0.2*(lit-0.5)))
        glint = tnoise(x, y, 10, 6, 377 + so, 2)
        if glint > 0.70 and h > 0.37:
            c = mix(c, (180, 226, 227), clamp((glint-0.70)*3.2))
        return c
    return base_forest(x, y)

def base_strat(x, y):
    h, lit = bump(x, y, 3, 4, 411)
    c = mix((8, 20, 52), (26, 52, 102), 0.15 + 0.68*h + 0.18*(lit-0.5))
    return mul(c, 0.94 + 0.09*tnoise(x, y, 10, 10, 419, 2))

def cloud_strat(x, y, v=0):
    """Return (r, g, b, alpha) for a cloud texel."""
    so = v * 157
    h = 0.65 * tnoise(x, y, 2, 3, 431 + so, 4) + 0.35 * tnoise(x, y, 5, 4, 433 + so, 3)
    hx = tnoise(x + 1.5, y, 2, 3, 431 + so, 4) - tnoise(x - 1.5, y, 2, 3, 431 + so, 4)
    hy = tnoise(x, y + 1.5, 2, 3, 431 + so, 4) - tnoise(x, y - 1.5, 2, 3, 431 + so, 4)
    lit = clamp(0.5 - 2.2 * (hx + hy))
    wisp = tnoise(x, y, 3, 6, 437 + so, 2)
    dens = clamp((h * 0.70 + wisp * 0.30 - 0.20) / 0.58)
    # interior fade variants stay subtle
    c = mix((128, 152, 200), (230, 240, 255), clamp(0.10 + 0.68*h + 0.22*(lit-0.5)))
    c = mix(c, (255, 255, 255), clamp((h - 0.62) * 1.6))
    c = mix(c, (86, 112, 166), clamp((0.40 - h) * 1.4))
    a = clamp(0.36 + 0.64 * smooth(dens))
    return c, a

BIOME = {
    "sky": dict(base=base_sky, feat=feat_sky, edgew={1:8,2:4,3:5,4:4}),
    "farm": dict(base=base_farm, feat=feat_farm, edgew={1:8,2:4,3:4,4:4}),
    "forest": dict(base=base_forest, feat=feat_forest, edgew={1:8,4:6,5:4}),
    "strat": dict(base=base_strat, feat=None, edgew={1:10}),
}

# ---------- map generation ----------

def assign_bands(rows, bands):
    out = [[0]*COLS for _ in range(rows)]
    for c0, c1, segs in bands:
        r = 0
        for h, t in segs:
            for rr in range(r, r+h):
                for c in range(c0, c1):
                    out[rr % rows][c] = t
            r += h
        assert r == rows, (c0, r)
    return out

def wrap_dr(r, center, rows):
    d = r - center
    if d > rows//2: d -= rows
    if d < -rows//2: d += rows
    return d

def ellipses(grid, rows, ells, t, only=None):
    for cc, rr, rx, ry in ells:
        for r in range(rows):
            dr = wrap_dr(r, rr, rows)
            if abs(dr) > ry: continue
            for c in range(COLS):
                dc = c - cc
                if (dc*dc)/(rx*rx) + (dr*dr)/(ry*ry) <= 1.0:
                    if only is None or grid[r][c] in only:
                        grid[r][c] = t

def river_overlay(grid, rows, center_fn, half_fn, t):
    for r in range(rows):
        cen = center_fn(r); hw = half_fn(r)
        for c in range(COLS):
            if abs((c + 0.5) - cen) <= hw:
                grid[r][c] = t

def make_maps():
    maps = {}
    # SKY: valley grass, patchwork fields, copses, river
    bands = [
        (0, 5, [(9, 2), (13, 3), (10, 0), (14, 2), (10, 3), (12, 0)]),
        (5, 12, [(13, 0), (9, 2), (15, 0), (8, 3), (12, 2), (11, 3)]),
        (12, 17, [(10, 3), (12, 2), (9, 0), (15, 3), (10, 0), (12, 2)]),
        (17, 25, [(12, 2), (8, 3), (13, 0), (11, 2), (13, 3), (11, 0)]),
        (25, 30, [(9, 0), (14, 2), (11, 3), (10, 0), (13, 2), (11, 3)]),
    ]
    g = assign_bands(ROWS, bands)
    ellipses(g, ROWS, [(3, 8, 2.1, 4.0), (26, 12, 2.0, 4.2), (9, 31, 2.0, 3.8),
                       (20, 39, 2.3, 4.5), (4, 49, 2.0, 4.0), (25, 57, 2.1, 4.2),
                       (14, 63, 1.8, 3.6)], 1)
    def cen(r): return 14.8 + 5.0*math.sin(2*math.pi*r/ROWS + 0.3) + 1.8*math.sin(6*math.pi*r/ROWS + 0.9)
    def hw(r): return 0.95 + 0.22*math.sin(4*math.pi*r/ROWS + 1.2)
    river_overlay(g, ROWS, cen, hw, 4)
    maps["sky"] = g

    # FARM: golden base, four crop types, copses, winding creek
    bands = [
        (0, 4, [(10, 2), (12, 0), (9, 3), (13, 2), (11, 0), (13, 3)]),
        (4, 11, [(9, 0), (13, 2), (10, 3), (14, 0), (11, 2), (11, 3)]),
        (11, 16, [(13, 3), (8, 0), (12, 2), (9, 3), (14, 0), (12, 2)]),
        (16, 24, [(8, 2), (12, 3), (11, 0), (13, 2), (10, 3), (14, 0)]),
        (24, 30, [(11, 0), (10, 2), (14, 3), (9, 0), (12, 2), (12, 3)]),
    ]
    g = assign_bands(ROWS, bands)
    ellipses(g, ROWS, [(3, 8, 2.0, 3.8), (27, 18, 2.0, 4.0), (9, 36, 2.0, 3.8),
                       (21, 46, 2.2, 4.2), (4, 58, 2.0, 4.0), (26, 62, 1.9, 3.6)], 1)
    def cen2(r): return 15.2 + 5.6*math.sin(2*math.pi*r/ROWS + 1.1) + 1.2*math.sin(6*math.pi*r/ROWS + 0.2)
    def hw2(r): return 0.85 + 0.20*math.sin(4*math.pi*r/ROWS + 0.5)
    river_overlay(g, ROWS, cen2, hw2, 4)
    maps["farm"] = g

    # FOREST: dense canopy, river clearing
    g = [[1]*COLS for _ in range(ROWS)]
    def cen3(r): return 15.0 + 5.2*math.sin(2*math.pi*r/ROWS + 2.0) + 1.7*math.sin(6*math.pi*r/ROWS + 0.1)
    def hw3(r): return 0.90 + 0.20*math.sin(4*math.pi*r/ROWS + 2.2)
    river = [[False]*COLS for _ in range(ROWS)]
    for r in range(ROWS):
        cenr = cen3(r); hwr = hw3(r)
        for c in range(COLS):
            if abs((c+0.5)-cenr) <= hwr: river[r][c] = True
    for r in range(ROWS):
        for c in range(COLS):
            if river[r][c]:
                g[r][c] = 5
            else:
                near = False
                for dr in (-1,0,1):
                    for dc in (-1,0,1):
                        rr = (r+dr) % ROWS; cc = c+dc
                        if 0 <= cc < COLS and river[rr][cc]:
                            near = True
                if near: g[r][c] = 4
    maps["forest"] = g

    # STRAT: sky base + cloud overlay mask
    g = [[0]*COLS for _ in range(ROWS)]
    for r in range(ROWS):
        for c in range(COLS):
            n = gridnoise(c, r, 3, 5, 601, 4)
            n2 = gridnoise(c, r, 7, 10, 607, 3)
            v = 0.78*n + 0.22*n2
            g[r][c] = 1 if v > 0.535 else 0
    maps["strat"] = g
    return maps

# ---------- tile rendering ----------

DIRS = [(-1,0),(0,-1),(1,0),(0,1),(-1,-1),(1,-1),(1,1),(-1,1)]
SIDE_DEFS = ((0,1),(1,2),(2,4),(3,8))
VARIANTS = {("sky", 1): 4, ("sky", 2): 3, ("sky", 3): 3,
            ("farm", 1): 4, ("farm", 2): 3, ("farm", 3): 3,
            ("forest", 1): 6, ("forest", 4): 2,
            ("strat", 1): 5}

def side_info(side, x, y):
    if side == 0: return x + 0.5, y
    if side == 1: return y + 0.5, x
    if side == 2: return TS - 0.5 - x, y
    return TS - 0.5 - y, x

def bank_color(biome, x, y):
    tex = tnoise(x, y, 7, 7, 719, 2)
    if biome == "forest":
        c = mix((61, 73, 43), (111, 120, 67), tex)
    else:
        c = mix((105, 91, 58), (166, 143, 91), tex)
    return c

def hedge_color(x, y):
    tex = tnoise(x, y, 7, 7, 733, 2)
    return mix((29, 58, 30), (76, 108, 49), tex)

def rim_color(x, y):
    tex = tnoise(x, y, 7, 7, 751, 2)
    return mix((8, 31, 20), (31, 66, 35), tex)

def overlay_border(biome, t, nt, d, coord, col, x, y, water_t):
    if t == water_t and nt != water_t:
        bw = 2.7 + (n1(coord, 4, 701) - 0.5)*1.9
        if d < bw:
            if d < 1.35:
                col = mix(col, (198, 232, 236), 0.68)
            else:
                col = mix(col, (93, 168, 202), 0.58 * (1.0 - d/bw) + 0.16)
        return col
    if t != water_t and nt == water_t:
        bw = 3.8 + (n1(coord, 4, 709) - 0.5)*2.4
        if d < bw:
            bank = bank_color(biome, x, y)
            if d < 1.4:
                bank = mix(bank, (48, 45, 32), 0.62)
            col = mix(col, bank, 0.92)
        return col
    if biome in ("sky", "farm") and t != water_t and nt != water_t and t != nt:
        bw = 1.9 + (n1(coord, 5, 727) - 0.5)*1.5
        if d < bw:
            col = mix(col, hedge_color(x, y), 0.92)
        return col
    if biome == "forest" and t == 1 and nt != 1:
        bw = 4.4 + (n1(coord, 4, 743) - 0.5)*2.6
        if d < bw:
            col = mix(col, rim_color(x, y), 0.88)
        return col
    if biome == "forest" and t == 4 and nt == 1:
        bw = 2.4 + (n1(coord, 4, 757) - 0.5)*1.6
        if d < bw:
            col = mix(col, (29, 61, 35), 0.80)
        return col
    return col

def corner_cuts(biome, t, mask, ntypes, col, x, y, water_t):
    corners = (
        ((1<<0)|(1<<1), 1<<4, 0.0, 0.0, 0, 1),
        ((1<<1)|(1<<2), 1<<5, float(TS), 0.0, 1, 2),
        ((1<<2)|(1<<3), 1<<6, float(TS), float(TS), 2, 3),
        ((1<<3)|(1<<0), 1<<7, 0.0, float(TS), 3, 0),
    )
    px = x + 0.5; py = y + 0.5
    cut = 0.0; mat = None
    for sides, diag, cx, cy, s1, s2 in corners:
        if (mask & sides) == sides and (mask & diag):
            # fields keep crisp square corners; only round water/canopy
            if biome in ("sky", "farm") and t != water_t and ntypes[s1] != water_t and ntypes[s2] != water_t:
                continue
            dx = px - cx; dy = py - cy
            dist = math.sqrt(dx*dx + dy*dy)
            rad = TS * 0.34
            cval = smooth((rad - dist) / 2.2)
            if cval > cut:
                cut = cval
                if t == water_t:
                    mat = bank_color(biome, x, y)
                elif ntypes[s1] == water_t and ntypes[s2] == water_t:
                    mat = BIOME[biome]["feat"](water_t, x, y, 0)
                elif biome == "forest":
                    mat = rim_color(x, y) if t == 1 else mix((33, 66, 38), (62, 97, 47), tnoise(x, y, 7, 7, 767, 2))
                else:
                    mat = hedge_color(x, y)
    if cut > 0.0 and mat is not None:
        col = mix(col, mat, cut)
    return col

def make_tile(biome, t, mask, ntypes, water_t, variant=0):
    cfg = BIOME[biome]
    base_fn = cfg["base"]; feat_fn = cfg["feat"]
    buf = bytearray(TS*TS*4)
    card = []
    for side, bit in SIDE_DEFS:
        if mask & bit:
            card.append((side, ntypes[side]))
    for y in range(TS):
        for x in range(TS):
            if t == 0 or feat_fn is None:
                col = base_fn(x, y)
            else:
                ft = feat_fn(t, x, y, 0)
                if variant:
                    center = (TS - 1) / 2.0
                    dx = x - center; dy = y - center
                    rad = math.sqrt(dx*dx + dy*dy)
                    fall = smooth((TS*0.4375 - rad) / (TS*0.15625))
                    if fall > 0.0:
                        ft = mix(ft, feat_fn(t, x, y, variant), fall)
                col = ft
            for side, nt in card:
                d, coord = side_info(side, x, y)
                col = overlay_border(biome, t, nt, d, coord, col, x, y, water_t)
            if biome != "strat":
                col = corner_cuts(biome, t, mask, ntypes, col, x, y, water_t)
            r = int(clamp(col[0], 0, 255) + 0.5)
            g = int(clamp(col[1], 0, 255) + 0.5)
            b = int(clamp(col[2], 0, 255) + 0.5)
            i = (y*TS + x)*4
            buf[i] = r; buf[i+1] = g; buf[i+2] = b; buf[i+3] = 255
    return bytes(buf)

def make_cloud_tile(mask, variant=0):
    buf = bytearray(TS*TS*4)
    card = []
    for side, bit in SIDE_DEFS:
        if mask & bit:
            card.append(side)
    for y in range(TS):
        for x in range(TS):
            c, a = cloud_strat(x, y, 0)
            if variant:
                center = (TS - 1) / 2.0
                dx = x - center; dy = y - center
                rad = math.sqrt(dx*dx + dy*dy)
                fall = smooth((TS*0.4375 - rad) / (TS*0.15625))
                if fall > 0.0:
                    cv, av = cloud_strat(x, y, variant)
                    # outside the common interior variant fades back
                    c = mix(c, cv, fall)
                    a = a + (av - a) * fall * 0.55
            w = 1.0
            for side in card:
                d, coord = side_info(side, x, y)
                ew = 10.0 + (n1(coord, 4, 811 + side) - 0.5)*5.0
                if ew < 2.0: ew = 2.0
                w *= smooth((d - 0.5) / ew)
            a *= w
            r = int(clamp(c[0], 0, 255) + 0.5)
            g = int(clamp(c[1], 0, 255) + 0.5)
            b = int(clamp(c[2], 0, 255) + 0.5)
            al = int(clamp(a, 0, 1) * 255 + 0.5)
            i = (y*TS + x)*4
            buf[i] = r; buf[i+1] = g; buf[i+2] = b; buf[i+3] = al
    return bytes(buf)

# ---------- tile names, scans, and stable registry ----------

def meta_base(biome, t, mask, variant):
    material = TERRAIN_LABELS[biome].get(t, "material%d" % t)
    return {
        "name": f"{biome}_{material}_m{mask:02x}_v{variant}",
        "biome": biome,
        "layer": "ground",
        "material": material,
        "mask": mask,
        "variant": variant,
        "alpha_class": "opaque",
    }


def meta_cloud(mask, variant):
    return {
        "name": f"strat_cloud_m{mask:02x}_v{variant}",
        "biome": "strat",
        "layer": "overlay",
        "material": "cloud",
        "mask": mask,
        "variant": variant,
        "alpha_class": "alpha",
    }


def scan_maps(maps):
    """First pass: collect unique tile keys, first-seen neighbour lists, maps."""
    water_t = {"sky": 4, "farm": 4, "forest": 5, "strat": 0}
    scan = {}
    for biome in BIOMES:
        g = maps[biome]
        base_keys = []
        base_index = {}
        base_nts = {}
        base_grid = [[0]*COLS for _ in range(ROWS)]
        cloud_keys = []
        cloud_index = {}
        cloud_grid = [[-1]*COLS for _ in range(ROWS)]
        for r in range(ROWS):
            for c in range(COLS):
                t = g[r][c]
                if biome == "strat":
                    # base layer is one repeating sky tile
                    base_key = (0, 0, 0)
                    if base_key not in base_index:
                        base_index[base_key] = len(base_keys)
                        base_keys.append(base_key)
                        base_nts[base_key] = [0]*8
                    base_grid[r][c] = base_index[base_key]
                    if t == 1:
                        nt = []
                        for dc, dr in DIRS:
                            cc = c + dc; rr = (r + dr) % ROWS
                            n = 1 if (0 <= cc < COLS and g[rr][cc] == 1) else 0
                            nt.append(n)
                        mask = 0
                        for i, n in enumerate(nt):
                            if n != 1: mask |= 1 << i
                        nv = VARIANTS[("strat", 1)]
                        variant = 0
                        if mask == 0:
                            variant = 1 + (int(hash2(c, r, 933) * 1000) % nv)
                            if variant > nv: variant = nv
                        key = (mask, variant)
                        if key not in cloud_index:
                            cloud_index[key] = len(cloud_keys)
                            cloud_keys.append(key)
                        cloud_grid[r][c] = cloud_index[key]
                    continue
                nt = []
                for dc, dr in DIRS:
                    cc = c + dc; rr = (r + dr) % ROWS
                    n = t if (cc < 0 or cc >= COLS) else g[rr][cc]
                    nt.append(n)
                mask = 0
                for i, n in enumerate(nt):
                    if n != t: mask |= 1 << i
                nv = VARIANTS.get((biome, t), 0)
                variant = 0
                if nv and mask == 0:
                    variant = 1 + (int(hash2(c, r, 900 + len(biome)*17) * 1000) % nv)
                    if variant > nv: variant = nv
                key = (t, mask, variant)
                if key not in base_index:
                    base_index[key] = len(base_keys)
                    base_keys.append(key)
                    base_nts[key] = list(nt)
                base_grid[r][c] = base_index[key]
        scan[biome] = {
            "water_t": water_t[biome],
            "base_keys": base_keys,
            "base_nts": base_nts,
            "base_grid": base_grid,
            "cloud_keys": cloud_keys,
            "cloud_grid": cloud_grid,
        }
    return scan


def collect_rendered_metas(rendered):
    metas = {}
    for biome in BIOMES:
        for layer in ("base", "cloud"):
            for entry in rendered[biome][layer]:
                meta = entry["meta"]
                if meta["name"] in metas:
                    raise ValueError("duplicate tile name %s" % meta["name"])
                metas[meta["name"]] = meta
    return metas


def load_registry(path):
    if not path.exists():
        return {}
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError("cannot read registry %s: %s" % (path, exc))
    if not isinstance(obj, dict):
        raise ValueError("registry %s must be a JSON object name -> id" % path)
    reg = {}
    used = {}
    for name, tid in obj.items():
        if isinstance(name, str) and name.startswith("_"):
            # reserved metadata entry (for example _meta for hero/animation sets)
            continue
        if not isinstance(name, str) or not name:
            raise ValueError("registry %s has invalid tile name" % path)
        if (not isinstance(tid, int) or isinstance(tid, bool) or tid < 0):
            raise ValueError("registry %s: invalid id for %s" % (path, name))
        if tid in used:
            raise ValueError("registry %s: duplicate id %d for %s and %s" %
                             (path, tid, used[tid], name))
        reg[name] = tid
        used[tid] = name
    return reg


def registry_text(reg, sets=None):
    items = sorted(reg.items(), key=lambda kv: (kv[1], kv[0]))
    ordered = {name: tid for name, tid in items}
    if sets:
        ordered["_meta"] = sets
    return json.dumps(ordered, indent=2) + "\n"


def assign_registry(reg, ordered_names):
    out = dict(reg)
    next_id = max(out.values()) + 1 if out else 0
    for name in ordered_names:
        if name not in out:
            out[name] = next_id
            next_id += 1
    return out


# ---------- RGBA PNG overrides ----------

def png_chunk(ctype, body):
    return (struct.pack(">I", len(body)) + ctype + body +
            struct.pack(">I", zlib.crc32(ctype + body) & 0xFFFFFFFF))


def png_encode_rgba(width, height, rgba):
    stride = width * 4
    if len(rgba) != stride * height:
        raise ValueError("RGBA buffer has wrong size")
    raw = bytearray()
    for y in range(height):
        raw.append(0)
        raw.extend(rgba[y * stride:(y + 1) * stride])
    return (b"\x89PNG\r\n\x1a\n" +
            png_chunk(b"IHDR", struct.pack(">IIBBBBB", width, height,
                                           8, 6, 0, 0, 0)) +
            png_chunk(b"IDAT", zlib.compress(bytes(raw), 9)) +
            png_chunk(b"IEND", b""))


def png_read_rgba(path):
    data = path.read_bytes()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("%s: not a PNG" % path)
    pos = 8
    ihdr = None
    idat = []
    while pos + 8 <= len(data):
        length = int.from_bytes(data[pos:pos + 4], "big")
        ctype = data[pos + 4:pos + 8]
        body = data[pos + 8:pos + 8 + length]
        if len(body) != length:
            raise ValueError("%s: truncated PNG chunk" % path)
        pos += 12 + length
        if ctype == b"IHDR":
            ihdr = body
        elif ctype == b"IDAT":
            idat.append(body)
        elif ctype == b"IEND":
            break
    if ihdr is None or len(ihdr) != 13:
        raise ValueError("%s: missing PNG header" % path)
    width, height, depth, color_type, comp, filt, interlace = \
        struct.unpack(">IIBBBBB", ihdr)
    if depth != 8 or color_type != 6 or comp != 0 or filt != 0 or interlace != 0:
        raise ValueError("%s: override must be an 8-bit non-interlaced RGBA PNG" % path)
    if width < 1 or height < 1:
        raise ValueError("%s: invalid PNG dimensions" % path)
    try:
        raw = zlib.decompress(b"".join(idat))
    except zlib.error as exc:
        raise ValueError("%s: corrupt PNG data: %s" % (path, exc))
    bpp = 4
    stride = width * bpp
    if len(raw) != (stride + 1) * height:
        raise ValueError("%s: PNG data size mismatch" % path)
    rows = []
    prev = bytearray(stride)
    off = 0
    for _y in range(height):
        ftype = raw[off]
        off += 1
        row = bytearray(raw[off:off + stride])
        off += stride
        if ftype == 1:
            for i in range(bpp, stride):
                row[i] = (row[i] + row[i - bpp]) & 0xFF
        elif ftype == 2:
            for i in range(stride):
                row[i] = (row[i] + prev[i]) & 0xFF
        elif ftype == 3:
            for i in range(stride):
                left = row[i - bpp] if i >= bpp else 0
                row[i] = (row[i] + ((left + prev[i]) >> 1)) & 0xFF
        elif ftype == 4:
            for i in range(stride):
                a = row[i - bpp] if i >= bpp else 0
                b = prev[i]
                c = prev[i - bpp] if i >= bpp else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                row[i] = (row[i] + pr) & 0xFF
        elif ftype != 0:
            raise ValueError("%s: unsupported PNG filter %d" % (path, ftype))
        rows.append(row)
        prev = row
    return width, height, b"".join(bytes(r) for r in rows)


def validate_override_alpha(path, alpha_class, rgba):
    alphas = rgba[3::4]
    if alpha_class == "opaque":
        if any(a != 255 for a in alphas):
            raise ValueError("%s: ground/opaque override must be fully opaque" % path)
    else:
        if not any(a < 255 for a in alphas) or not any(a > 0 for a in alphas):
            raise ValueError("%s: alpha/overlay override must have both "
                             "transparent/translucent and visible pixels" % path)


def read_overrides_raw(override_dir, tile_size=None):
    if not override_dir.exists():
        return {}
    if not override_dir.is_dir():
        raise ValueError("override path is not a directory: %s" % override_dir)
    overrides = {}
    entries = sorted(override_dir.iterdir(), key=lambda p: p.name)
    for path in entries:
        if not path.is_file() or path.suffix != ".png":
            continue
        width, height, rgba = png_read_rgba(path)
        overrides[path.stem] = (path, (width, height, rgba))
    return overrides


def apply_overrides_entries(entries_by_name, raw_overrides, tile_size):
    for name in sorted(raw_overrides):
        path, image = raw_overrides[name]
        if name not in entries_by_name:
            raise ValueError("%s: unknown tile name %r" % (path, name))
        meta = entries_by_name[name]["meta"]
        width, height, rgba = image
        exp_w = meta.get("width", tile_size)
        exp_h = meta.get("height", tile_size)
        if (width, height) != (exp_w, exp_h):
            raise ValueError("%s: expected %dx%d RGBA, got %dx%d" %
                             (path, exp_w, exp_h, width, height))
        validate_override_alpha(path, meta["alpha_class"], rgba)
        entries_by_name[name]["data"] = rgba


def apply_overrides(rendered, raw_overrides, tile_size=None):
    tile_size = tile_size or TS
    entries_by_name = {}
    for biome in BIOMES:
        for layer in ("base", "cloud"):
            for entry in rendered[biome][layer]:
                entries_by_name[entry["meta"]["name"]] = entry
    apply_overrides_entries(entries_by_name, raw_overrides, tile_size)


# ---------- render and order by registry ----------

def render_scanned(scan):
    rendered = {}
    for biome in BIOMES:
        sc = scan[biome]
        base_entries = []
        base_seen = {}
        base_key_to_idx = []
        for key in sc["base_keys"]:
            meta = meta_base(biome, *key)
            t, mask, variant = key
            data = make_tile(biome, t, mask, sc["base_nts"][key],
                             sc["water_t"], variant)
            idx = base_seen.get(data)
            if idx is None:
                idx = len(base_entries)
                base_seen[data] = idx
                base_entries.append({"meta": meta, "data": data})
            base_key_to_idx.append(idx)

        cloud_entries = []
        cloud_seen = {}
        cloud_key_to_idx = []
        for key in sc["cloud_keys"]:
            mask, variant = key
            meta = meta_cloud(mask, variant)
            data = make_cloud_tile(mask, variant)
            idx = cloud_seen.get(data)
            if idx is None:
                idx = len(cloud_entries)
                cloud_seen[data] = idx
                cloud_entries.append({"meta": meta, "data": data})
            cloud_key_to_idx.append(idx)

        base_grid = [[base_key_to_idx[sc["base_grid"][r][c]]
                      for c in range(COLS)] for r in range(ROWS)]
        cloud_grid = [[0 if sc["cloud_grid"][r][c] < 0
                       else 1 + cloud_key_to_idx[sc["cloud_grid"][r][c]]
                       for c in range(COLS)] for r in range(ROWS)]
        rendered[biome] = {
            "base": base_entries,
            "cloud": cloud_entries,
            "base_grid": base_grid,
            "cloud_grid": cloud_grid,
        }
    return rendered


def order_by_registry(rendered, registry):
    all_tiles = {}
    export_entries = []
    for biome in BIOMES:
        r = rendered[biome]
        sorted_layers = {}
        remaps = {}
        for layer in ("base", "cloud"):
            entries = r[layer]
            sorted_entries = sorted(
                entries, key=lambda e: registry[e["meta"]["name"]])
            new_by_name = {e["meta"]["name"]: i
                           for i, e in enumerate(sorted_entries)}
            remaps[layer] = {
                old_i: new_by_name[e["meta"]["name"]]
                for old_i, e in enumerate(entries)
            }
            sorted_layers[layer] = sorted_entries
            for entry in sorted_entries:
                export_entries.append({
                    "id": registry[entry["meta"]["name"]],
                    "meta": dict(entry["meta"]),
                    "data": entry["data"],
                })
        base_grid = [[remaps["base"][v] for v in row]
                     for row in r["base_grid"]]
        cloud_grid = [[0 if v == 0 else 1 + remaps["cloud"][v - 1]
                       for v in row] for row in r["cloud_grid"]]
        all_tiles[biome] = (
            [e["data"] for e in sorted_layers["base"]],
            base_grid,
            [e["data"] for e in sorted_layers["cloud"]],
            cloud_grid,
        )
    export_entries.sort(key=lambda e: (e["id"], e["meta"]["name"]))
    return all_tiles, export_entries


def build_all():
    maps = make_maps()
    scan = scan_maps(maps)
    rendered = render_scanned(scan)
    all_tiles = {}
    for biome in BIOMES:
        r = rendered[biome]
        all_tiles[biome] = (
            [e["data"] for e in r["base"]],
            r["base_grid"],
            [e["data"] for e in r["cloud"]],
            r["cloud_grid"],
        )
    return all_tiles


# ---------- exports: atlas, TSX, C header, contact sheets ----------

def layout_atlas(export_entries, ts=None):
    """Deterministic atlas layout; supports tiles of any multiple of ts."""
    ts = ts or TS
    if not export_entries:
        raise ValueError("no tiles to export")
    ordered = sorted(export_entries, key=lambda e: (e["id"], e["meta"]["name"]))
    tilecount = max(e["id"] for e in ordered) + 1
    normal = [e for e in ordered if e["meta"].get("width_cells", 1) == 1
              and e["meta"].get("height_cells", 1) == 1]
    big = [e for e in ordered if e not in normal]
    width = ATLAS_COLS * ts
    positions = {}
    for i, entry in enumerate(normal):
        positions[entry["id"]] = ((i % ATLAS_COLS) * ts,
                                  (i // ATLAS_COLS) * ts)
    normal_rows = (len(normal) + ATLAS_COLS - 1) // ATLAS_COLS
    cur_x = 0
    cur_y = normal_rows * ts
    shelf_h = 0
    for entry in big:
        meta = entry["meta"]
        w = meta.get("width_cells", 1) * ts
        h = meta.get("height_cells", 1) * ts
        if cur_x + w > width:
            cur_y += shelf_h
            cur_x = 0
            shelf_h = 0
        positions[entry["id"]] = (cur_x, cur_y)
        cur_x += w
        shelf_h = max(shelf_h, h)
    if big:
        height = cur_y + shelf_h
    else:
        height = max(1, normal_rows) * ts
    rows = height // ts
    return width, height, positions, tilecount, rows


def build_atlas(export_entries, ts=None):
    ts = ts or TS
    width, height, positions, tilecount, rows = layout_atlas(export_entries, ts)
    buf = bytearray(width * height * 4)
    for entry in export_entries:
        meta = entry["meta"]
        tid = entry["id"]
        tx, ty = positions[tid]
        w = meta.get("width", ts)
        h = meta.get("height", ts)
        data = entry["data"]
        if (w, h) != (meta.get("width_cells", 1) * ts,
                      meta.get("height_cells", 1) * ts):
            raise ValueError("tile %s has inconsistent pixel/cell size" %
                             meta["name"])
        if len(data) != w * h * 4:
            raise ValueError("tile %s has wrong pixel size" % meta["name"])
        for y in range(h):
            src = y * w * 4
            dst = ((ty + y) * width + tx) * 4
            buf[dst:dst + w * 4] = data[src:src + w * 4]
    return width, height, bytes(buf), tilecount, rows


def xml_attr(value):
    return (str(value).replace("&", "&amp;").replace('"', "&quot;")
            .replace("<", "&lt;").replace(">", "&gt;"))


def emit_tsx(export_entries, atlas_width, atlas_height, tilecount,
             ts=None, wang_sets=None):
    ts = ts or TS
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        ('<tileset version="1.10" tiledversion="1.10.2" '
         'name="flyover_tiles" tilewidth="{0}" tileheight="{0}" '
         'tilecount="{1}" columns="{2}">').format(ts, tilecount, ATLAS_COLS),
        ' <image source="tileset.png" width="{0}" height="{1}"/>'.format(
            atlas_width, atlas_height),
    ]
    for entry in sorted(export_entries, key=lambda e: (e["id"], e["meta"]["name"])):
        meta = entry["meta"]
        name = xml_attr(meta["name"])
        lines.append(' <tile id="{0}" type="{1}" probability="1">'.format(
            entry["id"], name))
        lines.append('  <properties>')
        lines.append('   <property name="name" value="{0}"/>'.format(name))
        lines.append('   <property name="biome" value="{0}"/>'.format(
            xml_attr(meta["biome"])))
        lines.append('   <property name="layer" value="{0}"/>'.format(
            xml_attr(meta["layer"])))
        lines.append('   <property name="material" value="{0}"/>'.format(
            xml_attr(meta["material"])))
        lines.append('   <property name="mask" type="int" value="{0}"/>'.format(
            meta["mask"]))
        lines.append('   <property name="variant" type="int" value="{0}"/>'.format(
            meta["variant"]))
        lines.append('   <property name="alpha_class" value="{0}"/>'.format(
            xml_attr(meta["alpha_class"])))
        if "family" in meta:
            lines.append('   <property name="family" value="{0}"/>'.format(
                xml_attr(meta["family"])))
        if "recipe" in meta and meta.get("kind") != "material":
            lines.append('   <property name="recipe" value="{0}"/>'.format(
                xml_attr(meta["recipe"])))
        if "kind" in meta:
            lines.append('   <property name="kind" value="{0}"/>'.format(
                xml_attr(meta["kind"])))
        if "width_cells" in meta:
            for pname in ("width", "height", "width_cells", "height_cells"):
                lines.append('   <property name="{0}" type="int" value="{1}"/>'
                             .format(pname, meta[pname]))
        if "wang_pair" in meta:
            for pname in ("wang_pair", "wang_low", "wang_high"):
                lines.append('   <property name="{0}" value="{1}"/>'.format(
                    pname, xml_attr(meta[pname])))
        if "animation" in meta:
            lines.append('   <property name="animation" value="{0}"/>'.format(
                xml_attr(meta["animation"])))
            lines.append('   <property name="frame_index" type="int" value="{0}"/>'
                         .format(meta["frame_index"]))
            lines.append('   <property name="period" type="int" value="{0}"/>'
                         .format(meta["period"]))
        lines.append('  </properties>')
        lines.append(' </tile>')
    if wang_sets:
        id_by_name = {e["meta"]["name"]: e["id"] for e in export_entries}
        for ws in wang_sets:
            lines.append(' <wangset name="{0}" type="corner" tile="-1">'.format(
                xml_attr(ws["name"])))
            lines.append('  <wangcolor name="{0}" color="{1}" tile="-1" '
                         'probability="1"/>'.format(
                             xml_attr(ws["low"]), xml_attr(ws["low_color"])))
            lines.append('  <wangcolor name="{0}" color="{1}" tile="-1" '
                         'probability="1"/>'.format(
                             xml_attr(ws["high"]), xml_attr(ws["high_color"])))
            for wt in ws["tiles"]:
                lines.append('  <wangtile tileid="{0}" wangid="{1}"/>'.format(
                    id_by_name[wt["tile"]], wt["wangid"]))
            lines.append(' </wangset>')
    lines.append('</tileset>')
    lines.append('')
    return "\n".join(lines)


def emit_tiles_h(export_entries, tilecount, tile_size=None, sets=None):
    ts = tile_size or TS
    by_id = {e["id"]: e for e in export_entries}
    lines = [
        "/* GENERATED by games/flyover/gen_bg_tiles.py. Do not edit. */",
        "#ifndef FLYOVER_TILES_H",
        "#define FLYOVER_TILES_H",
        "",
        "#define TILE_SIZE %d" % ts,
        "#define TILE_COUNT %d" % tilecount,
        "",
    ]
    for entry in sorted(export_entries, key=lambda e: (e["id"], e["meta"]["name"])):
        macro = "TILE_" + entry["meta"]["name"].upper()
        lines.append("#define %s %d" % (macro, entry["id"]))
    lines.extend(["", "static const char *const tile_names[TILE_COUNT] = {"])
    for tid in range(tilecount):
        entry = by_id.get(tid)
        if entry is None:
            lines.append("    0,")
        else:
            lines.append('    "%s",' % entry["meta"]["name"])
    lines.extend([
        "};",
        "",
    ])
    if sets:
        for anim in sets.get("animated_tiles", []):
            base = "TILE_" + anim["name"].upper()
            lines.append("#define %s_FRAMES %d" % (base, len(anim["frames"])))
            lines.append("#define %s_PERIOD %d" % (base, anim["period"]))
            frames = ", ".join(str(fid) for fid in anim.get("frame_ids", []))
            if frames:
                lines.append("static const unsigned short %s_frame_ids[%d] = {%s};" %
                             (anim["name"], len(anim["frames"]), frames))
        for hero in sets.get("hero_tiles", []):
            base = "TILE_" + hero["name"].upper()
            lines.append("#define %s_WIDTH %d" % (base, hero["width"]))
            lines.append("#define %s_HEIGHT %d" % (base, hero["height"]))
        lines.append("")
    lines.extend([
        "#endif /* FLYOVER_TILES_H */",
        "",
    ])
    return "\n".join(lines)


def make_contact_sheet(entries, ts=None):
    ts = ts or TS
    cols = CONTACT_COLS
    gap = CONTACT_GAP
    rows = (len(entries) + cols - 1) // cols
    width = cols * ts + (cols + 1) * gap
    height = rows * ts + (rows + 1) * gap
    buf = bytearray(bytes((22, 23, 27, 255)) * (width * height))
    for idx, entry in enumerate(entries):
        ox = gap + (idx % cols) * (ts + gap)
        oy = gap + (idx // cols) * (ts + gap)
        data = entry["data"]
        for y in range(ts):
            for x in range(ts):
                si = (y * ts + x) * 4
                r, g, b, a = data[si:si + 4]
                bg = (44, 46, 53) if ((x // 8 + y // 8) & 1) else (34, 36, 42)
                if a == 255:
                    rr, gg, bb = r, g, b
                elif a == 0:
                    rr, gg, bb = bg
                else:
                    rr = (r * a + bg[0] * (255 - a) + 127) // 255
                    gg = (g * a + bg[1] * (255 - a) + 127) // 255
                    bb = (b * a + bg[2] * (255 - a) + 127) // 255
                di = ((oy + y) * width + (ox + x)) * 4
                buf[di] = rr; buf[di + 1] = gg; buf[di + 2] = bb; buf[di + 3] = 255
    return width, height, bytes(buf)


def generate_outputs(out_dir, registry_path, override_dir, tile_size, registry,
                     include_jungle=True, spec_path=None):
    raw_overrides = read_overrides_raw(override_dir)
    maps = make_maps()
    scan = scan_maps(maps)
    rendered = render_scanned(scan)

    jungle_result = None
    if include_jungle:
        jungle_result = jungle_tiles.generate_jungle(tile_size, spec_path)

    entries_by_name = {}
    for biome in BIOMES:
        for layer in ("base", "cloud"):
            for entry in rendered[biome][layer]:
                entries_by_name[entry["meta"]["name"]] = entry
    if jungle_result is not None:
        for entry in jungle_result["entries"]:
            name = entry["name"]
            if name in entries_by_name:
                raise ValueError("duplicate tile name %s" % name)
            entries_by_name[name] = entry
    apply_overrides_entries(entries_by_name, raw_overrides, tile_size)

    ordered_names = []
    for biome in BIOMES:
        for layer in ("base", "cloud"):
            for entry in rendered[biome][layer]:
                ordered_names.append(entry["meta"]["name"])
    if jungle_result is not None:
        ordered_names.extend(e["name"] for e in jungle_result["entries"])
    if len(set(ordered_names)) != len(ordered_names):
        raise ValueError("duplicate tile names in generated tileset")
    new_registry = assign_registry(registry, ordered_names)
    all_tiles, legacy_export = order_by_registry(rendered, new_registry)
    export_entries = list(legacy_export)
    if jungle_result is not None:
        for entry in jungle_result["entries"]:
            export_entries.append({
                "id": new_registry[entry["name"]],
                "meta": dict(entry["meta"]),
                "data": entry["data"],
            })
        export_entries.sort(key=lambda e: (e["id"], e["meta"]["name"]))

    hashes = {}
    for entry in export_entries:
        h = hash(entry["data"])
        if h in hashes:
            # hash() is only a quick guard; compare bytes before failing
            if hashes[h] == entry["data"]:
                raise ValueError("duplicate tile pixels for %s" %
                                 entry["meta"]["name"])
        hashes[h] = entry["data"]

    for biome in BIOMES:
        print(biome, "tiles", len(all_tiles[biome][0]),
              "overlay", len(all_tiles[biome][2]), file=sys.stderr)
    if jungle_result is not None:
        print("jungle tiles", len(jungle_result["entries"]), file=sys.stderr)

    atlas_w, atlas_h, atlas_rgba, tilecount, _atlas_rows = \
        build_atlas(export_entries, tile_size)
    sets_data = None
    if jungle_result is not None:
        sets_data = {
            "hero_tiles": [
                {"name": h["name"], "id": new_registry[h["name"]],
                 "width": h["width"], "height": h["height"],
                 "width_cells": h["width_cells"], "height_cells": h["height_cells"]}
                for h in jungle_result["sets"]["hero_tiles"]],
            "animated_tiles": [
                {"name": a["name"], "frames": list(a["frames"]),
                 "period": a["period"],
                 "frame_ids": [new_registry[f] for f in a["frames"]]}
                for a in jungle_result["sets"]["animated_tiles"]],
        }
    wang_sets = jungle_result["wang_sets"] if jungle_result is not None else None
    outputs = {
        out_dir / "bg_tiles_assets.h": emit_header(all_tiles).encode("utf-8"),
        registry_path: registry_text(new_registry, sets_data).encode("utf-8"),
        out_dir / "tileset.png": png_encode_rgba(atlas_w, atlas_h, atlas_rgba),
        out_dir / "tileset.tsx": emit_tsx(
            export_entries, atlas_w, atlas_h, tilecount,
            tile_size, wang_sets).encode("utf-8"),
        out_dir / "tiles.h": emit_tiles_h(
            export_entries, tilecount, tile_size, sets_data).encode("utf-8"),
    }
    for biome in BIOMES:
        entries = [e for e in export_entries if e["meta"]["biome"] == biome]
        width, height, rgba = make_contact_sheet(entries, tile_size)
        outputs[out_dir / ("contact_sheet_%s.png" % biome)] = \
            png_encode_rgba(width, height, rgba)
    if jungle_result is not None:
        for fname, (width, height, rgba) in \
                jungle_tiles.build_contact_sheets(tile_size, jungle_result).items():
            outputs[out_dir / fname] = png_encode_rgba(width, height, rgba)
    return outputs, new_registry, export_entries


# ---------- C header ----------

def word_lines(raw: bytes, per_line: int = 8) -> list[str]:
    assert len(raw) == TS * TS * 4
    words = []
    for i in range(0, len(raw), 4):
        r, g, b, a = raw[i:i + 4]
        # value 0xAABBGGRR stored little-endian gives memory bytes R,G,B,A
        words.append((a << 24) | (b << 16) | (g << 8) | r)
    lines = []
    for i in range(0, len(words), per_line):
        chunk = words[i:i + per_line]
        lines.append("    " + ", ".join(f"0x{w:08X}u" for w in chunk) + ",")
    return lines


def byte_lines(data, per_line: int = 30) -> list[str]:
    lines = []
    for i in range(0, len(data), per_line):
        chunk = data[i:i + per_line]
        lines.append("    " + ", ".join(f"{v:3d}" for v in chunk) + ",")
    return lines


def emit_header(all_tiles) -> str:
    lines = [
        "/* GENERATED by games/flyover/gen_bg_tiles.py. Do not edit. */",
        "#ifndef FLYOVER_BG_TILES_ASSETS_H",
        "#define FLYOVER_BG_TILES_ASSETS_H",
        "",
        f"#define BG_TILE_TS {TS}",
        f"#define BG_TILE_COLS {COLS}",
        f"#define BG_TILE_ROWS {ROWS}",
        f"#define BG_TILE_BIOME_COUNT {len(BIOMES)}",
        "#define BG_TILE_PIXELS (BG_TILE_TS * BG_TILE_TS)",
        "",
        "/* Each unsigned int is 0xAABBGGRR; little-endian memory order is",
        " * R,G,B,A as SPRITE_RGBA expects. */",
        "",
    ]
    for biome in BIOMES:
        tiles, grid, otiles, ogrid = all_tiles[biome]
        assert len(tiles) <= 255 and len(otiles) <= 255
        for tid, raw in enumerate(tiles):
            lines.append(
                f"static const unsigned int bg_tile_{biome}_{tid}[BG_TILE_PIXELS] = {{"
            )
            lines.extend(word_lines(raw))
            lines.append("};")
            lines.append("")
        lines.append(
            f"static const unsigned int *const bg_tiles_{biome}[] = {{"
        )
        for tid in range(len(tiles)):
            lines.append(f"    bg_tile_{biome}_{tid},")
        lines.append("};")
        lines.append("")
        lines.append(
            f"static const unsigned char bg_map_{biome}[BG_TILE_ROWS * BG_TILE_COLS] = {{"
        )
        flat = [grid[r][c] for r in range(ROWS) for c in range(COLS)]
        lines.extend(byte_lines(flat))
        lines.append("};")
        lines.append("")
        if otiles:
            for tid, raw in enumerate(otiles):
                lines.append(
                    f"static const unsigned int bg_cloud_{biome}_{tid}[BG_TILE_PIXELS] = {{"
                )
                lines.extend(word_lines(raw))
                lines.append("};")
                lines.append("")
            lines.append(
                f"static const unsigned int *const bg_cloud_tiles_{biome}[] = {{"
            )
            for tid in range(len(otiles)):
                lines.append(f"    bg_cloud_{biome}_{tid},")
            lines.append("};")
            lines.append("")
            lines.append(
                f"static const unsigned char bg_cloud_map_{biome}[BG_TILE_ROWS * BG_TILE_COLS] = {{"
            )
            oflat = [ogrid[r][c] for r in range(ROWS) for c in range(COLS)]
            lines.extend(byte_lines(oflat))
            lines.append("};")
            lines.append("")
    lines.append("#define BG_TILE_NONE ((const unsigned int *const *)0)")
    lines.append("")
    lines.append("static const unsigned int *const *const bg_tile_tables[BG_TILE_BIOME_COUNT] = {")
    for biome in BIOMES:
        lines.append(f"    bg_tiles_{biome},")
    lines.append("};")
    lines.append("")
    lines.append("static const unsigned char *const bg_tile_maps[BG_TILE_BIOME_COUNT] = {")
    for biome in BIOMES:
        lines.append(f"    bg_map_{biome},")
    lines.append("};")
    lines.append("")
    lines.append("static const unsigned int *const *const bg_cloud_tables[BG_TILE_BIOME_COUNT] = {")
    for biome in BIOMES:
        if all_tiles[biome][2]:
            lines.append(f"    bg_cloud_tiles_{biome},")
        else:
            lines.append("    BG_TILE_NONE,")
    lines.append("};")
    lines.append("")
    lines.append("static const unsigned char *const bg_cloud_maps[BG_TILE_BIOME_COUNT] = {")
    for biome in BIOMES:
        if all_tiles[biome][2]:
            lines.append(f"    bg_cloud_map_{biome},")
        else:
            lines.append("    0,")
    lines.append("};")
    lines.append("")
    lines.append("#define BG_TILE_HEADER_READY 1")
    lines.append("")
    lines.append("#endif /* FLYOVER_BG_TILES_ASSETS_H */")
    lines.append("")
    return "\n".join(lines)


def display_path(path):
    try:
        return str(path.resolve().relative_to(HERE.parent.parent))
    except ValueError:
        return str(path)


def main(argv) -> int:
    global TS
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--check", action="store_true",
                    help="verify all generated outputs are up to date")
    ap.add_argument("--tile-size", type=int, default=TS,
                    help="tile edge in pixels (default: %(default)s)")
    ap.add_argument("--out-dir", default=str(HERE),
                    help="output directory for generated files")
    ap.add_argument("--registry", default=None,
                    help="tile name registry (default: <out-dir>/tile_registry.json)")
    ap.add_argument("--override-dir", default=str(DEFAULT_OVERRIDE_DIR),
                    help="override directory (default: games/flyover/art/tiles)")
    args = ap.parse_args(argv[1:])

    if args.tile_size < 1:
        print("gen_bg_tiles.py: error: --tile-size must be positive", file=sys.stderr)
        return 2
    TS = args.tile_size

    out_dir = Path(args.out_dir).resolve()
    registry_path = (Path(args.registry).resolve() if args.registry
                     else out_dir / "tile_registry.json")
    override_dir = Path(args.override_dir).resolve()
    try:
        registry = load_registry(registry_path)
        outputs, _new_registry, _entries = generate_outputs(
            out_dir, registry_path, override_dir, args.tile_size, registry)
    except (ValueError, OSError, RuntimeError) as exc:
        print("gen_bg_tiles.py: error: %s" % exc, file=sys.stderr)
        return 2

    paths = sorted(outputs.keys(), key=lambda p: str(p))
    if args.check:
        stale = []
        for path in paths:
            if not path.exists() or path.read_bytes() != outputs[path]:
                stale.append(path)
        if stale:
            for path in stale:
                print("stale %s: rerun gen_bg_tiles.py" % display_path(path),
                      file=sys.stderr)
            return 1
        for path in paths:
            print("ok %s" % display_path(path))
        return 0

    for path in paths:
        path.parent.mkdir(parents=True, exist_ok=True)
        data = outputs[path]
        if not path.exists() or path.read_bytes() != data:
            path.write_bytes(data)
            print("wrote %s (%d bytes)" % (display_path(path), len(data)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
