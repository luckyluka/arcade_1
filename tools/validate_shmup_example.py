#!/usr/bin/env python3
"""Build and validate the tiny Shmup v1 example using Python's stdlib."""

import argparse
import re
import struct
import zlib
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


PACK_ID = 0x445241474F4E0001
BAT_ID = 0x01000001
PLAYER_ID = 0x01000010
BOLT_ID = 0x02000001
TILE_ID = 0x03000021
TILE_KEY = 33
SHIP_PROFILE = 0x00001001
BAT_PROFILE = 0x00001002
WEAPON_PROFILE = 0x00002001
BAT_MOTION = 0x00002002
SCORE_PROFILE = 0x00003001
BAT_FIRE = 0x00003002
PLAYER_FIRE = 0x00003003
SCROLL_PROFILE = 0x00004001
BAT_ANIMATION = 0x00009001


def align4(value):
    return (value + 3) & ~3


def worst_chunk_bytes(rows):
    return 64 + 3 * (align4(2 * (rows + 1)) + align4(60 * rows))


def average_two_chunk_bytes(rows):
    return 64 + 3 * (align4(2 * (rows + 1)) + align4(30 * rows))


def require(condition, message):
    if not condition:
        raise ValueError(message)


def motion_block(kind, vx, vy, min_x, max_x, target_y=0, hover_ticks=0):
    return struct.pack("<BBHhhhhhH", kind, 0, 0, vx, vy, min_x, max_x,
                       target_y, hover_ticks)


def fire_block(pattern, cooldown, projectile, speed_y, speed_x=0,
               spread=0, first_delay=0, tell=0, damage=1,
               hitbox_w=0, hitbox_h=0):
    return struct.pack("<BBHHHIhhHBBBBH", pattern, 0, cooldown,
                       first_delay, tell, projectile, speed_y, speed_x,
                       spread, damage, hitbox_w, hitbox_h, 0, 0)


def solid_rgba(width, height, rgba):
    return bytes(rgba) * (width * height)


