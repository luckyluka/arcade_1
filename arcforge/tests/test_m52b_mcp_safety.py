#!/usr/bin/env python3
"""M5.2b: `arcforge mcp` safety -- containment, size limits, error text.

`arcforge mcp` is driven by a model, so the three controls this card
adds are real controls, not hygiene:

  1. PATH CONTAINMENT -- the server resolves one root at startup
     (realpath of `--root DIR`, else of the cwd). Every path-typed
     argument marked in the COMMANDS[] table, and every derived write
     directory, must resolve inside it; symlinks are followed before
     the check. The plain CLI never sets a root (rule 8: the CLI
     differential stays byte-identical).
  2. SIZE LIMITS -- one named constant each for a request line (1 MiB),
     an input file read through a tool (4 MiB) and the text returned in
     a result (4 MiB). Nothing is ever truncated silently.
  3. ERROR TEXT -- every isError:true carries a short human reason.
     When the CLI produced stdout the bytes are verbatim (rule 8); only
     an EMPTY stdout falls back to the first line of stderr.

Parts:
  1. build both binaries (plain + sanitizers), zero warnings;
  2. a sandbox tree (root) plus a sibling directory OUTSIDE it, a
     scratch root under /tmp/opencode, symlinks and oversize fixtures;
  3. tools/list marks every path-typed argument `format: path`;
  4. the escape matrix: absolute outside, `..`, a symlinked directory,
     a symlinked file, an output directory outside, a not-yet-existing
     target whose parent is outside -- all refused, nothing written;
  5. positive control: the same tools with paths INSIDE the root succeed
     and are byte-identical to the CLI (plain, twice, and under SAN);
  6. size limits: oversize asset, oversize patch file, oversize output;
  7. request lines: just over 1 MiB, 50 MB, no newline until EOF --
     each answered with -32600 and the NEXT line still served;
  8. garbled / truncated / two-requests-in-one-write / blank lines;
  9. the error-text rule on empty stdout;
 10. `--root`: valid dir, missing dir, file instead of dir, and a
      scratch root that accepts absolute-inside paths while refusing
      relative ones and the derived write directories;
 11. two-run determinism + the whole suite replayed under arcforge_san
      with detect_leaks=1: zero warnings, byte-identical;
 12. the 50 MB line under `ulimit -v`: no abort;
 13. repository hygiene: the real tests/golden + tests/roms untouched,
      OUT still empty, no stray file anywhere.
"""
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPO = ROOT.parent
BIN = ROOT / "build" / "arcforge"
BIN_SAN = ROOT / "build" / "arcforge_san"
SAN = {"ASAN_OPTIONS": "detect_leaks=1",       # leak gate on every session
       "UBSAN_OPTIONS": "print_stacktrace=1,halt_on_error=1"}
SB = ROOT / "build" / "m52b_sb"           # the MCP root (cwd of the server)
OUT = ROOT / "build" / "m52b_outside"     # a sibling: outside the root
SCRATCH = Path("/tmp/opencode/m52b_scratch")

A = "examples/hero.iron_knight.json"
INV = "tests/invalid/duplicate_id.json"
PB = "tests/invalid/patch/base.json"
POK = "tests/invalid/patch/patch_ok_mixed.patch.json"
SW = "registry/archetypes/humanoid_front_scalable.archetype.json"

BIG = 5 << 20            # 5 MiB: over AF_MCP_MAX_FILE (4 MiB)
LINE = 1 << 20           # AF_MCP_MAX_LINE
FAR = 50 << 20           # far over the line limit

fails = 0
t0 = time.time()
_sec = [time.time()]


def check(name, ok, detail=""):
    global fails
    print(f"{'PASS' if ok else 'FAIL'}  {name} {detail}")
    fails += 0 if ok else 1


def section(title):
    now = time.time()
    print(f"--- {title} [{now - _sec[0]:.1f}s total, "
          f"{now - _sec[-1]:.1f}s section] ---")
    _sec.append(now)


