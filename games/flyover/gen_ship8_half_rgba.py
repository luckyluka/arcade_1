#!/usr/bin/env python3
"""gen_ship8_half_rgba.py - build FLYOVER's styled half-size RGBA ships.

Reads the full-size palette-indexed ship kits (games/flyover/ship8_*_assets.h)
and emits games/flyover/ship8_half_rgba.h: the same SHIP8_*_W / SHIP8_*_H
macros and ship8_*_rgba arrays as before, but re-rendered as 32-bit RGBA
sprites that match the procedural RGBA tile backgrounds:

  * 2x2 box downsample to half width/height, with proportional edge alpha;
  * each source colour is mapped into a small muted material palette
    (steel-blue, warm stone, rust accent, deep ink), keeping source
    luminance detail and 12% of the original colour;
  * a deterministic value-noise grain, gentle top-left light and a
    top-left highlight / bottom-right shade on silhouette edges, like the
    tile generator's bump lighting.

No palette bank is used (bank 6 and the old ship8 palette uploads are
untouched/legacy). stdlib only, deterministic, no clock or randomness.

Run from anywhere:  python3 games/flyover/gen_ship8_half_rgba.py
Check staleness:    python3 games/flyover/gen_ship8_half_rgba.py --check
"""
import math
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
IDS = ("003", "007", "008", "009", "010", "011",
       "012", "013", "014", "015", "016")
OUT = HERE / "ship8_half_rgba.h"

# Muted material ramps: (shadow, mid, highlight).  Chosen to sit beside
# the RGBA tile art rather than the old saturated 8-bpp palettes.
RAMPS = {
    "blue":  ((22, 50, 78), (62, 112, 150), (136, 184, 208)),
    "metal": ((66, 78, 88), (154, 166, 166), (232, 234, 218)),
    "red":   ((94, 36, 32), (178, 78, 58), (226, 146, 110)),
    "green": ((34, 72, 56), (80, 134, 92), (160, 192, 128)),
    "ink":   ((16, 24, 34), (28, 40, 52), (52, 68, 82)),
}


def parse_asset(ship_id):
    txt = (HERE / f"ship8_{ship_id}_assets.h").read_text()
    w = int(re.search(rf"#define SHIP8_{ship_id}_W (\d+)", txt).group(1))
    h = int(re.search(rf"#define SHIP8_{ship_id}_H (\d+)", txt).group(1))
    cm = re.search(
        rf"static const unsigned char ship8_{ship_id}_c\[\d+\] = \{{(.*?)\}};",
        txt, re.S,
    )
    data = bytes(int(x, 16) for x in re.findall(r"0x([0-9A-Fa-f]{2})", cm.group(1)))
    assert len(data) == w * h, (ship_id, len(data), w * h)
    pm = re.search(
        rf"static const unsigned int ship8_{ship_id}_pal_main\[256\] = \{{(.*?)\}};",
        txt, re.S,
    )
    pal = [int(x, 16) for x in re.findall(r"0x([0-9A-Fa-f]{6,8})", pm.group(1))]
    assert len(pal) == 256, (ship_id, len(pal))
    rgb = [((v >> 16) & 255, (v >> 8) & 255, v & 255) for v in pal]
    return w, h, data, rgb


def clamp(v, lo=0.0, hi=255.0):
    return lo if v < lo else hi if v > hi else v


def smooth(t):
    t = 0.0 if t < 0.0 else 1.0 if t > 1.0 else t
    return t * t * (3.0 - 2.0 * t)


def hash2(x, y, seed):
    h = (x * 374761393 + y * 668265263 + seed * 1442695043) & 0xffffffff
    h = ((h ^ (h >> 13)) * 1274126177) & 0xffffffff
    h ^= h >> 16
    return (h & 0xffffff) / 16777215.0


def pnoise(u, v, px, py, seed):
    iu = math.floor(u)
    fu = u - iu
    iu %= px
    iv = math.floor(v)
    fv = v - iv
    iv %= py
    su = smooth(fu)
    sv = smooth(fv)
    a = hash2(iu, iv, seed)
    b = hash2((iu + 1) % px, iv, seed)
    c = hash2(iu, (iv + 1) % py, seed)
    d = hash2((iu + 1) % px, (iv + 1) % py, seed)
    ab = a + (b - a) * su
    cd = c + (d - c) * su
    return ab + (cd - ab) * sv


def fbm(u, v, px, py, seed, octaves=3, gain=0.5):
    total = 0.0
    amp = 1.0
    norm = 0.0
    for o in range(octaves):
        f = 1 << o
        total += pnoise(u * f, v * f, px * f, py * f, seed + o * 101) * amp
        norm += amp
        amp *= gain
    return total / norm


def ramp3(ramp, t):
    a, b, c = ramp
    if t < 0.5:
        u = t * 2.0
        return tuple(a[i] + (b[i] - a[i]) * u for i in range(3))
    u = (t - 0.5) * 2.0
    return tuple(b[i] + (c[i] - b[i]) * u for i in range(3))


