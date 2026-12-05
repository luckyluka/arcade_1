#!/usr/bin/env python3
"""M5.2 conformance: `arcforge mcp` -- JSON-RPC 2.0 over stdio (C only).

The MCP server is a framing layer over the CLI: every `tools/call`
payload must be byte-identical to the CLI's stdout for the same
arguments, and isError mirrors the exit code. The CLI itself is pinned
to the oracle by the M4/M5.1 differentials, so payload parity is
anchored transitively to the oracle (owner call 1: C-only, no Python
`mcp` SDK -- rule 5).

Parts:
  1. build both binaries (plain + sanitizers), zero warnings;
  2. a sandbox tree (schema/registry/examples/tools/tests + both
     binaries) so `golden --update` and render's out/ can never touch
     the repository;
  3. the handshake: `initialize` and `tools/list` bytes pinned, the
     notification / blank-line / EOF contract, the JSON-RPC error
     matrix (all pinned messages);
  4. the fixed argv set: every tool, happy paths + usage errors +
     failing runs -- MCP payload vs the C CLI's stdout vs the oracle's
     stdout (lint's oracle parity is m43 section 2; the oracle run is
     skipped there because it costs ~17 s), isError vs rc. M5.2b rule 3:
     when the CLI's stdout is EMPTY the text is the first line of its
     stderr (the reason), otherwise the stdout bytes verbatim;
  5. two-run determinism of the whole transcript;
  6. the whole session replayed under arcforge_san
     (detect_leaks=1): byte-identical, rc 0, no sanitizer output;
  7. `golden --update` via MCP writes only the sandbox; the real
     tests/golden + tests/roms stay untouched.

The safety half of M5.2b (containment, size limits, refusal reasons)
lives in tests/test_m52b_mcp_safety.py; this file stays the parity and
handshake pin.
"""
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BIN = ROOT / "build" / "arcforge"
BIN_SAN = ROOT / "build" / "arcforge_san"
SAN = {"ASAN_OPTIONS": "detect_leaks=1",       # leak gate on every session
       "UBSAN_OPTIONS": "print_stacktrace=1,halt_on_error=1"}
SB = ROOT / "build" / "mcp_sb"

A = "examples/hero.iron_knight.json"
INV = "tests/invalid/duplicate_id.json"
PB = "tests/invalid/patch/base.json"
POK = "tests/invalid/patch/patch_ok_mixed.patch.json"
PFAIL = "tests/invalid/patch/patch_test_fail.patch.json"
SW = "registry/archetypes/humanoid_front_scalable.archetype.json"

fails = 0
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


# --------------------------------------------------------------------------
def run(args, binary=None, env=None):
    """(rc, stdout, stderr) of the C tool in the sandbox."""
    binary = binary or (SB / "build" / "arcforge")
    e = dict(os.environ)
    if env:
        e.update(env)
    p = subprocess.run([str(binary)] + list(args), cwd=str(SB),
                       capture_output=True, env=e)
    return p.returncode, p.stdout, p.stderr


def pyrun(args):
    """(rc, stdout) of the oracle in the sandbox under the exit
    contract: a traceback is rc 1 with EMPTY stdout, argparse usage is rc 2."""
    p = subprocess.run([sys.executable, str(SB / "tools" / "arcforge_ref.py")]
                       + list(args), cwd=str(SB), capture_output=True)
    rc, out = p.returncode, p.stdout
    if b"Traceback (most recent call last)" in p.stderr:
        rc, out = 1, b""
    if rc == 2:
        out = b""
    return rc, out


def first_line(err):
    """The first line of a command's stderr: the reason the MCP server
    puts in result.content[0].text when the CLI's stdout is empty
    (M5.2b rule 3)."""
    return err.split(b"\n", 1)[0].decode(errors="replace")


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


def session(lines, binary=None, env=None):
    """Feed the raw request lines to `arcforge mcp`, return
    (rc, [response line, ...], stderr)."""
    binary = binary or (SB / "build" / "arcforge")
    e = dict(os.environ)
    if env:
        e.update(env)
    p = subprocess.run([str(binary), "mcp"], cwd=str(SB),
                       input=b"".join(l + b"\n" for l in lines),
                       capture_output=True, env=e)
    out = p.stdout.split(b"\n")
    if out and out[-1] == b"":
        out.pop()
    return p.returncode, out, p.stderr


