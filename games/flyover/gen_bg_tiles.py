#!/usr/bin/env python3
"""gen_bg_tiles.py - generate FLYOVER's 32-bit RGBA tile backgrounds.

Writes games/flyover/bg_tiles_assets.h: four biomes of 32x32 RGBA tiles,
30x68 tile maps (960x2160 px, vertically looping), plus transparent cloud
overlay tiles for the stratosphere.  The game draws the visible 30x18
tiles through SPRITE_RGBA_BATCH (GFX_CMD_SPRITE_RGBA_BATCH), using the
batch layout from gfx.h: 16 bytes per instance, little-endian pixel words
0xAABBGGRR so memory order is R,G,B,A.

Everything is procedural and deterministic (integer hashes, no randomness,
no timestamps, no external inputs).  Run from anywhere:

    python3 games/flyover/gen_bg_tiles.py
    python3 games/flyover/gen_bg_tiles.py --check
"""
import math, sys
from pathlib import Path

TS = 32
COLS = 30
ROWS = 68
BIOMES = ("sky", "farm", "forest", "strat")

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
                    dx = x - 15.5; dy = y - 15.5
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
                dx = x - 15.5; dy = y - 15.5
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

def build_all():
    maps = make_maps()
    water_t = {"sky": 4, "farm": 4, "forest": 5, "strat": 0}
    all_tiles = {}
    for biome in BIOMES:
        g = maps[biome]
        tiles = []
        tile_id = {}
        out = [[0]*COLS for _ in range(ROWS)]
        overlay_tiles = []
        overlay_id = {}
        overlay_out = [[0]*COLS for _ in range(ROWS)]
        for r in range(ROWS):
            for c in range(COLS):
                t = g[r][c]
                if biome == "strat":
                    # base layer is one repeating sky tile
                    if not tiles:
                        tiles.append(make_tile("strat", 0, 0, [0]*8, 0, 0))
                    out[r][c] = 0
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
                        if key not in overlay_id:
                            data = make_cloud_tile(mask, variant)
                            if data not in overlay_tiles:
                                overlay_tiles.append(data)
                            overlay_id[key] = 1 + overlay_tiles.index(data)
                        overlay_out[r][c] = overlay_id[key]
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
                # canonicalize mask bits that cannot affect this tile
                key = (t, mask, variant)
                if key not in tile_id:
                    data = make_tile(biome, t, mask, nt, water_t[biome], variant)
                    if data not in tiles:
                        tiles.append(data)
                    tile_id[key] = tiles.index(data)
                out[r][c] = tile_id[key]
        all_tiles[biome] = (tiles, out, overlay_tiles, overlay_out)
        print(biome, "tiles", len(tiles), "overlay", len(overlay_tiles), file=sys.stderr)
    return all_tiles

# ---------- C header ----------

HERE = Path(__file__).resolve().parent
OUT = HERE / "bg_tiles_assets.h"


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


def main(argv) -> int:
    text = emit_header(build_all())
    if "--check" in argv[1:]:
        if not OUT.exists() or OUT.read_text(encoding="utf-8") != text:
            print(f"stale {OUT.relative_to(HERE.parent.parent)}: rerun gen_bg_tiles.py", file=sys.stderr)
            return 1
        print(f"ok {OUT.relative_to(HERE.parent.parent)}")
        return 0
    OUT.write_text(text, encoding="utf-8")
    print(f"wrote {OUT.relative_to(HERE.parent.parent)} ({OUT.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
