#!/usr/bin/env python3
"""M5.4: the packaged skill names only commands that exist — in BOTH tools.

Card acceptance 4: "a doc-consistency test parses every `arcforge <cmd>`
named in it and asserts the command exists in both tools' usage — cheap
and deterministic."

Parts:
  1. build the C binary (plain, incremental), zero warnings;
  2. parse docs/SKILL.md for `arcforge <cmd>` / `arcforge --flag`
     tokens, and require the four sections the card asks for (tool
     surface, loop, golden rules, common E_* failures) plus the core
     commands — a parser that finds nothing must not pass;
  3. the C usage (`arcforge` with no args: the table-driven rows) and
     the oracle usage (`arcforge_ref.py` with no args: argparse's
     `{...}` subcommand set);
  4. every token must be in the C usage, and in the oracle usage
     unless it is in the pinned C-only set — `mcp` only (M5.2 owner
     call 1: no oracle counterpart), asserted absent from the oracle
     so the exception cannot rot.

REVIEW-1 item 2 (doc truth pass) extends the same contract to every
shipped doc — AI_INTERFACE.md, LOOP.md, HUMAN_GUIDE.md, README.md:

  5. every `arcforge <cmd>` in every doc exists in the C usage, and in
     the oracle usage unless pinned C-only (now `mcp`, `gen`); every
     `--flag` written beside a command is that command's flag (parsed
     from the global usage text — a bare invocation prints all of it);
     README's `arcforge_ref.py <cmd>` examples, `make <target>` lines
     and `tests/invalid/*.json` fixture paths all exist;
  6. the MCP tool surface matches the docs: a live `tools/list` equals
     the C commands minus `gen`/`mcp` (the pinned nine rows), SKILL's
     tool-surface table equals the binary's commands, AI_INTERFACE's
     Tools table names only real commands (import_px marked PROPOSED),
     its "nine tools above" claim counts, and the JSON-RPC methods it
     names exist in c/mcp.c;
  7. AI_INTERFACE's limits table (AF_MCP_MAX_LINE/FILE/TEXT) matches
     the #define values in c/mcp.c and quotes its error strings.
"""
import json
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BIN = ROOT / "build" / "arcforge"
REF = ROOT / "tools" / "arcforge_ref.py"
SKILL = ROOT / "docs" / "SKILL.md"

# C-only commands: no Python-oracle counterpart (M5.2 owner call 1 for
# `mcp`; M5.5 shipped `gen` in C only). The exception is honest only
# while the oracle really lacks them.
C_ONLY = {"mcp", "gen"}

# REVIEW-1 item 2: every doc that names commands or flags.
DOCS = [ROOT / "docs" / "SKILL.md",
        ROOT / "docs" / "AI_INTERFACE.md",
        ROOT / "docs" / "LOOP.md",
        ROOT / "docs" / "HUMAN_GUIDE.md",
        ROOT / "README.md"]

# The four sections the card requires the skill to carry.
SECTIONS = ["## The tool surface", "## The loop",
            "## Golden rules (rule 3)", "## Common failures and their fixes"]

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


def cmd_tokens(text):
    """`arcforge <cmd>` and `arcforge --flag` mentions, deduped in
    first-seen order. Requires a space after `arcforge`, so paths
    (build/arcforge, arcforge/docs/...) and the backticked bare binary
    (`` `arcforge` ``) never match."""
    out = []
    for m in re.finditer(r"arcforge (--?[a-z][a-z0-9-]*|[a-z][a-z0-9_-]*)",
                         text):
        if m.group(1) not in out:
            out.append(m.group(1))
    return out


# --------------------------------------------------------------------------
section("1. build (plain, zero warnings)")
p = subprocess.run(["make"], cwd=str(ROOT / "c"), capture_output=True,
                   text=True)
warn = [l for l in (p.stdout + p.stderr).splitlines() if "warning:" in l]
check("build arcforge", p.returncode == 0 and not warn,
      f"rc={p.returncode} warnings={len(warn)}")
if warn:
    print("\n".join(warn[:10]))

# --------------------------------------------------------------------------
section("2. the skill document")
text = SKILL.read_text()
for h in SECTIONS:
    check(f"section present: {h}", h in text)
tokens = cmd_tokens(text)
core = {"validate", "render", "test", "golden"}
check("parser found the core commands", core <= set(tokens),
      f"tokens: {tokens}")

# --------------------------------------------------------------------------
section("3. both usages")
p = subprocess.run([str(BIN)], capture_output=True)
c_usage = set(cmd_tokens(p.stderr.decode()))
check("C usage parses", p.returncode == 2 and len(c_usage) >= 9,
      f"rc={p.returncode} {sorted(c_usage)}")

