#!/usr/bin/env python3
"""M4.3 conformance: the FULL `arcforge` CLI (C) vs the Python oracle.

Every subcommand -- `validate / render / test / golden / lint / sweep /
list / describe` -- must reproduce `tools/arcforge_ref.py` BYTE-FOR-BYTE
under the observable contract per invocation, the exit code plus the
stdout bytes, with a traceback on the oracle side being exit 1 with EMPTY
stdout and an argparse usage error being exit 2 (its stderr is not part
of parity).

Parts:
  1.  build both binaries (plain + sanitizers), zero warnings;
  2.  `lint` (registry-wide): plain, SAN, twice, and its sweep artifacts;
  3.  `sweep` over the sized archetypes + every failure shape;
  4.  `list` / `describe` over the registry, including unknown names;
  5.  `golden` read-only over the whole corpus;
  6.  `test` over the corpus, plain + a sanitizer slice;
  7.  `render` over the corpus with a full out/ tree comparison, and the
      decoded PNG pixels must reproduce the golden frame SHA-256 hashes;
  8.  the argv contracts (single-positional, `--`, option prefixes,
      argparse usage errors) -- in a sandbox, so no case can write to the
      real `tests/golden` or scatter directories through the repo;
  9.  two-run determinism (stdout AND the out/ tree, PNG bytes included);
  10. differential fuzz over a FIXED seed list: generated assets ->
      identical reports and frame hashes on both sides;
  11. `golden --update` on the sandbox tree (the real tests/golden is
      never written);
  12. coverage assertions (so the batch cannot rot into a no-op).

Known, recorded divergences (labelled KNOWN, counted, not failed):
  * `-h` / `--help` / `--h`: argparse prints help and exits 0, the C tool
    prints its usage and exits 2;
  * non-ASCII digits / exotic whitespace in `--scale`: argparse accepts
    them through int(), the C parser rejects them with exit 2.
"""
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import time
import zlib
from pathlib import Path

import known_table                 # the ONE KNOWN-divergence table

ROOT = Path(__file__).resolve().parent.parent
BIN = ROOT / "build" / "arcforge"
BIN_SAN = ROOT / "build" / "arcforge_san"
SAN = {"ASAN_OPTIONS": "detect_leaks=1",   # CLEANUP-1: leak gate on
       "UBSAN_OPTIONS": "print_stacktrace=1,halt_on_error=1"}
SCRATCH = Path("/tmp/opencode/m43_scratch")
SB = Path("/tmp/opencode/m43_sb")
SNAP = Path("/tmp/opencode/m43_snap")
HELPY = {"-h", "--help", "--h"}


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
COV = {}
E_CODES = set()
t0 = time.time()


def check(name, ok, detail=""):
    global fails
    print(f"{'PASS' if ok else 'FAIL'}  {name} {detail}")
    fails += 0 if ok else 1


def cov(kind, n=1):
    COV[kind] = COV.get(kind, 0) + n

_sec = [time.time()]


def section(title):
    """Print a section header with the wall time it took."""
    now = time.time()
    print(f"--- {title} [{now - _sec[0]:.0f}s total, {now - _sec[-1]:.0f}s section] ---")
    _sec.append(now)


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------
def run(args, cwd=ROOT, env=None, binary=BIN):
    """(rc, stdout, stderr) of the C tool."""
    e = dict(os.environ)
    if env:
        e.update(env)
    p = subprocess.run([str(binary)] + list(args), cwd=str(cwd), env=e,
                       capture_output=True)
    return p.returncode, p.stdout, p.stderr


def pyrun(args, cwd=ROOT, tool=None):
    """(rc, stdout) of the oracle under the exit contract: an uncaught
    traceback is rc 1 with EMPTY stdout, an argparse usage error is rc 2."""
    tool = tool or (ROOT / "tools" / "arcforge_ref.py")
    p = subprocess.run([sys.executable, str(tool)] + list(args),
                       cwd=str(cwd), capture_output=True)
    rc, out = p.returncode, p.stdout
    if b"Traceback (most recent call last)" in p.stderr:
        rc, out = 1, b""
    if rc == 2:
        out = b""
    return rc, out


def snap(dst, cwd=ROOT):
    """Move <cwd>/out aside so the next run starts from a clean slate."""
    dst = Path(dst)
    if dst.exists():
        shutil.rmtree(dst)
    o = Path(cwd) / "out"
    if o.exists():
        shutil.move(str(o), str(dst))


