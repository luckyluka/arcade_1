# Gate health: `make check` parallelised (328 s → 154 s) and the `check-slow` discipline

**Card:** REVIEW-1 item 1 (gate health). Baseline measured 2026-12-04 on
the serial gate; the change below keeps coverage byte-identical.

## Where the time goes (serial baseline, `make --trace check`, rc=0, 328.3 s)

| command | s | % |
|---|---|---|
| `sh tests/test_neontap.sh` | 131.5 | 40.2 |
| `sh tests/test_skydescent.sh` | 54.1 | 16.6 |
| `cc` (all host builds) | 42.1 | 12.9 |
| `sh tests/test_run.sh` | 35.5 | 10.8 |
| `sh tests/test_art_qa.sh` | 8.4 | 2.6 |
| `sh tests/test_arc1assetc.sh` | 8.1 | 2.5 |
| `sh tests/test_brickstorm.sh` | 7.4 | 2.3 |
| `riscv64-unknown-elf-gcc` (guests) | 5.6 | 1.7 |
| `sh tests/test_petalblade.sh` | 4.9 | 1.5 |
| `sh tests/test_shmup.sh` | 4.8 | 1.5 |
| `sh tests/test_golden_conditions.sh` | 4.6 | 1.4 |
| all other test scripts (each ≤ 3.6 s) | ~16 | ~5 |

Attributed 327.0 s of 328.3 s over 47 distinct commands; test scripts
278.4 s, builds 47.7 s. The heavy pair (neontap + skydescent) is 57 % of
the gate — but both are game-behaviour tests that must stay in the fast
gate; their *golden-hash* diffs live only in `golden-slow`
(`make check-slow`), which is a separate target.

## The fix: run the check targets in parallel (`CHECK_JOBS`)

`check` now recurses as `$(MAKE) -j$(CHECK_JOBS) _check` over the same
`CHECK_TARGETS`; `CHECK_JOBS ?= nproc`, `CHECK_JOBS=1` restores the old
serial run. Race audit before implementing:

* no test script executes `make` (every `make …` mention is a
  fail-hint/comment), so no nested jobserver contention;
* every shell test does `OUT=$(mktemp -d)` + `trap 'rm -rf "$OUT"' EXIT`;
* each C test compiles to its own `build/test_*`; `.syms` dumps go to
  `$OUT`; `test_pattern` alone writes `/tmp/arcade1_frame*.ppm`;
* `build/{sandbox,systems,ray}.ppm` are written by one test each;
* no `rm -rf` of a shared directory; `test-golden`'s sub-makes use
  `ARC1_ROM_DIR=tests/roms` vs the top-level `programs/build` (distinct
  inputs).

**Evidence (two consecutive clean runs):**

| run | command | rc | wall | warnings |
|---|---|---|---|---|
| serial baseline | `make clean && make --trace check` | 0 | 328.3 s | 0 |
| parallel #1 | `make clean && make --trace check` | 0 | **154.2 s** | 0 |
| parallel #2 | `make clean && make check` | 0 | **154.9 s** | 0 |

Coverage proof (parallel vs serial):

* identical set of 59 `update target 'test-*'` trace lines (diff empty);
* identical set of 61 recipe commands actually executed (diff empty);
* the 13 targets whose recipes never emit an `update target` line appear
  with identical occurrence counts in both logs (spot list: test-machine,
  test-cpu, test-exec, test-memory, test-rom, test-timer,
  test-frame-rules, test-golden (29 lines), test-cheatsheet,
  test-video-{palette,sprite4,tilemap4,worst});
* 15/15 fast goldens `ok`, `check: all tests + test-golden passed`.

Headroom: 154 s against the 500 s budget = **~345 s spare** (target was
≥60 s). `CHECK_JOBS=1` remains as the deterministic-serial escape hatch.

## Where arcforge's `make check` goes (same day, same machine)

451.5 s wall (`ALL GREEN`, 125 PASS), 449.4 s attributed over 100
subprocesses — measured by wrapping `subprocess.run` in a throwaway
driver around `tests/run_tests.py` (no test file modified):

| script | s | % |
|---|---|---|
| `test_m43_parity.py` (CLI parity + fixed-seed fuzz) | 164.2 | 36.5 |
| `test_iteration_order.py` (hashseed determinism) | 58.2 | 12.9 |
| `test_validate_parity.py` | 41.1 | 9.1 |
| `test_m52_mcp.py` (plain + SAN MCP sessions) | 40.8 | 9.1 |
| `test_output_format.py` | 35.3 | 7.9 |
| oracle `lint` (whole registry) | 20.3 | 4.5 |
| `test_m55_gen.py` | 18.4 | 4.1 |
| `test_m52b_mcp_safety.py` | 14.0 | 3.1 |
| `test_content_fuzz.py` | 12.0 | 2.7 |
| `test_render_parity.py` | 7.1 | 1.6 |
| `test_frame_battery.py` | 6.6 | 1.5 |
| `test_l1_pilot.py` | 5.3 | 1.2 |
| `test_m51_parity.py` | 4.8 | 1.1 |
| `test_c_json.py` / `test_schema_parity.py` | 4.6 | 1.0 |
| oracle corpus (40+ `validate`/`test`/`golden`/`patch` fixtures) + small scripts | ~15 | ~3 |

