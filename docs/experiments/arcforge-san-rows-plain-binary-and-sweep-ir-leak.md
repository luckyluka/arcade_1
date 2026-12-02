# The m43 sanitizer rows for `lint`/`test` ran the plain binary; `sweep_archetype` leaked the superseded IR

*Finding from M5.2 preparation (the MCP test must run every tool under
the sanitizers). 2026-12-02.*

## What happened

While sizing the M5.2 MCP test — which runs every tool plain **and**
under `-fsanitize=undefined,address, detect_leaks=1` — the manual sweep
of every command showed one failure:

    ASAN_OPTIONS=detect_leaks=1 arcforge_san lint
    rc=1, empty stdout, SUMMARY: AddressSanitizer: 915596 byte(s)
    leaked in 18984 allocation(s)

Measured blast radius (all nine subcommands, plain vs SAN):

| command | SAN |
|---|---|
| validate, test, render, golden, sweep, list, describe, patch | clean, rc identical to plain |
| **lint** | **rc=1, 915 596 B / 18 984 allocations** |

Two facts made the leak both specific and invisible:

1. **It is in `sweep_archetype`, and only the sized archetypes with a
   `min_cell` formula take the leaking branch.** Standalone
   `arcforge_san sweep` is byte-clean for `x1_showcase` but leaks
   311 542 B (`humanoid_front_scalable`) and 604 054 B
   (`humanoid_side`); `lint` sweeps every sized archetype, so it leaks
   the sum. The loss site: when the `canvas.default` probe compiles
   clean but `min_cell != canvas.default`, the else-branch recompiles
   with `af_compile_doc(dc, reg, root, &ir0)` — **overwriting the
   non-NULL probe IR**. `compile_asset` assigns `*ir_out` without
   freeing a previous value; `size_next`/`size_fail` do free `ir0`, but
   by then the pointer was already lost. ASan reports the *allocation*
   site (the probe, `cmd.c:2114`), not the loss site, which is what
   made the stack look like the innocent first compile.
2. **The suite's two `lint`/`test` sanitizer rows never engaged a
   sanitizer.** `tests/test_m43_parity.py` called
   `run(["lint"], env=SAN)` / `run(["test", rel], env=SAN)` — but
   `run()`'s signature is `run(args, cwd, env, binary=BIN)`, so the
   rows ran the **plain** binary with sanitizer *environment* set.
   Sanitizer env vars on a non-sanitized binary do nothing, the row's
   `not san` check (no "AddressSanitizer" in stderr) was trivially
   true, and the leak stayed green since M4.3. CLEANUP-1 flipped the
   shared `SAN` constant to `detect_leaks=1` — necessary but not
   sufficient: the constant was right, the binary was wrong.

The rest of the suite was checked for the same hole: `validate_parity`,
`render_parity` (harness `_san` binaries), `m51`, `expr_parity`,
`schema_parity`, the CLEANUP-1 battery and content fuzz all pass their
`*_san` binaries explicitly — the two m43 rows were the only no-ops.
CLEANUP-1's own leak numbers (0/49 validate, 0/9 render) are unaffected:
those tests always ran `BIN_SAN`.

## What changed (M5.2 prerequisite commit)

1. `c/cmd.c` (`sweep_archetype`): free the superseded probe IR before
   the `min_cell` recompile. Memory-only — no observable change: the
   overwritten object was never read again, and the three-way check
   `oracle == plain == SAN` (rc + stdout bytes) passes for `lint` and
   both previously-leaking sweeps after the fix.
2. `tests/test_m43_parity.py`: the `lint` row now iterates
   `(label, env, binary)` with `binary=BIN_SAN` for the `san` label,
   and the `test` sanitizer slice passes `binary=BIN_SAN`. Both rows
   are real gates now — `arcforge make check` ALL GREEN in 5m56 s
   (the real SAN lint costs ~8 s where the no-op row cost ~2 s).
3. Re-verified after the fix: `arcforge_san lint` rc=0, no leak
   summary; `arcforge_san sweep humanoid_front_scalable` and
   `humanoid_side` clean.

## How to read a future failure

- `m43 ... lint [san]` failing with a leak summary means a *new* leak
  in the sweep path — the row runs `arcforge_san` for real now.
- Any test that sets `env=SAN` must also name the `*_san` binary:
  sanitizer environment on a plain binary is a silent no-op, and the
  only symptom is a gate that can never fail.
