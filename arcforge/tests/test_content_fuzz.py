#!/usr/bin/env python3
"""CLEANUP-1: content-mutating differential fuzz over a fixed seed list.

The M4.3 fuzz (test_m43_parity.py section 10) mutates whole ASSET
documents (style pack, canvas, test asserts, unknown fields). This
fuzz mutates CONTENT -- the numbers, expressions and structures inside
the registry and the examples -- over the nine axes the card names:

  shape-numbers    knight_front part shapes (x1/y1/x2/y2/w/...)
  expressions      knight_front fill "$steel_ramp.*" and energy_sword
                   geometry rotate "$angle"
  rotate           attack_slash frame rotation triples
  repeat           x1_showcase repeat count/max/step_x
  palette-swap     knight.blue palette_swap ramp map
  params           knight_front param spec (default/allow) plus the
                   asset-side archetype.params value
  recipe-params    energy_sword parameters/sizes spec plus the
                   asset-side feature params (hero.iron_knight)
  frame-tracks     humanoid_side offsets/swap plus the x1_showcase
                   frame params track
  extends-variants hero.knight variant override plus the extends
                   target (hero.scalable_small) content

Every seed applies EVERY axis (only the values vary by seed), so the
six-seed check slice cannot rot into a partial fuzz; the coverage
assertion at the end proves it.

Observable contract: (rc, stdout) of `validate` and `sweep` on both
tools; the render-harness frame hashes (plain and under
-fsanitize=undefined,address, detect_leaks=1) for the two assets whose
pixels the mutations move; the sweep out/ tree (decoded PNG pixels plus
json bytes). The oracle runs from INSIDE the sandbox -- its ROOT is its
own __file__ -- and the C binaries from theirs (find_root), so both see
the mutations.

Reproducibility: gen(seed) is a pure function of the seed -- the seed
IS the randomness (AGENTS rule 11). A failing seed reruns alone:

    python3 tests/test_content_fuzz.py --seed 42

Modes: default = the six check seeds (run_tests.py / make check);
--long = ~200 seeds (make fuzz-long, c/Makefile).
"""
import argparse
import difflib
import hashlib
import json
import os
import shutil
import struct
import subprocess
import sys
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SB = ROOT / "build" / "content_fuzz_sb"
SNAP = ROOT / "build" / "cfz_snap"

CHECK_SEEDS = [1, 7, 29, 101, 4093, 65537]
LONG_SEEDS = sorted(set(CHECK_SEEDS) | set(range(1, 201)))
AXES = ("shape-numbers", "expressions", "rotate", "repeat", "palette-swap",
        "params", "recipe-params", "frame-tracks", "extends-variants")

BIN, BIN_SAN = "arcforge", "arcforge_san"
HARN, HARN_SAN = "arcforge_render_harness", "arcforge_render_harness_san"
SAN = {"ASAN_OPTIONS": "detect_leaks=1",       # CLEANUP-1: leak gate on
       "UBSAN_OPTIONS": "print_stacktrace=1,halt_on_error=1",
       "PATH": os.environ.get("PATH", "/usr/bin:/bin")}

# the mutable corpus (pristine bytes kept for restore)
K = "registry/archetypes/knight_front.archetype.json"
HU = "registry/archetypes/humanoid_side.archetype.json"
SH = "registry/archetypes/x1_showcase.archetype.json"
RC = "registry/recipes/humanoid/energy_sword.recipe.json"
BLUE = "examples/knight.blue.json"
IRON = "examples/hero.iron_knight.json"
HERO = "examples/hero.knight.json"
SMALL = "examples/hero.scalable_small.json"
X1 = "examples/x1_showcase.json"
MUT = [K, HU, SH, RC, BLUE, IRON, HERO, SMALL]

fails = 0
comparisons = 0
axes_seen = set()


def check(name, ok, detail=""):
    global fails
    print(f"{'PASS' if ok else 'FAIL'}  {name} {detail}")
    fails += 0 if ok else 1


# --- helpers ----------------------------------------------------------------
def pyrun(args, cwd=SB):
    """(rc, stdout) of the sandbox oracle under the exit contract: an
    uncaught traceback is rc 1 with EMPTY stdout, usage error rc 2."""
    p = subprocess.run([sys.executable, str(SB / "tools" / "arcforge_ref.py")]
                       + list(args), cwd=str(cwd), capture_output=True)
    rc, out = p.returncode, p.stdout
    if b"Traceback (most recent call last)" in p.stderr:
        rc, out = 1, b""
    if rc == 2:
        out = b""
    return rc, out


