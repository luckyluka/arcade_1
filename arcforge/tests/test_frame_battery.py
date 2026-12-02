#!/usr/bin/env python3
"""CLEANUP-1: the corrupted frame-track battery, promoted to a real test.

The M4.2 card (d150287) reported "a 32-case corruption battery on a
private copy of the tree (scalar/null/str/list/empty/3-element/float/
bool/ghost-part offsets and rotations, scalar frame, scalar frames,
missing frames and a null frame) matches the oracle on all 32, plain
and under ASan/UBSan". The script itself was never committed and is
lost (a CLEANUP-1 finding -- see the card commit message). This test
reconstructs the battery from that taxonomy:

  9 value shapes x {offsets, rotate} = 18     (whole-value corruption:
      scalar 5, null, str "x", list [1,2], empty {}, 3-element [1,2,3],
      float 1.5, bool True, ghost-part {"ghost": <pair>})
  4 frame-level shapes                        (scalar frame, scalar
      frames, missing frames, null frame)
  ----------------------------------------
  22 named shapes  + an uncorrupted base case = 23 cases

The commit says 32; the taxonomy enumerates 22. The discrepancy is
recorded (commit message), not papered over -- the original script is
gone, so the reconstruction is pinned by assertion and can only grow
by editing TAXONOMY here.

Contract: the M4.2 render-harness differential -- the observable
contract per case is (exit code, stdout bytes), any failure being rc 1
with EMPTY stdout on both sides -- run plain, under
-fsanitize=undefined,address (detect_leaks=1), and twice in a row.

Both tools must run from INSIDE a sandbox copy of the tree: the oracle
resolves ROOT from its own __file__ (tools/arcforge_ref.py -> parent
.parent) and the C harness from its own location (find_root: binary ->
arcforge/), so a mutation outside the sandbox is invisible to them.
"""
import difflib
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SB = ROOT / "build" / "frame_battery_sb"

TAXONOMY = 22          # 9 shapes x {offsets, rotate} + 4 frame-level
HARN = "arcforge_render_harness"
HARN_SAN = "arcforge_render_harness_san"
ASSET = "examples/knight.blue.json"
ARCH = "registry/archetypes/knight_front.archetype.json"
SAN = {"ASAN_OPTIONS": "detect_leaks=1",   # CLEANUP-1: leak gate on
       "PATH": os.environ.get("PATH", "/usr/bin:/bin")}

fails = 0


def check(name, ok, detail=""):
    global fails
    print(f"{'PASS' if ok else 'FAIL'}  {name} {detail}")
    fails += 0 if ok else 1


def run(cmd, cwd, env=None):
    p = subprocess.run(cmd, cwd=str(cwd), capture_output=True, env=env)
    return p.returncode, p.stdout, p.stderr


# --- 1. build both harnesses (plain + sanitizers), zero warnings ------------
for extra, binname in (([], HARN), (["SAN=1"], HARN_SAN)):
    p = subprocess.run(["make", "-C", str(ROOT / "c"), "render-harness"] + extra,
                       capture_output=True, text=True)
    check(f"build {binname} clean (-Wall -Wextra -Werror)",
          p.returncode == 0 and "warning" not in (p.stdout + p.stderr).lower(),
          (p.stdout + p.stderr)[-400:])

# --- 2. the sandbox: a private copy of the tree, tools inside ---------------
if SB.is_dir():
    shutil.rmtree(SB)
SB.mkdir(parents=True)
for d in ("schema", "registry", "examples", "tools"):
    shutil.copytree(ROOT / d, SB / d, ignore=shutil.ignore_patterns("__pycache__"))
(SB / "build").mkdir()
for b in (HARN, HARN_SAN):
    shutil.copy(ROOT / "build" / b, SB / "build" / b)

sys.path.insert(0, str(SB / "tools"))
import arcforge_ref as A          # noqa: E402  (ROOT == SB inside the sandbox)

ORIG = (SB / ARCH).read_text()

# --- 3. the case table ------------------------------------------------------
def off(i, key, val):
    def apply(d):
        d["animations"]["idle_breathe"]["frames"][i][key] = val
    return apply


def rot(i, key, val):
    def apply(d):
        d["animations"]["attack_slash"]["frames"][i][key] = val
    return apply


# 9 whole-value shapes, applied to `offsets` (a frame that carries real
# part pairs) and to `rotate` (a frame that carries a real rotation);
# ghost-part's member is key-specific (an offset pair / a rotation triple)
SHAPES = [("scalar", 5), ("null", None), ("str", "x"), ("list", [1, 2]),
          ("empty", {}), ("3-element", [1, 2, 3]), ("float", 1.5),
          ("bool", True), ("ghost-part", None)]

