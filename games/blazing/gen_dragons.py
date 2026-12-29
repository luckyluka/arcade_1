#!/usr/bin/env python3
"""Generate dragon-themed RGBA sprite arrays for games/blazing/dragons.h.

Stdlib only. Deterministic. Dark red / brown / gold dragon palette matching
the blazing reference aesthetic (player = bright dragon, enemies = dark
wrought-iron dragons, fire = orange/yellow). Each sprite is a small RGBA
byte array (w*h*4 bytes) with a matching _W/_H define.
"""
import math, struct, zlib
from pathlib import Path

OUT = Path(__file__).resolve().parent / "dragons.h"

# Dragon palette (warm): scales, belly, wing membrane, fire, gold
SCALE_DARK = (40, 12, 8, 255)    # dark scaled hide
SCALE_MID  = (110, 30, 16, 255)  # mid red
SCALE_LT   = (180, 60, 24, 255)  # light red scale
SCALE_HI   = (220, 110, 60, 255) # highlight scale
BELLY      = (240, 190, 100, 255)# golden belly
WING       = (60, 20, 20, 255)   # leathery wing
WING_LT    = (120, 60, 50, 255)  # wing highlight
FIRE       = (255, 140, 20, 255) # fire orange
FIRE_CORE  = (255, 230, 80, 255) # fire core
EYE        = (255, 200, 40, 255) # dragon eye
OUTLINE    = (15, 5, 5, 255)     # dark outline
SHADOW     = (0, 0, 0, 100)      # drop shadow

def clamp(v, lo=0, hi=255):
    return lo if v < lo else hi if v > hi else v

def blend(dst, src, sa):
    """alpha-over src onto dst (both RGBA tuples), return RGBA."""
    da = dst[3] / 255.0
    oa = sa / 255.0 + da * (1.0 - sa / 255.0)
    if oa <= 0:
        return dst
    r = int((src[0] * (sa/255.0) + dst[0] * da * (1.0 - sa/255.0)) / oa)
    g = int((src[1] * (sa/255.0) + dst[1] * da * (1.0 - sa/255.0)) / oa)
    b = int((src[2] * (sa/255.0) + dst[2] * da * (1.0 - sa/255.0)) / oa)
    return (r, g, b, int(oa * 255))

class C:
    def __init__(self, w, h):
        self.w = w; self.h = h
        self.p = [(0, 0, 0, 0)] * (w * h)
    def set(self, x, y, c):
        x = int(x); y = int(y)
        if 0 <= x < self.w and 0 <= y < self.h:
            i = y * self.w + x
            self.p[i] = blend(self.p[i], c, c[3])
    def get(self, x, y):
        if 0 <= x < self.w and 0 <= y < self.h:
            return self.p[y * self.w + x]
        return (0, 0, 0, 0)
    def bytes(self):
        b = bytearray()
        for c in self.p:
            b += bytes(c)
        return bytes(b)

def fill_poly(c, pts, color):
    n = len(pts)
    if n < 3:
        return
    edges = []
    for i in range(n):
        x1, y1 = pts[i]; x2, y2 = pts[(i+1) % n]
        if y1 == y2:
            continue
        if y1 > y2:
            x1, y1, x2, y2 = x2, y2, x1, y1
        edges.append((float(y1), float(y2), float(x1), float(x2)))
    if not edges:
        return
    ymin = min(e[0] for e in edges); ymax = max(e[1] for e in edges)
    y0 = max(0, math.ceil(ymin)); y1 = min(c.h, math.ceil(ymax))
    for y in range(y0, y1):
        xs = []
        for (ya, yb, xa, xb) in edges:
            if ya <= y < yb:
                t = (y - ya) / (yb - ya)
                xs.append(xa + (xb - xa) * t)
        xs.sort()
        for k in range(0, len(xs) - 1, 2):
            x0 = max(0, math.ceil(xs[k] - 1e-6))
            x1 = min(c.w - 1, math.floor(xs[k + 1] + 1e-6))
            for x in range(x0, x1 + 1):
                c.set(x, y, color)

def oval(c, cx, cy, rx, ry, color):
    pts = []
    for i in range(40):
        ang = 2 * math.pi * i / 40
        pts.append((cx + rx * math.cos(ang), cy + ry * math.sin(ang)))
    fill_poly(c, pts, color)

