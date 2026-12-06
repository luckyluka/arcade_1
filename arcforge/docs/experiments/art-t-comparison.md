# ART-T task 4: Tier 1 import vs Tier 2 authored art

Card: **ART-T** task 4.  Companion sheets (gitignored, regenerate with
`python3 tools/make_art_t_sheets.py --compare`):

* `out/art_t/art_t_comparison_sheet.png` -- the six panels below
* `out/art_t/art_t_tier2_contact_sheet.png` -- the four Tier 2 variants

Sheet layout, left to right, top row first:

| | col 0 | col 1 | col 2 |
|---|---|---|---|
| **row 0** | reference (1:1) | TIER2 `ship.fighter_red` | TIER1 (a) `symmetric_red` |
| **row 1** | TIER1 (b) `asymmetric` | TIER2 `ship.fighter_blue` | TIER1 (c) `palette_swap_blue` |

Every render is drawn at 7:1 (the transform's `1/scale_ref_per_cell`)
with its foreground bounding box aligned to the reference's, so all six
are at one scale.

## The numbers

All IoU figures come from `tools/sprite_fidelity.py` on the committed
reference and transform.  `ref-only` = reference cells the render does
not cover; `over` = render cells the reference does not have.

| asset | tier | frag cells | render | inter | union | **IoU** | ref-only | over | colours | `arcforge test` |
|---|---|---|---|---|---|---|---|---|---|---|
| `ship.fighter_red` | 2 | – | 1297 | 1117 | 1315 | **0.849430** | 18 | 180 | 9 | **FAIL** `E_CLIPPED` |
| `ship.fighter_blue` | 2 | – | 1297 | 1117 | 1315 | **0.849430** | 18 | 180 | 10 | **FAIL** `E_CLIPPED` |
| `ship.fighter_gold` | 2 | – | 1297 | 1117 | 1315 | **0.849430** | 18 | 180 | 8 | **FAIL** `E_CLIPPED` |
| `ship.fighter_steel` | 2 | – | 1297 | 1117 | 1315 | **0.849430** | 18 | 180 | 8 | **FAIL** `E_CLIPPED` |
| (a) `symmetric_red` | 1 | 1146 | 1348 | 1135 | 1348 | **0.841988** | 0 | 213 | 8 | PASS |
| (b) `asymmetric` | 1 | 1135 | 1338 | 1135 | 1338 | **0.848281** | 0 | 203 | 10 | PASS |
| (c) `palette_swap_blue` | 1 | 1146 | 1348 | 1135 | 1348 | **0.841988** | 0 | 213 | 8 | PASS |

Reference silhouette: **1135 cells**.  Palette budget: 16; every asset is
inside it and every colour is an exact `arcade_16` tone.

## What the table says

**1. The two tiers land within 0.0011 of each other -- for opposite
reasons.**

```
TIER2 (b-authored)   IoU 0.849430   misses  18 reference cells, overshoots 180
TIER1 (b) (import)   IoU 0.848281   misses   0 reference cells, overshoots 203
```

Tier 2's loss is **geometry**: it fails to cover 18 reference cells and
adds 180 of its own.  Tier 1's loss is **the style pack's auto-outline**:
the import covers the reference silhouette *completely* (`ref-only = 0`,
intersection = 1135 = the whole reference) and loses only to the
`arcade_16` outer outline, which adds 203 `outline.base` cells around the
fragment and removes nothing (measured cell by cell in
`art-t-tier1-import.md`, finding 2).

Put differently: a pixel-perfect import cannot score above
`1135 / (1135 + outline)`, and Tier 2's re-authored art happens to
overshoot less than that outline does.

**2. Tier 2's four colour variants are silhouette-identical.**  All four
report 1297 / 1117 / 1315 / 0.849430 -- they differ only in palette, so
the colour axis costs nothing in fidelity.

**3. Symmetry costs the import 0.0063 IoU.**  (a) 0.841988 vs (b)
0.848281.  Forcing cell-space symmetry merges cell columns that are not
mirror images because the grid's mirror boundary sits at reference column
253 while the art's own axis is column 256 (see
`art-t-tier1-import.md`, finding 3).  Visually the two are
indistinguishable on the sheet.

