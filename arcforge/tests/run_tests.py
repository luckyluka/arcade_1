#!/usr/bin/env python3
"""Run the whole suite: registry lint, example assertions, golden hashes, negative fixtures."""
import json, subprocess, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
TOOL = [sys.executable, str(ROOT / "tools" / "arcforge_ref.py")]
fails = 0

def run(*args):
    p = subprocess.run(TOOL + list(args), capture_output=True, text=True)
    try:
        return p.returncode, json.loads(p.stdout)
    except json.JSONDecodeError:
        return p.returncode, {"status": "FAIL", "diagnostics": [{"code": "E_TOOL", "severity": "error", "path": "/", "message": p.stderr[-400:]}]}

def check(name, ok, detail=""):
    global fails
    print(f"{'PASS' if ok else 'FAIL'}  {name} {detail}")
    fails += 0 if ok else 1

# L1: the humanoid front pilot and fixed-seed combination gates.
p = subprocess.run([sys.executable, str(ROOT / "tests" / "test_l1_pilot.py")],
                   capture_output=True, text=True)
check("L1 humanoid front pilot (CARD-L1)", p.returncode == 0,
      "" if p.returncode == 0 else (p.stdout + p.stderr)[-600:])

# CARD ART-T: the silhouette fidelity metric (reference picture -> render).
p = subprocess.run([sys.executable, str(ROOT / "tests" / "test_sprite_fidelity.py")],
                   capture_output=True, text=True)
detail = "" if p.returncode == 0 else \
    "\n".join(l for l in p.stdout.splitlines() if l.startswith("FAIL"))[:900] \
    or (p.stdout + p.stderr)[-600:]
check("sprite fidelity metric (ART-T)", p.returncode == 0, detail)

# CARD ART-T task 2: one Tier 2 golden in the fast gate (the rest run in
# `make check-slow`, same split as L1's library goldens).
p = subprocess.run([sys.executable, str(ROOT / "tests" / "test_art_t_tier2.py")],
                   capture_output=True, text=True)
detail = "" if p.returncode == 0 else \
    "\n".join(l for l in p.stdout.splitlines() if l.startswith("FAIL"))[:900] \
    or (p.stdout + p.stderr)[-600:]
check("tier2 fighter_top golden, fast half (ART-T)", p.returncode == 0, detail)

# CARD ART-T task 3: the Tier 1 automatic import (reference -> .px).
p = subprocess.run([sys.executable, str(ROOT / "tests" / "test_art_t_tier1.py")],
                   capture_output=True, text=True)
detail = "" if p.returncode == 0 else \
    "\n".join(l for l in p.stdout.splitlines() if l.startswith("FAIL"))[:900] \
    or (p.stdout + p.stderr)[-600:]
check("tier1 reference import (ART-T)", p.returncode == 0, detail)

# CARD ART-T2-lite: the fighter_top idle clip is fixed, so all four
# ships must pass `test` (rc 0) from both the C CLI and the oracle.
p = subprocess.run([sys.executable,
                    str(ROOT / "tests" / "test_art_t_tier2_clip.py")],
                   capture_output=True, text=True)
detail = "" if p.returncode == 0 else \
    "\n".join(l for l in p.stdout.splitlines() if l.startswith("FAIL"))[:900] \
    or (p.stdout + p.stderr)[-600:]
check("tier2 ships pass `test`, no clipping (ART-T2-lite)",
      p.returncode == 0, detail)

rc, r = run("lint")
check("registry lint", r["status"] == "PASS", "" if r["status"] == "PASS" else json.dumps(r["diagnostics"])[:300])
for ex in sorted((ROOT / "examples").glob("*.json")):
    rc, r = run("test", ex)
    check(f"example assertions ({ex.name})", r["status"] == "PASS",
          "" if r["status"] == "PASS" else json.dumps(r["diagnostics"])[:300])
    if ex.name.startswith("library_humanoid_"):
        continue
    rc, r = run("golden", ex)
    check(f"example golden hashes ({ex.name})", r["status"] == "PASS",
          "" if r["status"] == "PASS" else json.dumps(r["diagnostics"])[:300])
