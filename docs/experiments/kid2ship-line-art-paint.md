# kid2ship line art: the hull was painted with its own ink

**Date:** 2026-12-17 · **Status:** delivered · **Scope:** `kid2ship/kid2ship.py`
(role split + fill for a drawing with no dominant hue); the silhouette defect in
§5 is measured here and **not** fixed.

The 30 AI line drawings in `kid2ship/assests_ai_ff/` were run through the tool
with a real ArcForge root for the first time:

```
.venv/bin/python3 kid2ship/kid2ship_batch.py kid2ship/assests_ai_ff \
  --out <out> --root <scratch arcforge root> --install --overwrite
```

| | `assets_ai_ff_out_root/` (before) | `assets_ai_ff_out_fixed/` (after) |
|---|---|---|
| ok / failed | 30 / 0 | 30 / 0 |
| validate+test+render | 90 PASS | 90 PASS |
| `within_target` | **28 / 30** | **30 / 30** |
| colour reference | ink 23, pigment 7 | pigment 28, ink 2 |
| reference euclid | max 49.08, mean 4.41 | max **10.39**, mean **0.35** |
| `pigment_rgb` | 27× `(255,255,255)`, 3 grey | `(255,255,255)`×29, `(254,255,255)`×1 |
| silhouette (opaque cells) | unchanged | unchanged (this card only repaints) |

The overview tiles went from black slabs with white holes to white hulls with
black detail — i.e. from "the ink everywhere" to "the sheet, plus the ink".

## 1. The role split fired on every cell a line passes through

`--dark-region-coverage` (default **0.18**) says "this cell is a mark". On a
line drawing a single 2 px line in a ~3.3 work-px cell clears 0.18 easily, so
`dark_detail` — which for a monochrome drawing *is* `trim`, because
`hue0 is None` makes `body = fg` — claimed **41–50 % of the silhouette**
(measured over `fg`; crayon: red_kid 27 %, green_kid 8 %). Every claimed cell
was painted with the ink ramp, and the paper survived as scattered holes.

Sweep on 4 drawings (old code, `--dark-region-coverage` as the only variable;
validate/test/render PASS at every value):

| threshold | a001 ink cells | a011 | a013 | a072 |
|---|---|---|---|---|
| 0.18 | 57 % | 49 % | 73 % | 61 % |
| 0.35 | 38 % | 41 % | 58 % | ~30 % |
| **0.50** | **19 %** | **31 %** | **45 %** | **9 %** |
| 0.65 | 7 % | 13 % | 22 % | ~4 % |

**Fix.** A cell is a mark when the mark *dominates* the cell. The threshold is
now chosen by whether there is a hue to key the body on:

* `hue0 is None` → `--ink-cell-coverage`, default **0.50** (this card; the
  default was lowered to **0.30** the same day after the user reported the
  overcorrection -- see §7);
* hue present → `--dark-region-coverage`, 0.18, unchanged (it exists to catch a
  black engine area inside a coloured hull, where hue has already separated the
  two and only region-growing is missing).

`hue0 is None` is the flag available *before* the split; `pigment_colour`'s
`line_art` cannot be used there because it is measured on the body, and the
split is what creates the body. The two were checked against each other on all
32 drawings (30 line + 2 crayon): **32/32 agree** (`hue0` 5°/165° on the crayon
drawings, `None` on all 30 line drawings).

## 2. The fill was measured on the painted body, so it turned grey

Raising the threshold alone made things worse: `body` keeps every cell the
marks do not dominate — still up to 49 % ink — and `pigment_colour` measured
the fill on it. Two failures, both measured on `a015`:

* `pigment_rgb` fell from the page's `(254,254,254)` to **`(182,183,183)`**:
  the strongest (here: palest) half of a half-ink body is no longer the sheet;
* `line_art` flipped to **False** (median body distance no longer under 12 % of
  the darkest mark), so `drawn_trim` was not built, `differs_from_steel`
  rejected the grey trim, and the archetype fell back to **`steel`** — a
  blue-grey the page does not contain.

**Fix**, two halves that have to land together:

1. **Which cells** the fill is measured on: `fill_cells` = cells where the
   marks are only a detail (`dark_cov < dark_region_coverage`) for a no-hue
   drawing; the hue-based `body` for a crayon drawing (untouched, which is why
   red_kid/green_kid stay byte-identical).
2. **Which half** of those cells: a line drawing takes the *palest* half — the
   sheet — where a crayon drawing takes the strongest half — the pigment. The
   two branches are symmetric in `pigment_colour`, and `line_art` is now
   computed before the choice because it decides which one runs.

After: `pigment_rgb` = the page in 30/30, `line_art` True in 30/30,
`trim_ramp = drawn_trim` in 30/30.

## 3. The metric: ink vs the ink ramp's own shadow

