#!/usr/bin/env python3
"""Compile a readable Shmup JSON level into a two-slot Project Store save."""

import argparse
import json
import struct
import zlib
from pathlib import Path

import validate_shmup_example as spec


STORE_SLOT = 0x10000
STORE_SIZE = 2 * STORE_SLOT
STORE_HEADER = 40
STORE_ENTRY = 56
LEVEL_TYPE = 0x534D
CHUNK_TYPE = 0x5443
TILE_IDS = {
    ".": 0,
    "g": spec.TILE_KEY,
    "w": spec.TILE_WATER_KEY,
    "s": spec.TILE_SAND_KEY,
    "t": spec.TILE_STONE_KEY,
}
MOTION_KINDS = {"linear": 0, "bounce_x": 1, "track_player_x": 2,
                "scroll_locked": 3}
FIRE_PATTERNS = {"none": 0, "straight": 1, "aimed": 2, "triple": 3,
                 "fan": 4}


def fail(message):
    raise ValueError(message)


def number(value, field):
    if isinstance(value, bool):
        fail("%s must be an integer" % field)
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        try:
            return int(value, 0)
        except ValueError:
            pass
    fail("%s must be an integer or 0x-prefixed integer" % field)


def row_cells(value, field):
    if isinstance(value, str):
        if len(value) != 30:
            fail("%s string rows must be exactly 30 characters" % field)
        try:
            return [TILE_IDS[char] for char in value]
        except KeyError as error:
            fail("%s contains unknown tile symbol %r" % (field, error.args[0]))
    if not isinstance(value, list):
        fail("%s row must be a 30-character string or run list" % field)
    cells = []
    for index, run in enumerate(value):
        if not isinstance(run, list) or len(run) != 2:
            fail("%s run %d must be [tile, count]" % (field, index))
        symbol, count = run
        if symbol not in TILE_IDS:
            fail("%s run %d uses unknown tile %r" % (field, index, symbol))
        count = number(count, "%s run %d count" % (field, index))
        if count < 1 or count > 30 or len(cells) + count > 30:
            fail("%s run %d exceeds the 30-column row" % (field, index))
        cells.extend([TILE_IDS[symbol]] * count)
    if len(cells) != 30:
        fail("%s row expands to %d cells, expected 30" % (field, len(cells)))
    return cells


def expand_layer(groups, name, total_rows):
    if not isinstance(groups, list):
        fail("map.%s must be an array of repeated row groups" % name)
    rows = []
    for group_index, group in enumerate(groups):
        if not isinstance(group, dict) or set(group) != {"repeat", "rows"}:
            fail("map.%s group %d needs repeat and rows" % (name, group_index))
        repeat = number(group["repeat"], "map.%s repeat" % name)
        templates = group["rows"]
        if repeat < 1 or not isinstance(templates, list) or not templates:
            fail("map.%s group %d has no rows or repeat" %
                 (name, group_index))
        cells = [row_cells(row, "map.%s row" % name) for row in templates]
        rows.extend(cells[index % len(cells)] for index in range(repeat))
        if len(rows) > total_rows:
            fail("map.%s expands beyond tile_rows" % name)
    if len(rows) != total_rows:
        fail("map.%s expands to %d rows, expected %d" %
             (name, len(rows), total_rows))
    return rows


def event_bytes(events, assets):
    if not isinstance(events, list) or len(events) > 512:
        fail("events must be an array with at most 512 entries")
    result = bytearray()
    previous = -1
    for index, event in enumerate(events):
        if not isinstance(event, dict):
            fail("event %d must be an object" % index)
        trigger = number(event.get("at"), "event %d at" % index)
        if trigger < previous or trigger < 0 or trigger > 0xFFFFFFFF:
            fail("event %d trigger is out of order or range" % index)
        previous = trigger
        if event.get("wait_clear") is True:
            if set(event) != {"at", "wait_clear"}:
                fail("WAIT_CLEAR event %d has extra fields" % index)
            result.extend(struct.pack("<IBBBBIhhhhI", trigger, 2, 0, 0, 0,
                                      0, 0, 0, 0, 0, 0))
            continue
        asset_id = number(event.get("asset"), "event %d asset" % index)
        asset = assets.get(asset_id)
        if not asset or asset["kind"] != 2:
            fail("event %d asset must identify an actor" % index)
        count = number(event.get("count", 1), "event %d count" % index)
        x = number(event.get("x", 480), "event %d x" % index)
        y = number(event.get("y", 80), "event %d y" % index)
        spacing_x = number(event.get("spacing_x", 0),
                           "event %d spacing_x" % index)
        spacing_y = number(event.get("spacing_y", 0),
                           "event %d spacing_y" % index)
        if not 1 <= count <= 16 or any(v < -2048 or v > 2047
                                       for v in (x, y, spacing_x, spacing_y)):
            fail("event %d count or position is out of range" % index)
        result.extend(struct.pack("<IBBBBIhhhhI", trigger, 1, 0, count, 0,
                                  asset_id, x, y, spacing_x, spacing_y, 0))
    return bytes(result)


