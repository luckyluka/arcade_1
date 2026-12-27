#!/usr/bin/env python3
"""Minimal Tiled (.tmj) + timeline compiler for FLYOVER W0.

Reads a 30-wide Tiled JSON map with `ground`, `tall` and `objects`
layers, plus a small scroll-triggered timeline JSON, and writes the C
header the W0 walking-skeleton stage includes.  Standard library only,
byte-deterministic output.

Usage:
    python3 games/flyover/tmx2c.py MAP.tmj TIMELINE.json OUT.h
    python3 games/flyover/tmx2c.py --check MAP.tmj TIMELINE.json OUT.h

W0 subset: single 32x32 tiles only (multi-cell hero/2x2 tiles are
rejected), orthogonal maps, external TSX tileset, no diagonal flips.
"""
import argparse
import base64
import gzip
import json
import math
import struct
import sys
import xml.etree.ElementTree as ET
import zlib
from pathlib import Path

TILE_SIZE = 32
MAP_WIDTH = 30
MIN_MAP_HEIGHT = 18          # one screen of visible tile rows
MAX_TILE_COUNT = 511         # cell low 9 bits hold id+1
GID_FLIP_H = 0x80000000
GID_FLIP_V = 0x40000000
GID_FLIP_D = 0x20000000
GID_MASK = 0x1FFFFFFF

CELL_ID_MASK = 0x1FF
CELL_HFLIP = 0x200
CELL_VFLIP = 0x400

ENEMY_NAMES = {
    "diver": 0,
    "weaver": 1,
    "sentry": 2,
    "dart": 3,
    "tank": 4,
    "ace": 5,
    "shark": 6,
    "slime": 7,
    "jack": 8,
}
SIDE_NAMES = {"left": 0, "right": 1, "center": 2}
GROUND_KINDS = {"turret": 0, "building": 1}
DEFAULT_HP = {"turret": 3, "building": 4}


class CompileError(Exception):
    pass


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _int_value(value, what):
    if _is_int(value):
        return value
    if isinstance(value, float) and math.isfinite(value) and value.is_integer():
        return int(value)
    raise CompileError("%s must be an integer" % what)


# ---------- PNG / TSX atlas reading ----------

def png_read_rgba(path):
    data = Path(path).read_bytes()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise CompileError("%s: not a PNG" % path)
    pos = 8
    ihdr = None
    idat = []
    while pos + 8 <= len(data):
        length = int.from_bytes(data[pos:pos + 4], "big")
        ctype = data[pos + 4:pos + 8]
        body = data[pos + 8:pos + 8 + length]
        if len(body) != length:
            raise CompileError("%s: truncated PNG chunk" % path)
        pos += 12 + length
        if ctype == b"IHDR":
            ihdr = body
        elif ctype == b"IDAT":
            idat.append(body)
        elif ctype == b"IEND":
            break
    if ihdr is None or len(ihdr) != 13:
        raise CompileError("%s: missing PNG header" % path)
    width, height, depth, color_type, comp, filt, interlace = \
        struct.unpack(">IIBBBBB", ihdr)
    if (depth != 8 or color_type != 6 or comp != 0 or filt != 0 or
            interlace != 0):
        raise CompileError("%s: expected an 8-bit non-interlaced RGBA PNG" %
                           path)
    if width < 1 or height < 1:
        raise CompileError("%s: invalid PNG dimensions" % path)
    try:
        raw = zlib.decompress(b"".join(idat))
    except zlib.error as exc:
        raise CompileError("%s: corrupt PNG data: %s" % (path, exc))
    bpp = 4
    stride = width * bpp
    if len(raw) != (stride + 1) * height:
        raise CompileError("%s: PNG data size mismatch" % path)
    rows = []
    prev = bytearray(stride)
    off = 0
    for _y in range(height):
        ftype = raw[off]
        off += 1
        row = bytearray(raw[off:off + stride])
        off += stride
        if ftype == 0:
            pass
        elif ftype == 1:
            for i in range(bpp, stride):
                row[i] = (row[i] + row[i - bpp]) & 0xFF
        elif ftype == 2:
            for i in range(stride):
                row[i] = (row[i] + prev[i]) & 0xFF
        elif ftype == 3:
            for i in range(stride):
                left = row[i - bpp] if i >= bpp else 0
                row[i] = (row[i] + ((left + prev[i]) >> 1)) & 0xFF
        elif ftype == 4:
            for i in range(stride):
                a = row[i - bpp] if i >= bpp else 0
                b = prev[i]
                c = prev[i - bpp] if i >= bpp else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                row[i] = (row[i] + pr) & 0xFF
        else:
            raise CompileError("%s: unsupported PNG filter %d" % (path, ftype))
        rows.append(row)
        prev = row
    return width, height, b"".join(bytes(r) for r in rows)