No change here: arcforge's tests run `make -C c` builds (plain + SAN)
and fixed `/tmp/opencode/{m43,m52b}_scratch` dirs inside their own
scripts, so they are **not** parallel-safe as written — parallelising
arcforge would need the same mktemp treatment first. Reported as an
observation, not implemented.

## Two surprises (both fixed here)

1. **`programs/build/probe_cmds.elf` had no rule.** `test-inspect-commands`
   names the `.elf` directly, but it was only a side effect of the
   `probe_%.bin` recipe. Serial make never noticed: prereq order built the
   `.arc1` chain first, so the side-effect file existed before anything
   asked for it. `make -j` evaluates prereqs concurrently and died with
   `No rule to make target 'programs/build/probe_cmds.elf'`. Fix: split
   `probe_%.elf` (compiler) from `probe_%.bin` (objcopy) — one writer per
   file. A latent single-point bug the serial gate was masking.
2. **AGENTS.md's 80-line budget.** The owner-picked `check-slow`
   push-discipline paragraph pushed the file to 85 lines and
   `test-agents-md` failed (it enforces ≤ 80). Fix: compressed the
   Reading-order list to one line per document (10 lines → 5), keeping
   every link, name and the new paragraph. 79 lines now.

## `make check-slow` runs nowhere automatically — options and the owner's pick

| option | cost | tradeoff |
|---|---|---|
| documented command in AGENTS.md | one line | zero risk; relies on discipline — a forgetful push still ships ungated goldens |
| local git pre-push hook | `.githooks/` + one-time `git config core.hooksPath` | enforces the ~186 s lane on every push; bypassable with `--no-verify`; fresh clones need the install step |
| CI workflow (GitHub Actions) | first CI in the repo: YAML + runner minutes | strongest guarantee; new infra to maintain |

**Owner decision (REVIEW-1):** the documented command. Implemented as the
**Before every push run `make check && make check-slow`** paragraph in
AGENTS.md's Verifying section. No hooks, no CI.

**Proposal (not implemented — it would reduce fast-gate coverage):** move
`test-neontap.sh` / `test-skydescent.sh` themselves from `check` into
`check-slow` (leaving their golden diffs where they are). That cuts the
fast gate by ~186 s but stops gating their behaviour tests on every
commit; needs owner approval under the coverage rule.

## Cross-gate dependencies (root gate ↔ arcforge `make check`)

| direction | where | depends on | fragile? |
|---|---|---|---|
| arcforge → root | `test_m43_parity.py` §12 stray-directory check | repo-root listing free of `hero.*`, `-x*`, and `arcforge/out` (the root `out/` clause was dropped for the ambient world, M5.2b) | **mildly fragile**: any manual `arcforge gen`/`sweep` run creates `arcforge/out` and fails the gate — but m43 `rmtree`s `arcforge/out` itself at start, so only a run *between* m43's start and its final check can trip it. Root `make check` never creates these names. |
| arcforge → root | `git diff/status -- tests/golden tests/roms` (m43 §12, m52 §6, m52b §12, `cwd=` repo root) | root git state: goldens/ROMs unstaged and unmodified | intentional (hygiene), not a side-effect dependency: the root gate never writes those paths. Fails only if a developer is mid-`golden-update` — which is the point. |
| arcforge → root | `test_m52b` §12 `m52b_*` stray glob at repo root; scratch root must stay under `/tmp/opencode` | root stays free of `m52b_*` files | not fragile: the root gate creates no such names. |
| root → arcforge | **none** — no root test, script or Makefile rule references `arcforge/` | — | — |
| shared `/tmp` | root tests use random `mktemp -d` + `test_pattern`'s fixed `/tmp/arcade1_frame*.ppm`; arcforge uses fixed `/tmp/opencode/{m43,m52b}_scratch` | disjoint names | not fragile *across* gates. Two concurrent **arcforge** runs would collide on the fixed scratch dirs — out of scope here (single-runner repo). |

Nothing in one gate consumes the other's *outputs*; the only real
coupling is arcforge reading root's git hygiene and directory listing,
both of which the root gate keeps clean by construction.