exp = json.loads((ROOT / "tests/invalid/expectations.json").read_text())
for name, spec in exp.items():
    if isinstance(spec, list):
        # legacy form: run `validate`, match the exact error set
        rc, r = run("validate", str(ROOT / "tests/invalid" / f"{name}.json"))
        got = sorted({d["code"] for d in r["diagnostics"] if d["severity"] == "error"})
        check(f"invalid/{name}", r["status"] == "FAIL" and got == sorted(spec), f"expected {spec} got {got}")
        continue
    # object form: {"run": "validate"|"test"|"sweep"|"patch", "errors": [...], "warnings": [...]}
    run_kind = spec.get("run", "validate")
    if run_kind == "patch":
        # M5.1: `patch ASSET PATCHFILE` -- the fixtures live in invalid/patch/
        # (a subdirectory: the corpus globs over invalid/*.json stay flat).
        args = ("patch", str(ROOT / "tests/invalid/patch" / "base.json"),
                str(ROOT / "tests/invalid/patch" / f"{name}.patch.json"))
    else:
        fname = f"{name}.archetype.json" if run_kind == "sweep" else f"{name}.json"
        args = (run_kind, str(ROOT / "tests/invalid" / fname))
    rc, r = run(*args)
    got_e = sorted({d["code"] for d in r["diagnostics"] if d["severity"] == "error"})
    got_w = sorted({d["code"] for d in r["diagnostics"] if d["severity"] == "warning"})
    want_e, want_w = sorted(spec.get("errors", [])), sorted(spec.get("warnings", []))
    status_ok = (r["status"] == "FAIL") == bool(want_e)
    check(f"invalid/{name}", status_ok and got_e == want_e and got_w == want_w,
          f"expected errors {want_e} warnings {want_w}, got errors {got_e} warnings {got_w}")
# P0.1: E_SCHEMA/E_UNKNOWN_FIELD wording and ordering are ours, not the
# jsonschema library's -- the C compiler must reproduce them byte-for-byte.
p = subprocess.run([sys.executable, str(ROOT / "tests" / "test_schema_messages.py")],
                   capture_output=True, text=True)
check("schema diagnostics messages (P0.1)", p.returncode == 0,
      "" if p.returncode == 0 else (p.stdout + p.stderr)[-600:])
# P0.2: the pattern vocabulary is checked by hand (no regex engine in C).
p = subprocess.run([sys.executable, str(ROOT / "tests" / "test_pattern_vocab.py")],
                   capture_output=True, text=True)
check("pattern vocabulary (P0.2)", p.returncode == 0,
      "" if p.returncode == 0 else (p.stdout + p.stderr)[-600:])
# P0.3: int32 range at parse time and floor semantics for negatives.
p = subprocess.run([sys.executable, str(ROOT / "tests" / "test_int_range.py")],
                   capture_output=True, text=True)
check("integer range + floor semantics (P0.3)", p.returncode == 0,
      "" if p.returncode == 0 else (p.stdout + p.stderr)[-600:])
# P0.4: trig table artifacts stay byte-identical to the formula and the oracle.
p = subprocess.run([sys.executable, str(ROOT / "tests" / "test_trig_table.py")],
                   capture_output=True, text=True)
check("trig table artifacts (P0.4)", p.returncode == 0,
      "" if p.returncode == 0 else (p.stdout + p.stderr)[-600:])
# P0.5: JSON output format spec (docs/OUTPUT_FORMAT.md) vs reference writer.
p = subprocess.run([sys.executable, str(ROOT / "tests" / "test_output_format.py")],
                   capture_output=True, text=True)
check("JSON output format (P0.5)", p.returncode == 0,
      "" if p.returncode == 0 else (p.stdout + p.stderr)[-600:])
# P0.6: similarity spec — close() defaults and the 0.85 fix threshold.
p = subprocess.run([sys.executable, str(ROOT / "tests" / "test_similarity.py")],
                   capture_output=True, text=True)
check("similarity spec (P0.6)", p.returncode == 0,
      "" if p.returncode == 0 else (p.stdout + p.stderr)[-600:])
# P0.7: registry iteration order + no hash-order leakage in any report.
p = subprocess.run([sys.executable, str(ROOT / "tests" / "test_iteration_order.py")],
                   capture_output=True, text=True)
check("iteration order + hashseed determinism (P0.7)", p.returncode == 0,
      "" if p.returncode == 0 else (p.stdout + p.stderr)[-600:])
# M4.1a: bundled C JSON layer vs the Python oracle (vectors + corpus bytes).
p = subprocess.run([sys.executable, str(ROOT / "tests" / "test_c_json.py")],
                   capture_output=True, text=True)
check("C JSON layer parity (M4.1a)", p.returncode == 0,
      "" if p.returncode == 0 else (p.stdout + p.stderr)[-600:])
# M4.1b: table-driven C schema validator + registry loader vs the oracle.
p = subprocess.run([sys.executable, str(ROOT / "tests" / "test_schema_parity.py")],
                   capture_output=True, text=True)
check("C schema validator parity (M4.1b)", p.returncode == 0,
      "" if p.returncode == 0 else (p.stdout + p.stderr)[-600:])
# M4.1c: expression pipeline + the whole non-raster `validate` half vs the oracle.
for label, script in (("C expression parity (M4.1c)", "test_expr_parity.py"),
                      ("C validate parity (M4.1c)", "test_validate_parity.py")):
    p = subprocess.run([sys.executable, str(ROOT / "tests" / script)],
                       capture_output=True, text=True)
    detail = "" if p.returncode == 0 else \
        "\n".join(l for l in p.stdout.splitlines() if l.startswith("FAIL"))[:900] \
        or (p.stdout + p.stderr)[-600:]
    check(label, p.returncode == 0, detail)