def req(rid, method, params=None):
    m = {"jsonrpc": "2.0", "id": rid, "method": method}
    if params is not None:
        m["params"] = params
    return json.dumps(m, separators=(", ", ": ")).encode()


def ok(rid, result):
    return json.dumps({"jsonrpc": "2.0", "id": rid, "result": result},
                      separators=(", ", ": ")).encode()


def err(rid, code, message):
    return json.dumps({"jsonrpc": "2.0", "id": rid,
                       "error": {"code": code, "message": message}},
                      separators=(", ", ": ")).encode()


def cli(args, binary=None, env=None, cwd=SB):
    """(rc, stdout, stderr) of the plain CLI in the sandbox. The SANDBOX
    copy is the default: argv[0] is what af_find_root() reads, so it must
    be the sandbox binary or af_root() would point at the real repo."""
    binary = binary or (SB / "build" / "arcforge")
    e = dict(os.environ)
    if env:
        e.update(env)
    p = subprocess.run([str(binary)] + list(args), cwd=str(cwd),
                       capture_output=True, env=e)
    return p.returncode, p.stdout, p.stderr


def session(raw, binary=None, env=None, cwd=SB):
    """Feed exact stdin bytes to `arcforge mcp`, return
    (rc, [response line, ...], stderr)."""
    binary = binary or (SB / "build" / "arcforge")
    e = dict(os.environ)
    if env:
        e.update(env)
    p = subprocess.run([str(binary), "mcp"], cwd=str(cwd), input=raw,
                       capture_output=True, env=e)
    out = p.stdout.split(b"\n")
    if out and out[-1] == b"":
        out.pop()
    return p.returncode, out, p.stderr


def session3(raw, label, det=True):
    """The same transcript plain (twice when det), then under the
    sanitizers: determinism + byte-identical + zero warnings."""
    rc1, got1, _ = session(raw)
    check(f"{label}: exit 0", rc1 == 0, f"rc={rc1}")
    if det:
        rc2, got2, _ = session(raw)
        check(f"{label}: two-run determinism",
              rc2 == 0 and got2 == got1,
              f"rc={rc2} {len(got1)} vs {len(got2)} messages")
    rcs, gots, errs = session(raw, binary=SB / "build" / "arcforge_san",
                              env=SAN)
    bad = [k for k in (b"AddressSanitizer", b"LeakSanitizer",
                       b"runtime error") if k in errs]
    check(f"{label}: SAN clean + byte-identical",
          rcs == 0 and not bad and gots == got1,
          f"rc={rcs} warnings={len(bad)} {len(gots)} vs {len(got1)}")
    return got1


def compare(name, got, want):
    if got == want:
        check(name, True, f"{len(want)} messages")
        return
    if len(got) != len(want):
        check(name, False, f"{len(got)} responses vs {len(want)} expected")
        return
    for i, (g, w) in enumerate(zip(got, want)):
        if g != w:
            check(name, False,
                  f"line {i}: got {g[:200]!r} want {w[:200]!r}")
            return


def first_line(err):
    return err.split(b"\n", 1)[0].decode(errors="replace")


# ==========================================================================
# 1. build
# ==========================================================================
section("1. build (plain + sanitizers, zero warnings)")
for target, out in (("", BIN), ("SAN=1", BIN_SAN)):
    p = subprocess.run(["make"] + ([target] if target else []),
                       cwd=str(ROOT / "c"), capture_output=True, text=True)
    warn = [l for l in (p.stdout + p.stderr).splitlines() if "warning:" in l]
    check(f"build {out.name}", p.returncode == 0 and not warn,
          f"rc={p.returncode} warnings={len(warn)}")
    if warn:
        print("\n".join(warn[:10]))

# ==========================================================================
# 2. sandbox, outside directory, scratch root, fixtures
# ==========================================================================
section("2. sandbox + fixtures")
for d in (SB, OUT, SCRATCH):
    if d.exists():
        shutil.rmtree(d)
    d.mkdir(parents=True)
