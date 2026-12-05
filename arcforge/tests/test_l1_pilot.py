#!/usr/bin/env python3
"""L1 humanoid front pilot gates: C validation, combinations, and contact sheets."""

import argparse
import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import arcforge_ref as A

BIN = ROOT / "build" / "arcforge"
GOLDEN = ROOT / "tests" / "golden_lib"
OUT = ROOT / "out" / "library"
SEED = 4107
SIZES = (24, 36, 48)
PROPORTIONS = (
    ("chibi", 24, "steel"),
    ("heroic", 36, "blue"),
    ("stocky", 48, "gold"),
)

PARTS = (
    ("helmet_closed", "head_gear"),
    ("helmet_open", "head_gear"),
    ("hair_short", "head_gear"),
    ("hat_wizard", "head_gear"),
    ("shoulder_armor_light", "shoulder_gear"),
    ("shoulder_armor_heavy", "shoulder_gear"),
    ("backpack_small", "back_gear"),
    ("boots_heavy", "feet_gear"),
    ("boots_light", "feet_gear"),
    ("cape_short", "back_gear"),
    ("cape_torn", "back_gear"),
    ("shield_round", "shield_off"),
    ("sword_plain", "weapon_main"),
    ("axe_simple", "weapon_main"),
    ("energy_sword", "weapon_main"),
)


class Lcg:
    def __init__(self, seed):
        self.state = seed & 0xffffffff

    def next(self):
        self.state = (1664525 * self.state + 1013904223) & 0xffffffff
        return self.state

    def index(self, n):
        return self.next() % n


def make_asset(part=None, proportion="heroic", body_height=36, armor="steel", style="arcade_16"):
    doc = {
        "arcforge": "2.1",
        "asset": {
            "id": "l1." + (part or "body") + "." + proportion,
            "type": "character",
            "version": "1.0.0",
        },
        "target": {"profile": "arcade1-draft", "canvas": [56, 56]},
        "style_pack": style,
        "archetype": {
            "name": "humanoid_front_pilot",
            "params": {"armor_ramp": armor, "skin_ramp": "skin"},
            "size": {"body_height": body_height},
        },
        "features": [] if part is None else [part],
        "animations": {
            "idle": {"template": "idle_breathe"},
            "walk": {"template": "walk_cycle"},
            "attack": {"template": "attack_slash"},
        },
        "tests": [
            {"assert": "dimensions", "expected": [56, 56]},
            {"assert": "palette_size", "max": 24},
            {"assert": "bbox_margin", "min": 0},
            {"assert": "anchor_inside_canvas", "anchor": "headgear"},
            {"assert": "anchor_inside_canvas", "anchor": "hand_l"},
            {"assert": "anchor_inside_canvas", "anchor": "hand_r"},
            {"assert": "root_stable", "max": 1},
            {"assert": "frame_count", "max": 16},
        ],
    }
    return doc


