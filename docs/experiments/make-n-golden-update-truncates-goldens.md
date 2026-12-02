# `make -n golden-update` executed the recipe and truncated all 17 goldens

*Finding from arcforge CLEANUP-1 (root Makefile slow-lane work). 2026-12-02.*

## What happened

While verifying that the CLEANUP-1 slow-lane split left `golden-update`
covering all 17 games, I ran the natural command:

    make -n golden-update | tr ' ' '\n' | grep -c ...

`-n` (dry run) did **not** protect the goldens. GNU make executes recipe
lines containing `$(MAKE)` even under `-n` (so the flag propagates to
sub-makes); `golden-update`'s per-game loop is one shell line that
contains `$(MAKE)`, so the loop **ran** — with its sub-makes dry. Each
dry sub-make logged no `frame ` lines, so

    grep '^frame ' build/golden/$g.log > tests/golden/$g.txt

created an **empty file** for every game. Measured: all 17 goldens
truncated to 0 bytes between `08:40:00.294` and `08:40:00.523` — 230 ms
for 26 730 lines of regression data. The `mkdir` line above the loop
(no `$(MAKE)`) was only *echoed*, so the recipe output mixes echoed and
executed lines — which is why the run looks dry while writing.

The next `make clean && make check` failed exactly as it should
(`test-run: FAILED — runner per-frame hashes differ from
tests/golden/color.txt`, because `want.txt` was empty); the suite caught
the damage within 43 s. The goldens were restored with
`git checkout -- tests/golden` (tracked, byte-identical to HEAD;
`git diff --stat -- tests/golden tests/roms` empty again).

Blast radius, measured by reading every writer of the tracked dirs:

- **Lethal under `-n`:** `golden-update` (writes `tests/golden/*.txt`).
  Ran twice during the incident; mtimes show the last write.
- **Same class, not run:** `roms-update` would be the ROM equivalent,
  but its recipe contains no `$(MAKE)`, so `-n` echoes it (safe).
- **Safe under `-n`:** `test-golden`, `golden-slow`, `check-slow` —
  their recipe writes only `build/golden/` and *diffs* against
  `tests/golden/` (read-only).

## What changed (CLEANUP-1)

`golden-update` now greps into `build/golden/$g.txt.tmp` and refuses to
touch `tests/golden/$g.txt` unless the log produced frames:

    grep '^frame ' ... > $(GOLDEN_OUT)/$$g.txt.tmp || { \
      echo "golden-update: $$g produced no frames — ... NOT touched"; \
      rm -f ...; exit 1; }; \
    mv $(GOLDEN_OUT)/$$g.txt.tmp $(GOLDEN_DIR)/$$g.txt; \

The guard lives on the *same* shell line as the `$(MAKE)` loop, so it
fires even when `-n` executes that line: the temp file absorbs the
empty write, `exit 1` stops the loop, and the tracked golden is only
ever replaced by an atomic `mv` of a non-empty file. Verified three
ways: the positive path (fake frame log -> 2 frames moved), the negative
path (`make -n golden-update GOLDEN_DIR=<scratch>` -> guard message,
make Error 1, scratch dir empty), and `git diff -- tests/golden` empty
after all of it.

## How to verify golden-update without risking the goldens

- Read the recipe (`grep -A12 '^golden-update:' Makefile`), or
- `make -n golden-update GOLDEN_DIR=/tmp/scratch` — with the guard this
  fails loudly instead of truncating; the scratch dir stays empty.
- Never treat a plain `make -n` of a goal whose recipe both contains
  `$(MAKE)` and writes tracked files as a no-op: `-n` propagates to
  sub-makes, it does not sandbox the recipe line itself.
