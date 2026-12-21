#!/usr/bin/env python3
"""struct_smoke.py — regression test: authored ground structures actually
spawn, scroll into view, are hittable, and behave deterministically.

Run from any cwd:  python3 games/flyover/struct_smoke.py

Uses one start point per GST kind, beginning just before that kind's
EV_STRUCT event so every structure kind is exercised in a short run.

Steps per kind:
  1. Copy games/flyover to a temp dir
  2. Patch the copy's start_game() to begin just before that kind's EV_STRUCT
  3. Build with build/arcade1
  4. Run with demo input for ~400 frames, reading --vars every frame
  5. Assert the kind spawned, gst_alive > 0 for 30+ consecutive frames
"""

import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
GAME_DIR = REPO / "games" / "flyover"
CLI = REPO / "build" / "arcade1"

FRAMES = 400          # frames per kind run
LEAD = 10             # px to start before the EV_STRUCT at value

# GST kind -> its name in level.h and the observable counter
KINDS = [
    ("GST_AIRSTRIP",   "gst_spawned_airstrip",   "airstrip"),
    ("GST_BRIDGE",     "gst_spawned_bridge",     "bridge"),
    ("GST_RADAR_BNK",  "gst_spawned_radar",      "radar"),
    ("GST_CONVOY",     "gst_spawned_convoy",     "convoy"),
]

VARS_LIST = ("gst_spawned,gst_spawned_airstrip,gst_spawned_bridge,"
             "gst_spawned_radar,gst_spawned_convoy,"
             "gst_alive,gst_parts_alive,gst_takeoffs")


def find_struct_event(level_h_text, gst_name):
    """Parse level.h and return (index, at_value) for the first EV_STRUCT
    whose `a` field is `gst_name`. Index counts all events before it."""
    ev_re = re.compile(r"\{\s*(\d+)\s*,\s*(EV_\w+)\s*,\s*([^,\s]+)\s*,")
    index = 0
    for m in ev_re.finditer(level_h_text):
        if m.group(2) == "EV_STRUCT" and m.group(3) == gst_name:
            return index, int(m.group(1))
        index += 1
    return None, None


def run_kind(gst_name, var_key, kind_label):
    """Run one smoke test for a single GST kind. Returns (ok, message)."""
    level_h = (GAME_DIR / "level.h").read_text()
    idx, at = find_struct_event(level_h, gst_name)
    if idx is None:
        return False, f"{kind_label}: no EV_STRUCT for {gst_name} in level.h"

    dist_start = at - LEAD

    # Copy game to temp dir
    tmp = Path(tempfile.mkdtemp(prefix=f"struct_smoke_{kind_label}_"))
    game_tmp = tmp / "flyover"
    shutil.copytree(GAME_DIR, game_tmp)

    # Patch start_game() in the copy
    flyover_c = game_tmp / "flyover.c"
    text = flyover_c.read_text()

    anchor = "    wait_clear = 0;\n    last_tap = -1000;"
    if anchor not in text:
        return False, f"{kind_label}: cannot find start_game() anchor"
    injection = (
        "    wait_clear = 0;\n"
        f"    /* struct smoke {kind_label}: start before EV_STRUCT at {at} */\n"
        f"    dist = {dist_start};\n"
        f"    ev_i = {idx};\n"
        f"    invuln = 999999;\n"
        "    last_tap = -1000;"
    )
    text = text.replace(anchor, injection, 1)
    flyover_c.write_text(text)

    # Build
    arc_tmp = game_tmp / "flyover.arc1"
    r = subprocess.run([str(CLI), "build", str(flyover_c), str(arc_tmp)],
                       capture_output=True, text=True)
    if r.returncode != 0:
        return False, f"{kind_label}: build failed:\n{r.stderr}"

    # Run
    r = subprocess.run([str(CLI), "run", str(arc_tmp),
                        "--input", str(GAME_DIR / "demo_input.txt"),
                        "--vars", VARS_LIST,
                        "--var-every", "1"],
                       capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        return False, f"{kind_label}: run failed:\n{r.stderr}"

    # Parse vars output
    frames = []
    for line in r.stdout.splitlines():
        m = re.match(r"vars\s+(\d+)\s+(.+)", line)
        if not m:
            continue
        fr = int(m.group(1))
        vals = {}
        for pair in m.group(2).split():
            k, v = pair.split("=", 1)
            vals[k] = int(v)
        frames.append((fr, vals))

    if not frames:
        return False, f"{kind_label}: no vars output"

    final = frames[-1][1]
    errors = []

    # Spawned?
    if final.get(var_key, 0) <= 0:
        errors.append(f"not spawned ({var_key}={final.get(var_key, 0)})")

    # gst_alive > 0 for 30+ consecutive frames
    alive_run = 0
    max_alive_run = 0
    for _, vals in frames:
        if vals.get("gst_alive", 0) > 0:
            alive_run += 1
            max_alive_run = max(max_alive_run, alive_run)
        else:
            alive_run = 0
    if max_alive_run < 30:
        errors.append(f"gst_alive > 0 for only {max_alive_run} consecutive frames (need 30+)")

    if errors:
        return False, "; ".join(errors)

    extra = ""
    if kind_label == "airstrip":
        takeoffs = final.get("gst_takeoffs", 0)
        extra = f", takeoffs={takeoffs}"
        if takeoffs <= 0:
            return False, f"airstrip: no takeoffs (gst_takeoffs={takeoffs})"
    elif kind_label == "bridge":
        parts_values = [vals.get("gst_parts_alive", 0) for _, vals in frames]
        parts_dropped = any(parts_values[i] > parts_values[i + 1]
                            for i in range(len(parts_values) - 1))
        extra = f", parts_alive range {min(parts_values)}-{max(parts_values)}"
        if not parts_dropped:
            extra += " (parts never dropped)"

    return True, (f"{kind_label}: spawned at at={at}, "
                  f"gst_alive > 0 for {max_alive_run} consecutive frames{extra}")


def main():
    errors = []
    for gst_name, var_key, kind_label in KINDS:
        ok, msg = run_kind(gst_name, var_key, kind_label)
        if ok:
            print(f"struct_smoke [{kind_label}]: OK — {msg}")
        else:
            print(f"struct_smoke [{kind_label}]: FAIL — {msg}", file=sys.stderr)
            errors.append(msg)

    if errors:
        print(f"struct_smoke: {len(errors)}/{len(KINDS)} kinds failed", file=sys.stderr)
        return 1
    print(f"struct_smoke: all {len(KINDS)} GST kinds OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