for d in ("schema", "registry", "examples", "tools", "tests"):
    shutil.copytree(ROOT / d, SB / d,
                    ignore=shutil.ignore_patterns("__pycache__"))
(SB / "build").mkdir()
for b in (BIN, BIN_SAN):
    shutil.copy(b, SB / "build" / b.name)

# symlinks inside the root that point OUT of it: the escape test
(SB / "link_dir").symlink_to(os.path.relpath(OUT, SB))
(SB / "passwd_link").symlink_to("/etc/passwd")

# a 5 MiB asset and a 5 MiB patch file (both over AF_MCP_MAX_FILE)
pad = b'a' * (BIG - 11)
for name in ("big_asset.json", "big_patch.json"):
    blob = b'{"pad": "' + pad + b'"}'
    assert len(blob) == BIG, len(blob)
    (SB / name).write_bytes(blob)

# an asset whose validate report is over AF_MCP_MAX_TEXT (4 MiB) but
# whose FILE is small (under AF_MCP_MAX_FILE), so only the output limit
# can fire. 12000 unknown top-level fields -> ~4.13 MiB of stdout.
base = json.loads((ROOT / "examples" / "hero.iron_knight.json").read_text())
bigout = dict(base)
for i in range(12000):
    bigout[f"zzz_unknown_{i:05d}"] = 0
(SB / "bigout.json").write_text(json.dumps(bigout, indent=2) + "\n")

# the scratch root (--root) gets its own copy of the examples tree (the
# assets reference fragments/*.px relative to their own directory) and
# an archetype, so an absolute path INSIDE it can be validated and swept
# while af_root() (found from argv0, i.e. the sandbox) stays outside it.
shutil.copytree(ROOT / "examples", SCRATCH / "examples",
                ignore=shutil.ignore_patterns("__pycache__"))
(SCRATCH / "reg").mkdir()
shutil.copy(ROOT / SW, SCRATCH / "reg" / "front.archetype.json")

SBR = Path(os.path.realpath(SB))
SCR = Path(os.path.realpath(SCRATCH))
check("sandbox inventory",
      all((SB / d).is_dir() for d in ("schema", "registry", "examples",
                                      "tools", "tests", "build"))
      and (SB / "tests" / "golden").is_dir()
      and OUT.is_dir() and SCRATCH.is_dir()
      and (SB / "link_dir").is_symlink() and (SB / "passwd_link").is_symlink(),
      f"root={SBR} outside={OUT} scratch={SCR}")

# ==========================================================================
# 3. tools/list: the path marks
# ==========================================================================
section("3. tools/list marks every path-typed argument")
rc, got, _ = session(req(1, "tools/list"))
check("tools/list answers", rc == 0 and len(got) == 1, f"rc={rc}")
tools = json.loads(got[0])["result"]["tools"] if got else []
by_name = {t["name"]: t for t in tools}
PATH_ARGS = [("validate", "asset"), ("render", "asset"), ("render", "out"),
             ("test", "asset"), ("golden", "asset"), ("patch", "asset"),
             ("patch", "patchfile"), ("sweep", "path")]
NOT_PATH = [("golden", "update"), ("render", "scale"), ("list", "kind"),
            ("describe", "kind"), ("describe", "name")]
marked = [f"{t}.{a}" for t, a in PATH_ARGS
          if by_name.get(t, {}).get("inputSchema", {})
          .get("properties", {}).get(a, {}).get("format") != "path"]
check("every path argument carries format: path", not marked,
      f"unmarked: {marked}" if marked else f"{len(PATH_ARGS)} marked")
wrong = [f"{t}.{a}" for t, a in NOT_PATH
         if "format" in by_name.get(t, {}).get("inputSchema", {})
         .get("properties", {}).get(a, {})]
check("no non-path argument is marked", not wrong,
      f"marked: {wrong}" if wrong else f"{len(NOT_PATH)} clean")
check("tools/list still has exactly nine tools", len(tools) == 9,
      f"{len(tools)} tools")

