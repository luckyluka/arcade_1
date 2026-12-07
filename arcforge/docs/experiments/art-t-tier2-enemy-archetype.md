# ART-T2 route B: hand-tracing `enemy.png` as an archetype

Card: **ART-T2** (second reference picture, both routes).  Recorded
under root `AGENTS.md` rules 7/8 and arcforge rule 8.

The card asked for `library_src/ship/enemy.png` ("enemy1") to be wired
up **two ways**, and for `enemy2.png` to be left alone (it was measured,
reported, and not used):

* **route A** — Tier 1 automatic import: `enemy.transform.json` +
  `import/enemy.config.json` → `import/enemy.px` + `import/enemy.json`.
  Numbers in `art-t-tier1-import.md`, finding 5.
* **route B** — a hand-traced archetype: `registry/archetypes/
  enemy_top.archetype.json` + `library_src/ship/example_ship_enemy.json`
  + golden `tests/golden_lib/ship.enemy.json`.  This document.

Both routes use the same cell grid as the fidelity metric
(`scale` 0.087, `centre_column` 517.247126, `top_row` 139.252874,
canvas 48×66), so the two IoU numbers are directly comparable.

## The numbers

| route | drawn cells | render cells | ref covered | missing | extra | **silhouette IoU** |
|---|---|---|---|---|---|---|
| A — Tier 1 import (the `.px` fragment) | 884 | 1288 | 886/886 | 0 | 402 | **0.687888** |
| B — this archetype | 634 | 1134 | 884/886 | 2 | 250 | **0.778169** |

Reference mask for `enemy.png` on this grid: **886 cells**.

Colour fidelity on route B is exact where the two agree: of the 881
reference cells that are also in the traced mask, **881 render with the
reference's own tone** (3 reference cells fall outside the traced mask
and are covered by the outline instead).  `arcforge test` PASS on all
five assertions — `dimensions [48,66]`, `palette_size` observed 5 ≤ 16,
`anchor_inside_canvas origin` at `[24,57]`, `bbox_margin` observed 1 ≥ 0,
`silhouette_area` observed 0.3580 ∈ [0.30, 0.45] — with **no
`E_CLIPPED`/`W_CLIPPED`**, from both the C CLI and the Python oracle.
Frame hash `a92e9d29e8efa975bf009f89a32914148f9d18fe2aa4dd273ae3d6e3a735fb66`
is identical from `build/arcforge_render_harness` and from
`arcforge_ref.frame_hashes` (that pair is what the hand-written golden
records).

## Finding 1: `mirror: "x"` cannot express this art, so both halves are authored

Route B was supposed to be able to author one half and let the
archetype mirror it.  It cannot, and the reason is a half-cell mismatch
that `art-t-tier1-import.md` finding 3 already predicts.

`mirror: "x"` was pinned empirically with a throwaway probe archetype
(one `rect` per row, rendered, read back, deleted):

| authored rect | rendered cells | pairing |
|---|---|---|
| `x=3, w=1, y=10` | 3 and **45** | 3 + 45 = **48** |
| `x=5, w=3, y=12` | 5,6,7 and 41,42,43 | 5 + 43 = **48** |
| `x=23, w=2, y=14` | 23,24,25 | 23 + 25 = **48** |
| `x=0, w=1, y=16` | 0 only | mirror 48 is off-canvas, clipped |

so `mirror: "x"` reflects about integer axis `a` as `x ↦ 2a − x`, with
`a = floor(W/2) = 24` by default — **sum 48**.

The reference art is **sum 47**: its raw mask agrees with `x ↦ 47−x` in
**874/1225** foreground cells and with `x ↦ 48−x` in only **96/1225**.
Sum 47 needs `2a = 47`, i.e. `a = 23.5` — not an integer, and
`mirror_axis` only accepts an integer metric or parameter.  No setting
of `mirror_axis` reproduces the art.

(Route A does not have this problem because `ref_import.apply_symmetry`
merges the pair `(x, W−1−x)` = sum 47 directly, in the importer, before
anything is rasterised.)

**Consequence:** `enemy_top` carries no `mirror` on any shape; the left
and right halves are both written out.  The generator that produced the
file rasterises its own output and asserts the resulting cell set equals
the traced set exactly (round-trip check), so the authored JSON cannot
drift from the trace.

`symmetric: true` is deliberately **not** set: the field asserts exact
mirror symmetry about `$cx` (sum 48) and the art is sum 47.  It would be
a false claim even though `enemy_top` is not size-parametric and so
never reaches the sweep that reports `E_BODY_ASYMMETRY`.

## Finding 2: the draw policy — details full, hull eroded

Route A's failure mode is `art-t-tier1-import.md` finding 2: the style
pack draws an outer outline *outside* whatever it is given, so a trace
that already contains the reference's own dark edge gets a double
outline and the IoU collapses.  `enemy.png` is the worst case (finding
5 there): 81.4 % soft-edged pixels → a jagged cell boundary → a ring of
**404** cells on an 884-cell fragment.

Route B therefore decides *per cell* what to draw, in two classes:

* **detail cells** — any tone other than `outline.base` (282 cells:
  red cockpit stripe, slate band, rails, nozzle steel).  Drawn at full
  extent; their colour *is* the trace, so nothing is eroded.
* **hull cells** — `outline.base`.  Dropped when the style pack's own
  outline would put the cell back anyway (a 4-neighbour of a kept
  cell), kept when it would not, so no reference silhouette cell can
  silently vanish.

