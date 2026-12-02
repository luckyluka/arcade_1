# The M4.2 corruption battery was lost; its taxonomy counts 22, its commit says 32

*Finding from arcforge CLEANUP-1. 2026-12-01.*

## What happened

The CLEANUP-1 card asked to promote the corrupted frame-track battery
that the M4.2 card reported ("a 32-case corruption battery on a private
copy of the tree ... matches the oracle on all 32, plain and under
ASan/UBSan", commit `d150287`) from an ad-hoc script into a real test
under `arcforge/tests/`. The script was **never committed**, and an
exhaustive search (git history, `/tmp/opencode`, shell history) found
no surviving copy — only unrelated M4.1c mutation fixtures. The
battery had to be reconstructed from the commit message alone.

Two things surfaced from the reconstruction:

1. **The taxonomy enumerates 22 shapes, not 32.** The parenthetical in
   `d150287` lists exactly: *scalar / null / str / list / empty /
   3-element / float / bool / ghost-part* applied to **offsets and
   rotations** (9 x 2 = 18) plus *scalar frame, scalar frames, missing
   frames and a null frame* (4) = **22**. What the other 10 cases were
   — or whether "32" was a miscount — cannot be recovered. The
   reconstruction therefore pins the count (`TAXONOMY = 22` asserted in
   `tests/test_frame_battery.py`) and records the discrepancy here and
   in the card commit message rather than inventing cases to reach 32.

2. **Mutations outside the tools' own tree are a silent no-op.** The
   first experiment mutated a copy of the registry while invoking the
   *real* tools; every case "matched" because neither tool read the
   mutated files. The oracle resolves its root from its own
   `__file__` (`tools/arcforge_ref.py` -> `parent.parent`) and the C
   binary from its own location (`find_root(argv0)`: binary ->
   arcforge/, else a cwd ancestor). A corruption test is only real when
   **both** tools run from inside the mutated tree — the same sandbox
   pattern `tests/test_validate_parity.py` already uses.

## What changed (CLEANUP-1)

1. `arcforge/tests/test_frame_battery.py` — the reconstructed battery:
   22 taxonomy shapes + an uncorrupted base case = 23, run against a
   private copy of the tree (`build/frame_battery_sb/`), comparing the
   render-harness contract (exit code + stdout bytes, any failure being
   rc 1 with empty stdout) plain, under `-fsanitize=undefined,address`
   with `detect_leaks=1`, and twice in a row. Measured on the current
   corpus: **5 accepted / 18 rejected**, all 23 byte-identical on both
   sides; no sanitizer exception was needed even on the crash paths.
2. Hooked into `tests/run_tests.py` as *corrupted frame-track battery
   (CLEANUP-1)*, right after the M4.2 render differential it extends.

## How to read a future failure

A FAIL line names the shape (`offsets 3-element`, `null frame`, ...).
Reproduce by editing the single `CASES` entry or re-running the test;
if the taxonomy itself must grow (e.g. a 23rd shape found in the
wild), change `TAXONOMY` deliberately — the assertion exists so the
count can never drift silently in either direction.