def png_rgba(path):
    """Decode an RGBA PNG written by either tool: (w, h, pixels)."""
    d = Path(path).read_bytes()
    if d[:8] != b"\x89PNG\r\n\x1a\n":
        raise AssertionError(f"not a PNG: {path}")
    pos, idat, dims = 8, b"", None
    while pos < len(d):
        ln = struct.unpack(">I", d[pos:pos + 4])[0]
        typ, data = d[pos + 4:pos + 8], d[pos + 8:pos + 8 + ln]
        crc = struct.unpack(">I", d[pos + 8 + ln:pos + 12 + ln])[0]
        if zlib.crc32(typ + data) & 0xFFFFFFFF != crc:
            raise AssertionError(f"bad CRC in {path} ({typ})")
        if typ == b"IHDR":
            dims = data
        elif typ == b"IDAT":
            idat += data
        pos += 12 + ln
    w, h, depth, colour, comp, filt, inter = struct.unpack(">IIBBBBB", dims)
    if (depth, colour, comp, filt, inter) != (8, 6, 0, 0, 0):
        raise AssertionError(f"unexpected IHDR {dims!r} in {path}")
    raw = zlib.decompress(idat)
    if len(raw) != h * (1 + w * 4):
        raise AssertionError(f"short image data in {path}")
    out, prev, i = bytearray(), bytearray(w * 4), 0
    for _ in range(h):
        f = raw[i]
        i += 1
        line = bytearray(raw[i:i + w * 4])
        i += w * 4
        if f == 1:
            for x in range(4, len(line)):
                line[x] = (line[x] + line[x - 4]) & 255
        elif f == 2:
            for x in range(len(line)):
                line[x] = (line[x] + prev[x]) & 255
        elif f == 3:
            for x in range(len(line)):
                a = line[x - 4] if x >= 4 else 0
                line[x] = (line[x] + ((a + prev[x]) >> 1)) & 255
        elif f == 4:
            for x in range(len(line)):
                a = line[x - 4] if x >= 4 else 0
                b = prev[x]
                c = prev[x - 4] if x >= 4 else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                line[x] = (line[x] + pr) & 255
        elif f != 0:
            raise AssertionError(f"bad filter {f} in {path}")
        out += line
        prev = line
    return w, h, bytes(out)


def tree(d):
    """{relpath: bytes} of a directory ({} when it does not exist)."""
    d = Path(d)
    out = {}
    if not d.exists():
        return out
    for dp, dn, fn in os.walk(d):
        dn.sort()
        for f in sorted(fn):
            p = Path(dp) / f
            out[str(p.relative_to(d))] = p.read_bytes()
    return out


def compare_trees(label, a_dir, b_dir, bytes_png=False):
    """File sets + .json bytes + PNG dimensions/pixels. PNG BYTES are not
    part of parity (the C writer emits zlib 'stored' blocks) unless
    bytes_png is set -- which is what determinism uses."""
    a, b = tree(a_dir), tree(b_dir)
    if set(a) != set(b):
        check(label, False, f"file sets differ: {sorted(set(a) ^ set(b))[:8]}")
        return False
    ok = True
    for rel in sorted(a):
        if rel.endswith(".png") and not bytes_png:
            try:
                da, db = png_rgba(Path(a_dir) / rel), png_rgba(Path(b_dir) / rel)
            except AssertionError as ex:
                check(label, False, str(ex))
                return False
            if da[:2] != db[:2] or da[2] != db[2]:
                check(label, False, f"{rel}: dims {da[:2]} vs {db[:2]}, "
                                    f"pixels equal={da[2] == db[2]}")
                ok = False
        elif a[rel] != b[rel]:
            check(label, False, f"{rel}: bytes differ "
                                f"({len(a[rel])} vs {len(b[rel])})")
            ok = False
    return ok


def snapshot(name, cwd=ROOT):
    """Move <cwd>/out aside and return the directory it now lives in."""
    snap(SNAP / name, cwd)
    return SNAP / name


def clean_scratch():
    """The render --out edge cases create directories in the cwd; the
    scratch cwd keeps them out of the repository (AGENTS rule 4)."""
    for p in list(SCRATCH.iterdir()) if SCRATCH.exists() else []:
        if p.name == "examples":
            continue
        shutil.rmtree(p, ignore_errors=True) if p.is_dir() else p.unlink()
    # `--out ..` and `--out /tmp/...` land outside the scratch dir
    for p in (Path("/tmp/opencode/hero.iron_knight"),
              Path("/tmp/opencode/m43_out4")):
        if p.is_dir():
            shutil.rmtree(p, ignore_errors=True)
        elif p.exists():
            p.unlink()


