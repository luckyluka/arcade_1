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
"""
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BIN = ROOT / "build" / "arcforge"
REF = ROOT / "tools" / "arcforge_ref.py"
SKILL = ROOT / "docs" / "SKILL.md"

# C-only commands: no Python-oracle counterpart (M5.2 owner call 1).
# The exception is honest only while the oracle really lacks them.
C_ONLY = {"mcp"}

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
check("the C-only exception is honest (mcp: C yes, oracle no)",
      "mcp" in c_usage and "mcp" not in py_usage,
      f"c={sorted(c_usage & C_ONLY)} oracle={sorted(py_usage & C_ONLY)}")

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

print(f"\n{'ALL GREEN' if not fails else str(fails) + ' FAILED'} "
      f"({time.time() - t0:.1f}s)")
sys.exit(1 if fails else 0)