p = subprocess.run([sys.executable, str(REF)], capture_output=True)
m = re.search(r"\{([a-z_,|-]+)\}", p.stderr.decode())
py_usage = set(m.group(1).replace("|", ",").split(",")) if m else set()
check("oracle usage parses", p.returncode == 2 and len(py_usage) >= 9,
      f"rc={p.returncode} {sorted(py_usage)}")
check(f"the C-only exception is honest ({', '.join(sorted(C_ONLY))}: "
      f"C yes, oracle no)",
      C_ONLY <= c_usage and C_ONLY.isdisjoint(py_usage),
      f"c={sorted(C_ONLY & c_usage)} oracle={sorted(C_ONLY & py_usage)}")

# --------------------------------------------------------------------------
section("4. every command the skill names exists in both tools")
missing_c = [t for t in tokens if t not in c_usage]
check("skill tokens exist in the C usage", not missing_c,
      f"missing: {missing_c}" if missing_c else f"{len(tokens)} tokens")
missing_py = [t for t in tokens
              if t not in py_usage and t not in C_ONLY]
check("skill tokens exist in the oracle usage (except pinned C-only)",
      not missing_py,
      f"missing: {missing_py}" if missing_py
      else f"{len(tokens) - len(C_ONLY & set(tokens))} tokens + "
           f"{sorted(C_ONLY & set(tokens))} C-only")

# --------------------------------------------------------------------------
section("5. every shipped doc names only commands and flags that exist")
p = subprocess.run([str(BIN)], capture_output=True)
usage_text = p.stderr.decode()
cmd_flags, global_flags = {}, set()
for line in usage_text.splitlines():
    m = re.search(r"arcforge (--[a-z][a-z0-9-]*|[a-z][a-z0-9_-]*)(.*)$",
                  line)
    if not m:
        continue
    name, rest = m.group(1), m.group(2)
    if name.startswith("-"):
        global_flags.add(name)
    else:
        cmd_flags.setdefault(name, set()).update(
            re.findall(r"--[a-z][a-z0-9-]*", rest))
check("the usage parses into commands + global flags",
      len(cmd_flags) >= 9 and bool(global_flags),
      f"{len(cmd_flags)} commands, global={sorted(global_flags)}")

for d in DOCS:
    text = d.read_text()
    toks = cmd_tokens(text)
    bad_c = [t for t in toks
             if not t.startswith("-") and t not in cmd_flags]
    check(f"{d.name}: every `arcforge <cmd>` exists in the C usage",
          not bad_c,
          f"unknown: {bad_c}" if bad_c else f"{len(toks)} tokens")
    bad_p = [t for t in toks if not t.startswith("-")
             and t not in py_usage and t not in C_ONLY]
    check(f"{d.name}: every command is in the oracle usage or pinned "
          f"C-only", not bad_p,
          f"unknown: {bad_p}" if bad_p else f"{len(toks)} tokens")
    bad_f = []
    for i, line in enumerate(text.splitlines(), 1):
        for m in re.finditer(r"arcforge ([a-z][a-z0-9_-]*)", line):
            c = m.group(1)
            if c not in cmd_flags:
                continue
            for f in re.findall(r"--[a-z][a-z0-9-]*", line):
                if f not in (cmd_flags[c] | global_flags):
                    bad_f.append(f"{d.name}:{i} `arcforge {c} {f}`")
    check(f"{d.name}: every flag written beside a command exists",
          not bad_f,
          "; ".join(bad_f) if bad_f else "flags ok")

# README documents the ORACLE (arcforge_ref.py), make targets and fixtures.
rd = (ROOT / "README.md").read_text()
ref_cmds = sorted(set(re.findall(r"arcforge_ref\.py ([a-z][a-z0-9_-]*)",
                                 rd)))
bad_ref = [c for c in ref_cmds if c not in py_usage]
check("README: every `arcforge_ref.py <cmd>` exists in the oracle usage",
      not bad_ref, f"unknown: {bad_ref}" if bad_ref else f"{ref_cmds}")
mk_tgts = sorted(set(re.findall(r"^make ([a-z][a-z0-9_-]+)", rd, re.M)))
mk_src = (ROOT / "Makefile").read_text()
bad_mk = [t for t in mk_tgts
          if not re.search(rf"^{re.escape(t)}:", mk_src, re.M)]
check("README: every `make <target>` exists in arcforge/Makefile",
      not bad_mk, f"unknown: {bad_mk}" if bad_mk else f"{mk_tgts}")
fixtures = sorted(set(re.findall(r"tests/invalid/[A-Za-z0-9_./-]+\.json",
                                 rd)))
