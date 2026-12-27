#!/usr/bin/env python3
"""FLYOVER stage 1 procedural sprite generator (card A1).

Stdlib only. Deterministic: no wall-clock, no unseeded randomness, sorted
iteration. Reads games/flyover/sprites.yaml and renders the full stage-1
roster at the final gameplay scale (W = 48 px player width) with exact
mirror symmetry for aircraft, per-material 3-4 tone ramps, a fixed top-left
light model, 1 px dark outline + 1 px light rim, and per-aircraft shadows.

Outputs:
  build/sprites/<name>_<frame>.png        per-frame PNGs (intermediate)
  games/flyover/spriteset.png              atlas
  games/flyover/sprites.h                  ids, sizes, frames, periods, angles, boss parts
  games/flyover/sprite_registry.json       stable ids (append only)
  contact_sheet_sprites_air/ground/boss/projectiles/fx_pickups (1x and 3x)
  anim/<name>.png                          one row per animated sprite
  screen_mock_stage1_sprites.png           960x540 mock on jungle ground
"""
import json
import math
import os
import re
import struct
import sys
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
BUILD = ROOT / "build" / "sprites"
ART = HERE / "art"
DESIGN = HERE / "sprites.yaml"
ATLAS = HERE / "spriteset.png"
HDR = HERE / "sprites.h"
REG = HERE / "sprite_registry.json"
ANIM = HERE / "anim"
MOCK = HERE / "screen_mock_stage1_sprites.png"
BOSS_JSON = HERE / "b_bridge_walker.json"
OVERRIDE = ART / "sprites"

TILE = 32          # jungle tile size (matches tileset.yaml)
W = 48             # player ship width (gameplay scale)

# --------------------------------------------------------------------------- #
# PNG (stdlib: zlib + struct + crc32)
# --------------------------------------------------------------------------- #

def _crc(b):
    return zlib.crc32(b) & 0xFFFFFFFF

def _chunk(ctype, body):
    return struct.pack(">I", len(body)) + ctype + body + struct.pack(">I", _crc(ctype + body))

def png_write(path, w, h, rgba):
    """rgba: bytes, length w*h*4, RGBA."""
    rows = bytearray()
    stride = w * 4
    for y in range(h):
        rows.append(0)  # filter 0
        rows += rgba[y * stride:(y + 1) * stride]
    idat = zlib.compress(bytes(rows), 6)
    out = bytearray(b"\x89PNG\r\n\x1a\n")
    out += _chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
    out += _chunk(b"IDAT", idat)
    out += _chunk(b"IEND", b"")
    Path(path).write_bytes(bytes(out))

def png_read(path):
    data = Path(path).read_bytes()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG: %s" % path)
    pos = 8
    idat = []
    w = h = bd = ct = inter = None
    while pos + 8 <= len(data):
        ln = int.from_bytes(data[pos:pos + 4], "big")
        ctype = data[pos + 4:pos + 8]
        body = data[pos + 8:pos + 8 + ln]
        pos += 12 + ln
        if ctype == b"IHDR":
            w, h, bd, ct, _, _, inter = struct.unpack(">IIBBBBB", body)
        elif ctype == b"IDAT":
            idat.append(body)
        elif ctype == b"IEND":
            break
    raw = zlib.decompress(b"".join(idat))
    bpp = 4 if ct == 6 else (3 if ct == 2 else 1)
    stride = w * bpp
    rows = []
    off = 0
    prev = bytearray(stride)
    for _y in range(h):
        ft = raw[off]
        off += 1
        row = bytearray(raw[off:off + stride])
        off += stride
        if ft == 1:
            for i in range(bpp, stride):
                row[i] = (row[i] + row[i - bpp]) & 255
        elif ft == 2:
            for i in range(stride):
                row[i] = (row[i] + prev[i]) & 255
        elif ft == 3:
            for i in range(stride):
                left = row[i - bpp] if i >= bpp else 0
                row[i] = (row[i] + ((left + prev[i]) >> 1)) & 255
        elif ft == 4:
            for i in range(stride):
                a = row[i - bpp] if i >= bpp else 0
                b = prev[i]
                c = prev[i - bpp] if i >= bpp else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                row[i] = (row[i] + pr) & 255
        rows.append(row)
        prev = row
    return w, h, bytes().join(rows)

# --------------------------------------------------------------------------- #
# Colors
# --------------------------------------------------------------------------- #

def hx(s):
    s = s.lstrip("#")
    return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))

def clamp(v, lo=0.0, hi=1.0):
    return lo if v < lo else hi if v > hi else v

RAMPS = {
    "player_body":   ["#16344f", "#2e5c8a", "#5a9bd8", "#cfe8ff"],
    "player_glow":   ["#7a2400", "#ff5a00", "#ffb84d", "#ffdd80"],
    "player_canopy": ["#2f6b8a", "#5aa3d6", "#9fd8ff", "#ffffff"],
    "enemy_body":    ["#4d1a10", "#7a2a1a", "#c4452a", "#e08a5a"],
    "enemy_dark":    ["#1c1010", "#3a2218", "#5a3a28", "#7a4a30"],
    "ground_khaki":  ["#4e4a3a", "#7a745a", "#9e9470", "#c8c0a0"],
    "ground_red":    ["#5a1410", "#8a1e14", "#c44a34", "#e08a6a"],
    "boss":          ["#5a1a12", "#8a2a22", "#c44a32", "#e08a5a"],
    "boss_steel":    ["#3a3a40", "#5a5a62", "#8a8a94", "#b8b8c0"],
    "player_bullet": ["#006a9d", "#2a9ad9", "#6ec6ff", "#ffffff"],
    "enemy_bullet":  ["#8a1400", "#c44a14", "#ff8a1a", "#ffcc4a"],
    "eb_ring":       ["#4a0a4a", "#8a1a8a", "#c44ac4", "#e08ae0"],
    "beam":          ["#4a004a", "#8a008a", "#c44ac4", "#e0a0ff"],
    "expl":          ["#ff4a1a", "#ff8c1a", "#ffcc1a", "#ffe680"],
    "smoke":         ["#222222", "#4a4a4a", "#7a7a7a", "#a0a0a0"],
    "debris":        ["#5a4a3a", "#8a7a5a", "#b8a87a", "#d8c8a8"],
    "hit":           ["#ff8a1a", "#ffcc4a", "#ffe680", "#ffffff"],
    "splash":        ["#005a7a", "#2a8ac4", "#5ac0ec", "#a0e8ff"],
    "pickup_p":      ["#1a7a1a", "#3aa03a", "#6ec86e", "#a8e8a8"],
    "pickup_b":      ["#7a3a00", "#c45a00", "#ff8c1a", "#ffdd80"],
    "pickup_m":      ["#7a5a00", "#c49a1a", "#ffcc4a", "#ffe680"],
    "pickup_1up":    ["#4a4a6a", "#7a7aa0", "#a0a8d8", "#e0e4ff"],
}

def ramp_colors(name):
    return [hx(c) for c in RAMPS[name]]

# --------------------------------------------------------------------------- #
# Canvas
# --------------------------------------------------------------------------- #

class C:
    __slots__ = ("w", "h", "p")

    def __init__(self, w, h):
        self.w = w
        self.h = h
        self.p = bytearray(w * h * 4)

    def idx(self, x, y):
        return (y * self.w + x) * 4

    def get(self, x, y):
        if 0 <= x < self.w and 0 <= y < self.h:
            i = self.idx(x, y)
            return (self.p[i], self.p[i + 1], self.p[i + 2], self.p[i + 3])
        return (0, 0, 0, 0)

    def set(self, x, y, r, g, b, a=255):
        if not (0 <= x < self.w and 0 <= y < self.h):
            return
        i = self.idx(x, y)
        ar, ag, ab, aa = self.p[i], self.p[i + 1], self.p[i + 2], self.p[i + 3]
        sa = a / 255.0
        da = aa / 255.0
        oa = sa + da * (1.0 - sa)
        if oa <= 0.0:
            return
        inv = 1.0 - sa
        or_ = (r * sa + ar * da * inv) / oa
        og = (g * sa + ag * da * inv) / oa
        ob = (b * sa + ab * da * inv) / oa
        self.p[i] = int(round(min(255, max(0, or_ * 255))))
        self.p[i + 1] = int(round(min(255, max(0, og * 255))))
        self.p[i + 2] = int(round(min(255, max(0, ob * 255))))
        self.p[i + 3] = int(round(min(255, max(0, oa * 255))))

    def bytes(self):
        return bytes(self.p)

    def fill(self, r, g, b, a=255):
        for i in range(0, len(self.p), 4):
            self.p[i] = r; self.p[i + 1] = g; self.p[i + 2] = b; self.p[i + 3] = a

# --------------------------------------------------------------------------- #
# Drawing primitives
# --------------------------------------------------------------------------- #

def _shade(ramp, cx, cy, scale):
    if isinstance(ramp, str):
        ramp = RAMPS.get(ramp, ramp)
    if ramp and isinstance(ramp[0], tuple):
        rc = list(ramp)
    else:
        rc = [hx(c) for c in ramp]
    n = len(rc)

    def fn(x, y):
        s = ((cx - x) + (cy - y)) * scale
        t = clamp(s, -1.0, 1.0)
        idx = int((t + 1.0) / 2.0 * (n - 1) + 0.5)
        if idx < 0:
            idx = 0
        elif idx > n - 1:
            idx = n - 1
        return rc[idx][0], rc[idx][1], rc[idx][2], 255

    return fn


def _solid(color):
    if len(color) == 4:
        r, g, b, a = color
        return (lambda x, y: (r, g, b, a))
    r, g, b = color

    def fn(x, y):
        return (r, g, b, 255)

    return fn


