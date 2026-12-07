#!/usr/bin/env python3
"""M5.5: `arcforge gen` == tools/gen_assets.py -- the spec'd differential.

Card acceptance:
  1. the PRNG is spec'd, not borrowed: tools/gen_prng.py --check is
     fresh, and header (c/gen/prng.h) == vectors
     (tests/prng_vectors.json) == a Python walk == the C harness
     (tests/prng_harness.c), plain and sanitized;
  2. differential with NO stored corpus: fixed seeds -> both tools'
     stdout byte-identical, the same kept files byte-identical, the
     contact sheet identical by DECODED PIXELS (the PNG encoders may
     differ; the bytes are not compared), two-run determinism (the C
     run compares PNG bytes too -- one binary, one encoder), and the
     spec'd rejection-counter order (count descending, ties by code
     ASCII ascending) holds in every run -- with the seed matrix
     exercising BOTH rules (a multi-code run and a tie);
  3. every kept asset passes validate + test (the shipped tool);
  4. the surface contract: a positional and a bare --n are usage errors
     (rc 2, empty stdout) in BOTH tools, --archetype bogus is the
     oracle's traceback (rc 1, empty stdout) in both, `gen -h` is the
     recorded help-argparse divergence;
  5. sanitizer build runs gen clean (leak gate on), and coverage:
     kept > 0 and rejects > 0 across the runs.
"""
import json
import os
import subprocess
import sys
import time
import zlib
from pathlib import Path

import known_table                 # the ONE KNOWN-divergence table

ROOT = Path(__file__).resolve().parent.parent
BIN = ROOT / "build" / "arcforge"
BIN_SAN = ROOT / "build" / "arcforge_san"
HARNESS = ROOT / "build" / "arcforge_prng_harness"
HARNESS_SAN = ROOT / "build" / "arcforge_prng_harness_san"
REF = ROOT / "tools" / "gen_assets.py"
PRNG = ROOT / "tools" / "gen_prng.py"
SB = ROOT / "build" / "m55_sb"
SAN = {"ASAN_OPTIONS": "detect_leaks=1",   # CLEANUP-1: leak gate on
       "UBSAN_OPTIONS": "print_stacktrace=1,halt_on_error=1"}
HELPY = {"-h", "--help", "--h"}

# The fixed differential matrix (no stored corpus: regenerate both
# sides on every run). The seeds are chosen to exercise the spec'd
# rejection-counter order: seed 19 = three codes with a count-1 tie, so
# one run exercises BOTH rules (count descending, then code ASCII
# ascending); seed 29 = a multi-code run led by a SILHOUETTE reject;
# seed 13 = a single-reject baseline; seed 6 = a single DUPLICATE
# reject. CARD-L1 changed the pilot archetype pool, and ART-T2 route B
# added enemy_top to it, so these fixed seeds replace distributions
# that no longer produce both sort cases (seed 83 used to be the
# multi-code run; under the 16-archetype pool it rejects once).
SEEDS = (19, 29, 13, 6)
N = 8
ARCH = "knight_front"
ARCH_N, ARCH_SEED = 6, 3

fails = 0
kept_total = 0
rej_total = 0
rej_runs = []                 # (label, [(count, code), ...]) per run
t0 = time.time()
_sec = [time.time()]


def check(name, ok, detail=""):
    global fails
    print(f"{'PASS' if ok else 'FAIL'}  {name} {detail}")
    fails += 0 if ok else 1


def section(title):
    now = time.time()
    print(f"--- {title} [{now - _sec[0]:.0f}s total, "
          f"{now - _sec[-1]:.0f}s section] ---")
    _sec.append(now)


def run(args, binary=BIN, env=None, cwd=ROOT):
    """(rc, stdout, stderr) of a process."""
    e = dict(os.environ)
    if env:
        e.update(env)
    p = subprocess.run([str(binary)] + list(args), cwd=str(cwd), env=e,
                       capture_output=True)
    return p.returncode, p.stdout, p.stderr


def pyrun(args, cwd=ROOT):
    return run([str(REF)] + list(args), binary=sys.executable, cwd=cwd)


def tree_bytes(d):
    """{name: bytes} for every file under d (flat: gen writes flat)."""
    return {p.name: p.read_bytes()
            for p in sorted(Path(d).iterdir()) if p.is_file()}