def read_tsx(path):
    """Parse a TSX tileset and return metadata plus atlas image info."""
    path = Path(path)
    try:
        root = ET.parse(str(path)).getroot()
    except (OSError, ET.ParseError) as exc:
        raise CompileError("%s: cannot read TSX tileset: %s" % (path, exc))
    if root.tag != "tileset":
        raise CompileError("%s: not a tileset" % path)
    ts = _int_value(int(root.attrib.get("tilewidth", "0")), "tileset tilewidth")
    th = _int_value(int(root.attrib.get("tileheight", "0")), "tileset tileheight")
    if ts != TILE_SIZE or th != TILE_SIZE:
        raise CompileError("%s: expected %dx%d tiles, got %dx%d" %
                           (path, TILE_SIZE, TILE_SIZE, ts, th))
    columns = _int_value(int(root.attrib.get("columns", "0")),
                         "tileset columns")
    tilecount = _int_value(int(root.attrib.get("tilecount", "0")),
                           "tileset tilecount")
    if columns < 1 or tilecount < 1:
        raise CompileError("%s: bad tileset columns/tilecount" % path)
    if tilecount > MAX_TILE_COUNT:
        raise CompileError("%s: tilecount %d exceeds W0 limit %d" %
                           (path, tilecount, MAX_TILE_COUNT))
    image = root.find("image")
    if image is None or not image.attrib.get("source"):
        raise CompileError("%s: tileset has no image" % path)
    img_path = path.parent / image.attrib["source"]
    if not img_path.exists():
        raise CompileError("%s: tileset image missing: %s" % (path, img_path))
    tiles = {}
    for tile_el in root.findall("tile"):
        try:
            tid = int(tile_el.attrib["id"])
        except (KeyError, ValueError):
            raise CompileError("%s: tile without integer id" % path)
        if tid < 0 or tid >= tilecount:
            raise CompileError("%s: tile id %d out of range 0..%d" %
                               (path, tid, tilecount - 1))
        if tid in tiles:
            raise CompileError("%s: duplicate tile id %d" % (path, tid))
        props = {}
        for prop in tile_el.findall("properties/property"):
            name = prop.attrib.get("name")
            if not name:
                continue
            if "value" in prop.attrib:
                props[name] = prop.attrib["value"]
            else:
                props[name] = prop.text or ""
        def prop_int(name, default):
            if name not in props:
                return default
            try:
                return int(props[name])
            except ValueError:
                raise CompileError("%s: tile %d property %s is not an int" %
                                   (path, tid, name))
        meta = {
            "id": tid,
            "name": props.get("name", "tile_%d" % tid),
            "alpha_class": props.get("alpha_class", ""),
            "layer": props.get("layer", ""),
            "width_cells": prop_int("width_cells", 1),
            "height_cells": prop_int("height_cells", 1),
        }
        if meta["width_cells"] < 1 or meta["height_cells"] < 1:
            raise CompileError("%s: tile %d has bad footprint" % (path, tid))
        tiles[tid] = meta
    if len(tiles) != tilecount:
        missing = sorted(set(range(tilecount)) - set(tiles))
        raise CompileError("%s: TSX missing tile metadata for ids %s" %
                           (path, missing[:8]))
    # The T2 exported atlas packs 1x1 tiles in id order, then shelves the
    # multi-cell tiles below.  Compute the same deterministic layout.
    normal = [tid for tid in sorted(tiles)
              if tiles[tid]["width_cells"] == 1 and
              tiles[tid]["height_cells"] == 1]
    normal_set = set(normal)
    big = [tid for tid in sorted(tiles) if tid not in normal_set]
    positions = {}
    atlas_w = columns * TILE_SIZE
    for i, tid in enumerate(normal):
        positions[tid] = ((i % columns) * TILE_SIZE,
                          (i // columns) * TILE_SIZE)
    normal_rows = (len(normal) + columns - 1) // columns
    cur_x = 0
    cur_y = normal_rows * TILE_SIZE
    shelf_h = 0
    for tid in big:
        meta = tiles[tid]
        w = meta["width_cells"] * TILE_SIZE
        h = meta["height_cells"] * TILE_SIZE
        if cur_x + w > atlas_w:
            cur_y += shelf_h
            cur_x = 0
            shelf_h = 0
        positions[tid] = (cur_x, cur_y)
        cur_x += w
        shelf_h = max(shelf_h, h)
    atlas_h = cur_y + shelf_h if big else max(1, normal_rows) * TILE_SIZE
    img_w = _int_value(int(image.attrib.get("width", "0")), "image width")
    img_h = _int_value(int(image.attrib.get("height", "0")), "image height")
    if img_w != atlas_w or img_h != atlas_h:
        raise CompileError(
            "%s: atlas image is %dx%d, expected %dx%d for the tileset layout" %
            (path, img_w, img_h, atlas_w, atlas_h))
    png_w, png_h, rgba = png_read_rgba(img_path)
    if (png_w, png_h) != (img_w, img_h):
        raise CompileError("%s: PNG size %dx%d disagrees with TSX %dx%d" %
                           (path, png_w, png_h, img_w, img_h))
    return {
        "path": path,
        "columns": columns,
        "tilecount": tilecount,
        "tiles": tiles,
        "positions": positions,
        "image_path": img_path,
        "image_w": png_w,
        "image_h": png_h,
        "rgba": rgba,
    }


def tile_rgba(ts, tid):
    meta = ts["tiles"][tid]
    if meta["width_cells"] != 1 or meta["height_cells"] != 1:
        raise CompileError(
            "tile id %d (%s) is %dx%d cells; W0 supports 1x1 tiles only" %
            (tid, meta["name"], meta["width_cells"], meta["height_cells"]))
    tx, ty = ts["positions"][tid]
    width = ts["image_w"]
    rgba = ts["rgba"]
    rows = []
    for y in range(TILE_SIZE):
        off = ((ty + y) * width + tx) * 4
        rows.append(rgba[off:off + TILE_SIZE * 4])
    return b"".join(rows)


def tile_words(tid, rgba):
    if len(rgba) != TILE_SIZE * TILE_SIZE * 4:
        raise CompileError("tile %d has wrong pixel size" % tid)
    words = []
    for i in range(0, len(rgba), 4):
        r, g, b, a = rgba[i:i + 4]
        # Value 0xAABBGGRR stored little-endian is R,G,B,A.
        words.append((a << 24) | (b << 16) | (g << 8) | r)
    return words


# ---------- map / timeline parsing ----------

def load_json(path, what):
    path = Path(path)
    try:
        with path.open("r", encoding="utf-8") as fh:
            return json.load(fh)
    except OSError as exc:
        raise CompileError("%s: cannot read %s: %s" % (path, what, exc))
    except json.JSONDecodeError as exc:
        raise CompileError("%s: invalid %s JSON: %s" % (path, what, exc))


def decode_tile_data(layer, width, height, name):
    length = width * height
    data = layer.get("data")
    if isinstance(data, list):
        if len(data) != length:
            raise CompileError("layer %s has %d cells, expected %d" %
                               (name, len(data), length))
        cells = data
    elif isinstance(data, str):
        encoding = layer.get("encoding", "")
        if encoding != "base64":
            raise CompileError("layer %s: unsupported encoding %r" %
                               (name, encoding))
        try:
            raw = base64.b64decode(data)
        except Exception as exc:
            raise CompileError("layer %s: bad base64 data: %s" % (name, exc))
        compression = layer.get("compression", "")
        if compression == "zlib":
            try:
                raw = zlib.decompress(raw)
            except zlib.error as exc:
                raise CompileError("layer %s: bad zlib data: %s" %
                                   (name, exc))
        elif compression == "gzip":
            try:
                raw = gzip.decompress(raw)
            except OSError as exc:
                raise CompileError("layer %s: bad gzip data: %s" %
                                   (name, exc))
        elif compression not in ("", None):
            raise CompileError("layer %s: unsupported compression %r" %
                               (name, compression))
        if len(raw) != length * 4:
            raise CompileError("layer %s: decoded %d bytes, expected %d" %
                               (name, len(raw), length * 4))
        cells = list(struct.unpack("<%dI" % length, raw))
    else:
        raise CompileError("layer %s has no data" % name)
    for value in cells:
        if not _is_int(value) or value < 0 or value > 0xFFFFFFFF:
            raise CompileError("layer %s has a bad cell value %r" %
                               (name, value))
    return cells


def parse_properties(raw, where):
    props = {}
    if raw is None:
        return props
    if isinstance(raw, dict):
        return dict(raw)
    if not isinstance(raw, list):
        raise CompileError("%s: properties must be a list or object" % where)
    for item in raw:
        if not isinstance(item, dict) or "name" not in item:
            raise CompileError("%s: bad property entry" % where)
        name = str(item["name"])
        if name in props:
            raise CompileError("%s: duplicate property %r" % (where, name))
        props[name] = item.get("value", "")
    return props


def parse_map(map_path, timeline_path):
    map_path = Path(map_path)
    doc = load_json(map_path, "map")
    if not isinstance(doc, dict):
        raise CompileError("%s: map JSON must be an object" % map_path)
    if doc.get("type") != "map":
        raise CompileError("%s: not a Tiled map" % map_path)
    if doc.get("orientation") != "orthogonal":
        raise CompileError("%s: W0 supports orthogonal maps only" % map_path)
    if doc.get("infinite"):
        raise CompileError("%s: infinite maps are not supported" % map_path)
    tw = _int_value(doc.get("tilewidth"), "map tilewidth")
    th = _int_value(doc.get("tileheight"), "map tileheight")
    if tw != TILE_SIZE or th != TILE_SIZE:
        raise CompileError("%s: expected 32x32 tiles, got %dx%d" %
                           (map_path, tw, th))
    width = _int_value(doc.get("width"), "map width")
    height = _int_value(doc.get("height"), "map height")
    if width != MAP_WIDTH:
        raise CompileError("%s: W0 map width must be %d, got %d" %
                           (map_path, MAP_WIDTH, width))
    if height < MIN_MAP_HEIGHT:
        raise CompileError("%s: map height must be at least %d, got %d" %
                           (map_path, MIN_MAP_HEIGHT, height))
    if height > 512:
        raise CompileError("%s: map height %d is unreasonably large" %
                           (map_path, height))
    tilesets = doc.get("tilesets")
    if not isinstance(tilesets, list) or len(tilesets) != 1:
        raise CompileError("%s: W0 expects exactly one external tileset" %
                           map_path)
    ts_ref = tilesets[0]
    if not isinstance(ts_ref, dict) or not ts_ref.get("source"):
        raise CompileError("%s: tileset must reference an external TSX" %
                           map_path)
    firstgid = _int_value(ts_ref.get("firstgid", 1), "tileset firstgid")
    if firstgid < 1:
        raise CompileError("%s: tileset firstgid must be >= 1" % map_path)
    tsx_path = map_path.parent / ts_ref["source"]
    ts = read_tsx(tsx_path)
    tilecount = ts["tilecount"]

    layers = doc.get("layers")
    if not isinstance(layers, list):
        raise CompileError("%s: map has no layers list" % map_path)
    tile_layers = {}
    objects_layer = None
    for layer in layers:
        if not isinstance(layer, dict):
            raise CompileError("%s: bad layer entry" % map_path)
        name = layer.get("name")
        ltype = layer.get("type")
        if ltype == "tilelayer":
            if name in tile_layers:
                raise CompileError("%s: duplicate layer %r" % (map_path, name))
            if name not in ("ground", "tall"):
                raise CompileError("%s: unexpected tile layer %r" %
                                   (map_path, name))
            lw = _int_value(layer.get("width", width), "layer width")
            lh = _int_value(layer.get("height", height), "layer height")
            if lw != width or lh != height:
                raise CompileError(
                    "%s: layer %s is %dx%d, expected %dx%d" %
                    (map_path, name, lw, lh, width, height))
            tile_layers[name] = layer
        elif ltype == "objectgroup":
            if name != "objects":
                raise CompileError("%s: unexpected object layer %r" %
                                   (map_path, name))
            if objects_layer is not None:
                raise CompileError("%s: duplicate objects layer" % map_path)
            objects_layer = layer
        else:
            raise CompileError("%s: unsupported layer type %r for %r" %
                               (map_path, ltype, name))
    for required in ("ground", "tall"):
        if required not in tile_layers:
            raise CompileError("%s: missing required layer %r" %
                               (map_path, required))
    if objects_layer is None:
        raise CompileError("%s: missing required layer 'objects'" % map_path)

    def compile_cells(layer, name, require_opaque):
        cells = decode_tile_data(layer, width, height, name)
        out = []
        used = set()
        for idx, gid in enumerate(cells):
            col = idx % width
            row = idx // width
            where = "%s cell (%d,%d)" % (name, col, row)
            if gid == 0:
                if require_opaque:
                    raise CompileError("%s: ground layer has an empty cell" %
                                       where)
                out.append(0)
                continue
            if gid & GID_FLIP_D:
                raise CompileError("%s: diagonal flips are not supported" %
                                   where)
            base = gid & GID_MASK
            if base < firstgid:
                raise CompileError("%s: GID %d is below firstgid %d" %
                                   (where, base, firstgid))
            tid = base - firstgid
            if tid < 0 or tid >= tilecount:
                raise CompileError("%s: GID %d maps to tile id %d, outside "
                                   "0..%d" % (where, base, tid, tilecount - 1))
            meta = ts["tiles"][tid]
            if meta["width_cells"] != 1 or meta["height_cells"] != 1:
                raise CompileError("%s: tile %d (%s) is multi-cell; W0 "
                                   "supports 1x1 tiles only" %
                                   (where, tid, meta["name"]))
            want = "opaque" if require_opaque else "alpha"
            if meta["alpha_class"] != want:
                raise CompileError(
                    "%s: tile %d (%s) has alpha_class %r, %s layer needs %r" %
                    (where, tid, meta["name"], meta["alpha_class"],
                     name, want))
            cell = tid + 1
            if gid & GID_FLIP_H:
                cell |= CELL_HFLIP
            if gid & GID_FLIP_V:
                cell |= CELL_VFLIP
            used.add(tid)
            out.append(cell)
        return out, used

    ground, used_g = compile_cells(tile_layers["ground"], "ground", True)
    tall, used_t = compile_cells(tile_layers["tall"], "tall", False)

    raw_objects = objects_layer.get("objects", [])
    if not isinstance(raw_objects, list):
        raise CompileError("%s: objects layer has bad objects list" % map_path)
    objects = []
    seen_names = set()
    for i, obj in enumerate(raw_objects):
        if not isinstance(obj, dict):
            raise CompileError("%s: bad object #%d" % (map_path, i))
        name = obj.get("name")
        if not isinstance(name, str) or not name:
            raise CompileError("%s: object #%d has no name" % (map_path, i))
        _check_c_string(name, "%s object name %r" % (map_path, name))
        if name in seen_names:
            raise CompileError("%s: duplicate object name %r" % (map_path, name))
        seen_names.add(name)
        otype = obj.get("type", obj.get("class", ""))
        if not isinstance(otype, str):
            raise CompileError("%s: object %r has bad type" % (map_path, name))
        _check_c_string(otype, "%s object type %r" % (map_path, otype))
        x = _int_value(obj.get("x"), "object %s x" % name)
        y = _int_value(obj.get("y"), "object %s y" % name)
        w = _int_value(obj.get("width", 0), "object %s width" % name)
        h = _int_value(obj.get("height", 0), "object %s height" % name)
        if w <= 0 or h <= 0:
            raise CompileError("%s: object %r needs positive width/height" %
                               (map_path, name))
        if x < 0 or y < 0 or x + w > width * TILE_SIZE or \
                y + h > height * TILE_SIZE:
            raise CompileError(
                "%s: object %r rect %d,%d %dx%d is outside map %dx%d px" %
                (map_path, name, x, y, w, h, width * TILE_SIZE,
                 height * TILE_SIZE))
        props = parse_properties(obj.get("properties"),
                                 "%s object %r" % (map_path, name))
        kind = 0
        hp = 0
        if otype == "ground_target":
            kind_name = props.get("kind", "turret")
            if kind_name not in GROUND_KINDS:
                raise CompileError(
                    "%s: object %r has unknown ground target kind %r "
                    "(expected turret or building)" %
                    (map_path, name, kind_name))
            kind = GROUND_KINDS[kind_name]
            hp_raw = props.get("hp", DEFAULT_HP[kind_name])
            hp = _int_value(hp_raw, "object %s hp" % name)
            if hp < 1 or hp > 99:
                raise CompileError("%s: object %r hp %d must be 1..99" %
                                   (map_path, name, hp))
        objects.append({
            "name": name,
            "type": otype,
            "x": x, "y": y, "w": w, "h": h,
            "kind": kind, "hp": hp,
        })
    if not objects:
        raise CompileError("%s: objects layer is empty" % map_path)
    # Deterministic order: y, x, name (roughly depth order).
    objects.sort(key=lambda o: (o["y"], o["x"], o["name"]))
    by_name = {o["name"]: o for o in objects}

    timeline = load_json(timeline_path, "timeline")
    tl = validate_timeline(timeline, by_name, height)
    target = by_name[tl["ground_target"]]
    target_index = next(i for i, o in enumerate(objects)
                        if o["name"] == target["name"])

    return {
        "width": width,
        "height": height,
        "tilecount": tilecount,
        "tsx": ts,
        "ground": ground,
        "tall": tall,
        "objects": objects,
        "used_tiles": sorted(used_g | used_t),
        "timeline": tl,
        "target_index": target_index,
    }


def validate_timeline(doc, by_name, map_height):
    if not isinstance(doc, dict):
        raise CompileError("timeline must be a JSON object")
    if doc.get("version") != 1:
        raise CompileError("timeline: version must be 1")
    for key in doc:
        if key not in ("version", "air_wave", "ground_target",
                       "stage_clear"):
            raise CompileError("timeline: unknown field %r" % key)
    travel = (map_height - MIN_MAP_HEIGHT) * TILE_SIZE
    aw = doc.get("air_wave")
    if not isinstance(aw, dict):
        raise CompileError("timeline: air_wave must be an object")
    for key in aw:
        if key not in ("trigger_scroll", "enemy", "count", "spacing", "side"):
            raise CompileError("timeline: air_wave unknown field %r" % key)
    for key in ("trigger_scroll", "enemy", "count", "spacing", "side"):
        if key not in aw:
            raise CompileError("timeline: air_wave missing %r" % key)
    air_trigger = _int_value(aw["trigger_scroll"],
                             "timeline air_wave.trigger_scroll")
    if air_trigger < 0 or air_trigger > travel:
        raise CompileError(
            "timeline: air_wave.trigger_scroll %d must be 0..%d" %
            (air_trigger, travel))
    enemy = aw["enemy"]
    if not isinstance(enemy, str) or enemy not in ENEMY_NAMES:
        raise CompileError(
            "timeline: air_wave.enemy %r must be one of %s" %
            (enemy, ", ".join(sorted(ENEMY_NAMES))))
    count = _int_value(aw["count"], "timeline air_wave.count")
    if count < 1 or count > 12:
        raise CompileError("timeline: air_wave.count %d must be 1..12" % count)
    spacing = _int_value(aw["spacing"], "timeline air_wave.spacing")
    if spacing < 0 or spacing > 1024:
        raise CompileError(
            "timeline: air_wave.spacing %d must be 0..1024" % spacing)
    side = aw["side"]
    if not isinstance(side, str) or side not in SIDE_NAMES:
        raise CompileError(
            "timeline: air_wave.side %r must be left, right or center" % side)
    target_name = doc.get("ground_target")
    if not isinstance(target_name, str) or target_name not in by_name:
        raise CompileError(
            "timeline: ground_target %r is not an object in the Tiled "
            "objects layer" % (target_name,))
    target = by_name[target_name]
    if target["type"] != "ground_target":
        raise CompileError(
            "timeline: ground_target %r has type %r, not ground_target" %
            (target_name, target["type"]))
    sc = doc.get("stage_clear")
    if not isinstance(sc, dict):
        raise CompileError("timeline: stage_clear must be an object")
    for key in sc:
        if key != "trigger_scroll":
            raise CompileError("timeline: stage_clear unknown field %r" % key)
    if "trigger_scroll" not in sc:
        raise CompileError("timeline: stage_clear missing trigger_scroll")
    clear_trigger = _int_value(sc["trigger_scroll"],
                               "timeline stage_clear.trigger_scroll")
    if clear_trigger < 0 or clear_trigger > travel:
        raise CompileError(
            "timeline: stage_clear.trigger_scroll %d must be 0..%d" %
            (clear_trigger, travel))
    if air_trigger > clear_trigger:
        raise CompileError(
            "timeline: stage_clear.trigger_scroll %d must not precede "
            "air_wave.trigger_scroll %d" % (clear_trigger, air_trigger))
    return {
        "air_trigger": air_trigger,
        "enemy": ENEMY_NAMES[enemy],
        "enemy_name": enemy,
        "count": count,
        "spacing": spacing,
        "side": SIDE_NAMES[side],
        "side_name": side,
        "ground_target": target_name,
        "target_index": None,
        "clear_trigger": clear_trigger,
    }


def _check_c_string(text, where):
    for ch in text:
        code = ord(ch)
        if code < 0x20 or code > 0x7E or ch in ('"', '\\'):
            raise CompileError("%s: only printable ASCII without quotes or "
                               "backslashes is allowed" % where)


def c_string(text):
    _check_c_string(text, "string")
    return '"' + text + '"'


# ---------- C header emission ----------

def format_int_list(values, per_line=8):
    lines = []
    for i in range(0, len(values), per_line):
        chunk = values[i:i + per_line]
        lines.append("    " + ", ".join(str(v) for v in chunk) + ",")
    return lines


def format_words(words, per_line=8):
    lines = []
    for i in range(0, len(words), per_line):
        chunk = words[i:i + per_line]
        lines.append("    " + ", ".join("0x%08Xu" % w for w in chunk) + ",")
    return lines


def emit_header(stage):
    ts = stage["tsx"]
    tl = stage["timeline"]
    height = stage["height"]
    travel = (height - MIN_MAP_HEIGHT) * TILE_SIZE
    lines = [
        "/* GENERATED by games/flyover/tmx2c.py. Do not edit. */",
        "#ifndef FLYOVER_W0_STAGE_H",
        "#define FLYOVER_W0_STAGE_H",
        "",
        "#define W0_MAP_W %d" % stage["width"],
        "#define W0_MAP_H %d" % height,
        "#define W0_MAP_LAYER_LEN (W0_MAP_W * W0_MAP_H)",
        "#define W0_MAP_TRAVEL ((W0_MAP_H - %d) * %d)" %
        (MIN_MAP_HEIGHT, TILE_SIZE),
        "#define W0_TILE_COUNT %d" % stage["tilecount"],
        "#define W0_TILE_TS %d" % TILE_SIZE,
        "#define W0_TILE_PIXELS (W0_TILE_TS * W0_TILE_TS)",
        "#define W0_CELL_ID_MASK 0x%Xu" % CELL_ID_MASK,
        "#define W0_CELL_HFLIP 0x%Xu" % CELL_HFLIP,
        "#define W0_CELL_VFLIP 0x%Xu" % CELL_VFLIP,
        "",
        "/* Timeline values compiled from the JSON; edits here are generated. */",
        "#define W0_AIR_TRIGGER %d" % tl["air_trigger"],
        "#define W0_AIR_ENEMY %d /* %s */" % (tl["enemy"], tl["enemy_name"]),
        "#define W0_AIR_COUNT %d" % tl["count"],
        "#define W0_AIR_SPACING %d" % tl["spacing"],
        "#define W0_AIR_SIDE %d /* %s */" % (tl["side"], tl["side_name"]),
        "#define W0_CLEAR_TRIGGER %d" % tl["clear_trigger"],
        "#define W0_GROUND_TARGET_INDEX %d" % stage["target_index"],
        "",
        "/* Object table from the Tiled `objects` layer, sorted by y, x, name.",
        " * kind: 0 = turret, 1 = building. */",
        "#define W0_OBJECT_COUNT %d" % len(stage["objects"]),
        "struct w0_object {",
        "    const char *name;",
        "    const char *type;",
        "    short x, y, w, h;",
        "    unsigned char kind;",
        "    unsigned char hp;",
        "};",
        "static const struct w0_object w0_objects[W0_OBJECT_COUNT] = {",
    ]
    for obj in stage["objects"]:
        lines.append(
            "    { %s, %s, %d, %d, %d, %d, %d, %d }," %
            (c_string(obj["name"]), c_string(obj["type"]),
             obj["x"], obj["y"], obj["w"], obj["h"],
             obj["kind"], obj["hp"]))
    lines.extend([
        "};",
        "",
        "/* Tile cells: low 9 bits = tile id + 1 (0 = empty), bits 9/10 = h/v flip. */",
        "static const unsigned short w0_ground_cells[W0_MAP_LAYER_LEN] = {",
    ])
    lines.extend(format_int_list(stage["ground"], 20))
    lines.extend([
        "};",
        "static const unsigned short w0_tall_cells[W0_MAP_LAYER_LEN] = {",
    ])
    lines.extend(format_int_list(stage["tall"], 20))
    lines.extend([
        "};",
        "",
        "/* Only referenced tile pixels are embedded; each word is 0xAABBGGRR.",
        " * Little-endian memory order is R,G,B,A as SPRITE_RGBA expects. */",
    ])
    for tid in stage["used_tiles"]:
        words = tile_words(tid, tile_rgba(ts, tid))
        lines.append("static const unsigned int w0_tile_%d[W0_TILE_PIXELS] = {" %
                     tid)
        lines.extend(format_words(words))
        lines.append("};")
        lines.append("")
    lines.append("static const unsigned int *const w0_tile_table[W0_TILE_COUNT] = {")
    for tid in stage["used_tiles"]:
        lines.append("    [%d] = w0_tile_%d," % (tid, tid))
    lines.extend([
        "};",
        "",
        "#endif /* FLYOVER_W0_STAGE_H */",
        "",
    ])
    return "\n".join(lines)


def compile_stage(map_path, timeline_path):
    stage = parse_map(map_path, timeline_path)
    return emit_header(stage)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--check", action="store_true",
                    help="fail if OUT.h differs from the generated bytes")
    ap.add_argument("map", help="Tiled JSON map (.tmj)")
    ap.add_argument("timeline", help="timeline JSON file")
    ap.add_argument("out", help="generated C header to write")
    args = ap.parse_args(argv)
    try:
        text = compile_stage(args.map, args.timeline)
    except CompileError as exc:
        print("tmx2c: %s" % exc, file=sys.stderr)
        return 2
    data = text.encode("utf-8")
    out = Path(args.out)
    if args.check:
        try:
            current = out.read_bytes()
        except OSError as exc:
            print("tmx2c: cannot read %s: %s" % (out, exc), file=sys.stderr)
            return 2
        if current != data:
            print("tmx2c: %s is stale; rebuild it" % out, file=sys.stderr)
            return 1
        print("tmx2c: %s matches %s + %s" %
              (out, args.map, args.timeline))
        return 0
    try:
        out.write_bytes(data)
    except OSError as exc:
        print("tmx2c: cannot write %s: %s" % (out, exc), file=sys.stderr)
        return 2
    print("tmx2c: wrote %s (%d bytes)" % (out, len(data)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
