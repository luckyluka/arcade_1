#!/usr/bin/env python3
"""T2 jungle tile kits and stamp prefabs for FLYOVER.

Direct tile-generator recipes for roads, buildings, trees, shoreline, bank
cliffs, runway and parking pieces, plus validation of stamps.yaml and a
contact sheet of every stamp.  Everything is deterministic (integer hashes,
no random state, no wall clock) and standard library only.
"""
import math

import jungle_tiles as jt


# ---------------------------------------------------------------------------
# small RGBA helpers (straight alpha, source-over)

def blit_rgba(dst, dw, dh, src, sw, sh, ox, oy):
    """Source-over blit one straight-alpha RGBA buffer into another."""
    for y in range(sh):
        dy = oy + y
        if dy < 0 or dy >= dh:
            continue
        row_s = y * sw * 4
        row_d = dy * dw * 4
        for x in range(sw):
            dx = ox + x
            if dx < 0 or dx >= dw:
                continue
            si = row_s + x * 4
            sa = src[si + 3]
            if sa == 0:
                continue
            di = row_d + dx * 4
            if sa == 255:
                dst[di] = src[si]
                dst[di + 1] = src[si + 1]
                dst[di + 2] = src[si + 2]
                dst[di + 3] = 255
                continue
            da = dst[di + 3]
            if da == 0:
                dst[di] = src[si]
                dst[di + 1] = src[si + 1]
                dst[di + 2] = src[si + 2]
                dst[di + 3] = sa
                continue
            sr = src[si]
            sg = src[si + 1]
            sb = src[si + 2]
            dr = dst[di]
            dg = dst[di + 1]
            db = dst[di + 2]
            w_s = sa * 255
            w_d = da * (255 - sa)
            den = w_s + w_d
            if den <= 0:
                continue
            dst[di] = (sr * w_s + dr * w_d + den // 2) // den
            dst[di + 1] = (sg * w_s + dg * w_d + den // 2) // den
            dst[di + 2] = (sb * w_s + db * w_d + den // 2) // den
            dst[di + 3] = (sa * 255 + da * (255 - sa) + 127) // 255


def _new(w, h):
    return bytearray(w * h * 4)


def _put(buf, w, h, x, y, rgba):
    if 0 <= x < w and 0 <= y < h:
        i = (y * w + x) * 4
        buf[i] = rgba[0]
        buf[i + 1] = rgba[1]
        buf[i + 2] = rgba[2]
        buf[i + 3] = rgba[3]


def _rect(buf, w, h, x0, y0, x1, y1, rgba):
    x0 = max(0, int(x0))
    y0 = max(0, int(y0))
    x1 = min(w, int(x1))
    y1 = min(h, int(y1))
    if x1 <= x0 or y1 <= y0:
        return
    px = bytes(rgba)
    for y in range(y0, y1):
        row = y * w * 4
        for x in range(x0, x1):
            i = row + x * 4
            buf[i:i + 4] = px


def _blend_rect(buf, w, h, x0, y0, x1, y1, rgba):
    x0 = max(0, int(x0))
    y0 = max(0, int(y0))
    x1 = min(w, int(x1))
    y1 = min(h, int(y1))
    if x1 <= x0 or y1 <= y0:
        return
    if rgba[3] == 255:
        _rect(buf, w, h, x0, y0, x1, y1, rgba)
        return
    if rgba[3] == 0:
        return
    for y in range(y0, y1):
        for x in range(x0, x1):
            i = (y * w + x) * 4
            sa = rgba[3]
            da = buf[i + 3]
            if da == 0:
                buf[i] = rgba[0]
                buf[i + 1] = rgba[1]
                buf[i + 2] = rgba[2]
                buf[i + 3] = sa
            else:
                w_s = sa * 255
                w_d = da * (255 - sa)
                den = w_s + w_d
                buf[i] = (rgba[0] * w_s + buf[i] * w_d +
                          den // 2) // den
                buf[i + 1] = (rgba[1] * w_s + buf[i + 1] * w_d +
                              den // 2) // den
                buf[i + 2] = (rgba[2] * w_s + buf[i + 2] * w_d +
                              den // 2) // den
                buf[i + 3] = (sa * 255 + da * (255 - sa) + 127) // 255


def _s(ts, v):
    """Scale a 32-px design coordinate to the active tile size."""
    return int(v * ts / 32.0 + 0.5)


# ---------------------------------------------------------------------------
# alpha validation (same rule as gen_bg_tiles override checks)

def validate_entry_alpha(meta, data):
    name = meta.get("name", "<tile>")
    if len(data) % 4 != 0 or not data:
        raise ValueError("%s: invalid RGBA pixel data" % name)
    alphas = data[3::4]
    if meta.get("alpha_class") == "opaque":
        if any(a != 255 for a in alphas):
            raise ValueError("%s: opaque tile must have alpha 255 "
                             "everywhere" % name)
    else:
        if not any(a < 255 for a in alphas) or not any(a > 0 for a in alphas):
            raise ValueError("%s: alpha tile must have both transparent/"
                             "translucent and visible pixels" % name)


# ---------------------------------------------------------------------------
# road kit

ROAD_ARMS = {
    "straight_h": "EW", "straight_v": "NS",
    "corner_ne": "NE", "corner_nw": "NW",
    "corner_se": "SE", "corner_sw": "SW",
    "t_n": "NEW", "t_e": "NES", "t_s": "SEW", "t_w": "NSW",
    "cross": "NESW",
    "crosswalk_h": "EW", "crosswalk_v": "NS",
    "curb_end_n": "S", "curb_end_e": "W",
    "curb_end_s": "N", "curb_end_w": "E",
    "dash_h": "EW", "dash_v": "NS",
    "stop_h": "EW", "stop_v": "NS",
    "bridge_h": "EW", "bridge_v": "NS",
}

ROAD_PIECES = [
    "straight_h", "straight_v",
    "corner_ne", "corner_nw", "corner_se", "corner_sw",
    "t_n", "t_e", "t_s", "t_w", "cross",
    "crosswalk_h", "crosswalk_v",
    "curb_end_n", "curb_end_e", "curb_end_s", "curb_end_w",
    "dash_h", "dash_v", "stop_h", "stop_v",
    "bridge_h", "bridge_v",
]

YELLOW = (214, 178, 58, 255)
WHITE = (208, 207, 194, 255)
PALE = (186, 186, 174, 255)


def render_road_tile(ts, piece, asphalt, ramps):
    """Render one opaque road piece from the shared seamless asphalt base.

    Every marking is inset by at least one pixel so the outer perimeter of
    every road tile stays identical (periodic seamless base).  Any two road
    pieces therefore meet with identical edge pixels on all four sides.
    """
    buf = bytearray(asphalt)
    curb = ramps["sidewalk"]
    conc = ramps["concrete"]

    def ir(x0, y0, x1, y1, rgba):
        rx0 = max(1, _s(ts, x0))
        ry0 = max(1, _s(ts, y0))
        rx1 = min(ts - 1, _s(ts, x1))
        ry1 = min(ts - 1, _s(ts, y1))
        if rx1 <= rx0:
            rx1 = min(ts - 1, rx0 + 1)
        if ry1 <= ry0:
            ry1 = min(ts - 1, ry0 + 1)
        _rect(buf, ts, ts, rx0, ry0, rx1, ry1, rgba)

    mid0, mid1 = _s(ts, 15), _s(ts, 17)
    if mid1 <= mid0:
        mid1 = mid0 + 1
    mid1 = min(ts - 1, mid1)

    def hline(x0, x1):
        ir(x0, 15, x1, 17, YELLOW)

    def vline(y0, y1):
        ir(15, y0, 17, y1, YELLOW)

    arms = ROAD_ARMS[piece]
    if piece == "straight_h":
        hline(1, 31)
    elif piece == "straight_v":
        vline(1, 31)
    elif piece.startswith("corner_"):
        if "N" in arms:
            vline(1, 17)
        if "S" in arms:
            vline(15, 31)
        if "W" in arms:
            hline(1, 17)
        if "E" in arms:
            hline(15, 31)
    elif piece.startswith("t_"):
        if "N" in arms:
            vline(1, 17)
        if "S" in arms:
            vline(15, 31)
        if "W" in arms:
            hline(1, 17)
        if "E" in arms:
            hline(15, 31)
        ir(13.5, 13.5, 18.5, 18.5, YELLOW)
    elif piece == "cross":
        vline(1, 31)
        hline(1, 31)
        ir(13.5, 13.5, 18.5, 18.5, YELLOW)
    elif piece == "crosswalk_h":
        for y in (4, 9, 14, 19, 24):
            ir(5, y, 27, y + 3, WHITE)
    elif piece == "crosswalk_v":
        for x in (4, 9, 14, 19, 24):
            ir(x, 5, x + 3, 27, WHITE)
    elif piece.startswith("curb_end_"):
        side = piece.rsplit("_", 1)[1]
        light = curb[4] + (255,)
        mid = curb[2] + (255,)
        dark = curb[0] + (255,)
        if side == "n":
            ir(1, 1, 31, 8, mid)
            ir(1, 1, 31, 3, light)
            ir(1, 7, 31, 9, dark)
        elif side == "s":
            ir(1, 24, 31, 31, mid)
            ir(1, 28, 31, 31, dark)
            ir(1, 23, 31, 25, light)
        elif side == "w":
            ir(1, 1, 8, 31, mid)
            ir(1, 1, 3, 31, light)
            ir(7, 1, 9, 31, dark)
        else:
            ir(24, 1, 31, 31, mid)
            ir(28, 1, 31, 31, dark)
            ir(23, 1, 25, 31, light)
    elif piece == "dash_h":
        for x0, x1 in ((2, 12), (20, 30)):
            hline(x0, x1)
    elif piece == "dash_v":
        for y0, y1 in ((2, 12), (20, 30)):
            vline(y0, y1)
    elif piece == "stop_h":
        ir(5, 6, 9, 26, WHITE)
    elif piece == "stop_v":
        ir(6, 5, 26, 9, WHITE)
    elif piece in ("bridge_h", "bridge_v"):
        rail_l = conc[4] + (255,)
        rail_m = conc[2] + (255,)
        rail_d = conc[0] + (255,)
        post_step = max(4, ts // 4)
        if piece == "bridge_h":
            ir(1, 3, 31, 7, rail_m)
            ir(1, 3, 31, 4, rail_l)
            ir(1, 7, 31, 8, rail_d)
            ir(1, 25, 31, 29, rail_m)
            ir(1, 28, 31, 29, rail_l)
            ir(1, 25, 31, 26, rail_d)
            for x in range(max(2, ts // 16), ts - 2, post_step):
                _rect(buf, ts, ts, x, max(1, _s(ts, 2)),
                      min(ts - 1, x + max(1, ts // 16)),
                      min(ts - 1, _s(ts, 8)), rail_d)
                _rect(buf, ts, ts, x, max(1, _s(ts, 24)),
                      min(ts - 1, x + max(1, ts // 16)),
                      min(ts - 1, _s(ts, 30)), rail_d)
            for x0, x1 in ((3, 11), (21, 29)):
                hline(x0, x1)
        else:
            ir(3, 1, 7, 31, rail_m)
            ir(3, 1, 4, 31, rail_l)
            ir(7, 1, 8, 31, rail_d)
            ir(25, 1, 29, 31, rail_m)
            ir(28, 1, 29, 31, rail_l)
            ir(25, 1, 26, 31, rail_d)
            for y in range(max(2, ts // 16), ts - 2, post_step):
                _rect(buf, ts, ts, max(1, _s(ts, 2)), y,
                      min(ts - 1, _s(ts, 8)),
                      min(ts - 1, y + max(1, ts // 16)), rail_d)
                _rect(buf, ts, ts, max(1, _s(ts, 24)), y,
                      min(ts - 1, _s(ts, 30)),
                      min(ts - 1, y + max(1, ts // 16)), rail_d)
            for y0, y1 in ((3, 11), (21, 29)):
                vline(y0, y1)
    else:
        raise ValueError("unknown road piece %r" % piece)
    return bytes(buf)


# ---------------------------------------------------------------------------
# building kit

ROOF_TYPES = ("a", "b", "c")
ROOF_PARTS = (
    "center", "edge_n", "edge_e", "edge_s", "edge_w",
    "corner_nw", "corner_ne", "corner_sw", "corner_se",
)
WALL_STYLES = ("a", "b", "c", "d")


def render_roof_tile(ts, roof_type, part, base, ramp):
    buf = bytearray(base)
    # subtle deterministic interior weathering (keeps shared border intact and
    # distinguishes kit centers from the bare material variant)
    seed = 5100 + ROOF_TYPES.index(roof_type) * 97 + ROOF_PARTS.index(part) * 13
    for y in range(1, ts - 1):
        row = y * ts * 4
        for x in range(1, ts - 1):
            h = jt.hash2(x, y, seed)
            if h < 0.055:
                i = row + x * 4
                k = 1.10 if h < 0.025 else 0.92
                buf[i] = min(255, int(buf[i] * k + 0.5))
                buf[i + 1] = min(255, int(buf[i + 1] * k + 0.5))
                buf[i + 2] = min(255, int(buf[i + 2] * k + 0.5))
    rim = max(1, ts // 16)
    light = ramp[4] + (255,)
    light2 = ramp[3] + (255,)
    dark = ramp[0] + (255,)
    dark2 = ramp[1] + (255,)
    top = part in ("edge_n", "corner_nw", "corner_ne")
    left = part in ("edge_w", "corner_nw", "corner_sw")
    bot = part in ("edge_s", "corner_sw", "corner_se")
    right = part in ("edge_e", "corner_ne", "corner_se")
    if top:
        _rect(buf, ts, ts, 0, 0, ts, rim, light)
        _rect(buf, ts, ts, 0, rim, ts, rim + 1, light2)
    if left:
        _rect(buf, ts, ts, 0, 0, rim, ts, light)
        _rect(buf, ts, ts, rim, 0, rim + 1, ts, light2)
    if bot:
        _rect(buf, ts, ts, 0, ts - rim - 1, ts, ts - rim, dark2)
        _rect(buf, ts, ts, 0, ts - rim, ts, ts, dark)
    if right:
        _rect(buf, ts, ts, ts - rim - 1, 0, ts - rim, ts, dark2)
        _rect(buf, ts, ts, ts - rim, 0, ts, ts, dark)
    # corner cap: make corners read as a solid roof corner
    if top and left:
        _rect(buf, ts, ts, 0, 0, rim + 1, rim + 1, light)
    if top and right:
        _rect(buf, ts, ts, ts - rim - 1, 0, ts, rim + 1, dark2)
    if bot and left:
        _rect(buf, ts, ts, 0, ts - rim - 1, rim + 1, ts, light2)
    if bot and right:
        _rect(buf, ts, ts, ts - rim - 1, ts - rim - 1, ts, ts, dark)
    return bytes(buf)


def _wall_base(ts, ramp, seed):
    """Clean stucco wall face (shared by all four window styles)."""
    buf = bytearray(ts * ts * 4)
    for y in range(ts):
        for x in range(ts):
            n = jt.pfbm((x + 0.5) / ts, (y + 0.5) / ts, 4, 4, seed, 2)
            speck = jt.hash2(x, y, seed + 19)
            tone = 0.42 + 0.14 * (n - 0.5) + 0.05 * (speck - 0.5)
            r, g, b = jt.ramp_pick(ramp, tone)
            i = (y * ts + x) * 4
            buf[i] = r
            buf[i + 1] = g
            buf[i + 2] = b
            buf[i + 3] = 255
    return bytes(buf)


def render_wall_tile(ts, style, base, ramps):
    ramp = ramps["wall_face"]
    south = ramps["wall_south"]
    buf = bytearray(base)
    # one light direction: rim light top/left, shadow bottom/right
    _rect(buf, ts, ts, 0, 0, ts, 1, ramp[4] + (255,))
    _rect(buf, ts, ts, 0, 0, 1, ts, ramp[4] + (255,))
    _rect(buf, ts, ts, 0, ts - 1, ts, ts, ramp[0] + (255,))
    _rect(buf, ts, ts, ts - 1, 0, ts, ts, ramp[0] + (255,))
    _rect(buf, ts, ts, 0, ts - 2, ts, ts - 1, ramp[1] + (255,))
    _rect(buf, ts, ts, ts - 2, 0, ts - 1, ts, ramp[1] + (255,))

    frame_l = ramp[4] + (255,)
    frame_d = ramp[2] + (255,)
    glass = (38, 52, 60, 255)
    glass_t = (58, 78, 88, 255)
    glass_d = (26, 36, 42, 255)

    def box(x0, y0, x1, y1):
        rx0 = max(1, _s(ts, x0))
        ry0 = max(1, _s(ts, y0))
        rx1 = min(ts - 1, _s(ts, x1))
        ry1 = min(ts - 1, _s(ts, y1))
        if rx1 <= rx0 + 1 or ry1 <= ry0 + 1:
            rx1 = min(ts - 1, rx0 + 2)
            ry1 = min(ts - 1, ry0 + 2)
        return rx0, ry0, rx1, ry1

    def window(x0, y0, x1, y1, mull_v=False, mull_h=False):
        rx0, ry0, rx1, ry1 = box(x0, y0, x1, y1)
        _rect(buf, ts, ts, rx0, ry0, rx1, ry1, frame_l)
        _rect(buf, ts, ts, rx0, ry1 - 1, rx1, ry1, frame_d)
        _rect(buf, ts, ts, rx1 - 1, ry0, rx1, ry1, frame_d)
        ix0, iy0, ix1, iy1 = rx0 + 1, ry0 + 1, rx1 - 1, ry1 - 1
        if ix1 > ix0 and iy1 > iy0:
            _rect(buf, ts, ts, ix0, iy0, ix1, iy1, glass)
            _rect(buf, ts, ts, ix0, iy0, ix1, min(iy1, iy0 + 1), glass_t)
            _rect(buf, ts, ts, ix0, max(iy0, iy1 - 1), ix1, iy1, glass_d)
            if mull_v:
                mx = (ix0 + ix1) // 2
                _rect(buf, ts, ts, mx, iy0, mx + 1, iy1, frame_d)
            if mull_h:
                my = (iy0 + iy1) // 2
                _rect(buf, ts, ts, ix0, my, ix1, my + 1, frame_d)

    if style == "a":
        window(8, 7, 24, 25, mull_v=True, mull_h=True)
    elif style == "b":
        window(4, 7, 13, 24, mull_v=True)
        window(19, 7, 28, 24, mull_v=True)
    elif style == "c":
        window(4, 10, 28, 22, mull_v=True, mull_h=True)
        # two extra mullions so the wide window reads as three panes
        rx0, ry0, rx1, ry1 = box(4, 10, 28, 22)
        for fx in (0.36, 0.64):
            mx = int(rx0 + (rx1 - rx0) * fx)
            _rect(buf, ts, ts, mx, ry0 + 1, mx + 1, ry1 - 1, frame_d)
    elif style == "d":
        dx0, dy0, dx1, dy1 = box(5, 10, 14, 31)
        _rect(buf, ts, ts, dx0, dy0, dx1, dy1, frame_l)
        _rect(buf, ts, ts, dx0 + 1, dy0 + 1, dx1 - 1, dy1,
              south[1] + (255,))
        for sy in range(dy0 + 2, dy1, max(2, ts // 8)):
            _rect(buf, ts, ts, dx0 + 1, sy, dx1 - 1, sy + 1,
                  south[0] + (255,))
        _rect(buf, ts, ts, dx1 - 2, (dy0 + dy1) // 2,
              dx1 - 1, (dy0 + dy1) // 2 + 1, frame_l)
        window(18, 8, 28, 21, mull_v=True)
    else:
        raise ValueError("unknown wall style %r" % style)
    return bytes(buf)


def render_south_wall_tile(ts, base, ramp):
    buf = bytearray(base)
    _rect(buf, ts, ts, 0, 0, ts, max(1, ts // 16), ramp[0] + (255,))
    _rect(buf, ts, ts, 0, 0, 1, ts, ramp[3] + (255,))
    _rect(buf, ts, ts, ts - 1, 0, ts, ts, ramp[0] + (255,))
    _rect(buf, ts, ts, 0, ts - 1, ts, ts, ramp[0] + (255,))
    return bytes(buf)


def render_roof_detail_tile(ts, kind, ramps):
    buf = _new(ts, ts)
    conc = ramps["concrete"]
    roofc = ramps["roof_c"]
    roofb = ramps["roof_b"]
    wall = ramps["wall_south"]
    shadow_rgba = (12, 16, 14, 88)
    shadow_soft = (12, 16, 14, 46)

    def sd(x0, y0, x1, y1):
        _blend_rect(buf, ts, ts, _s(ts, x0), _s(ts, y0),
                    _s(ts, x1), _s(ts, y1), shadow_rgba)

    def soft(x0, y0, x1, y1):
        _blend_rect(buf, ts, ts, _s(ts, x0), _s(ts, y0),
                    _s(ts, x1), _s(ts, y1), shadow_soft)

    if kind == "ac":
        soft(8, 9, 28, 27)
        sd(6, 8, 25, 24)
        x0, y0, x1, y1 = _s(ts, 4), _s(ts, 5), _s(ts, 23), _s(ts, 20)
        _rect(buf, ts, ts, x0, y0, x1, y1, conc[2] + (255,))
        _rect(buf, ts, ts, x0, y0, x1, y0 + max(1, ts // 16),
              conc[4] + (255,))
        _rect(buf, ts, ts, x0, y0, x0 + max(1, ts // 16), y1,
              conc[3] + (255,))
        _rect(buf, ts, ts, x0, y1 - max(1, ts // 16), x1, y1,
              conc[0] + (255,))
        _rect(buf, ts, ts, x1 - max(1, ts // 16), y0, x1, y1,
              conc[1] + (255,))
        step = max(2, ts // 8)
        for y in range(y0 + max(2, ts // 12), y1 - max(2, ts // 12), step):
            _rect(buf, ts, ts, x0 + max(1, ts // 16), y,
                  x1 - max(1, ts // 16), y + max(1, ts // 32),
                  conc[0] + (255,))
        cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
        rr = max(2, ts // 10)
        for dy in range(-rr, rr + 1):
            for dx in range(-rr, rr + 1):
                if dx * dx + dy * dy <= rr * rr:
                    _put(buf, ts, ts, cx + dx, cy + dy, conc[3] + (255,))
        _rect(buf, ts, ts, cx - max(1, ts // 32), cy - max(1, ts // 32),
              cx + max(1, ts // 32) + 1, cy + max(1, ts // 32) + 1,
              conc[1] + (255,))
    elif kind == "tank":
        soft(11, 12, 29, 30)
        sd(9, 10, 26, 27)
        cx, cy = _s(ts, 14), _s(ts, 13)
        rx, ry = max(4, _s(ts, 8)), max(5, _s(ts, 9))
        for y in range(ts):
            for x in range(ts):
                dx = (x - cx) / float(rx)
                dy = (y - cy) / float(ry)
                d2 = dx * dx + dy * dy
                if d2 <= 1.0:
                    shade = 0.45 - 0.34 * (dx + dy) * 0.7
                    if d2 > 0.78:
                        shade *= 0.72
                    if dy < -0.55:
                        shade = max(shade, 0.78)
                    r, g, b = jt.ramp_pick(roofb, shade)
                    _put(buf, ts, ts, x, y, (r, g, b, 255))
        # support legs
        for lx in (_s(ts, 9), _s(ts, 17)):
            _rect(buf, ts, ts, lx, _s(ts, 21), lx + max(1, ts // 14),
                  _s(ts, 28), wall[1] + (255,))
            _rect(buf, ts, ts, lx, _s(ts, 21), lx + max(1, ts // 28),
                  _s(ts, 28), wall[3] + (255,))
        # rim highlight on top of tank
        _rect(buf, ts, ts, _s(ts, 9), _s(ts, 5), _s(ts, 19),
              _s(ts, 5) + max(1, ts // 24), roofb[4] + (255,))
    elif kind == "vent":
        soft(12, 16, 26, 29)
        sd(10, 14, 24, 27)
        x0, y0, x1, y1 = _s(ts, 12), _s(ts, 10), _s(ts, 20), _s(ts, 26)
        _rect(buf, ts, ts, x0, y0, x1, y1, conc[1] + (255,))
        _rect(buf, ts, ts, x0, y0, x0 + max(1, ts // 20), y1,
              conc[3] + (255,))
        _rect(buf, ts, ts, _s(ts, 9), _s(ts, 7), _s(ts, 23),
              _s(ts, 11), conc[2] + (255,))
        _rect(buf, ts, ts, _s(ts, 9), _s(ts, 7), _s(ts, 23),
              _s(ts, 7) + max(1, ts // 24), conc[4] + (255,))
        _rect(buf, ts, ts, _s(ts, 9), _s(ts, 10), _s(ts, 23),
              _s(ts, 11), conc[0] + (255,))
        for y in range(y0 + max(2, ts // 12), y1 - max(1, ts // 16),
                       max(2, ts // 10)):
            _rect(buf, ts, ts, x0 + 1, y, x1 - 1, y + max(1, ts // 32),
                  conc[0] + (255,))
    elif kind == "antenna":
        soft(17, 8, 27, 29)
        sd(15, 7, 25, 27)
        cx = _s(ts, 14)
        mast = max(1, ts // 16)
        _rect(buf, ts, ts, cx, _s(ts, 3), cx + mast, _s(ts, 26),
              conc[2] + (255,))
        _rect(buf, ts, ts, cx, _s(ts, 3), cx + max(1, mast // 2),
              _s(ts, 26), conc[4] + (255,))
        # base
        _rect(buf, ts, ts, _s(ts, 10), _s(ts, 24), _s(ts, 19),
              _s(ts, 28), conc[1] + (255,))
        _rect(buf, ts, ts, _s(ts, 10), _s(ts, 24), _s(ts, 19),
              _s(ts, 25), conc[3] + (255,))
        # crossbars
        for yfrac, halfw in ((5, 8), (9, 6), (13, 4)):
            x0 = max(1, cx - _s(ts, halfw))
            x1 = min(ts - 1, cx + _s(ts, halfw) + mast)
            y = _s(ts, yfrac)
            if y < ts - 1:
                _rect(buf, ts, ts, x0, y, x1, y + mast, conc[2] + (255,))
        # red beacon
        yb = _s(ts, 2)
        _rect(buf, ts, ts, max(1, cx - mast), max(0, yb),
              min(ts, cx + mast + mast), max(1, yb + mast + 1),
              (206, 78, 58, 255))
    else:
        raise ValueError("unknown roof detail %r" % kind)
    return bytes(buf)


# ---------------------------------------------------------------------------
# trees (alpha canopy tiles, trunk, soft crown shadow)

TREE_LOCKS = {
    "a": [
        (0.50, 0.48, 0.38), (0.34, 0.40, 0.25),
        (0.66, 0.42, 0.25), (0.42, 0.64, 0.26), (0.60, 0.63, 0.24),
    ],
    "b": [
        (0.50, 0.50, 0.46), (0.36, 0.42, 0.30),
        (0.63, 0.43, 0.30), (0.43, 0.62, 0.30), (0.57, 0.61, 0.30),
    ],
}


def render_tree_crown(ts, species, cells, ramps):
    w = h = cells * ts
    buf = _new(w, h)
    ramp = ramps["grass" if species == "a" else "jungle_floor"]
    seed = 3100 if species == "a" else 3300
    if species == "a":
        lobes = [(0.50 * cells, 0.49 * cells, 0.40 * cells)]
        if cells == 2:
            lobes = [
                (0.36, 0.38, 0.29), (0.64, 0.40, 0.28),
                (0.38, 0.64, 0.28), (0.63, 0.63, 0.27),
                (0.50, 0.50, 0.33),
            ]
            lobes = [(lx * w, ly * h, rr * w) for lx, ly, rr in lobes]
        else:
            lobes = [(0.50 * w, 0.47 * h, 0.35 * w),
                     (0.31 * w, 0.58 * h, 0.24 * w),
                     (0.69 * w, 0.58 * h, 0.24 * w),
                     (0.45 * w, 0.31 * h, 0.23 * w),
                     (0.60 * w, 0.34 * h, 0.22 * w)]
    else:
        if cells == 2:
            lobes = [(0.50 * w, 0.50 * h, 0.44 * w),
                     (0.29 * w, 0.30 * h, 0.23 * w),
                     (0.71 * w, 0.30 * h, 0.23 * w),
                     (0.29 * w, 0.70 * h, 0.23 * w),
                     (0.71 * w, 0.70 * h, 0.23 * w)]
        else:
            lobes = [(0.50 * w, 0.50 * h, 0.39 * w),
                     (0.31 * w, 0.33 * h, 0.21 * w),
                     (0.69 * w, 0.33 * h, 0.21 * w),
                     (0.30 * w, 0.69 * h, 0.21 * w),
                     (0.70 * w, 0.69 * h, 0.21 * w)]

    def inside(x, y):
        px = x + 0.5
        py = y + 0.5
        hit = False
        for lx, ly, lr in lobes:
            dx = px - lx
            dy = py - ly
            if dx * dx + dy * dy <= lr * lr:
                hit = True
                break
        if not hit:
            return False
        # small deterministic edge lobes so the silhouette is leafy, not round
        if cells == 1:
            notch = jt.pnoise(px / w * 6.0, py / h * 6.0, 6, 6, seed)
            if notch < 0.26:
                return False
        return True

    for y in range(h):
        for x in range(w):
            if not inside(x, y):
                continue
            nx = (x + 0.5) / w - 0.5
            ny = (y + 0.5) / h - 0.5
            clump = jt.pnoise((x + 0.5) / w * (4.0 * cells),
                              (y + 0.5) / h * (4.0 * cells),
                              int(4 * cells), int(4 * cells), seed + 7)
            leaf = jt.hash2(x // max(1, ts // 16), y // max(1, ts // 16),
                            seed + 13)
            if species == "a":
                tone = (0.50 - 0.75 * (nx + ny) + 0.26 * (clump - 0.5) +
                        0.16 * (leaf - 0.5))
            else:
                # starry palm fronds: radial ridges around the centre
                ang = math.atan2(ny, nx)
                ridge = 0.5 + 0.5 * math.cos(ang * (5 if cells == 1 else 7))
                tone = (0.44 - 0.55 * (nx + ny) + 0.30 * (ridge - 0.5) +
                        0.15 * (clump - 0.5) + 0.12 * (leaf - 0.5))
            r, g, b = jt.ramp_pick(ramp, tone)
            # crisp 1px top-left rim light / bottom-right dark outline
            edge_up = not inside(x, y - 1) or not inside(x - 1, y)
            edge_dn = not inside(x, y + 1) or not inside(x + 1, y)
            if edge_up and (nx + ny) < 0.22:
                r, g, b = ramp[4]
            elif edge_dn and (nx + ny) > -0.22:
                r, g, b = ramp[0]
            i = (y * w + x) * 4
            buf[i] = r
            buf[i + 1] = g
            buf[i + 2] = b
            buf[i + 3] = 255
    return bytes(buf)


def render_tree_trunk(ts, ramps):
    buf = _new(ts, ts)
    ramp = ramps["wall_south"]
    # brown-grey bark derived from the wall_south ramp plus a warm tint
    bark = [(max(0, r + 6), max(0, g + 2), b) for r, g, b in ramp]
    for y in range(max(1, _s(ts, 2)), min(ts - 1, _s(ts, 31))):
        fy = y / float(ts)
        # trunk narrows towards the top (the crown tiles above cover it)
        if fy < 0.25:
            half = 2.2
        elif fy < 0.80:
            half = 3.0 - (fy - 0.25) * 1.2
        else:
            half = 3.2 + (fy - 0.80) * 12.0
        cx = ts * 0.5
        x0 = int(round(cx - half * ts / 32.0))
        x1 = int(round(cx + half * ts / 32.0))
        for x in range(max(1, x0), min(ts - 1, x1)):
            u = (x + 0.5 - x0) / float(max(1, x1 - x0))
            grain = jt.hash2(x, y // max(1, ts // 8), 3700)
            tone = 0.56 - 0.32 * u + 0.10 * (grain - 0.5)
            r, g, b = jt.ramp_pick(bark, tone)
            _put(buf, ts, ts, x, y, (r, g, b, 255))
    return bytes(buf)


def render_tree_shadow(ts):
    buf = _new(ts, ts)
    cx, cy = ts * 0.56, ts * 0.55
    rx, ry = ts * 0.36, ts * 0.27
    color = (10, 16, 12)
    for y in range(ts):
        for x in range(ts):
            dx = (x + 0.5 - cx) / rx
            dy = (y + 0.5 - cy) / ry
            d = math.sqrt(dx * dx + dy * dy)
            if d >= 1.0:
                continue
            edge = max(0.0, min(1.0, (1.0 - d) * 1.8))
            a = int(round(18 + 92 * jt.smoothstep(edge)))
            if a <= 0:
                continue
            i = (y * ts + x) * 4
            buf[i] = color[0]
            buf[i + 1] = color[1]
            buf[i + 2] = color[2]
            buf[i + 3] = min(255, a)
    return bytes(buf)


# ---------------------------------------------------------------------------
# shoreline decor, bank cliffs

def render_shore_tile(ts, kind, ramps):
    buf = _new(ts, ts)
    if kind == "foam":
        seed = 4100
        col = (214, 232, 226)
        for y in range(ts):
            for x in range(ts):
                u = (x + 0.5) / ts
                v = (y + 0.5) / ts
                n = jt.pfbm(u, v, 4, 4, seed, 2)
                wisp = jt.fbm(u * 3.0 + 0.4, v * 3.0 - 0.2, 3, 3,
                              seed + 31, 2)
                band = abs(v - 0.5 - 0.12 * math.sin(u * math.tau))
                if n > 0.52 and band < 0.30 and wisp > 0.40:
                    a = int(round(70 + 150 * (wisp - 0.40) / 0.60))
                    if a > 230:
                        a = 230
                    i = (y * ts + x) * 4
                    buf[i] = col[0]
                    buf[i + 1] = col[1]
                    buf[i + 2] = col[2]
                    buf[i + 3] = max(1, min(254, a))
        # guarantee visible foam even at small tile sizes
        if not any(buf[3::4]):
            _blend_rect(buf, ts, ts, max(1, ts // 4), max(1, ts // 2),
                        max(2, ts * 3 // 4), max(2, ts // 2 + 1),
                        (214, 232, 226, 180))
    elif kind == "wet_sand":
        seed = 4200
        base = ramps["sand"][1]
        col = (max(0, base[0] - 16), max(0, base[1] - 14),
               max(0, base[2] - 12))
        for y in range(ts):
            for x in range(ts):
                u = (x + 0.5) / ts
                v = (y + 0.5) / ts
                n = jt.pfbm(u, v, 3, 3, seed, 2)
                band = abs(v - 0.52 - 0.10 * math.cos(u * math.tau))
                if n > 0.42 and band < 0.38:
                    a = int(round(30 + 80 * (band / 0.38) *
                                  (0.55 + 0.45 * n)))
                    a = max(1, min(125, a))
                    i = (y * ts + x) * 4
                    buf[i] = col[0]
                    buf[i + 1] = col[1]
                    buf[i + 2] = col[2]
                    buf[i + 3] = a
    elif kind == "rocks":
        conc = ramps["concrete"]
        rocks = [
            (ts * 0.31, ts * 0.60, ts * 0.15, ts * 0.12),
            (ts * 0.65, ts * 0.50, ts * 0.19, ts * 0.15),
            (ts * 0.52, ts * 0.76, ts * 0.11, ts * 0.09),
        ]
        for y in range(ts):
            for x in range(ts):
                best = None
                for rcx, rcy, rrx, rry in rocks:
                    dx = (x + 0.5 - rcx) / rrx
                    dy = (y + 0.5 - rcy) / rry
                    d = dx * dx + dy * dy
                    if d <= 1.0:
                        best = (dx, dy, d)
                        break
                if best is None:
                    continue
                dx, dy, d = best
                tone = 0.48 - 0.28 * (dx + dy) * 0.6
                if d > 0.72:
                    tone *= 0.72
                if dy < -0.45 and dx < 0.3:
                    tone = max(tone, 0.80)
                r, g, b = jt.ramp_pick(conc, tone)
                _put(buf, ts, ts, x, y, (r, g, b, 255))
        # little pebbles
        for px, py in ((_s(ts, 9), _s(ts, 12)), (_s(ts, 24), _s(ts, 26))):
            if 0 <= px < ts and 0 <= py < ts:
                _put(buf, ts, ts, px, py, conc[1] + (255,))
                if px + 1 < ts:
                    _put(buf, ts, ts, px + 1, py, conc[2] + (255,))
    else:
        raise ValueError("unknown shore piece %r" % kind)
    return bytes(buf)


def render_bank_cliff_tile(ts, side, ramps):
    buf = _new(ts, ts)
    conc = ramps["concrete"]
    sand = ramps["sand"]
    seed = 4400 + "nesw".index(side) * 37
    for y in range(ts):
        for x in range(ts):
            u = (x + 0.5) / ts
            v = (y + 0.5) / ts
            if side == "n":
                depth = 0.30 + 0.12 * jt.pnoise(u * 4, 0.0, 4, 1, seed)
                inner, edge, along, across = v, v, u, v
            elif side == "s":
                depth = 0.30 + 0.12 * jt.pnoise(u * 4, 0.0, 4, 1, seed)
                inner, edge, along, across = 1.0 - v, 1.0 - v, u, 1.0 - v
            elif side == "w":
                depth = 0.30 + 0.12 * jt.pnoise(v * 4, 0.0, 4, 1, seed)
                inner, edge, along, across = u, u, v, u
            else:
                depth = 0.30 + 0.12 * jt.pnoise(v * 4, 0.0, 4, 1, seed)
                inner, edge, along, across = 1.0 - u, 1.0 - u, v, 1.0 - u
            if inner > depth:
                continue
            n = jt.pfbm(u, v, 4, 4, seed + 11, 2)
            strata = ((y // max(2, ts // 8)) % 2) * 0.08
            if across < 0.10:
                tone = 0.72 + 0.10 * (n - 0.5)
            elif inner > depth - 0.06:
                tone = 0.16 + 0.12 * n
            else:
                tone = 0.38 + 0.28 * (n - 0.5) - strata
                if n < 0.38:
                    r, g, b = sand[1]
                else:
                    r, g, b = jt.ramp_pick(conc, tone)
                i = (y * ts + x) * 4
                buf[i] = r
                buf[i + 1] = g
                buf[i + 2] = b
                buf[i + 3] = 255
                continue
            r, g, b = jt.ramp_pick(conc, tone)
            i = (y * ts + x) * 4
            buf[i] = r
            buf[i + 1] = g
            buf[i + 2] = b
            buf[i + 3] = 255
    return bytes(buf)


# ---------------------------------------------------------------------------
# runway and parking pieces

def render_runway_tile(ts, kind, asphalt, ramps):
    buf = bytearray(asphalt)
    conc = ramps["concrete"]

    def ir(x0, y0, x1, y1, rgba):
        rx0 = max(1, _s(ts, x0))
        ry0 = max(1, _s(ts, y0))
        rx1 = min(ts - 1, _s(ts, x1))
        ry1 = min(ts - 1, _s(ts, y1))
        if rx1 <= rx0:
            rx1 = min(ts - 1, rx0 + 1)
        if ry1 <= ry0:
            ry1 = min(ts - 1, ry0 + 1)
        _rect(buf, ts, ts, rx0, ry0, rx1, ry1, rgba)

    edge_col = conc[3] + (255,)
    if kind == "h":
        ir(1, 4, 31, 6, edge_col)
        ir(1, 26, 31, 28, edge_col)
        for x0, x1 in ((3, 12), (20, 29)):
            ir(x0, 15, x1, 17, WHITE)
    elif kind == "v":
        ir(4, 1, 6, 31, edge_col)
        ir(26, 1, 28, 31, edge_col)
        for y0, y1 in ((3, 12), (20, 29)):
            ir(15, y0, 17, y1, WHITE)
    elif kind in ("end_w", "end_e"):
        # threshold piano keys: bars across the strip, outer end stripe
        for x in (6, 11, 16, 21, 26):
            ir(x, 7, x + 3, 25, WHITE)
        if kind == "end_w":
            ir(2, 6, 4, 26, WHITE)
        else:
            ir(28, 6, 30, 26, WHITE)
        ir(2, 4, 30, 6, edge_col)
        ir(2, 26, 30, 28, edge_col)
    else:
        raise ValueError("unknown runway piece %r" % kind)
    return bytes(buf)


def render_parking_tile(ts, kind, asphalt):
    buf = bytearray(asphalt)
    # parking surfaces are a touch lighter than road asphalt (and never
    # byte-identical to the bare asphalt material tile)
    for i in range(0, len(buf), 4):
        for c in range(3):
            buf[i + c] = min(255, int(buf[i + c] * 1.06 + 0.5))

    def ir(x0, y0, x1, y1, rgba):
        rx0 = max(1, _s(ts, x0))
        ry0 = max(1, _s(ts, y0))
        rx1 = min(ts - 1, _s(ts, x1))
        ry1 = min(ts - 1, _s(ts, y1))
        if rx1 <= rx0:
            rx1 = min(ts - 1, rx0 + 1)
        if ry1 <= ry0:
            ry1 = min(ts - 1, ry0 + 1)
        _rect(buf, ts, ts, rx0, ry0, rx1, ry1, rgba)

    if kind == "blank":
        pass
    elif kind == "bay_h":
        ir(2, 8, 30, 10, WHITE)
        ir(2, 22, 30, 24, WHITE)
    elif kind == "bay_v":
        ir(8, 2, 10, 30, WHITE)
        ir(22, 2, 24, 30, WHITE)
    elif kind == "corner":
        ir(5, 6, 8, 26, WHITE)
        ir(5, 6, 27, 9, WHITE)
    else:
        raise ValueError("unknown parking piece %r" % kind)
    return bytes(buf)


# ---------------------------------------------------------------------------
# T2 entries builder

def build_t2_entries(ts, spec, renderers):
    ramps = {name: [jt.parse_hex(c) for c in cfg["ramp"]]
             for name, cfg in spec["materials"].items()}
    bases = {}
    for name in ("asphalt", "roof_a", "roof_b", "roof_c", "wall_south"):
        bases[name] = renderers[name].variant(0)
    wall_base = _wall_base(ts, ramps["wall_face"], 2600)
    entries = []

    def add(name, layer, material, family, recipe, data, cells=(1, 1),
            extra=None):
        cw, ch = cells
        alpha_class = "opaque" if layer == "ground" else "alpha"
        meta = {
            "name": name, "biome": "jungle", "layer": layer,
            "material": material, "mask": 0, "variant": 0,
            "alpha_class": alpha_class, "family": family,
            "recipe": recipe, "kind": "kit",
            "width": cw * ts, "height": ch * ts,
            "width_cells": cw, "height_cells": ch,
        }
        if extra:
            meta.update(extra)
        validate_entry_alpha(meta, data)
        if len(data) != cw * ts * ch * ts * 4:
            raise ValueError("%s: wrong pixel data size" % name)
        entries.append({"name": name, "meta": meta, "data": data})

    # road kit
    for piece in ROAD_PIECES:
        data = render_road_tile(ts, piece, bases["asphalt"], ramps)
        add("jungle_road_%s" % piece, "ground", "asphalt", "road",
            "road_%s" % piece, data, extra={"arms": ROAD_ARMS[piece]})

    # building kit: roofs, walls, south wall, rooftop details
    for rtype in ROOF_TYPES:
        mat = "roof_%s" % rtype
        for part in ROOF_PARTS:
            data = render_roof_tile(ts, rtype, part, bases[mat], ramps[mat])
            add("jungle_bld_roof_%s_%s" % (rtype, part), "ground", mat,
                "roof", "roof_kit", data)
    for style in WALL_STYLES:
        data = render_wall_tile(ts, style, wall_base, ramps)
        add("jungle_bld_wall_win_%s" % style, "ground", "wall_face",
            "wall", "wall_kit_%s" % style, data)
    data = render_south_wall_tile(ts, bases["wall_south"], ramps["wall_south"])
    add("jungle_bld_wall_south", "ground", "wall_south", "wall",
        "wall_south_kit", data)
    for kind in ("ac", "tank", "vent", "antenna"):
        data = render_roof_detail_tile(ts, kind, ramps)
        add("jungle_roof_%s" % kind, "tall", "concrete",
            "rooftop_detail", "roof_detail_%s" % kind, data)

    # trees
    for species in ("a", "b"):
        data = render_tree_crown(ts, species, 1, ramps)
        add("jungle_tree_%s_1x1" % species, "tall",
            "grass" if species == "a" else "jungle_floor",
            "tree", "tree_crown", data, cells=(1, 1))
        data = render_tree_crown(ts, species, 2, ramps)
        add("jungle_tree_%s_2x2" % species, "tall",
            "grass" if species == "a" else "jungle_floor",
            "tree", "tree_crown", data, cells=(2, 2))
    add("jungle_tree_trunk", "tall", "wall_south", "tree",
        "tree_trunk", render_tree_trunk(ts, ramps))
    add("jungle_tree_shadow", "decor", "jungle_floor", "tree",
        "tree_shadow", render_tree_shadow(ts))

    # shoreline decor and bank cliffs
    for kind, name in (("foam", "jungle_shore_foam"),
                       ("wet_sand", "jungle_shore_wet_sand"),
                       ("rocks", "jungle_shore_rocks")):
        data = render_shore_tile(ts, kind, ramps)
        add(name, "decor", "sand", "shore", "shore_%s" % kind, data)
    for side in ("n", "e", "s", "w"):
        data = render_bank_cliff_tile(ts, side, ramps)
        add("jungle_bank_cliff_%s" % side, "decor", "concrete", "bank",
            "bank_cliff", data)

    # runway and parking
    for kind, name in (("h", "jungle_runway_h"), ("v", "jungle_runway_v"),
                       ("end_w", "jungle_runway_end_w"),
                       ("end_e", "jungle_runway_end_e")):
        data = render_runway_tile(ts, kind, bases["asphalt"], ramps)
        add(name, "ground", "asphalt", "runway", "runway_%s" % kind, data)
    for kind, name in (("blank", "jungle_parking_blank"),
                       ("bay_h", "jungle_parking_bay_h"),
                       ("bay_v", "jungle_parking_bay_v"),
                       ("corner", "jungle_parking_corner")):
        data = render_parking_tile(ts, kind, bases["asphalt"])
        add(name, "ground", "asphalt", "parking",
            "parking_%s" % kind, data)

    return entries


# ---------------------------------------------------------------------------
# stamps.yaml validation and prefab rendering

STAMP_LAYER_ORDER = ("ground", "decor", "tall", "overlay")
STAMP_KINDS = ("road", "building", "rooftop_detail", "tree", "shoreline",
               "bank", "runway", "parking")


def validate_stamps(stamps_spec, entries_by_name, ts):
    """Validate stamps.yaml against the generated tiles and return a map."""
    if not isinstance(stamps_spec, dict):
        raise ValueError("stamps.yaml must contain a mapping")
    if stamps_spec.get("version") != 1:
        raise ValueError("stamps.yaml: unsupported version")
    if stamps_spec.get("biome") != "jungle":
        raise ValueError("stamps.yaml: biome must be jungle")
    terrain = stamps_spec.get("terrain_chars")
    if not isinstance(terrain, dict) or not terrain:
        raise ValueError("stamps.yaml: terrain_chars must be a mapping")
    chars = {}
    terrain_ctx = {}
    for ch, mat in terrain.items():
        if not isinstance(ch, str) or len(ch) != 1 or ch in (".", " "):
            raise ValueError("stamps.yaml: invalid terrain char %r" % (ch,))
        if ch in chars:
            raise ValueError("stamps.yaml: duplicate map char %r" % ch)
        if not isinstance(mat, str):
            raise ValueError("stamps.yaml: bad terrain material %r" % (mat,))
        chars[ch] = ("terrain", mat)
        terrain_ctx[ch] = mat

    stamps = stamps_spec.get("stamps")
    if not isinstance(stamps, dict) or not stamps:
        raise ValueError("stamps.yaml: stamps must be a mapping")
    stamp_ctx = {}
    by_name = {}
    order = []
    for name, cfg in stamps.items():
        if not isinstance(cfg, dict):
            raise ValueError("stamps.yaml: stamp %s must be a mapping" % name)
        ch = cfg.get("char")
        if not isinstance(ch, str) or len(ch) != 1 or ch in (".", " "):
            raise ValueError("stamps.yaml: %s has invalid char %r" %
                             (name, ch))
        if ch in chars:
            raise ValueError("stamps.yaml: duplicate map char %r" % ch)
        kind = cfg.get("kind")
        if kind not in STAMP_KINDS:
            raise ValueError("stamps.yaml: %s has unknown kind %r" %
                             (name, kind))
        width = cfg.get("width")
        height = cfg.get("height")
        if (not isinstance(width, int) or not isinstance(height, int) or
                width < 1 or height < 1):
            raise ValueError("stamps.yaml: %s has bad width/height" % name)
        layers = cfg.get("layers")
        if not isinstance(layers, dict) or not layers:
            raise ValueError("stamps.yaml: %s has no layers" % name)
        norm_layers = {}
        total_tiles = 0
        for layer, matrix in layers.items():
            if layer not in STAMP_LAYER_ORDER:
                raise ValueError("stamps.yaml: %s has unknown layer %r" %
                                 (name, layer))
            if (not isinstance(matrix, list) or len(matrix) != height or
                    any(not isinstance(row, list) or len(row) != width
                        for row in matrix)):
                raise ValueError("stamps.yaml: %s layer %s must be %dx%d" %
                                 (name, layer, width, height))
            occupied = set()
            rows_copy = []
            for cy, row in enumerate(matrix):
                row_copy = []
                for cx, cell in enumerate(row):
                    if not isinstance(cell, str):
                        raise ValueError("stamps.yaml: %s tile cell must be "
                                         "a string" % name)
                    if cell == ".":
                        row_copy.append(".")
                        continue
                    if cell not in entries_by_name:
                        raise ValueError("stamps.yaml: %s references unknown "
                                         "tile %s" % (name, cell))
                    meta = entries_by_name[cell]["meta"]
                    if meta.get("layer") != layer:
                        raise ValueError("stamps.yaml: %s tile %s is on "
                                         "layer %s, not %s" %
                                         (name, cell, meta.get("layer"),
                                          layer))
                    want_alpha = "opaque" if layer == "ground" else "alpha"
                    if meta.get("alpha_class") != want_alpha:
                        raise ValueError("stamps.yaml: %s tile %s has wrong "
                                         "alpha_class for layer %s" %
                                         (name, cell, layer))
                    if (cx, cy) in occupied:
                        raise ValueError("stamps.yaml: %s layer %s has "
                                         "overlapping tiles at %d,%d" %
                                         (name, layer, cx, cy))
                    cw = meta.get("width_cells", 1)
                    chh = meta.get("height_cells", 1)
                    if cx + cw > width or cy + chh > height:
                        raise ValueError("stamps.yaml: %s tile %s at %d,%d "
                                         "exceeds footprint" %
                                         (name, cell, cx, cy))
                    for fy in range(chh):
                        for fx in range(cw):
                            if (cx + fx, cy + fy) in occupied:
                                raise ValueError(
                                    "stamps.yaml: %s layer %s has "
                                    "overlapping footprint at %d,%d" %
                                    (name, layer, cx + fx, cy + fy))
                    for fy in range(chh):
                        for fx in range(cw):
                            occupied.add((cx + fx, cy + fy))
                            if fx == 0 and fy == 0:
                                continue
                            other = matrix[cy + fy][cx + fx]
                            if other != ".":
                                raise ValueError(
                                    "stamps.yaml: %s layer %s cell %d,%d "
                                    "is covered by multi-cell tile %s" %
                                    (name, layer, cx + fx, cy + fy, cell))
                    row_copy.append(cell)
                    total_tiles += 1
                rows_copy.append(row_copy)
            norm_layers[layer] = rows_copy
        if total_tiles == 0:
            raise ValueError("stamps.yaml: %s has no tiles" % name)
        entry = {
            "name": name, "char": ch, "kind": kind,
            "width": width, "height": height,
            "layers": norm_layers,
        }
        chars[ch] = ("stamp", name)
        stamp_ctx[ch] = entry
        by_name[name] = entry
        order.append(name)
    return {
        "terrain_chars": terrain_ctx,
        "stamps": stamp_ctx,
        "by_name": by_name,
        "order": order,
        "chars": chars,
    }


def render_stamp_prefab(stamp, data_by_name, meta_by_name, ts):
    """Composite one stamp prefab into a transparent RGBA buffer."""
    width = stamp["width"] * ts
    height = stamp["height"] * ts
    buf = _new(width, height)
    for layer in STAMP_LAYER_ORDER:
        matrix = stamp["layers"].get(layer)
        if not matrix:
            continue
        for cy, row in enumerate(matrix):
            for cx, cell in enumerate(row):
                if cell == ".":
                    continue
                meta = meta_by_name[cell]
                tw = meta.get("width_cells", 1) * ts
                th = meta.get("height_cells", 1) * ts
                blit_rgba(buf, width, height, data_by_name[cell], tw, th,
                          cx * ts, cy * ts)
    return width, height, bytes(buf)


def make_stamps_sheet(ts, result):
    """Contact sheet of every stamp in stamps.yaml prefab order."""
    ctx = result["context"]
    stamps_ctx = ctx["stamps"]
    data_by_name = {e["name"]: e["data"] for e in result["entries"]}
    meta_by_name = {e["name"]: e["meta"] for e in result["entries"]}
    items = []
    for name in stamps_ctx["order"]:
        stamp = stamps_ctx["by_name"][name]
        w, h, rgba = render_stamp_prefab(stamp, data_by_name, meta_by_name, ts)
        items.append((name, w, h, rgba))
    gap = max(4, ts // 4)
    width_limit = 5 * 4 * ts
    x = gap
    y = gap
    row_h = 0
    placed = []
    for name, w, h, rgba in items:
        if x > gap and x + w + gap > width_limit + gap:
            x = gap
            y += row_h + gap
            row_h = 0
        placed.append((x, y, w, h, rgba))
        x += w + gap
        row_h = max(row_h, h)
    width = max(width_limit, x)
    height = y + row_h + gap
    buf = bytearray(bytes((22, 23, 27, 255)) * (width * height))
    # checker background so alpha prefabs read clearly
    for by in range(0, height, 8):
        for bx in range(0, width, 8):
            c = (44, 46, 53, 255) if ((bx // 8 + by // 8) & 1) else \
                (34, 36, 42, 255)
            _rect(buf, width, height, bx, by, min(width, bx + 8),
                  min(height, by + 8), c)
    for ox, oy, w, h, rgba in placed:
        blit_rgba(buf, width, height, rgba, w, h, ox, oy)
    return width, height, bytes(buf)