# --------------------------------------------------------------------------
# 1. build
# --------------------------------------------------------------------------
section("1. build (plain + sanitizers, zero warnings)")
# run_tests.py sweeps a few negative fixtures before this file runs, so
# out/sweep already holds files that `lint` does not rewrite -- start from
# a clean out/ or the artifact comparison would see stale entries.
shutil.rmtree(ROOT / "out", ignore_errors=True)
for target, out in (("", BIN), ("SAN=1", BIN_SAN)):
    p = subprocess.run(["make"] + ([target] if target else []),
                       cwd=str(ROOT / "c"), capture_output=True, text=True)
    warn = [l for l in (p.stdout + p.stderr).splitlines() if "warning:" in l]
    check(f"build {out.name}", p.returncode == 0 and not warn,
          f"rc={p.returncode} warnings={len(warn)}")
    if warn:
        print("\n".join(warn[:10]))

EXAMPLES = [str(p.relative_to(ROOT)) for p in sorted((ROOT / "examples").glob("*.json"))
            if not p.name.startswith("library_humanoid_")]
INVALID = [str(p.relative_to(ROOT)) for p in sorted((ROOT / "tests" / "invalid").glob("*.json"))]
CORPUS = EXAMPLES + INVALID
# Content pins: they deliberately fail when examples/registry/goldens
# change without the gate knowing -- ed82031 (Cloudfall set) tripped all
# four; REVIEW-1 repinned them to the verified current counts.
check("corpus", len(EXAMPLES) == 10 and len(INVALID) == 40,
      f"{len(EXAMPLES)} examples + {len(INVALID)} invalid = {len(CORPUS)}")

# --------------------------------------------------------------------------
# 2. lint
# --------------------------------------------------------------------------
section("2. lint (registry-wide differential)")
SNAP.mkdir(parents=True, exist_ok=True)
r1, o1 = pyrun(["lint"])
LINT_PY = o1
LINT_RC = r1
py_lint_tree = snapshot("lint_py")
check("lint oracle baseline", r1 == 0 and len(o1) > 1000, f"rc={r1} {len(o1)}B")

lint_rows = []
# M5.2 finding: these rows passed env=SAN but kept run()'s default
# binary=BIN -- sanitizer env on the PLAIN binary is a no-op, so the
# row never engaged the sanitizer (and hid the sweep IR leak). The
# sanitizer row runs BIN_SAN.
for label, env, binary in (("plain", None, BIN),
                           ("san", SAN, BIN_SAN),
                           ("plain-2", None, BIN)):
    rc, out, err = run(["lint"], env=env, binary=binary)
    snap_dir = snapshot(f"lint_c_{label}")
    san = b"AddressSanitizer" in err or b"runtime error" in err
    lint_rows.append((label, rc, out, san, snap_dir))
    check(f"lint [{label}] byte-identical",
          (rc, out) == (LINT_RC, LINT_PY) and not san,
          f"py=({LINT_RC},{len(LINT_PY)}B) c=({rc},{len(out)}B)"
          + (f" stderr={err[-200:]!r}" if (rc, out) == (LINT_RC, LINT_PY) and san else ""))
check("lint sweep artifacts (JSON bytes + PNG pixels, both runs)",
      compare_trees("lint out/", py_lint_tree, lint_rows[0][4])
      and compare_trees("lint out/ determinism", lint_rows[0][4], lint_rows[2][4]))

# --------------------------------------------------------------------------
# 3. sweep
# --------------------------------------------------------------------------
section("3. sweep")
SWEEPS = ["registry/archetypes/humanoid_side.archetype.json",
          "registry/archetypes/humanoid_front_scalable.archetype.json",
          "registry/archetypes/humanoid_front_pilot.archetype.json",
          "registry/archetypes/x1_showcase.archetype.json",
          "registry/recipes/humanoid/energy_sword.recipe.json",
          "examples/hero.iron_knight.json",
          "registry/styles/arcade_16.style.json",
          "__absent__.json", ".", "tests/invalid"]
sweep_ok = 0
for rel in SWEEPS:
    args = ["sweep", rel]
    r1, o1 = pyrun(args)
    py_tree = snapshot("sw_py")
    r2, o2, err = run(args)
    c_tree = snapshot("sw_c")
    same = (r1, o1) == (r2, o2) and b"AddressSanitizer" not in err
    if r1 == 0:
        trees = compare_trees(f"sweep out/ [{rel}]", py_tree, c_tree)
    else:
        trees = tree(py_tree) == tree(c_tree)
    check(f"sweep {rel}", same and trees,
          f"py=({r1},{len(o1)}B) c=({r2},{len(o2)}B)")
    sweep_ok += same and trees
    cov("sweep_pass" if r1 == 0 else "sweep_fail")
check("sweep coverage", sweep_ok == len(SWEEPS),
      f"{sweep_ok}/{len(SWEEPS)} byte-identical and artifact-equal")