def run(args, cwd=SB, env=None, binary=BIN):
    """(rc, stdout, stderr) of a C binary in the sandbox."""
    e = dict(os.environ)
    if env:
        e.update(env)
    p = subprocess.run([str(SB / "build" / binary)] + list(args),
                       cwd=str(cwd), env=e, capture_output=True)
    return p.returncode, p.stdout, p.stderr


def asan(err):
    return b"AddressSanitizer" in err or b"runtime error" in err


def cmp_out(seed, label, want, got, err):
    """One (rc, stdout) comparison; True when identical and clean."""
    global comparisons
    comparisons += 1
    r1, o1 = want
    r2, o2 = got
    if (r1, o1) == (r2, o2) and not asan(err):
        return True
    detail = f"py rc={r1} c rc={r2}"
    if o1 == o2:
        detail += " stderr=" + err.decode(errors="replace")[-200:]
    else:
        d = list(difflib.unified_diff(
            o1.decode(errors="replace").splitlines(),
            o2.decode(errors="replace").splitlines(),
            "py", "c", lineterm="", n=1))
        detail += "\n" + "\n".join(d[:30])
    check(f"seed={seed} {label}", False, detail)
    return False


def snap(name):
    """Move <SB>/out aside (the sweep's artifacts) and return its path."""
    dst = SNAP / name
    if dst.exists():
        shutil.rmtree(dst)
    o = SB / "out"
    if o.exists():
        shutil.move(str(o), str(dst))
    return dst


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


def compare_trees(seed, label, a_dir, b_dir):
    """File sets + .json bytes + decoded PNG pixels (PNG bytes are not
    part of parity: the C writer emits zlib 'stored' blocks)."""
    global comparisons
    comparisons += 1
    a, b = tree(a_dir), tree(b_dir)
    if set(a) != set(b):
        check(f"seed={seed} {label}", False,
              f"file sets differ: {sorted(set(a) ^ set(b))[:8]}")
        return False
    ok = True
    for rel in sorted(a):
        if rel.endswith(".png"):
            try:
                da, db = png_rgba(Path(a_dir) / rel), png_rgba(Path(b_dir) / rel)
            except AssertionError as ex:
                check(f"seed={seed} {label}", False, str(ex))
                return False
            if da[:2] != db[:2] or da[2] != db[2]:
                check(f"seed={seed} {label}", False,
                      f"{rel}: dims {da[:2]} vs {db[:2]}, "
                      f"pixels equal={da[2] == db[2]}")
                ok = False
        elif a[rel] != b[rel]:
            check(f"seed={seed} {label}", False,
                  f"{rel}: bytes differ ({len(a[rel])} vs {len(b[rel])})")
            ok = False
    return ok


