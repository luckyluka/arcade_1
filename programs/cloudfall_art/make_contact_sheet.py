#!/usr/bin/env python3
"""Export labeled native and 3x Cloudfall sheets plus the compiler strips."""

import struct
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RENDERED = ROOT / "rendered"
SHEET_ASSETS = (
    ("player", "PLAYER"),
    ("enemy_scout", "ENEMY_SCOUT"),
    ("enemy_interceptor", "ENEMY_INTERCEPTOR"),
    ("enemy_bomber", "ENEMY_BOMBER"),
    ("boss", "BOSS"),
    ("player_bullet", "PLAYER_BULLET"),
    ("enemy_bullet", "ENEMY_BULLET"),
    ("explosion_0", "EXPLOSION_0"),
    ("explosion_1", "EXPLOSION_1"),
    ("explosion_2", "EXPLOSION_2"),
    ("explosion_3", "EXPLOSION_3"),
    ("cloud_far", "CLOUD_FAR"),
    ("cloud_near", "CLOUD_NEAR"),
    *((f"digit_{digit}", f"DIGIT_{digit}") for digit in range(10)),
)

FONT = {
    "A": ("010", "101", "111", "101", "101"),
    "B": ("110", "101", "110", "101", "110"),
    "C": ("011", "100", "100", "100", "011"),
    "D": ("110", "101", "101", "101", "110"),
    "E": ("111", "100", "110", "100", "111"),
    "F": ("111", "100", "110", "100", "100"),
    "G": ("011", "100", "101", "101", "011"),
    "H": ("101", "101", "111", "101", "101"),
    "I": ("111", "010", "010", "010", "111"),
    "J": ("001", "001", "001", "101", "010"),
    "K": ("101", "101", "110", "101", "101"),
    "L": ("100", "100", "100", "100", "111"),
    "M": ("101", "111", "111", "101", "101"),
    "N": ("101", "111", "111", "111", "101"),
    "O": ("010", "101", "101", "101", "010"),
    "P": ("110", "101", "110", "100", "100"),
    "Q": ("010", "101", "101", "011", "001"),
    "R": ("110", "101", "110", "101", "101"),
    "S": ("011", "100", "010", "001", "110"),
    "T": ("111", "010", "010", "010", "010"),
    "U": ("101", "101", "101", "101", "111"),
    "V": ("101", "101", "101", "101", "010"),
    "W": ("101", "101", "111", "111", "101"),
    "X": ("101", "101", "010", "101", "101"),
    "Y": ("101", "101", "010", "010", "010"),
    "Z": ("111", "001", "010", "100", "111"),
    "0": ("111", "101", "101", "101", "111"),
    "1": ("010", "110", "010", "010", "111"),
    "2": ("110", "001", "010", "100", "111"),
    "3": ("110", "001", "010", "001", "110"),
    "4": ("101", "101", "111", "001", "001"),
    "5": ("111", "100", "110", "001", "110"),
    "6": ("011", "100", "110", "101", "010"),
    "7": ("111", "001", "010", "010", "010"),
    "8": ("010", "101", "010", "101", "010"),
    "9": ("010", "101", "011", "001", "110"),
    "_": ("000", "000", "000", "000", "111"),
}