**4. Only Tier 1 passes `arcforge test`.**  All four Tier 2 assets FAIL
with `E_CLIPPED /animations/idle/2` (2 px, the flame tip plus the
`[0, 2]` flicker); all three Tier 1 imports PASS with zero diagnostics
and zero clipped pixels.  The clipping is a property of the re-authored
flame animation, not of the pipeline (`art-t-tier2-clipping.md`).

**5. The palette swap is free.**  (c) is geometrically identical to (a)
-- same fragment cells (1146), same render cells (1348), same IoU to the
last digit -- with `red.*` rewritten to `blue.*` in the legend only.  The
sheet's row-1 col-1/col-2 pair shows the same restyle arriving by a
different route (a re-authored Tier 2 variant vs a role swap).

## Wall time

Measured with `time.perf_counter()` inside `tools/ref_import.py`
(printed, never written to a committed file -- rule 11):

| run | import wall time |
|---|---|
| (a) `symmetric_red` | ≈ 1.39 s |
| (b) `asymmetric` | ≈ 1.42 s |
| (c) `palette_swap_blue` | ≈ 1.45 s |

Each run covers sampling + quantisation + `.px` emission + an
oracle render + the full fidelity metric.  The C CLI's own `validate` and
`test` add two subprocess spawns each.

## Determinism

* re-running each config reproduces the committed `.px` and asset JSON
  **byte for byte** (`tests/test_art_t_tier1.py`);
* both contact sheets hash identically across runs;
* the Tier 2 `out/` tree is identical across two full render passes
  (digest `9740a9e2…`, 32 files);
* ASAN `detect_leaks=1` over `validate` + `render` for all four Tier 2
  assets: rc 0, 0 reports, 0 stderr bytes.

---

# The five questions (task 4)

Every number below was measured in this repository with
`tools/sprite_fidelity.py`, `tools/ref_import.py`, `tools/make_art_t_sheets.py`
or the shipped `build/arcforge` CLI.  Anything not measured says so.

## Q1. How much of the reference does Tier 1 keep compared with Tier 2?

**Silhouette** (reference = 1135 cells):

| | cells of the reference it covers | of the reference | cells it adds | IoU |
|---|---|---|---|---|
| Tier 1 (b) `asymmetric` | **1135** | **100.0 %** | 203 (auto-outline) | 0.848281 |
| Tier 2 `fighter_red` | **1117** | **98.41 %** | 180 | 0.849430 |

Tier 1 keeps the *whole* reference silhouette (`ref-only = 0`) and loses
IoU only to the style pack's outer outline.  Tier 2 misses 18 reference
cells (1.59 %) and draws 180 cells of its own, but overshoots less than
the outline does, so its IoU is 0.001149 higher.

**Colour.**  Distance from each cell's reference foreground mean RGB to
the rendered cell colour, on the **same 1117 cells both renders cover**:

| | mean ΔRGB | median | p90 | max | cells ≤ 32 |
|---|---|---|---|---|---|
| Tier 2 `fighter_red` | **88.1** | 77.3 | 168.8 | 322.7 | 14.1 % |
| Tier 1 (b) `asymmetric` | **55.0** | 51.7 | 98.7 | 171.4 | 23.8 % |

On all 1135 reference cells Tier 1 (b) is 54.7 mean / 51.3 median;
Tier 1 (a) (symmetry forced) is 67.0 mean.  Colour counts: the reference
holds **25 169 distinct foreground colours**; the renders hold **8–10**,
every one an exact `arcade_16` tone inside the 16-colour budget.

## Q2. What breaks when the picture is not on a true pixel grid?

The block is `1/0.138 = 7.2464` reference pixels per side, so no cell
samples a whole number of pixels.

**Blocks are uneven.** Over the 48x66 grid, block widths are
`{7 px: 2376, 8 px: 792}` and heights `{7 px: 2400, 8 px: 768}` -- a
quarter of every block side is 8 px, three quarters 7 px, and the extra
pixel lands on different cells depending on sub-pixel position.

**The silhouette is decided on those uneven blocks.**

* 1280 cells contain at least one foreground pixel; the majority rule
  keeps 1135 and drops **145 (11.3 %)** as less-than-half;