def decode_png(path):
    """Minimal RGBA PNG decoder (filter reconstruction via zlib)."""
    data = Path(path).read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n", f"{path}: not a PNG"
    pos, idat, w = 8, b"", None
    h = bitdepth = colortype = None
    while pos < len(data):
        ln = int.from_bytes(data[pos:pos + 4], "big")
        typ = data[pos + 4:pos + 8]
        chunk = data[pos + 8:pos + 8 + ln]
        if typ == b"IHDR":
            w = int.from_bytes(chunk[0:4], "big")
            h = int.from_bytes(chunk[4:8], "big")
            bitdepth, colortype = chunk[8], chunk[9]
        elif typ == b"IDAT":
            idat += chunk
        elif typ == b"IEND":
            break
        pos += 12 + ln
    assert bitdepth == 8 and colortype == 6, \
        f"{path}: expected 8-bit RGBA, got {bitdepth}/{colortype}"
    raw = zlib.decompress(idat)
    stride = w * 4
    out, prev, p = bytearray(), bytearray(stride), 0
    for _ in range(h):
        f = raw[p]
        p += 1
        line = bytearray(raw[p:p + stride])
        p += stride
        if f == 1:
            for i in range(4, stride):
                line[i] = (line[i] + line[i - 4]) & 255
        elif f == 2:
            for i in range(stride):
                line[i] = (line[i] + prev[i]) & 255
        elif f == 3:
            for i in range(stride):
                a = line[i - 4] if i >= 4 else 0
                line[i] = (line[i] + ((a + prev[i]) >> 1)) & 255
        elif f == 4:
            for i in range(stride):
                a = line[i - 4] if i >= 4 else 0
                b = prev[i]
                c = prev[i - 4] if i >= 4 else 0
                pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                pr = a if pa <= pb and pa <= pc else (b if pb <= pc else c)
                line[i] = (line[i] + pr) & 255
        out += line
        prev = line
    return w, h, bytes(out)


def gen_diff(label, args, out_c, out_py):
    """Run both tools with `args`, compare stdout + files + pixels."""
    global kept_total, rej_total
    rc1, o1, e1 = run(["gen"] + args + ["--out", str(out_c)])
    rc2, o2, _e2 = pyrun(args + ["--out", str(out_py)])
    if rc1 != 0 or rc2 != 0:
        check(f"{label}: both rc 0", False,
              f"rc C={rc1} PY={rc2} errC={e1[-200:]!r}")
        return
    check(f"{label}: stdout byte-identical", o1 == o2,
          repr(o1[:120]) if o1 == o2 else
          f"C={o1[:200]!r} PY={o2[:200]!r}")
    check(f"{label}: C stderr empty on success", e1 == b"", repr(e1[:120]))
    tc, tp = tree_bytes(out_c), tree_bytes(out_py)
    check(f"{label}: same file set", set(tc) == set(tp),
          f"C={sorted(tc)} PY={sorted(tp)}")
    jsame = all(tc[f] == tp[f] for f in tc if f.endswith(".json")
                and f in tp)
    check(f"{label}: kept JSON byte-identical", jsame)
    sheet_c, sheet_py = tc.get("sheet.png"), tp.get("sheet.png")
    if sheet_c is None or sheet_py is None:
        check(f"{label}: sheet.png present on both sides",
              sheet_c is not None and sheet_py is not None)
    else:
        pc = decode_png(out_c / "sheet.png")
        pp = decode_png(out_py / "sheet.png")
        check(f"{label}: sheet pixels identical (PNG bytes may differ)",
              pc == pp, f"{pc[0]}x{pc[1]}")
    # coverage: kept K / N and the rejection counters, plus the
    # parsed (count, code) pairs for the spec'd-order property check
    lines = o1.decode().splitlines()
    if lines and lines[0].startswith("kept "):
        kept_total += int(lines[0].split()[1])
    pairs = []
    for l in lines[1:]:
        if l.startswith("  rejected"):
            parts = l.split()
            pairs.append((int(parts[1]), parts[2]))
            rej_total += int(parts[1])
    rej_runs.append((label, pairs))


