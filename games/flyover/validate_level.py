#!/usr/bin/env python3
"""Stdlib-only validator for FLYOVER .lvl stages, data/*.yaml, and schemas/*.schema.json.

Usage:
  python3 games/flyover/validate_level.py data/stage_example.lvl
  python3 games/flyover/validate_level.py --self-test
"""

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
DATA_DIR = ROOT / "data"
SCHEMA_DIR = ROOT / "schemas"

VALID_BIOMES = {"sky", "farmland", "forest", "stratosphere", "jungle"}
VALID_LAYERS = {"gen_ground", "edit_ground", "decor", "tall", "overlay"}
VALID_DROPS = {"none", "power", "shield", "bomb", "medal", "1up"}
VALID_PROP_LAYERS = {"ground", "tall", "overlay"}
VALID_EVENTS = {
    "scroll", "music", "mid_boss", "boss", "checkpoint", "stage_end", "banner",
    "wait_clear", "beat", "flak", "struct",
}
VALID_STRUCTS = {"airstrip", "bridge", "radar_bank", "convoy"}
VALID_ZONES = {"no_spawn", "water", "set_piece"}
WAVE_BASE_KEYS = {
    "col", "row", "sub_x", "recipe", "enemy", "count", "interval",
    "path", "drop", "diff_min", "diff_max",
}


def _parse_scalar(val: str):
    if val == "true":
        return True
    if val == "false":
        return False
    if re.fullmatch(r"-?\d+", val):
        return int(val)
    if (val.startswith('"') and val.endswith('"')) or (val.startswith("'") and val.endswith("'")):
        return val[1:-1]
    return val


def parse_yaml_subset(text: str):
    """Parse the YAML subset used by data/*.yaml (mappings, lists of mappings, scalars)."""
    raw_lines = []
    for line in text.splitlines():
        s = line.split("#", 1)[0].rstrip()
        if s.strip():
            raw_lines.append((len(s) - len(s.lstrip(" ")), s.strip()))

    def parse_block(idx: int, min_indent: int):
        if idx >= len(raw_lines):
            return {}, idx
        indent, content = raw_lines[idx]
        if content.startswith("- "):
            arr = []
            while idx < len(raw_lines) and raw_lines[idx][0] == indent and raw_lines[idx][1].startswith("- "):
                item_str = raw_lines[idx][1][2:].strip()
                item = {}
                if ":" in item_str:
                    k, v = item_str.split(":", 1)
                    k, v = k.strip(), v.strip()
                    if v:
                        item[k] = _parse_scalar(v)
                    else:
                        sub, idx = parse_block(idx + 1, indent + 2)
                        item[k] = sub
                        idx -= 1
                idx += 1
                while idx < len(raw_lines) and raw_lines[idx][0] > indent:
                    sub_indent, sub_line = raw_lines[idx]
                    if sub_line.startswith("- "):
                        break
                    if ":" not in sub_line:
                        raise ValueError(f"Expected key: value, got {sub_line!r}")
                    k, v = sub_line.split(":", 1)
                    k, v = k.strip(), v.strip()
                    if v:
                        item[k] = _parse_scalar(v)
                        idx += 1
                    else:
                        sub, idx = parse_block(idx + 1, sub_indent + 1)
                        item[k] = sub
                arr.append(item)
            return arr, idx
        obj = {}
        while idx < len(raw_lines) and raw_lines[idx][0] >= min_indent:
            cur_indent, line = raw_lines[idx]
            if cur_indent != indent or line.startswith("- "):
                break
            if ":" not in line:
                raise ValueError(f"Expected key: value, got {line!r}")
            k, v = line.split(":", 1)
            k, v = k.strip(), v.strip()
            if v:
                obj[k] = _parse_scalar(v)
                idx += 1
            else:
                sub, idx = parse_block(idx + 1, cur_indent + 1)
                obj[k] = sub
        return obj, idx

    parsed, _ = parse_block(0, 0)
    return parsed


