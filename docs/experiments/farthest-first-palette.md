# Small-sprite palettes: median cut starves accents, farthest-first does not

**Date:** 2026-12-19 · **HEAD:** `c22e437` · **Status:** delivered —
findings committed with the `games/flyover` card · **Scope:** host-side
art prep only (`games/flyover/prep_art.py`). No engine, no tool, no
machine behaviour, no golden or ROM touched.

Two surprises hit while prepping the flyover art from spritegen output.
Both are silent — the build succeeds and the sprite just looks wrong.

## 1. Median cut gives every bin to the dominant colour

The player ship (`ship_010`, 42x40 after the trim) has **547 opaque
pixels, 526 distinct colours**: a blue-grey hull cloud plus **13 bright
red accent pixels** (2.4 % of the sprite). PIL's `MEDIANCUT` at 15
colours produced a palette of **13 near-identical blue-greys** plus one
red — measured result:

| palette method | assetc `QUANT maxerr` | worst pixel | pixels at dist > 60 |
|---|---|---|---|
| median cut | **15534** (~125 euclid) | `#C70000` | 8 of 547 |
| farthest-first | **758** (~27 euclid) | — | 0 of 547 |

Mean nearest-palette distance after the fix: **8.6**. Every sprite in
the set (7 of 7) fits 15 colours; the booms keep `maxerr` ~2700, which
is the source art's own soft glow, not palette loss.

Why: median cut repeatedly splits the box holding the *most* pixels, so
a 2 % accent loses every split and never gets a bin — and assetc's
`nearest` quantiser then maps those pixels to whatever blue-grey is
closest. The 13 red pixels landed 125 units away: they render as mud.

**Fix used:** greedy farthest-first over the RGB565-deduped colours —
seed with the most frequent colour, then repeatedly take the candidate
farthest (squared RGB distance) from the chosen set. Deterministic by
construction: candidates in first-seen order, strict `>` tie-breaking,
no randomness. Accents, extremes and outliers always reserve their own
slot, while the dominant cloud still collects most bins.

**Known cost:** farthest-first also spends slots on single-pixel
outliers. The two explosion palettes kept stray greens (`0x7bcf`,
`0x80c0`) that no frame really uses. It did not hurt — the quantized
boom still reads white flash → yellow → orange → dark red — but a
frequency floor (ignore candidates seen < N times) is the obvious
refinement if a palette ever looks gappy.

## 2. assetc emits palettes but never uploads them — the bank draws black

`arc1_assetc.py` writes `static const unsigned short <name>_palette[16]`
into `assets.h` and the sprite refs carry `bank`, but **nothing loads the
bank**. Banks 1..15 power on empty, and a sprite addressing an empty bank
draws **pure black with no warning, no STRAY, no OOB** — the first
flyover build had black enemy ships and a black explosion while the
player (bank 0, the power-on default) looked perfect.

Fix, once at start-up (the same shape `archive/programs/shmup.c` uses):

```c
gfx_pal_upload(0 * 16, player_palette, 16);
gfx_pal_upload(1 * 16, foe_a_palette, 16);   /* ...one per bank ... */
```

`gfx_sprite4()` selects the bank per draw; the upload is the guest's
job. The upload itself is documented (`GAME_DEV_GUIDE`), but the failure
mode is silent, so: **if a sprite is black, check the upload before
blaming the art.**

## Repro

```sh
.venv/bin/python3 games/flyover/prep_art.py          # palettes
python3 archive/tools/arc1_assetc.py \
    --assets games/flyover/assets.json --out-dir games/flyover --report
# QUANT player maxerr=758   (was 15534 under median cut)
```