def fill_poly(c, pts, colorfn):
    """Even-odd scanline fill of a polygon (list of (x,y))."""
    n = len(pts)
    if n < 3:
        return
    edges = []
    for i in range(n):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % n]
        if y1 == y2:
            continue
        if y1 > y2:
            x1, y1, x2, y2 = x2, y2, x1, y1
        edges.append((float(y1), float(y2), float(x1), float(x2)))
    if not edges:
        return
    ymin = min(e[0] for e in edges)
    ymax = max(e[1] for e in edges)
    w, h = c.w, c.h
    y0 = max(0, math.ceil(ymin))
    y1 = min(h, math.ceil(ymax))
    for y in range(y0, y1):
        xs = []
        for (ya, yb, xa, xb) in edges:
            if ya <= y < yb:
                t = (y - ya) / (yb - ya)
                xs.append(xa + (xb - xa) * t)
        xs.sort()
        for k in range(0, len(xs) - 1, 2):
            x0 = max(0, math.ceil(xs[k] - 1e-6))
            x1 = min(w - 1, math.floor(xs[k + 1] + 1e-6))
            for x in range(x0, x1 + 1):
                r, g, b, a = colorfn(x, y)
                c.set(x, y, r, g, b, a)


def rect(c, x, y, w, h, colorfn):
    pts = [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]
    fill_poly(c, pts, colorfn)


def circ(c, cx, cy, r, colorfn):
    pts = []
    for i in range(32):
        ang = 2 * math.pi * i / 32
        pts.append((cx + r * math.cos(ang), cy + r * math.sin(ang)))
    fill_poly(c, pts, colorfn)


def oval(c, cx, cy, rx, ry, colorfn):
    pts = []
    for i in range(32):
        ang = 2 * math.pi * i / 32
        pts.append((cx + rx * math.cos(ang), cy + ry * math.sin(ang)))
    fill_poly(c, pts, colorfn)