def motion_bytes(value):
    if not isinstance(value, dict):
        fail("override motion must be an object")
    kind_name = value.get("kind")
    if kind_name not in MOTION_KINDS:
        fail("unknown motion kind %r" % kind_name)
    fields = ("vx_q8", "vy_q8", "min_x", "max_x", "target_y", "hover_ticks")
    numbers = [number(value.get(field, 0), "motion." + field)
               for field in fields]
    if any(v < -32768 or v > 32767 for v in numbers[:5]) or \
            not 0 <= numbers[5] <= 65535:
        fail("motion field is outside its encoded range")
    payload = struct.pack("<BBHhhhhhH", MOTION_KINDS[kind_name], 0, 0,
                          *numbers)
    kind = MOTION_KINDS[kind_name]
    vx, vy, min_x, max_x, target_y, hover = numbers
    if kind in (1, 2) and (vx == 0 or min_x < 0 or min_x >= max_x or
                           max_x > 959 or target_y != 0 or hover != 0):
        fail("bounce_x/track_player_x motion fields are invalid")
    if kind == 3 and (vy != 0 or target_y != 0 or hover != 0 or
                      (vx != 0 and
                       (min_x < 0 or min_x >= max_x or max_x > 959))):
        fail("scroll_locked motion fields are invalid")
    if kind == 0 and (min_x != 0 or max_x != 0 or target_y != 0 or hover != 0):
        fail("linear motion has nonzero reserved fields")
    return payload


def fire_bytes(value, assets):
    if not isinstance(value, dict):
        fail("override fire must be an object")
    pattern_name = value.get("pattern")
    if pattern_name not in FIRE_PATTERNS:
        fail("unknown fire pattern %r" % pattern_name)
    pattern = FIRE_PATTERNS[pattern_name]
    if pattern == 0:
        if set(value) != {"pattern"}:
            fail("pattern none cannot have other fire fields")
        return bytes(24)
    projectile = number(value.get("projectile"), "fire.projectile")
    payload = struct.pack(
        "<BBHHHIhhHBBBBH",
        pattern, 0,
        number(value.get("cooldown"), "fire.cooldown"),
        number(value.get("first_delay", 0), "fire.first_delay"),
        number(value.get("tell", 0), "fire.tell"),
        projectile,
        number(value.get("speed_y_q8"), "fire.speed_y_q8"),
        number(value.get("speed_x_q8", 0), "fire.speed_x_q8"),
        number(value.get("spread_q8", 0), "fire.spread_q8"),
        number(value.get("damage", 1), "fire.damage"),
        number(value.get("hitbox_w", 0), "fire.hitbox_w"),
        number(value.get("hitbox_h", 0), "fire.hitbox_h"),
        0, 0)
    spec.validate_fire(payload, assets)
    return payload


def override_bytes(overrides, assets):
    if not isinstance(overrides, list) or len(overrides) > 128:
        fail("overrides must be an array with at most 128 entries")
    result = bytearray()
    seen = set()
    for index, override in enumerate(overrides):
        if not isinstance(override, dict):
            fail("override %d must be an object" % index)
        asset_id = number(override.get("asset"), "override asset")
        if asset_id in seen or asset_id not in assets or \
                assets[asset_id]["kind"] != 2:
            fail("override %d has a duplicate or non-actor asset" % index)
        seen.add(asset_id)
        mask = 0
        hp = 0
        if "hp" in override:
            hp = number(override["hp"], "override hp")
            if not 1 <= hp <= 255:
                fail("override hp must be 1..255")
            mask |= 1
        motion = bytes(16)
        if "motion" in override:
            motion = motion_bytes(override["motion"])
            mask |= 2
        fire = bytes(24)
        if "fire" in override:
            fire = fire_bytes(override["fire"], assets)
            mask |= 4
        if mask == 0:
            fail("override %d has no fields" % index)
        result.extend(struct.pack("<IHH", asset_id, mask, hp))
        result.extend(motion)
        result.extend(fire)
    return bytes(result)