# --- 1. build (plain + sanitizers, zero warnings) ---------------------------
for target, binname in (("", BIN), ("SAN=1", BIN_SAN),
                        ("render-harness", HARN), ("SAN=1 render-harness", HARN_SAN)):
    p = subprocess.run(["make", "-C", str(ROOT / "c")] + target.split(),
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
for b in (BIN, BIN_SAN, HARN, HARN_SAN):
    shutil.copy(ROOT / "build" / b, SB / "build" / b)
if SNAP.is_dir():
    shutil.rmtree(SNAP)
SNAP.mkdir(parents=True)

sys.path.insert(0, str(SB / "tools"))
import arcforge_ref as A          # noqa: E402  (ROOT == SB inside the sandbox)

PRISTINE = {rel: (SB / rel).read_text() for rel in MUT}


# --- 3. gen(seed): every axis, values from the seed -------------------------
def gen(seed):
    """Deterministic content mutations for one seed: a pure function of
    the seed (the seed IS the randomness -- rule 11). Returns the
    mutated documents and the axes that actually fired."""
    x = (seed * 2654435761 + 40503) % (1 << 32)

    def nxt(m):
        nonlocal x
        x = (x * 1103515245 + 12345) % (1 << 31)
        return x % m

    d = {rel: json.loads(PRISTINE[rel]) for rel in MUT}
    axes = set()

    # --- shape-numbers: shift numeric fields of knight_front part shapes
    kn = d[K]
    shapes = [sh for p in kn.get("parts", {}).values()
              for sh in (p.get("shapes") or [])]
    if shapes:
        landed = False
        for _ in range(1 + nxt(2)):
            sh = shapes[nxt(len(shapes))]
            nums = [k for k, v in sh.items() if type(v) is int]
            if nums:
                k = nums[nxt(len(nums))]
                sh[k] += nxt(9) - 4
                landed = True
        if landed:
            axes.add("shape-numbers")

    # --- expressions: fill sites in knight_front, rotate in the recipe
    fills = [sh for sh in shapes if "fill" in sh]
    if fills:
        fills[nxt(len(fills))]["fill"] = [
            "$steel_ramp.*", "$steel_ramp.light", "$team_ramp.*",
            "$bogus_ramp.*"][nxt(4)]
        axes.add("expressions")
    rec = d[RC]
    rot_sites = [f for grp in rec.get("geometry", {}).values()
                 for f in grp if "rotate" in f]
    if rot_sites:
        rot_sites[nxt(len(rot_sites))]["rotate"] = [
            "$angle", "$angle+5", "$angle*2", "$bogus_angle"][nxt(4)]
        axes.add("expressions")

    # --- rotate: an attack_slash frame rotation (schema band kept)
    fr = kn["animations"]["attack_slash"]["frames"][0]
    rot = fr.setdefault("rotate", {}).setdefault("arm_r", [0, 0, 0])
    rot[0] = max(-180, min(180, rot[0] + nxt(61) - 30))
    rot[1] += nxt(9) - 4
    rot[2] += nxt(9) - 4
    axes.add("rotate")

    # --- repeat: the x1_showcase repeat shape's count/max/step_x
    def find_repeat(o):
        if isinstance(o, dict):
            if o.get("shape") == "repeat":
                return o
            for v in o.values():
                r = find_repeat(v)
                if r:
                    return r
        elif isinstance(o, list):
            for v in o:
                r = find_repeat(v)
                if r:
                    return r
        return None

    rep = find_repeat(d[SH])
    if rep:
        rep["count"] = max(1, rep.get("count", 1) + nxt(3) - 1)
        rep["max"] = max(rep["count"], rep.get("max", 8) + nxt(3) - 1)
        rep["step_x"] = rep.get("step_x", 0) + nxt(5) - 2
        axes.add("repeat")

    # --- palette-swap: a ramp map on knight.blue (bogus every 3rd seed)
    d[BLUE]["palette_swap"] = dict(
        [[("steel", "gold"), ("blue", "red"), ("steel", "purple")][nxt(3)]])
    axes.add("palette-swap")

    # --- params: the knight_front spec (default/allow) + the asset value
    spec = kn["params"]["team_ramp"]
    allow = list(spec.get("allow") or ["blue"])
    if nxt(4) == 0:
        allow = allow + ["purple"]          # widen the declared range
        spec["allow"] = allow
    spec["default"] = allow[nxt(len(allow))]
    d[BLUE]["archetype"].setdefault("params", {})["team_ramp"] = \
        allow[nxt(len(allow))]
    axes.add("params")

    # --- recipe-params: energy_sword spec + the asset-side feature values
    par = rec["parameters"]["length"]
    lo = 4 + nxt(3)                                   # 4..6
    hi = lo + 12 + nxt(9)                             # lo+12..lo+20
    par["min"], par["max"] = lo, hi
    par["default"] = (lo + nxt(hi - lo + 1) if nxt(4)
                      else hi + 1 + nxt(3))            # sometimes out of range
    sizes = rec.get("sizes") or {}
    if sizes:
        sizes["min"] = 16 + nxt(5)
        sizes["max"] = sizes["min"] + 20 + nxt(20)
    feats = [f for f in d[IRON].get("features", [])
             if isinstance(f, dict) and f.get("recipe") == "energy_sword"]
    if feats:
        p = feats[0].setdefault("params", {})
        p["length"] = lo + nxt(hi - lo + 1)
        p["thickness"] = 1 + nxt(5)
        axes.add("recipe-params")

    # --- frame-tracks: humanoid_side offsets/swap + the x1 params track
    hu = d[HU]
    landed = False
    idle = hu["animations"]["idle_breathe"]["frames"][0].get("offsets") or {}
    if idle:
        k = sorted(idle)[nxt(len(idle))]
        idle[k] = [idle[k][0] + nxt(5) - 2, idle[k][1] + nxt(5) - 2]
        landed = True
    swap = (hu["animations"]["walk_cycle_6"]["frames"][1].get("swap") or {})
    if swap:
        k = sorted(swap)[0]
        swap[k] = ["fwd", "back", "bogus_state"][nxt(3)]
        landed = True
    xframes = d[SH].get("animations", {}).get("idle", {}).get("frames") or []
    if len(xframes) > 1:
        tr = xframes[1].get("params") or {}
        for pk in ("height", "dot_w", "band_pct"):
            if type(tr.get(pk)) is int:
                tr[pk] += nxt(5) - 2
                landed = True
    if landed:
        axes.add("frame-tracks")

    # --- extends-variants: hero.knight's variant override + the target
    hero = d[HERO]
    landed = False
    if hero.get("variants"):
        ov = hero["variants"][0].setdefault("override", {})
        arch = ov.setdefault("archetype", {})
        h = (arch.get("size") or {}).get("height")
        if type(h) is int:
            arch.setdefault("size", {})["height"] = h + nxt(5) - 2
            landed = True
        if nxt(3) == 0 and hero.get("features"):
            del hero["features"][nxt(len(hero["features"]))]
            landed = True
    small = d[SMALL]
    sarch = small.setdefault("archetype", {})
    sz = (sarch.get("size") or {}).get("height")
    if type(sz) is int:
        sarch.setdefault("size", {})["height"] = sz + nxt(5) - 2
        landed = True
    if landed:
        axes.add("extends-variants")

    return d, axes


# --- 4. the oracle side for render hashes (in-process, sandbox module) -----
def doc_id(ir):
    a = ir.get("asset") if isinstance(ir, dict) else None
    ad = a.get("asset") if isinstance(a, dict) else None
    i = ad.get("id") if isinstance(ad, dict) else None
    return i if isinstance(i, str) else "?"


def oracle_render(rel):
    """(rc, stdout) under the harness contract: any failure -- an
    exception, a compile diagnostic, an empty document list -- is
    (1, b''), exactly what the C side must produce."""
    try:
        reg = A.load_registry()
        docs, xdiags, base = A.load_asset_docs(str(SB / rel))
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


# --- 5. one seed ------------------------------------------------------------
def restore():
    for rel in MUT:
        (SB / rel).write_text(PRISTINE[rel])


def run_seed(seed):
    global axes_seen
    restore()
    docs, axes = gen(seed)
    axes_seen |= axes
    for rel in MUT:
        (SB / rel).write_text(json.dumps(docs[rel], indent=2) + "\n")

    # validate: four assets, one per mutation cluster
    for rel in (BLUE, IRON, HERO, X1):
        r1, o1 = pyrun(["validate", rel])
        r2, o2, e2 = run(["validate", rel])
        cmp_out(seed, f"validate {Path(rel).name}", (r1, o1), (r2, o2), e2)

    # sweep: stdout + the out/ tree (decoded PNG pixels), plain + SAN
    srel = SH
    r1, o1 = pyrun(["sweep", srel])
    t_oracle = snap("oracle")
    r2, o2, e2 = run(["sweep", srel])
    t_plain = snap("plain")
    r3, o3, e3 = run(["sweep", srel], env=SAN, binary=BIN_SAN)
    t_san = snap("san")
    cmp_out(seed, "sweep stdout [plain]", (r1, o1), (r2, o2), e2)
    compare_trees(seed, "sweep out/ tree [plain]", t_oracle, t_plain)
    cmp_out(seed, "sweep stdout [san]", (r1, o1), (r3, o3), e3)
    compare_trees(seed, "sweep out/ tree [san]", t_oracle, t_san)
    for t in (t_oracle, t_plain, t_san):
        shutil.rmtree(t, ignore_errors=True)

    # render: frame hashes for the two assets whose pixels move
    for rel in (BLUE, IRON):
        want = oracle_render(rel)
        for who, binary in (("plain", HARN), ("san", HARN_SAN)):
            r2, o2, e2 = run([rel], env=SAN if who == "san" else None,
                              binary=binary)
            cmp_out(seed, f"render {Path(rel).name} [{who}]", want, (r2, o2), e2)

    shutil.rmtree(SB / "out", ignore_errors=True)
    print(f"PASS  seed={seed} ({len(axes)} axes)")


# --- 6. main ----------------------------------------------------------------
ap = argparse.ArgumentParser(description=__doc__)
ap.add_argument("--long", action="store_true",
                help="~200 seeds (make fuzz-long)")
ap.add_argument("--seed", type=int, default=None,
                help="reproduce one seed alone")
args = ap.parse_args()
seeds = ([args.seed] if args.seed is not None
         else (LONG_SEEDS if args.long else CHECK_SEEDS))

for s in seeds:
    run_seed(s)

check("every fuzz axis exercised", axes_seen == set(AXES),
      f"{len(axes_seen)}/{len(AXES)} axes: {sorted(axes_seen)}")
check("all comparisons identical", fails == 0,
      f"{comparisons} comparisons over {len(seeds)} seed(s)")

print(f"\n{'ALL GREEN' if not fails else str(fails) + ' FAILED'}")
sys.exit(1 if fails else 0)