# ==========================================================================
# 4. escapes: refused before the command runs, nothing written
# ==========================================================================
section("4. path escapes refused, nothing written")

def refuse(rid, key, val):
    return ok(rid, {"content": [{"type": "text", "text":
                                 f"path argument '{key}' resolves outside "
                                 f"the MCP root: '{val}' (root: {SBR}) "
                                 f"-- pass a path inside the root"}],
                    "isError": True})


ESCAPE_LINES = [
    (req(1, "tools/call", {"name": "validate",
                           "arguments": {"asset": "/etc/passwd"}}),
     refuse(1, "asset", "/etc/passwd")),
    (req(2, "tools/call", {"name": "validate",
                           "arguments": {"asset": "../m52b_outside/x.json"}}),
     refuse(2, "asset", "../m52b_outside/x.json")),
    (req(3, "tools/call", {"name": "validate",
                           "arguments": {"asset": "link_dir/x.json"}}),
     refuse(3, "asset", "link_dir/x.json")),
    (req(4, "tools/call", {"name": "validate",
                           "arguments": {"asset": "passwd_link"}}),
     refuse(4, "asset", "passwd_link")),
    (req(5, "tools/call", {"name": "validate",
                           "arguments": {
                               "asset": "../m52b_outside/never_created.json"}}),
     refuse(5, "asset", "../m52b_outside/never_created.json")),
    (req(6, "tools/call", {"name": "render",
                           "arguments": {"asset": A,
                                         "out": "../m52b_outside/render_esc"}}),
     refuse(6, "out", "../m52b_outside/render_esc")),
    (req(7, "tools/call", {"name": "patch",
                           "arguments": {
                               "asset": A,
                               "patchfile": "../m52b_outside/p.patch.json"}}),
     refuse(7, "patchfile", "../m52b_outside/p.patch.json")),
    (req(8, "tools/call", {"name": "sweep",
                           "arguments": {
                               "path": "../m52b_outside/sw.archetype.json"}}),
     refuse(8, "path", "../m52b_outside/sw.archetype.json")),
    (req(9, "tools/call", {"name": "test",
                           "arguments": {"asset": "../m52b_outside/t.json"}}),
     refuse(9, "asset", "../m52b_outside/t.json")),
    (req(10, "tools/call", {"name": "golden",
                            "arguments": {"asset": "../m52b_outside/g.json",
                                          "update": True}}),
     refuse(10, "asset", "../m52b_outside/g.json")),
]
raw = b"".join(l + b"\n" for l, _ in ESCAPE_LINES)
got = session3(raw, "escapes")
compare("every escape refused with a reason", got,
        [w for _, w in ESCAPE_LINES])

leftover = sorted(p.name for p in OUT.iterdir())
check("nothing was written outside the root", leftover == [],
      f"OUT contains {leftover}")
check("the not-yet-existing target was not created",
      not (OUT / "never_created.json").exists())
check("render_esc was not created", not (OUT / "render_esc").exists())
check("the sandbox gained no stray output",
      not (SB / "out").exists(),
      str(SB / "out") if (SB / "out").exists() else "no out/")

# ==========================================================================
# 5. positive control: inside the root, byte-identical to the CLI
# ==========================================================================
section("5. positive control (paths inside the root) == the CLI")

VECTORS = [
    ("validate ok", ["validate", A], {"asset": A}),
    ("validate fail", ["validate", INV], {"asset": INV}),
    ("render", ["render", A, "--out", "out/m52b"],
     {"asset": A, "out": "out/m52b"}),
    ("test", ["test", A], {"asset": A}),
    ("golden", ["golden", A], {"asset": A}),
    ("golden --update", ["golden", A, "--update"],
     {"asset": A, "update": True}),
    ("patch ok", ["patch", PB, POK], {"asset": PB, "patchfile": POK}),
    ("sweep", ["sweep", SW], {"path": SW}),
    ("list", ["list"], {}),
    ("describe", ["describe", "recipe", "energy_sword"],
     {"kind": "recipe", "name": "energy_sword"}),
]
POS_LINES, POS_EXPECT, bad = [], [], []
for i, (label, argv, arguments) in enumerate(VECTORS, start=100):
    rc1, out1, err1 = cli(argv)
    if out1:
        text = out1.decode()
    elif rc1 != 0:
        text = first_line(err1) or f"command failed with exit code {rc1}"
    else:
        text = ""
    POS_LINES.append(req(i, "tools/call",
                         {"name": argv[0], "arguments": arguments}))
    POS_EXPECT.append(ok(i, {"content": [{"type": "text", "text": text}],
                             "isError": rc1 != 0}))
    if rc1 != 0 and not out1 and not err1:
        bad.append(f"{label}: rc={rc1} with neither stdout nor stderr")
