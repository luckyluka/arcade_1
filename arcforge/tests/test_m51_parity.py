#!/usr/bin/env python3
"""M5.1 conformance: `arcforge patch` (C) vs the Python oracle.

`patch ASSET PATCHFILE` applies an RFC 6902 JSON Patch document: the
patched document goes to stdout (dump_json, indent=2) with exit 0, and
the FIRST failing op prints a stage-"patch" report with exit 1 --
byte-for-byte under the observable contract (exit code + stdout bytes),
with a traceback on the oracle side being exit 1 with EMPTY stdout and
an argparse usage error being exit 2 (its stderr is not part of parity).

Parts:
  1. build both binaries (plain + sanitizers), zero warnings;
  2. every fixture pair in tests/invalid/patch/: oracle vs C byte
     parity, twice-run determinism, and the sanitizer build;
  3. the argv contracts -- positionals, `--`, usage errors, the
     traceback shapes for missing/directory files -- and the help
     divergence recorded as KNOWN;
  4. coverage: the four E_PATCH_* codes and the six RFC 6902 ops.
"""
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import known_table                 # the ONE KNOWN-divergence table

ROOT = Path(__file__).resolve().parent.parent
BIN = ROOT / "build" / "arcforge"
BIN_SAN = ROOT / "build" / "arcforge_san"
SAN = {"ASAN_OPTIONS": "detect_leaks=1",   # CLEANUP-1: leak gate on
       "UBSAN_OPTIONS": "print_stacktrace=1,halt_on_error=1"}
PATCHDIR = ROOT / "tests" / "invalid" / "patch"
BASE = PATCHDIR / "base.json"
PATCHES = sorted(PATCHDIR.glob("*.patch.json"))
HELPY = {"-h", "--help", "--h"}
WANT_CODES = {"E_PATCH_PARSE", "E_PATCH_OP", "E_PATCH_TARGET", "E_PATCH_TEST"}
WANT_OPS = {"add", "remove", "replace", "move", "copy", "test"}


def help_known(args, r1, o1, r2, o2):
    """The recorded divergence: argparse prints usage + help on STDOUT
    and exits 0, the C tool prints its usage on stderr and exits 2. Only
    that exact shape counts as known -- anything else is a real gap --
    and only while its id is in tests/known_divergences.json (a skip is
    a table match, never a local decision)."""
    return (known_table.has("help-argparse") and bool(set(args) & HELPY)
            and r1 == 0 and r2 == 2 and o2 == b""
            and o1.startswith(b"usage:"))


fails = 0
known_count = 0
t0 = time.time()


def check(name, ok, detail=""):
    global fails
    print(f"{'PASS' if ok else 'FAIL'}  {name} {detail}")
    fails += 0 if ok else 1


_sec = [time.time()]


def section(title):
    now = time.time()
    print(f"--- {title} [{now - _sec[0]:.0f}s total, "
          f"{now - _sec[-1]:.0f}s section] ---")
    _sec.append(now)


# --------------------------------------------------------------------------
def run(args, cwd=ROOT, env=None, binary=BIN):
    """(rc, stdout, stderr) of the C tool."""
    e = dict(os.environ)
    if env:
        e.update(env)
    p = subprocess.run([str(binary)] + list(args), cwd=str(cwd), env=e,
                       capture_output=True)
    return p.returncode, p.stdout, p.stderr


def pyrun(args, cwd=ROOT):
    """(rc, stdout) of the oracle under the exit contract: an uncaught
    traceback is rc 1 with EMPTY stdout, an argparse usage error is rc 2."""
    p = subprocess.run([sys.executable, str(ROOT / "tools" / "arcforge_ref.py")]
                       + list(args), cwd=str(cwd), capture_output=True)
    rc, out = p.returncode, p.stdout
    if b"Traceback (most recent call last)" in p.stderr:
        rc, out = 1, b""
    if rc == 2:
        out = b""
    return rc, out


# --------------------------------------------------------------------------
# 1. build
# --------------------------------------------------------------------------
section("1. build (plain + sanitizers, zero warnings)")
for target, out in (("", BIN), ("SAN=1", BIN_SAN)):
    p = subprocess.run(["make"] + ([target] if target else []),
                       cwd=str(ROOT / "c"), capture_output=True, text=True)
    warn = [l for l in (p.stdout + p.stderr).splitlines() if "warning:" in l]
    check(f"build {out.name}", p.returncode == 0 and not warn,
          f"rc={p.returncode} warnings={len(warn)}")
    if warn:
        print("\n".join(warn[:10]))

# --------------------------------------------------------------------------
# 2. fixtures: byte parity + determinism + sanitizers
# --------------------------------------------------------------------------
section(f"2. fixtures ({len(PATCHES)} patch files vs the oracle)")
check("fixture inventory", len(PATCHES) == 25
      and BASE.exists(), f"{len(PATCHES)} patch files + base.json")