def line(c, x1, y1, x2, y2, colorfn, width=1):
    """Bresenham-ish thick line drawn with the colorfn (sampled at midpoint)."""
    pts = []
    dx = abs(x2 - x1)
    dy = abs(y2 - y1)
    sx = 1 if x1 < x2 else -1
    sy = 1 if y1 < y2 else -1
    err = dx - dy
    x, y = x1, y1
    while True:
        pts.append((x, y))
        if x == x2 and y == y2:
            break
        e2 = 2 * err
        if e2 > -dy:
            err -= dy
            x += sx
        if e2 < dx:
            err += dx
            y += sy
    for (px, py) in pts:
        r, g, b, a = colorfn(px, py)
        for dy2 in range(-width // 2, width // 2 + 1):
            for dx2 in range(-width // 2, width // 2 + 1):
                c.set(px + dx2, py + dy2, r, g, b, a)


def rotate_pt(x, y, cx, cy, deg):
    rad = math.radians(deg)
    co, si = math.cos(rad), math.sin(rad)
    nx = co * (x - cx) - si * (y - cy) + cx
    ny = si * (x - cx) + co * (y - cy) + cy
    return (nx, ny)


# --------------------------------------------------------------------------- #
# Sprite finishing: outline (1 px dark) + rim (1 px light on top/left edges)
# --------------------------------------------------------------------------- #

def finish(c, outline_rgb, rim_rgb):
    w, h = c.w, c.h
    p = c.p
    # silhouette mask
    mask = bytearray(w * h)
    for y in range(h):
        base = y * w * 4
        for x in range(w):
            if p[base + x * 4 + 3] > 0:
                mask[y * w + x] = 1
    min_x, min_y = w, h
    max_x, max_y = -1, -1
    for y in range(h):
        for x in range(w):
            if mask[y * w + x]:
                if x < min_x:
                    min_x = x
                if x > max_x:
                    max_x = x
                if y < min_y:
                    min_y = y
                if y > max_y:
                    max_y = y
    if max_x < 0:
        return c
    or_, og, ob = outline_rgb
    rr, rg, rb = rim_rgb
    for y in range(h):
        base = y * w * 4
        for x in range(w):
            if not mask[y * w + x]:
                continue
            # edge?
            edge = False
            for (dy2, dx2) in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                nx, ny = x + dx2, y + dy2
                if not (0 <= nx < w and 0 <= ny < h) or not mask[ny * w + nx]:
                    edge = True
                    break
            if not edge:
                continue
            i = base + x * 4
            if y == min_y or x == min_x:
                p[i] = rr; p[i + 1] = rg; p[i + 2] = rb; p[i + 3] = 255
            else:
                p[i] = or_; p[i + 1] = og; p[i + 2] = ob; p[i + 3] = 255
    return c


def shadow_of(c, alpha=115):
    """Silhouette shadow of canvas c at `alpha` (~45%)."""
    w, h = c.w, c.h
    out = C(w, h)
    p = c.p
    q = out.p
    for i in range(0, len(p), 4):
        if p[i + 3] > 0:
            q[i] = 0; q[i + 1] = 0; q[i + 2] = 0; q[i + 3] = alpha
    return out


def bbox(c):
    w, h = c.w, c.h
    p = c.p
    min_x, min_y = w, h
    max_x, max_y = -1, -1
    for y in range(h):
        base = y * w * 4
        for x in range(w):
            if p[base + x * 4 + 3] > 0:
                if x < min_x:
                    min_x = x
                if x > max_x:
                    max_x = x
                if y < min_y:
                    min_y = y
                if y > max_y:
                    max_y = y
    if max_x < 0:
        return None
    return (min_x, min_y, max_x + 1, max_y + 1)

# --------------------------------------------------------------------------- #
# Mini YAML subset parser (block mappings / sequences + inline lists)
# --------------------------------------------------------------------------- #

def _parse_inline_list(tok):
    tok = tok.strip()
    if not (tok.startswith("[") and tok.endswith("]")):
        return None
    inner = tok[1:-1].strip()
    if not inner:
        return []
    parts = [p.strip() for p in inner.split(",")]
    return [_parse_scalar(p) for p in parts]


def _parse_inline_map(tok):
    tok = tok.strip()
    if not (tok.startswith("{") and tok.endswith("}")):
        return None
    inner = tok[1:-1].strip()
    if not inner:
        return {}
    items = []
    depth = 0
    cur = ""
    for ch in inner:
        if ch in "{[":
            depth += 1
            cur += ch
        elif ch in "}]":
            depth -= 1
            cur += ch
        elif ch == "," and depth == 0:
            items.append(cur)
            cur = ""
        else:
            cur += ch
    if cur.strip():
        items.append(cur)
    result = {}
    for it in items:
        k, _, v = it.partition(":")
        result[k.strip()] = _parse_scalar(v.strip())
    return result
    tok = tok.strip()
    if not tok:
        return ""
    if tok[0] == '"' and tok[-1] == '"':
        return tok[1:-1]
    if tok[0] == "'" and tok[-1] == "'":
        return tok[1:-1]
    low = tok.lower()
    if low == "true":
        return True
    if low == "false":
        return False
    if low in ("null", "~"):
        return None
    m = re.fullmatch(r"-?\d+", tok)
    if m:
        return int(tok)
    m = re.fullmatch(r"-?\d+\.\d+", tok)
    if m:
        return float(tok)
    return tok


def _parse_scalar(tok):
    tok = tok.strip()
    im = _parse_inline_map(tok)
    if im is not None:
        return im
    il = _parse_inline_list(tok)
    if il is not None:
        return il
    if not tok:
        return ""
    if tok[0] == '"' and tok[-1] == '"':
        return tok[1:-1]
    if tok[0] == "'" and tok[-1] == "'":
        return tok[1:-1]
    low = tok.lower()
    if low == "true":
        return True
    if low == "false":
        return False
    if low in ("null", "~"):
        return None
    m = re.fullmatch(r"-?\d+", tok)
    if m:
        return int(tok)
    m = re.fullmatch(r"-?\d+\.\d+", tok)
    if m:
        return float(tok)
    return tok
    tok = tok.strip()
    if not (tok.startswith("[") and tok.endswith("]")):
        return None
    inner = tok[1:-1].strip()
    if not inner:
        return []
    parts = [p.strip() for p in inner.split(",")]
    return [_parse_scalar(p) for p in parts]


def parse_yaml(text):
    lines = []
    for raw in text.splitlines():
        if raw.strip() == "":
            continue
        if raw.lstrip().startswith("#"):
            continue
        comment = raw.split("#", 1)
        code = comment[0].rstrip()
        if code.strip() == "":
            continue
        indent = len(raw) - len(raw.lstrip(" "))
        lines.append((indent, code))

    def parse_block(i, base_indent, expect_seq=False):
        if expect_seq:
            result = []
            while i < len(lines) and lines[i][0] == base_indent and lines[i][1].lstrip().startswith("- "):
                item_text = lines[i][1].lstrip()[2:].strip()
                i += 1
                il = _parse_inline_map(item_text)
                if il is not None:
                    result.append(il)
                    continue
                sub_indent = None
                if i < len(lines) and lines[i][0] > base_indent:
                    sub_indent = lines[i][0]
                if sub_indent is not None:
                    sub, i = parse_block(i, sub_indent, expect_seq=False)
                    # item_text may be a key (mapping) or scalar
                    if item_text and ":" in item_text and not item_text.startswith("["):
                        k, _, v = item_text.partition(":")
                        sub = {k.strip(): _parse_scalar(v)} if v.strip() else sub
                        if not sub:
                            sub = {k.strip(): None}
                        result.append(sub)
                    else:
                        result.append(sub if sub else (_parse_scalar(item_text) if item_text else None))
                else:
                    il = _parse_inline_list(item_text)
                    result.append(il if il is not None else (_parse_scalar(item_text) if item_text else None))
            return result, i
        result = {}
        while i < len(lines) and lines[i][0] == base_indent:
            indent, line = lines[i]
            key, sep, val = line.partition(":")
            key = key.strip()
            val = val.strip()
            i += 1
            child_indent = None
            if i < len(lines) and lines[i][0] > indent:
                child_indent = lines[i][0]
            if child_indent is not None:
                # peek to decide seq vs map
                nxt = lines[i][1]
                if nxt.lstrip().startswith("- "):
                    sub, i = parse_block(i, child_indent, expect_seq=True)
                else:
                    sub, i = parse_block(i, child_indent, expect_seq=False)
                result[key] = sub
            else:
                il = _parse_inline_list(val)
                result[key] = il if il is not None else _parse_scalar(val)
        return result, i

    tree, _ = parse_block(0, 0, expect_seq=False)
    return tree

# --------------------------------------------------------------------------- #
# Designs
# --------------------------------------------------------------------------- #

def load_designs():
    text = DESIGN.read_text(encoding="utf-8")
    tree = parse_yaml(text)
    designs = tree.get("designs", {})
    ramps = tree.get("ramps", {})
    return tree.get("version", 1), tree.get("w", W), ramps, designs

# --------------------------------------------------------------------------- #
# Build helpers: geometry + per-sprite renderers
# --------------------------------------------------------------------------- #

def centered(cx, cy, pts):
    """Shift pts so its centre is (cx, cy)."""
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    bx = (min(xs) + max(xs)) / 2.0
    by = (min(ys) + max(ys)) / 2.0
    return [(x - bx + cx, y - by + cy) for (x, y) in pts]


def rotated(pts, cx, cy, deg):
    if deg == 0:
        return list(pts)
    return [rotate_pt(x, y, cx, cy, deg) for (x, y) in pts]


def mirror_right(c, cx):
    """Mirror the left half (x <= cx) onto the right half for exact symmetry."""
    w, h = c.w, c.h
    p = c.p
    start = int(math.ceil(cx))
    for y in range(h):
        base = y * w * 4
        for x in range(start, w):
            sx = w - 1 - x
            i = base + x * 4
            si = base + sx * 4
            p[i] = p[si]
            p[i + 1] = p[si + 1]
            p[i + 2] = p[si + 2]
            p[i + 3] = p[si + 3]
    return c


def render_body(c, cx, cy, parts, shade_ramp, outline_rgb, rim_rgb, mirror=True, center_cx=None):
    """Draw all parts, then finish outline + rim. If mirror, enforce exact L=R."""
    cx = center_cx if center_cx is not None else c.w / 2.0
    cy = center_cx if False else cy
    for (pts, colorfn) in parts:
        fill_poly(c, pts, colorfn)
    if mirror:
        mirror_right(c, cx)
    return finish(c, outline_rgb, rim_rgb)


# ---- per-sprite designers ------------------------------------------------- #

def design_fighter(c, cx, cy, deg, ramps, mirror=True):
    """Top-down fighter: fuselage, swept wings, tail fins, canopy, engines."""
    W, H = c.w, c.h
    body = ramp_colors(ramps.get("body", "player_body"))
    glow = ramp_colors(ramps.get("glow", "player_glow"))
    canopy = ramp_colors(ramps.get("canopy", "player_canopy"))
    outline_rgb = body[0]
    rim_rgb = body[-1]
    shader = _shade(ramps.get("body", "player_body"), cx, cy, 1.0 / (W + H))

    # fuselage: nose up (toward top of screen), tail toward bottom
    bh = H * 0.62
    bw = W * 0.34
    hull = [(cx, cy - bh * 0.5), (cx + bw * 0.5, cy - bh * 0.18),
            (cx + bw * 0.62, cy + bh * 0.02), (cx + bw * 0.42, cy + bh * 0.5),
            (cx, cy + bh * 0.62), (cx - bw * 0.42, cy + bh * 0.5),
            (cx - bw * 0.62, cy + bh * 0.02), (cx - bw * 0.5, cy - bh * 0.18)]
    hull = rotated(hull, cx, cy, deg)
    parts = [(hull, shader)]

    # wings: swept back (toward bottom since nose is up)
    ww = W * 0.95
    wh = H * 0.20
    wing_l = [(cx - bw * 0.3, cy - bh * 0.05), (cx - bw * 0.3 - ww * 0.5, cy + wh * 0.4),
              (cx - bw * 0.1, cy + wh * 0.12), (cx - bw * 0.05, cy - bh * 0.05)]
    wing_r = [(cx + bw * 0.3, cy - bh * 0.05), (cx + bw * 0.3 + ww * 0.5, cy + wh * 0.4),
              (cx + bw * 0.1, cy + wh * 0.12), (cx + bw * 0.05, cy - bh * 0.05)]
    wing_shader = _shade(ramps.get("body", "player_body"), cx, cy, 0.9 / (W + H))
    parts += [(rotated(wing_l, cx, cy, deg), wing_shader),
              (rotated(wing_r, cx, cy, deg), wing_shader)]

    # tail fins
    tw = W * 0.30
    th = H * 0.22
    tail_l = [(cx - bw * 0.32, cy + bh * 0.42), (cx - bw * 0.32 - tw * 0.45, cy + bh * 0.42 + th * 0.5),
              (cx - bw * 0.16, cy + bh * 0.55), (cx - bw * 0.28, cy + bh * 0.42)]
    tail_r = [(cx + bw * 0.32, cy + bh * 0.42), (cx + bw * 0.32 + tw * 0.45, cy + bh * 0.42 + th * 0.5),
              (cx + bw * 0.16, cy + bh * 0.55), (cx + bw * 0.28, cy + bh * 0.42)]
    parts += [(rotated(tail_l, cx, cy, deg), wing_shader),
              (rotated(tail_r, cx, cy, deg), wing_shader)]

    # canopy (glinty, near nose)
    crw = W * 0.22
    crh = H * 0.14
    canopy_p = oval_pts(cx, cy - bh * 0.20, crw, crh)
    canopy_p = rotated(canopy_p, cx, cy, deg)
    cshader = _shade(ramps.get("canopy", "player_canopy"), cx, cy, 1.2 / (W + H))
    parts.append((canopy_p, cshader))

    # engines (two, rear)
    ew = W * 0.13
    eh = H * 0.11
    for sgn in (-1, 1):
        eng = rect_pts(cx + sgn * bw * 0.24, cy + bh * 0.30, ew, eh)
        eng = rotated(eng, cx, cy, deg)
        gshader = _shade(ramps.get("glow", "player_glow"), cx, cy, 0.8 / (W + H))
        parts.append((eng, gshader))

    return parts, outline_rgb, rim_rgb, shader


def oval_pts(cx, cy, rx, ry):
    pts = []
    for i in range(24):
        ang = 2 * math.pi * i / 24
        pts.append((cx + rx * math.cos(ang), cy + ry * math.sin(ang)))
    return pts


def rect_pts(x, y, w, h):
    return [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]


def flame_pts(cx, cy, fw, fh, frame):
    """Engine flame below rear; two frames alternate shape/height."""
    w2 = fw * (0.85 if frame == 0 else 0.65)
    h2 = fh * (1.0 if frame == 0 else 0.75)
    return [(cx - w2 * 0.5, cy), (cx + w2 * 0.5, cy),
            (cx + w2 * 0.22, cy + h2), (cx, cy + h2 * 1.35), (cx - w2 * 0.22, cy + h2)]


# --------------------------------------------------------------------------- #
# Job rendering
# --------------------------------------------------------------------------- #

def render_job(job, ramps):
    kind = job["kind"]
    name = job["name"]
    w, h = job["size"]
    frame = job.get("frame", 0)
    c = C(w, h)

    if kind == "fighter":
        cx, y = job.get("center", [w / 2.0, h * 0.48])
        deg = job.get("bank", 0)
        parts, outline_rgb, rim_rgb, shader = design_fighter(c, cx, y, deg, ramps, mirror=(deg == 0))
        parts = list(parts)
        if job.get("flame"):
            f = job["flame"]
            fw = w * 0.20
            fh = h * 0.22 * (1.15 if f == 1 else 0.85)
            gl = ramp_colors(ramps.get("glow", "player_glow"))
            fshader = _shade(ramps.get("glow", "player_glow"), cx, y + h * 0.55, 1.4 / (w + h))
            fp = rotated(flame_pts(cx, y + h * 0.52, fw, fh, f - 1), cx, y + h * 0.52, deg)
            parts.append((fp, fshader))
        render_body(c, cx, y, parts, shader, outline_rgb, rim_rgb, mirror=(deg == 0), center_cx=cx)
        return c

    if kind == "shadow":
        src = job["shadow_of"]
        # silhouette of a centred fighter at the shadow size
        c2 = C(w, h)
        cx, cy = w / 2.0, h * 0.48
        parts, _, _, _ = design_fighter(c2, cx, cy, 0, ramps, mirror=True)
        # re-render into c2 filled solid
        c2.fill(0, 0, 0, 0)
        for (pts, _) in parts:
            fill_poly(c2, pts, _solid((255, 255, 255)))
        return shadow_of(c2, alpha=job.get("alpha", 115))

    if kind == "shot":
        # player shot: elongated pill, cyan/white, 2-frame pulse
        pw, ph = w, h
        cx2, cy2 = w / 2.0, h / 2.0
        bw_ = pw * 0.5
        bh_ = ph * 0.5
        body = [(cx2 - bw_, cy2 - bh_), (cx2 + bw_, cy2 - bh_),
                (cx2 + bw_ * 0.55, cy2 + bh_), (cx2 - bw_ * 0.55, cy2 + bh_)]
        ramp = ramp_colors("player_bullet")
        shader = _shade("player_bullet", cx2, cy2, 1.2 / (w + h))
        fill_poly(c, body, shader)
        # glow core
        core = [(cx2 - bw_ * 0.3, cy2 - bh_ * 0.3), (cx2 + bw_ * 0.3, cy2 - bh_ * 0.3),
                (cx2 + bw_ * 0.3, cy2 + bh_ * 0.3), (cx2 - bw_ * 0.3, cy2 + bh_ * 0.3)]
        fill_poly(c, core, _solid((255, 255, 255, 220 if frame == 0 else 255)))
        return finish(c, ramp[0], ramp[-1])

    if kind == "missile":
        # small rocket, 16 angles
        cx2, cy2 = w / 2.0, h / 2.0
        deg = job.get("angle", 0)
        nose = h * 0.42
        bw_ = w * 0.42
        body = [(cx2, cy2 - nose), (cx2 + bw_, cy2 + nose * 0.25),
                (cx2 + bw_ * 0.55, cy2 + nose * 0.9), (cx2 - bw_ * 0.55, cy2 + nose * 0.9),
                (cx2 - bw_, cy2 + nose * 0.25)]
        body = rotated(body, cx2, cy2, deg)
        ramp = ramp_colors("player_bullet")
        shader = _shade("player_bullet", cx2, cy2, 1.0 / (w + h))
        fill_poly(c, body, shader)
        tip = [(cx2, cy2 - nose), (cx2 + bw_ * 0.25, cy2 - nose * 0.6),
               (cx2 - bw_ * 0.25, cy2 - nose * 0.6)]
        tip = rotated(tip, cx2, cy2, deg)
        fill_poly(c, tip, _solid((255, 255, 255, 235)))
        return finish(c, ramp[0], ramp[-1])

    if kind == "muzzle":
        cx2, cy2 = w / 2.0, h / 2.0
        r = w * (0.30 + 0.22 * frame)
        ramp = ramp_colors("player_bullet")
        fill_poly(c, oval_pts(cx2, cy2, r, r), _shade("player_bullet", cx2, cy2, 1.5 / (w + h)))
        fill_poly(c, oval_pts(cx2, cy2, r * 0.45, r * 0.45), _solid((255, 255, 255, 235)))
        return finish(c, ramp[0], ramp[-1])

    if kind == "bomb_blast":
        cx2, cy2 = w / 2.0, h / 2.0
        ramp = ramp_colors("expl")
        # expanding ring + glow, 8 frames
        rad = (w / 2.0) * (0.18 + 0.10 * frame)
        fill_poly(c, oval_pts(cx2, cy2, rad, rad), _shade("expl", cx2, cy2, 1.0 / (w + h)))
        fill_poly(c, oval_pts(cx2, cy2, rad * 0.5, rad * 0.5), _solid((255, 255, 220, 220)))
        return finish(c, ramp[0], ramp[-1])

    if kind == "heli":
        cx2, cy2 = w / 2.0, h / 2.0
        body_ramp = ramp_colors(ramps.get("body", "player_body"))
        outline_rgb = body_ramp[0]
        rim_rgb = body_ramp[-1]
        shader = _shade(ramps.get("body", "player_body"), cx2, cy2, 1.0 / (w + h))
        # fuselage rounded
        fill_poly(c, oval_pts(cx2, cy2, w * 0.42, h * 0.30), shader)
        # tail boom
        fill_poly(c, rect_pts(cx2 - w * 0.30, cy2 - h * 0.06, w * 0.34, h * 0.12), shader)
        # tail fin
        fill_poly(c, [(cx2 - w * 0.30, cy2 - h * 0.14), (cx2 - w * 0.55, cy2 - h * 0.14),
                      (cx2 - w * 0.55, cy2 + h * 0.10), (cx2 - w * 0.30, cy2 + h * 0.02)], shader)
        # skids
        for sx in (-0.18, 0.18):
            fill_poly(c, rect_pts(cx2 + sx * w, cy2 + h * 0.26, w * 0.16, h * 0.06), shader)
        # cabin
        fill_poly(c, oval_pts(cx2 - w * 0.08, cy2 - h * 0.06, w * 0.24, h * 0.16),
                  _shade(ramps.get("canopy", "player_canopy"), cx2, cy2, 1.2 / (w + h)))
        parts_done = True
        return finish(c, outline_rgb, rim_rgb)

    if kind == "rotor":
        # rotor disk blur, 4 frames
        cx2, cy2 = w / 2.0, h / 2.0
        deg = job.get("angle", frame * 45)
        ramp = ramp_colors("enemy_dark")
        r = w * 0.44
        # two crossed blades blurred into a disk-ish shape
        fill_poly(c, rect_pts(cx2 - r, cy2 - r * 0.09, 2 * r, r * 0.18),
                  _shade("enemy_dark", cx2, cy2, 0.6 / (w + h)))
        fill_poly(c, rect_pts(cx2 - r * 0.09, cy2 - r, r * 0.18, 2 * r),
                  _shade("enemy_dark", cx2, cy2, 0.6 / (w + h)))
        return finish(c, ramp[0], ramp[-1])

    if kind == "bomber":
        cx2, cy2 = w / 2.0, h / 2.0
        body_ramp = ramp_colors(ramps.get("body", "player_body"))
        outline_rgb = body_ramp[0]
        rim_rgb = body_ramp[-1]
        shader = _shade(ramps.get("body", "player_body"), cx2, cy2, 0.9 / (w + h))
        fill_poly(c, oval_pts(cx2, cy2, w * 0.46, h * 0.34), shader)
        fill_poly(c, rect_pts(cx2 - w * 0.22, cy2 - h * 0.10, w * 0.44, h * 0.20), shader)
        # damaged frames: add dark scorch marks
        dmg = job.get("damage", 0)
        if dmg >= 1:
            fill_poly(c, oval_pts(cx2 + w * 0.12, cy2 - h * 0.02, w * 0.16, h * 0.12),
                      _solid((20, 12, 8, 200)))
        if dmg >= 2:
            fill_poly(c, oval_pts(cx2 - w * 0.18, cy2 + h * 0.08, w * 0.14, h * 0.10),
                      _solid((20, 12, 8, 190)))
        return finish(c, outline_rgb, rim_rgb)

    if kind == "drone":
        cx2, cy2 = w / 2.0, h / 2.0
        deg = frame * 45
        ramp = ramp_colors("enemy_body")
        outline_rgb = ramp[0]
        rim_rgb = ramp[-1]
        shader = _shade(ramps.get("body", "player_body"), cx2, cy2, 1.0 / (w + h))
        body = oval_pts(cx2, cy2, w * 0.30, h * 0.30)
        body = rotated(body, cx2, cy2, deg)
        fill_poly(c, body, shader)
        # four blades
        for bdeg in (0, 45, 90, 135):
            blade = rect_pts(cx2, cy2 - h * 0.22, w * 0.10, h * 0.44)
            blade = rotated(blade, cx2, cy2, deg + bdeg)
            fill_poly(c, blade, shader)
        return finish(c, outline_rgb, rim_rgb)

    if kind == "turret_base":
        cx2, cy2 = w / 2.0, h / 2.0
        ramp = ramp_colors("ground_khaki")
        outline_rgb = ramp[0]
        rim_rgb = ramp[-1]
        shader = _shade("ground_khaki", cx2, cy2, 0.9 / (w + h))
        fill_poly(c, oval_pts(cx2, cy2, w * 0.42, h * 0.42), shader)
        fill_poly(c, oval_pts(cx2, cy2, w * 0.22, h * 0.22), _shade("ground_khaki", cx2, cy2, 1.3 / (w + h)))
        return finish(c, outline_rgb, rim_rgb)

    if kind == "turret_barrel":
        # 16 angles
        cx2, cy2 = w / 2.0, h / 2.0
        deg = job.get("angle", 0)
        ramp = ramp_colors("ground_khaki")
        outline_rgb = ramp[0]
        rim_rgb = ramp[-1]
        shader = _shade("ground_khaki", cx2, cy2, 0.9 / (w + h))
        barrel = rect_pts(cx2 - w * 0.14, cy2 - h * 0.42, w * 0.28, h * 0.84)
        barrel = rotated(barrel, cx2, cy2, deg)
        fill_poly(c, barrel, shader)
        # muzzle cap
        fill_poly(c, oval_pts(cx2, cy2 - h * 0.42, w * 0.16, h * 0.08), shader)
        return finish(c, outline_rgb, rim_rgb)

    if kind == "aa_battery":
        cx2, cy2 = w / 2.0, h / 2.0
        ramp = ramp_colors("ground_khaki")
        outline_rgb = ramp[0]
        rim_rgb = ramp[-1]
        shader = _shade("ground_khaki", cx2, cy2, 0.9 / (w + h))
        fill_poly(c, rect_pts(cx2 - w * 0.30, cy2 - h * 0.28, w * 0.60, h * 0.56), shader)
        fill_poly(c, oval_pts(cx2, cy2, w * 0.34, h * 0.30), shader)
        if frame == 1:  # firing: recoil + muzzle glow
            fill_poly(c, oval_pts(cx2, cy2 - h * 0.34, w * 0.20, h * 0.10),
                      _shade("player_glow", cx2, cy2 - h * 0.34, 1.5 / (w + h)))
        return finish(c, outline_rgb, rim_rgb)

    if kind == "tank":
        cx2, cy2 = w / 2.0, h / 2.0
        deg = job.get("angle", 0)
        ramp = ramp_colors("ground_khaki")
        outline_rgb = ramp[0]
        rim_rgb = ramp[-1]
        shader = _shade("ground_khaki", cx2, cy2, 0.9 / (w + h))
        body = rotated([(cx2 - w * 0.40, cy2 - h * 0.22), (cx2 + w * 0.40, cy2 - h * 0.22),
                        (cx2 + w * 0.32, cy2 + h * 0.22), (cx2 - w * 0.32, cy2 + h * 0.22)], cx2, cy2, deg)
        fill_poly(c, body, shader)
        turret = rotated(oval_pts(cx2, cy2 - h * 0.04, w * 0.24, h * 0.26), cx2, cy2, deg)
        fill_poly(c, turret, shader)
        # red marking
        fill_poly(c, rect_pts(cx2 - w * 0.10, cy2 - h * 0.18, w * 0.20, h * 0.06),
                  _shade("ground_red", cx2, cy2, 1.0 / (w + h)))
        return finish(c, outline_rgb, rim_rgb)

    if kind == "gunboat":
        cx2, cy2 = w / 2.0, h / 2.0
        ramp = ramp_colors("ground_khaki")
        outline_rgb = ramp[0]
        rim_rgb = ramp[-1]
        shader = _shade("ground_khaki", cx2, cy2, 0.9 / (w + h))
        fill_poly(c, oval_pts(cx2, cy2, w * 0.42, h * 0.40), shader)
        fill_poly(c, rect_pts(cx2 - w * 0.20, cy2 - h * 0.14, w * 0.40, h * 0.28), shader)
        # cabin
        fill_poly(c, oval_pts(cx2 + w * 0.06, cy2 - h * 0.08, w * 0.22, h * 0.18),
                  _shade("ground_khaki", cx2, cy2, 1.3 / (w + h)))
        # wake frame
        if frame == 1:
            fill_poly(c, oval_pts(cx2, cy2 + h * 0.34, w * 0.62, h * 0.16),
                      _solid((160, 180, 200, 150)))
        return finish(c, outline_rgb, rim_rgb)

    if kind == "radar":
        cx2, cy2 = w / 2.0, h / 2.0
        deg = job.get("angle", frame * 45)
        ramp = ramp_colors("ground_khaki")
        outline_rgb = ramp[0]
        rim_rgb = ramp[-1]
        shader = _shade("ground_khaki", cx2, cy2, 0.9 / (w + h))
        fill_poly(c, rect_pts(cx2 - w * 0.22, cy2 - h * 0.22, w * 0.44, h * 0.44), shader)
        dish = rotated(oval_pts(cx2, cy2, w * 0.30, h * 0.30), cx2, cy2, deg)
        fill_poly(c, dish, shader)
        fill_poly(c, oval_pts(cx2, cy2, w * 0.14, h * 0.14),
                  _shade("enemy_dark", cx2, cy2, 1.4 / (w + h)))
        return finish(c, outline_rgb, rim_rgb)

    if kind == "truck":
        cx2, cy2 = w / 2.0, h / 2.0
        ramp_name = job.get("ramp", "ground_khaki")
        ramp = ramp_colors(ramp_name)
        outline_rgb = ramp[0]
        rim_rgb = ramp[-1]
        shader = _shade(ramp_name, cx2, cy2, 0.9 / (w + h))
        fill_poly(c, rect_pts(cx2 - w * 0.34, cy2 - h * 0.30, w * 0.68, h * 0.50), shader)
        # wheels
        for sx in (-0.24, 0.24):
            fill_poly(c, oval_pts(cx2 + sx * w, cy2 + h * 0.18, w * 0.07, h * 0.12),
                      _shade("enemy_dark", cx2, cy2, 0.6 / (w + h)))
        return finish(c, outline_rgb, rim_rgb)

    if kind == "orb":
        cx2, cy2 = w / 2.0, h / 2.0
        ramp = ramp_colors("enemy_bullet")
        shader = _shade("enemy_bullet", cx2, cy2, 1.4 / (w + h))
        fill_poly(c, oval_pts(cx2, cy2, w * 0.42, h * 0.42), shader)
        fill_poly(c, oval_pts(cx2, cy2, w * 0.18, h * 0.18), _solid((255, 255, 255, 210 if frame == 0 else 255)))
        return finish(c, ramp[0], ramp[-1])

    if kind == "needle":
        cx2, cy2 = w / 2.0, h / 2.0
        deg = job.get("angle", 0)
        ramp = ramp_colors("enemy_bullet")
        outline_rgb = ramp[0]
        rim_rgb = ramp[-1]
        body = [(cx2, cy2 - h * 0.45), (cx2 + w * 0.22, cy2 - h * 0.15),
                (cx2 + w * 0.06, cy2 + h * 0.45), (cx2 - w * 0.06, cy2 + h * 0.45),
                (cx2 - w * 0.22, cy2 - h * 0.15)]
        body = rotated(body, cx2, cy2, deg)
        fill_poly(c, body, shader if False else _shade("enemy_bullet", cx2, cy2, 1.2 / (w + h)))
        return finish(c, outline_rgb, rim_rgb)

    if kind == "ring":
        cx2, cy2 = w / 2.0, h / 2.0
        ramp = ramp_colors("eb_ring")
        shader = _shade("eb_ring", cx2, cy2, 1.4 / (w + h))
        r = w * 0.40
        # ring drawn as filled thick circle via outline of annulus approximated
        outer = oval_pts(cx2, cy2, r, r)
        inner = oval_pts(cx2, cy2, r * 0.52, r * 0.52)
        fill_poly(c, outer, shader)
        # punch hole: draw transparent inner by filling with (0,0,0,0) alpha-over? 
        # Instead redraw background colour — simpler: draw outer ring as polygon of ring shape.
        fill_poly(c, inner, _solid((0, 0, 0, 0)))
        return finish(c, ramp[0], ramp[-1])

    if kind == "beam":
        cx2, cy2 = w / 2.0, h / 2.0
        deg = job.get("angle", 90 if frame == 0 else 0)
        ramp = ramp_colors("beam")
        seg = rect_pts(cx2 - w * 0.22, cy2 - h * 0.42, w * 0.44, h * 0.84)
        seg = rotated(seg, cx2, cy2, deg)
        fill_poly(c, seg, _shade("beam", cx2, cy2, 1.2 / (w + h)))
        fill_poly(c, oval_pts(cx2, cy2 - h * 0.42, w * 0.30, h * 0.10),
                  _solid((255, 255, 255, 220)))
        return finish(c, ramp[0], ramp[-1])

    if kind == "explosion":
        cx2, cy2 = w / 2.0, h / 2.0
        ramp = ramp_colors("expl")
        rad = (w / 2.0) * (0.22 + 0.10 * frame)
        shader = _shade("expl", cx2, cy2, 1.0 / (w + h))
        fill_poly(c, oval_pts(cx2, cy2, rad, rad), shader)
        fill_poly(c, oval_pts(cx2, cy2, rad * 0.45, rad * 0.45), _solid((255, 255, 200, 220)))
        return finish(c, ramp[0], ramp[-1])

    if kind == "fx_smoke":
        cx2, cy2 = w / 2.0, h / 2.0
        ramp = ramp_colors("smoke")
        rad = (w / 2.0) * (0.30 + 0.12 * frame)
        shader = _shade("smoke", cx2, cy2, 0.8 / (w + h))
        fill_poly(c, oval_pts(cx2, cy2, rad, rad), shader)
        return finish(c, ramp[0], ramp[-1])

    if kind == "fx_debris":
        cx2, cy2 = w / 2.0, h / 2.0
        ramp = ramp_colors("debris")
        for i in range(4):
            ang = 2 * math.pi * i / 4 + frame * 0.5
            rx = w * (0.14 + 0.08 * i)
            ry = h * (0.10 + 0.06 * i)
            pcs = rotated(oval_pts(cx2 + math.cos(ang) * w * 0.25, cy2 + math.sin(ang) * h * 0.25, rx, ry),
                          cx2, cy2, frame * 30)
            fill_poly(c, pcs, _shade("debris", cx2, cy2, 0.8 / (w + h)))
        return finish(c, ramp[0], ramp[-1])

    if kind == "fx_hit":
        cx2, cy2 = w / 2.0, h / 2.0
        ramp = ramp_colors("hit")
        r = (w / 2.0) * (0.30 + 0.20 * frame)
        fill_poly(c, oval_pts(cx2, cy2, r, r), _shade("hit", cx2, cy2, 1.4 / (w + h)))
        fill_poly(c, oval_pts(cx2, cy2, r * 0.35, r * 0.35), _solid((255, 255, 255, 230)))
        return finish(c, ramp[0], ramp[-1])

    if kind == "fx_splash":
        cx2, cy2 = w / 2.0, h / 2.0
        ramp = ramp_colors("splash")
        rad = (w / 2.0) * (0.28 + 0.10 * frame)
        shader = _shade("splash", cx2, cy2, 0.9 / (w + h))
        for sgn in (-1, 1):
            fill_poly(c, oval_pts(cx2 + sgn * w * 0.18, cy2, rad * 0.7, rad), shader)
        fill_poly(c, oval_pts(cx2, cy2, rad * 0.5, rad * 0.5), _solid((220, 240, 255, 200)))
        return finish(c, ramp[0], ramp[-1])

    if kind == "pickup":
        cx2, cy2 = w / 2.0, h / 2.0
        deg = frame * 45
        ramp = ramp_colors(job["ramp"])
        shader = _shade(job["ramp"], cx2, cy2, 1.4 / (w + h))
        fill_poly(c, oval_pts(cx2, cy2, w * 0.42, h * 0.42), shader)
        fill_poly(c, oval_pts(cx2, cy2, w * 0.16, h * 0.16), _solid((255, 255, 255, 200)))
        # spinning outer glint
        glint = rotated([(cx2, cy2 - h * 0.44), (cx2 + h * 0.10, cy2), (cx2, cy2 + h * 0.44), (cx2 - h * 0.10, cy2)],
                        cx2, cy2, deg)
        fill_poly(c, glint, _shade(job["ramp"], cx2, cy2, 1.8 / (w + h)))
        return finish(c, ramp[0], ramp[-1])

    if kind == "boss_part":
        bkind = job["bkind"]
        cx2, cy2 = w / 2.0, h / 2.0
        deg = job.get("angle", 0)
        dmg = job.get("damage", 0)
        if bkind == "body":
            ramp = ramp_colors("boss")
            outline_rgb = ramp[0]
            rim_rgb = ramp[-1]
            shader = _shade("boss", cx2, cy2, 0.9 / (w + h))
            steel = ramp_colors("boss_steel")
            fill_poly(c, oval_pts(cx2, cy2, w * 0.46, h * 0.46), shader)
            fill_poly(c, rect_pts(cx2 - w * 0.24, cy2 - h * 0.14, w * 0.48, h * 0.28), _shade("boss_steel", cx2, cy2, 0.9 / (w + h)))
            if dmg >= 1:
                fill_poly(c, oval_pts(cx2 + w * 0.14, cy2 - h * 0.06, w * 0.18, h * 0.14), _solid((24, 10, 10, 200)))
            if dmg >= 2:
                fill_poly(c, oval_pts(cx2 - w * 0.18, cy2 + h * 0.10, w * 0.16, h * 0.12), _solid((24, 10, 10, 190)))
            return finish(c, outline_rgb, rim_rgb)
        if bkind in ("arm_l", "arm_r"):
            ramp = ramp_colors("boss")
            outline_rgb = ramp[0]
            rim_rgb = ramp[-1]
            shader = _shade("boss", cx2, cy2, 0.9 / (w + h))
            sgn = -1 if bkind == "arm_l" else 1
            arm = rotated([(cx2, cy2 - h * 0.42), (cx2 + sgn * w * 0.30, cy2 - h * 0.06),
                           (cx2 + sgn * w * 0.08, cy2 + h * 0.42), (cx2, cy2 + h * 0.06)], cx2, cy2, deg)
            fill_poly(c, arm, shader)
            fill_poly(c, oval_pts(cx2 + sgn * w * 0.18, cy2 + h * 0.22, w * 0.16, h * 0.16), shader)
            return finish(c, outline_rgb, rim_rgb)
        if bkind in ("turret_l", "turret_r"):
            ramp = ramp_colors("boss_steel")
            outline_rgb = ramp[0]
            rim_rgb = ramp[-1]
            shader = _shade("boss_steel", cx2, cy2, 0.9 / (w + h))
            turret = rotated(rect_pts(cx2 - w * 0.16, cy2 - h * 0.42, w * 0.32, h * 0.84), cx2, cy2, deg)
            fill_poly(c, turret, shader)
            fill_poly(c, oval_pts(cx2, cy2 - h * 0.42, w * 0.20, h * 0.08), shader)
            return finish(c, outline_rgb, rim_rgb)
        if bkind == "core":
            ramp = ramp_colors("boss")
            outline_rgb = ramp[0]
            rim_rgb = ramp[-1]
            shader = _shade("boss", cx2, cy2, 1.4 / (w + h))
            fill_poly(c, oval_pts(cx2, cy2, w * 0.42, h * 0.42), shader)
            fill_poly(c, oval_pts(cx2, cy2, w * 0.16, h * 0.16), _solid((255, 60, 40, 230 if frame == 0 else 160)))
            return finish(c, outline_rgb, rim_rgb)

    raise ValueError("unknown kind %r" % kind)


# --------------------------------------------------------------------------- #
# Atlas, registry, header, contact sheets, strips, mock
# --------------------------------------------------------------------------- #

def pack_atlas(frames, out_path, pad=4):
    """frames: list of (name, C). Pack into a grid atlas."""
    if not frames:
        png_write(out_path, 1, 1, b"\x00\x00\x00\x00")
        return {}
    max_w = max(f.w for _, f in frames)
    max_h = max(f.h for _, f in frames)
    cols = math.ceil(math.sqrt(len(frames)))
    rows = math.ceil(len(frames) / cols)
    sheet_w = cols * (max_w + pad) + pad
    sheet_h = rows * (max_h + pad) + pad
    sheet = C(sheet_w, sheet_h)
    sheet.fill(40, 40, 40, 255)
    pos = {}
    for k, (name, f) in enumerate(frames):
        r = k // cols
        col = k % cols
        ox = pad + col * (max_w + pad)
        oy = pad + r * (max_h + pad)
        blit(sheet, f, ox, oy)
        pos[name] = (ox, oy, f.w, f.h)
    png_write(out_path, sheet.w, sheet.h, sheet.bytes())
    return pos


def blit(dst, src, ox, oy):
    for y in range(src.h):
        for x in range(src.w):
            r, g, b, a = src.get(x, y)
            if a > 0:
                dst.set(ox + x, oy + y, r, g, b, a)


def scale3(c):
    w, h = c.w, c.h
    out = C(w * 3, h * 3)
    p = c.p
    q = out.p
    for y in range(h):
        base = y * w * 4
        for x in range(w):
            r, g, b, a = p[base + x * 4], p[base + x * 4 + 1], p[base + x * 4 + 2], p[base + x * 4 + 3]
            if a == 0:
                continue
            for dy in range(3):
                for dx in range(3):
                    i = ((y * 3 + dy) * (w * 3) + (x * 3 + dx)) * 4
                    q[i] = r; q[i + 1] = g; q[i + 2] = b; q[i + 3] = a
    return out


def contact_sheet(groups, out_path, scale=1, pad=6, cols=6):
    """groups: list of (title, list of (name, C))."""
    items = []
    for title, frames in groups:
        items.append((title, frames))
    cell_w = 0
    cell_h = 0
    per_sheet = []
    cur = []
    cur_w = 0
    # simple: one sheet per group
    for title, frames in groups:
        if not frames:
            continue
        cw = max(f.w for _, f in frames) + pad
        ch = max(f.h for _, f in frames) + pad
        cols_n = min(cols, len(frames))
        rows_n = math.ceil(len(frames) / cols_n)
        sw = cols_n * cw + pad
        sh = rows_n * ch + pad
        sheet = C(sw * scale, sh * scale)
        sheet.fill(30, 30, 30, 255)
        for k, (name, f) in enumerate(frames):
            r = k // cols_n
            col = k % cols_n
            ox = pad * scale + col * cw * scale
            oy = pad * scale + r * ch * scale
            ff = scale3(f) if scale == 3 else f
            blit(sheet, ff, ox, oy)
        png_write(out_path, sheet.w, sheet.h, sheet.bytes())


def write_registry(entries):
    reg = {"version": 1, "count": len(entries), "entries": entries,
           "_note": "stable ids — append only; never renumber existing entries"}
    REG.write_text(json.dumps(reg, indent=2) + "\n", encoding="utf-8")


def write_header(entries, boss_parts):
    lines = []
    lines.append("// FLYOVER stage 1 sprite header (generated by gen_sprites.py — do not edit)")
    lines.append("#ifndef FLYOVER_SPRITES_H")
    lines.append("#define FLYOVER_SPRITES_H")
    lines.append("")
    lines.append("#define SPR_PLAYER_W 48")
    lines.append("#define SPR_TILE 32")
    lines.append("")
    for e in entries:
        macro = "SPR_" + e["name"].upper()
        lines.append("#define %-40s %d" % (macro, e["id"]))
    lines.append("")
    lines.append("typedef struct {")
    lines.append("    int id;        /* stable registry id */")
    lines.append("    const char *name;")
    lines.append("    int w, h;      /* frame size */")
    lines.append("    int frames;    /* frame count */")
    lines.append("    int period;    /* animation period (frames) */")
    lines.append("    int angles;    /* rotation variants (1 = none) */")
    lines.append("    int shadow;    /* 1 if a shadow sprite exists */")
    lines.append("} spr_def_t;")
    lines.append("")
    lines.append("static const spr_def_t spr_table[] = {")
    for e in entries:
        lines.append("    { %-3d, %-22s, %d, %d, %d, %d, %d, %d }," % (
            e["id"], '"' + e["name"] + '"', e["w"], e["h"], e["frames"],
            e.get("period", 0), e.get("angles", 1), 1 if e.get("shadow") else 0))
    lines.append("};")
    lines.append("")
    lines.append("/* boss part table (b_bridge_walker) */")
    lines.append("typedef struct { const char *name; int w, h; int angles; int damage_states; } spr_part_t;")
    lines.append("static const spr_part_t spr_boss_parts[] = {")
    for bp in boss_parts:
        lines.append("    { %-14s, %d, %d, %d, %d }," % (
            '"' + bp["name"] + '"', bp["w"], bp["h"], bp["angles"], bp["damage_states"]))
    lines.append("};")
    lines.append("")
    lines.append("#endif")
    HDR.write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_mock(frames_by_name, jungle_tiles):
    """960x540 mock: jungle ground + road + river, player, enemies, bullets, pickups."""
    Wd, Hd = 960, 540
    img = C(Wd, Hd)
    # background: jungle floor
    jf = jungle_tiles["jungle_floor"]
    gr = jungle_tiles["grass"]
    wa = jungle_tiles["water"]
    asf = jungle_tiles["asphalt"]
    for y in range(0, Hd, TILE):
        for x in range(0, Wd, TILE):
            blit(img, jf, x, y)
    # river (vertical water stripe) + banks
    for y in range(0, Hd, TILE):
        blit(img, wa, 300, y)
        blit(img, wa, 332, y)
    # grass patches left/right of river
    for y in range(0, Hd, TILE):
        for x in (0, 928):
            blit(img, gr, x, y)
    # road (asphalt horizontal)
    for x in range(0, Wd, TILE):
        blit(img, asf, x, 410)
    # place sprites at game scale
    def place(name, x, y, frame=0):
        key = (name, frame)
        if key in frames_by_name:
            blit(img, frames_by_name[key], x, y)
    # player centre-bottom
    place("ship_player_bank_c", 460, 430, 0)
    place("ship_player_shadow", 468, 442)
    # enemies
    place("e_scout", 200, 260, 0)
    place("e_interceptor_bank_c", 700, 200, 0)
    place("e_heli_rotor_0", 520, 160, 0)
    place("e_drone_spin_0", 820, 300, 0)
    place("e_carrier", 300, 150, 0)
    place("m_gunship_rotor_0", 620, 100, 0)
    # ground targets
    place("g_tank_a0", 100, 450, 0)
    place("g_turret_base", 820, 460, 0)
    place("g_turret_barrel_a0", 836, 460, 0)
    place("g_aa_battery", 560, 455, 0)
    place("g_gunboat", 340, 440, 0)
    place("g_radar", 760, 280, 0)
    place("g_truck", 900, 340, 0)
    # bullets
    place("shot_p1", 460, 390, 0)
    place("eb_orb_s", 520, 360, 0)
    place("eb_needle_a0", 640, 320, 0)
    # pickups
    place("pk_power", 400, 320, 0)
    place("pk_bomb", 500, 320, 0)
    # explosions / fx
    place("fx_expl_s", 240, 260, 0)
    place("fx_muzzle", 460, 380, 0)
    png_write(MOCK, Wd, Hd, img.bytes())


# --------------------------------------------------------------------------- #
# Jungle tiles (procedural, deterministic, matches tileset.yaml ramps)
# --------------------------------------------------------------------------- #

def jungle_tile(material, ramp):
    ramp_cols = [hx(c) for c in ramp]
    img = C(TILE, TILE)
    # base: mid tone with noise
    for y in range(TILE):
        for x in range(TILE):
            seed = (x * 374761393 + y * 668265263 + 9176) & 0xFFFFFFFF
            seed = ((seed ^ (seed >> 13)) * 1274126177) & 0xFFFFFFFF
            t = (seed & 0xFF) / 255.0
            # blend two adjacent ramp tones
            i0 = int(t * (len(ramp_cols) - 1))
            i1 = min(i0 + 1, len(ramp_cols) - 1)
            f = t * (len(ramp_cols) - 1) - i0
            c0 = ramp_cols[i0]
            c1 = ramp_cols[i1]
            r = int(c0[0] + (c1[0] - c0[0]) * f)
            g = int(c0[1] + (c1[1] - c0[1]) * f)
            b = int(c0[2] + (c1[2] - c0[2]) * f)
            img.set(x, y, r, g, b, 255)
    # subtle panel/direction variation: lighter top-left
    for y in range(TILE):
        for x in range(TILE):
            r, g, b, a = img.get(x, y)
            s = ((TILE // 2 - x) + (TILE // 2 - y)) / TILE
            s = clamp(s * 0.35, -0.15, 0.25)
            r = int(clamp(r * (1 + s), 0, 255))
            g = int(clamp(g * (1 + s), 0, 255))
            b = int(clamp(b * (1 + s), 0, 255))
            img.set(x, y, r, g, b, 255)
    return img


def jungle_tiles():
    specs = {
        "jungle_floor": ["#182b1e", "#253d29", "#345233", "#45663f", "#587b4d"],
        "grass": ["#33452f", "#455a3b", "#587049", "#6d8658", "#839a69"],
        "sand": ["#7f7458", "#9a8c6c", "#b3a27f", "#c9b792", "#dccca5"],
        "water": ["#19394a", "#255367", "#347287", "#4f93a6", "#74b6c4"],
        "asphalt": ["#232629", "#31353a", "#41464b", "#53595f", "#666d73"],
    }
    return {k: jungle_tile(k, v) for k, v in specs.items()}


# --------------------------------------------------------------------------- #
# Main build
# --------------------------------------------------------------------------- #

def build():
    version, wparam, ramps, designs = load_designs()
    BUILD.mkdir(parents=True, exist_ok=True)
    ANIM.mkdir(parents=True, exist_ok=True)
    OVERRIDE.mkdir(parents=True, exist_ok=True)

    entries = []
    frames_by_name = {}
    sid = 1

    def add_entry(name, w, h, frames, period=0, angles=1, shadow=False):
        nonlocal sid
        entries.append({"id": sid, "name": name, "w": w, "h": h, "frames": frames,
                        "period": period, "angles": angles, "shadow": shadow})
        sid += 1

    all_frames = []  # (name, C) for atlas
    groups = {"air": [], "ground": [], "boss": [], "projectiles": [], "fx_pickups": []}

    def emit(name, c, shadow=False, group="air", period=0, angles=1):
        fname = name + ".png"
        fpath = BUILD / fname
        png_write(fpath, c.w, c.h, c.bytes())
        frames_by_name[name] = c
        all_frames.append((name, c))
        groups[group].append((name, c))
        add_entry(name, c.w, c.h, 1, period=period, angles=angles, shadow=shadow)
        if shadow:
            sh = shadow_of(c, alpha=115)
            shname = name + "_shadow"
            shpath = BUILD / (shname + ".png")
            png_write(shpath, sh.w, sh.h, sh.bytes())
            frames_by_name[shname] = sh
            all_frames.append((shname, sh))
            groups[group].append((shname, sh))
            add_entry(shname, sh.w, sh.h, 1, shadow=True)

    # Build jobs from designs
    for dname, d in designs.items():
        kind = d["kind"]
        size = d["size"]
        w, h = int(size[0]), int(size[1])
        frames_spec = d.get("frames", [])
        group = d.get("group", "air")
        if kind == "fighter":
            for fs in frames_spec:
                fname = fs["name"]
                bank = fs.get("bank", 0)
                flame = fs.get("flame", 0)
                job = {"kind": "fighter", "size": [w, h], "name": fname,
                       "center": d.get("center", [w / 2.0, h * 0.48]),
                       "bank": bank, "flame": flame, "ramps": d.get("ramps", {})}
                c = render_job(job, ramps)
                emit(fname, c, group=group, period=d.get("period", 0))
            if d.get("shadow"):
                job = {"kind": "shadow", "size": [w, h], "name": dname + "_shadow",
                       "shadow_of": dname, "ramps": d.get("ramps", {})}
                sh = render_job(job, ramps)
                emit(dname + "_shadow", sh, shadow=True, group=group)
            if d.get("p2"):
                # palette-swap player 2: shift player body ramp toward purple
                pass  # placeholder: handled as same sprite; p2 noted in registry
        elif kind == "shot":
            pw, ph = int(size[0]), int(size[1])
            for f in range(2):
                job = {"kind": "shot", "size": [pw, ph], "name": "%s_p%d" % (dname, f + 1), "frame": f}
                c = render_job(job, ramps)
                emit("%s_p%d" % (dname, f + 1), c, group="projectiles", period=8)
        elif kind == "missile":
            for a in range(16):
                job = {"kind": "missile", "size": [w, h], "name": "%s_a%d" % (dname, a), "angle": a * 22.5}
                c = render_job(job, ramps)
                emit("%s_a%d" % (dname, a), c, group="projectiles", angles=16)
        elif kind == "muzzle":
            for f in range(3):
                job = {"kind": "muzzle", "size": [w, h], "name": "%s_f%d" % (dname, f), "frame": f}
                c = render_job(job, ramps)
                emit("%s_f%d" % (dname, f), c, group="fx_pickups", period=6)
        elif kind == "bomb_blast":
            for f in range(8):
                job = {"kind": "bomb_blast", "size": [w, h], "name": "%s_f%d" % (dname, f), "frame": f}
                c = render_job(job, ramps)
                emit("%s_f%d" % (dname, f), c, group="fx_pickups", period=16)
        elif kind == "air_simple":
            for fs in frames_spec:
                fname = fs["name"]
                dmg = fs.get("damage", 0)
                job = {"kind": fs.get("subkind", "fighter"), "size": [w, h], "name": fname,
                       "center": d.get("center", [w / 2.0, h * 0.48]),
                       "bank": fs.get("bank", 0), "damage": dmg, "ramps": d.get("ramps", {})}
                c = render_job(job, ramps)
                emit(fname, c, group=group, period=d.get("period", 0))
            if d.get("shadow"):
                job = {"kind": "shadow", "size": [w, h], "name": dname + "_shadow",
                       "shadow_of": dname, "ramps": d.get("ramps", {})}
                sh = render_job(job, ramps)
                emit(dname + "_shadow", sh, shadow=True, group=group)
        elif kind == "heli":
            for f in range(4):
                job = {"kind": "heli", "size": [w, h], "name": "%s_f%d" % (dname, f), "frame": f}
                c = render_job(job, ramps)
                emit("%s_f%d" % (dname, f), c, group="air", period=8)
            job = {"kind": "rotor", "size": [w, h], "name": "%s_rotor_0" % dname, "angle": 0}
            c = render_job(job, ramps)
            emit("%s_rotor_0" % dname, c, group="air", period=8)
            for f in range(1, 4):
                job = {"kind": "rotor", "size": [w, h], "name": "%s_rotor_%d" % (dname, f), "angle": f * 45}
                c = render_job(job, ramps)
                emit("%s_rotor_%d" % (dname, f), c, group="air")
            if d.get("shadow"):
                job = {"kind": "shadow", "size": [w, h], "name": dname + "_shadow",
                       "shadow_of": dname, "ramps": d.get("ramps", {})}
                sh = render_job(job, ramps)
                emit(dname + "_shadow", sh, shadow=True, group=group)
        elif kind == "drone":
            for f in range(4):
                job = {"kind": "drone", "size": [w, h], "name": "%s_spin_%d" % (dname, f), "frame": f}
                c = render_job(job, ramps)
                emit("%s_spin_%d" % (dname, f), c, group="air", period=8)
        elif kind == "turret":
            job = {"kind": "turret_base", "size": [w, h], "name": dname + "_base"}
            c = render_job(job, ramps)
            emit(dname + "_base", c, group="ground")
            for a in range(16):
                bsz = d.get("barrel_size", [16, 28])
                job = {"kind": "turret_barrel", "size": [int(bsz[0]), int(bsz[1])],
                       "name": dname + "_barrel_a%d" % a, "angle": a * 22.5}
                c = render_job(job, ramps)
                emit(dname + "_barrel_a%d" % a, c, group="ground", angles=16)
        elif kind == "aa_battery":
            for f in range(2):
                job = {"kind": "aa_battery", "size": [w, h], "name": "%s_f%d" % (dname, f), "frame": f}
                c = render_job(job, ramps)
                emit("%s_f%d" % (dname, f), c, group="ground", period=10)
        elif kind == "tank":
            for a in range(8):
                job = {"kind": "tank", "size": [w, h], "name": "%s_a%d" % (dname, a), "angle": a * 45}
                c = render_job(job, ramps)
                emit("%s_a%d" % (dname, a), c, group="ground", angles=8)
        elif kind == "gunboat":
            for f in range(2):
                job = {"kind": "gunboat", "size": [w, h], "name": "%s_f%d" % (dname, f), "frame": f}
                c = render_job(job, ramps)
                emit("%s_f%d" % (dname, f), c, group="ground", period=12)
        elif kind == "radar":
            for f in range(4):
                job = {"kind": "radar", "size": [w, h], "name": "%s_a%d" % (dname, f), "angle": f * 45}
                c = render_job(job, ramps)
                emit("%s_a%d" % (dname, f), c, group="ground", angles=4, period=16)
        elif kind == "truck":
            for f, colr in enumerate(d.get("colours", ["ground_khaki", "ground_red"])):
                job = {"kind": "truck", "size": [w, h], "name": "%s_%s" % (dname, colr), "ramp": colr}
                c = render_job(job, ramps)
                emit("%s_%s" % (dname, colr), c, group="ground")
        elif kind == "orb":
            for f in range(2):
                job = {"kind": "orb", "size": [w, h], "name": "%s_f%d" % (dname, f), "frame": f}
                c = render_job(job, ramps)
                emit("%s_f%d" % (dname, f), c, group="projectiles", period=6)
        elif kind == "needle":
            for a in range(16):
                job = {"kind": "needle", "size": [w, h], "name": "%s_a%d" % (dname, a), "angle": a * 22.5}
                c = render_job(job, ramps)
                emit("%s_a%d" % (dname, a), c, group="projectiles", angles=16)
        elif kind == "ring":
            for f in range(2):
                job = {"kind": "ring", "size": [w, h], "name": "%s_f%d" % (dname, f), "frame": f}
                c = render_job(job, ramps)
                emit("%s_f%d" % (dname, f), c, group="projectiles", period=8)
        elif kind == "beam":
            for f in range(2):
                job = {"kind": "beam", "size": [w, h], "name": "%s_f%d" % (dname, f), "angle": 90 if f == 0 else 0, "frame": f}
                c = render_job(job, ramps)
                emit("%s_f%d" % (dname, f), c, group="projectiles", period=10)
        elif kind == "explosion":
            nf = d.get("frames", 6)
            for f in range(nf):
                job = {"kind": "explosion", "size": [w, h], "name": "%s_f%d" % (dname, f), "frame": f}
                c = render_job(job, ramps)
                emit("%s_f%d" % (dname, f), c, group="fx_pickups", period=16)
        elif kind == "fx_smoke":
            for f in range(6):
                job = {"kind": "fx_smoke", "size": [w, h], "name": "%s_f%d" % (dname, f), "frame": f}
                c = render_job(job, ramps)
                emit("%s_f%d" % (dname, f), c, group="fx_pickups", period=12)
        elif kind == "fx_debris":
            for f in range(4):
                job = {"kind": "fx_debris", "size": [w, h], "name": "%s_f%d" % (dname, f), "frame": f}
                c = render_job(job, ramps)
                emit("%s_f%d" % (dname, f), c, group="fx_pickups", period=8)
        elif kind == "fx_hit":
            for f in range(3):
                job = {"kind": "fx_hit", "size": [w, h], "name": "%s_f%d" % (dname, f), "frame": f}
                c = render_job(job, ramps)
                emit("%s_f%d" % (dname, f), c, group="fx_pickups", period=6)
        elif kind == "fx_splash":
            for f in range(6):
                job = {"kind": "fx_splash", "size": [w, h], "name": "%s_f%d" % (dname, f), "frame": f}
                c = render_job(job, ramps)
                emit("%s_f%d" % (dname, f), c, group="fx_pickups", period=12)
        elif kind == "pickup":
            for nm in d.get("names", []):
                for f in range(4):
                    job = {"kind": "pickup", "size": [w, h], "name": "%s_spin_%d" % (nm, f),
                           "frame": f, "ramp": d.get("ramp", "pickup_p")}
                    c = render_job(job, ramps)
                    emit("%s_spin_%d" % (nm, f), c, group="fx_pickups", period=10)
        elif kind == "boss_part":
            bp = d["boss_part"]
            bkind = bp["kind"]
            angles = bp.get("angles", 1)
            dmg_states = bp.get("damage_states", 1)
            if angles > 1:
                for a in range(angles):
                    job = {"kind": "boss_part", "size": [w, h], "name": "%s_%s_a%d" % (dname, bkind, a),
                           "bkind": bkind, "angle": a * (360.0 / angles), "damage": 0}
                    c = render_job(job, ramps)
                    emit("%s_%s_a%d" % (dname, bkind, a), c, group="boss", angles=angles)
            else:
                nf = d.get("frames", 1)
                dmg_states = max(dmg_states, nf)
                for dm in range(dmg_states):
                    job = {"kind": "boss_part", "size": [w, h], "name": "%s_%s_d%d" % (dname, bkind, dm),
                           "bkind": bkind, "damage": dm, "frame": dm}
                    c = render_job(job, ramps)
                    emit("%s_%s_d%d" % (dname, bkind, dm), c, group="boss", angles=angles)

    # ---- atlas
    pack_atlas(all_frames, ATLAS)

    # ---- boss part JSON
    boss_json = {
        "name": "b_bridge_walker",
        "assembled_size": [168, 192],
        "parts": [
            {"name": "body", "sprite": "b_body_body_d0", "pos": [36, 48], "pivot": [48, 48],
             "damage_states": 3, "hit_box": [24, 24, 120, 120]},
            {"name": "arm_l", "sprite": "b_arm_l_arm_l_d0", "pos": [0, 48], "pivot": [28, 48],
             "damage_states": 3, "hit_box": [0, 24, 56, 120]},
            {"name": "arm_r", "sprite": "b_arm_r_arm_r_d0", "pos": [112, 48], "pivot": [28, 48],
             "damage_states": 3, "hit_box": [112, 24, 56, 120]},
            {"name": "turret_l", "sprite": "b_turret_l_turret_l_a0", "pos": [20, 30], "pivot": [18, 18],
             "angles": 16, "hard_points": [{"name": "muzzle", "offset": [0, -18]}],
             "hit_box": [12, 22, 36, 36]},
            {"name": "turret_r", "sprite": "b_turret_r_turret_r_a0", "pos": [112, 30], "pivot": [18, 18],
             "angles": 16, "hard_points": [{"name": "muzzle", "offset": [0, -18]}],
             "hit_box": [104, 22, 36, 36]},
            {"name": "core", "sprite": "b_core_core_d0", "pos": [68, 80], "pivot": [16, 16],
             "damage_states": 1, "hard_points": [{"name": "weakpoint", "offset": [0, 0]}],
             "hit_box": [60, 72, 48, 48]},
        ],
        "hard_points": [
            {"name": "explosion_0", "pos": [48, 60]},
            {"name": "explosion_1", "pos": [120, 60]},
            {"name": "explosion_2", "pos": [84, 132]},
        ],
    }
    (HERE / "b_bridge_walker.json").write_text(json.dumps(boss_json, indent=2) + "\n", encoding="utf-8")

    # ---- registry
    write_registry(entries)

    # ---- header
    boss_parts = []
    for dname, d in designs.items():
        if d.get("kind") == "boss_part":
            bp = d["boss_part"]
            boss_parts.append({"name": dname, "w": int(d["size"][0]), "h": int(d["size"][1]),
                               "angles": bp.get("angles", 1), "damage_states": bp.get("damage_states", 1)})
    write_header(entries, boss_parts)

    # ---- contact sheets (1x and 3x)
    sheet_order = ["air", "ground", "boss", "projectiles", "fx_pickups"]
    for gname in sheet_order:
        contact_sheet(groups[(gname,)] if False else [(gname, groups[gname])],
                      HERE / ("contact_sheet_sprites_%s.png" % gname), scale=1)
        contact_sheet(groups[(gname,)] if False else [(gname, groups[gname])],
                      HERE / ("contact_sheet_sprites_%s_3x.png" % gname), scale=3)

    # ---- animation strips
    for name, c in frames_by_name.items():
        # strips for multi-frame animations: group frames of same base
        pass
    # build strips from frames_by_name by base name
    from collections import OrderedDict
    strips = OrderedDict()
    for name in sorted(frames_by_name.keys()):
        base = re.sub(r"_(f\d+|a\d+|spin_\d+|p\d+|shadow)$", "", name)
        strips.setdefault(base, []).append((name, frames_by_name[name]))
    for base, items in strips.items():
        if len(items) < 2:
            continue
        max_w = max(f.w for _, f in items)
        max_h = max(f.h for _, f in items)
        strip = C(len(items) * (max_w + 4) + 4, max_h + 8)
        strip.fill(30, 30, 30, 255)
        for k, (nm, f) in enumerate(items):
            blit(strip, f, 4 + k * (max_w + 4), 4)
        png_write(ANIM / ("anim_%s.png" % base), strip.w, strip.h, strip.bytes())

    # ---- screen mock
    jt = jungle_tiles()
    write_mock(frames_by_name, jt)

    print("generated %d sprite entries, %d frames" % (len(entries), len(all_frames)))
    return entries


if __name__ == "__main__":
    build()