# --------------------------------------------------------------------------
# 4. list / describe
# --------------------------------------------------------------------------
section("4. list / describe")
LIST_CASES = [[], ["archetypes"], ["recipes"], ["styles"], ["bogus"],
              ["--x"], ["--", "recipes"], ["archetypes", "recipes"],
              ["-5"], ["--h"], ["-h"], ["--help"], ["--"],
              ["archetypes", "--"]]
DESC_CASES = [["recipe", "energy_sword"], ["archetype", "humanoid_side"],
              ["style", "arcade_16"], ["recipe", "nope_xyz"],
              ["style", "nope_xyz"], ["bogus", "x"], ["recipe"],
              ["recipe", "x", "y"], ["--", "recipe", "energy_sword"],
              ["--x", "a", "b"], ["--", "bogus", "x"], ["--"],
              ["-5", "x"], ["recipe", "--h", "y"], ["--h", "x", "y"]]
lb = 0
for sub, cases in (("list", LIST_CASES), ("describe", DESC_CASES)):
    for args in cases:
        r1, o1 = pyrun([sub] + args)
        r2, o2, _ = run([sub] + args)
        if (r1, o1) == (r2, o2):
            continue
        if help_known([sub] + args, r1, o1, r2, o2):
            known_count += 1
            print(f"    --- KNOWN {sub} {args}: argparse help vs C usage")
            continue
        lb += 1
        print(f"    MISMATCH {sub} {args}: py=({r1},{len(o1)}B) c=({r2},{len(o2)}B)")
check("list/describe argv contracts", lb == 0,
      f"{len(LIST_CASES)} list + {len(DESC_CASES)} describe cases, {lb} unexpected")
cov("argv_cases", len(LIST_CASES) + len(DESC_CASES))

# --------------------------------------------------------------------------
# 5. golden (read-only)
# --------------------------------------------------------------------------
section("5. golden (read-only, whole corpus)")
g_ok = 0
for rel in CORPUS:
    r1, o1 = pyrun(["golden", rel])
    r2, o2, err = run(["golden", rel])
    E_CODES.update(c.decode() for c in re.findall(rb'"code": "(E_[A-Z_]+)"', o1))
    if (r1, o1) == (r2, o2) and b"AddressSanitizer" not in err:
        g_ok += 1
    else:
        check(f"golden {rel}", False,
              f"py=({r1},{len(o1)}B) c=({r2},{len(o2)}B)")
check("golden corpus byte-identical", g_ok == len(CORPUS),
      f"{g_ok}/{len(CORPUS)}")
cov("golden_files", len(CORPUS))

# --------------------------------------------------------------------------
# 6. test
# --------------------------------------------------------------------------
section("6. test (corpus, plain + a sanitizer slice)")
t_ok = t_san = 0
for i, rel in enumerate(CORPUS):
    r1, o1 = pyrun(["test", rel])
    r2, o2, err = run(["test", rel])
    E_CODES.update(c.decode() for c in re.findall(rb'"code": "(E_[A-Z_]+)"', o1))
    if (r1, o1) == (r2, o2) and b"AddressSanitizer" not in err:
        t_ok += 1
    else:
        check(f"test {rel}", False, f"py=({r1},{len(o1)}B) c=({r2},{len(o2)}B)")
    if i % 5 == 0:                       # a deterministic sanitizer slice
        # M5.2 finding: this row also kept the default plain binary;
        # the sanitizer slice runs BIN_SAN.
        r3, o3, err = run(["test", rel], env=SAN, binary=BIN_SAN)
        if (r1, o1) == (r3, o3) and b"AddressSanitizer" not in err \
                and b"runtime error" not in err:
            t_san += 1
        else:
            check(f"test {rel} [san]", False,
                  f"py=({r1},{len(o1)}B) c=({r3},{len(o3)}B)")
n_san = sum(1 for i in range(len(CORPUS)) if i % 5 == 0)
check("test corpus [plain]", t_ok == len(CORPUS), f"{t_ok}/{len(CORPUS)}")
check("test corpus [san slice]", t_san == n_san, f"{t_san}/{n_san}")
cov("test_files", len(CORPUS))

# --------------------------------------------------------------------------
# 7. render (out/ trees + the golden frame hashes)
# --------------------------------------------------------------------------
section("7. render (corpus, out/ trees, PNG pixels vs goldens)")


def render_pair(args, cwd=ROOT):
    """Run the oracle then C on `render`, return both (rc, stdout) and a
    tree comparison of the two out/ directories."""
    r1, o1 = pyrun(["render"] + args, cwd=cwd)
    py_t = snapshot("r_py", cwd)
    r2, o2, err = run(["render"] + args, cwd=cwd)
    c_t = snapshot("r_c", cwd)
    stdout_same = (r1, o1) == (r2, o2)
    if set(tree(py_t)) != set(tree(c_t)):
        trees = False
    else:
        trees = compare_trees("render out/ compare", py_t, c_t)
    return (r1, o1), (r2, o2), stdout_same and b"AddressSanitizer" not in err, trees