def c_test(doc):
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / ("l1_" + doc["asset"]["id"].replace(".", "_") + ".json")
    path.write_text(json.dumps(doc, indent=2) + "\n")
    p = subprocess.run(
        [str(BIN), "test", str(path)],
        cwd=ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        report = json.loads(p.stdout)
    except Exception:
        report = {"status": "FAIL", "diagnostics": []}
    errors = [d for d in report.get("diagnostics", []) if d.get("severity") == "error"]
    if p.returncode != 0 or report.get("status") != "PASS" or errors:
        return False, report
    return True, report


def parts_sheet():
    """The 3x15 grid, its 1x twin, and one sheet per proportion preset.

    REVIEW-1 item 3: the review package needs a sheet per proportion
    (the plain body + that preset's 15 parts) and every sheet at both
    1x (game scale) and 4x (pixel inspection). Cells are compiled once
    and reused across all six writes. Also returns per-block wall time
    (the card's cheap instrumentation; printed by main, never written
    to a committed file).
    """
    OUT.mkdir(parents=True, exist_ok=True)
    reg = A.load_registry()
    cells = {}
    failures = []
    nrows = len(PROPORTIONS)
    ncols = len(PARTS)
    block_t = {part: 0.0 for part, _ in PARTS}
    for row, (prop, body_height, armor) in enumerate(PROPORTIONS):
        for col, (part, _) in enumerate(PARTS):
            t0 = time.perf_counter()
            doc = make_asset(part, prop, body_height, armor)
            diags, ir = A.compile_asset(doc, reg, A.ROOT)
            if ir is None:
                failures.append((prop, part, sorted(d["code"] for d in diags if d["severity"] == "error")))
                continue
            renders = A.render_all(ir)
            _, test_diags = A.run_tests(ir, renders)
            errors = [d["code"] for d in test_diags if d["severity"] == "error"]
            if errors:
                failures.append((prop, part, errors))
                continue
            base = renders["base"][0]
            cells[(row, col)] = (ir["W"], ir["H"], base["rgba"])
            block_t[part] += time.perf_counter() - t0
    if failures:
        return False, failures, block_t
    A.write_contact_sheet(OUT / "l1_parts_3x15.png", cells, nrows, ncols)
    A.write_contact_sheet(OUT / "l1_parts_3x15_1x.png", cells, nrows,
                          ncols, scale=1)
    # one sheet per proportion preset: the plain body first, then the
    # 15 parts on that preset, in a 4x4 grid
    for row, (prop, body_height, armor) in enumerate(PROPORTIONS):
        body = make_asset(None, prop, body_height, armor)
        bdiags, bir = A.compile_asset(body, reg, A.ROOT)
        if bir is None:
            failures.append((prop, "body", sorted(d["code"] for d in bdiags if d["severity"] == "error")))
            continue
        brenders = A.render_all(bir)
        grid = {(0, 0): (bir["W"], bir["H"], brenders["base"][0]["rgba"])}
        for i in range(ncols):
            grid[((i + 1) // 4, (i + 1) % 4)] = cells[(row, i)]
        A.write_contact_sheet(OUT / ("l1_prop_" + prop + ".png"), grid, 4, 4)
        A.write_contact_sheet(OUT / ("l1_prop_" + prop + "_1x.png"), grid,
                              4, 4, scale=1)
    return not failures, failures, block_t


def combinations_sheet():
    """The 36 seed-4107 combinations at 4x and 1x, with per-block timing.

    REVIEW-1 item 3: the review package needs the combination sheet at
    game scale too; wall time per block is the card's cheap
    instrumentation (printed by main, never written to a committed file).
    """
    OUT.mkdir(parents=True, exist_ok=True)
    reg = A.load_registry()
    rng = Lcg(SEED)
    failures = []
    cells = {}
    kept = []
    block_t = {}
    for i in range(36):
        t0 = time.perf_counter()
        prop, body_height, armor = PROPORTIONS[rng.index(len(PROPORTIONS))]
        pool = list(PARTS)
        for j in range(len(pool) - 1, 0, -1):
            k = rng.index(j + 1)
            pool[j], pool[k] = pool[k], pool[j]
        chosen = []
        used_slots = set()
        for part, slot in pool:
            if slot in used_slots:
                continue
            chosen.append(part)
            used_slots.add(slot)
            if len(chosen) >= 2 + rng.index(3):
                break
        doc = make_asset(None, prop, body_height, armor)
        doc["asset"]["id"] = "l1.combination.%03d" % i
        doc["features"] = chosen
        diags, ir = A.compile_asset(doc, reg, A.ROOT)
        if ir is None:
            block_t[i] = time.perf_counter() - t0
            failures.append((i, chosen, sorted(d["code"] for d in diags if d["severity"] == "error")))
            continue
        renders = A.render_all(ir)
        _, test_diags = A.run_tests(ir, renders)
        errors = [d["code"] for d in test_diags if d["severity"] == "error"]
        if errors:
            block_t[i] = time.perf_counter() - t0
            failures.append((i, chosen, errors))
            continue
        base = renders["base"][0]
        kept.append((i, chosen, ir, base))
        block_t[i] = time.perf_counter() - t0
    cols = 6
    for k, (_, _, ir, base) in enumerate(kept):
        cells[(k // cols, k % cols)] = (ir["W"], ir["H"], base["rgba"])
    if kept:
        rows = (len(kept) + cols - 1) // cols
        A.write_contact_sheet(OUT / "l1_combinations_seed4107.png", cells, rows, cols)
        A.write_contact_sheet(OUT / "l1_combinations_seed4107_1x.png", cells,
                              rows, cols, scale=1)
    return not failures, failures, block_t


def golden_check():
    failures = []
    reg = A.load_registry()
    for prop in ("chibi", "heroic", "stocky"):
        example = ROOT / "examples" / ("library_humanoid_" + prop + ".json")
        docs, xdiags, base = A.load_asset_docs(example)
        if xdiags or not docs:
            failures.append(("library.humanoid." + prop, "load", sorted(d["code"] for d in xdiags)))
            continue
        aid, doc, pfx = docs[0]
        diags, ir = A.compile_asset(doc, reg, base)
        if ir is None:
            failures.append((aid, "compile", sorted(d["code"] for d in diags if d["severity"] == "error")))
            continue
        actual = A.frame_hashes(A.render_all(ir))
        gp = GOLDEN / (aid + ".json")
        if not gp.exists():
            failures.append((aid, "missing golden", str(gp)))
            continue
        want = json.loads(gp.read_text())
        if want.get("asset") != aid or want.get("frames") != actual:
            failures.append((aid, "frame mismatch", ""))
    return not failures, failures


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--slow", action="store_true")
    args = parser.parse_args()

    failures = []
    timings = []
    if not args.slow:
        t0 = time.perf_counter()
        for prop, body_height, armor in PROPORTIONS:
            style = "platformer_24" if prop == "stocky" else "arcade_16"
            doc = make_asset(None, prop, body_height, armor, style)
            doc["asset"]["id"] = "library.humanoid." + prop
            ok, report = c_test(doc)
            if not ok:
                failures.append((doc["asset"]["id"], "C test", report))
        timings.append(("c_test_proportions", time.perf_counter() - t0))
        t0 = time.perf_counter()
        ok, part_failures, part_t = parts_sheet()
        timings.append(("parts_sheet", time.perf_counter() - t0))
        if not ok:
            failures.append(("parts_sheet", "C/Python compile", part_failures))
        t0 = time.perf_counter()
        ok, combo_failures, combo_t = combinations_sheet()
        timings.append(("combinations_sheet", time.perf_counter() - t0))
        if not ok:
            failures.append(("combinations", "seed 4107", combo_failures))
        t0 = time.perf_counter()
        ok, golden_failures = golden_check()
        timings.append(("golden_check", time.perf_counter() - t0))
        if not ok:
            failures.append(("golden_lib", "hash mismatch", golden_failures))
        # REVIEW-1 item 3: cheap per-block wall time, printed only.
        # Machine-observable now (rounds/first-try are not: no hooks).
        for name, t in timings:
            print("timing %s %.3fs" % (name, t))
        if part_t:
            slowest = max(part_t, key=part_t.get)
            print("timing per_part_block avg %.3fs max %.3fs (%s)"
                  % (sum(part_t.values()) / len(part_t),
                     part_t[slowest], slowest))
        if combo_t:
            slowest = max(combo_t, key=combo_t.get)
            print("timing per_combo_block avg %.3fs max %.3fs (combo %03d)"
                  % (sum(combo_t.values()) / len(combo_t),
                     combo_t[slowest], slowest))
    else:
        for body_height in (16, 25, 37):
            for part, _ in PARTS:
                doc = make_asset(part, "slow", body_height, "steel")
                ok, report = c_test(doc)
                if not ok:
                    failures.append(("slow", part, body_height, report))

    if failures:
        print("FAIL L1 pilot")
        for failure in failures:
            print(json.dumps(failure, sort_keys=True, separators=(",", ":"))[:2000])
        return 1
    print("PASS L1 pilot")
    print("seed 4107")
    print("parts 15")
    print("proportions 3")
    print("combinations 36")
    sheets = ["out/library/l1_parts_3x15.png",
              "out/library/l1_parts_3x15_1x.png"]
    for prop, _, _ in PROPORTIONS:
        sheets.append("out/library/l1_prop_%s.png" % prop)
        sheets.append("out/library/l1_prop_%s_1x.png" % prop)
    sheets.append("out/library/l1_combinations_seed4107.png")
    sheets.append("out/library/l1_combinations_seed4107_1x.png")
    print("contact sheets " + " ".join(sheets))
    return 0


if __name__ == "__main__":
    sys.exit(main())
