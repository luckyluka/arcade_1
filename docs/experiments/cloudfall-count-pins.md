# The Cloudfall commit tripped arcforge's four content pins

**Card:** REVIEW-1 (interaction problem, reported per the card's rule:
"do not touch the ambient world except to report interaction
problems"). Found 2026-12-05 running the item-3 gate.

## What happened

`ed82031` *"Add Cloudfall ArcForge asset set"* (luckyluka + Copilot,
2026-12-04 14:53) added content to `arcforge/` — one example file
(`examples/cloudfall_assets.json`, 23 assets), 12 `.px` fragments, the
`pixel_sprite` archetype, and 23 `tests/golden/cloudfall.*.json` files —
plus `programs/cloudfall_art/` and an `art/ART_LICENSES.md` on the root
side. It updated **no test code** (`git show ed82031 --name-only`:
no `tests/test_*`, no `run_tests.py`, no `Makefile`).

The next arcforge `make check` failed at exactly four checks, all of
them **exact-count content pins**:

| check | file | pin | observed |
|---|---|---|---|
| `corpus` | `test_m43_parity.py:274` | 9 examples + 40 invalid | **10** + 40 = 50 |
| `lint stats (archetypes, recipes, styles)` | `test_m43_parity.py:743` | (13, 24, 8) | **(14, 24, 8)** |
| `lint sweeps N sized archetypes` | `test_m43_parity.py:749` | 4 | **5** (adds `pixel_sprite`) |
| `golden --update wrote the sandbox tree` | `test_m52_mcp.py:443` | 14 | **37** (14 + 23 cloudfall) |

Everything else was green: **122 PASS / 4 FAIL-lines / 2 failed
scripts**, and `make spec-check` ALL GREEN. The new content itself is
sound — `lint`, `golden` read-only, `test`, `render` parity and the
differentials all pass *over* the cloudfall corpus; only the bookkeeping
pins were stale. The root gate never reads `arcforge/` and was
unaffected.

## Why the pins exist, and what was done

The four numbers are deliberate content guards: a commit that adds
examples, archetypes, sweeps or goldens without the gate knowing must
fail loudly. They did their job — they caught a content commit that
skipped arcforge's `make check` (arcforge AGENTS rule 2). The fix is
**repinning, not weakening**: each assertion still pins an exact value
(a relative/derived count would pass forever and guard nothing).

REVIEW-1 updated the four values to the verified current counts
(re-measured with `arcforge_ref.py lint` and the tree itself, not taken
from the failure message alone) and left a comment at the corpus pin
pointing at this note. No assertion was removed, relaxed to `>=`, or
made relative.

## For the owner

- The Cloudfall author likely never ran arcforge's `make check` after
  adding the set (their gate would have been red at the same four
  lines). Worth telling them: content commits to `arcforge/` must run
  `make check` there, and adding a sized archetype / example file /
  golden set means knowingly updating these four pins.
- The pins will trip again on the next content addition. That is
  intended. The companion question — whether exact pins should become a
  committed *manifest* (a golden list file whose diff *is* the content
  review) — is a tooling proposal, not taken here.
- Evidence: `arcforge` `make check` rc=2 log (2026-12-05, item-3 gate),
  `make spec-check` rc=0, counts re-verified by hand.