def rect(c, x, y, w, h, color):
    fill_poly(c, [(x, y), (x + w, y), (x + w, y + h), (x, y + h)], color)

def finish_outline(c, outline=OUTLINE):
    """1px dark outline around the opaque silhouette + light rim top/left."""
    w, h = c.w, c.h
    mask = [[False] * w for _ in range(h)]
    for y in range(h):
        for x in range(w):
            if c.get(x, y)[3] > 0:
                mask[y][x] = True
    min_x, min_y = w, h; max_x, max_y = -1, -1
    for y in range(h):
        for x in range(w):
            if mask[y][x]:
                min_x = min(min_x, x); max_x = max(max_x, x)
                min_y = min(min_y, y); max_y = max(max_y, y)
    if max_x < 0:
        return
    for y in range(h):
        for x in range(w):
            if not mask[y][x]:
                continue
            edge = False
            for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                ny, nx = y + dy, x + dx
                if not (0 <= nx < w and 0 <= ny < h) or not mask[ny][nx]:
                    edge = True; break
            if not edge:
                continue
                if y == min_y or x == min_x:
                    c.set(x, y, (200, 140, 80, 255))  # light rim top/left (gold)
                else:
                    c.set(x, y, outline)
    return c

def shadow_of(c):
    w, h = c.w, c.h
    out = C(w, h)
    for y in range(h):
        for x in range(w):
            if c.get(x, y)[3] > 0:
                out.set(x, y, SHADOW)
    return out

def rotate_pt(x, y, cx, cy, deg):
    rad = math.radians(deg)
    co, si = math.cos(rad), math.sin(rad)
    return (co * (x - cx) - si * (y - cy) + cx,
            si * (x - cx) + co * (y - cy) + cy)

def rotated(pts, cx, cy, deg):
    return [rotate_pt(x, y, cx, cy, deg) for (x, y) in pts]

def center(pts, cx, cy):
    xs = [p[0] for p in pts]; ys = [p[1] for p in pts]
    bx = (min(xs) + max(xs)) / 2.0; by = (min(ys) + max(ys)) / 2.0
    return [(x - bx + cx, y - by + cy) for (x, y) in pts]

def dragon_body(c, cx, cy, w, h, ramp, mirror=True):
    """Top-down dragon: long body, head up (nose toward top), wings back."""
    # body: tapered oval, head toward top
    oval(c, cx, cy, w * 0.34, h * 0.42, ramp[1])
    # head
    oval(c, cx, cy - h * 0.30, w * 0.30, h * 0.18, ramp[2])
    # belly (lighter, underside)
    oval(c, cx, cy + h * 0.06, w * 0.26, h * 0.26, BELLY)
    # wings swept back (toward bottom)
    ww = w * 1.05; wh = h * 0.24
    wing = rect_pts(cx - w * 0.30, cy - h * 0.04, ww, wh)
    fill_poly(c, wing, WING)
    # neck highlight
    oval(c, cx, cy - h * 0.16, w * 0.14, h * 0.10, ramp[3])
    # eye near head top
    c.set(cx, cy - h * 0.38, EYE)
    if mirror:
        mirror_right(c, cx)
    return finish_outline(c)

def rect_pts(x, y, w, h):
    return [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]

def mirror_right(c, cx):
    w, h = c.w, c.h
    start = int(math.ceil(cx))
    for y in range(h):
        base_offset = y * w
        for x in range(start, w):
            sx = w - 1 - x
            ci = base_offset + x
            si = base_offset + sx
            c.p[ci] = c.p[si]

def make_fireball(w, h, frame):
    c = C(w, h)
    cx, cy = w / 2.0, h / 2.0
    r = (w / 2.0) * (0.45 + 0.35 * (frame % 2))
    oval(c, cx, cy, r, r, FIRE)
    oval(c, cx, cy, r * 0.4, r * 0.4, FIRE_CORE)
    return finish_outline(c, outline=(90, 40, 10, 255))

def make_explosion(w, h, frame):
    c = C(w, h)
    cx, cy = w / 2.0, h / 2.0
    r = (w / 2.0) * (0.30 + 0.16 * frame)
    oval(c, cx, cy, r, r, FIRE)
    oval(c, cx, cy, r * 0.5, r * 0.5, FIRE_CORE)
    oval(c, cx, cy, r * 0.25, r * 0.25, BELLY)
    return finish_outline(c, outline=(90, 40, 10, 255))