def build_aset():
    strings = b"bat\0player\0bolt\0ground\0"
    string_offsets = {"bat": 0, "player": 4, "bolt": 11, "ground": 16}
    assets = [
        (BAT_ID, 2, 0, 1, BAT_PROFILE, BAT_ANIMATION, "bat", 16, 16,
         (220, 80, 72, 255)),
        (PLAYER_ID, 1, 0, 1, 0, 0, "player", 24, 24,
         (90, 160, 235, 255)),
        (BOLT_ID, 3, 0, 1, 0, 0, "bolt", 4, 12,
         (255, 235, 110, 255)),
        (TILE_ID, 4, 33, 1, 0, 0, "ground", 32, 32,
         (56, 120, 78, 255)),
    ]
    blocks = [
        (SHIP_PROFILE, 5, struct.pack("<IHHHH", PLAYER_ID, 3, 768, 12, 12)),
        (BAT_PROFILE, 1, struct.pack("<BBHIIIHH", 1, 0, 100, BAT_MOTION,
                         BAT_FIRE, 0, 16, 16)),
        (WEAPON_PROFILE, 6, struct.pack("<IHH", PLAYER_FIRE, 0, 1)),
        (BAT_MOTION, 2, motion_block(1, 256, 256, 32, 928)),
        (SCORE_PROFILE, 7, struct.pack("<HBB8H", 120, 1, 1, 0, 0, 0, 0,
                                       0, 0, 0, 0)),
        (BAT_FIRE, 3, fire_block(1, 45, BOLT_ID, 768, hitbox_w=4,
                     hitbox_h=10)),
        (PLAYER_FIRE, 3, fire_block(1, 9, BOLT_ID, -1792, hitbox_w=4,
                        hitbox_h=12)),
        (SCROLL_PROFILE, 8, struct.pack("<BBH", 2, 0, 0) +
         struct.pack("<IhBB", 0, 1000, 1, 0) +
         struct.pack("<IhBB", 65535, 1000, 1, 0)),
    ]
    animation = (struct.pack("<BBH", 1, 0, 22) +
                 struct.pack("<BBBBHBBBBHI", 0, 0, 1, 0, 1, 0, 0, 0, 0,
                             0, 20) + struct.pack("<H", 0))
    blocks.append((BAT_ANIMATION, 9, animation))
    assets.sort(key=lambda row: row[0])
    blocks.sort(key=lambda row: row[0])

    asset_offset = 48
    behavior_offset = asset_offset + 32 * len(assets)
    string_offset = behavior_offset + 12 * len(blocks)
    block_cursor = align4(string_offset + len(strings))
    behavior_rows = []
    block_data = bytearray()
    for behavior_id, kind, payload in blocks:
        block_cursor = align4(block_cursor)
        behavior_rows.append((behavior_id, kind, len(payload), block_cursor))
        block_data.extend(bytes(block_cursor - align4(string_offset +
                                   len(strings)) -
                    len(block_data)))
        block_data.extend(payload)
        block_cursor += len(payload)

    pixel_cursor = align4(block_cursor)
    pixel_offsets = {}
    pixel_data = {}
    for asset_id, _, _, _, _, _, _, width, height, color in assets:
        pixel_offsets[asset_id] = pixel_cursor
        pixel_data[asset_id] = solid_rgba(width, height, color)
        pixel_cursor += len(pixel_data[asset_id])
    total_bytes = align4(pixel_cursor)
    result = bytearray(total_bytes)
    struct.pack_into("<4sHHIIQ", result, 0, b"SMAP", 1, 48, total_bytes, 0,
                     PACK_ID)
    struct.pack_into("<IHHIHHII", result, 24, asset_offset, len(assets), 32,
                     behavior_offset, len(blocks), 12, string_offset,
                     len(strings))

    for index, (asset_id, kind, tile_id, frame_count, profile_id,
                animation_id, name, width, height, _) in enumerate(assets):
        struct.pack_into("<IBBBBIIIIHHI", result, asset_offset + index * 32,
                         asset_id, kind, 1, tile_id, frame_count, profile_id,
                         animation_id, pixel_offsets[asset_id],
                         len(pixel_data[asset_id]), width, height,
                         string_offsets[name])
        begin = pixel_offsets[asset_id]
        result[begin:begin + len(pixel_data[asset_id])] = pixel_data[asset_id]

    for index, (behavior_id, kind, size, offset) in enumerate(behavior_rows):
        struct.pack_into("<IBBHI", result, behavior_offset + index * 12,
                         behavior_id, kind, 1, size, offset)
    result[string_offset:string_offset + len(strings)] = strings
    result[align4(string_offset + len(strings)):block_cursor] = block_data
    struct.pack_into("<I", result, 12, zlib.crc32(result[48:]))
    return bytes(result)


def build_chunk():
    result = bytearray(64)
    result[:4] = b"SMTC"
    struct.pack_into("<HHHHBBH", result, 4, 1, 64, 0, 1, 30, 3, 0)
    layers = ((0, [TILE_KEY] * 30), (1, [0] * 30), (2, [0] * 30))
    for index, (layer_id, cells) in enumerate(layers):
        while len(result) % 4:
            result.append(0)
        row_offset = len(result)
        tokens = bytearray()
        start = 0
        for cell_index in range(1, len(cells) + 1):
            if cell_index == len(cells) or cells[cell_index] != cells[start]:
                tokens.extend((cell_index - start, cells[start]))
                start = cell_index
        result.extend(struct.pack("<HH", 0, len(tokens)))
        while len(result) % 4:
            result.append(0)
        data_offset = len(result)
        result.extend(tokens)
        while len(result) % 4:
            result.append(0)
        struct.pack_into("<BBHIII", result, 16 + index * 16, layer_id, 1,
                         0, row_offset, data_offset, len(tokens))
    return bytes(result)


def build_level():
    events = (
        struct.pack("<IBBBBIhhhhI", 0, 1, 0, 1, 0, BAT_ID,
                    480, 120, 0, 0, 0) +
        struct.pack("<IBBBBIhhhhI", 600, 2, 0, 0, 0, 0,
                    0, 0, 0, 0, 0)
    )
    motion = motion_block(1, 256, 256, 32, 928)
    fire = fire_block(3, 30, BOLT_ID, 768, spread=256, hitbox_w=4,
                      hitbox_h=10)
    override = struct.pack("<IHH", BAT_ID, 7, 2) + motion + fire
    require(len(override) == 48, "override must be 48 bytes")
    chunk_ids = struct.pack("<I", 1)
    total_bytes = 80 + len(events) + len(override) + len(chunk_ids)
    result = bytearray(80)
    result[:4] = b"SMLV"
    struct.pack_into("<HHIIQ", result, 4, 1, 80, total_bytes, 0, PACK_ID)
    struct.pack_into("<IIIII", result, 24, 0x12345678, SHIP_PROFILE,
                     WEAPON_PROFILE, 0, SCORE_PROFILE)
    struct.pack_into("<I", result, 44, SCROLL_PROFILE)
    struct.pack_into("<HHHHBBHIIIQ", result, 48, 1, 2, 1, 1, 2, 0, 30,
                     80, 128, 176, 0)
    result.extend(events + override + chunk_ids)
    struct.pack_into("<I", result, 12, zlib.crc32(result[80:]))
    return bytes(result)