r_ok = r_tree = 0
p_t = c_t_ = 0.0
for rel in CORPUS:
    t = time.time()
    r1, o1 = pyrun(["render", rel])
    a = time.time() - t
    py_t = snapshot("r_py")
    t = time.time()
    r2, o2, err = run(["render", rel])
    b = time.time() - t
    c_t = snapshot("r_c")
    p_t += a
    c_t_ += b
    same = (r1, o1) == (r2, o2) and b"AddressSanitizer" not in err
    trees = compare_trees(f"render out/ [{rel}]", py_t, c_t)
    if same:
        r_ok += 1
    else:
        check(f"render {rel}", False,
              f"py=({r1},{len(o1)}B) c=({r2},{len(o2)}B)")
    if trees:
        r_tree += 1
    elif same:
        check(f"render out/ [{rel}] tree", False, "file sets or bytes differ")
check("render corpus (rc, stdout) byte-identical", r_ok == len(CORPUS),
      f"{r_ok}/{len(CORPUS)}")
check("render corpus out/ trees (JSON bytes + PNG pixels)",
      r_tree == len(CORPUS), f"{r_tree}/{len(CORPUS)}")
print(f"    timing: oracle {p_t:.1f}s / C {c_t_:.1f}s over {len(CORPUS)} cases")
cov("render_cases", len(CORPUS))

# the DECODED pixels of render's PNGs must reproduce tests/golden/*.json
def frame_files(d):
    """frame id ("idle/3") -> PNG file name in an out/<id>/ directory."""
    names = set(p.name for p in Path(d).glob("*.png"))
    out = {}
    for n in sorted(names):
        if n == "base.png":
            out["base/0"] = n
        elif n in ("spritesheet.png", "preview.png"):
            continue
        else:
            m = re.fullmatch(r"(.+)_(\d+)\.png", n)
            if m:
                out[f"{m.group(1)}/{m.group(2)}"] = n
    return out


gh_hits = gh_seen = 0
for ex in EXAMPLES:
    (r1, o1), (r2, o2), same, trees = render_pair([ex, "--scale", "1"])
    check(f"render --scale 1 {Path(ex).name}", same and trees,
          f"py=({r1},{len(o1)}B) c=({r2},{len(o2)}B)")
    outdir = SNAP / "r_c"
    for sub in sorted(outdir.iterdir()) if outdir.exists() else []:
        if not sub.is_dir():
            continue
        # goldens are per asset id, and render's out/ directory IS the id
        gp = ROOT / "tests" / "golden" / (sub.name + ".json")
        if not gp.exists():
            continue
        want = json.loads(gp.read_text())["frames"]
        for fid, fname in frame_files(sub).items():
            if fid not in want:
                continue
            gh_seen += 1
            try:
                _, _, pix = png_rgba(sub / fname)
            except AssertionError as ex2:
                check(f"golden pixels {ex} {fid}", False, str(ex2))
                continue
            if hashlib.sha256(pix).hexdigest() == want[fid]:
                gh_hits += 1
cov("golden_hash_matches", gh_hits)
check("render PNG pixels reproduce tests/golden frame hashes",
      gh_seen > 0 and gh_hits == gh_seen,
      f"{gh_hits}/{gh_seen} golden frames decoded pixel-exact")

# --------------------------------------------------------------------------
# 8. argv contracts (sandbox: no real-golden writes, no stray dirs)
# --------------------------------------------------------------------------
section("8. argv contracts (sandbox)")


def setup_sandbox():
    if SB.exists():
        shutil.rmtree(SB)
    SB.mkdir(parents=True)
    for d in ("schema", "registry", "examples", "tools", "tests"):
        shutil.copytree(ROOT / d, SB / d,
                        ignore=shutil.ignore_patterns("__pycache__"))
    (SB / "build").mkdir()
    for b in (BIN, BIN_SAN):
        shutil.copy(b, SB / "build" / b.name)


setup_sandbox()
SO = [SB / "tools" / "arcforge_ref.py"]
SBIN = SB / "build" / "arcforge"
A = "examples/hero.iron_knight.json"

POS_CASES = [
    [], ["--update"], ["-x"], ["--foo"], ["--h"], ["--help"], ["-h"],
    ["--", A], [A, "--"], ["-5"], ["-"], [A, "b.json"],
    [A, "--update"], ["--up"], ["--up", A], [A, "--up"],
    ["--update=1"], [A, "--update=1"], ["__absent__.json"], ["."],
    ["--", "__absent__.json"], ["--u"], ["--upx"],
]
pb = 0
for sub in ("validate", "test", "golden", "sweep"):
    for args in POS_CASES:
        r1, o1 = pyrun([sub] + args, cwd=SB, tool=SO[0])
        r2, o2, _ = run([sub] + args, cwd=SB, binary=SBIN)
        if (r1, o1) == (r2, o2):
            cov("argv_cases")
            continue
        if help_known([sub] + args, r1, o1, r2, o2):
            known_count += 1
            continue
        pb += 1
        print(f"    MISMATCH {sub} {args}: py=({r1},{len(o1)}B) c=({r2},{len(o2)}B)")