def validate_against_schema(data, schema: dict, path: str = "$") -> list[str]:
    errs = []
    t = schema.get("type")
    if t == "object":
        if not isinstance(data, dict):
            return [f"{path}: expected object, got {type(data).__name__}"]
        for req in schema.get("required", []):
            if req not in data:
                errs.append(f"{path}: missing required key {req!r}")
        props = schema.get("properties", {})
        if schema.get("additionalProperties") is False:
            for k in data:
                if k not in props:
                    errs.append(f"{path}: unexpected property {k!r}")
        for k, v in data.items():
            if k in props:
                errs.extend(validate_against_schema(v, props[k], f"{path}.{k}"))
    elif t == "array":
        if not isinstance(data, list):
            return [f"{path}: expected array, got {type(data).__name__}"]
        if "minItems" in schema and len(data) < schema["minItems"]:
            errs.append(f"{path}: expected at least {schema['minItems']} items")
        if "maxItems" in schema and len(data) > schema["maxItems"]:
            errs.append(f"{path}: expected at most {schema['maxItems']} items")
        item_schema = schema.get("items")
        if item_schema:
            for i, it in enumerate(data):
                errs.extend(validate_against_schema(it, item_schema, f"{path}[{i}]"))
    elif t == "integer":
        if isinstance(data, bool) or not isinstance(data, int):
            return [f"{path}: expected integer, got {data!r}"]
        if "minimum" in schema and data < schema["minimum"]:
            errs.append(f"{path}: {data} < minimum {schema['minimum']}")
        if "maximum" in schema and data > schema["maximum"]:
            errs.append(f"{path}: {data} > maximum {schema['maximum']}")
    elif t == "string":
        if not isinstance(data, str):
            return [f"{path}: expected string, got {data!r}"]
        if "minLength" in schema and len(data) < schema["minLength"]:
            errs.append(f"{path}: string shorter than {schema['minLength']}")
        if "enum" in schema and data not in schema["enum"]:
            errs.append(f"{path}: {data!r} not in {schema['enum']}")
    elif t == "boolean":
        if not isinstance(data, bool):
            return [f"{path}: expected boolean, got {data!r}"]
    return errs


def load_libraries(data_dir: Path = DATA_DIR, schema_dir: Path = SCHEMA_DIR):
    libs = {}
    errs = []
    for name in ("enemies", "recipes", "patterns", "paths", "bosses", "difficulty"):
        ypath = data_dir / f"{name}.yaml"
        spath = schema_dir / f"{name}.schema.json"
        if not ypath.exists():
            errs.append(f"missing {ypath}")
            continue
        if not spath.exists():
            errs.append(f"missing {spath}")
            continue
        obj = parse_yaml_subset(ypath.read_text(encoding="utf-8"))
        schema = json.loads(spath.read_text(encoding="utf-8"))
        errs.extend(validate_against_schema(obj, schema, name))
        libs[name] = obj

    enemy_ids = {e["id"] for e in libs.get("enemies", {}).get("enemies", [])}
    vel_path_ids = {p["id"] for p in libs.get("paths", {}).get("paths", [])}
    for r in libs.get("recipes", {}).get("recipes", []):
        if r.get("enemy") not in enemy_ids:
            errs.append(f"recipes[{r.get('id')}]: unknown enemy {r.get('enemy')!r}")
        if r.get("default_path") not in vel_path_ids:
            errs.append(f"recipes[{r.get('id')}]: unknown default_path {r.get('default_path')!r}")
    return libs, errs


def parse_int(val: str, name: str, errs: list[str], lo=None, hi=None):
    if not re.fullmatch(r"-?\d+", val):
        errs.append(f"{name}: expected int, got {val!r}")
        return None
    n = int(val)
    if lo is not None and n < lo:
        errs.append(f"{name}: {n} < {lo}")
    if hi is not None and n > hi:
        errs.append(f"{name}: {n} > {hi}")
    return n


def parse_kv_tokens(tokens: list[str], lineno: int, errs: list[str]) -> dict[str, str]:
    props = {}
    for tok in tokens:
        if "=" not in tok:
            errs.append(f"line {lineno}: malformed property {tok!r}")
            continue
        k, v = tok.split("=", 1)
        props[k] = v
    return props


