#!/usr/bin/env python3
"""Minimal .lvl -> C header compiler for FLYOVER W0.

Reads a `.lvl` v1.1 stage, validates it with validate_level.py, resolves
tile names through tile_registry.json + tileset.tsx, computes the
row-to-dist mapping (`dist_of_row`) and a dist-keyed altitude profile, and
emits the generated header included by the FLYOVER_W0_STAGE debug build.

Standard library only; byte-deterministic output.

Usage:
    python3 games/flyover/stagec.py STAGE.lvl OUT.h
    python3 games/flyover/stagec.py --check STAGE.lvl OUT.h
"""
import argparse
import math
import struct
import sys
import xml.etree.ElementTree as ET
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from validate_level import (  # noqa: E402
    compute_dist_of_rows,
    load_libraries,
    validate_lvl_text,
)

TILE_SIZE = 32
MAP_WIDTH = 30
MAX_TILE_COUNT = 511
BG_VIS_ROWS = 18
LAYER_ORDER = ("gen_ground", "edit_ground", "decor", "tall", "overlay")

ENEMY_NAMES = ("diver", "weaver", "sentry", "dart", "tank", "ace",
               "shark", "slime", "jack")
ENEMY_INDEX = {name: i for i, name in enumerate(ENEMY_NAMES)}
GROUND_KINDS = {"g_turret": 0, "g_building": 1}
DROP_INDEX = {"none": 0, "power": 1, "shield": 2, "bomb": 3,
              "medal": 4, "1up": 5}
EVENT_KINDS = {
    "scroll": 0,
    "music": 1,
    "mid_boss": 2,
    "boss": 3,
    "checkpoint": 4,
    "stage_end": 5,
    "banner": 6,
    "wait_clear": 7,
    "beat": 8,
    "flak": 9,
    "struct": 10,
}
BIOME_RUNTIME = {"sky": 0, "farmland": 1, "forest": 2,
                 "stratosphere": 3, "jungle": 2}
DEFAULT_ALT = {"sky": 600, "farmland": 300, "forest": 150,
               "stratosphere": 900, "jungle": 200}
WALL_GAP_DEFAULTS = {"gap_x": 320, "gap_w": 160}


class CompileError(Exception):
    pass


# ---------- PNG / TSX atlas reading (same atlas layout as the T2 export) ----------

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
    path = Path(path)
    try:
        root = ET.parse(str(path)).getroot()
    except (OSError, ET.ParseError) as exc:
        raise CompileError("%s: cannot read TSX tileset: %s" % (path, exc))
    ts = int(root.attrib.get("tilewidth", "0"))
    th = int(root.attrib.get("tileheight", "0"))
    if ts != TILE_SIZE or th != TILE_SIZE:
        raise CompileError("%s: expected %dx%d tiles" %
                           (path, TILE_SIZE, TILE_SIZE))
    columns = int(root.attrib.get("columns", "0"))
    tilecount = int(root.attrib.get("tilecount", "0"))
    if columns < 1 or tilecount < 1 or tilecount > MAX_TILE_COUNT:
        raise CompileError("%s: bad tileset columns/tilecount" % path)
    image = root.find("image")
    if image is None or not image.attrib.get("source"):
        raise CompileError("%s: tileset has no image" % path)
    img_path = path.parent / image.attrib["source"]
    if not img_path.exists():
        raise CompileError("%s: tileset image missing: %s" % (path, img_path))
    tiles = {}
    for tile_el in root.findall("tile"):
        tid = int(tile_el.attrib["id"])
        if tid < 0 or tid >= tilecount or tid in tiles:
            raise CompileError("%s: bad/duplicate tile id %d" % (path, tid))
        props = {}
        for prop in tile_el.findall("properties/property"):
            name = prop.attrib.get("name")
            if not name:
                continue
            props[name] = prop.attrib.get("value", prop.text or "")
        meta = {
            "id": tid,
            "name": props.get("name", "tile_%d" % tid),
            "width_cells": int(props.get("width_cells", "1")),
            "height_cells": int(props.get("height_cells", "1")),
        }
        tiles[tid] = meta
    if len(tiles) != tilecount:
        raise CompileError("%s: TSX missing tile metadata" % path)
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
    img_w = int(image.attrib.get("width", "0"))
    img_h = int(image.attrib.get("height", "0"))
    if img_w != atlas_w or img_h != atlas_h:
        raise CompileError("%s: atlas image is %dx%d, expected %dx%d" %
                           (path, img_w, img_h, atlas_w, atlas_h))
    png_w, png_h, rgba = png_read_rgba(img_path)
    if (png_w, png_h) != (img_w, img_h):
        raise CompileError("%s: PNG size disagrees with TSX" % path)
    return {
        "tilecount": tilecount,
        "tiles": tiles,
        "positions": positions,
        "image_w": png_w,
        "image_h": png_h,
        "rgba": rgba,
    }


