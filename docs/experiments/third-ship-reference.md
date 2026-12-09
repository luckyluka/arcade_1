# A third ship reference: what `bow` looks like against it

Measurement only. No registry, schema, compiler, tool or golden was
changed; no asset was imported. Follows `first-parts-vocabulary.md`
(§1 method, §2 construction rule, §3.5 `bow` recipe) and answers its
own **Limits** entry: *"Two references. The 0.5 separator is a reading
of five data points… A third ship could move it in either direction."*

## The file

`arcforge/library_src/ship/spaceship pixel art top down 439704 uUG.jpg`
— 2304×1792 JPEG, 670 KB, **untracked**, with no `*.transform.json`
beside it (both existing references have one). Measured, not eyeballed:

| fact | value |
|---|---|
| orientation | **top-down, nose right** — mirror 0.799 about the horizontal centreline vs 0.601 about the vertical; the exhaust sits at `x=0` |
| ship + exhaust bbox | 2232×1032 = **2.16:1 landscape** (existing ships: 48×66 = 0.73 portrait) |
| exhaust | **clipped**: column 0 carries 118 foreground pixels inside the ship band |
| background | starfield, `(35,38,69)`; 109 connected components, of which one is the ship — **1.83 % of the foreground mask is stray** (stars + a second small craft) |
| pixel grid | **none**: centre-pixel reconstruction error rises monotonically with the integer factor (f=2 → 1.99, f=4 → 3.32, f=8 → 5.45, f=32 → 13.04), so it is not a nearest-neighbour upscale of a coarser bitmap |
| palette | ~45 colours present after a 64-colour quantisation |

Three of the clashes with the pipeline are cheap and were done
host-side, outside the gate: JPEG→PNG (`convert`, one-off, **not** in
`make check` — non-stdlib), a 90° counter-clockwise nearest-neighbour
turn (verified lossless: rotating back reproduces the original byte for
byte), and star removal by keeping the largest 8-connected component.

**Nothing was committed.** The converted and rotated images live in
`/tmp/opencode/ship3/` only.

## Method, and the gap in it

Same framing as `first-parts-vocabulary.md` §1: 48×66 game frame, nose
socket at cell (24, 2), the ship rasterised at **S = 36 reference px per
cell** (height fit: 2232 px → 61 rows), centred on the ship's own
symmetry axis — the method `enemy.transform.json` uses.

> **Gap.** §1's footprints came from **authored archetype shapes** in
> cell space. Ship 3 has no archetype, so its footprint is derived from
> its silhouette. The two measurements are not the same kind of object
> and the IoU below inherits that.

## Result 1 — the construction rule holds

The nose taper is **exactly** mirror-symmetric: self-mirror IoU
**1.0000** about `x = 894.85` over the first 100 reference rows (row
centres: mean 895.60, sd 1.32). And the widths widen in clean steps of
two. Rasterised at S=36 with the axis on a cell **boundary**:

```
row  2      w=2      row  5..7   w=6      row 10..13  w=9
row  3..4   w=4      row  8..9   w=8      row 14      w=11
```

`+2 per stage`, symmetric about the socket — exactly §2's rule.

**Finding (phase artefact).** Where the symmetry axis sits *within* a
cell decides the parity of every width, and nothing else:

| axis phase | first widths at S=36 | at S=37 |
|---|---|---|
| cell **centre** | 3, 3, 5, 5, 5, 7, 7, 7 | 3, 3, 5, 5, 7, 7, 7, 7 |
| cell **boundary** | 2, 4, 4, 6, 6, 6, 8, 8 | 2, 4, 4, 6, 6, 6, 8, 8 |

§2's "even widths" is therefore not a property of ships — it is a
statement that the socket lands on a cell boundary. Ship 3 satisfies
the rule too, once placed the same way; an earlier pass of this
measurement put the axis on a cell centre and reported odd widths,
which was an artefact of that choice, not a disagreement.

## Result 2 — the 0.5 separator is cut-dominated, not ship-dominated

Cumulative socket-aligned IoU of ship 3's bow against the two existing
bows, varying **where the bow is cut off**:

| bow extent | rows | cells | vs fighter (54) | vs enemy (32) |
|---|---|---|---|---|
| 2 stages | 2..6 | 21 | 0.230 | 0.472 |
| **3 stages** | **2..9** | **42** | **0.412** | **0.644** |
| 4 stages | 2..13 | 78 | 0.650 | 0.392 |
| 5 stages | 2..17 | 107 | 0.571 | 0.344 |
| 6 stages | 2..19 | 134 | 0.400 | 0.240 |

The same ship, the same two baselines, and the number swings from
**0.23 to 0.65** purely with how much of the taper is called "the
bow" — crossing 0.5 in both directions. Comparing stage by stage
(each ship's own `k`-th widening band, so no cut is needed):

| stage | ship3 | vs fighter | vs enemy |
|---|---|---|---|
| 1 | 6 cells, w=3 | 0.500 | 0.333 |
| 2 | 15 cells, w=5 | 0.348 | 0.522 |
| 3 | 21 cells, w=7 | 0.118 | 0.444 |

The cause is visible in the schedules themselves:

```
ship3     w 2, 4, 4, 6, 6, 6, 8, ...   (still widening at row 23)
fighter   w 2, 4, 6                    (taper done by row 14)
enemy     w 2, 4, 6                    (taper done by row 10)
```

All three obey `+2 per stage`. Ship 3's taper is simply **about twice
as gradual** — it reaches the same widths over roughly twice the rows.
A cumulative IoU over a hand-chosen number of rows is therefore
measuring *taper length*, not ship similarity, and a threshold read off
it is not a threshold on anything stable.

## What this does to the Limits entry

It confirms the warning and sharpens it: a third ship does move the
0.5 separator, **in either direction at once**, because the separator
was never measuring a ship property. Two consequences for
`first-parts-vocabulary.md`:

1. §1's five data points should be read as *per-stage* comparisons, not
   as a cumulative footprint IoU with a threshold.
2. §2's construction rule survives intact — and the parity clause needs
   the caveat above (cell-boundary phase) that this measurement
   supplied.

The reusable content of `bow` — one recipe, two ships — is unaffected:
it was never justified by the 0.5 number.

## Reproducing

```sh
convert "arcforge/library_src/ship/spaceship pixel art top down 439704 uUG.jpg" /tmp/opencode/ship3/ship3_raw.png
# PIL: RGB -> ROTATE_90 (nose up) -> ship3_up.png
# mask: background_sample + threshold 60, keep the largest 8-connected component
# raster: cell (cx,cy) = SOCK + ((rx-axis)/S, (ry-tip)/S),  SOCK=(24,2), S=36, axis=894.85, tip row 72
```