* **326** of the touched blocks contain *both* foreground and background
  pixels (they straddle the threshold) -- their in/out status is a vote,
  not a fact;
* re-sampling the same grid by the block's centre pixel instead of the
  majority changes **20 cells** (16 majority-only, 4 centre-only),
  mask-vs-mask **IoU 0.982441**; against the Tier 2 render the score
  moves 0.849430 → **0.840304** (-0.0091) and against Tier 1 (b)
  0.848281 → **0.839312** (-0.0090).

**Colour breaks harder than geometry.** The image holds **26 927
distinct RGB colours** (25 169 in the foreground); **0 of 59 061
foreground pixels (0.0 %)** is an exact `arcade_16` tone -- mean distance
to the nearest tone **38.7**, max **95.7**.  Because each block votes
over different sets of those colours, **265 of 1135 cells (23.3 %)** get
a *different* majority tone if you sample the block centre instead of
the whole block.  The reference's 25 169 colours collapse to 8–10 tones
in the render.

## Q3. Which steps of Tier 2 could be automated, which need judgment?

The hand trace took six steps (card's account).  Status of each, with
evidence:

| # | step | status | evidence |
|---|---|---|---|
| 1 | read part coordinates from the picture | **judgment** | no part-segmentation tool exists; Tier 1 does silhouette + tone automatically (1135 cells, 1.73 s) but names no parts.  Time not measured. |
| 2 | write polygons and rect rows with mirror | **partly automatable** | the archetype is declarative JSON: 7 parts, **38 shapes (30 rect, 6 poly, 2 ellipse)**, 8639 bytes; emitting them from a coordinate table is transcription, but the table comes from step 1.  No generator built -- not measured. |
| 3 | fix the forked nose (mirrored poly tip between columns) | **judgment** | no tool caught it: `lint`'s 16 warnings are all pre-existing (1x `W_CLIPPED` `recipe:energy_sword:example#1`, 15x `W_OCCLUDED` `humanoid_front_pilot`) and **0 mention `fighter_top`**; found by rendering and looking.  Not automated, not measured. |
| 4 | shift the art 1 px down | **detection automated, fix is judgment** | `arcforge test` reports it exactly: `E_CLIPPED /animations/idle/2`, "2 pixel(s) fall outside the canvas", `observed 2, expected 0`, on all four Tier 2 variants; frames 0/1/3 report 0. |
| 5 | make the cell 66 tall | **detection automated, fix is judgment** | same diagnostic; the choice shift-vs-enlarge-vs-trim is the author's. |
| 6 | render and compare | **automated** | fidelity metric 0.83 s end-to-end (19 checks), 4 goldens x 5 frames, both contact sheets. |

So: steps 4–6 are (or can be) machine-driven; steps 1–3 need a person
or a tool that does not exist yet.

## Q4. What would a 20-sprite batch cost?

**Tier 1 only** -- measured, three end-to-end runs of one config
(sampling + quantisation + `.px`/asset emission + oracle render + full
fidelity metric + C `validate` 0.04 s + `test` 0.05 s):

| run | wall time |
|---|---|
| 1 | 1.95 s |
| 2 | 1.89 s |
| 3 | 1.84 s (inner `wall_ms` 1730) |

**20 sprites x 1.89 s = 37.9 s** of machine time, plus per sprite a
hand-authored transform (3 numbers: `scale_ref_per_cell`,
`centre_column`, `top_row` -- authoring time **not measured**) and the
human look at the result (**not measured**).

**Tier 2 parametric family** -- one hand trace in the six steps above
(wall time **not measured**; the card gives the step count only), then
the colour axis is free: four asset docs of **409 / 436 / 436 / 437
bytes**, all four silhouette-identical (1297 / 1117 / 1315 / 0.849430 --
the colour axis costs **0** fidelity).  A 20-variant family of one shape
= 1 trace + 20 x ~430-byte docs; 20 distinct shapes = 20 traces (cost
**not measured**).

## Q5. What did the pipeline not handle?

* **Animation.** All three Tier 1 assets ship `"animations": {}` -- **0
  frames**.  Tier 2 has `idle`: 4 frames, 12 fps, flame offsets
  `[0,1] / [0,2] / [0,1]`.  The input is a single still, so there is
  nothing to derive motion from; no auto-animation was attempted (not
  measured).
* **Hit frames.** **0** hit frames in either asset and none in the
  reference picture; nothing to import, nothing tested further (not
  measured).
* **Outlines.** Never authored.  The style pack's `outer` pass adds
  **203 `outline.base`** cells (and removes 0, recolours 0), while the
  reference's own dark edges already quantise to `outline.base` in
  **407 of 1135** fragment cells (35.9 %) -- **610 of 1338** render cells
  (**45.6 %**) end up outline-coloured, i.e. a double line.  `outline`
  exists only in `schema/style_pack.schema.json`; there is no per-asset
  override, so an imported fragment cannot switch the pass off.
* **Highlights / panel lines.** Sub-cell detail does not survive the
  majority vote: **145 of 1280** touched cells are dropped outright,
  **265 of 1135 (23.3 %)** cells change tone under a different sampling
  of the same block, and 25 169 reference colours collapse into 10
  roles; colour agreement with the reference block mean is mean ΔRGB
  **55.0** (median 51.7).  Whether one specific highlight or panel line
  survived was **not measured** cell by cell.

## Does the palette swap (run c) look right?

Objective facts (the visual call is the owner's -- panel **row 1, col 2**
of `out/art_t/art_t_comparison_sheet.png`):

* run (c) differs from run (a) in **670 of 3168 pixels**, in exactly
  three colour pairs:

  | from (a) | to (c) | pixels | role |
  |---|---|---|---|
  | (230, 48, 54) | (48, 110, 230) | 384 | `red.base` → `blue.base` |
  | (255, 140, 120) | (140, 190, 255) | 174 | `red.light` → `blue.light` |
  | (120, 20, 32) | (24, 50, 120) | 112 | `red.shadow` → `blue.shadow` |

  384 + 174 + 112 = 670, exactly run (a)'s `red.*` cell counts.
* **Colours not in the `red` ramp were untouched**: the other **678
  opaque pixels** (`outline` 626, `steel.*` 46, `skin.light` 6) are
  byte-identical between (a) and (c).
* **Colours not in *any* ramp do not exist here**: quantisation maps
  every reference pixel onto one of the 16 tones first, so
  `colours_outside_style_pack == []` (pinned in
  `tests/test_art_t_tier1.py`) and **0** opaque pixels in either render
  are non-exact tones.
* Geometry is unchanged: 1146 fragment cells, 1348 render cells, IoU
  0.841988 -- identical to (a) to the last digit; **0 cells differ**
  after applying `red.* → blue.*` to (a)'s roles.

## 512 vs 1024: what full size would change

The committed reference is **512x512** (PNG IHDR) while the card's
0.871 baseline was measured on the **1024x1024** original.  Every Tier 1
number above comes from the downscaled file, so it is a lower bound on
what a full-size Firefly image would give.

Would change at full size (**reasoned, not measured** -- the 1024 file
is not in the repository):

* **the reference mask's identity** -- the card's own triple (0.871,
  ref 1135, render 1297) implies ~1132 overlapping cells against our
  1117 with the *same two counts*, i.e. the difference is which cells
  overlap, exactly what sharper, un-blurred edges change;
* **the per-cell majority tones** and hence the fragment's role counts
  -- a block averages 52.5 pixels now and ~210 at full size, so each
  vote has 4x the samples, and the 326 threshold-straddling blocks are
  currently decided on 2x-smoothed edge pixels;
* **both tiers' IoU** against that mask, and the **25 169** distinct
  colour count (downscaling blends colours; the full-size count is not
  measured);
* **the colour-agreement numbers** (mean ΔRGB 55.0 / 88.1), since each
  reference block mean is computed from smoothed pixels.

Would **not** change: palette-budget compliance (0 colours outside the
pack, by construction), the fact that the style pass only ever *adds*
outline cells (its count would simply follow the mask), the palette-swap
identity (0 cells differ -- resolution-independent), determinism,
`validate`/`test` PASS, and the mechanism itself: Tier 1 keeps the
reference silhouette exactly, Tier 2 keeps re-authored geometry.