def tile_rgba(ts, tid):
    meta = ts["tiles"][tid]
    if meta["width_cells"] != 1 or meta["height_cells"] != 1:
        raise CompileError("tile %d (%s) is multi-cell; W0 supports 1x1 tiles only" %
                           (tid, meta["name"]))
    tx, ty = ts["positions"][tid]
    width = ts["image_w"]
    rgba = ts["rgba"]
    rows = []
    for y in range(TILE_SIZE):
        off = ((ty + y) * width + tx) * 4
        rows.append(rgba[off:off + TILE_SIZE * 4])
    return b"".join(rows)


def tile_words(rgba):
    words = []
    for i in range(0, len(rgba), 4):
        r, g, b, a = rgba[i:i + 4]
        words.append((a << 24) | (b << 16) | (g << 8) | r)
    return words


def _check_c_string(text, where):
    for ch in text:
        code = ord(ch)
        if code < 0x20 or code > 0x7E or ch in ('"', '\\'):
            raise CompileError("%s: only printable ASCII without quotes or "
                               "backslashes is allowed" % where)


def c_string(text, where="string"):
    _check_c_string(text, where)
    return '"' + text + '"'


# ---------- .lvl parsing ----------

def parse_lvl(text):
    section = None
    cur_layer = None
    header = {}
    profile = []
    legend = {}
    layers = {}
    objects = []
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        if line.startswith("[") and line.endswith("]"):
            tag = line[1:-1].strip()
            if tag.startswith("layer "):
                cur_layer = tag[6:].strip()
                layers.setdefault(cur_layer, [])
                section = "layer"
            elif tag in ("header", "profile", "legend", "objects"):
                section = tag
                cur_layer = None
            else:
                raise CompileError("unknown section [%s]" % tag)
            continue
        if section == "header":
            k, v = [p.strip() for p in line.split("=", 1)]
            header[k] = v
        elif section == "profile":
            parts = line.split()
            ptype = parts[0]
            props = {}
            for tok in parts[1:]:
                k, v = tok.split("=", 1)
                props[k] = v
            profile.append((ptype, props))
        elif section == "legend":
            k, v = [p.strip() for p in line.split("=", 1)]
            legend[k] = v
        elif section == "layer" and cur_layer:
            layers[cur_layer].append(line.split())
        elif section == "objects":
            parts = line.split()
            otype = parts[0]
            props = {}
            for tok in parts[1:]:
                k, v = tok.split("=", 1)
                props[k] = v
            objects.append((otype, props))
        else:
            raise CompileError("content outside section: %r" % line)
    return {
        "header": header,
        "profile": profile,
        "legend": legend,
        "layers": layers,
        "objects": objects,
    }


def load_json(path, what):
    import json
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CompileError("%s: cannot read %s: %s" % (path, what, exc))


def _int_prop(props, key, default=None):
    if key not in props:
        return default
    return int(props[key])


