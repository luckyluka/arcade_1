# `repo/out/` vs arcforge M4.3's stray-directory check

**Card:** M5.2b (MCP hardening) hit this at its acceptance gate; the
conflict itself was created by the previous card, the rainy-village
ambient world (`afb9da9`, 2026-12-03).

## The measurement

Arcforge `make check` ran green through every test except one:

```
FAIL  C full CLI parity + fuzz (M4.3) FAIL  no stray directories in the repo root or arcforge/ []
1 FAILED
```

The check is `tests/test_m43_parity.py` §12:

```python
not (ROOT / "out").exists() and not (ROOT.parent / "out").exists()
and not list(ROOT.parent.glob("hero.*")) and not list(ROOT.parent.glob("-x*"))
and not list(ROOT.glob("hero.*")) and not list(ROOT.glob("-x*"))
```

Clause-by-clause against the live tree (`ROOT` = `arcforge/`):

| clause | result |
|---|---|
| `not arcforge/out exists` | PASS |
| **`not repo/out exists`** | **FAIL** — `/home/luka/Documents/arcade1/out` exists (dated 2026-12-03 21:20, contents `rainy_village-4107/`, `rainy_village-4108/`, `rainy-village-preview{,.mp4}`, 32 MB, gitignored by `.gitignore:12 /out/`) |
| no `hero.*` / `-x*` at repo root | PASS |
| no `hero.*` / `-x*` in `arcforge/` | PASS |

Nothing M5.2b created is involved: the directory predates the session
and holds the HEAD card's generated world data. M5.2b's own hygiene
sections (real `tests/golden` + `tests/roms` untouched, outside dir
empty, no stray `m52b_*`) were green.

## Why the check is now wrong, not the tree

`out/` is not a leftover — it is the ambient card's **documented,
regenerated** output:

* `docs/AMBIENT_WORLD.md` writes `--out out/rainy_village-4107` and
  `--output out/rainy-village-preview{,.mp4}` there;
* root `Makefile:58` defines `AMBIENT_WORLD_DIR := out/rainy_village-$(AMBIENT_SEED)`;
* root `make check` **depends on it**: `CHECK_TARGETS` includes
  `test-rainy-village`, which depends on
  `$(AMBIENT_WORLD_DIR)/rainy_village_world.h` — a clean checkout that
  runs `make check` regenerates `out/` as a matter of course;
* root `make clean` does not remove it (correctly: it is generated
  world data, not a build artifact of the clean targets).

So "repo root has no `out/`" became permanently false the moment the
ambient card landed, and would fail for **every** future `arcforge make
check` on a tree where root `make check` (or `make rainy-village`) has
ever run. The arcforge-side intent of the clause — catch an arcforge
command run with the wrong cwd writing its `out/` — still holds for
`arcforge/out`, which the check keeps forbidding.

## The fix (owner-approved: amend an existing test)

`arcforge/tests/test_m43_parity.py` §12 drops only
`not (ROOT.parent / "out").exists()`, with a comment naming this file.
Everything else is untouched: `arcforge/out` still forbidden, `hero.*`
and `-x*` still forbidden on both sides, the printed detail unchanged.
No assertion was relaxed for any M5.2b behaviour; the M4.3 parity,
fuzz, KNOWN-count and coverage assertions above it are byte-for-byte
the same.

Precedent shape: a hygiene check encoded one card's environment
assumption ("the repo root is clean of generated output") that a later
card's contract broke; the check follows the contract, not the other
way round.