bad_fx = [f for f in fixtures if not (ROOT / f).exists()]
check("README: every example fixture path exists",
      not bad_fx, f"missing: {bad_fx}" if bad_fx else f"{fixtures}")

# --------------------------------------------------------------------------
section("6. the MCP tool surface matches the docs")
p = subprocess.Popen([str(BIN), "mcp"], stdin=subprocess.PIPE,
                     stdout=subprocess.PIPE, stderr=subprocess.PIPE)
payload = "\n".join([
    json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                "params": {"protocolVersion": "2024-11-05",
                           "capabilities": {},
                           "clientInfo": {"name": "doc-test",
                                          "version": "0"}}}),
    json.dumps({"jsonrpc": "2.0",
                "method": "notifications/initialized"}),
    json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list",
                "params": {}})]) + "\n"
tool_names = []
try:
    out, _err = p.communicate(payload.encode(), timeout=30)
    msgs = [json.loads(ln) for ln in out.splitlines() if ln.strip()]
    tl = next((m for m in msgs if m.get("id") == 2), None)
    tool_names = sorted(t["name"] for t in tl["result"]["tools"])
    check("a live tools/list session ran", True, f"{len(tool_names)} tools")
except Exception as e:  # noqa: BLE001 — any failure is a test failure
    check("a live tools/list session ran", False, repr(e))

expected = sorted(set(cmd_flags) - {"gen", "mcp"})
check("tools/list == the C commands minus gen and mcp (pinned nine rows)",
      tool_names == expected,
      f"got {tool_names} want {expected}")

skill_sec = SKILL.read_text().split("## The tool surface", 1)
skill_sec = skill_sec[1].split("\n## ", 1)[0] if len(skill_sec) > 1 else ""
skill_tbl = sorted(set(re.findall(r"^\| `arcforge ([a-z][a-z0-9_-]*)` \|",
                                  skill_sec, re.M)))
check("SKILL's tool-surface table lists exactly the binary's commands",
      skill_tbl == sorted(cmd_flags),
      f"table={skill_tbl} usage={sorted(cmd_flags)}")

ai_text = (ROOT / "docs" / "AI_INTERFACE.md").read_text()
ai_sec = ai_text.split("## Tools", 1)
ai_sec = ai_sec[1].split("\n## ", 1)[0] if len(ai_sec) > 1 else ""
ai_lines = ai_sec.splitlines()
sep = next((i for i, l in enumerate(ai_lines) if l.startswith("|---")), None)
data_rows = ai_lines[sep + 1:] if sep is not None else []
cells = [m.group(1) for l in data_rows
         if (m := re.match(r"\| ([a-z][a-z_0-9]*)", l))]
bad = [c for c in cells if c not in cmd_flags and c != "import_px"]
check("AI_INTERFACE's Tools table names only real commands",
      not bad, f"unknown: {bad}" if bad else f"{len(cells)} rows")
imp = [l for l in data_rows if l.startswith("| import_px")]
check("the import_px row is marked PROPOSED (it has no CLI)",
      bool(imp) and "PROPOSED" in imp[0], imp[0][:80] if imp else "absent")
check("exactly nine tool rows precede mcp (its 'nine tools above')",
      "mcp" in cells and cells.index("mcp") == 9,
      f"mcp at index {cells.index('mcp') if 'mcp' in cells else -1}")

mcp_src = (ROOT / "c" / "mcp.c").read_text()
for meth in ("initialize", "tools/list", "tools/call"):
    check(f"c/mcp.c implements the documented JSON-RPC method {meth!r}",
          meth in mcp_src)

# --------------------------------------------------------------------------
section("7. AI_INTERFACE's limits table matches c/mcp.c")
defines = {m[0]: (int(m[1]), int(m[2])) for m in
           re.findall(r"#define (AF_MCP_MAX_\w+) \((\d+)u << (\d+)\)",
                      mcp_src)}
limit_rows = re.findall(r"^\| `(AF_MCP_MAX_\w+)` \| (\d+) MiB \|",
                        ai_text, re.M)
check("three limit rows, three #defines, same names",
      len(limit_rows) == 3 and {r[0] for r in limit_rows} == set(defines),
      f"rows={[r[0] for r in limit_rows]} defines={sorted(defines)}")
for name, mib in limit_rows:
    if name in defines:
        n, k = defines[name]
        check(f"{name} = {mib} MiB in the doc and in the source",
              (n << k) == int(mib) * 1024 * 1024, f"{n << k} bytes")
for s in ("request line too long", "file argument", "tool output too large"):
    check(f"c/mcp.c carries the documented error text {s!r}", s in mcp_src)

print(f"\n{'ALL GREEN' if not fails else str(fails) + ' FAILED'} "
      f"({time.time() - t0:.1f}s)")
sys.exit(1 if fails else 0)
