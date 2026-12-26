#!/usr/bin/env python3
"""scalemock.py - offline S0 scale mock for FLYOVER.

Composites a 960x540 scene from the game assets as committed at HEAD:
  * the farm biome's 32x32 RGBA tile ground, rendered with draw_ground()'s
    scroll maths (bg_tiles_assets.h);
  * the current half-size RGBA ships (ship8_half_rgba.h);
  * the 8-bpp bolt/needle/orb effect frames and palettes;
  * the HUD bar and 5x7 font from flyover.c / archive/programs/text.h.

The same scene is written three times with the player sprite at 24, 36 and
48 px wide.  Every other sprite (enemies, bullets, pickups) is scaled from
the same base sprite width (39 px at HEAD) by the same factor using
nearest-neighbour resampling, for the mock only.

Nothing in games/flyover or the VM is touched.  Local reference frames in
spritegen/ref/ are read only to place beside the mocks and on the sheet;
they are never copied into the repository history.

Run from anywhere:  python3 spritegen/scalemock.py
Outputs:            work/scalemock/mock_24.png, mock_36.png, mock_48.png,
                    sheet.png, and a reference PNG beside the mocks.
"""
import re
import struct
import subprocess
import sys
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "work" / "scalemock"
REF_DIR = ROOT / "spritegen" / "ref"
REF_NAME = "aero_fighters_level4.pn.jpg"

W, H = 960, 540
HUD_H = 32
TS, COLS, ROWS = 32, 30, 68
VIS_ROWS = 18
BASE_SHIP_W = 39  # SHIP8_007_W at HEAD; player ship is the scale reference
BIOME = "farm"
SCROLL = 512


def git_show(rel):
    return subprocess.check_output(
        ["git", "show", f"HEAD:{rel}"], cwd=ROOT, text=True
    )


# ---------- PNG writer (stdlib only) ----------

def write_png(path, width, height, rgb):
    """Write an RGB bytearray/list as an 8-bit RGB PNG."""
    raw = bytearray()
    stride = width * 3
    for y in range(height):
        raw.append(0)  # filter type 0 (None)
        raw.extend(rgb[y * stride:(y + 1) * stride])

    def chunk(tag, data):
        body = tag + data
        return (struct.pack(">I", len(data)) + body +
                struct.pack(">I", zlib.crc32(body) & 0xffffffff))

    png = b"\x89PNG\r\n\x1a\n"
    png += chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(bytes(raw), 9))
    png += chunk(b"IEND", b"")
    Path(path).write_bytes(png)


# ---------- HEAD asset parsing ----------

def parse_bg_tiles(biome):
    text = git_show("games/flyover/bg_tiles_assets.h")
    tm = re.search(
        rf"static const unsigned int \*const bg_tiles_{biome}\[\] = \{{(.*?)\}};",
        text, re.S,
    )
    assert tm, "tile table"
    names = re.findall(r"(bg_\w+)", tm.group(1))
    mm = re.search(
        rf"static const unsigned char bg_map_{biome}"
        rf"\[BG_TILE_ROWS \* BG_TILE_COLS\] = \{{(.*?)\}};",
        text, re.S,
    )
    assert mm, "tile map"
    mapping = [int(x) for x in re.findall(r"\d+", mm.group(1))]
    assert len(mapping) == COLS * ROWS, (biome, len(mapping))

    tile_rows = {}
    for name in sorted(set(names)):
        am = re.search(
            rf"static const unsigned int {name}\[BG_TILE_PIXELS\] = \{{(.*?)\}};",
            text, re.S,
        )
        assert am, name
        vals = [int(x, 16) for x in re.findall(r"0x([0-9A-Fa-f]{8})", am.group(1))]
        assert len(vals) == TS * TS, name
        rows = []
        for y in range(TS):
            row = bytearray()
            for x in range(TS):
                v = vals[y * TS + x]
                row.extend((v & 255, (v >> 8) & 255, (v >> 16) & 255))
            rows.append(bytes(row))
        tile_rows[name] = rows
    return names, mapping, tile_rows