# the 4 frame-level shapes: frames array / element corruption on a plain
# offsets-only template (idle_breathe)
def f_scalar_frame(d):
    d["animations"]["idle_breathe"]["frames"][1] = 5


def f_scalar_frames(d):
    d["animations"]["idle_breathe"]["frames"] = 5


def f_missing_frames(d):
    del d["animations"]["idle_breathe"]["frames"]


def f_null_frame(d):
    d["animations"]["idle_breathe"]["frames"][1] = None


CASES = [("base (no corruption)", lambda d: None)]
for name, val in SHAPES:
    v = {"ghost": [1, 2]} if name == "ghost-part" else val
    CASES.append((f"offsets {name}", off(2, "offsets", v)))
for name, val in SHAPES:
    v = {"ghost": [10, 1, 1]} if name == "ghost-part" else val
    CASES.append((f"rotate {name}", rot(0, "rotate", v)))
CASES += [
    ("scalar frame", f_scalar_frame),
    ("scalar frames", f_scalar_frames),
    ("missing frames", f_missing_frames),
    ("null frame", f_null_frame),
]

# --- 4. the oracle side (in-process, against the sandbox tree) --------------
def doc_id(ir):
    a = ir.get("asset") if isinstance(ir, dict) else None
    ad = a.get("asset") if isinstance(a, dict) else None
    i = ad.get("id") if isinstance(ad, dict) else None
    return i if isinstance(i, str) else "?"


def oracle_render():
    """(rc, stdout) under the harness contract: any failure -- an
    exception, a compile diagnostic, an empty document list -- is
    (1, b''), exactly what the C side must produce."""
    try:
        reg = A.load_registry()
        docs, xdiags, base = A.load_asset_docs(str(SB / ASSET))
        if xdiags or not docs:
            return 1, b""
        out = []
        for aid, d2, pfx in docs:
            diags, ir = A.compile_asset(d2, reg, base)
            if ir is None:
                return 1, b""
            renders = A.render_all(ir)
            out.append(f"DOC {doc_id(ir)}")
            out.append(f"CELL {ir['W']} {ir['H']}")
            for name, fs in renders.items():
                for i, f in enumerate(fs):
                    sha = hashlib.sha256(f["rgba"]).hexdigest()
                    out.append(f"FRAME {name}/{i} {sha} clipped={f['clipped']}")
        return 0, ("\n".join(out) + "\n").encode()
    except Exception:
        return 1, b""


# --- 5. run every case: oracle vs C plain / SAN / plain-2 -------------------
n_crash = n_pass = 0
for label, mutate in CASES:
    doc = json.loads(ORIG)
    mutate(doc)
    (SB / ARCH).write_text(json.dumps(doc))
    try:
        r1, o1 = oracle_render()
        n_crash += r1 != 0
        n_pass += r1 == 0
        bad = None
        for binname, binary, env in (("plain", HARN, None),
                                     ("san", HARN_SAN, SAN),
                                     ("plain-2", HARN, None)):
            r2, o2, e2 = run([str(SB / "build" / binary), ASSET], SB, env)
            san = b"AddressSanitizer" in e2 or b"runtime error" in e2
            if (r1, o1) == (r2, o2) and not san:
                continue
            bad = (binname, r2, o2, e2)
            break
        if bad is None:
            check(f"{label} (byte-identical, plain+SAN+deterministic)", True)
        else:
            binname, r2, o2, e2 = bad
            detail = f"[{binname}] py rc={r1} c rc={r2}"
            if o1 == o2:
                detail += " stderr=" + e2.decode(errors="replace")[-200:]
            else:
                d = list(difflib.unified_diff(
                    o1.decode(errors="replace").splitlines(),
                    o2.decode(errors="replace").splitlines(),
                    "py", "c", lineterm="", n=1))
                detail += "\n" + "\n".join(d[:30])
            check(f"{label} [{binname}]", False, detail)
    finally:
        (SB / ARCH).write_text(ORIG)

# --- 6. assertions ----------------------------------------------------------
n_taxonomy = len(CASES) - 1
check("the reconstruction pins the d150287 taxonomy (22 shapes + base)",
      n_taxonomy == TAXONOMY and len(CASES) == TAXONOMY + 1,
      f"{n_taxonomy} taxonomy cases + base = {len(CASES)}")
check("the battery is not vacuous: corrupted inputs both accepted and rejected",
      n_pass >= 2 and n_crash >= 2,
      f"{n_pass} accepted (incl. base), {n_crash} rejected")
check("every case exercised", n_pass + n_crash == len(CASES),
      f"{n_pass + n_crash}/{len(CASES)}")

print(f"\n{'ALL GREEN' if not fails else str(fails) + ' FAILED'}")
sys.exit(1 if fails else 0)
