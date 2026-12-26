#!/usr/bin/env python3
"""Additive jungle biome tile generator for FLYOVER (card T1b).

Reads games/flyover/tileset.yaml and generates a stand-alone set of
placeholder tiles next to the four shipped biomes.  Nothing here is wired
into the game or into bg_tiles_assets.h: the new tiles only appear in the
registry, atlas, Tiled tileset, C names header and jungle contact sheets.

Standard library only.  All output is a pure function of the YAML spec and
the tile size parameter (integer hashes, no timestamps, no random state).
"""
import json
import math
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_SPEC = HERE / "tileset.yaml"

CORNER_BITS = ("tl", "tr", "br", "bl")


# ---------- tiny deterministic noise helpers (no shared state) ----------

def clamp(v, lo=0.0, hi=1.0):
    return lo if v < lo else hi if v > hi else v


def hash2(x, y, seed):
    h = (x * 374761393 + y * 668265263 + seed * 1442695043) & 0xffffffff
    h = ((h ^ (h >> 13)) * 1274126177) & 0xffffffff
    h = h ^ (h >> 16)
    return (h & 0xffffff) / 16777215.0


def smoothstep(t):
    t = clamp(t)
    return t * t * (3.0 - 2.0 * t)


def pnoise(u, v, px, py, seed):
    iu = math.floor(u)
    fu = u - iu
    iu %= px
    iv = math.floor(v)
    fv = v - iv
    iv %= py
    su = smoothstep(fu)
    sv = smoothstep(fv)
    a = hash2(iu, iv, seed)
    b = hash2((iu + 1) % px, iv, seed)
    c = hash2(iu, (iv + 1) % py, seed)
    d = hash2((iu + 1) % px, (iv + 1) % py, seed)
    ab = a + (b - a) * su
    cd = c + (d - c) * su
    return ab + (cd - ab) * sv


def fbm(u, v, px, py, seed, octaves=2, gain=0.5):
    total = 0.0
    amp = 1.0
    norm = 0.0
    for o in range(octaves):
        f = 1 << o
        total += pnoise(u * f, v * f, px * f, py * f, seed + o * 101) * amp
        norm += amp
        amp *= gain
    return total / norm


def parse_hex(value):
    s = str(value).strip().lstrip("#")
    if len(s) != 6:
        raise ValueError("invalid ramp colour %r" % (value,))
    return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))


def ramp_pick(ramp, tone):
    """Quantise to the material ramp so each material keeps a tiny palette."""
    idx = int(round(clamp(tone) * (len(ramp) - 1)))
    return ramp[idx]


def mix_rgb(a, b, t):
    return (int(a[0] + (b[0] - a[0]) * t + 0.5),
            int(a[1] + (b[1] - a[1]) * t + 0.5),
            int(a[2] + (b[2] - a[2]) * t + 0.5))


# ---------- minimal YAML subset loader for tileset.yaml ----------

def _strip_comment(line):
    out = []
    quote = None
    for ch in line:
        if quote:
            out.append(ch)
            if ch == quote:
                quote = None
        elif ch in ("'", '"'):
            quote = ch
            out.append(ch)
        elif ch == "#":
            break
        else:
            out.append(ch)
    return "".join(out).rstrip()


def _parse_scalar(text):
    s = text.strip()
    if s.startswith("[") and s.endswith("]"):
        inner = s[1:-1].strip()
        if not inner:
            return []
        return [_parse_scalar(part) for part in inner.split(",")]
    if len(s) >= 2 and s[0] == s[-1] and s[0] in ("'", '"'):
        return s[1:-1]
    try:
        return int(s)
    except ValueError:
        return s


def _parse_block(lines, pos, indent):
    if pos >= len(lines):
        return {}, pos
    is_list = lines[pos][1].startswith("- ")
    container = [] if is_list else {}
    while pos < len(lines):
        ind, text = lines[pos]
        if ind < indent:
            break
        if ind > indent:
            raise ValueError("unexpected indentation in tileset.yaml: %r" % text)
        if is_list:
            if not text.startswith("- "):
                raise ValueError("mixed list/map in tileset.yaml: %r" % text)
            item = text[2:].strip()
            if not item:
                val, pos = _parse_block(lines, pos + 1, indent + 2)
                container.append(val)
                continue
            if ":" in item and not item.startswith("[") and not item.startswith('"'):
                key, rest = item.split(":", 1)
                val = {key.strip(): _parse_scalar(rest)}
                pos += 1
                # simple nested map item (not needed by current spec)
                container.append(val)
                continue
            container.append(_parse_scalar(item))
            pos += 1
        else:
            if text.startswith("- "):
                break
            if ":" not in text:
                raise ValueError("expected key: value in tileset.yaml: %r" % text)
            key, rest = text.split(":", 1)
            key = key.strip()
            rest = rest.strip()
            pos += 1
            if rest:
                container[key] = _parse_scalar(rest)
            else:
                if pos < len(lines) and lines[pos][0] > indent:
                    val, pos = _parse_block(lines, pos, lines[pos][0])
                    container[key] = val
                else:
                    container[key] = {}
    return container, pos


def load_spec(path=None):
    path = Path(path) if path is not None else DEFAULT_SPEC
    raw_lines = path.read_text(encoding="utf-8").splitlines()
    lines = []
    for raw in raw_lines:
        text = _strip_comment(raw)
        if not text.strip():
            continue
        indent = len(text) - len(text.lstrip(" "))
        lines.append((indent, text.strip()))
    if not lines:
        return {}
    obj, pos = _parse_block(lines, 0, 0)
    if pos != len(lines):
        raise ValueError("could not parse all of %s" % path)
    if not isinstance(obj, dict):
        raise ValueError("%s must contain a top-level mapping" % path)
    return obj