def build_arc1(aset):
    rom = b"\x13"
    entries = (struct.pack("<4sIIII", b"ROM ", 0, len(rom), len(rom),
                           zlib.crc32(rom)) +
               struct.pack("<4sIIII", b"ASET", 0, len(aset), len(aset),
                           zlib.crc32(aset)))
    header = struct.pack("<4sBBHII", b"ARC1", 2, 0, 2,
                         zlib.crc32(entries), 0)
    return header + entries + rom + aset
def validate_arc1(image, expected_aset):
    require(len(image) >= 56 and image[:4] == b"ARC1" and image[4] == 2,
            "ARC1 v2 header")
    require(image[5] == 0 and struct.unpack_from("<H", image, 6)[0] == 2 and
            struct.unpack_from("<I", image, 12)[0] == 0,
            "ARC1 v2 reserved/count")
    table = image[16:56]
    require(zlib.crc32(table) == struct.unpack_from("<I", image, 8)[0],
            "ARC1 section-table CRC")
    cursor = 56
    sections = {}
    for section_index in range(2):
        fourcc, flags, stored_size, raw_size, checksum = struct.unpack_from(
            "<4sIIII", table, section_index * 20)
        require(flags == 0 and stored_size == raw_size and
                cursor + stored_size <= len(image), "ARC1 section bounds")
        raw = image[cursor:cursor + stored_size]
        require(zlib.crc32(raw) == checksum, "ARC1 section CRC")
        sections[fourcc] = raw
        cursor += stored_size
    require(cursor == len(image) and set(sections) == {b"ROM ", b"ASET"},
            "ARC1 required sections")
    require(0 < len(sections[b"ROM "]) <= 4 * 1024 * 1024 and
            len(sections[b"ASET"]) <= 128 * 1024 * 1024,
            "ARC1 ROM/ASET size limits")
    require(sections[b"ASET"] == expected_aset, "ARC1 ASET payload")


def validate_fire(payload, assets):
    require(len(payload) == 24, "FirePattern size")
    pattern, flags, cooldown, first, tell, projectile, speed_y, speed_x, spread, damage, hitbox_w, hitbox_h, reserved8, reserved16 = struct.unpack(
        "<BBHHHIhhHBBBBH", payload)
    require(1 <= pattern <= 4 and flags == 0 and reserved8 == 0 and
            reserved16 == 0, "FirePattern enum/reserved")
    require(1 <= cooldown <= 3600 and first <= 3600 and tell <= 600,
            "FirePattern timing range")
    require(1 <= damage <= 255 and 0 <= hitbox_w <= 255 and
        0 <= hitbox_h <= 255, "FirePattern damage/hitbox")
    require(projectile in assets and assets[projectile]["kind"] == 3,
            "FirePattern projectile ID")
    if pattern == 1:
        require(spread == 0, "STRAIGHT spread must be zero")
    elif pattern == 2:
        require(speed_x >= 0 and spread == 0, "AIMED parameters")
    else:
        require(speed_x == 0 and spread > 0, "spread pattern parameters")