`make_ramp_palette` derives `shadow = 0.62 × base`, and for line art `base` is
the ink — the darkest mark on the page **by construction**. When the render's
modal colour is that shadow, the acceptance score compares ink with a
deliberately darker copy of ink:

| | ink | `drawn_trim.shadow` = modal | euclid |
|---|---|---|---|
| a013 (before) | 31 | 19 (51 % of cells) | 20.78 (target 20) |
| a072 (before) | 76 | 47 (61 % of cells) | 49.08 |

Both were the 2 failures of the before-run. After the fix the modal colour is
the sheet in 28/30 drawings and only 2 still score against `ink`, at
euclid ≤ 10.39 — but the latent risk is real: any ink-dominant sprite with a
dark ink lands the same way. Not fixed here; if it recurs, anchor the line-art
trim ramp's shadow at the ink instead of scaling it.

## 4. `--length`: keep the default 60

| `--length` | cell grid | sprite vs 480×270 screen |
|---|---|---|
| 60 (default) | 79–89 × 64 | 24 % of the height |
| 96 | 121–139 × 100 | 37 % |
| 128 | 159–183 × 132 | 49 % |

Silhouettes are visibly finer at 96/128 (panel lines, engine detail appear) and
the colour numbers do not move at all — length does not change the role split.
It also magnifies sheet artefacts: at 96/128 `a072`'s registration crosshair becomes
part of the sprite. Decision: **default stays 60**; the cost of a finer
silhouette is screen space, and 270 px of screen is the machine's contract.

## 5. A page frame becomes the silhouette (measured, then fixed)

`cut_out` closes the outline and fills every hole it encloses. Two of the 30
drawings carry a **rectangular page frame**, so the hole being filled is the
whole page:

| | raw mask coverage | after `fill_holes` | fill ÷ raw | rendered sprite opaque |
|---|---|---|---|---|
| A007 | 0.132 | **0.887** | **6.74×** | 92 % |
| A004 | 0.151 | **0.877** | **5.81×** | 89 % |
| next-highest (A071) | 0.181 | 0.690 | 3.81× | 82 % |
| median of the 30 | 0.19 | 0.53 | 2.6× | 61 % |
| A001 (control) | 0.233 | 0.452 | 1.94× | 48 % |

ASCII of `fill_holes(raw)` for A007 — the aircraft is gone, the page remains:

```
 ..............................................................
 .############################################################+
 .############################################################+
 ... (every row the same) ...
 .++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++.
```

The silhouette is therefore a slab and only the dense lines read as detail.
This was **pre-existing**: the opaque fraction is byte-for-byte the same
before and after the paint card (the split and the fill do not touch `fg`).

**Fixed (same wave, second commit).** The frame is exactly the *wall* between
an enclosed hole (the paper inside the sheet) and the flood-reached outside:
mask pixels that have both within reach. The ship's own outline separates two
ENCLOSED regions (its interior and the page), never an enclosed region from
the outside, so it is never part of the wall and stripping the wall cannot
eat the drawing. `cut_out` computes `wall = m & dilate(holes, r) &
dilate(~filled, r)`, removes it, closes and fills again, and accepts the strip
only if the filled area collapses to at most `FRAME_COLLAPSE` (0.70) of the
pre-strip fill; otherwise the old behaviour is kept. The trigger is the fill
ratio itself: `FRAME_FILL_RATIO` = 4.5 against the **post-close** mask
(framed 4.76 and 5.68, largest legit 3.81, crayon 1.00).

**`r` = 2, not 1.** The frames are two work px thick (A004 rows 7-8 with the
paper at 9+; A007 rows 191-192 with paper at <=190 and outside at >=193), so
a 1-px reach only catches the frame row that touches the paper and leaves the
other row as a full-width bar across the sprite (measured after `r` = 1:
a004's top rows 1-3 were 77 of 81 px wide, a007's bottom rows 60-62 were
81 of 81). `r` = 2 reaches both rows. Two simpler rules were tried first and
rejected: a band from the mask bbox (A004's stray marks push the bbox past
the frame, so the band cuts through the plane) and a band from the hole's
bbox (it cuts through the plane directly).

| rendered sprite opaque | before | after |
|---|---|---|
| a004 | 89 % | **44 %** (cell 79x64) |
| a007 | 92 % | **44 %** (cell 65x64) |

After: both render as delta fighters matching the source drawing. Batch over
the 30 drawings: 90/90 checks PASS, `within_target` 30/30, reference euclid
max 0.00 mean 0.00, and **28 of 30 renders byte-identical to the pre-fix
batch** -- the only changes are the two framed drawings (a007's colour
reference also flipped pigment -> ink, since the silhouette changed what gets
measured; still euclid 0.00). `red_kid`/`green_kid` archetypes stay
byte-identical: their fill ratio is 1.00, so the branch never runs for them.
Batch: `kid2ship/assets_ai_ff_out_frame/`.

## 6. Verification