check("validate/test/golden/sweep argv contracts", pb == 0,
      f"{len(POS_CASES) * 4} cases, {pb} unexpected")

RENDER_CASES = [
    [], [A], [A, "--out", "o1"], [A, "--out=o2"],
    [A, "--scale", "1"], [A, "--scale=2"], [A, "--scale", "-5"], [A, "--scale=-5"],
    [A, "--scale", "0"], [A, "--scale", "007"], [A, "--scale", "1_0"], [A, "--scale", "+8"],
    [A, "--scale", " 8 "], [A, "--scale", "x"], [A, "--scale", ""], [A, "--scale", "_1"],
    [A, "--scale", "1_"], [A, "--scale", "0x10"], [A, "--scale", "8.0"], [A, "--scale", "1e3"],
    [A, "--scale"], [A, "--scale", "-x"], [A, "--scale", "-"], [A, "--scale", "-.5"],
    [A, "--scale", "-5."], [A, "--scale", "-1_0"],
    [A, "--out"], [A, "--out", "-x"], [A, "--out", "--"], [A, "--out", "-5"],
    [A, "--out", ""], [A, "--out", "."], [A, "--out", "o3"], [A, "--out", "a//b"],
    [A, "--out", "/tmp/opencode/m43_out4"], [A, "--out", ".."], [A, "--out", "out/.."],
    [A, "b.json"], ["b.json", A], ["-5"], [A, "-5"], [A, "-"], ["-"],
    ["--", A], [A, "--"], [A, "--", "--out"], ["--", "--unknown"],
    [A, "--unknown"], [A, "--s", "3"], [A, "--sc", "2"], [A, "--h"],
    [A, "--help"], [A, "-h"], [A, "--help=1"],
    [A, "--scale", "3", "--scale", "4"],
    [A, "--out", "o5", "--out", "o6"],
    ["--scale", "3", "--", A], [A, "--scale=3", "--out=o8"],
    str(ROOT / "__absent__.json"), str(ROOT / "tests" / "invalid"),
]
# run in a scratch cwd with an absolute asset path: the --out edge cases
# ("" / "." / ".." / "a//b") would otherwise scatter directories in the repo
AB = str(ROOT / A)
rb = 0
SCRATCH.mkdir(parents=True, exist_ok=True)
for args in RENDER_CASES:
    a = [AB if x == A else x for x in args]
    r1, o1 = pyrun(["render"] + a, cwd=SCRATCH)
    py_out = tree(SCRATCH / "out")
    clean_scratch()
    r2, o2, _ = run(["render"] + a, cwd=SCRATCH)
    c_out = tree(SCRATCH / "out")
    clean_scratch()
    if (r1, o1) == (r2, o2) and set(py_out) == set(c_out):
        cov("argv_cases")
        continue
    if help_known(["render"] + args, r1, o1, r2, o2):
        known_count += 1
        print(f"    --- KNOWN render {args}: argparse help vs C usage")
        continue
    rb += 1
    print(f"    MISMATCH render {args}: py=({r1},{len(o1)}B,{sorted(py_out)[:4]}) "
          f"c=({r2},{len(o2)}B,{sorted(c_out)[:4]})")
check("render argv contracts", rb == 0,
      f"{len(RENDER_CASES)} cases in a scratch cwd, {rb} unexpected")

# --------------------------------------------------------------------------
# 9. two-run determinism
# --------------------------------------------------------------------------
section("9. two-run determinism")
det = 0
DET = [("render", ["render", "examples/hero.iron_knight.json"]),
       ("sweep", ["sweep", "registry/archetypes/humanoid_side.archetype.json"]),
       ("lint", ["lint"]),
       ("list", ["list"]),
       ("describe", ["describe", "recipe", "energy_sword"]),
       ("golden", ["golden", "examples/hero.iron_knight.json"])]
for cmd, args in DET:
    rc1, o1, _ = run(args)
    d1 = snapshot(f"det1_{cmd}")
    rc2, o2, _ = run(args)
    d2 = snapshot(f"det2_{cmd}")
    same = (rc1, o1) == (rc2, o2)
    # byte-identical including PNG framing (the C writer is deterministic)
    ok = compare_trees(f"{cmd} determinism (out/, PNG bytes included)",
                       d1, d2, bytes_png=True)
    det += same and ok
    check(f"{cmd} twice-run determinism", same)