# M4.2: drawables -> RGBA frames + frame SHA-256 hashes vs the oracle.
p = subprocess.run([sys.executable, str(ROOT / "tests" / "test_render_parity.py")],
                   capture_output=True, text=True)
detail = "" if p.returncode == 0 else \
    "\n".join(l for l in p.stdout.splitlines() if l.startswith("FAIL"))[:900] \
    or (p.stdout + p.stderr)[-600:]
check("C render parity (M4.2)", p.returncode == 0, detail)
# CLEANUP-1: the corrupted frame-track battery (reconstructed from the
# d150287 taxonomy -- the original ad-hoc script was never committed)
# and the content-mutating fuzz six-seed slice (make fuzz-long in c/
# Makefile runs ~200 seeds; a failing seed reruns via --seed N).
for label, script in (("corrupted frame-track battery (CLEANUP-1)",
                       "test_frame_battery.py"),
                      ("content-mutating fuzz (CLEANUP-1)",
                       "test_content_fuzz.py")):
    p = subprocess.run([sys.executable, str(ROOT / "tests" / script)],
                       capture_output=True, text=True)
    detail = "" if p.returncode == 0 else \
        "\n".join(l for l in p.stdout.splitlines() if l.startswith("FAIL"))[:900] \
        or (p.stdout + p.stderr)[-600:]
    check(label, p.returncode == 0, detail)
# M4.3: the full CLI -- render/test/golden/lint/sweep/list/describe -- plus
# the argv contracts, two-run determinism and the fixed-seed fuzz.
p = subprocess.run([sys.executable, str(ROOT / "tests" / "test_m43_parity.py")],
                   capture_output=True, text=True)
detail = "" if p.returncode == 0 else \
    "\n".join(l for l in p.stdout.splitlines() if l.startswith("FAIL"))[:900] \
    or (p.stdout + p.stderr)[-600:]
check("C full CLI parity + fuzz (M4.3)", p.returncode == 0, detail)
# M5.1: `patch` -- RFC 6902 apply -- differential byte-parity (plain + SAN).
p = subprocess.run([sys.executable, str(ROOT / "tests" / "test_m51_parity.py")],
                   capture_output=True, text=True)
detail = "" if p.returncode == 0 else \
    "\n".join(l for l in p.stdout.splitlines() if l.startswith("FAIL"))[:900] \
    or (p.stdout + p.stderr)[-600:]
check("C patch parity (M5.1)", p.returncode == 0, detail)
# M5.2: `arcforge mcp` -- JSON-RPC over stdio, handshake bytes, the error
# contract, every payload == the CLI's stdout, determinism, plain + SAN.
p = subprocess.run([sys.executable, str(ROOT / "tests" / "test_m52_mcp.py")],
                   capture_output=True, text=True)
detail = "" if p.returncode == 0 else \
    "\n".join(l for l in p.stdout.splitlines() if l.startswith("FAIL"))[:900] \
    or (p.stdout + p.stderr)[-600:]
check("C MCP server (M5.2)", p.returncode == 0, detail)
# M5.4: the packaged skill -- every `arcforge <cmd>` it names exists in
# both tools' usage (doc-consistency, cheap and deterministic).
p = subprocess.run([sys.executable, str(ROOT / "tests" / "test_m54_skill.py")],
                   capture_output=True, text=True)
detail = "" if p.returncode == 0 else \
    "\n".join(l for l in p.stdout.splitlines() if l.startswith("FAIL"))[:900] \
    or (p.stdout + p.stderr)[-600:]
check("skill doc-consistency (M5.4)", p.returncode == 0, detail)
# M5.5: `gen` -- the shipped asset generator: the spec'd PRNG three
# ways (header == vectors == Python == the C harness) and a differential
# against tools/gen_assets.py (stdout + JSON byte-identical, sheet by
# decoded pixels, determinism, sanitizers, the surface contract).
p = subprocess.run([sys.executable, str(ROOT / "tests" / "test_m55_gen.py")],
                   capture_output=True, text=True)
detail = "" if p.returncode == 0 else \
    "\n".join(l for l in p.stdout.splitlines() if l.startswith("FAIL"))[:900] \
    or (p.stdout + p.stderr)[-600:]
check("C gen differential + PRNG vectors (M5.5)", p.returncode == 0, detail)
# M5.2b: `arcforge mcp` safety -- path containment under the MCP root,
# the three size limits, and the model-facing error text (rule: payload
# == CLI stdout whenever stdout is non-empty, first stderr line
# otherwise). Plain + SAN + determinism, all inside this file.
p = subprocess.run([sys.executable,
                    str(ROOT / "tests" / "test_m52b_mcp_safety.py")],
                   capture_output=True, text=True)
detail = "" if p.returncode == 0 else \
    "\n".join(l for l in p.stdout.splitlines() if l.startswith("FAIL"))[:900] \
    or (p.stdout + p.stderr)[-600:]
check("C MCP safety (M5.2b)", p.returncode == 0, detail)
print(f"\n{'ALL GREEN' if not fails else str(fails) + ' FAILED'}")
sys.exit(1 if fails else 0)