def compare(name, got, want):
    """Byte-compare two response transcripts; report the first diff on
    one line (run_tests.py keeps only FAIL lines)."""
    if got == want:
        check(name, True, f"{len(want)} messages")
        return
    if len(got) != len(want):
        check(name, False, f"{len(got)} responses vs {len(want)} expected")
        return
    for i, (g, w) in enumerate(zip(got, want)):
        if g != w:
            check(name, False,
                  f"line {i}: got {g[:160]!r} want {w[:160]!r}")
            return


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
# 2. sandbox
# --------------------------------------------------------------------------
section("2. sandbox tree")
if SB.exists():
    shutil.rmtree(SB)
SB.mkdir(parents=True)
for d in ("schema", "registry", "examples", "tools", "tests"):
    shutil.copytree(ROOT / d, SB / d,
                    ignore=shutil.ignore_patterns("__pycache__"))
(SB / "build").mkdir()
for b in (BIN, BIN_SAN):
    shutil.copy(b, SB / "build" / b.name)
check("sandbox inventory",
      all((SB / d).is_dir() for d in ("schema", "registry", "examples",
                                      "tools", "tests"))
      and (SB / "build" / "arcforge").exists()
      and (SB / "build" / "arcforge_san").exists()
      and (SB / "tests" / "golden").is_dir(),
      str(SB))

# --------------------------------------------------------------------------
# 3. handshake + error contract (pinned bytes)
# --------------------------------------------------------------------------
section("3. handshake + error contract (pinned bytes)")

def _tool(name, desc, props=None, required=None):
    """The hand-written expected tool entry (keys in MCP order)."""
    schema = {"type": "object"}
    if props:
        schema["properties"] = props
    if required:
        schema["required"] = required
    schema["additionalProperties"] = False
    return {"name": name, "description": desc, "inputSchema": schema}


# Pinned: the nine is_tool rows of the C table, in table order, with
# their descriptions and structural inputSchemas. M5.2b: a path-typed
# argument (the table's af_path_kind) carries `"format": "path"` right
# after its type -- that mark is what the containment check reads.
def _p(typ, desc, **extra):
    d = {"type": typ}
    if extra.pop("path", False):
        d["format"] = "path"
    d["description"] = desc
    d.update(extra)
    return d


TOOLS = [
    _tool("validate",
          "validate an asset against the schema and the registry; PASS/FAIL "
          "report on stdout, exit 0 or 1",
          {"asset": _p("string", "path to the asset document", path=True)},
          ["asset"]),
    _tool("render",
          "render an asset to frames, a spritesheet, an atlas and a preview PNG",
          {"asset": _p("string", "path to the asset document", path=True),
           "out": _p("string", "output directory", path=True, default="out"),
           "scale": {"type": "integer",
                     "description": "preview scale factor", "default": 8}},
          ["asset"]),
    _tool("test",
          "validate, render and run the asset's assertions in one run",
          {"asset": _p("string", "path to the asset document", path=True)},
          ["asset"]),
    _tool("golden",
          "compare the asset's frame hashes with tests/golden; update=true "
          "rewrites them",
          {"asset": _p("string", "path to the asset document", path=True),
           "update": {"type": "boolean",
                      "description":
                          "rewrite tests/golden/<id>.json with this asset's "
                          "hashes"}},
          ["asset"]),
    _tool("patch",
          "apply an RFC 6902 JSON Patch document to the asset; the patched "
          "document on stdout",
          {"asset": _p("string", "path to the asset document", path=True),
           "patchfile": _p("string",
                           "path to the RFC 6902 JSON Patch document",
                           path=True)},
          ["asset", "patchfile"]),
    _tool("lint",
          "lint the whole registry: archetypes, recipes, styles, clipping "
          "and sweeps"),
    _tool("sweep",
          "sweep an archetype's parameter space into out/sweep/<name>.table.json",
          {"path": _p("string", "path to the archetype document", path=True)},
          ["path"]),
    _tool("list",
          "list the archetypes, recipes or styles in the registry",
          {"kind": {"type": "string",
                    "enum": ["archetypes", "recipes", "styles"]}}),
    _tool("describe",
          "show one recipe's, archetype's or style's parameters, ranges, "
          "anchors and slots",
          {"kind": {"type": "string",
                    "enum": ["recipe", "archetype", "style"]},
           "name": {"type": "string",
                    "description": "the registry name to describe"}},
          ["kind", "name"]),
]

INIT_RESULT = {
    "protocolVersion": "2025-06-18",
    "capabilities": {"tools": {"listChanged": False}},
    "serverInfo": {"name": "arcforge", "version": "2.0"},
}
TOOLS_RESULT = {"tools": TOOLS}

