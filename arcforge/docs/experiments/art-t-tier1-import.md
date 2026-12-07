# ART-T: Tier 1 import -- what a direct reference import actually buys

Card: **ART-T** task 3 (Tier 1 automatic import: reference picture ->
ArcForge).  Recorded under root `AGENTS.md` rules 7/8.

## What was built

`tools/ref_import.py` implements the importer `docs/PX_FORMAT.md` lists
as planned M2 ("image -> quantize to style pack -> `.px`"): it samples
the reference with the fidelity metric's own block rule, quantises every
foreground pixel to its nearest `arcade_16` tone, takes the majority tone
per cell, and emits a `px 1` fragment plus an asset document that hosts
it through `custom` on the `pixel_sprite` archetype.

Four runs, one config each under `library_src/ship/import/`:

| run | config | symmetry | swap | fragment fg cells | render fg cells | silhouette IoU |
|---|---|---|---|---|---|---|
| (a) | `symmetric_red.config.json` | mirror | – | 1146 | 1348 | **0.841988** |
| (b) | `asymmetric.config.json` | none | – | **1135** | 1338 | **0.848281** |
| (c) | `palette_swap_blue.config.json` | mirror | `red`→`blue` | 1146 | 1348 | **0.841988** |
| (d) | `enemy.config.json` | mirror | – | 884 | 1288 | **0.687888** |

Run (d) is the second reference picture, `library_src/ship/enemy.png`
(1024×1024), imported with the same grid rule and `arcade_16` roles.
It is the only run whose numbers are driven by the *art* rather than by
the pipeline — see finding 5.

All four: `validate` PASS, `test` PASS, **no `E_CLIPPED`**, 0
diagnostics, every colour inside the style pack, ≤ 16 roles.
Re-running each config reproduces the committed `.px` and `.json` byte
for byte.  Import wall time ≈ 1.4 s each for (a)–(c) (measured, never
written to a committed file -- rule 11).

## Finding 1: the import reproduces the metric's reference mask exactly

Run (b)'s fragment is foreground in **1135** cells -- the fidelity
metric's reference count, exactly.  This is by construction: the
importer uses `sprite_fidelity.cell_block` and the same "strictly more
than half of the block" rule, so fragment mask == metric reference mask.
Consequence for the comparison in task 4: a Tier 1 fragment scores
IoU 1.000 against the *reference cells*, and any number below that comes
from what the renderer does on top, not from the import.

## Finding 2: the style pack adds an outer outline, and that alone costs the IoU

`arcade_16` sets `outline.mode = "outer"`, so the renderer draws an
outline around whatever the fragment supplies.  Measured directly
(render vs fragment, cell by cell):

| run | added | removed | recoloured |
|---|---|---|---|
| (a) | 202 × `outline.base` | 0 | 0 |
| (b) | 203 × `outline.base` | 0 | 0 |
| (c) | 202 × `outline.base` | 0 | 0 |

Nothing is ever removed or recoloured -- the render is exactly
`fragment ∪ outline ring`.  In all three runs the intersection with the
reference equals the full reference count (1135), i.e. **the reference
silhouette is a subset of the render**, so

```
IoU = |reference| / |render| = 1135 / 1338 = 0.848281   (run b)
```

A pixel-perfect import therefore cannot score 1.0: the auto-outline
sticks out ~203 cells beyond the reference art's own silhouette.  The
reference picture already has dark edges (they quantise to
`outline.base` *inside* the fragment), so the rendered sprite ends up
with a double outline.  This is a property of pairing `pixel_sprite` with
a style pack whose outline mode is `outer`, not a bug in either.

**For task 4's comparison:** Tier 1 (0.848) and Tier 2 (0.8494) land
within 0.001 of each other for *opposite* reasons -- Tier 1 loses only to
the added outline, Tier 2 only to re-authored geometry.

## Finding 3: the grid's mirror axis is half a cell off the art's axis

