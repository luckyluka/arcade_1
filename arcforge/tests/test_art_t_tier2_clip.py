#!/usr/bin/env python3
"""CARD ART-T2-lite: every ``library_src/ship/example_ship*.json`` ship
must pass ``arcforge test``.

Regression for the failure this card fixes: idle frame 2 shifted the
flame by ``[0, 2]``, pushed the flame tip past the 66-row canvas and made
``test`` exit 1 with ``E_CLIPPED /animations/idle/2`` (observed 2) on all
four ``library_src/ship/example_ship*.json`` fighter_top ships.  The idle
template is now ``[{}, {flame [0,1]}, {}, {flame [0,1]}]``, so every ship
must exit 0 with status PASS -- from the shipped C CLI *and* from the
Python oracle (the differential pair arcforge AGENTS rule 8 requires),
with no clipping diagnostic on either side.

The fifth ship, ``example_ship_enemy.json`` (archetype enemy_top, the
ART-T Tier 2 route-B trace of enemy.png), binds no animation at all; it
is here so the no-clipping claim is held for every ship the glob finds,
not only the four with an idle template.

Runs in the fast gate: 10 subprocess spawns, about 2 s.
"""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

BIN = ROOT / "build" / "arcforge"
SHIPS = ("example_ship.json", "example_ship_blue.json",
         "example_ship_gold.json", "example_ship_steel.json",
         "example_ship_enemy.json")

fails = 0


def check(name, ok, detail=""):
    global fails
    print(("PASS  " if ok else "FAIL  ") + name + (("  " + detail) if detail else ""))
    fails += 0 if ok else 1


def test_report(cmd, src):
    """(rc, status, diagnostic codes) of one `test <asset>` run."""
    p = subprocess.run(cmd + ["test", str(ROOT / "library_src" / "ship" / src)],
                       capture_output=True, text=True)
    try:
        d = json.loads(p.stdout)
    except Exception:
        return p.returncode, "ERROR", ["E_UNPARSEABLE"]
    codes = [x.get("code") for x in d.get("diagnostics", [])]
    return p.returncode, d.get("status"), codes


def main():
    for src in SHIPS:
        if BIN.exists():
            rc, status, codes = test_report([str(BIN)], src)
            check("%s: C `test` PASS (rc 0, no clipping)" % src,
                  rc == 0 and status == "PASS"
                  and not any(c in ("E_CLIPPED", "W_CLIPPED") for c in codes),
                  "rc=%s status=%s codes=%s" % (rc, status, codes))
        else:
            print("SKIP  %s: C CLI (build/arcforge not built)" % src)

        rc, status, codes = test_report([sys.executable,
                                         str(ROOT / "tools" / "arcforge_ref.py")],
                                        src)
        check("%s: oracle `test` PASS (rc 0, no clipping)" % src,
              rc == 0 and status == "PASS"
              and not any(c in ("E_CLIPPED", "W_CLIPPED") for c in codes),
              "rc=%s status=%s codes=%s" % (rc, status, codes))

    if fails:
        print("FAIL ART-T2-lite ship clipping regression")
        return 1
    print("PASS ART-T2-lite ship clipping regression")
    print("checked " + " ".join(SHIPS))
    return 0


if __name__ == "__main__":
    sys.exit(main())