def render_ground(biome, scroll):
    names, mapping, tiles = parse_bg_tiles(biome)
    buf = bytearray(W * H * 3)
    sc = scroll % (ROWS * TS)
    b = sc // TS
    off = sc - b * TS
    for k in range(VIS_ROWS):
        r = (k - 1 - b) % ROWS
        y = off + (k - 1) * TS
        for c in range(COLS):
            tid = mapping[r * COLS + c]
            rows = tiles[names[tid]]
            for yy in range(TS):
                sy = y + yy
                if 0 <= sy < H:
                    dst = (sy * W + c * TS) * 3
                    buf[dst:dst + TS * 3] = rows[yy]
    return buf


def parse_rgba_ship_header(text):
    sprites = {}
    for m in re.finditer(r"#define SHIP8_(\d+)_W (\d+)\s*\n#define SHIP8_(\d+)_H (\d+)", text):
        sid = m.group(1)
        w, h = int(m.group(2)), int(m.group(4))
        am = re.search(
            rf"static const unsigned char ship8_{sid}_rgba\[\d+\] = \{{(.*?)\}};",
            text, re.S,
        )
        assert am, sid
        raw = bytes(int(x, 16) for x in re.findall(r"0x([0-9A-Fa-f]{2})", am.group(1)))
        assert len(raw) == w * h * 4, (sid, len(raw), w * h * 4)
        sprites[sid] = (w, h, raw)
    return sprites


def parse_indexed_sprite(text, frame_name, pal_name, w=64, h=64):
    am = re.search(
        rf"static const unsigned char {frame_name}\[{w * h}\] = \{{(.*?)\}};",
        text, re.S,
    )
    assert am, frame_name
    data = bytes(int(x, 16) for x in re.findall(r"0x([0-9A-Fa-f]{2})", am.group(1)))
    assert len(data) == w * h, frame_name
    pm = re.search(
        rf"static const unsigned int {pal_name}\[256\] = \{{(.*?)\}};",
        text, re.S,
    )
    assert pm, pal_name
    pal = [int(x, 16) for x in re.findall(r"0x([0-9A-Fa-f]{6,8})", pm.group(1))]
    assert len(pal) == 256, pal_name
    raw = bytearray(w * h * 4)
    for i, idx in enumerate(data):
        if idx == 0:
            continue
        v = pal[idx]
        raw[i * 4] = (v >> 16) & 255
        raw[i * 4 + 1] = (v >> 8) & 255
        raw[i * 4 + 2] = v & 255
        raw[i * 4 + 3] = 255
    return w, h, bytes(raw)


def load_font():
    text = git_show("archive/programs/text.h")
    m = re.search(
        r"static const unsigned char arcade1_text_font\[64 \* 8\] = \{(.*?)\};",
        text, re.S,
    )
    assert m, "font"
    body = re.sub(r"/\*.*?\*/", "", m.group(1), flags=re.S)
    data = bytes(int(x, 16) for x in re.findall(r"0x([0-9A-Fa-f]{2})", body))
    assert len(data) == 64 * 8, len(data)
    return data


# ---------- image operations ----------

def rgb565(r, g, b):
    """Match arcade1_rgb() truncation and the video's RGB565 expansion."""
    r5 = (r >> 3) & 31
    g6 = (g >> 2) & 63
    b5 = (b >> 3) & 31
    return (((r5 << 3) | (r5 >> 2)),
            ((g6 << 2) | (g6 >> 4)),
            ((b5 << 3) | (b5 >> 2)))


def fill_rect(buf, x, y, w, h, color, buf_w=W, buf_h=H):
    if w <= 0 or h <= 0:
        return
    x0, y0 = max(0, x), max(0, y)
    x1, y1 = min(buf_w, x + w), min(buf_h, y + h)
    if x0 >= x1 or y0 >= y1:
        return
    row = bytes(color) * (x1 - x0)
    for yy in range(y0, y1):
        dst = (yy * buf_w + x0) * 3
        buf[dst:dst + (x1 - x0) * 3] = row