def style_ship(ship_id):
    w, h, data, rgb = parse_asset(ship_id)
    assert w % 2 == 0 and h % 2 == 0, (ship_id, w, h)
    nw, nh = w // 2, h // 2
    # 2x2 box average with coverage alpha (zero alpha = transparent).
    avg = [[None] * nw for _ in range(nh)]
    for y in range(nh):
        for x in range(nw):
            vals = []
            for dy in (0, 1):
                row = (2 * y + dy) * w + 2 * x
                for dx in (0, 1):
                    v = data[row + dx]
                    if v:
                        vals.append(rgb[v])
            if not vals:
                continue
            r = sum(c[0] for c in vals) / len(vals)
            g = sum(c[1] for c in vals) / len(vals)
            b = sum(c[2] for c in vals) / len(vals)
            avg[y][x] = (r, g, b, len(vals) * 255 // 4)

    seed = int(ship_id)
    out = [[(0, 0, 0, 0)] * nw for _ in range(nh)]
    for y in range(nh):
        for x in range(nw):
            v = avg[y][x]
            if v is None:
                continue
            r, g, b, a = v
            mx = max(r, g, b)
            mn = min(r, g, b)
            lum = 0.299 * r + 0.587 * g + 0.114 * b
            sat = (mx - mn) / (mx + 1e-6)
            if lum < 58 or (mx < 78 and sat < 0.35):
                mat = "ink"
            elif b > r + 20 and b >= g - 10:
                mat = "blue"
            elif r > b + 35 and r > g + 8:
                mat = "red"
            elif g > r + 12 and g > b + 8:
                mat = "green"
            else:
                mat = "metal"
            if mat == "ink":
                col = ramp3(RAMPS[mat], clamp((lum - 10) / 70))
            else:
                col = ramp3(RAMPS[mat], clamp((lum - 40) / 170))
                col = tuple(col[i] * 0.88 + (r, g, b)[i] * 0.12
                            for i in range(3))

            # Same periodic value-noise family as gen_bg_tiles.py, plus a
            # gentle top-left key light.
            n = fbm(3.0 * (x + 0.5) / nw, 4.0 * (y + 0.5) / nh,
                    3, 4, seed * 31 + 7, 3)
            d = (n - 0.5) * 18.0
            light = 1.06 - 0.14 * (0.55 * (x / nw) + 0.45 * (y / nh))
            r2 = (col[0] + d) * light
            g2 = (col[1] + d) * light
            b2 = (col[2] + d) * light

            def opaque(xx, yy):
                return 0 <= xx < nw and 0 <= yy < nh and avg[yy][xx] is not None

            # Bevel: top/left silhouette edges catch light, bottom/right
            # edges fall into shade, echoing the tile bump lighting.
            if not opaque(x - 1, y) or not opaque(x, y - 1):
                r2 += 16.0
                g2 += 16.0
                b2 += 14.0
            if not opaque(x + 1, y) or not opaque(x, y + 1):
                r2 *= 0.86
                g2 *= 0.86
                b2 *= 0.88
            out[y][x] = (int(clamp(r2) + 0.5), int(clamp(g2) + 0.5),
                         int(clamp(b2) + 0.5), a)

    raw = bytearray(nw * nh * 4)
    i = 0
    for row in out:
        for r, g, b, a in row:
            raw[i] = r
            raw[i + 1] = g
            raw[i + 2] = b
            raw[i + 3] = a
            i += 4
    return nw, nh, bytes(raw)


def emit():
    lines = [
        "/* GENERATED by gen_ship8_half_rgba.py - styled half-size RGBA ships.",
        " * 2x2 downsample + muted material repaint + deterministic tile-style",
        " * grain/light/rim; 4 bytes per pixel R,G,B,A. Do not edit. */",
        "",
    ]
    for ship_id in IDS:
        w, h, raw = style_ship(ship_id)
        lines += [
            f"#define SHIP8_{ship_id}_W {w}",
            f"#define SHIP8_{ship_id}_H {h}",
            "",
            f"static const unsigned char ship8_{ship_id}_rgba[{len(raw)}] = {{",
        ]
        for i in range(0, len(raw), 32):
            chunk = raw[i:i + 32]
            lines.append("    " + " ".join(
                f"0x{r:02X},0x{g:02X},0x{b:02X},0x{a:02X},"
                for r, g, b, a in (chunk[j:j + 4] for j in range(0, len(chunk), 4))
            ))
        lines += ["};", ""]
    return "\n".join(lines).rstrip() + "\n"


def main():
    text = emit()
    if "--check" in sys.argv[1:]:
        if not OUT.exists() or OUT.read_text() != text:
            print(f"stale: run python3 {Path(__file__).name}", file=sys.stderr)
            return 1
        print(f"ok {OUT.relative_to(HERE.parent.parent)}")
        return 0
    OUT.write_text(text)
    print(f"wrote {OUT.relative_to(HERE.parent.parent)} "
          f"({len(IDS)} ships, {OUT.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