def validate_aset(aset):
    require(aset[:4] == b"SMAP", "SMAP magic")
    version, header_size, total, checksum, pack_id = struct.unpack_from(
        "<HHIIQ", aset, 4)
    require((version, header_size, total, pack_id) ==
            (1, 48, len(aset), PACK_ID), "SMAP header")
    require(zlib.crc32(aset[48:]) == checksum, "SMAP CRC")
    asset_off, asset_count, asset_stride, behavior_off, behavior_count, behavior_stride, string_off, string_size = struct.unpack_from(
        "<IHHIHHII", aset, 24)
    require((asset_off, asset_count, asset_stride, behavior_off,
             behavior_count, behavior_stride) == (48, 4, 32, 176, 9, 12),
            "SMAP directories")
    require(string_off == behavior_off + behavior_count * behavior_stride,
            "SMAP string offset")
    require(string_size > 0 and string_off + string_size <= len(aset),
            "SMAP string bounds")

    assets = {}
    tile_ids = set()
    pixel_ranges = []
    names = set()
    previous_asset_id = 0
    for index in range(asset_count):
        fields = struct.unpack_from("<IBBBBIIIIHHI", aset,
                                    asset_off + index * asset_stride)
        asset_id, kind, pixel_format, tile_id, frames, profile, anim, pixel_off, pixel_bytes, width, height, name_off = fields
        require(asset_id > previous_asset_id and asset_id not in assets,
            "stable sorted asset ID")
        previous_asset_id = asset_id
        require(kind in (1, 2, 3, 4, 5) and pixel_format == 1,
                "asset kind/pixel format")
        require(1 <= frames <= 32 and 1 <= width <= 1024 and
                1 <= height <= 1024, "asset dimensions")
        require(pixel_bytes == frames * width * height * 4 and
                pixel_off % 4 == 0 and pixel_off + pixel_bytes <= len(aset),
                "asset pixel bounds/size")
        require(name_off < string_size, "asset name offset")
        name_start = string_off + name_off
        name_end = aset.find(b"\0", name_start, string_off + string_size)
        require(name_end >= 0, "asset name termination")
        name = aset[name_start:name_end].decode("utf-8")
        require(name and name not in names, "unique UTF-8 asset name")
        names.add(name)
        if kind == 4:
            require(1 <= tile_id <= 255 and tile_id not in tile_ids,
                    "stable tile ID")
            tile_ids.add(tile_id)
        else:
            require(tile_id == 0, "non-tile has tile ID")
        require((kind == 2 and profile != 0) or (kind != 2 and profile == 0),
                "actor profile presence")
        assets[asset_id] = {"kind": kind, "profile": profile, "anim": anim,
                    "frames": frames, "name": name,
                    "dimensions": (width, height)}
        pixel_ranges.append((pixel_off, pixel_off + pixel_bytes))

    behaviors = {}
    behavior_ranges = []
    previous_behavior_id = 0
    weapon_fire_ids = []
    boss_count = 0
    for index in range(behavior_count):
        behavior_id, kind, schema, size, offset = struct.unpack_from(
            "<IBBHI", aset, behavior_off + index * behavior_stride)
        require(behavior_id > previous_behavior_id and
            behavior_id not in behaviors and schema == 1,
            "stable sorted behavior ID/schema")
        previous_behavior_id = behavior_id
        require(offset % 4 == 0 and offset + size <= len(aset),
                "behavior bounds/alignment")
        payload = aset[offset:offset + size]
        expected = {1: 20, 2: 16, 3: 24, 4: 12, 5: 12, 6: 8, 7: 20}
        if kind in expected:
            require(size == expected[kind], "fixed behavior block size")
        require(kind in range(1, 10), "behavior kind")
        if kind == 1:
            hp, flags, score, motion_id, fire_id, boss_id, hitbox_w, hitbox_h = struct.unpack(
                "<BBHIIIHH", payload)
            require(1 <= hp <= 255 and flags & ~1 == 0 and score <= 65535 and
                hitbox_w <= 1024 and hitbox_h <= 1024,
                    "ActorProfile values")
            require(motion_id != 0, "ActorProfile motion ID")
            require((flags & 1 and boss_id != 0) or
                (not flags & 1 and boss_id == 0), "ActorProfile boss ID")
        elif kind == 2:
            motion_kind, flags, reserved, vx, vy, min_x, max_x, target_y, hover = struct.unpack(
                "<BBHhhhhhH", payload)
            require(motion_kind in range(4) and flags == 0 and reserved == 0,
                    "Motion kind/reserved")
            require(-32768 <= vx <= 32767 and -32768 <= vy <= 32767,
                    "Motion Q8.8 range")
            if motion_kind == 1:
                require(vx != 0 and 0 <= min_x < max_x <= 959,
                        "BOUNCE_X bounds")
        elif kind == 3:
            validate_fire(payload, assets)
        elif kind == 5:
            player_id, hull, speed, hitbox_w, hitbox_h = struct.unpack(
                "<IHHHH", payload)
            require(player_id in assets and assets[player_id]["kind"] == 1 and
                    1 <= hull <= 255 and 1 <= speed <= 2048 and
                    1 <= hitbox_w <= 1024 and 1 <= hitbox_h <= 1024,
                    "ShipProfile values")
        elif kind == 6:
            fire_id, reserved, flags = struct.unpack("<IHH", payload)
            require(fire_id != 0, "Weapon fire ID")
            require(reserved == 0 and flags & ~1 == 0,
                    "WeaponProfile values")
            weapon_fire_ids.append(fire_id)
        elif kind == 4:
            hover_y, clear_damage, relief, invulnerability, contact, reserved = struct.unpack(
                "<HHHHHH", payload)
            require(hover_y <= 539 and relief <= 3600 and
                    invulnerability <= 3600 and contact <= 255 and reserved == 0,
                    "BossProfile values")
            boss_count += 1
        elif kind == 7:
            chain_window, maximum, threshold_count, *thresholds = struct.unpack(
                "<HBB8H", payload)
            require(1 <= chain_window <= 3600 and 1 <= maximum <= 8 and
                    1 <= threshold_count <= 8 and thresholds[0] == 0,
                    "ScoreProfile values")
            require(all(thresholds[index] < thresholds[index + 1]
                        for index in range(threshold_count - 1)),
                    "ScoreProfile threshold order")
            require(all(value == 0 for value in thresholds[threshold_count:]),
                    "ScoreProfile unused thresholds")
        elif kind == 8:
            key_count, reserved8, reserved16 = struct.unpack_from("<BBH", payload)
            require(size == 4 + 8 * key_count and 2 <= key_count <= 16 and
                    reserved8 == 0 and reserved16 == 0, "ScrollProfile size")
            keys = [struct.unpack_from("<IhBB", payload, 4 + 8 * index)
                    for index in range(key_count)]
            require(all(keys[index][0] < keys[index + 1][0]
                        for index in range(key_count - 1)),
                    "ScrollProfile key order")
            require(all(0 <= altitude <= 1000 and 1 <= step <= 3 and biome <= 3
                        for _, altitude, step, biome in keys),
                    "ScrollProfile values")
        elif kind == 9:
            clip_count, reserved, total_bytes = struct.unpack_from("<BBH", payload)
            require(1 <= clip_count <= 4 and reserved == 0 and
                    total_bytes == size, "AnimationSet header")
            require(size == 4 + 16 * clip_count + 2 * sum(
                payload[4 + 16 * index + 2] for index in range(clip_count)),
                "AnimationSet size")
            clip_ids = set()
            frame_limit = max((asset["frames"] for asset in assets.values()
                               if asset["anim"] == behavior_id), default=0)
            for clip_index in range(clip_count):
                clip, loop, frame_count, effect_mask, ticks, bob, flash, squash, reserved8, fade, frame_offset = struct.unpack_from(
                    "<BBBBHBBBBHI", payload, 4 + 16 * clip_index)
                require(clip <= 3 and clip not in clip_ids and loop <= 2 and
                        1 <= frame_count <= 32 and effect_mask & ~15 == 0 and
                        1 <= ticks <= 600 and reserved8 == 0,
                        "Animation clip fields")
                clip_ids.add(clip)
                require(((effect_mask & 1) and 1 <= bob <= 32) or
                        (not effect_mask & 1 and bob == 0), "BOB parameters")
                require(((effect_mask & 2) and 1 <= flash <= 255) or
                        (not effect_mask & 2 and flash == 0), "FLASH parameters")
                require(((effect_mask & 4) and 1 <= squash <= 75) or
                        (not effect_mask & 4 and squash == 0), "SQUASH parameters")
                require(((effect_mask & 8) and 1 <= fade <= 600) or
                        (not effect_mask & 8 and fade == 0), "FADE parameters")
                require(frame_offset % 2 == 0 and
                        frame_offset >= 4 + 16 * clip_count and
                        frame_offset + 2 * frame_count <= size and frame_limit > 0,
                        "Animation frame-list bounds")
                frame_ids = struct.unpack_from("<" + "H" * frame_count,
                                               payload, frame_offset)
                require(all(frame_id < frame_limit for frame_id in frame_ids),
                        "Animation frame ordinal")
            require(0 in clip_ids, "Animation IDLE clip required")
        behaviors[behavior_id] = {"kind": kind, "payload": payload}
        behavior_ranges.append((offset, offset + size))

    for asset in assets.values():
        if asset["profile"]:
            require(asset["profile"] in behaviors and
                    behaviors[asset["profile"]]["kind"] == 1,
                    "asset actor profile reference")
        if asset["anim"]:
            require(asset["anim"] in behaviors and
                    behaviors[asset["anim"]]["kind"] == 9,
                    "asset animation reference")
    for behavior in behaviors.values():
        if behavior["kind"] == 1:
            _, _, _, motion_id, fire_id, _, _, _ = struct.unpack(
                "<BBHIIIHH", behavior["payload"])
            require(motion_id in behaviors and behaviors[motion_id]["kind"] == 2,
                    "actor motion reference")
            require(fire_id == 0 or
                    (fire_id in behaviors and behaviors[fire_id]["kind"] == 3),
                    "actor fire reference")
            require(all(fire_id in behaviors and behaviors[fire_id]["kind"] == 3
                for fire_id in weapon_fire_ids), "weapon fire reference")
            require(boss_count <= 1, "at most one BossProfile")
            require(sum(asset["kind"] == 1 for asset in assets.values()) == 1 and
                sum(behavior["kind"] == 5 for behavior in behaviors.values()) == 1 and
                sum(behavior["kind"] == 6 for behavior in behaviors.values()) == 1,
                "single ship and primary weapon profile")
            regions = [(0, 48), (asset_off, asset_off + asset_count * asset_stride),
                   (behavior_off, behavior_off + behavior_count * behavior_stride),
                   (string_off, string_off + string_size)]
            regions.extend(pixel_ranges)
            regions.extend(behavior_ranges)
            regions.sort()
            require(all(regions[index][1] <= regions[index + 1][0]
                for index in range(len(regions) - 1)),
                "SMAP regions overlap")
    return assets, behaviors, tile_ids