def validate_lvl_text(text: str, libs: dict) -> list[str]:
    errs = []
    section = None
    cur_layer = None
    header = {}
    profile_entries = []
    legend = {}
    layers = {}
    objects = []

    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        if line.startswith("[") and line.endswith("]"):
            tag = line[1:-1].strip()
            if tag.startswith("layer "):
                lname = tag[6:].strip()
                if lname not in VALID_LAYERS:
                    errs.append(f"line {lineno}: unknown layer {lname!r}")
                    section, cur_layer = "bad_layer", None
                elif lname in layers:
                    errs.append(f"line {lineno}: duplicate layer {lname!r}")
                    section, cur_layer = "bad_layer", None
                else:
                    layers[lname] = []
                    section, cur_layer = "layer", lname
            elif tag in ("header", "profile", "legend", "objects"):
                section, cur_layer = tag, None
            else:
                errs.append(f"line {lineno}: unknown section [{tag}]")
                section, cur_layer = None, None
            continue

        if section == "header":
            if "=" not in line:
                errs.append(f"line {lineno}: expected key = value in [header]")
                continue
            k, v = [p.strip() for p in line.split("=", 1)]
            header[k] = v
        elif section == "profile":
            parts = line.split()
            profile_entries.append((lineno, parts[0], parse_kv_tokens(parts[1:], lineno, errs)))
        elif section == "legend":
            if "=" not in line:
                errs.append(f"line {lineno}: expected CODE = tile in [legend]")
                continue
            k, v = [p.strip() for p in line.split("=", 1)]
            if len(k) != 2:
                errs.append(f"line {lineno}: legend code {k!r} must be 2 chars")
            legend[k] = v
        elif section == "layer" and cur_layer:
            layers[cur_layer].append((lineno, line.split()))
        elif section == "objects":
            parts = line.split()
            objects.append((lineno, parts[0], parse_kv_tokens(parts[1:], lineno, errs)))
        elif section != "bad_layer":
            errs.append(f"line {lineno}: content outside section: {line!r}")

    # Validate header
    for req in ("stage", "biome", "cols", "rows", "tile_size", "tileset", "sprites", "scroll_default"):
        if req not in header:
            errs.append(f"[header]: missing {req!r}")
    if "biome" in header and header["biome"] not in VALID_BIOMES:
        errs.append(f"[header]: invalid biome {header['biome']!r}")
    cols = parse_int(header.get("cols", "0"), "[header].cols", errs, 30, 30) or 30
    rows = parse_int(header.get("rows", "0"), "[header].rows", errs, 1) or 1
    parse_int(header.get("tile_size", "0"), "[header].tile_size", errs, 32, 32)
    parse_int(header.get("scroll_default", "0"), "[header].scroll_default", errs, 1, 4)
    if "lead_rows" in header:
        parse_int(header["lead_rows"], "[header].lead_rows", errs, 0)
    if "ramp" in header:
        ramp_kv = {}
        for part in header["ramp"].split(","):
            if ":" not in part:
                errs.append(f"[header].ramp: malformed entry {part!r}")
                continue
            rk, rv = part.split(":", 1)
            ramp_kv[rk.strip()] = rv.strip()
        req_ramp = {"wscale_step", "wscale_cap", "boss_base", "boss_per_wave"}
        if set(ramp_kv.keys()) != req_ramp:
            errs.append(f"[header].ramp: expected keys {sorted(req_ramp)}, got {sorted(ramp_kv.keys())}")
        else:
            parse_int(ramp_kv["wscale_step"], "[header].ramp.wscale_step", errs, 1)
            parse_int(ramp_kv["wscale_cap"], "[header].ramp.wscale_cap", errs, 0)
            parse_int(ramp_kv["boss_base"], "[header].ramp.boss_base", errs, 1)
            parse_int(ramp_kv["boss_per_wave"], "[header].ramp.boss_per_wave", errs, 0)

    # Validate [profile]
    kf_rows = []
    for lineno, ptype, props in profile_entries:
        ctx = f"line {lineno} ([profile] {ptype})"
        if ptype == "keyframe":
            r = parse_int(props.get("row", ""), f"{ctx}.row", errs, 0, rows - 1)
            parse_int(props.get("alt", ""), f"{ctx}.alt", errs, 0, 1000)
            if r is not None:
                if kf_rows and r < kf_rows[-1]:
                    errs.append(f"{ctx}: keyframe row {r} < previous {kf_rows[-1]}")
                kf_rows.append(r)
        elif ptype == "region":
            rs = parse_int(props.get("row_start", ""), f"{ctx}.row_start", errs, 0, rows - 1)
            re_ = parse_int(props.get("row_end", ""), f"{ctx}.row_end", errs, 0, rows - 1)
            if rs is not None and re_ is not None and rs > re_:
                errs.append(f"{ctx}: row_start {rs} > row_end {re_}")
            b = props.get("biome", "")
            if b not in VALID_BIOMES:
                errs.append(f"{ctx}: invalid biome {b!r}")
            if not props.get("tileset"):
                errs.append(f"{ctx}: missing tileset")
        else:
            errs.append(f"{ctx}: unknown [profile] entry {ptype!r}")
    if kf_rows and kf_rows[0] != 0:
        errs.append(f"[profile]: first keyframe must be at row 0 (got {kf_rows[0]})")

    # Validate layers
    for lname, lrows in layers.items():
        if len(lrows) != rows:
            errs.append(f"[layer {lname}]: expected {rows} rows, got {len(lrows)}")
        for lineno, codes in lrows:
            if len(codes) != cols:
                errs.append(f"line {lineno} ([layer {lname}]): expected {cols} codes, got {len(codes)}")
            for c in codes:
                if c not in legend:
                    errs.append(f"line {lineno} ([layer {lname}]): unknown legend code {c!r}")

    # Library lookup sets
    enemy_ids = {e["id"] for e in libs.get("enemies", {}).get("enemies", [])}
    recipe_map = {r["id"]: r for r in libs.get("recipes", {}).get("recipes", [])}
    vel_path_ids = {p["id"] for p in libs.get("paths", {}).get("paths", [])}
    boss_ids = {b["id"] for b in libs.get("bosses", {}).get("bosses", [])}
    waypoint_names = set()
    for lineno, otype, props in objects:
        if otype == "path" and props.get("kind", "waypoint") == "waypoint" and "name" in props:
            if props["name"] in waypoint_names:
                errs.append(f"line {lineno}: duplicate path name {props['name']!r}")
            waypoint_names.add(props["name"])

    # Track scroll overrides for overlap check
    scroll_rows = set()

    # Validate objects
    for lineno, otype, props in objects:
        ctx = f"line {lineno} ({otype})"
        if otype == "prop":
            parse_int(props.get("col", ""), f"{ctx}.col", errs, 0, cols - 1)
            parse_int(props.get("row", ""), f"{ctx}.row", errs, 0, rows - 1)
            if "sub_x" in props:
                parse_int(props["sub_x"], f"{ctx}.sub_x", errs, -16, 16)
            if "sub_y" in props:
                parse_int(props["sub_y"], f"{ctx}.sub_y", errs, -16, 16)
            if not props.get("sprite"):
                errs.append(f"{ctx}: missing sprite")
            layer = props.get("layer", "tall")
            if layer not in VALID_PROP_LAYERS:
                errs.append(f"{ctx}: invalid layer {layer!r}")
        elif otype == "target":
            parse_int(props.get("col", ""), f"{ctx}.col", errs, 0, cols - 1)
            parse_int(props.get("row", ""), f"{ctx}.row", errs, 0, rows - 1)
            kind = props.get("kind", "")
            if kind not in enemy_ids:
                errs.append(f"{ctx}: unknown target kind {kind!r}")
            if "angle" in props:
                parse_int(props["angle"], f"{ctx}.angle", errs, 0, 359)
            if "hp" in props:
                parse_int(props["hp"], f"{ctx}.hp", errs, 1)
            drop = props.get("drop", "none")
            if drop not in VALID_DROPS:
                errs.append(f"{ctx}: invalid drop {drop!r}")
        elif otype == "wave":
            parse_int(props.get("col", ""), f"{ctx}.col", errs, 0, cols - 1)
            parse_int(props.get("row", ""), f"{ctx}.row", errs, 0, rows - 1)
            if "sub_x" in props:
                parse_int(props["sub_x"], f"{ctx}.sub_x", errs, -16, 16)
            rec_id = props.get("recipe", "")
            en = props.get("enemy", "")
            if rec_id not in recipe_map:
                errs.append(f"{ctx}: unknown recipe {rec_id!r}")
            if en not in enemy_ids:
                errs.append(f"{ctx}: unknown enemy {en!r}")
            parse_int(props.get("count", ""), f"{ctx}.count", errs, 1, 16)
            parse_int(props.get("interval", "0"), f"{ctx}.interval", errs, 0)
            pname = props.get("path", "none")
            if pname.startswith("velocity:"):
                vname = pname.split(":", 1)[1]
                if vname not in vel_path_ids:
                    errs.append(f"{ctx}: unknown velocity path {vname!r}")
            elif pname not in vel_path_ids and pname not in waypoint_names:
                errs.append(f"{ctx}: unknown path {pname!r}")
            drop = props.get("drop", "none")
            if drop not in VALID_DROPS:
                errs.append(f"{ctx}: invalid drop {drop!r}")
            dmin = parse_int(props.get("diff_min", "0"), f"{ctx}.diff_min", errs, 0, 3)
            dmax = parse_int(props.get("diff_max", "3"), f"{ctx}.diff_max", errs, 0, 3)
            if dmin is not None and dmax is not None and dmin > dmax:
                errs.append(f"{ctx}: diff_min {dmin} > diff_max {dmax}")
            if rec_id in recipe_map:
                allowed = {p["name"]: p for p in recipe_map[rec_id].get("params", [])}
                for pk, pv in props.items():
                    if pk in WAVE_BASE_KEYS:
                        continue
                    if pk not in allowed:
                        errs.append(f"{ctx}: param {pk!r} not declared for recipe {rec_id!r}")
                    else:
                        ps = allowed[pk]
                        parse_int(pv, f"{ctx}.{pk}", errs, ps["min"], ps["max"])
        elif otype == "path":
            pkind = props.get("kind", "waypoint")
            if pkind == "velocity":
                if props.get("name", "") not in vel_path_ids:
                    errs.append(f"{ctx}: unknown velocity path {props.get('name')!r}")
            elif pkind == "waypoint":
                if not props.get("name"):
                    errs.append(f"{ctx}: missing name")
                pts = [p for p in props.get("points", "").split(";") if p]
                if len(pts) < 2:
                    errs.append(f"{ctx}: path needs at least 2 points")
                for pt in pts:
                    if "," not in pt:
                        errs.append(f"{ctx}: invalid point {pt!r}")
                    else:
                        cx, cy = pt.split(",", 1)
                        parse_int(cx, f"{ctx}.point.x", errs, 0, cols - 1)
                        parse_int(cy, f"{ctx}.point.y", errs, 0, rows - 1)
            else:
                errs.append(f"{ctx}: invalid path kind {pkind!r}")
        elif otype == "event":
            parse_int(props.get("col", ""), f"{ctx}.col", errs, 0, cols - 1)
            parse_int(props.get("row", ""), f"{ctx}.row", errs, 0, rows - 1)
            kind = props.get("kind", "")
            val = props.get("value", "")
            if kind not in VALID_EVENTS:
                errs.append(f"{ctx}: unknown event kind {kind!r}")
            elif kind in ("boss", "mid_boss") and val not in boss_ids:
                errs.append(f"{ctx}: unknown boss {val!r}")
            elif kind == "scroll":
                parse_int(val, f"{ctx}.value", errs, 1, 4)
                r_str = props.get("row", "")
                if re.fullmatch(r"-?\d+", r_str):
                    rv = int(r_str)
                    if rv in scroll_rows:
                        errs.append(f"{ctx}: overlapping scroll override at row {rv}")
                    scroll_rows.add(rv)
            elif kind == "beat":
                parse_int(val, f"{ctx}.value", errs, 1)
            elif kind == "struct":
                if val not in VALID_STRUCTS:
                    errs.append(f"{ctx}: invalid struct kind {val!r}")
            elif kind == "flak":
                fparts = val.split(",")
                if len(fparts) != 3:
                    errs.append(f"{ctx}: flak value must be row0,row1,burst_delay, got {val!r}")
                else:
                    r0 = parse_int(fparts[0], f"{ctx}.row0", errs, 0, rows - 1)
                    r1 = parse_int(fparts[1], f"{ctx}.row1", errs, 0, rows - 1)
                    parse_int(fparts[2], f"{ctx}.burst_delay", errs, 1)
                    if r0 is not None and r1 is not None and r0 >= r1:
                        errs.append(f"{ctx}: flak row0 {r0} >= row1 {r1}")
            elif kind == "wait_clear":
                if val not in ("all", "enemies"):
                    errs.append(f"{ctx}: wait_clear value must be 'all' or 'enemies', got {val!r}")
            elif not val:
                errs.append(f"{ctx}: missing value")
        elif otype == "zone":
            c1 = parse_int(props.get("col1", ""), f"{ctx}.col1", errs, 0, cols - 1)
            r1 = parse_int(props.get("row1", ""), f"{ctx}.row1", errs, 0, rows - 1)
            c2 = parse_int(props.get("col2", ""), f"{ctx}.col2", errs, 0, cols - 1)
            r2 = parse_int(props.get("row2", ""), f"{ctx}.row2", errs, 0, rows - 1)
            if c1 is not None and c2 is not None and c1 > c2:
                errs.append(f"{ctx}: col1 {c1} > col2 {c2}")
            if r1 is not None and r2 is not None and r1 > r2:
                errs.append(f"{ctx}: row1 {r1} > row2 {r2}")
            kind = props.get("kind", "")
            if kind not in VALID_ZONES:
                errs.append(f"{ctx}: invalid zone kind {kind!r}")
        else:
            errs.append(f"{ctx}: unknown object type {otype!r}")

    return errs