A_LINES = [
    req(1, "initialize", {}),                    # pinned handshake
    b'{"jsonrpc": "2.0", "method": "notifications/initialized"}',  # no reply
    b"",                                         # blank line: ignored
    b"   ",                                      # whitespace line: ignored
    req(2, "tools/list"),                        # pinned
    b'{"jsonrpc":"2.0","id":null,"method":"tools/list"}',  # null id echoed
    b'{"jsonrpc":"2.0","id":"abc","method":"tools/list"}',  # string id echoed
    b"{broken",                                  # -32700, id null
    b'{"jsonrpc": "2.0"}',                       # -32600, id null
    b"[1, 2]",                                   # -32600, id null
    req(8, "resources/list"),                    # -32601
    req(9, "tools/call", {"name": "nope", "arguments": {}}),   # -32602
    req(10, "tools/call", {"name": "mcp", "arguments": {}}),   # not a tool
    req(11, "tools/call", {"name": "validate",
                           "arguments": {"bogus": "x"}}),      # unknown key
    req(12, "tools/call", {"name": "render",
                           "arguments": {"asset": A,
                                         "scale": "2"}}),      # mistyped
    req(13, "tools/call", {"name": "validate", "arguments": {}}),  # missing
    req(14, "tools/call", {"name": "lint", "arguments": []}),  # not an object
    b'{"jsonrpc":"2.0","id":15,"method":"tools/call"}',        # no params
]
A_EXPECT = [
    ok(1, INIT_RESULT),
    None, None, None,                            # notification, blank, blank
    ok(2, TOOLS_RESULT),
    ok(None, TOOLS_RESULT),
    ok("abc", TOOLS_RESULT),
    err(None, -32700, "parse error"),
    err(None, -32600, "invalid request"),
    err(None, -32600, "invalid request"),
    err(8, -32601, "method not found"),
    err(9, -32602, "unknown tool: nope"),
    err(10, -32602, "unknown tool: mcp"),
    err(11, -32602, "unknown argument: bogus"),
    err(12, -32602, "invalid type for argument: scale"),
    # M5.2b: stdout is empty (a usage error), so the text is the first
    # line of stderr -- the reason the CLI printed, verbatim.
    ok(13, {"content": [{"type": "text",
                         "text": "usage: arcforge validate ASSET.json"}],
            "isError": True}),
    err(14, -32602, "invalid params"),
    err(15, -32602, "invalid params"),
]
assert len(A_LINES) == len(A_EXPECT), (len(A_LINES), len(A_EXPECT))

rc, got, _ = session(A_LINES)
check("session: exit 0 at EOF", rc == 0, f"rc={rc}")
compare("handshake + error contract (pinned)", got,
        [e for e in A_EXPECT if e is not None])

# --------------------------------------------------------------------------
# 4. the fixed argv set: payload == C stdout == oracle stdout
# --------------------------------------------------------------------------
section("4. fixed argv set (every tool, payload vs CLI vs oracle)")

# (label, argv, mcp arguments) -- argv is exactly what the table
# prescribes for `arguments`: positionals in table order, then options
# in table order (out before scale; the flag only when true).
VECTORS = [
    ("validate ok", ["validate", A], {"asset": A}),
    ("validate fail", ["validate", INV], {"asset": INV}),
    ("validate usage", ["validate"], {}),
    ("render", ["render", A, "--out", "out/m52a"],
     {"asset": A, "out": "out/m52a"}),
    ("render scale", ["render", A, "--out", "out/m52b", "--scale", "2"],
     {"asset": A, "out": "out/m52b", "scale": 2}),
    ("render usage", ["render"], {}),
    ("test", ["test", A], {"asset": A}),
    ("golden", ["golden", A], {"asset": A}),
    ("golden --update", ["golden", A, "--update"],
     {"asset": A, "update": True}),
    ("golden absent", ["golden", "__absent__.json"],
     {"asset": "__absent__.json"}),
    ("patch ok", ["patch", PB, POK], {"asset": PB, "patchfile": POK}),
    ("patch fail", ["patch", PB, PFAIL], {"asset": PB, "patchfile": PFAIL}),
    ("patch usage", ["patch", PB], {"asset": PB}),
    ("lint", ["lint"], {}),
    ("sweep sized", ["sweep", SW], {"path": SW}),
    ("list", ["list"], {}),
    ("list kind", ["list", "recipes"], {"kind": "recipes"}),
    ("list bad kind", ["list", "bogus"], {"kind": "bogus"}),
    ("describe", ["describe", "recipe", "energy_sword"],
     {"kind": "recipe", "name": "energy_sword"}),
    ("describe usage", ["describe", "recipe"], {"kind": "recipe"}),
]
TOOLS_NINE = {"validate", "render", "test", "golden", "patch", "lint",
              "sweep", "list", "describe"}