def compile_stage(lvl_path, libs=None, tsx_path=None, registry_path=None):
    lvl_path = Path(lvl_path)
    try:
        text = lvl_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise CompileError("%s: cannot read stage: %s" % (lvl_path, exc))
    if libs is None:
        libs, lib_errs = load_libraries()
        if lib_errs:
            raise CompileError("libraries: " + "; ".join(lib_errs))
    errs = validate_lvl_text(text, libs)
    if errs:
        raise CompileError("; ".join(errs))
    parsed = parse_lvl(text)
    header = parsed["header"]
    cols = int(header["cols"])
    rows = int(header["rows"])
    if cols != MAP_WIDTH:
        raise CompileError("cols must be %d" % MAP_WIDTH)
    lead_rows = int(header.get("lead_rows", "2"))
    scroll_default = int(header["scroll_default"])

    # Profile keyframes (row -> alt) and scroll overrides.
    keyframes = []
    for ptype, props in parsed["profile"]:
        if ptype == "keyframe":
            keyframes.append((int(props["row"]), int(props["alt"])))
    if not keyframes:
        keyframes = [(0, DEFAULT_ALT[header["biome"]])]
    scroll_overrides = {}
    for otype, props in parsed["objects"]:
        if otype == "event" and props.get("kind") == "scroll":
            scroll_overrides[int(props["row"])] = int(props["value"])
    dist_of_row, dist_profile = compute_dist_of_rows(
        rows, TILE_SIZE, keyframes, scroll_overrides)

    def trigger_dist(row):
        return dist_of_row[max(0, row - lead_rows)]

    # Resolve tile names through the registry and TSX atlas.
    tsx_path = Path(tsx_path) if tsx_path else HERE / "tileset.tsx"
    registry_path = (Path(registry_path) if registry_path
                     else HERE / "tile_registry.json")
    raw_registry = load_json(registry_path, "tile registry")
    tile_registry = {k: v for k, v in raw_registry.items()
                     if isinstance(v, int)}
    ts = read_tsx(tsx_path)
    name_to_id = {}
    for name, tid in tile_registry.items():
        if tid < 0 or tid >= ts["tilecount"]:
            raise CompileError("tile registry id %r -> %d outside 0..%d" %
                               (name, tid, ts["tilecount"] - 1))
        if tid in ts["tiles"] and ts["tiles"][tid]["name"] == name:
            name_to_id[name] = tid
        else:
            raise CompileError("tile registry name %r -> id %d disagrees with TSX" %
                               (name, tid))

    legend = parsed["legend"]
    used_tiles = set()
    layer_cells = {}
    for lname in LAYER_ORDER:
        lrows = parsed["layers"].get(lname, [])
        cells = []
        for r in range(rows):
            codes = lrows[r] if r < len(lrows) else [".."] * cols
            for c, code in enumerate(codes):
                if code == "..":
                    if lname == "gen_ground":
                        raise CompileError("[layer gen_ground] row %d col %d: "
                                           "empty ground cell" % (r, c))
                    cells.append(0)
                    continue
                tname = legend.get(code)
                if not tname or tname == "empty":
                    raise CompileError("[layer %s] row %d col %d: unknown code %r" %
                                       (lname, r, c, code))
                tid = name_to_id.get(tname)
                if tid is None:
                    raise CompileError("[layer %s] row %d col %d: unknown tile %r" %
                                       (lname, r, c, tname))
                meta = ts["tiles"][tid]
                if meta["width_cells"] != 1 or meta["height_cells"] != 1:
                    raise CompileError("[layer %s] row %d col %d: tile %r is %dx%d "
                                       "cells; W0 supports 1x1 tiles only" %
                                       (lname, r, c, tname, meta["width_cells"],
                                        meta["height_cells"]))
                cells.append(tid + 1)
                used_tiles.add(tid)
        layer_cells[lname] = cells

    # Recipes / paths / enemies libraries.
    recipe_map = {r["id"]: r for r in libs.get("recipes", {}).get("recipes", [])}
    layout_names = []
    for rec in libs.get("recipes", {}).get("recipes", []):
        layout = rec.get("layout", "")
        if layout not in layout_names:
            layout_names.append(layout)
    layout_index = {name: i for i, name in enumerate(layout_names)}
    path_index = {p["id"]: i for i, p
                  in enumerate(libs.get("paths", {}).get("paths", []))}
    enemy_defs = {e["id"]: e for e in libs.get("enemies", {}).get("enemies", [])}
    waypoint_names = {props["name"] for otype, props in parsed["objects"]
                      if otype == "path" and props.get("kind", "waypoint") == "waypoint"
                      and "name" in props}

    waves = []
    targets = []
    events = []
    scroll_events = []
    for index, (otype, props) in enumerate(parsed["objects"]):
        if otype == "wave":
            row = int(props["row"])
            rec_id = props["recipe"]
            rec = recipe_map.get(rec_id, {})
            enemy_name = props["enemy"]
            if enemy_name not in ENEMY_INDEX:
                raise CompileError("wave enemy %r is not an air foe in W0 stagec" %
                                   enemy_name)
            pname = props.get("path", "none")
            if pname.startswith("velocity:"):
                pname = pname.split(":", 1)[1]
            if pname in path_index:
                path_val = path_index[pname]
            elif pname in waypoint_names:
                path_val = 0       # waypoint execution is not part of W0
            else:
                raise CompileError("wave path %r unknown" % pname)
            layout = layout_index.get(rec.get("layout", ""), 0)
            gap_x = int(props.get("gap_x", WALL_GAP_DEFAULTS["gap_x"]))
            gap_w = int(props.get("gap_w", WALL_GAP_DEFAULTS["gap_w"]))
            waves.append({
                "order": index,
                "trigger_dist": trigger_dist(row),
                "col": int(props["col"]),
                "row": row,
                "sub_x": int(props.get("sub_x", "0")),
                "enemy": ENEMY_INDEX[enemy_name],
                "enemy_name": enemy_name,
                "count": int(props["count"]),
                "interval": int(props.get("interval", "0")),
                "layout": layout,
                "recipe": rec_id,
                "path": path_val,
                "drop": DROP_INDEX[props.get("drop", "none")],
                "gap_x": gap_x,
                "gap_w": gap_w,
                "spacing_x": int(rec.get("spacing_x", 0)),
                "spacing_y": int(rec.get("spacing_y", 0)),
            })
        elif otype == "target":
            row = int(props["row"])
            kind_name = props["kind"]
            if kind_name not in GROUND_KINDS:
                raise CompileError("target kind %r is not supported by W0 stagec "
                                   "(expected g_turret or g_building)" % kind_name)
            hp_default = int(enemy_defs.get(kind_name, {}).get("hp", 3))
            targets.append({
                "order": index,
                "trigger_dist": trigger_dist(row),
                "col": int(props["col"]),
                "row": row,
                "kind": GROUND_KINDS[kind_name],
                "kind_name": kind_name,
                "hp": int(props.get("hp", hp_default)),
                "angle": int(props.get("angle", "0")),
                "drop": DROP_INDEX[props.get("drop", "none")],
            })
        elif otype == "event":
            row = int(props["row"])
            kind = props["kind"]
            value = props.get("value", "")
            aux = 0
            a = b = c = 0
            if kind == "scroll":
                a = int(value)
                scroll_events.append({
                    "order": index,
                    "row": row,
                    "trigger_dist": dist_of_row[row],
                    "speed": int(value),
                })
            elif kind == "beat":
                a = int(value)
            elif kind == "wait_clear":
                aux = 0 if value == "all" else 1
            elif kind == "flak":
                r0, r1, burst = [int(p) for p in value.split(",")]
                a = dist_of_row[r0]
                b = dist_of_row[r1]
                c = burst
                aux = 0
            elif kind == "struct":
                aux = {"airstrip": 0, "bridge": 1,
                       "radar_bank": 2, "convoy": 3}.get(value, 0)
            events.append({
                "order": index,
                "trigger_dist": trigger_dist(row),
                "col": int(props["col"]),
                "row": row,
                "kind": EVENT_KINDS[kind],
                "kind_name": kind,
                "aux": aux,
                "a": a, "b": b, "c": c,
                "value": value,
            })

    waves.sort(key=lambda w: (w["trigger_dist"], w["order"]))
    targets.sort(key=lambda t: (t["trigger_dist"], t["order"]))
    events.sort(key=lambda e: (e["trigger_dist"], e["order"]))
    scroll_events.sort(key=lambda s: (s["row"], s["order"]))

    return {
        "header": header,
        "name": header["stage"],
        "cols": cols,
        "rows": rows,
        "lead_rows": lead_rows,
        "scroll_default": scroll_default,
        "biome": header["biome"],
        "biome_runtime": BIOME_RUNTIME[header["biome"]],
        "keyframes": keyframes,
        "dist_of_row": dist_of_row,
        "dist_profile": dist_profile,
        "legend": legend,
        "layer_cells": layer_cells,
        "used_tiles": sorted(used_tiles),
        "tsx": ts,
        "waves": waves,
        "targets": targets,
        "events": events,
        "scroll_events": scroll_events,
        "layout_names": layout_names,
        "travel": max(0, (rows - 1) * TILE_SIZE),
    }