check("every positive vector produced a reason or a report", not bad,
      "; ".join(bad) or f"{len(VECTORS)} vectors")

raw = b"".join(l + b"\n" for l in POS_LINES)
got = session3(raw, "positive control")
compare("inside the root: payload == CLI stdout, isError == rc", got,
        POS_EXPECT)
check("render wrote inside the root",
      (SB / "out" / "m52b" / "hero.iron_knight" / "atlas.json").exists(),
      str(SB / "out" / "m52b"))
check("golden --update wrote inside the root",
      (SB / "tests" / "golden" / "hero.iron_knight.json").exists(),
      "sandbox tests/golden")

# ==========================================================================
# 6. size limits: input files and tool output
# ==========================================================================
section("6. size limits (4 MiB file, 4 MiB output)")

BIG_ASSET_TEXT = (f"file argument 'asset' is too large: big_asset.json is "
                  f"{BIG} bytes (limit 4 MiB)")
BIG_PATCH_TEXT = (f"file argument 'patchfile' is too large: big_patch.json "
                  f"is {BIG} bytes (limit 4 MiB)")
rc_out, out_big, _ = cli(["validate", "bigout.json"])
BIGOUT_N = len(out_big)
check("the oversize-output fixture really is oversize",
      rc_out != 0 and BIGOUT_N > (4 << 20),
      f"rc={rc_out} stdout={BIGOUT_N} bytes")
BIGOUT_TEXT = (f"tool output too large: {BIGOUT_N} bytes exceeds the "
               f"4 MiB limit -- narrow the request")

SIZE_LINES = [
    (req(1, "tools/call", {"name": "validate",
                           "arguments": {"asset": "big_asset.json"}}),
     ok(1, {"content": [{"type": "text", "text": BIG_ASSET_TEXT}],
            "isError": True})),
    (req(2, "tools/call", {"name": "patch",
                           "arguments": {"asset": PB,
                                         "patchfile": "big_patch.json"}}),
     ok(2, {"content": [{"type": "text", "text": BIG_PATCH_TEXT}],
            "isError": True})),
    (req(3, "tools/call", {"name": "validate",
                           "arguments": {"asset": "bigout.json"}}),
     ok(3, {"content": [{"type": "text", "text": BIGOUT_TEXT}],
            "isError": True})),
    # a valid call after the refusals still works
    (req(4, "tools/call", {"name": "list", "arguments": {}}),
     None),
]
raw = b"".join(l + b"\n" for l, _ in SIZE_LINES)
rc1, got1, err1 = session(raw)
check("size-limit session exit 0", rc1 == 0, f"rc={rc1}")
compare("oversize file and oversize output are errors, not truncation",
        got1[:3], [w for _, w in SIZE_LINES[:3]])
rc2, got2, err2 = session(raw, binary=SB / "build" / "arcforge_san",
                          env=SAN)
bad = [k for k in (b"AddressSanitizer", b"LeakSanitizer",
                   b"runtime error") if k in err2]
check("size-limit session SAN clean + byte-identical",
      rc2 == 0 and not bad and got2 == got1,
      f"rc={rc2} warnings={len(bad)}")
last = json.loads(got1[3]) if len(got1) == 4 else {}
check("the valid call after the refusals still works",
      len(got1) == 4 and last.get("id") == 4
      and last.get("result", {}).get("isError") is False,
      f"{len(got1)} responses")