Four policies were measured against the 886-cell reference:

| policy | drawn | render | ref covered | missing | extra | **IoU** |
|---|---|---|---|---|---|---|
| draw the full mask M (what route A imports) | 884 | 1288 | 886/886 | 0 | 402 | 0.687888 |
| details full + hull interior only (v3) | 586 | 1024 | 836/886 | 50 | 188 | 0.778399 |
| **v3 + hull cells the ring cannot restore (v3b, chosen)** | **634** | **1134** | **884/886** | **2** | **250** | **0.778169** |
| uniform erosion of everything (option B) | 470 | 844 | 791/886 | 95 | 53 | **0.842386** |

**Option B scores highest and is wrong.**  It erodes every cell the same
way, which shrinks the silhouette until the auto-outline lands close to
the reference boundary — the metric rewards the shrink — but it deletes
**40 detail cells, 36 of them the wingtip rails** (`x = 3` and
`x = 44`, rows 41–62), i.e. the most recognisable feature of this
sprite, plus the nose and canopy detail edges.  IoU alone cannot choose
between these policies; it prefers art that has been eaten away.

v3 vs v3b is the opposite trade: v3 keeps 50 reference cells invisible
(0.778399) to save 0.000230 IoU over v3b, which shows 884 of 886.
Chosen **v3b** — 48 more reference cells visible for a rounding-error
cost, and no cell of the traced silhouette disappears.

What route B buys over route A, beyond +0.090 IoU: the internal
1-wide gaps (`x15` wing/pod, `x20`/`x27` pod/centre, the holes) stay
transparent instead of being filled, and the outline ring lands *on* the
reference boundary rather than outside it.

## Finding 3: adding an archetype perturbs two pinned snapshots

Both showed up only when `make check` was run after the new files
existed; both have a documented precedent in-tree.

1. **`tests/test_m43_parity.py` lint-stats snapshot.**  It pins
   `(archetypes, recipes, styles) == (15, 24, 8)` with the comment
   "the snapshot exists to catch silent registry growth, so it moves
   with the card that adds the archetype (and only with that)".  A
   second archetype card moves it again: **15 → 16**.
2. **`tests/test_m55_gen.py` seed matrix.**  The test asserts that the
   fixed seeds exercise *both* rejection-counter sort rules — a
   multi-code run and a count tie.  `tools/gen_assets.py` picks from
   `sorted(reg["archetypes"])` when `--archetype` is omitted, so adding
   `enemy_top` re-rolls the generated corpus for every seed: seed 83
   (the run that used to be both multi-code *and* tied) now rejects
   once.  The test's own comment already records this class of change —
   "CARD-L1 changed the pilot archetype pool, so these fixed seeds
   replace distributions that no longer produce both sort cases" — so
   the seeds were re-picked the same way: **83 → 19**, which under the
   16-archetype pool rejects three codes with a count-1 tie
   (`W_FEATURE_TOO_SMALL` 3, `DUPLICATE` 1, `W_OCCLUDED` 1), i.e. both
   rules in one run.  The seed list lives only in that test; it is not
   `gen_prng.SEEDS` and is not recorded in `tests/prng_vectors.json`.

`tests/test_render_parity.py` needed no logic change — its `LIB_SHIP`
glob already finds `example_ship_enemy.json` — only its "four Tier 2
assets" comments, now five.

## What was added (new files only)

| file | role |
|---|---|
| `registry/archetypes/enemy_top.archetype.json` | route B body plan, 133 rect shapes in 8 parts |
| `library_src/ship/example_ship_enemy.json` | example asset `ship.enemy`, no animations |
| `tests/golden_lib/ship.enemy.json` | hand-written golden, one frame (`base/0`) |
| `library_src/ship/enemy.transform.json`, `import/enemy.config.json`, `import/enemy.{px,json}` | route A |
| `docs/experiments/art-t-tier2-enemy-archetype.md` | this file |

Parts and layers: `nose`, `fuselage`, `nacelles` on `body`; `wings`,
`rails` on `back` (they never touch a body-layer cell, so the style
pack's `separate_layers: ["back"]` inner-outline rule never fires);
`canopy`, `engines` on `foreground`; `root` empty.  Fills are the two
ramp parameters — `red.*` → `$body_ramp.*`, `steel.*` → `$trim_ramp.*`,
hull → literal `outline` — so `body_ramp: red, trim_ramp: steel`
reproduces the reference palette exactly and a different ramp restyles
the sprite without touching geometry.  Anchors: `origin [24,57]`,
`nose [24,2]`, `cockpit [24,20]`, `wing_l/r [9,46]/[38,46]`,
`tip_l/r [3,50]/[44,50]`, `engine_l/r/c [17,58]/[30,58]/[24,58]`;
hurtbox `[16,13,16,46]`.

**No animations.**  The reference is a static sprite, so the archetype
declares `animations: {}` and the golden carries only `base/0`.  An
idle template can be added later by the owner without touching the
geometry; nothing here claims a frame the reference does not have.

## Scope

No compiler, schema, recipe, style or language change.  No machine
behaviour change (root `src/` untouched).  `tests/golden/` and
`tests/roms/` untouched; the only golden written is the new
`tests/golden_lib/ship.enemy.json`.  Art judgements — whether this
sprite should be eroded, whether it wants an idle — are the owner's,
not this card's.