def decode_png(path):
    data = path.read_bytes()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError(f"{path}: not a PNG")
    offset, compressed = 8, bytearray()
    width = height = color_type = bit_depth = None
    while offset < len(data):
        length = struct.unpack(">I", data[offset:offset + 4])[0]
        kind = data[offset + 4:offset + 8]
        payload = data[offset + 8:offset + 8 + length]
        offset += length + 12
        if kind == b"IHDR":
            width, height, bit_depth, color_type, compression, filtering, interlace = (
                struct.unpack(">IIBBBBB", payload)
            )
            if (bit_depth, color_type, compression, filtering, interlace) != (8, 6, 0, 0, 0):
                raise ValueError(f"{path}: expected non-interlaced RGBA8 PNG")
        elif kind == b"IDAT":
            compressed.extend(payload)
        elif kind == b"IEND":
            break
    raw = zlib.decompress(compressed)
    stride, bpp = width * 4, 4
    pixels = bytearray(height * stride)
    pos = 0
    for y in range(height):
        filter_type = raw[pos]
        pos += 1
        row = bytearray(raw[pos:pos + stride])
        pos += stride
        prior = pixels[(y - 1) * stride:y * stride] if y else bytearray(stride)
        for i in range(stride):
            left = row[i - bpp] if i >= bpp else 0
            up = prior[i]
            upper_left = prior[i - bpp] if i >= bpp else 0
            if filter_type == 1:
                row[i] = (row[i] + left) & 255
            elif filter_type == 2:
                row[i] = (row[i] + up) & 255
            elif filter_type == 3:
                row[i] = (row[i] + ((left + up) // 2)) & 255
            elif filter_type == 4:
                p = left + up - upper_left
                pa, pb, pc = abs(p - left), abs(p - up), abs(p - upper_left)
                predictor = left if pa <= pb and pa <= pc else up if pb <= pc else upper_left
                row[i] = (row[i] + predictor) & 255
            elif filter_type != 0:
                raise ValueError(f"{path}: unsupported PNG filter {filter_type}")
        pixels[y * stride:(y + 1) * stride] = row
    return width, height, pixels


def encode_png(path, width, height, pixels):
    def chunk(kind, payload):
        body = kind + payload
        return struct.pack(">I", len(payload)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    raw = bytearray()
    stride = width * 4
    for y in range(height):
        raw.append(0)
        raw.extend(pixels[y * stride:(y + 1) * stride])
    data = b"\x89PNG\r\n\x1a\n"
    data += chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
    data += chunk(b"IDAT", zlib.compress(raw, 9))
    data += chunk(b"IEND", b"")
    path.write_bytes(data)


def frame_png(asset_id):
    return decode_png(RENDERED / f"cloudfall.{asset_id}" / "base.png")


def make_strip(frame_ids, path):
    frames = [frame_png(asset_id) for asset_id in frame_ids]
    frame_width, frame_height = frames[0][:2]
    if any((w, h) != (frame_width, frame_height) for w, h, _ in frames):
        raise ValueError(f"{path.name}: inconsistent frame dimensions")
    width, height = frame_width * len(frames), frame_height
    pixels = bytearray(width * height * 4)
    for frame_index, (_, _, frame) in enumerate(frames):
        for y in range(height):
            src = y * frame_width * 4
            dst = (y * width + frame_index * frame_width) * 4
            pixels[dst:dst + frame_width * 4] = frame[src:src + frame_width * 4]
    encode_png(path, width, height, pixels)


def draw_pixel(pixels, width, x, y, color):
    offset = (y * width + x) * 4
    pixels[offset:offset + 4] = bytes((*color, 255))


def draw_label(pixels, width, x, y, text):
    for index, character in enumerate(text):
        glyph = FONT.get(character, FONT["_"])
        for gy, row in enumerate(glyph):
            for gx, bit in enumerate(row):
                if bit == "1":
                    draw_pixel(pixels, width, x + index * 4 + gx, y + gy, (240, 232, 198))


def make_sheet():
    images = []
    for asset_id, label in SHEET_ASSETS:
        image_width, image_height, image_pixels = frame_png(asset_id)
        images.append((label, image_width, image_height, image_pixels))

    columns, rows, cell_width, row_height, gap = 4, 6, 76, 64, 4
    width = columns * cell_width + (columns + 1) * gap
    height = rows * row_height + (rows + 1) * gap
    pixels = bytearray(width * height * 4)
    for y in range(height):
        for x in range(width):
            color = (42, 44, 58) if (x // 4 + y // 4) % 2 else (54, 57, 72)
            draw_pixel(pixels, width, x, y, color)

    for index, (label, image_width, image_height, image) in enumerate(images):
        column, row = index % columns, index // columns
        x0 = gap + column * (cell_width + gap)
        y0 = gap + row * (row_height + gap)
        image_x = x0 + (cell_width - image_width) // 2
        image_y = y0 + 2
        for y in range(image_height):
            src = y * image_width * 4
            for x in range(image_width):
                color = image[src + x * 4:src + x * 4 + 4]
                if color[3]:
                    dst = ((image_y + y) * width + image_x + x) * 4
                    pixels[dst:dst + 4] = color
        label_x = x0 + (cell_width - (len(label) * 4 - 1)) // 2
        draw_label(pixels, width, label_x, y0 + row_height - 7, label)

    encode_png(ROOT / "contact_sheet.png", width, height, pixels)
    scaled_width = width * 3
    expanded = bytearray(scaled_width * height * 3 * 4)
    for y in range(height):
        for x in range(width):
            source = (y * width + x) * 4
            block = pixels[source:source + 4] * 3
            for dy in range(3):
                destination = ((y * 3 + dy) * scaled_width + x * 3) * 4
                expanded[destination:destination + 12] = block
    encode_png(ROOT / "contact_sheet_3x.png", width * 3, height * 3, expanded)


def main():
    make_strip([f"explosion_{n}" for n in range(4)], ROOT / "explosion_strip.png")
    make_strip([f"digit_{n}" for n in range(10)], ROOT / "digits_strip.png")
    make_sheet()
    print(f"contact sheets and compiler strips exported ({len(SHEET_ASSETS)} assets)")


if __name__ == "__main__":
    main()