# ==========================================================================
# 7. request-line limits
# ==========================================================================
section("7. request-line limits (1 MiB, 50 MB, no newline at EOF)")

TOOLONG = err(None, -32600, "request line too long (limit 1 MiB)")
GOOD = req(77, "initialize", {})

# just over the limit, then a valid request on the next line
raw = b"x" * (LINE + 1) + b"\n" + GOOD + b"\n"
got = session3(raw, "line just over 1 MiB")
compare("just over 1 MiB: -32600, then the next line is served",
        got, [TOOLONG, ok(77, {"protocolVersion": "2025-06-18",
                               "capabilities": {"tools": {"listChanged":
                                                          False}},
                               "serverInfo": {"name": "arcforge",
                                              "version": "2.0"}})])

WANT_INIT = [TOOLONG, ok(77, {"protocolVersion": "2025-06-18",
                              "capabilities": {"tools": {"listChanged":
                                                         False}},
                              "serverInfo": {"name": "arcforge",
                                             "version": "2.0"}})]

# far over (50 MB), then a valid request
raw = b"y" * FAR + b"\n" + GOOD + b"\n"
got = session3(raw, "50 MB line")
compare("50 MB line: -32600, then the next line is served", got, WANT_INIT)

# a line with no newline until EOF (both an oversize and a valid one)
got = session3(b"z" * (LINE + 1), "no newline at EOF (oversize)",
               det=False)
check("no newline until EOF: the oversize line is still answered",
      got == [TOOLONG], f"{len(got)} responses")
got = session3(GOOD, "no newline at EOF (valid)", det=False)
check("no newline at EOF: a valid line is still handled",
      len(got) == 1, f"{len(got)} responses")

# ==========================================================================
# 8. garbled / truncated / two-in-one-write / blank lines
# ==========================================================================
section("8. garbled, truncated, batched and blank input")
raw = (b"{broken\n"
       b'{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"val\n'
       b"\n"
       b"   \n"
       + req(3, "tools/call", {"name": "list", "arguments": {}}) + b"\n"
       + req(4, "tools/call", {"name": "describe",
                               "arguments": {"kind": "recipe",
                                             "name": "energy_sword"}})
       + b"\n")
got = session3(raw, "garbled/batched")
check("garbled and truncated lines answer, blanks are ignored",
      len(got) == 4 and got[0] == err(None, -32700, "parse error")
      and got[1] == err(None, -32700, "parse error"),
      f"{len(got)} responses: {[g[:40] for g in got[:2]]}")
check("two requests in one write are both answered",
      json.loads(got[2])["id"] == 3 and json.loads(got[3])["id"] == 4,
      f"ids {[json.loads(g)['id'] for g in got[2:]]}")

# ==========================================================================
# 9. error text: empty stdout -> the first line of stderr
# ==========================================================================
section("9. error text (empty stdout -> first stderr line)")
REASON_VECTORS = [
    ("validate usage", ["validate"], {}),
    ("render usage", ["render"], {}),
    ("list bad kind", ["list", "bogus"], {"kind": "bogus"}),
    ("golden absent", ["golden", "__absent__.json"],
     {"asset": "__absent__.json"}),
]
RS_LINES, RS_EXPECT = [], []
for i, (label, argv, arguments) in enumerate(REASON_VECTORS, start=200):
    rc1, out1, err1 = cli(argv)
    assert not out1, f"{label}: expected empty stdout"
    text = first_line(err1) or f"command failed with exit code {rc1}"
    RS_LINES.append(req(i, "tools/call",
                        {"name": argv[0], "arguments": arguments}))
    RS_EXPECT.append(ok(i, {"content": [{"type": "text", "text": text}],
                            "isError": True}))
raw = b"".join(l + b"\n" for l in RS_LINES)
got = session3(raw, "error reasons")
compare("every empty-stdout failure explains itself", got, RS_EXPECT)
check("the reasons are real text, not empty",
      all(json.loads(g)["result"]["content"][0]["text"] for g in got),
      "; ".join(json.loads(g)["result"]["content"][0]["text"][:40]
                for g in got))

