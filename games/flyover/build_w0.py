#!/usr/bin/env python3
"""One-command W0 build: map + timeline -> generated header -> W0 ROM.

Usage (from the repository root or anywhere):

    python3 games/flyover/build_w0.py

Runs tmx2c.py on w0_stage.tmj + w0_timeline.json, then asks arcade1 to
build flyover_w0.c.  Edit the map in Tiled or w0_timeline.json and run
this again to fly the changed result.
"""
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
CLI = ROOT / "build" / "arcade1"


def run(cmd):
    print("+", " ".join(str(c) for c in cmd))
    subprocess.run(cmd, check=True)


def main():
    run([sys.executable, str(HERE / "tmx2c.py"),
         str(HERE / "w0_stage.tmj"), str(HERE / "w0_timeline.json"),
         str(HERE / "w0_stage.h")])
    if not CLI.exists():
        print("error: %s is missing; build the arcade1 CLI first" % CLI,
              file=sys.stderr)
        return 1
    run([str(CLI), "build", str(HERE / "flyover_w0.c"),
         str(HERE / "flyover_w0.arc1")])
    return 0


if __name__ == "__main__":
    sys.exit(main())