def store_image(records):
    if len(records) > 64:
        fail("Project Store has more than 64 records")
    slot = bytearray(STORE_SLOT)
    data_offset = STORE_HEADER + len(records) * STORE_ENTRY
    cursor = data_offset
    next_id = max(record[0] for record in records) + 1
    for index, (record_id, kind, version, name, payload) in enumerate(records):
        encoded_name = name.encode("utf-8")
        if not encoded_name or len(encoded_name) > 31 or b"\0" in encoded_name:
            fail("record name must be 1..31 UTF-8 bytes")
        if cursor + len(payload) > STORE_SLOT or len(payload) > 0x8000:
            fail("Project Store capacity exceeded")
        entry = STORE_HEADER + index * STORE_ENTRY
        struct.pack_into("<IHHIII", slot, entry, record_id, kind, version,
                         cursor, len(payload), zlib.crc32(payload))
        slot[entry + 24:entry + 24 + len(encoded_name)] = encoded_name
        slot[cursor:cursor + len(payload)] = payload
        cursor += (len(payload) + 3) & ~3
    struct.pack_into("<4sHHIIIIIII", slot, 0, b"A1PS", 1, STORE_HEADER, 1,
                     STORE_SLOT, len(records), next_id, cursor,
                     zlib.crc32(slot[STORE_HEADER:cursor]), 0)
    struct.pack_into("<I", slot, 36, zlib.crc32(slot[:36]))
    return bytes(slot) + bytes(STORE_SLOT)


def compile_level(source, aset_bytes):
    if not isinstance(source, dict) or source.get("format") != 1:
        fail("level JSON requires format: 1")
    assets, _, tile_ids = spec.validate_aset(aset_bytes)
    tile_rows = number(source.get("tile_rows"), "tile_rows")
    if not 1 <= tile_rows <= 600:
        fail("tile_rows must be 1..600")
    mapping = source.get("map")
    if not isinstance(mapping, dict) or set(mapping) != {
            "ground", "decor", "overlay"}:
        fail("map must define exactly ground, decor, and overlay")
    clock = source.get("clock", "distance")
    if clock not in ("frames", "distance"):
        fail("clock must be frames or distance")
    layers = [expand_layer(mapping[name], name, tile_rows)
              for name in ("ground", "decor", "overlay")]
    events = event_bytes(source.get("events"), assets)
    overrides = override_bytes(source.get("overrides", []), assets)
    chunk_count = (tile_rows + 89) // 90
    chunk_ids = list(range(1, chunk_count + 1))
    chunks = []
    for index, record_id in enumerate(chunk_ids):
        first_row = index * 90
        chunk_rows = min(90, tile_rows - first_row)
        payload = spec.build_chunk(
            [[layer[row] for row in range(first_row, first_row + chunk_rows)]
             for layer in layers],
            first_row)
        spec.validate_chunk(payload, tile_ids, chunk_rows, first_row)
        chunks.append((record_id, CHUNK_TYPE, 1,
                       "shmup.tile.%03d" % index, payload))

    level = bytearray(spec.build_level(tile_rows, events, overrides,
                                       b"".join(struct.pack("<I", item)
                                                for item in chunk_ids),
                                       1 if clock == "frames" else 2))
    struct.pack_into("<Q", level, 16, struct.unpack_from("<Q", aset_bytes, 16)[0])
    profile_fields = (
        ("ship_profile", 28, spec.SHIP_PROFILE),
        ("primary_weapon", 32, spec.WEAPON_PROFILE),
        ("score_profile", 40, spec.SCORE_PROFILE),
        ("scroll_profile", 44, spec.SCROLL_PROFILE),
    )
    for field, offset, default in profile_fields:
        struct.pack_into("<I", level, offset,
                         number(source.get(field, default), field))
    struct.pack_into("<I", level, 24, number(source.get("seed", 1), "seed"))
    spec.validate_level_common(bytes(level), assets)
    level_record_id = chunk_count + 1
    records = chunks + [(level_record_id, LEVEL_TYPE, 1,
                         "shmup.level", bytes(level))]
    return store_image(records), bytes(level), chunks


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("level", type=Path, help="readable level JSON")
    parser.add_argument("-o", "--out", required=True, type=Path,
                        help="output .sav path (overwritten)")
    parser.add_argument("--aset", type=Path, default=Path("build/shmup.aset"),
                        help="matching raw SMAP asset pack")
    args = parser.parse_args()
    try:
        source = json.loads(args.level.read_text(encoding="utf-8"))
        aset = args.aset.read_bytes()
        save, level, chunks = compile_level(source, aset)
        args.out.write_bytes(save)
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError,
            struct.error) as error:
        parser.error(str(error))
    print("shmup-levelc: wrote %s (%d rows, %d chunks, %d level bytes)" %
          (args.out, struct.unpack_from("<H", level, 48)[0],
           len(chunks), len(level)))


if __name__ == "__main__":
    main()
