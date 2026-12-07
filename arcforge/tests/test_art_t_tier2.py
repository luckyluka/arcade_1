#!/usr/bin/env python3
"""CARD ART-T task 2: Tier 2 acceptance -- fighter_top's golden hashes.

The card wires ONE example into the fast gate (ship.fighter_red) and the
other three into `make check-slow`, the same split L1 uses for its
library goldens.  The four goldens are NEW files under tests/golden_lib/
(never tests/golden/), written by hand: golden_lib has no --update path.

ship.enemy (the ART-T Tier 2 route-B trace of library_src/ship/enemy.png,
archetype enemy_top) joins the same table and runs in `make check-slow`
with its own hand-written golden; it has no idle animation, so its golden
carries the single `base/0` frame.

What is checked per asset: the asset loads and compiles, its id matches
the golden, and every frame hash (base + the 4 idle frames, or just
`base/0` for an asset with no animations) equals the recorded one.
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import arcforge_ref as A          # noqa: E402

GOLDEN = ROOT / "tests" / "golden_lib"
ASSETS = ROOT / "library_src" / "ship"

SOURCES = {
    "ship.fighter_red": "example_ship.json",
    "ship.fighter_blue": "example_ship_blue.json",
    "ship.fighter_gold": "example_ship_gold.json",
    "ship.fighter_steel": "example_ship_steel.json",
    "ship.enemy": "example_ship_enemy.json",
}
FAST = ("ship.fighter_red",)
SLOW = ("ship.fighter_blue", "ship.fighter_gold", "ship.fighter_steel",
        "ship.enemy")

fails = 0


def check(name, ok, detail=""):
    global fails
    print(("PASS  " if ok else "FAIL  ") + name + (("  " + detail) if detail else ""))
    fails += 0 if ok else 1


def golden_check(aid):
    """None on success, otherwise a (stage, detail) pair."""
    src = ASSETS / SOURCES[aid]
    docs, xdiags, base = A.load_asset_docs(src)
    if xdiags or not docs:
        return "load", sorted(d["code"] for d in xdiags)
    got, doc, pfx = docs[0]
    if got != aid:
        return "id mismatch", got
    diags, ir = A.compile_asset(doc, reg, base)
    if ir is None:
        return "compile", sorted(d["code"] for d in diags if d["severity"] == "error")
    actual = A.frame_hashes(A.render_all(ir))
    gp = GOLDEN / (aid + ".json")
    if not gp.exists():
        return "missing golden", str(gp)
    want = json.loads(gp.read_text())
    if want.get("asset") != aid:
        return "golden asset mismatch", str(want.get("asset"))
    recorded = want.get("frames") or {}
    bad = sorted(k for k in set(recorded) | set(actual)
                 if recorded.get(k) != actual.get(k))
    if bad:
        return "frame mismatch", "%d of %d: %s" % (len(bad), len(actual), ",".join(bad))
    return None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--slow", action="store_true")
    args = parser.parse_args()
    ids = SLOW if args.slow else FAST

    global reg
    reg = A.load_registry()
    for aid in ids:
        problem = golden_check(aid)
        if problem is None:
            check("golden %s" % aid, True, "%d frames" % len(
                json.loads((GOLDEN / (aid + ".json")).read_text())["frames"]))
        else:
            check("golden %s" % aid, False, "%s %s" % problem)

    if fails:
        print("FAIL ART-T tier2 goldens (%s)" % ("slow" if args.slow else "fast"))
        return 1
    print("PASS ART-T tier2 goldens (%s)" % ("slow" if args.slow else "fast"))
    print("checked " + " ".join(ids))
    return 0


if __name__ == "__main__":
    sys.exit(main())
