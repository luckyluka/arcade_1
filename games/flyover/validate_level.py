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
VALID_EVENTS = {"scroll", "music", "mid_boss", "boss", "checkpoint", "stage_end", "banner"}
VALID_ZONES = {"no_spawn", "water", "set_piece"}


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
    for name in ("enemies", "recipes", "patterns", "bosses", "difficulty"):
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
        s_errs = validate_against_schema(obj, schema, name)
        errs.extend(s_errs)
        libs[name] = obj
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


def validate_lvl_text(text: str, libs: dict) -> list[str]:
    errs = []
    section = None
    cur_layer = None
    header = {}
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
            elif tag in ("header", "legend", "objects"):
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
            otype = parts[0]
            props = {}
            for tok in parts[1:]:
                if "=" not in tok:
                    errs.append(f"line {lineno}: malformed property {tok!r}")
                    continue
                k, v = tok.split("=", 1)
                props[k] = v
            objects.append((lineno, otype, props))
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
    recipe_ids = {r["id"] for r in libs.get("recipes", {}).get("recipes", [])}
    boss_ids = {b["id"] for b in libs.get("bosses", {}).get("bosses", [])}
    path_names = set()
    for lineno, otype, props in objects:
        if otype == "path" and "name" in props:
            if props["name"] in path_names:
                errs.append(f"line {lineno}: duplicate path name {props['name']!r}")
            path_names.add(props["name"])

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
            rec = props.get("recipe", "")
            en = props.get("enemy", "")
            if rec not in recipe_ids:
                errs.append(f"{ctx}: unknown recipe {rec!r}")
            if en not in enemy_ids:
                errs.append(f"{ctx}: unknown enemy {en!r}")
            parse_int(props.get("count", ""), f"{ctx}.count", errs, 1, 16)
            parse_int(props.get("interval", "0"), f"{ctx}.interval", errs, 0)
            pname = props.get("path", "none")
            if pname != "none" and pname not in path_names:
                errs.append(f"{ctx}: unknown path {pname!r}")
            drop = props.get("drop", "none")
            if drop not in VALID_DROPS:
                errs.append(f"{ctx}: invalid drop {drop!r}")
            dmin = parse_int(props.get("diff_min", "0"), f"{ctx}.diff_min", errs, 0, 3)
            dmax = parse_int(props.get("diff_max", "3"), f"{ctx}.diff_max", errs, 0, 3)
            if dmin is not None and dmax is not None and dmin > dmax:
                errs.append(f"{ctx}: diff_min {dmin} > diff_max {dmax}")
        elif otype == "path":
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

    # Injected error cases: each must produce at least one validation error.
    cases = {
        "bad_cols": example.replace("cols = 30", "cols = 16"),
        "unknown_legend": example.replace("GR GR GR", "ZZ GR GR", 1),
        "bad_wave_enemy": example.replace("enemy=weaver", "enemy=nonexistent"),
        "bad_wave_path": example.replace("path=sweep_r", "path=missing_path"),
        "bad_zone_bounds": example.replace("col1=10 row1=3 col2=19 row2=7", "col1=25 row1=3 col2=10 row2=7"),
        "bad_boss_event": example.replace("value=boss_std", "value=unknown_boss"),
    }
    for name, bad_txt in cases.items():
        errs = validate_lvl_text(bad_txt, libs)
        if not errs:
            print(f"SELF-TEST FAIL: injected case {name!r} unexpectedly passed", file=sys.stderr)
            return 1

    # Schema negative test
    bad_enemy = {"version": 1, "enemies": [{"id": "x", "domain": "space"}]}
    schema = json.loads((SCHEMA_DIR / "enemies.schema.json").read_text(encoding="utf-8"))
    if not validate_against_schema(bad_enemy, schema, "enemies"):
        print("SELF-TEST FAIL: bad YAML schema test unexpectedly passed", file=sys.stderr)
        return 1

    print(f"validate_level self-test: PASS (example + {len(cases)} injected .lvl errors + schema check)")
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