# ---------- C header emission ----------

def format_ints(values, per_line=16):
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
    lines = [
        "/* GENERATED by games/flyover/stagec.py. Do not edit. */",
        "#ifndef FLYOVER_W0_STAGE_H",
        "#define FLYOVER_W0_STAGE_H",
        "",
        "#define W0_STAGE_NAME %s" % c_string(stage["name"], "stage name"),
        "#define W0_MAP_W %d" % stage["cols"],
        "#define W0_MAP_H %d" % stage["rows"],
        "#define W0_MAP_LAYER_LEN (W0_MAP_W * W0_MAP_H)",
        "#define W0_TILE_TS %d" % TILE_SIZE,
        "#define W0_TILE_PIXELS (W0_TILE_TS * W0_TILE_TS)",
        "#define W0_TILE_COUNT %d" % ts["tilecount"],
        "#define W0_CELL_ID_MASK 0x1FFu",
        "#define W0_MAP_TRAVEL %d" % stage["travel"],
        "#define W0_LEAD_ROWS %d" % stage["lead_rows"],
        "#define W0_SCROLL_DEFAULT %d" % stage["scroll_default"],
        "#define W0_BIOME %d /* %s */" %
        (stage["biome_runtime"], stage["biome"]),
        "",
        "/* Row-to-dist table: dist_of_row[row] from validate_level.py. */",
        "#define W0_DIST_ROW_COUNT %d" % stage["rows"],
        "static const int w0_dist_of_row[W0_DIST_ROW_COUNT] = {",
    ]
    lines.extend(format_ints(stage["dist_of_row"], 12))
    lines.extend([
        "};",
        "",
        "/* Dist-keyed altitude profile (row profile sampled at row",
        " * boundaries, with exact 650/350 threshold keyframes inserted). */",
        "#define W0_PROFILE_N %d" % len(stage["dist_profile"]),
        "static const struct w0_profile_pt { int dist; short alt; }",
        "w0_profile[W0_PROFILE_N] = {",
    ])
    for d, a in stage["dist_profile"]:
        lines.append("    { %d, %d }," % (d, a))
    lines.extend([
        "};",
        "",
        "/* Event kinds (indices fixed in stagec.py). */",
    ])
    for name, value in EVENT_KINDS.items():
        lines.append("#define W0_EV_%s %d" % (name.upper(), value))
    lines.append("")
    for name in stage["layout_names"]:
        macro = "W0_LAYOUT_" + "".join(ch.upper() if ch.isalnum() else "_"
                                       for ch in name)
        lines.append("#define %s %d" % (macro, stage["layout_names"].index(name)))
    lines.extend([
        "",
        "/* Waves, sorted by trigger_dist = dist_of_row(row - lead_rows). */",
        "#define W0_WAVE_COUNT %d" % len(stage["waves"]),
        "#define W0_WAVE_SLOTS (W0_WAVE_COUNT > 0 ? W0_WAVE_COUNT : 1)",
        "struct w0_wave {",
        "    int trigger_dist;",
        "    short col, row, sub_x;",
        "    unsigned char enemy, count, layout, path, drop;",
        "    int interval;",
        "    short gap_x, gap_w;",
        "    short spacing_x, spacing_y;",
        "};",
        "static const struct w0_wave w0_waves[W0_WAVE_SLOTS] = {",
    ])
    if not stage["waves"]:
        lines.append("    { 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0 },")
    for w in stage["waves"]:
        lines.append("    /* %s row=%d -> trigger_dist=%d */" %
                     (w["recipe"], w["row"], w["trigger_dist"]))
        lines.append("    { %d, %d, %d, %d, %d, %d, %d, %d, %d, %d, %d, %d, %d, %d }," %
                     (w["trigger_dist"], w["col"], w["row"], w["sub_x"],
                      w["enemy"], w["count"], w["layout"], w["path"],
                      w["drop"], w["interval"], w["gap_x"], w["gap_w"],
                      w["spacing_x"], w["spacing_y"]))
    lines.extend([
        "};",
        "",
        "/* Ground targets from [objects] target lines. */",
        "#define W0_TARGET_COUNT %d" % len(stage["targets"]),
        "#define W0_TARGET_SLOTS (W0_TARGET_COUNT > 0 ? W0_TARGET_COUNT : 1)",
        "struct w0_target {",
        "    int trigger_dist;",
        "    short col, row;",
        "    unsigned char kind, drop;",
        "    int hp;",
        "    short angle;",
        "};",
        "static const struct w0_target w0_targets[W0_TARGET_SLOTS] = {",
    ])
    if not stage["targets"]:
        lines.append("    { 0, 0, 0, 0, 0, 0, 0 },")
    for t in stage["targets"]:
        lines.append("    /* %s row=%d col=%d */" %
                     (t["kind_name"], t["row"], t["col"]))
        lines.append("    { %d, %d, %d, %d, %d, %d, %d }," %
                     (t["trigger_dist"], t["col"], t["row"], t["kind"],
                      t["drop"], t["hp"], t["angle"]))
    lines.extend([
        "};",
        "",
        "/* Events sorted by trigger_dist. flak a/b are dist_of_row(row0/row1). */",
        "#define W0_EVENT_COUNT %d" % len(stage["events"]),
        "#define W0_EVENT_SLOTS (W0_EVENT_COUNT > 0 ? W0_EVENT_COUNT : 1)",
        "struct w0_event {",
        "    int trigger_dist;",
        "    short col, row;",
        "    unsigned char kind, aux;",
        "    int a, b, c;",
        "    const char *value;",
        "};",
        "static const struct w0_event w0_events[W0_EVENT_SLOTS] = {",
    ])
    if not stage["events"]:
        lines.append('    { 0, 0, 0, 0, 0, 0, 0, 0, "" },')
    for e in stage["events"]:
        lines.append("    /* %s row=%d trigger_dist=%d */" %
                     (e["kind_name"], e["row"], e["trigger_dist"]))
        lines.append("    { %d, %d, %d, %d, %d, %d, %d, %d, %s }," %
                     (e["trigger_dist"], e["col"], e["row"], e["kind"],
                      e["aux"], e["a"], e["b"], e["c"],
                      c_string(e["value"], "event value")))
    lines.extend([
        "};",
        "",
        "/* Scroll speed overrides (integrates with dist_of_row; row-based). */",
        "#define W0_SCROLL_EVENT_COUNT %d" % len(stage["scroll_events"]),
        "#define W0_SCROLL_EVENT_SLOTS (W0_SCROLL_EVENT_COUNT > 0 ? "
        "W0_SCROLL_EVENT_COUNT : 1)",
        "struct w0_scroll_event {",
        "    int trigger_dist;",
        "    short row;",
        "    unsigned char speed;",
        "};",
        "static const struct w0_scroll_event "
        "w0_scroll_events[W0_SCROLL_EVENT_SLOTS] = {",
    ])
    if not stage["scroll_events"]:
        lines.append("    { 0, 0, 0 },")
    for s in stage["scroll_events"]:
        lines.append("    /* row=%d -> dist=%d speed=%d */" %
                     (s["row"], s["trigger_dist"], s["speed"]))
        lines.append("    { %d, %d, %d }," %
                     (s["trigger_dist"], s["row"], s["speed"]))
    lines.extend([
        "};",
        "",
        "/* Terrain layers in composition order. Cells hold tile id + 1. */",
        "#define W0_LAYER_COUNT %d" % len(LAYER_ORDER),
    ])
    for i, lname in enumerate(LAYER_ORDER):
        lines.append("#define W0_LAYER_%s %d" % (lname.upper(), i))
    for lname in LAYER_ORDER:
        lines.append("static const unsigned short w0_layer_%s[W0_MAP_LAYER_LEN] = {"
                     % lname)
        lines.extend(format_ints(stage["layer_cells"][lname], 20))
        lines.append("};")
        lines.append("")
    lines.append("static const unsigned short *const w0_layers[W0_LAYER_COUNT] = {")
    for lname in LAYER_ORDER:
        lines.append("    w0_layer_%s," % lname)
    lines.extend([
        "};",
        "",
        "/* Only referenced 1x1 tile pixels are embedded; each word is",
        " * 0xAABBGGRR (little-endian memory order R,G,B,A). */",
    ])
    for tid in stage["used_tiles"]:
        words = tile_words(tile_rgba(ts, tid))
        lines.append("static const unsigned int w0_tile_%d[W0_TILE_PIXELS] = {" % tid)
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


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--check", action="store_true",
                    help="fail if OUT.h differs from the generated bytes")
    ap.add_argument("lvl", help="FLYOVER .lvl stage file")
    ap.add_argument("out", help="generated C header to write")
    args = ap.parse_args(argv)
    try:
        stage = compile_stage(args.lvl)
        text = emit_header(stage)
    except CompileError as exc:
        print("stagec: %s" % exc, file=sys.stderr)
        return 2
    data = text.encode("utf-8")
    out = Path(args.out)
    if args.check:
        try:
            current = out.read_bytes()
        except OSError as exc:
            print("stagec: cannot read %s: %s" % (out, exc), file=sys.stderr)
            return 2
        if current != data:
            print("stagec: %s is stale; rebuild it" % out, file=sys.stderr)
            return 1
        print("stagec: %s matches %s" % (out, args.lvl))
        return 0
    try:
        out.write_bytes(data)
    except OSError as exc:
        print("stagec: cannot write %s: %s" % (out, exc), file=sys.stderr)
        return 2
    print("stagec: wrote %s (%d bytes)" % (out, len(data)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
