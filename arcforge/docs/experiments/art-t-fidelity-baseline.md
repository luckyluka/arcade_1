# ART-T: the fidelity baseline could not be reproduced exactly (512 vs 1024)

Card: **ART-T** (one-sprite pipeline test, reference picture -> ArcForge),
task 1.  Finding recorded under root `AGENTS.md` rule 7/8: a measurement
contradicted the card's premise, so it is written down rather than fitted
away.

## What the card says vs what is in the repo

| card | repository |
|---|---|
| `arcforge/library_src/ship/fighter_red_ref.png` is **1024x1024 RGB** | PNG `IHDR` says **512 x 512**, colour type 2 (RGB), 8-bit, non-interlaced |
| transform: scale **S = 0.069** ref-px/cell-px, reference **centre column 512** -> cell column W/2, reference **row 47** (top of the ship) -> cell row 1 | those numbers only make sense in a 1024-wide space; the committed picture's ship occupies x 91..420, y 23..486 (centre 255.5, top 23), i.e. exactly half of the card's coordinates |
| baseline: IoU **0.871**, ref **1135** px, render **1297** px | render reproduces exactly; ref reproduces exactly; IoU does not (below) |

The file carries an Adobe XMP packet (`xmpMM:DerivedFrom`, XMP toolkit
2025/10/11), consistent with the owner's account that the picture was
generated with Adobe Firefly and then committed at half size.

**Consequence:** the card's transform cannot be applied verbatim to the
committed file (literal application maps a 48-cell row to 3.3 reference
pixels and yields ref = 256 cells, IoU 0.001 -- nonsense).  Every
reference-space length is halved instead, and the values live in
`library_src/ship/fighter_red_ref.transform.json` with the halving
written down in its `note`:

| card (1024 space) | used (512 space) |
|---|---|
| S = 0.069 ref-px per cell-px | **0.138** (block = 1/S = 7.246376811594203 ref px) |
| centre column 512 | **256** (measured ship centre 255.5) |
| row 47 = top of the ship | **23** (measured top row of the ship; 47/2 = 23.5) |

`tools/sprite_fidelity.py` computes all block edges as exact
`fractions.Fraction` values, so the result never depends on binary
floating point (a float implementation and the Fraction one agree on
this picture, but the Fraction one cannot drift across platforms).

## The baseline, as reproduced

```
$ python3 tools/sprite_fidelity.py \
    --ref library_src/ship/fighter_red_ref.png \
    --transform library_src/ship/fighter_red_ref.transform.json \
    --render out/ship.fighter_red/base.png
```

| quantity | card | reproduced | verdict |
|---|---|---|---|
| render foreground cells | 1297 | **1297** | exact |
| reference foreground cells | 1135 | **1135** | exact |
| silhouette IoU | 0.871 (+-0.005) | **0.849430** (inter 1117 / union 1315) | **delta 0.0206 -- outside tolerance** |

Two of the three numbers match exactly, so the background rule, the
foreground threshold, the cell grid and the render mask are right; what
differs is *which* reference cells overlap the render (1117 vs the ~1132
the card's IoU implies).

## Search for a reading that gives both numbers

The card fixes S, the two anchor points, the background rule and the
">50% of the block" majority, but not the block edges (which integer
pixels a non-integer block covers), the anchor style (does the mapped
reference point sit on the block's edge or its centre?) or the majority
tie rule.  All combinations were swept:

* **7 edge rules** (floor/ceil/round on both edges, floor-left/ceil-right,
  ceil-left/floor-right, two pixel-centre variants) x **4 anchor styles**
  (left/top, left/centre, centre/top, centre/centre) x **2 majority rules**
  (strict >50%, >=50%) at the natural anchors (centre 256, top 23.0/23.5),
  on the committed 512x512 picture;
* the same grid swept over **block sizes** {7.0, 7.2, 7.2464, 7.25, 7.3, 7.5}
  and **grid origins** +-6 cells in 0.5-cell steps (2601 origins per block
  size), 4 edge rules;
* the card's **literal** parameters (S = 0.069, centre 512, row 47) applied
  to a 2x nearest upscale of the picture (the 1024-space reading);
* **single-pixel nearest sampling** at the block centre instead of a
  majority vote; majority thresholds 0.45 / 0.50 / 0.55.

Results (selected, all on the committed picture unless noted):

| reading | edge rule | majority | ref | inter | union | IoU |
|---|---|---|---|---|---|---|
| left/top, top = 23.0 | floor | >50% | 1143 | 1114 | 1326 | 0.8401 |
| left/centre, top = 23.0 | floor | >50% | **1135** | 1124 | 1308 | 0.8593 |
| centre/centre, top = 23.5 | round | >50% | 1141 | 1125 | 1313 | 0.8568 |
| centre/centre, top = 23.0 | ceil | >50% | **1135** | **1117** | **1315** | **0.8494** (shipped) |
| centre/top, top = 23.5 | round | >50% | 1134 | 1106 | 1325 | 0.8347 |
| 2x upscale, card's literal numbers | ceil/top | >50% | **1135** | 1116 | 1316 | 0.8480 |
| 2x upscale, card's literal numbers | floor/centre | >50% | 1138 | 1126 | 1309 | 0.8602 |
| single-pixel nearest at block centre | floor | n/a | 1146 | 1130 | 1313 | 0.8606 |

Across the whole search:

* **IoU 0.871 is reachable**, but only at grid origins ~6 cells away from
  the natural anchor (X0 = 81.087, Y0 = 13.877 with B = 7.2464), and then
  ref is **1141**, or **1154** / **1210** at B = 7.2 / 7.0 -- never 1135;
* **ref = 1135 is reachable**, but its best IoU anywhere in the sweep is
  **0.8593**;
* the pair **(ref = 1135, IoU >= 0.866)** -- i.e. the card's baseline
  within tolerance -- **never occurs** in any combination.

## Conclusion

With the committed 512x512 picture, the card's baseline triple
(0.871, 1135, 1297) cannot be produced by any reading of the card's own
procedure: render and reference counts reproduce exactly, the overlap does
not.  The most likely cause is the premise difference above -- the card
describes a 1024x1024 reference whose antialiased edges threshold to a
different foreground mask (and whose ship top sits at row 47, not 46), or a
hand measurement whose grid origin differed by a few cells.  The card
allows for exactly this ("or you must explain the difference"), so the
metric ships with the symmetric centre/centre + ceil reading, its numbers
pinned in `tests/test_sprite_fidelity.py`, and this document attached.

Nothing about the metric itself is in doubt: it is deterministic, its two
counts match the assistant's hand measurement exactly, and the same tool
will be used for every Tier 1 import in task 3, so all IoU numbers in the
final report are comparable *to each other* even though the absolute
baseline differs from the card's.