def scroll_v_of(alt: int) -> int:
    return 1 if alt >= 650 else (2 if alt >= 350 else 3)


def alt_at_dist(profile: list[tuple[int, int]], d: int) -> int:
    """Runtime-equivalent alt_at(dist) using C integer division (trunc to zero)."""
    def cdiv(a: int, b: int) -> int:
        q = abs(a) // abs(b)
        return q if (a >= 0) == (b >= 0) else -q
    if d <= profile[0][0]:
        return profile[0][1]
    for i in range(1, len(profile)):
        if d <= profile[i][0]:
            d0, a0 = profile[i - 1]
            d1, a1 = profile[i]
            return a0 + cdiv((a1 - a0) * (d - d0), d1 - d0)
    return profile[-1][1]


def simulate_scroll(rows: int, tile_size: int, dist_of_row: list[int],
                    profile: list[tuple[int, int]],
                    scroll_overrides: dict[int, int] | None = None) -> list[float]:
    """Simulate the runtime flight loop (dist += 2, alt_at(dist), scroll_v)
    and return signed row drift at each row's dist_of_row trigger.

    Runtime order: a frame increments dist first, computes alt/scroll speed at
    that new dist, then advances scroll (see flyover.c flight()).  A scroll
    override is selected from the current scroll row, matching
    compute_dist_of_rows().
    """
    overrides = sorted((scroll_overrides or {}).items())
    ov_idx = 0
    cur_ov = None
    drift = [0.0] * rows
    by_dist: dict[int, list[int]] = {}
    for r, d in enumerate(dist_of_row):
        by_dist.setdefault(d, []).append(r)
    if 0 in by_dist:
        for r in by_dist[0]:
            drift[r] = -float(r)
    last_d = max(dist_of_row) if dist_of_row else 0
    s = 0
    for d in range(2, last_d + 1, 2):
        cur_row = s // tile_size
        while ov_idx < len(overrides) and overrides[ov_idx][0] <= cur_row:
            cur_ov = overrides[ov_idx][1]
            ov_idx += 1
        step = cur_ov if cur_ov is not None else scroll_v_of(alt_at_dist(profile, d))
        s += step
        if d in by_dist:
            for r in by_dist[d]:
                drift[r] = s / float(tile_size) - r
    return drift