def make_pickup(w, h, kind):
    c = C(w, h)
    cx, cy = w / 2.0, h / 2.0
    r = w * 0.40
    if kind == "power":   col = (200, 220, 60, 255)   # gold coin
    elif kind == "shield": col = (100, 200, 255, 255) # silver orb
    elif kind == "bomb":   col = (220, 60, 40, 255)   # red orb
    elif kind == "egg":    col = (240, 200, 100, 255) # dragon egg
    else: col = BELLY
    oval(c, cx, cy, r, r, col)
    oval(c, cx, cy, r * 0.45, r * 0.45, (255, 255, 255, 200))
    return finish_outline(c, outline=OUTLINE)

def make_hit(w, h, frame):
    c = C(w, h)
    cx, cy = w / 2.0, h / 2.0
    r = (w / 2.0) * (0.40 + 0.25 * frame)
    oval(c, cx, cy, r, r, (255, 120, 40, 230 - frame * 30))
    oval(c, cx, cy, r * 0.4, r * 0.4, (255, 240, 160, 220))
    return finish_outline(c, outline=OUTLINE)

# ---- build all sprites ----
sprites = []

# Player dragon: 48x60
c = C(48, 60)
dragon_body(c, 24, 30, 40, 52, [SCALE_DARK, SCALE_MID, SCALE_LT, SCALE_HI])
sprites.append(("spr_player", c, shadow_of(c)))

# Enemy dragon (dark iron): 40x46
c = C(40, 46)
dragon_body(c, 20, 24, 34, 40, [(20, 6, 6, 255), (60, 20, 20, 255), (100, 40, 30, 255), (150, 70, 50, 255)])
sprites.append(("spr_enemy", c, shadow_of(c)))

# Boss dragon: 96x88
c = C(96, 88)
dragon_body(c, 48, 46, 80, 78, [SCALE_DARK, SCALE_MID, SCALE_LT, SCALE_HI])
sprites.append(("spr_boss", c, shadow_of(c)))

# Fireball bullet: 6x18, 1 frame
c = make_fireball(6, 18, 0)
sprites.append(("spr_fireball", c, None))

# Explosion small: 32x32, frame 0
c = make_explosion(32, 32, 0)
sprites.append(("spr_expl_s", c, None))

# Explosion large: 64x64
c = make_explosion(64, 64, 3)
sprites.append(("spr_expl_l", c, None))

# Pickups: power, shield, bomb, egg 24x24
for kind in ("power", "shield", "bomb", "egg"):
    c = make_pickup(24, 24, kind)
    sprites.append(("spr_pickup_" + kind, c, None))

# Hit spark: 16x16
c = make_hit(16, 16, 1)
sprites.append(("spr_hit", c, None))

# ---- emit C header ----
lines = []
lines.append("// dragons.h — generated dragon sprites for blazing (do not edit)")
lines.append("#ifndef DRAGONS_H")
lines.append("#define DRAGONS_H")
lines.append("")
lines.append("#include <stddef.h>")
lines.append("")

for name, c, sh in sprites:
    macro = name.upper()
    data = c.bytes()
    lines.append("#define %s_W %d" % (macro, c.w))
    lines.append("#define %s_H %d" % (macro, c.h))
    lines.append("static const unsigned char %s_rgba[%d] = {" % (name, len(data)))
    for i in range(0, len(data), 12):
        chunk = data[i:i + 12]
        lines.append("    " + ", ".join("0x%02x" % b for b in chunk) + ",")
    lines.append("};")
    lines.append("")
    if sh is not None:
        sdata = sh.bytes()
        smacro = name.upper() + "_SHADOW"
        sname = name + "_shadow"
        lines.append("#define %s_W %d" % (smacro, sh.w))
        lines.append("#define %s_H %d" % (smacro, sh.h))
        lines.append("static const unsigned char %s_rgba[%d] = {" % (sname, len(sdata)))
        for i in range(0, len(sdata), 12):
            chunk = sdata[i:i + 12]
            lines.append("    " + ", ".join("0x%02x" % b for b in chunk) + ",")
        lines.append("};")
        lines.append("")

lines.append("#endif")
OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
print("wrote", OUT, "with", len(sprites), "sprites")