def validate_chunk(chunk, tile_ids):
    require(chunk[:4] == b"SMTC", "SMTC magic")
    version, header_size, first_row, rows, columns, layers, flags = struct.unpack_from(
        "<HHHHBBH", chunk, 4)
    require((version, header_size, first_row, rows, columns, layers, flags) ==
            (1, 64, 0, 1, 30, 3, 0), "SMTC header")
    for layer_index in range(3):
        descriptor = struct.unpack_from("<BBHIII", chunk, 16 + 16 * layer_index)
        layer_id, encoding, reserved, row_offset, data_offset, data_bytes = descriptor
        require(layer_id == layer_index and encoding == 1 and reserved == 0,
                "SMTC layer descriptor")
        require(row_offset % 4 == 0 and data_offset % 4 == 0 and
                row_offset >= 64 and data_offset >= align4(row_offset + 4) and
                data_bytes <= 5400 and data_offset + align4(data_bytes) <= len(chunk),
                "SMTC layer bounds/alignment")
        start, end = struct.unpack_from("<HH", chunk, row_offset)
        require(start == 0 and end == data_bytes, "SMTC row offsets")
        stream = chunk[data_offset:data_offset + data_bytes]
        cells = []
        cursor = 0
        while cursor < len(stream):
            run, tile_id = stream[cursor], stream[cursor + 1]
            require(1 <= run <= 30, "RLE run length")
            require(tile_id == 0 or tile_id in tile_ids, "RLE stable tile ID")
            cells.extend([tile_id] * run)
            cursor += 2
        require(len(cells) == 30, "RLE row width")
    require(len(chunk) % 4 == 0, "SMTC total alignment")


