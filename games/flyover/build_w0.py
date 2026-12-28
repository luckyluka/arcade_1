#!/usr/bin/env python3
"""One-command W0 build: .lvl stage -> generated header -> W0 ROM.

Usage (from the repository root or anywhere):

    python3 games/flyover/build_w0.py

Runs stagec.py on w0_stage.lvl, then asks arcade1 to build
flyover_w0.c.  Edit w0_stage.lvl and run this again (or `make stage`)
to fly the changed stage with no C edit.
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
    if not CLI.exists():
        print("error: %s is missing; build the arcade1 CLI first" % CLI,
              file=sys.stderr)
        return 1
    run([sys.executable, str(HERE / "stagec.py"),
         str(HERE / "w0_stage.lvl"), str(HERE / "w0_stage.h")])
    run([str(CLI), "build", str(HERE / "flyover_w0.c"),
         str(HERE / "flyover_w0.arc1")])
    return 0


if __name__ == "__main__":
    sys.exit(main())