# ==========================================================================
# 10. --root
# ==========================================================================
section("10. --root (valid / missing / not a directory / usage)")

def root_session(args, raw=b"", binary=None, env=None):
    e = dict(os.environ)
    if env:
        e.update(env)
    p = subprocess.run([str(binary or (SB / "build" / "arcforge")),
                        "mcp"] + list(args),
                       cwd=str(SB), input=raw, capture_output=True, env=e)
    out = p.stdout.split(b"\n")
    if out and out[-1] == b"":
        out.pop()
    return p.returncode, out, p.stderr


def root_session3(args, raw, label, det=True):
    """`arcforge mcp --root ...` plain (twice) and under the
    sanitizers: exit code, transcript and stderr all compared."""
    rc1, got1, _ = root_session(args, raw)
    if det:
        rc2, got2, _ = root_session(args, raw)
        check(f"{label}: two-run determinism",
              rc2 == rc1 and got2 == got1, f"rc={rc1}/{rc2}")
    rcs, gots, errs = root_session(args, raw,
                                   binary=SB / "build" / "arcforge_san",
                                   env=SAN)
    bad = [k for k in (b"AddressSanitizer", b"LeakSanitizer",
                       b"runtime error") if k in errs]
    check(f"{label}: SAN clean + byte-identical",
          rcs == rc1 and not bad and gots == got1,
          f"rc={rcs}/{rc1} warnings={len(bad)}")
    return rc1, got1


# -- a missing directory and a file instead of a directory both refuse
for label, args, needle in (
        ("--root missing dir", ["--root", "/no/such/m52b_dir"],
         b"No such file"),
        ("--root file instead of dir", ["--root",
                                        str(SB / "big_asset.json")],
         b"not a directory")):
    rc, _, e1 = root_session(args)
    check(f"{label}: exit 2 with a reason",
          rc == 2 and needle in e1, f"rc={rc} {first_line(e1)}")
    rcs, _, es = root_session(args, binary=SB / "build" / "arcforge_san",
                              env=SAN)
    check(f"{label}: SAN clean + byte-identical",
          rcs == rc and es == e1
          and not any(k in es for k in (b"AddressSanitizer",
                                        b"LeakSanitizer",
                                        b"runtime error")),
          f"rc={rcs}/{rc}")
# -- usage: mcp takes options only, never a positional (and not `--`)
for args in (["--"], ["extra"], ["--root"]):
    rc, out, err1 = root_session(args)
    check(f"mcp {' '.join(args)!r} is a usage error",
          rc == 2 and out == [] and err1.startswith(b"usage: "),
          f"rc={rc} out={out[:1]} {first_line(err1)[:60]}")

# -- a valid scratch root: absolute paths inside it work, everything
#    that would leave it (relative paths, derived write dirs) refuses
INSIDE = str(SCR / "examples" / "hero.iron_knight.json")
INSIDE_SW = str(SCR / "reg" / "front.archetype.json")
INSIDE_OUT = str(SCR / "out" / "m52broot")
sweepdir = SB / "out" / "sweep"
before = sorted(q.name for q in sweepdir.glob("*")) if sweepdir.is_dir() \
    else []
rraw = b"".join(l + b"\n" for l in [
    req(1, "tools/call", {"name": "validate", "arguments": {"asset": INSIDE}}),
    req(2, "tools/call", {"name": "validate",
                          "arguments": {"asset": "examples/"
                                                "hero.iron_knight.json"}}),
    req(3, "tools/call", {"name": "sweep", "arguments": {"path": INSIDE_SW}}),
    req(4, "tools/call", {"name": "golden",
                          "arguments": {"asset": INSIDE, "update": True}}),
    req(5, "tools/call", {"name": "render",
                          "arguments": {"asset": INSIDE,
                                        "out": INSIDE_OUT}}),
])
rc1, got1 = root_session3(["--root", str(SCR)], rraw,
                          "--root scratch session")