def documented_hex():
    text = (ROOT / "docs" / "SHMUP_FORMAT.md").read_text()
    blocks = re.findall(r"```text\n((?:[0-9A-F]{4}: [0-9A-F ]+\n)+)```",
                        text)
    require(len(blocks) == 2, "documented SMLV/SMTC hex blocks")
    payloads = []
    for block in blocks:
        payload = bytearray()
        for line in block.splitlines():
            payload.extend(int(value, 16)
                           for value in line.split(":", 1)[1].split())
        payloads.append(bytes(payload))
    return tuple(payloads)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write-aset", type=Path,
                        help="write the validated raw SMAP bytes to this path")
    options = parser.parse_args()
    size90 = worst_chunk_bytes(90)
    size60 = worst_chunk_bytes(60)
    worst600_slot = (40 + 56 * 8 + 108 +
                     6 * align4(size90) + align4(size60))
    average600_slot = (40 + 56 * 8 + 108 +
                       6 * align4(average_two_chunk_bytes(90)) +
                       align4(average_two_chunk_bytes(60)))
    require((size90, size60, worst600_slot, average600_slot) ==
            (16816, 11236, 112728, 58728), "aligned tile size table")
    aset = build_aset()
    assets, behaviors, tile_ids = validate_aset(aset)
    require(assets[TILE_ID]["dimensions"] == (32, 32), "32x32 tile asset")
    chunk = build_chunk()
    validate_chunk(chunk, tile_ids)
    level = build_level()
    require(level[:4] == b"SMLV" and len(level) == 180, "SMLV size/magic")
    require(zlib.crc32(level[80:]) == struct.unpack_from("<I", level, 12)[0],
            "SMLV CRC")
    require(struct.unpack_from("<Q", level, 16)[0] == PACK_ID,
            "SMLV pack reference")
    require(struct.unpack_from("<IIII", level, 28) ==
            (SHIP_PROFILE, WEAPON_PROFILE, 0, SCORE_PROFILE),
            "SMLV player/loadout/score references")
    require(struct.unpack_from("<I", level, 36)[0] == 0,
            "SMLV secondary weapon must be zero")
    require(struct.unpack_from("<I", level, 44)[0] == SCROLL_PROFILE,
            "SMLV scroll reference")
    require(struct.unpack_from("<HHHH", level, 48) == (1, 2, 1, 1),
            "SMLV row/event/override/chunk counts")
    require(struct.unpack_from("<III", level, 60) == (80, 128, 176),
            "SMLV offsets")
    event0 = struct.unpack_from("<IBBBBIhhhhI", level, 80)
    event1 = struct.unpack_from("<IBBBBIhhhhI", level, 104)
    require(event0 == (0, 1, 0, 1, 0, BAT_ID, 480, 120, 0, 0, 0),
            "SPAWN opcode")
    require(event1 == (600, 2, 0, 0, 0, 0, 0, 0, 0, 0, 0),
            "WAIT_CLEAR opcode")
    override = level[128:176]
    asset_id, mask, hp = struct.unpack_from("<IHH", override)
    require((asset_id, mask, hp) == (BAT_ID, 7, 2), "override header")
    motion = override[8:24]
    fire = override[24:48]
    require(len(motion) == 16 and len(fire) == 24,
            "complete override block sizes")
    motion_values = struct.unpack("<BBHhhhhhH", motion)
    require(motion_values == (1, 0, 0, 256, 256, 32, 928, 0, 0),
            "complete motion override")
    validate_fire(fire, assets)
    require(fire[0] == 3 and struct.unpack_from("<H", fire, 2)[0] == 30,
            "TRIPLE override and editable cooldown")
    require(struct.unpack_from("<I", level, 176)[0] == 1,
            "tile chunk store ID")
    store_usage = 40 + 56 * 2 + align4(len(level)) + align4(len(chunk))
    require(len(level) <= 32768 and len(chunk) <= 32768 and
            store_usage <= 65536 and 2 <= 64, "Project Store limits")
    arc1 = build_arc1(aset)
    validate_arc1(arc1, aset)
    require(documented_hex() == (level, chunk),
            "documented hex differs from generated payloads")
    if options.write_aset:
        options.write_aset.parent.mkdir(parents=True, exist_ok=True)
        options.write_aset.write_bytes(aset)
    print(f"ARC1 v2: {len(arc1)} bytes; ROM 1 byte; ASET {len(aset)} bytes; section CRCs OK")
    print(f"SMAP: {len(aset)} bytes; {len(assets)} stable assets, {len(behaviors)} behavior blocks; CRC OK")
    print(f"SMLV: {len(level)} bytes; CRC32 0x{struct.unpack_from('<I', level, 12)[0]:08X}; 2 events, 1 complete override")
    print(f"SMTC: {len(chunk)} bytes; 30x1x3 RLE; Project Store CRC32 0x{zlib.crc32(chunk):08X}")
    print(f"Project Store: 2 records, {store_usage}/65536 bytes; per-record limits OK")
    print(f"Tile budget: 90-row chunk {size90} bytes; 600-row average-run slot {average600_slot}/65536 bytes")
    print("Documented hex: matches generated SMLV and SMTC")
    print("PASS: tiny Shmup v1 fixture rules")


if __name__ == "__main__":
    main()