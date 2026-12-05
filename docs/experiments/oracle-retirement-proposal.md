# REVIEW-1 item 7: oracle-retirement proposal (prepare-only)

**Card:** REVIEW-1 item 7 — proposal only, 2026-12-05. Nothing was
retired, rewritten or deleted. `tools/arcforge_ref.py` (3,304 LOC)
stands exactly as before.

## 1. The oracle's four roles today

| # | role | evidence |
|---|---|---|
| 1 | **executable specification** — rule 8: the C tool reproduces it byte-for-byte; it is what "correct" means where prose is ambiguous | AGENTS rule 8; README; `c/` comments quote its behaviour |
| 2 | **differential oracle** — the second implementation every parity test compares against | 6 dedicated differentials: `test_{expr,m43,m51,render,schema,validate}_parity.py`; plus oracle legs inside 13 more files (`c_json`, `content_fuzz`, `frame_battery`, `output_format`, `pattern_vocab`, `similarity`, `trig_table`, `int_range`, `schema_messages`, `l1_pilot`, `m52_mcp`, `m54_skill`, `iteration_order`) |
| 3 | **corpus runner** — the main corpus gate *is* the oracle: `tests/run_tests.py` sets `TOOL = [sys.executable, tools/arcforge_ref.py]` and drives `lint`/`test`/`golden`/`validate`/`sweep`/`patch` over every example and invalid fixture | `tests/run_tests.py:6` |
| 4 | **library** — imported for `compile_asset`/`render_all`/`run_tests`/`load_registry`/`write_contact_sheet` | `tools/{gen_assets,gen_trig_table,lib_add,rig_build}.py`, `tests/check_rigs.py`, `tests/test_l1_pilot.py` |

## 2. Dependents (measured)

- **21 files under `tests/`** reference it: 19 of the 21 `test_*.py`
  files (`test_m52b_mcp_safety.py` and `test_m55_gen.py` are the two
  that don't — both drive the C binary only), **plus** `run_tests.py`
  and `check_rigs.py`.
- **4 tools** under `tools/` import it (`gen_assets`, `gen_trig_table`,
  `lib_add`, `rig_build`).
- **Runtime:** oracle-dependent work dominates the gate — from the
  item-1 timing table: m43 164.2 s, iteration_order 58.2 s,
  validate_parity 41.1 s, m52 40.8 s, output_format 35.3 s, oracle lint
  20.3 s, oracle corpus ~15 s, render/frame/m51/schema/c_json/l1/content
  fuzz ≈ 40 s more → **≈ 420 s of arcforge's ≈ 452 s `make check`
  involves the oracle in some leg.**

## 3. What retirement would cost

1. **Differentia loss.** Rule 8 exists because two independent
   implementations catch each other's bugs. Goldens catch *changes*,
   not *original mistakes*: a golden recorded from a wrong render is
   wrong forever. Retiring the oracle converts divergence detection
   (C ≠ oracle → investigate) into regression detection only
   (C ≠ golden → fail).
2. **Corpus runner rewrite.** `run_tests.py` would point `TOOL` at
   `build/arcforge` — a one-line swap — but then the corpus's
   expectations (`tests/invalid/expectations.json`) are validated
   against C alone, with no second opinion.
3. **19 test files rework.** Every `pyrun`/oracle leg becomes either a
   golden comparison (weaker) or must be deleted. The six differentials
   — the suite's headline assurance — have no *form* left; they would
   become "the C tool agrees with its own goldens".
4. **4 tools + check_rigs + test_l1_pilot lose their library.** They
   would need to shell out to the C CLI (loses in-process API:
   `compile_asset`, `render_all`) or be ported to C (M5.5 `gen` already
   owns part of that loop).
5. **Docs/contract churn:** AGENTS rule 8, README, AI_INTERFACE,
   ROADMAP and the `c/` header comments all define behaviour relative to
   the oracle.

## 4. Conditions under which retirement becomes reasonable

Staged, each measurable — none met today:

- **C1 — freeze, don't delete.** The oracle is *de facto* frozen:
  `git log` shows its last change was M5.1 (`patch`, 2026-11-30) —
  M5.2/M5.2b (MCP), M5.4, M5.5 (`gen` is C-only), L1 and the content
  commits all shipped without touching it. A *retirement* candidate
  would first formalise that: bug-fix parity only, no new commands.
- **C2 — independent cross-check replaced.** Before role 2 goes away,
  something else must catch C-side mistakes that goldens can't: e.g. a
  recorded-output corpus (frozen expected bytes captured once, reviewed
  by the owner) whose *diff review* replaces the differential's
  *automatic* detection. Cost: reviewing every expected-output change by
  hand.
- **C3 — corpus runner ported with dual-run evidence.** `run_tests.py`
  runs on C for N consecutive green cards while the oracle leg still
  exists, proving the swap loses nothing (a measurable A/B).
- **C4 — library roles ported.** `gen_assets`/`lib_add`/`rig_build`/
  `gen_trig_table`/`check_rigs`/`test_l1_pilot` have C-side
  equivalents (M5.5 `gen` covers the generator path; `rig_build` and
  `lib_add` have none today).
- **C5 — owner accepts the assurance downgrade** (rule 8 rewritten as
  "goldens are the spec") and the docs are updated in the same commit.

## 5. Recommendation

**Do not retire the oracle now; retire role 4 first, roles 2/3 last.**
The cheap first step is C4 (port the four tools off the Python
library), which shrinks the blast radius from 21 files to the six
differentials + `run_tests.py`. Roles 1-3 are the project's only
second implementation and the reason `make check` can say *divergent*
rather than merely *changed*; at 3,304 LOC with zero maintenance drift
(current gate: 127 PASS, 0 FAIL), the cost of keeping it is small
against the cost of losing independent detection. Revisit when C1-C4
are all measurable and green.

*Prepared as REVIEW-1 item 7 (proposal only). No test, tool or doc was
changed for this note.*