check("determinism coverage", det == len(DET), f"{det}/{len(DET)}")

# --------------------------------------------------------------------------
# 10. differential fuzz, fixed seed list
# --------------------------------------------------------------------------
section("10. differential fuzz (fixed seeds)")
SEEDS = [1, 7, 29, 101, 4093, 65537]
BASE_DOC = json.loads((ROOT / "examples" / "knight.blue.json").read_text())
STYLES = ["shaded_15", "shaded_15", "shaded_15", "arcade_16",
          "platformer_24", "shaded_15", "arcade_16_mint", "no_such_style"]
CANVASES = [96, 64, 128, 96, 96, 48, 96, 128]


def gen(seed):
    """One asset document per seed: deterministic (the seed IS the
    randomness -- no wall clock, no unseeded random)."""
    x = (seed * 2654435761 + 40503) % (1 << 32)

    def nxt(m):
        nonlocal x
        x = (x * 1103515245 + 12345) % (1 << 31)
        return x % m

    d = json.loads(json.dumps(BASE_DOC))
    d["asset"]["id"] = f"fuzz_{seed}"
    d["asset"]["version"] = f"0.{nxt(9)}.{nxt(9)}"
    d["style_pack"] = STYLES[nxt(len(STYLES))]
    side = CANVASES[nxt(len(CANVASES))]
    d["target"]["canvas"] = [side, side]
    for t in d["tests"]:
        if t.get("assert") == "dimensions":
            t["expected"] = [side, side]
        elif t.get("assert") == "palette_size":
            t["max"] = [8, 15, 16, 24][nxt(4)]
        elif t.get("assert") == "silhouette_area":
            t["min"], t["max"] = [0.0, 0.05][nxt(2)], [0.5, 0.9][nxt(2)]
        elif t.get("assert") == "frame_count":
            t["max"] = [1, 4, 18][nxt(3)]
    if nxt(3) == 0:                       # drop animations (frame_count)
        keys = list(d["animations"])
        keep = [k for k in keys if nxt(3)]
        if keep:
            d["animations"] = {k: d["animations"][k] for k in keep}
    d["archetype"]["params"]["team_ramp"] = ["blue", "red", "green"][nxt(3)]
    if nxt(4) == 0:                       # an unknown field -> E_UNKNOWN_FIELD
        d["fuzz_unknown_field"] = nxt(5)
    if nxt(5) == 0 and len(d["tests"]) > 1:
        del d["tests"][nxt(len(d["tests"]))]
    if nxt(6) == 0:                       # a bogus assert name -> E_*
        d["tests"].append({"assert": "fuzz_not_a_real_assert", "min": 0})
    return d


(FZ := SB / "fuzz").mkdir(exist_ok=True)
fz_match = fz_total = 0
for seed in SEEDS:
    rel = f"fuzz/fuzz_{seed}.json"
    (SB / rel).write_text(json.dumps(gen(seed), indent=2) + "\n")
    for cmd in ("validate", "test", "golden", "render"):
        r1, o1 = pyrun([cmd, rel], cwd=SB, tool=SO[0])
        py_t = snapshot("fz_py", SB)
        r2, o2, err = run([cmd, rel], cwd=SB, binary=SBIN)
        c_t = snapshot("fz_c", SB)
        ok = (r1, o1) == (r2, o2) and b"AddressSanitizer" not in err
        if cmd == "render":
            trees = compare_trees(f"fuzz {seed} render out/", py_t, c_t)
            fz_total += 2
            fz_match += int(ok) + int(trees)
        else:
            trees = tree(py_t) == tree(c_t)
            fz_total += 1
            fz_match += int(ok and trees)
        E_CODES.update(c.decode() for c in re.findall(rb'"code": "(E_[A-Z_]+)"', o1))
        if not ok:
            check(f"fuzz seed={seed} {cmd}", False,
                  f"py=({r1},{len(o1)}B) c=({r2},{len(o2)}B)")
        cov("fuzz_assets" if cmd == "validate" else "fuzz_runs")
check("fixed-seed differential fuzz", fz_match == fz_total,
      f"{len(SEEDS)} seeds x 4 commands (+render trees): "
      f"{fz_match}/{fz_total} identical")

# --------------------------------------------------------------------------
# 11. golden --update (sandbox only)
# --------------------------------------------------------------------------
section("11. golden --update (sandbox)")
u_ok = 0
for rel in CORPUS:
    r1, o1 = pyrun(["golden", rel, "--update"], cwd=SB, tool=SO[0])
    r2, o2, err = run(["golden", rel, "--update"], cwd=SB, binary=SBIN)
    if (r1, o1) == (r2, o2) and b"AddressSanitizer" not in err:
        u_ok += 1
    else:
        check(f"golden --update {rel}", False,
              f"py=({r1},{len(o1)}B) c=({r2},{len(o2)}B)")