# --------------------------------------------------------------------------
section("1. build (plain + sanitizers + both harnesses, zero warnings)")
builds = [("", "arcforge"), ("SAN=1", "arcforge_san"),
          ("prng-harness", "arcforge_prng_harness"),
          ("SAN=1 prng-harness", "arcforge_prng_harness_san")]
for target, out in builds:
    args = ["make"] + (target.split() if target else [])
    p = subprocess.run(args, cwd=str(ROOT / "c"), capture_output=True,
                       text=True)
    warn = [l for l in (p.stdout + p.stderr).splitlines()
            if "warning:" in l]
    check(f"make {target or '(default)'} -> {out}",
          p.returncode == 0 and not warn and (ROOT / "build" / out).exists(),
          f"rc={p.returncode} warnings={len(warn)}")
    if warn:
        print("\n".join(warn[:10]))

# --------------------------------------------------------------------------
section("2. the PRNG is spec'd (header == vectors == Python == harness)")
p = subprocess.run([sys.executable, str(PRNG), "--check"],
                   capture_output=True, text=True)
check("tools/gen_prng.py --check (header + vectors fresh)",
      p.returncode == 0, (p.stdout + p.stderr)[-200:])

sys.path.insert(0, str(ROOT / "tools"))
import gen_prng as G                            # noqa: E402

vec = json.loads((ROOT / "tests" / "prng_vectors.json").read_text())
walk = {"seeds": list(G.SEEDS),
        "runs": [{"seed": s, "out": G.walk(G.Prng(s), G.OPS)}
                 for s in G.SEEDS]}
check("python walk == vectors (no drift)", json.dumps(walk, sort_keys=True)
      == json.dumps({k: vec[k] for k in ("seeds", "runs")},
                    sort_keys=True))
check("SEEDS/OPS mirror in the vectors file",
      vec["seeds"] == list(G.SEEDS) and len(vec["ops"]) == len(G.OPS)
      and all(list(a) == list(b) for a, b in zip(vec["ops"], G.OPS)),
      f"{len(vec['ops'])} ops")

for hname, hbin in (("harness", HARNESS), ("harness_san", HARNESS_SAN)):
    rc, out, err = run([], binary=hbin)
    okj = False
    if rc == 0:
        try:
            got = json.loads(out)
            okj = json.dumps(got, sort_keys=True) == json.dumps(
                {k: vec[k] for k in ("seeds", "runs")}, sort_keys=True)
        except json.JSONDecodeError:
            okj = False
    check(f"{hname} output == vectors", rc == 0 and okj,
          f"rc={rc} {err[:120]!r}")

# --------------------------------------------------------------------------
section("3. differential: fixed seeds, no stored corpus")
if SB.exists():
    import shutil
    shutil.rmtree(SB)
SB.mkdir(parents=True)
for s in SEEDS:
    gen_diff(f"seed {s} n={N}", ["--n", str(N), "--seed", str(s)],
             SB / f"c_s{s}", SB / f"py_s{s}")
gen_diff(f"--archetype {ARCH}", ["--n", str(ARCH_N), "--seed",
                                 str(ARCH_SEED), "--archetype", ARCH],
         SB / "c_arch", SB / "py_arch")

# --------------------------------------------------------------------------
section("4. two-run determinism (the C run pins the PNG bytes too)")
for tag, tool in (("C", None), ("PY", REF)):
    for k in (1, 2):
        out = SB / f"det{tag}{k}"
        if tool is None:
            rc, o, _e = run(["gen", "--n", str(N), "--seed", "5",
                             "--out", str(out)])
        else:
            rc, o, _e = pyrun(["--n", str(N), "--seed", "5",
                               "--out", str(out)])
        if rc != 0:
            check(f"determinism {tag} run {k} rc 0", False, f"rc={rc}")
            break
    else:
        a, b = tree_bytes(SB / f"det{tag}1"), tree_bytes(SB / f"det{tag}2")
        check(f"determinism {tag}: two runs byte-identical (incl. PNG)",
              a == b, f"{len(a)} files")

# --------------------------------------------------------------------------
section("5. every kept asset passes validate + test (the shipped tool)")
bad = []
nfiles = 0
for d in sorted(SB.glob("c_*")) + sorted(SB.glob("detC*")):
    for f in sorted(d.glob("*.json")):
        nfiles += 1
        for cmd in ("validate", "test"):
            rc, _o, e = run([cmd, str(f)])
            if rc != 0:
                bad.append(f"{f.name}:{cmd} rc={rc} {e[-120:]!r}")