* crayon regression: `red_kid`/`green_kid` with `--root --install` → archetype
  **byte-identical** to HEAD, `git diff --stat -- arcforge/registry` empty,
  `pigment_rgb` unchanged, `region_coverage_used = 0.18`, euclid 0.00, all
  checks PASS;
* batch: 30 ok / 0 failed, 90/90 checks PASS, `within_target` 30/30, 30 distinct
  `arcade_16_drawn_<name>` packs, no `colour error above target` line;
* every install in this work went to a scratch root under `/tmp/opencode`;
  `arcforge/registry`, `tests/golden/`, `tests/roms/` untouched
  (`ship_red_kid.archetype.json` md5 `b41eb0194300120fa5b9a13774614b86`);
* `make clean && make check` + `make check-slow` exit 0, 0 compiler warnings.

## 7. Follow-up (same day): 0.50 erased the panel lines, and the trim painted an invented tone

**Reported by the user after the fix shipped:** *"the fix made some ships not
even ship or shape."* Measured, the after-run had two failure modes:

| rendering | white % of opaque | black % | verdict |
|---|---|---|---|
| a004 | 85 | 6 | blank rectangle (page frame, §5) |
| a007 | 81 | 15 | blank rectangle (page frame) |
| a071 | 79 | 18 | structure gone |
| a070 | 77 | 19 | slab with sparse dots |
| a072 | 73 | 12 | two blank pills |
| a001 (control) | 66 | 29 | ok |

**Cause.** `--ink-cell-coverage 0.50` kept only cells the ink fills
completely; every cell in the 0.18–0.5 band -- a line crossing a cell without
filling it -- went back to `body`, which is painted *paper*. That band is the
panel lines: **13–39 % of the silhouette** per drawing (worst a072 0.39,
a001/a016 0.33, a004/a007 only 0.13/0.15 because their silhouettes are the
page). White on white = no drawing left.

**Threshold sweep at L60** (structure = interior lines that read):

| `--ink-cell-coverage` | look |
|---|---|
| 0.18 (original) | hull flooded with ink (41–50 % trim), paper = holes |
| 0.22 | structure back, starts going black again |
| **0.30** | **best balance** -- 0.28 and 0.34 equivalent to eye |
| 0.50 | blank blobs (the regression) |

**Does higher `--length` solve it instead?** Partly: a line crossing a
smaller cell covers a bigger fraction of it, so cells migrate out of the lost
band into the ink band at fixed threshold 0.50:

| | lost 0.18–0.5 @L60 | @L128 | ink ≥0.5 @L60 | @L128 |
|---|---|---|---|---|
| A070 | 0.30 | 0.13 | 0.10 | 0.19 |
| A072 | 0.39 | 0.20 | 0.09 | 0.20 |
| A016 | 0.33 | 0.14 | 0.21 | 0.29 |
| A001 | 0.33 | 0.17 | 0.15 | 0.23 |

Real, but it does not fix the page-frame slabs (a bigger slab is still a
slab), it magnifies sheet artefacts (a072's crosshair, source captions), and
L128 = 49 % of the 270 px screen. Decision (user): **threshold 0.30, length
stays 60**.

**Second defect exposed by 0.30: the trim ramp painted a colour the page does
not contain.** All line-art trim cells are `dark_detail`, and
`tone[dark_detail] = "shadow"` painted `drawn_trim.shadow = 0.62 x ink`. The
colour score compares the render against the *ink* (§3's latent risk,
recurred): a013 modal 19 vs ink 31 → euclid **20.78** vs target 20, the one
above-target drawing of the first 0.30 run. Fix: for line art the forced tone
is now `base` -- the ink itself (crayon keeps `shadow`, archetypes
byte-identical). All 30 then score euclid **0.00**.

**"Could we use the originals directly?"** Checked: ArcForge's native
importer `arcforge/tools/ref_import.py` (ART-T tier 1, the path
`library_src/ship/` already uses) needs a hand-measured `.transform.json`
per image, quantizes to an *existing* style pack (no measured pigment/ink),
emits a `.px` fragment on `pixel_sprite` (no anchors, no drawn ramp) -- and
its silhouette rule is *"strictly more than half the block is foreground"*,
the very same 0.50 majority rule that caused this regression, with **less**
rescue machinery than kid2ship (no thin-feature recovery, no dark-region
logic). Every path to a ~64-cell 16-colour sprite must decide what a
sub-cell line becomes; kid2ship keeps that decision as a tunable number.

**After (threshold 0.30 + trim tone base):** 30 ok / 0 failed, 90/90 checks
PASS, `within_target` **30/30**, reference euclid **max 0.00 mean 0.00**
(reference pigment 15 / ink 15), `pigment_rgb` the page in 30/30,
`region_coverage_used = 0.30`, red_kid/green_kid archetypes byte-identical.
Batch: `kid2ship/assets_ai_ff_out_t30/`.