rc2, out2, err2 = cli(["validate", INSIDE])
check("--root valid: the session serves and exits 0",
      rc1 == 0 and len(got1) == 5, f"rc={rc1} {len(got1)} responses")
if got1:
    check("--root: an absolute path INSIDE the root is byte-identical "
          "to the CLI",
          json.loads(got1[0])["result"]["content"][0]["text"]
          == out2.decode()
          and json.loads(got1[0])["result"]["isError"] == (rc2 != 0),
          f"rc mcp={json.loads(got1[0])['result']['isError']} cli={rc2}")
    texts = [json.loads(g)["result"]["content"][0]["text"] for g in got1]
    check("--root: a RELATIVE path is refused (it leaves the root)",
          "resolves outside the MCP root" in texts[1]
          and "examples/hero.iron_knight.json" in texts[1],
          texts[1][:90])
    check("--root: sweep's derived output directory is refused",
          "cannot write sweep's output directory" in texts[2]
          and str(SBR / "out" / "sweep") in texts[2],
          texts[2][:110])
    check("--root: golden --update's derived directory is refused",
          "cannot write golden's output directory" in texts[3]
          and str(SBR / "tests" / "golden") in texts[3],
          texts[3][:110])
    check("--root: render into a directory INSIDE the root works",
          json.loads(got1[4])["result"]["isError"] is False,
          texts[4][:90])
check("--root: render really wrote inside the scratch root",
      (SCR / "out" / "m52broot" / "hero.iron_knight" / "atlas.json").exists(),
      str(SCR / "out"))
after = sorted(q.name for q in sweepdir.glob("*")) if sweepdir.is_dir() \
    else []
check("--root: the refused sweep added nothing to the sandbox's out/",
      after == before,
      f"before={len(before)} after={len(after)} files")

# ==========================================================================
# 11. the 50 MB line under a virtual-memory cap
# ==========================================================================
section("11. memory: the 50 MB line under ulimit -v")
raw = b"w" * FAR + b"\n" + GOOD + b"\n"
p = subprocess.run(
    ["bash", "-c", 'ulimit -v 262144; exec "$@"', "bash", str(BIN), "mcp"],
    cwd=str(SB), input=raw, capture_output=True)
out = p.stdout.split(b"\n")
if out and out[-1] == b"":
    out.pop()
check("50 MB line under ulimit -v 256 MB: no abort, still serving",
      p.returncode == 0 and len(out) == 2
      and out[0] == TOOLONG
      and b"Aborted" not in p.stderr and b"Sanitizer" not in p.stderr,
      f"rc={p.returncode} {len(out)} responses "
      f"{first_line(p.stderr)[:60]}")

# ==========================================================================
# 12. repository hygiene
# ==========================================================================
section("12. repository hygiene")
p = subprocess.run(["git", "diff", "--stat", "--", "tests/golden",
                    "tests/roms"], cwd=str(REPO), capture_output=True)
p2 = subprocess.run(["git", "status", "--porcelain", "--", "tests/golden",
                     "tests/roms"], cwd=str(REPO), capture_output=True)
check("the real tests/golden + tests/roms are untouched",
      p.stdout == b"" and p2.stdout == b"",
      (p.stdout + p2.stdout).decode(errors="replace")[:200])
check("OUT is still empty", sorted(q.name for q in OUT.iterdir()) == [],
      str(sorted(q.name for q in OUT.iterdir())))
stray = [q.name for q in REPO.glob("m52b_*")] + \
        [q.name for q in ROOT.glob("m52b_*")]
check("no stray file was created in the repository", not stray, str(stray))
check("the scratch root stayed under /tmp/opencode",
      SCRATCH.is_relative_to(Path("/tmp/opencode")), str(SCRATCH))

print(f"\n{'ALL GREEN' if not fails else str(fails) + ' FAILED'} "
      f"({time.time() - t0:.1f}s)")
sys.exit(1 if fails else 0)