# ---------- material texture recipes ----------

TAU = math.tau


def recipe_tone(recipe, x, y, ts, seed):
    u = (x + 0.5) / ts
    v = (y + 0.5) / ts
    if recipe == "water":
        n = fbm(u, v, 2, 2, seed, 2)
        wave = 0.5 + 0.5 * math.sin(TAU * (v * 2.0 + 0.18 * math.sin(u * TAU) + n * 0.55))
        return 0.20 + 0.50 * n + 0.30 * (wave - 0.5)
    if recipe == "water_anim":
        return 0.50
    if recipe == "sand":
        n = fbm(u, v, 4, 4, seed, 2)
        ripple = 0.5 + 0.5 * math.sin(TAU * (u * 3.0 + v * 2.0) + n * 2.4)
        return 0.34 + 0.32 * n + 0.16 * (ripple - 0.5)
    if recipe == "grass":
        n = fbm(u, v, 4, 4, seed, 2)
        blade = hash2(x, y, seed + 5)
        return 0.26 + 0.42 * n + 0.16 * (blade - 0.5)
    if recipe == "jungle_floor":
        n = fbm(u, v, 3, 3, seed, 2)
        speck = hash2(x, y, seed + 9)
        return 0.14 + 0.46 * n + 0.14 * (speck - 0.5)
    if recipe == "asphalt":
        n = fbm(u, v, 8, 8, seed, 1)
        speck = hash2(x, y, seed + 3)
        return 0.34 + 0.28 * n + 0.20 * (speck - 0.5)
    if recipe == "sidewalk_curb":
        n = fbm(u, v, 4, 4, seed, 1)
        seam = (x % max(4, ts // 2) == 0) or (y % max(4, ts // 2) == 0)
        curb = y >= ts - max(2, ts // 8)
        rim = (x == 0 or y == 0)
        tone = 0.56 + 0.16 * (n - 0.5)
        if seam:
            tone -= 0.24
        if curb:
            tone -= 0.20
        if rim:
            tone += 0.24
        return tone
    if recipe == "concrete":
        n = fbm(u, v, 4, 4, seed, 2)
        stain = fbm(u, v, 2, 2, seed + 7, 1)
        line = (y % max(4, ts // 4) == 0)
        rim = (x == 0 or y == 0)
        tone = 0.46 + 0.24 * (n - 0.5) + 0.16 * (stain - 0.5)
        if line:
            tone -= 0.12
        if rim:
            tone += 0.22
        return tone
    if recipe == "roof_tiles":
        row = y // max(2, ts // 4)
        gx = (x + (row % 2) * max(1, ts // 8)) % max(2, ts // 4)
        gy = y % max(2, ts // 4)
        n = fbm(u, v, 4, 4, seed, 1)
        seam = (gx == 0 or gy == 0)
        tone = 0.30 + 0.34 * n + 0.16 * (1.0 - gy / float(max(3, ts // 4)))
        if seam:
            tone -= 0.22
        if x == 0 or y == 0:
            tone += 0.22
        if x == ts - 1 or y == ts - 1:
            tone -= 0.18
        return tone
    if recipe == "roof_metal":
        period = max(2, ts // 4)
        gx = x % period
        n = fbm(u, v, 4, 4, seed, 1)
        speck = hash2(x, y, seed + 11)
        tone = 0.36 + 0.24 * n + 0.16 * (speck - 0.5)
        if gx == 1:
            tone += 0.24
        elif gx == period - 1:
            tone -= 0.26
        if x == 0 or y == 0:
            tone += 0.20
        if x == ts - 1 or y == ts - 1:
            tone -= 0.18
        return tone
    if recipe == "roof_shingle":
        row = y // max(2, ts // 4)
        gx = (x + (row % 2) * max(1, ts // 8)) % max(2, ts // 4)
        gy = y % max(2, ts // 4)
        n = fbm(u, v, 4, 4, seed, 1)
        seam = (gx == 0 or gy == 0)
        tone = 0.28 + 0.32 * n + 0.18 * (1.0 - gy / float(max(3, ts // 4)))
        if seam:
            tone -= 0.20
        if x == 0 or y == 0:
            tone += 0.22
        if x == ts - 1 or y == ts - 1:
            tone -= 0.18
        return tone
    if recipe == "wall_windows":
        n = fbm(u, v, 4, 4, seed, 2)
        tone = 0.42 + 0.30 * n
        win_x = (4 <= x < 12) or (20 <= x < 28) if ts >= 16 else (2 <= x < 5 or 7 <= x < 10)
        win_y = ((4 <= y < 11) or (19 <= y < 26)) if ts >= 16 else ((2 <= y < 5) or (7 <= y < 10))
        if win_x and win_y:
            frame = (x in (4, 11, 20, 27) or y in (4, 10, 19, 25)) if ts >= 16 else True
            mullion = (x in (8, 24)) if ts >= 16 else False
            if frame or mullion:
                return 0.86
            lit = hash2(x // max(1, ts // 8), y // max(1, ts // 4), seed + 41) > 0.78
            if lit:
                return 0.72
            return 0.08 + 0.10 * n
        if (y in (11, 26) if ts >= 16 else y in (5, 10)) and win_x:
            return 0.18
        if x == 0 or y == 0:
            tone += 0.20
        if x == ts - 1 or y == ts - 1:
            tone -= 0.16
        return tone
    if recipe == "wall_south_slats":
        n = fbm(u, v, 4, 4, seed, 1)
        slat = x % 3
        tone = 0.18 + 0.28 * n
        if slat == 1:
            tone += 0.16
        elif slat == 0:
            tone -= 0.12
        if x == 0 or y == 0:
            tone += 0.24
        if y >= ts - max(1, ts // 16):
            tone -= 0.16
        return tone
    raise ValueError("unknown tile recipe %r" % recipe)


class MaterialRenderer:
    """Common seamless base + variant texture for one material."""

    def __init__(self, ts, name, cfg, seed):
        self.ts = ts
        self.name = name
        self.cfg = cfg
        self.recipe = cfg["recipe"]
        self.ramp = [parse_hex(c) for c in cfg["ramp"]]
        self.seed = seed
        self.common = self._render_field(seed)
        self.edge_rgb = self._make_edges()

    def _pixel(self, x, y, seed):
        return ramp_pick(self.ramp, recipe_tone(self.recipe, x, y, self.ts, seed))

    def _render_field(self, seed):
        ts = self.ts
        buf = bytearray(ts * ts * 3)
        for y in range(ts):
            for x in range(ts):
                r, g, b = self._pixel(x, y, seed)
                i = (y * ts + x) * 3
                buf[i] = r
                buf[i + 1] = g
                buf[i + 2] = b
        return bytes(buf)

    def _make_edges(self):
        ts = self.ts
        return [self._pixel(along, 0, self.seed) for along in range(ts)]

    def variant(self, variant):
        ts = self.ts
        vseed = self.seed + 1000 + variant * 137
        out = bytearray(ts * ts * 4)
        common = self.common
        for y in range(ts):
            d_y = min(y, ts - 1 - y)
            for x in range(ts):
                d = min(x, ts - 1 - x, d_y)
                i3 = (y * ts + x) * 3
                i4 = (y * ts + x) * 4
                if d == 0:
                    r, g, b = common[i3], common[i3 + 1], common[i3 + 2]
                else:
                    vr, vg, vb = self._pixel(x, y, vseed)
                    w = clamp(d / 2.0)
                    r = int(common[i3] + (vr - common[i3]) * w + 0.5)
                    g = int(common[i3 + 1] + (vg - common[i3 + 1]) * w + 0.5)
                    b = int(common[i3 + 2] + (vb - common[i3 + 2]) * w + 0.5)
                out[i4] = r
                out[i4 + 1] = g
                out[i4 + 2] = b
                out[i4 + 3] = 255
        # Exact shared edge profile across all variants and sides: left/right
        # depend on y, top/bottom depend on x.
        for y in range(ts):
            er, eg, eb = self.edge_rgb[y]
            for x in (0, ts - 1):
                i = (y * ts + x) * 4
                out[i:i + 4] = bytes((er, eg, eb, 255))
        for x in range(ts):
            er, eg, eb = self.edge_rgb[x]
            for y in (0, ts - 1):
                i = (y * ts + x) * 4
                out[i:i + 4] = bytes((er, eg, eb, 255))
        return bytes(out)


# ---------- hash-selected variants and low-frequency tone map ----------

MATERIAL_SEEDS = {
    "water": 1100, "sand": 1200, "grass": 1300, "jungle_floor": 1400,
    "asphalt": 1500, "sidewalk": 1600, "concrete": 1700,
    "roof_a": 1800, "roof_b": 1900, "roof_c": 2000,
    "wall_face": 2100, "wall_south": 2200,
}


def tone_map(material, x, y):
    """Smooth low-frequency tone in [0,1] for a material at tile coords."""
    seed = MATERIAL_SEEDS.get(material, 2300)
    return fbm((x + 0.5) / 6.0, (y + 0.5) / 6.0, 4, 4, seed + 17, 2)


def pick_variant(material, x, y, count=None, variant_counts=None):
    """Deterministic coordinate-hash + low-frequency tone selection."""
    if count is None:
        if variant_counts is None or material not in variant_counts:
            raise ValueError("variant count needed for %r" % material)
        count = variant_counts[material]
    if count <= 1:
        return 0
    seed = MATERIAL_SEEDS.get(material, 2300)
    h = hash2(x, y, seed)
    tone = tone_map(material, x, y)
    return int(clamp(0.65 * h + 0.35 * tone) * count) % count


# ---------- corner-based Wang transitions ----------

def _corner_bits(mask):
    # bit 0 TL, bit 1 TR, bit 2 BR, bit 3 BL
    return (
        1 if (mask & 1) else 0,
        1 if (mask & 2) else 0,
        1 if (mask & 4) else 0,
        1 if (mask & 8) else 0,
    )


def _edge_high(a, b, along, ts, seed):
    t = (along + 0.5) / ts
    base = a * (1.0 - t) + b * t
    n = fbm((along + 0.5) / (ts * 1.0), 0.37, 3, 1, seed, 2) - 0.5
    return (base + n * 0.36) > 0.5


def render_wang_tile(ts, low_mat, high_mat, mask, pair_seed, pair_index):
    """One corner Wang transition tile; edges depend only on corner bits."""
    tl, tr, br, bl = _corner_bits(mask)
    low = low_mat.common
    high = high_mat.common
    edge_seed = pair_seed + 53
    tseed = pair_seed + 900 + mask * 19
    warp_seed = pair_seed + 7
    out = bytearray(ts * ts * 4)
    for y in range(ts):
        v = (y + 0.5) / ts
        for x in range(ts):
            u = (x + 0.5) / ts
            i3 = (y * ts + x) * 3
            i4 = (y * ts + x) * 4
            if x == 0 or x == ts - 1 or y == 0 or y == ts - 1:
                if x == 0 and y == 0:
                    is_high = bool(tl)
                elif x == ts - 1 and y == 0:
                    is_high = bool(tr)
                elif x == ts - 1 and y == ts - 1:
                    is_high = bool(br)
                elif x == 0 and y == ts - 1:
                    is_high = bool(bl)
                elif y == 0:
                    is_high = _edge_high(tl, tr, x, ts, edge_seed)
                elif y == ts - 1:
                    is_high = _edge_high(bl, br, x, ts, edge_seed)
                elif x == 0:
                    is_high = _edge_high(tl, bl, y, ts, edge_seed)
                else:
                    is_high = _edge_high(tr, br, y, ts, edge_seed)
                if is_high:
                    er, eg, eb = high_mat.edge_rgb[y if x in (0, ts - 1) else x]
                else:
                    er, eg, eb = low_mat.edge_rgb[y if x in (0, ts - 1) else x]
                out[i4] = er
                out[i4 + 1] = eg
                out[i4 + 2] = eb
                out[i4 + 3] = 255
                continue
            # warped bilinear corner field + low-frequency boundary noise
            wx = fbm(u, v, 2, 2, warp_seed, 2) - 0.5
            wy = fbm(u, v, 2, 2, warp_seed + 17, 2) - 0.5
            uu = clamp(u + 0.20 * wx)
            vv = clamp(v + 0.20 * wy)
            field = (tl * (1 - uu) * (1 - vv) + tr * uu * (1 - vv) +
                     br * uu * vv + bl * (1 - uu) * vv)
            field += 0.18 * (fbm(u, v, 3, 3, warp_seed + 31, 2) - 0.5)
            is_high = field > 0.5
            base = high if is_high else low
            delta = int((hash2(x, y, tseed) - 0.5) * 14)
            out[i4] = max(0, min(255, base[i3] + delta))
            out[i4 + 1] = max(0, min(255, base[i3 + 1] + delta))
            out[i4 + 2] = max(0, min(255, base[i3 + 2] + delta))
            out[i4 + 3] = 255
    return bytes(out)


def wang_id_for_mask(mask, low_color=1, high_color=2):
    # Tiled corner order: TL, TR, BR, BL; each corner is colour,edge.
    bits = _corner_bits(mask)
    return ",".join("%d,0" % (high_color if b else low_color) for b in bits)


# ---------- hero and animated tiles ----------

def _put_px(buf, size, x, y, rgba):
    if 0 <= x < size and 0 <= y < size:
        i = (y * size + x) * 4
        buf[i:i + 4] = bytes(rgba)


def _fill_rect(buf, size, x0, y0, x1, y1, rgba):
    for y in range(max(0, int(y0)), min(size, int(y1))):
        for x in range(max(0, int(x0)), min(size, int(x1))):
            _put_px(buf, size, x, y, rgba)


def render_hero_tower(ts, units, specs):
    """Top-down/oblique 128x128-style tower placeholder with alpha."""
    w = units[0] * ts
    h = units[1] * ts
    size = max(w, h)
    buf = bytearray(w * h * 4)
    if w != h:
        # simple non-square support: draw into square and crop rows
        pass
    concrete = [parse_hex(c) for c in specs["materials"]["concrete"]["ramp"]]
    roof = [parse_hex(c) for c in specs["materials"]["roof_b"]["ramp"]]
    south = [parse_hex(c) for c in specs["materials"]["wall_south"]["ramp"]]
    wall = [parse_hex(c) for c in specs["materials"]["wall_face"]["ramp"]]
    s = w / 128.0

    def R(x0, y0, x1, y1):
        return (int(x0 * s), int(y0 * s), int(x1 * s), int(y1 * s))

    # baked soft shadow, cast down-right only (one light direction)
    for dy, alpha in ((10, 46), (7, 78)):
        x0, y0, x1, y1 = R(18 + dy, 24 + dy, 118 + dy, 122 + dy)
        _fill_rect(buf, w, x0, y0, x1, y1, (18, 22, 20, alpha))
    # main body
    x0, y0, x1, y1 = R(16, 20, 112, 118)
    _fill_rect(buf, w, x0, y0, x1, y1, (concrete[1][0], concrete[1][1], concrete[1][2], 255))
    # upper wall face with two window rows
    wx0, wy0, wx1, wy1 = R(18, 48, 110, 86)
    _fill_rect(buf, w, wx0, wy0, wx1, wy1, (wall[3][0], wall[3][1], wall[3][2], 255))
    # dark slatted south wall
    sx0, sy0, sx1, sy1 = R(18, 86, 110, 116)
    _fill_rect(buf, w, sx0, sy0, sx1, sy1, (south[1][0], south[1][1], south[1][2], 255))
    slat_w = max(1, int(round(3 * s)))
    for x in range(sx0, sx1):
        if (x - sx0) % (slat_w * 2) == 0:
            _fill_rect(buf, w, x, sy0, min(sx1, x + 1), sy1, (south[0][0], south[0][1], south[0][2], 255))
        elif (x - sx0) % (slat_w * 2) == 1:
            _fill_rect(buf, w, x, sy0, min(sx1, x + 1), sy1, (south[2][0], south[2][1], south[2][2], 255))
    # windows on wall face
    if s >= 0.5:
        for row_y in (54, 68):
            for col_x in (26, 50, 76, 96):
                gx0, gy0, gx1, gy1 = R(col_x, row_y, col_x + 10, row_y + 10)
                _fill_rect(buf, w, gx0, gy0, gx1, gy1, (wall[0][0], wall[0][1], wall[0][2], 255))
                _fill_rect(buf, w, gx0, gy0, gx1, gy0 + 1, (wall[4][0], wall[4][1], wall[4][2], 255))
                _fill_rect(buf, w, gx0, gy0, gx0 + 1, gy1, (wall[4][0], wall[4][1], wall[4][2], 255))
                _fill_rect(buf, w, gx0, gy1 - 1, gx1, gy1, (wall[1][0], wall[1][1], wall[1][2], 255))
    # saturated roof top with 1px light rim top/left and dark right/bottom
    rx0, ry0, rx1, ry1 = R(12, 12, 116, 50)
    _fill_rect(buf, w, rx0, ry0, rx1, ry1, (roof[2][0], roof[2][1], roof[2][2], 255))
    seam_gap = max(2, int(round(8 * s)))
    for x in range(rx0, rx1):
        if (x - rx0) % seam_gap == 0:
            _fill_rect(buf, w, x, ry0, x + 1, ry1, (roof[1][0], roof[1][1], roof[1][2], 255))
        elif (x - rx0) % seam_gap == 1:
            _fill_rect(buf, w, x, ry0, x + 1, ry1, (roof[4][0], roof[4][1], roof[4][2], 255))
    _fill_rect(buf, w, rx0, ry0, rx1, ry0 + 1, (roof[4][0], roof[4][1], roof[4][2], 255))
    _fill_rect(buf, w, rx0, ry0, rx0 + 1, ry1, (roof[4][0], roof[4][1], roof[4][2], 255))
    _fill_rect(buf, w, rx0, ry1 - 1, rx1, ry1, (roof[0][0], roof[0][1], roof[0][2], 255))
    _fill_rect(buf, w, rx1 - 1, ry0, rx1, ry1, (roof[0][0], roof[0][1], roof[0][2], 255))
    # 1px light rim top/left and shadow bottom/right on the body
    _fill_rect(buf, w, x0, y0, x1, y0 + 1, (concrete[4][0], concrete[4][1], concrete[4][2], 255))
    _fill_rect(buf, w, x0, y0, x0 + 1, y1, (concrete[4][0], concrete[4][1], concrete[4][2], 255))
    _fill_rect(buf, w, x0, y1 - 1, x1, y1, (concrete[0][0], concrete[0][1], concrete[0][2], 255))
    _fill_rect(buf, w, x1 - 1, y0, x1, y1, (concrete[0][0], concrete[0][1], concrete[0][2], 255))
    if w != h:
        out = bytearray(w * h * 4)
        for y in range(h):
            out[y * w * 4:(y + 1) * w * 4] = buf[y * size * 4:(y + 1) * size * 4]
        buf = out
    return bytes(buf)


def render_water_frame(ts, frame, frame_count, ramp, seed):
    out = bytearray(ts * ts * 4)
    phase = frame / float(frame_count)
    for y in range(ts):
        v = (y + 0.5) / ts
        for x in range(ts):
            u = (x + 0.5) / ts
            n = fbm(u, v, 2, 2, seed + 77, 2)
            wave = 0.5 + 0.5 * math.sin(TAU * (v * 2.0 + phase + 0.18 * math.sin(u * TAU)))
            tone = 0.18 + 0.48 * n + 0.34 * (wave - 0.5)
            r, g, b = ramp_pick(ramp, tone)
            i = (y * ts + x) * 4
            out[i] = r
            out[i + 1] = g
            out[i + 2] = b
            out[i + 3] = 255
    return bytes(out)


# ---------- the additive jungle tile set ----------

def _validate_spec(spec):
    for key in ("biome", "tile_size", "hierarchy", "materials",
                "hero_tiles", "animated_tiles"):
        if key not in spec:
            raise ValueError("tileset.yaml: missing %s" % key)
    mats = spec["materials"]
    if not isinstance(mats, dict) or not mats:
        raise ValueError("tileset.yaml: materials must be a mapping")
    hierarchy = spec["hierarchy"]
    if not isinstance(hierarchy, list) or len(hierarchy) < 2:
        raise ValueError("tileset.yaml: hierarchy must list at least two materials")
    for name in hierarchy:
        if name not in mats:
            raise ValueError("tileset.yaml: hierarchy material %r is not defined" % name)
    for name, cfg in mats.items():
        ramp = cfg.get("ramp")
        if not isinstance(ramp, list) or not (3 <= len(ramp) <= 5):
            raise ValueError("tileset.yaml: %s ramp must have 3-5 tones" % name)
        for c in ramp:
            parse_hex(c)
        variants = cfg.get("variants")
        if not isinstance(variants, int) or not (4 <= variants <= 6):
            raise ValueError("tileset.yaml: %s variants must be 4-6" % name)
        if "recipe" not in cfg:
            raise ValueError("tileset.yaml: %s has no recipe" % name)
    pairs = spec.get("wang_pairs", [])
    for pair in pairs:
        if not isinstance(pair, list) or len(pair) != 2:
            raise ValueError("tileset.yaml: wang_pairs items must be [low, high]")
        if pair[0] not in mats or pair[1] not in mats:
            raise ValueError("tileset.yaml: unknown Wang pair %r" % (pair,))
        if pair[0] not in hierarchy or pair[1] not in hierarchy:
            raise ValueError("tileset.yaml: Wang pair %r not in hierarchy" % (pair,))
        if abs(hierarchy.index(pair[0]) - hierarchy.index(pair[1])) != 1:
            raise ValueError("tileset.yaml: Wang pair %r not adjacent" % (pair,))


def generate_jungle(ts, spec_path=None):
    """Generate all additive jungle tiles for base tile size ts."""
    spec = load_spec(spec_path)
    _validate_spec(spec)
    mat_names = list(spec["materials"].keys())
    renderers = {}
    for idx, name in enumerate(mat_names):
        seed = MATERIAL_SEEDS.get(name, 2300 + idx * 97)
        renderers[name] = MaterialRenderer(ts, name, spec["materials"][name], seed)

    entries = []
    material_entries = {}
    for name in mat_names:
        cfg = spec["materials"][name]
        renderer = renderers[name]
        names = []
        for v in range(cfg["variants"]):
            tname = "jungle_%s_v%d" % (name, v)
            meta = {
                "name": tname, "biome": "jungle", "layer": "ground",
                "material": name, "mask": 0, "variant": v,
                "alpha_class": "opaque", "family": cfg.get("family", "ground"),
                "recipe": cfg["recipe"], "kind": "material",
                "width": ts, "height": ts,
                "width_cells": 1, "height_cells": 1,
            }
            entries.append({"name": tname, "meta": meta,
                            "data": renderer.variant(v)})
            names.append(tname)
        material_entries[name] = names

    wang_ctx = []
    wang_sets = []
    for pidx, pair in enumerate(spec.get("wang_pairs", [])):
        low, high = pair[0], pair[1]
        pair_name = "jungle_%s_%s" % (low, high)
        pair_seed = 7000 + pidx * 131
        tiles = {}
        tsx_tiles = []
        for mask in range(16):
            tname = "%s_w%02x" % (pair_name, mask)
            data = render_wang_tile(ts, renderers[low], renderers[high],
                                    mask, pair_seed, pidx)
            meta = {
                "name": tname, "biome": "jungle", "layer": "ground",
                "material": "%s_%s" % (low, high), "mask": mask, "variant": 0,
                "alpha_class": "opaque", "family": "transition",
                "recipe": "wang", "kind": "wang",
                "width": ts, "height": ts,
                "width_cells": 1, "height_cells": 1,
                "wang_pair": pair_name, "wang_low": low, "wang_high": high,
            }
            entries.append({"name": tname, "meta": meta, "data": data})
            tiles[mask] = tname
            tsx_tiles.append({"tile": tname, "mask": mask,
                              "wangid": wang_id_for_mask(mask)})
        low_ramp = [parse_hex(c) for c in spec["materials"][low]["ramp"]]
        high_ramp = [parse_hex(c) for c in spec["materials"][high]["ramp"]]
        wang_ctx.append({
            "name": pair_name, "low": low, "high": high,
            "tiles": tiles,
        })
        wang_sets.append({
            "name": pair_name, "low": low, "high": high,
            "low_color": "#%02x%02x%02x" % low_ramp[1],
            "high_color": "#%02x%02x%02x" % high_ramp[2],
            "tiles": tsx_tiles,
        })

    hero_ctx = []
    for key, cfg in spec["hero_tiles"].items():
        units = cfg.get("units")
        if (not isinstance(units, list) or len(units) != 2 or
                any(not isinstance(u, int) or u < 1 for u in units)):
            raise ValueError("tileset.yaml: hero %s units must be [w, h]" % key)
        hname = "jungle_hero_%s" % key
        w = units[0] * ts
        h = units[1] * ts
        if cfg.get("recipe") == "tower_placeholder":
            data = render_hero_tower(ts, units, spec)
        else:
            raise ValueError("tileset.yaml: unknown hero recipe %r" %
                             cfg.get("recipe"))
        meta = {
            "name": hname, "biome": "jungle", "layer": "tall",
            "material": cfg.get("material", "concrete"), "mask": 0,
            "variant": 0, "alpha_class": "alpha", "family": "hero",
            "recipe": cfg.get("recipe"), "kind": "hero",
            "width": w, "height": h,
            "width_cells": units[0], "height_cells": units[1],
        }
        entries.append({"name": hname, "meta": meta, "data": data})
        hero_ctx.append({"name": hname, "units": list(units),
                         "width": w, "height": h})

    anim_ctx = []
    for key, cfg in spec["animated_tiles"].items():
        mat = cfg.get("material")
        if mat not in renderers:
            raise ValueError("tileset.yaml: animated %s unknown material %r" %
                             (key, mat))
        nframes = cfg.get("frames")
        period = cfg.get("period")
        if not isinstance(nframes, int) or nframes < 1:
            raise ValueError("tileset.yaml: animated %s bad frames" % key)
        if not isinstance(period, int) or period < 1:
            raise ValueError("tileset.yaml: animated %s bad period" % key)
        aname = "jungle_%s_anim" % key
        ramp = [parse_hex(c) for c in spec["materials"][mat]["ramp"]]
        frames = []
        for fi in range(nframes):
            fname = "%s_f%d" % (aname, fi)
            data = render_water_frame(ts, fi, nframes, ramp,
                                      MATERIAL_SEEDS.get(mat, 2300))
            meta = {
                "name": fname, "biome": "jungle", "layer": "ground",
                "material": mat, "mask": 0, "variant": fi,
                "alpha_class": "opaque", "family": "animated",
                "recipe": cfg.get("recipe", "water_anim"), "kind": "animated",
                "width": ts, "height": ts,
                "width_cells": 1, "height_cells": 1,
                "animation": aname, "frame_index": fi, "period": period,
            }
            entries.append({"name": fname, "meta": meta, "data": data})
            frames.append(fname)
        anim_ctx.append({"name": aname, "frames": frames,
                         "period": period, "material": mat})

    seen = set()
    for e in entries:
        if e["name"] in seen:
            raise ValueError("duplicate jungle tile name %s" % e["name"])
        seen.add(e["name"])

    # Keep multi-cell hero tiles last so every 1x1 tile's id maps directly
    # to its atlas cell and the hero starts on its own aligned grid cell.
    entries = ([e for e in entries if e["meta"].get("kind") in ("material", "wang")] +
               [e for e in entries if e["meta"].get("kind") == "animated"] +
               [e for e in entries if e["meta"].get("kind") == "hero"])

    sets = {
        "hero_tiles": [{
            "name": h["name"], "width": h["width"], "height": h["height"],
            "width_cells": h["units"][0], "height_cells": h["units"][1],
        } for h in hero_ctx],
        "animated_tiles": [{
            "name": a["name"], "frames": list(a["frames"]),
            "period": a["period"],
        } for a in anim_ctx],
    }
    context = {
        "spec": spec, "mat_names": mat_names,
        "material_entries": material_entries, "wang": wang_ctx,
        "heroes": hero_ctx, "animations": anim_ctx,
    }
    return {
        "entries": entries,
        "sets": sets,
        "wang_sets": wang_sets,
        "context": context,
    }


# ---------- contact sheets and terrain painter ----------

CHECKER_A = (44, 46, 53)
CHECKER_B = (34, 36, 42)
SHEET_BG = (22, 23, 27)


def _entry_data(result):
    return {e["name"]: e["data"] for e in result["entries"]}


def _fill_checker(buf, width, height, cell=8):
    for y in range(height):
        for x in range(width):
            c = CHECKER_A if (((x // cell) + (y // cell)) & 1) else CHECKER_B
            i = (y * width + x) * 4
            buf[i] = c[0]
            buf[i + 1] = c[1]
            buf[i + 2] = c[2]
            buf[i + 3] = 255


def _composite_rect(buf, width, ox, oy, src, sw, sh, composite_alpha=False):
    for y in range(sh):
        for x in range(sw):
            si = (y * sw + x) * 4
            r, g, b, a = src[si:si + 4]
            di = ((oy + y) * width + (ox + x)) * 4
            if a == 255 or not composite_alpha:
                buf[di] = r
                buf[di + 1] = g
                buf[di + 2] = b
                buf[di + 3] = 255
            elif a:
                br, bg, bb = buf[di], buf[di + 1], buf[di + 2]
                buf[di] = (r * a + br * (255 - a) + 127) // 255
                buf[di + 1] = (g * a + bg * (255 - a) + 127) // 255
                buf[di + 2] = (b * a + bb * (255 - a) + 127) // 255
                buf[di + 3] = 255


def make_materials_sheet(ts, result):
    ctx = result["context"]
    spec = ctx["spec"]
    mats = ctx["mat_names"]
    data = _entry_data(result)
    block = 8 * ts
    gap = 4
    cols = 4
    rows = (len(mats) + cols - 1) // cols
    width = cols * block + (cols + 1) * gap
    height = rows * block + (rows + 1) * gap
    buf = bytearray(bytes((SHEET_BG[0], SHEET_BG[1], SHEET_BG[2], 255)) *
                    (width * height))
    for mi, mat in enumerate(mats):
        bx = gap + (mi % cols) * (block + gap)
        by = gap + (mi // cols) * (block + gap)
        names = ctx["material_entries"][mat]
        count = len(names)
        for cy in range(8):
            for cx in range(8):
                ci = cy * 8 + cx
                if ci < count:
                    v = ci
                else:
                    v = pick_variant(mat, cx, cy, count=count)
                tile = data[names[v]]
                _composite_rect(buf, width, bx + cx * ts, by + cy * ts,
                                tile, ts, ts)
    return width, height, bytes(buf)


def make_wang_sheet(ts, result):
    ctx = result["context"]
    data = _entry_data(result)
    pairs = ctx["wang"]
    gap = 2
    cols = 16
    rows = len(pairs)
    width = cols * ts + (cols + 1) * gap
    height = max(1, rows) * ts + (rows + 1) * gap
    buf = bytearray(bytes((SHEET_BG[0], SHEET_BG[1], SHEET_BG[2], 255)) *
                    (width * height))
    for pi, pair in enumerate(pairs):
        for mask in range(16):
            tile = data[pair["tiles"][mask]]
            ox = gap + mask * (ts + gap)
            oy = gap + pi * (ts + gap)
            _composite_rect(buf, width, ox, oy, tile, ts, ts)
    return width, height, bytes(buf)


def make_hero_anim_sheet(ts, result):
    ctx = result["context"]
    data = _entry_data(result)
    heroes = ctx["heroes"]
    anims = ctx["animations"]
    gap = 4
    hero = heroes[0] if heroes else None
    frames = []
    for a in anims:
        for fname in a["frames"]:
            frames.append(fname)
    hero_w = hero["width"] if hero else 0
    hero_h = hero["height"] if hero else 0
    frames_w = len(frames) * ts + max(0, len(frames) - 1) * gap
    width = gap + hero_w + (2 * gap if hero and frames else 0) + frames_w + gap
    body_h = max(hero_h, ts if frames else 0)
    height = gap + body_h + gap
    width = max(width, gap * 2 + ts)
    height = max(height, gap * 2 + ts)
    buf = bytearray(width * height * 4)
    _fill_checker(buf, width, height)
    if hero:
        _composite_rect(buf, width, gap, gap, data[hero["name"]],
                        hero_w, hero_h, composite_alpha=True)
    fx = gap + hero_w + (2 * gap if hero else 0)
    fy = gap + (body_h - ts) // 2
    for fname in frames:
        _composite_rect(buf, width, fx, fy, data[fname], ts, ts)
        fx += ts + gap
    return width, height, bytes(buf)


def _river_center(fy):
    return 4.1 + 1.1 * math.sin(fy * 0.55 + 0.4)


def terrain_rank(fx, fy):
    """Continuous terrain field: 0 water, 1 sand, 2 grass, 3 jungle floor."""
    d = abs(fx - _river_center(fy))
    if d < 2.05:
        return 0
    if d < 3.05:
        return 1
    if d < 5.0:
        return 2
    return 3


PLACEMENT_W = 20
PLACEMENT_H = 12


def paint_placement(ts, result):
    """Simple deterministic 20x12 terrain painter exercising the tile set."""
    ctx = result["context"]
    spec = ctx["spec"]
    data = _entry_data(result)
    mats = spec["materials"]
    counts = {m: cfg["variants"] for m, cfg in mats.items()}
    pairs = {}
    for p in ctx["wang"]:
        pairs[(p["low"], p["high"])] = p
    hierarchy = spec["hierarchy"]
    rank_to_mat = {i: name for i, name in enumerate(hierarchy)}

    grid_names = [[None] * PLACEMENT_W for _ in range(PLACEMENT_H)]

    def material_tile(mat, gx, gy):
        names = ctx["material_entries"][mat]
        v = pick_variant(mat, gx, gy, count=len(names))
        return names[v]

    for gy in range(PLACEMENT_H):
        for gx in range(PLACEMENT_W):
            # town overlay: 4-tile avenue, 2-tile side street, two blocks
            if gx >= 9:
                in_avenue = 9 <= gx <= 12
                in_street = 5 <= gy <= 6
                top_block = 13 <= gx <= 19 and 0 <= gy <= 4
                bot_block = 13 <= gx <= 19 and 7 <= gy <= 11
                if in_avenue or in_street:
                    grid_names[gy][gx] = material_tile("asphalt", gx, gy)
                    continue
                if top_block:
                    if gx == 19 or gy == 4:
                        grid_names[gy][gx] = material_tile("sidewalk", gx, gy)
                    elif gy in (0, 1):
                        grid_names[gy][gx] = material_tile("roof_a", gx, gy)
                    elif gy == 2:
                        grid_names[gy][gx] = material_tile("wall_face", gx, gy)
                    else:
                        grid_names[gy][gx] = material_tile("wall_south", gx, gy)
                    continue
                if bot_block:
                    if gx == 19 or gy == 11:
                        grid_names[gy][gx] = material_tile("sidewalk", gx, gy)
                    elif gy in (7, 8):
                        grid_names[gy][gx] = material_tile("roof_b", gx, gy)
                    elif gy == 9:
                        grid_names[gy][gx] = material_tile("wall_face", gx, gy)
                    else:
                        grid_names[gy][gx] = material_tile("wall_south", gx, gy)
                    continue
                # narrow dirt/concrete verge between river and avenue
                grid_names[gy][gx] = material_tile("concrete", gx, gy)
                continue
            # terrain with corner Wang transitions
            corners = [
                terrain_rank(gx, gy), terrain_rank(gx + 1, gy),
                terrain_rank(gx + 1, gy + 1), terrain_rank(gx, gy + 1),
            ]
            uniq = sorted(set(corners))
            if len(uniq) == 1:
                grid_names[gy][gx] = material_tile(rank_to_mat[uniq[0]], gx, gy)
                continue
            if len(uniq) == 2 and uniq[1] - uniq[0] == 1:
                low, high = uniq
                pair = pairs.get((rank_to_mat[low], rank_to_mat[high]))
                if pair is not None:
                    mask = 0
                    if corners[0] == high:
                        mask |= 1
                    if corners[1] == high:
                        mask |= 2
                    if corners[2] == high:
                        mask |= 4
                    if corners[3] == high:
                        mask |= 8
                    grid_names[gy][gx] = pair["tiles"][mask]
                    continue
            # fallback: material at cell centre
            mid_rank = int(terrain_rank(gx + 0.5, gy + 0.5))
            grid_names[gy][gx] = material_tile(rank_to_mat[mid_rank], gx, gy)

    width = PLACEMENT_W * ts
    height = PLACEMENT_H * ts
    buf = bytearray(width * height * 4)
    for gy in range(PLACEMENT_H):
        for gx in range(PLACEMENT_W):
            tile = data[grid_names[gy][gx]]
            _composite_rect(buf, width, gx * ts, gy * ts, tile, ts, ts)
    # Saturated accents only on roofs and road markings: dashed centre lines.
    mark = (214, 178, 58, 255)
    cx = 11 * ts
    for y in range(0, height):
        gy = y // ts
        if 5 <= gy <= 6:
            continue
        if (y // max(2, ts // 2)) % 2 == 0:
            for dx in (-max(1, ts // 16), 0, max(1, ts // 16)):
                for x in range(cx + dx, min(width, cx + dx + max(1, ts // 16))):
                    _put_px(buf, width, x, y, mark)
    return width, height, bytes(buf)


def build_contact_sheets(ts, result):
    return {
        "contact_sheet_jungle_materials.png": make_materials_sheet(ts, result),
        "contact_sheet_jungle_wang.png": make_wang_sheet(ts, result),
        "contact_sheet_jungle_placement.png": paint_placement(ts, result),
        "contact_sheet_jungle_hero_anim.png": make_hero_anim_sheet(ts, result),
    }