check("golden --update corpus (sandbox)", u_ok == len(CORPUS),
      f"{u_ok}/{len(CORPUS)} byte-identical, "
      f"written={len(list((SB / 'tests' / 'golden').glob('*.json')))} files")
# the real goldens are untouched
p = subprocess.run(["git", "diff", "--stat", "--", "tests/golden", "tests/roms"],
                   cwd=str(ROOT.parent), capture_output=True)
p2 = subprocess.run(["git", "status", "--porcelain", "--", "tests/golden", "tests/roms"],
                    cwd=str(ROOT.parent), capture_output=True)
check("the real tests/golden + tests/roms are untouched",
      p.stdout == b"" and p2.stdout == b"",
      (p.stdout + p2.stdout).decode(errors="replace")[:200])

# --------------------------------------------------------------------------
# 12. coverage
# --------------------------------------------------------------------------
section("12. coverage")
stats = json.loads(LINT_PY).get("stats", {})
codes = sorted(set(c.decode() for c in re.findall(rb'"code": "([A-Z_]+)"', LINT_PY)))
check("lint report diagnostics", "W_CLIPPED" in codes, str(codes))
# CARD ART-T: 15 = 14 tracked archetypes + registry/archetypes/
# fighter_top.archetype.json, the card's supplied Tier 2 body plan. The
# snapshot exists to catch silent registry growth, so it moves with the
# card that adds the archetype (and only with that).  ART-T2 route B
# adds enemy_top.archetype.json -> 16.
# Re-pinned with registry/recipes/ships/bow (first-parts-vocabulary 3.5):
# a new recipe file legitimately moves `recipes`, and this gate exists to
# force that change to be seen rather than to forbid it.
# Re-pinned again with registry/styles/arcade_16_drawn_{red,green}_kid
# (kid2ship --colour drawn): each drawing's measured body colour is
# written out as a real style pack, so `styles` moves 8 -> 10. The two
# packs are generated, but they are registry content like any other.
check("lint stats (archetypes, recipes, styles)",
      (stats.get("archetypes"), stats.get("recipes"), stats.get("styles"))
      == (16, 25, 10),
      str({k: stats.get(k) for k in ("archetypes", "recipes", "styles")}))
check("lint sweeps 5 sized archetypes", len(stats.get("sweep", {})) == 5,
      str(sorted(stats.get("sweep", {}))))
check("coverage: sweep cases", COV.get("sweep_pass", 0) >= 3
      and COV.get("sweep_fail", 0) >= 4,
      f"{COV.get('sweep_pass', 0)} pass / {COV.get('sweep_fail', 0)} fail")
check("coverage: fuzz assets", COV.get("fuzz_assets", 0) >= 6,
      f"{COV.get('fuzz_assets', 0)} generated assets from {len(SEEDS)} seeds, "
      f"{COV.get('fuzz_runs', 0)} command runs")
check("coverage: argv cases", COV.get("argv_cases", 0) >= 100,
      f"{COV.get('argv_cases', 0)}")
check("coverage: golden frame hashes from pixels",
      COV.get("golden_hash_matches", 0) >= 30,
      f"{COV.get('golden_hash_matches', 0)}")
check("coverage: distinct E_* codes across the corpus",
      len(E_CODES) >= 6, f"{len(E_CODES)}: {sorted(E_CODES)[:8]}")
check("known divergences are counted, not silent", known_count >= 12,
      f"{known_count} KNOWN(help) cases")
# M4.3's stray check vs the ambient-world card (HEAD afb9da9): the
# documented, gitignored `out/` at the REPO ROOT is now a first-class
# directory -- root `make check` itself regenerates out/rainy_village-4107
# (test-rainy-village depends on it), so its mere existence is not a
# stray. `arcforge/out` and every hero.*/-x* name remain forbidden on
# both sides (docs/experiments/ambient-out-vs-m43-hygiene.md).
check("no stray directories in the repo root or arcforge/",
      not (ROOT / "out").exists()
      and not list(ROOT.parent.glob("hero.*"))
      and not list(ROOT.parent.glob("-x*"))
      and not list(ROOT.glob("hero.*")) and not list(ROOT.glob("-x*")),
      str(sorted(p.name for p in ROOT.parent.iterdir()
                 if p.name.startswith(("hero.", "-x")))))

print(f"\n{'ALL GREEN' if not fails else f'{fails} FAILURES'} "
      f"({time.time() - t0:.1f} s, {known_count} KNOWN divergences)")
sys.exit(1 if fails else 0)