check("vector inventory covers every tool",
      {v[1][0] for v in VECTORS} == TOOLS_NINE
      and len(VECTORS) >= 17, f"{len(VECTORS)} vectors")

B_LINES, B_EXPECT = [], []
c_rc = {}
py_bad = []
for i, (label, argv, arguments) in enumerate(VECTORS, start=100):
    rc1, out1, err1 = run(argv)
    c_rc[label] = (rc1, out1)
    # the oracle leg: lint's oracle parity is pinned by m43 section 2
    # (the oracle's lint costs ~17 s, the C one 2 s)
    if argv[0] != "lint":
        rc2, out2 = pyrun(argv)
        if (rc1, out1) != (rc2, out2):
            py_bad.append(f"{label}: py=({rc2},{len(out2)}B) "
                          f"c=({rc1},{len(out1)}B)")
    B_LINES.append(req(i, "tools/call",
                       {"name": argv[0], "arguments": arguments}))
    # M5.2b rule 3: payload == CLI stdout whenever stdout is non-empty
    # (rule 8, byte for byte); only an EMPTY stdout falls back to the
    # first line of stderr, where the CLI put the reason.
    if out1:
        text = out1.decode()
    elif rc1 != 0:
        text = first_line(err1) or f"command failed with exit code {rc1}"
    else:
        text = ""
    B_EXPECT.append(ok(i, {"content": [{"type": "text", "text": text}],
                           "isError": rc1 != 0}))
check("CLI stdout == oracle stdout (except lint)", not py_bad,
      "; ".join(py_bad[:4]) or f"{len(VECTORS) - 1} vectors")
check("vector rc spread",
      any(rc == 0 for rc, _ in c_rc.values())
      and any(rc != 0 for rc, _ in c_rc.values()),
      f"rcs: {sorted({rc for rc, _ in c_rc.values()})}")

# --------------------------------------------------------------------------
# 5. the full session: payload == CLI stdout, twice, then sanitizers
# --------------------------------------------------------------------------
section("5. full session (payload = CLI stdout), determinism, SAN")
FULL_LINES = A_LINES + B_LINES
FULL_EXPECT = [e for e in A_EXPECT + B_EXPECT if e is not None]

rc, got, err1 = session(FULL_LINES)
check("full session exit 0", rc == 0, f"rc={rc}")
compare("every payload byte-identical to the CLI's stdout", got, FULL_EXPECT)

rc2, got2, _ = session(FULL_LINES)
check("full session exit 0 (second run)", rc2 == 0, f"rc={rc2}")
compare("two-run transcript determinism", got2, got)

rc3, got3, err3 = session(FULL_LINES, binary=SB / "build" / "arcforge_san",
                          env=SAN)
san_ok = (b"AddressSanitizer" not in err3 and b"runtime error" not in err3)
check("sanitizer session exit 0, no ASan/UBSan output",
      rc3 == 0 and san_ok, f"rc={rc3} clean={san_ok}")
compare("sanitizer transcript byte-identical to plain", got3, got)

# --------------------------------------------------------------------------
# 6. the real goldens are untouched
# --------------------------------------------------------------------------
section("6. repository hygiene")
p = subprocess.run(["git", "diff", "--stat", "--", "tests/golden",
                    "tests/roms"], cwd=str(ROOT.parent), capture_output=True)
p2 = subprocess.run(["git", "status", "--porcelain", "--", "tests/golden",
                     "tests/roms"], cwd=str(ROOT.parent), capture_output=True)
check("the real tests/golden + tests/roms are untouched",
      p.stdout == b"" and p2.stdout == b"",
      (p.stdout + p2.stdout).decode(errors="replace")[:200])
sb_goldens = list((SB / "tests" / "golden").glob("*.json"))
# 37 = 14 pre-Cloudfall goldens + the 23 cloudfall.* files ed82031
# added; repinned by REVIEW-1 (the pin counts golden-writing over the
# corpus, so a content commit must update it knowingly).
check("golden --update wrote the sandbox tree", len(sb_goldens) == 37,
      f"{len(sb_goldens)} files under {SB}/tests/golden")

print(f"\n{'ALL GREEN' if not fails else str(fails) + ' FAILED'} "
      f"({time.time() - t0:.1f}s)")
sys.exit(1 if fails else 0)