check(f"{nfiles} kept assets x validate+test all pass", not bad,
      "; ".join(bad[:4]))

# --------------------------------------------------------------------------
section("6. surface contract (both tools, exit code + stdout only)")
rc, o, _e = run(["gen", "foo"])
rc2, o2, _e2 = pyrun(["foo"])
check("gen foo -> usage error 2 in both, empty stdout",
      rc == 2 and rc2 == 2 and o == b"" and o2 == b"",
      f"C={rc}/{len(o)}B PY={rc2}/{len(o2)}B")
rc, o, _e = run(["gen", "--n"])
rc2, o2, _e2 = pyrun(["--n"])
check("gen --n -> usage error 2 in both, empty stdout",
      rc == 2 and rc2 == 2 and o == b"" and o2 == b"",
      f"C={rc}/{len(o)}B PY={rc2}/{len(o2)}B")
rc, o, _e = run(["gen", "--archetype", "bogus", "--out",
                 str(SB / "bog_c")])
rc2, o2, _e2 = pyrun(["--archetype", "bogus", "--out", str(SB / "bog_py")])
check("--archetype bogus -> traceback 1 in both, empty stdout",
      rc == 1 and rc2 == 1 and o == b"" and o2 == b"",
      f"C={rc}/{len(o)}B PY={rc2}/{len(o2)}B")
# `gen -h`: the recorded help-argparse divergence (argparse: usage on
# stdout, rc 0; the C tool: usage on stderr, rc 2, empty stdout).
rc_c, o_c, _e = run(["gen", "-h"])
rc_py, o_py, _e2 = pyrun(["-h"])
known = (known_table.has("help-argparse") and rc_py == 0 and rc_c == 2
         and o_c == b"" and o_py.startswith(b"usage:"))
check("gen -h is the recorded help-argparse divergence", known,
      f"argparse rc={rc_py} C rc={rc_c} C-out={len(o_c)}B")

# --------------------------------------------------------------------------
section("7. sanitizers: gen runs clean (leak gate on)")
rc, o, e = run(["gen", "--n", str(N), "--seed", "1", "--out",
                str(SB / "san")], binary=BIN_SAN, env=SAN)
rcp, op, _ep = run(["gen", "--n", str(N), "--seed", "1", "--out",
                    str(SB / "plain")])
check("arcforge_san gen rc 0, no sanitizer output",
      rc == 0 and b"ERROR:" not in e and b"runtime error" not in e,
      f"rc={rc} {e[:160]!r}")
check("arcforge_san stdout == plain stdout", rc == rcp and o == op,
      repr(o[:80]))
check("arcforge_san tree == plain tree (bytes)",
      tree_bytes(SB / "san") == tree_bytes(SB / "plain"))
rc, o, e = run([], binary=HARNESS_SAN, env=SAN)
check("harness_san clean + identical to plain",
      rc == 0 and b"ERROR:" not in e and o == run([], binary=HARNESS)[1],
      f"rc={rc} {e[:120]!r}")

# --------------------------------------------------------------------------
section("8. coverage")
check("kept > 0 across the differential runs", kept_total > 0,
      f"kept={kept_total}")
check("rejections > 0 across the differential runs", rej_total > 0,
      f"rejected={rej_total}")


def spec_order(pairs):
    """The M5.5 spec: count descending, ties by code ASCII ascending."""
    return pairs == sorted(pairs, key=lambda p: (-p[0], p[1]))


multi = [l for l, p in rej_runs if len(p) > 1]
tied = [l for l, p in rej_runs
        if len(p) > 1 and len({cnt for cnt, _ in p}) < len(p)]
check("every run's counters are in the spec'd order",
      bool(rej_runs) and all(spec_order(p) for _l, p in rej_runs),
      f"{len(rej_runs)} runs")
check("the matrix exercises both sort rules (multi-code + tie)",
      bool(multi) and bool(tied), f"multi={multi} tied={tied}")

print(f"\n{'ALL GREEN' if not fails else str(fails) + ' FAILED'} "
      f"({time.time() - t0:.1f}s)")
sys.exit(1 if fails else 0)