Run (a) enforces symmetry by merging cell pairs `(x, 47-x)`.  The
reference picture is mirror-symmetric about **reference column 256**
(self-mirror IoU 0.9929), but the fidelity metric's cell grid -- which
anchors cell `W/2`'s block *centred* on `centre_column` 256 -- has its
mirror boundary at reference column **253**, half a block (`B/2` = 3.62
reference pixels) to the left.  Measured:

| mask | self-mirror IoU over `x -> 47-x` |
|---|---|
| reference silhouette, pixel space, axis 256 | 0.9929 |
| reference cells, shipped `centre` anchor | **0.8668** |
| reference cells, `left` anchor (boundary at 256) | 0.9605 |

So forcing cell-space symmetry merges two cell columns that are not
mirror images of each other: run (a)'s fragment gains a net 11 cells
(1135 → 1146) and loses 0.0063 IoU against run (b).

The shipped metric was **not** changed for this.  Among the readings the
transform sentence admits, `centre` + `ceil` is the only one that
reproduces the card's `ref = 1135` exactly (see
`art-t-fidelity-baseline.md`), so it stays; the `left` reading would fix
the symmetry axis at the cost of the card's own reference count.  The
card's baseline triple is unreproducible either way, so neither reading
can be chosen by chasing it.  Recorded here so the owner can rule on it.

## Finding 4: the palette swap touches roles and nothing else

Run (c) is run (a) with `swap: {"red": "blue"}`.  Comparing per-cell
**roles** (not legend characters -- characters are renumbered because the
role sort order changes): **0 cells differ** after applying
`red.* -> blue.*` to run (a).  Geometry, foreground count (1146), render
count (1348) and IoU are identical to run (a) to the last digit.  That is
the `PX_FORMAT.md` claim -- "palette-role based (so style packs can
restyle it)" -- demonstrated end to end without editing a pixel
character.

## Finding 5: the second reference costs IoU because its edges are soft

Run (d) imports `enemy.png`.  Same importer, same grid rule, same style
pack — and the IoU drops from 0.842 to **0.687888**, because of one
property of the picture: **81.4 % of its foreground pixels are
soft-edged**, so the ">50 % of the block" cell boundary steps by a
fraction of a pixel from cell to cell instead of following a straight
line.  The result is a fragment whose perimeter is nearly twice as long
per cell as the fighter's:

| run | fragment | outline ring the style pack adds | render | IoU |
|---|---|---|---|---|
| (a) fighter | 1146 | 202 | 1348 | 0.841988 |
| (d) enemy | 884 | **404** | **1288** | **0.687888** |

Nothing is removed or recoloured here either: the reference mask is a
*subset* of the render (0 of 886 reference cells missing), so the score
is exactly

```
IoU = |reference| / |render| = 886 / 1288 = 0.687888
```

i.e. the whole loss is the auto-outline.  A rougher traced silhouette
means a longer ring, and a longer ring costs more IoU against a
reference that already contains its own dark edge.  This is the same
mechanism as finding 2, amplified by the art — not a pipeline defect.

## Contrast with Tier 2

| | Tier 2 (`fighter_top`) | Tier 1 (import) |
|---|---|---|
| `arcforge test` | **FAIL** `E_CLIPPED /animations/idle/2` | **PASS**, no clipping |
| silhouette IoU | 0.849430 | 0.848281 (run b) |

The clipping belongs to the re-authored flame animation, not to the
pipeline (see `art-t-tier2-clipping.md`).

For the second reference the same two routes were run side by side and
are recorded in `art-t-tier2-enemy-archetype.md`: import run (d) scores
0.687888, the hand-traced archetype scores **0.778169**.

## Scope

`tools/ref_import.py` is a host-side tool: no compiler, schema, recipe or
language change, no new CLI command on `arcforge`.  Outputs live under
`library_src/ship/import/` (new files only); renders go to the gitignored
`out/art_t/`.  `tests/test_art_t_tier1.py` pins the numbers above in the
fast gate.