def draw_text(buf, font, x, y, text, color, scale=1, buf_w=W, buf_h=H):
    for ch in text:
        code = ord(ch)
        if 0x20 <= code <= 0x5F:
            base = (code - 0x20) * 8
            for gy in range(7):
                bits = font[base + gy]
                for gx in range(5):
                    if bits & (0x80 >> gx):
                        if scale == 1:
                            fill_rect(buf, x + gx, y + gy, 1, 1, color,
                                      buf_w, buf_h)
                        else:
                            fill_rect(buf, x + gx * scale, y + gy * scale,
                                      scale, scale, color, buf_w, buf_h)
        x += 8 * scale


def text_u32(buf, font, x, y, value, digits, color):
    for i in range(digits - 1, -1, -1):
        draw_text(buf, font, x + i * 8, y, chr(ord('0') + value % 10), color)
        value //= 10


def scale_nearest(w, h, rgba, factor):
    tw = max(1, (w * factor + BASE_SHIP_W // 2) // BASE_SHIP_W)
    th = max(1, (h * factor + BASE_SHIP_W // 2) // BASE_SHIP_W)
    out = bytearray(tw * th * 4)
    for y in range(th):
        sy = min(h - 1, int((y + 0.5) * h / th))
        for x in range(tw):
            sx = min(w - 1, int((x + 0.5) * w / tw))
            si = (sy * w + sx) * 4
            di = (y * tw + x) * 4
            out[di:di + 4] = rgba[si:si + 4]
    return tw, th, bytes(out)


def blit_rgba(buf, x, y, w, h, rgba):
    for sy in range(h):
        dy = y + sy
        if not 0 <= dy < H:
            continue
        for sx in range(w):
            dx = x + sx
            if not 0 <= dx < W:
                continue
            si = (sy * w + sx) * 4
            a = rgba[si + 3]
            if a == 0:
                continue
            di = (dy * W + dx) * 3
            if a == 255:
                buf[di] = rgba[si]
                buf[di + 1] = rgba[si + 1]
                buf[di + 2] = rgba[si + 2]
            else:
                inv = 255 - a
                buf[di] = (rgba[si] * a + buf[di] * inv) // 255
                buf[di + 1] = (rgba[si + 1] * a + buf[di + 1] * inv) // 255
                buf[di + 2] = (rgba[si + 2] * a + buf[di + 2] * inv) // 255


def blit_center(buf, cx, cy, w, h, rgba):
    blit_rgba(buf, cx - w // 2, cy - h // 2, w, h, rgba)


# ---------- scene ----------

# Same composition for all three scales; positions are screen centres.
ENEMIES = [
    ("003", 130, 100), ("008", 360, 92), ("009", 600, 100), ("010", 830, 96),
    ("011", 240, 232), ("012", 480, 224), ("014", 720, 232),
    ("015", 130, 352), ("016", 830, 348), ("003", 480, 350),
]
SHOTS = [
    # the player's bolt stream, upward
    ("bolt", 452, 404), ("bolt", 468, 356), ("bolt", 482, 308),
    ("bolt", 496, 356), ("bolt", 512, 404),
    # enemy needles falling
    ("needle", 150, 176), ("needle", 296, 158), ("needle", 418, 202),
    ("needle", 586, 164), ("needle", 702, 206), ("needle", 808, 288),
    ("needle", 214, 304), ("needle", 656, 306),
]
PICKUPS = [
    ("green", 96, 430), ("cyan", 864, 414), ("orange", 620, 398),
]


def draw_hud(buf, font, vals):
    c_hud = rgb565(0x18, 0x1C, 0x28)
    c_score = rgb565(0xFF, 0xE0, 0x60)
    c_lives = rgb565(0x7B, 0xE3, 0xF7)
    c_edge = rgb565(0x42, 0x59, 0x7B)
    c_sub = rgb565(0xDE, 0xE7, 0xF7)
    c_warn = rgb565(0xFF, 0x40, 0x40)
    c_hp = rgb565(0x4C, 0xE0, 0x5A)
    white = rgb565(0xFF, 0xFF, 0xFF)

    fill_rect(buf, 0, 0, W, HUD_H, c_hud)
    draw_text(buf, font, 8, 8, "SCORE", white)
    text_u32(buf, font, 92, 8, vals["score"], 6, c_score)
    draw_text(buf, font, 192, 8, "X", c_sub)
    text_u32(buf, font, 208, 8, vals["mult"], 1, c_sub)
    draw_text(buf, font, 236, 8, "LIVES", white)
    text_u32(buf, font, 324, 8, vals["lives"], 1, c_lives)
    draw_text(buf, font, 356, 8, "WAVE", white)
    text_u32(buf, font, 428, 8, vals["wave"], 2, c_score)
    draw_text(buf, font, 476, 8, "BOMB", white)
    text_u32(buf, font, 548, 8, vals["bombs"], 2, c_score)
    draw_text(buf, font, 596, 8, "HP", white)
    for i in range(vals["hull"]):
        col = c_warn if (i < vals["hp"] and vals["hp"] == 1) else (
            c_hp if i < vals["hp"] else c_edge)
        fill_rect(buf, 636 + i * 24, 8, 20, 16, col)
    draw_text(buf, font, 816, 8, "ALT", white)
    text_u32(buf, font, 872, 8, vals["alt"], 4, c_sub)


def build_mock(target_w, assets, font, ground):
    ships, fx = assets
    buf = bytearray(ground)
    factor = target_w  # scale_nearest() divides by BASE_SHIP_W

    for sid, cx, cy in ENEMIES:
        w, h, raw = ships[sid]
        tw, th, scaled = scale_nearest(w, h, raw, factor)
        blit_center(buf, cx, cy, tw, th, scaled)

    for kind, cx, cy in SHOTS:
        w, h, raw = fx[kind]
        tw, th, scaled = scale_nearest(w, h, raw, factor)
        blit_center(buf, cx, cy, tw, th, scaled)

    for kind, cx, cy in PICKUPS:
        w, h, raw = fx[f"orb_{kind}"]
        tw, th, scaled = scale_nearest(w, h, raw, factor)
        blit_center(buf, cx, cy, tw, th, scaled)

    # Player: bottom-centre at the game's 16 px bottom margin.
    pw, ph, praw = ships["007"]
    tw, th, scaled = scale_nearest(pw, ph, praw, factor)
    assert tw == target_w, (tw, target_w)
    blit_center(buf, W // 2, H - 16 - th // 2, tw, th, scaled)

    draw_hud(buf, font, {
        "score": 2200, "mult": 1, "lives": 3, "wave": 2,
        "bombs": 0, "hull": 3, "hp": 3, "alt": 645,
    })
    return buf


def load_reference(path):
    """Return (w, h, rgb) for a reference image; Pillow, else ImageMagick."""
    try:
        from PIL import Image  # spritegen already depends on Pillow
        im = Image.open(path).convert("RGB")
        return im.width, im.height, im.tobytes()
    except ImportError:
        tmp = OUT / "_ref_tmp.ppm"
        subprocess.run(["convert", str(path), "PPM:" + str(tmp)], check=True)
        data = tmp.read_bytes()
        tmp.unlink()
        # P6 PPM
        idx = 0
        tokens = []
        while len(tokens) < 4:
            while data[idx:idx + 1].isspace():
                idx += 1
            if data[idx:idx + 1] == b"#":
                while data[idx:idx + 1] != b"\n":
                    idx += 1
                continue
            start = idx
            while not data[idx:idx + 1].isspace():
                idx += 1
            tokens.append(data[start:idx])
        idx += 1
        assert tokens[0] == b"P6"
        w, h = int(tokens[1]), int(tokens[2])
        return w, h, data[idx:idx + w * h * 3]


def build_sheet(mocks, ref_src, ref_png, font):
    ref_w, ref_h, ref_rgb = load_reference(ref_src)
    write_png(ref_png, ref_w, ref_h, ref_rgb)

    margin = 16
    gap = 16
    label_h = 28
    panel_w, panel_h = W, H
    sheet_w = margin * 2 + panel_w * 2 + gap
    sheet_h = margin * 2 + (label_h + panel_h) * 2 + gap
    sheet = bytearray(bytes((14, 17, 22)) * (sheet_w * sheet_h))
    bg = rgb565(0x14, 0x18, 0x22)
    label_col = rgb565(0xDE, 0xE7, 0xF7)
    accent = rgb565(0xFF, 0xE0, 0x60)
    border = rgb565(0x42, 0x59, 0x7B)

    panels = [
        (mocks[24], "24 PX WIDE (2.5% OF 960) - SCALE 0.62X FROM HEAD 39 PX"),
        (mocks[36], "36 PX WIDE (3.75% OF 960) - SCALE 0.92X FROM HEAD 39 PX"),
        (mocks[48], "48 PX WIDE (5.0% OF 960) - SCALE 1.23X FROM HEAD 39 PX"),
        (None, f"REFERENCE - AERO FIGHTERS LEVEL 4 ({ref_w}X{ref_h} NATIVE)"),
    ]
    for i, (buf, label) in enumerate(panels):
        col = i % 2
        row = i // 2
        px = margin + col * (panel_w + gap)
        py = margin + row * (label_h + panel_h + gap)
        draw_text(sheet, font, px + 4, py + 6, label,
                  accent if i == 3 else label_col, scale=2,
                  buf_w=sheet_w, buf_h=sheet_h)
        top = py + label_h
        if buf is None:
            fill_rect(sheet, px, top, panel_w, panel_h, bg,
                      sheet_w, sheet_h)
            # centre the native reference at 1:1, letterboxed on the panel
            ox = px + (panel_w - ref_w) // 2
            oy = top + (panel_h - ref_h) // 2
            for yy in range(ref_h):
                dst = ((oy + yy) * sheet_w + ox) * 3
                src = yy * ref_w * 3
                sheet[dst:dst + ref_w * 3] = ref_rgb[src:src + ref_w * 3]
        else:
            for yy in range(panel_h):
                dst = ((top + yy) * sheet_w + px) * 3
                src = yy * panel_w * 3
                sheet[dst:dst + panel_w * 3] = buf[src:src + panel_w * 3]
        # thin panel border
        fill_rect(sheet, px, top, panel_w, 1, border, sheet_w, sheet_h)
        fill_rect(sheet, px, top + panel_h - 1, panel_w, 1, border,
                  sheet_w, sheet_h)
        fill_rect(sheet, px, top, 1, panel_h, border, sheet_w, sheet_h)
        fill_rect(sheet, px + panel_w - 1, top, 1, panel_h, border,
                  sheet_w, sheet_h)
    write_png(OUT / "sheet.png", sheet_w, sheet_h, sheet)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    ground = render_ground(BIOME, SCROLL)
    ships = parse_rgba_ship_header(git_show("games/flyover/ship8_half_rgba.h"))
    bolt_text = git_show("games/flyover/effects/bolt_cyan/bolt_cyan_assets.h")
    needle_text = git_show("games/flyover/effects/needle_cyan/needle_cyan_assets.h")
    orb_text = git_show("games/flyover/orb_pickup_assets.h")
    fx = {
        "bolt": parse_indexed_sprite(bolt_text, "bolt_cyan_f00", "bolt_cyan_pal_main"),
        "needle": parse_indexed_sprite(needle_text, "needle_cyan_f00",
                                       "needle_cyan_pal_main"),
        "orb_green": parse_indexed_sprite(orb_text, "orb_green_f00",
                                          "orb_pickup_pal_main"),
        "orb_cyan": parse_indexed_sprite(orb_text, "orb_cyan_f00",
                                         "orb_pickup_pal_main"),
        "orb_orange": parse_indexed_sprite(orb_text, "orb_orange_f00",
                                           "orb_pickup_pal_main"),
    }
    font = load_font()
    assets = (ships, fx)

    buffers = {}
    for target_w in (24, 36, 48):
        buf = build_mock(target_w, assets, font, ground)
        buffers[target_w] = buf
        write_png(OUT / f"mock_{target_w}.png", W, H, buf)

    ref_src = REF_DIR / REF_NAME
    if ref_src.exists():
        build_sheet(buffers, ref_src, OUT / "reference_aero_fighters_level4.png",
                    font)
        print("reference:", ref_src.relative_to(ROOT))
    else:
        print("reference: none under spritegen/ref/", file=sys.stderr)
    print("wrote", OUT.relative_to(ROOT), "mock_24/36/48.png"
          + (" sheet.png" if ref_src.exists() else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