def compute_dist_of_rows(rows: int, tile_size: int, keyframes: list[tuple[int, int]],
                         scroll_overrides: dict[int, int]) -> tuple[list[int], list[tuple[int, int]]]:
    """Compute row-space dist_of_row(0..rows-1) and emit a densified dist-keyed profile.

    The row-space integral uses the row-keyed altitude profile.  The emitted
    dist-keyed profile samples that curve at every row boundary (so runtime
    linear interpolation stays close to the ground-scroll integral) and adds
    exact keyframes at the 650 and 350 scroll/gate thresholds.
    """
    if not keyframes:
        keyframes = [(0, 500)]
    # alt(r) from row-keyed profile; r is expressed in rows.
    def alt_row_px(r_px: float) -> int:
        r = r_px / tile_size
        if r <= keyframes[0][0]:
            return keyframes[0][1]
        for i in range(1, len(keyframes)):
            r0, a0 = keyframes[i - 1]
            r1, a1 = keyframes[i]
            if r <= r1:
                if r1 == r0:
                    return a1
                return int(round(a0 + (a1 - a0) * (r - r0) / (r1 - r0)))
        return keyframes[-1][1]

    sorted_ov = sorted(scroll_overrides.items())
    ov_idx = 0
    cur_ov = None

    s = 0
    d = 0
    dist_of_row = [0] * rows
    ri = 0
    while ri < rows:
        while ri < rows and s >= ri * tile_size:
            dist_of_row[ri] = d
            ri += 1
        if ri >= rows:
            break
        cur_row = s // tile_size
        while ov_idx < len(sorted_ov) and sorted_ov[ov_idx][0] <= cur_row:
            cur_ov = sorted_ov[ov_idx][1]
            ov_idx += 1
        step = cur_ov if cur_ov is not None else scroll_v_of(alt_row_px(s))
        s += step
        d += 2

    # Sample at every row boundary, then insert threshold crossings.
    pts: list[tuple[int, int]] = []
    for r in range(rows):
        pt = (dist_of_row[r], alt_row_px(r * tile_size))
        if not pts or pt[0] > pts[-1][0]:
            if not pts or pt[1] != pts[-1][1]:
                pts.append(pt)
    if not pts:
        pts = [(0, keyframes[0][1])]
    # Always keep a row-0 point at dist 0.
    if pts[0][0] != 0:
        pts.insert(0, (0, alt_row_px(0)))

    dist_prof: list[tuple[int, int]] = [pts[0]]
    for i in range(1, len(pts)):
        d1, a1 = pts[i]
        d0, a0 = pts[i - 1]
        extras = []
        for thr in (650, 350):
            if (a0 > thr > a1) or (a0 < thr < a1):
                # Integer interpolation along the segment; clamp inside (d0,d1).
                dt = d0 + ((thr - a0) * (d1 - d0)) // (a1 - a0)
                if dt <= d0:
                    dt = d0 + 1
                elif dt >= d1:
                    dt = d1 - 1
                extras.append((dt, thr))
        extras.sort(key=lambda t: t[0])
        for dt, thr in extras:
            if dt > dist_prof[-1][0]:
                dist_prof.append((dt, thr))
        if d1 > dist_prof[-1][0]:
            dist_prof.append((d1, a1))
    return dist_of_row, dist_prof