bad, det_bad, san_bad = [], [], []
E_CODES = set()
for pf in PATCHES:
    args = ["patch", str(BASE), str(pf)]
    pr, po = pyrun(args)
    r1, o1, e1 = run(args)
    r2, o2, _ = run(args)
    rs, os_, es = run(args, binary=BIN_SAN, env=SAN)
    E_CODES.update(c.decode() for c in
                   re.findall(rb'"code": "(E_[A-Z_]+)"', o1))
    if (pr, po) != (r1, o1):
        bad.append(f"{pf.name}: py=({pr},{len(po)}B) c=({r1},{len(o1)}B)")
    if (r1, o1) != (r2, o2):
        det_bad.append(pf.name)
    if (rs, os_) != (r1, o1) or b"AddressSanitizer" in es \
            or b"runtime error" in es:
        san_bad.append(f"{pf.name} rc={rs}")
check("fixture byte parity (oracle vs C)", not bad, "; ".join(bad[:4]))
check("two-run determinism", not det_bad, "; ".join(det_bad[:4]))
check("sanitizer build over every fixture", not san_bad,
      "; ".join(san_bad[:4]))

# --------------------------------------------------------------------------
# 3. argv contracts
# --------------------------------------------------------------------------
section("3. argv contracts")
USAGE_CASES = [
    (["patch"], "no arguments"),
    (["patch", str(BASE)], "missing PATCHFILE"),
    (["patch", str(BASE), str(PATCHES[0]), "extra"], "a third positional"),
    (["patch", "--bogus", str(BASE), str(PATCHES[0])], "an unknown option"),
]
for args, label in USAGE_CASES:
    pr, po = pyrun(args)
    r1, o1, _ = run(args)
    check(f"usage error: {label}", (pr, po) == (r1, o1) == (2, b""),
          f"py=({pr},{po[:20]!r}) c=({r1},{o1[:20]!r})")

# `--` ends the options: both tools apply the patch (a success fixture,
# so the exit contract is 0 on both sides)
args = ["patch", "--", str(BASE), str(PATCHDIR / "patch_ok_empty.patch.json")]
pr, po = pyrun(args)
r1, o1, _ = run(args)
check("-- before the positionals", (pr, po) == (r1, o1) and r1 == 0,
      f"py=({pr},{len(po)}B) c=({r1},{len(o1)}B)")

TRACEBACK_CASES = [
    (["patch", "/nonexistent/asset.json", str(PATCHES[0])], "missing ASSET"),
    (["patch", str(BASE), "/nonexistent.patch.json"], "missing PATCHFILE"),
    (["patch", str(PATCHDIR), str(PATCHES[0])], "ASSET is a directory"),
    (["patch", str(BASE), str(PATCHDIR)], "PATCHFILE is a directory"),
]
for args, label in TRACEBACK_CASES:
    pr, po = pyrun(args)
    r1, o1, _ = run(args)
    check(f"traceback shape: {label}", (pr, po) == (r1, o1) == (1, b""),
          f"py=({pr},{len(po)}B) c=({r1},{len(o1)}B)")

# the help divergence, recorded as KNOWN (m43's help_known shape)
for h in sorted(HELPY):
    args = ["patch", h]
    pr, po = pyrun(args)
    r1, o1, _ = run(args)
    if help_known(args, pr, po, r1, o1):
        known_count += 1
        check(f"help {h} (KNOWN divergence)", True)
    else:
        check(f"help {h} (KNOWN divergence)", False,
              f"py=({pr},{po[:30]!r}) c=({r1},{o1[:30]!r})")

# --------------------------------------------------------------------------
# 4. coverage
# --------------------------------------------------------------------------
section("4. coverage")
check("the four E_PATCH_* codes, all observed",
      E_CODES == WANT_CODES, f"{sorted(E_CODES)}")
ops = set()
for pf in PATCHES:
    try:
        doc = json.loads(pf.read_text())
    except json.JSONDecodeError:
        continue                      # the malformed-file fixture
    if isinstance(doc, list):
        for op in doc:
            v = op.get("op") if isinstance(op, dict) else None
            if isinstance(v, str) and v in WANT_OPS:
                ops.add(v)            # the bad-op fixture names "insert"
check("all six RFC 6902 ops exercised", ops == WANT_OPS, f"{sorted(ops)}")
check("known divergences are counted, not silent", known_count == 3,
      f"{known_count} KNOWN(help) cases")

print(f"\n{'ALL GREEN' if not fails else f'{fails} FAILURES'} "
      f"({time.time() - t0:.1f} s, {known_count} KNOWN divergences)")
sys.exit(1 if fails else 0)
