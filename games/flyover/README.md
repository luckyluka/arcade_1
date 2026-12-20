# FLYOVER

A prototype for ARCADE-1: you fly a delta fighter over patchwork farmland
while waves of enemy fighters dive at you. D-pad flies, A fires, START
begins and restarts.

States: 0 = title, 1 = flying, 2 = game over.

## Build and run

```sh
build/arcade1 build games/flyover/flyover.c games/flyover/flyover.arc1
build/arcade1 run games/flyover/flyover.arc1 \
    --frames 2400 --input games/flyover/demo_input.txt \
    --vars state,score,lives,kills,wave,px,py
```

`arcade1 capture ... --capture-dir DIR --capture-every K --format png`
dumps frames for a look; `arcade1 inspect games/flyover/flyover.arc1`
prints the last frame's STRAY/video-command/ROM report.

## The art

Every sprite is spritegen output compiled by arc1-assetc:

| sprite | source | size | bank |
|---|---|---|---|
| player | `spritegen/out/ships/cutouts/ship_010.png` | 42x40 | 0 |
| foe_a | `.../ship_003.png` | 34x36 | 1 |
| foe_b | `.../ship_016.png` | 34x36 | 2 |
| bolt | `spritegen/out/fx/projectiles/bolt_cyan_strip.png` | 8x20 x4 | 3 |
| needle | `.../needle_red_strip.png` | 2x20 x4 | 4 |
| boom_s | `spritegen/out/fx/explosion/boom_small_strip.png` | 32x32 x12 | 5 |
| boom_b | `.../boom_big_strip.png` | 64x64 x12 | 6 |
| sentry | `.../ship_060.png` | 22x36 | 7 |
| dart | `.../ship_045.png` | 12x28 | 8 |
| tank | `.../ship_052.png` | 32x48 | 9 |
| ace | `.../ship_018.png` | 42x40 | 10 |

The fleet's six kinds map to ships by silhouette separation (card 11.1):
diver = foe_a, weaver = foe_b, plus the four above. Banks 11–15 are
free for later cards.

`prep_art.py` regenerates `art/*.png` + `assets.json` from those sources
(keys the cutouts, trims to the union content box, scales to height,
builds a <=15-colour palette), then:

```sh
.venv/bin/python3 games/flyover/prep_art.py
python3 archive/tools/arc1_assetc.py \
    --assets games/flyover/assets.json --out-dir games/flyover --report
```

`assets.h` is generated — do not edit it. The palettes it declares must be
uploaded once at start-up (`gfx_pal_upload` in `init_world`); assetc emits
the arrays, not the upload, and a bank nobody uploads draws black.

## Determinism

`arcade1_rng_state` powers on at 12345, so the spawn schedule, wave
formations and clouds are a pure function of the frame count: the same
input script always produces the same `state hash` and `fb hash`.
Observable state lives in the file-scope globals (`state`, `score`,
`lives`, `kills`, `wave`, `px`, `py`, ...) and is read by name with
`--vars`. No libc, 32-bit arithmetic only, one `arcade1_present()` per
frame.