def run_self_test() -> int:
    libs, lib_errs = load_libraries()
    if lib_errs:
        print("SELF-TEST FAIL (libraries):", lib_errs, file=sys.stderr)
        return 1
    example = (DATA_DIR / "stage_example.lvl").read_text(encoding="utf-8")
    ex_errs = validate_lvl_text(example, libs)
    if ex_errs:
        print("SELF-TEST FAIL (example):", ex_errs, file=sys.stderr)
        return 1

    # Flat [profile] must stay valid
    flat_lvl = example.replace(
        "keyframe row=0 alt=400\nkeyframe row=4 alt=320\nkeyframe row=7 alt=180",
        "keyframe row=0 alt=500\nkeyframe row=7 alt=500",
    )
    if validate_lvl_text(flat_lvl, libs):
        print("SELF-TEST FAIL: flat profile unexpectedly failed", file=sys.stderr)
        return 1

    # Injected error cases: each must produce at least one validation error.
    cases = {
        "bad_cols": example.replace("cols = 30", "cols = 16"),
        "unknown_legend": example.replace("GR GR GR", "ZZ GR GR", 1),
        "bad_wave_enemy": example.replace("enemy=weaver", "enemy=nonexistent"),
        "bad_wave_path": example.replace("path=sweep_r", "path=missing_path"),
        "bad_zone_bounds": example.replace("col1=10 row1=3 col2=19 row2=7", "col1=25 row1=3 col2=10 row2=7"),
        "bad_boss_event": example.replace("value=boss_std", "value=unknown_boss"),
        # E0b new rule negative tests:
        "bad_ramp": example.replace("boss_per_wave:4", "bad_key:1"),
        "bad_profile_row0": example.replace("keyframe row=0 alt=400", "keyframe row=1 alt=400"),
        "bad_profile_order": example.replace("keyframe row=4 alt=320", "keyframe row=2 alt=320").replace("keyframe row=7 alt=180", "keyframe row=1 alt=180"),
        "bad_profile_alt": example.replace("keyframe row=0 alt=400", "keyframe row=0 alt=1200"),
        "bad_region_bounds": example.replace("row_start=4 row_end=7", "row_start=6 row_end=2"),
        "bad_struct_kind": example.replace("kind=struct value=bridge", "kind=struct value=space_station"),
        "bad_flak_range": example.replace("kind=flak value=2,6,30", "kind=flak value=6,2,30"),
        "bad_flak_row_oob": example.replace("kind=flak value=2,6,30", "kind=flak value=2,99,30"),
        "bad_scroll_overlap": example + "\nevent col=0 row=1 kind=scroll value=3\nevent col=2 row=1 kind=scroll value=2\n",
        "bad_wait_clear": example.replace("kind=wait_clear value=all", "kind=wait_clear value=forever"),
        "bad_wave_sub_x": example.replace("sub_x=8", "sub_x=99"),
        "bad_wave_unknown_param": example.replace("pairs=2", "pairs=2 bogus_param=5"),
        "bad_wave_param_range": example.replace("pairs=2", "pairs=99"),
        "bad_velocity_path": example.replace("path=sweep_r", "path=velocity:warp_loop"),
    }
    for name, bad_txt in cases.items():
        errs = validate_lvl_text(bad_txt, libs)
        if not errs:
            print(f"SELF-TEST FAIL: injected case {name!r} unexpectedly passed", file=sys.stderr)
            return 1

    # Schema negative tests
    bad_enemy = {"version": 1, "enemies": [{"id": "x", "domain": "space"}]}
    e_schema = json.loads((SCHEMA_DIR / "enemies.schema.json").read_text(encoding="utf-8"))
    if not validate_against_schema(bad_enemy, e_schema, "enemies"):
        print("SELF-TEST FAIL: bad enemies schema test unexpectedly passed", file=sys.stderr)
        return 1

    bad_path = {"version": 1, "paths": [{"id": "p", "kind": "bezier", "segments": []}]}
    p_schema = json.loads((SCHEMA_DIR / "paths.schema.json").read_text(encoding="utf-8"))
    if not validate_against_schema(bad_path, p_schema, "paths"):
        print("SELF-TEST FAIL: bad paths schema test unexpectedly passed", file=sys.stderr)
        return 1

    # E0b/W0 Step 0: test dist_of_row + dist-keyed profile (650/350 thresholds)
    # and verify runtime simulation (alt_at(dist), scroll_v) lands within 1 row.
    cases_prof = [
        ("stairs", [(0, 1000), (20, 650), (45, 350), (70, 100)], True),
        ("linear", [(0, 1000), (89, 0)], True),
        ("rising", [(0, 100), (50, 800)], True),
        ("flat", [(0, 500), (89, 500)], False),
        ("steep", [(0, 0), (1, 1000), (89, 1000)], True),
    ]
    for name, kfs, crosses in cases_prof:
        dist_rows, dprof = compute_dist_of_rows(90, 32, kfs, {})
        if crosses and (not any(a == 650 for _, a in dprof) or
                        not any(a == 350 for _, a in dprof)):
            print(f"SELF-TEST FAIL: {name} dist profile missing 650/350 keyframes",
                  file=sys.stderr)
            return 1
        drift = simulate_scroll(90, 32, dist_rows, dprof)
        if any(abs(x) > 1.0 for x in drift):
            worst = max(abs(x) for x in drift)
            print(f"SELF-TEST FAIL: {name} runtime profile drifted {worst:.2f} rows",
                  file=sys.stderr)
            return 1

    # Scroll override: integrated into dist_of_row and runtime simulation.
    base_rows, base_prof = compute_dist_of_rows(30, 32, [(0, 800)], {})
    ov_rows, ov_prof = compute_dist_of_rows(30, 32, [(0, 800)], {10: 3})
    if base_rows[5] != ov_rows[5]:
        print("SELF-TEST FAIL: scroll override changed rows before its row",
              file=sys.stderr)
        return 1
    if ov_rows[20] >= base_rows[20]:
        print("SELF-TEST FAIL: scroll override did not reduce dist_of_row",
              file=sys.stderr)
        return 1
    drift_ov = simulate_scroll(30, 32, ov_rows, ov_prof, {10: 3})
    if any(abs(x) > 1.0 for x in drift_ov):
        print("SELF-TEST FAIL: scroll override runtime simulation drifted",
              file=sys.stderr)
        return 1

    print(f"validate_level self-test: PASS (example + flat profile + {len(cases)} injected .lvl errors + 2 schema checks)")
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description="Validate FLYOVER .lvl stages and data/*.yaml libraries.")
    p.add_argument("lvl", nargs="?", help="Path to .lvl stage file")
    p.add_argument("--self-test", action="store_true", help="Run pass + injected-error tests")
    args = p.parse_args()

    if args.self_test:
        return run_self_test()

    libs, errs = load_libraries()
    if args.lvl:
        errs.extend(validate_lvl_text(Path(args.lvl).read_text(encoding="utf-8"), libs))
    if errs:
        for e in errs:
            print(f"ERROR: {e}", file=sys.stderr)
        return 1
    print(f"validate_level: OK ({args.lvl or 'libraries only'})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
