# FLYOVER

A prototype for ARCADE-1: you fly a delta fighter over patchwork farmland
while waves of enemy fighters dive at you. D-pad flies, A fires, B is the
charged shot, START begins and restarts.

States: 0 = title, 1 = flying, 2 = game over.

## Controls and mechanics

| input | effect |
|---|---|
| arrows / WASD | fly (3 px/frame) |
| A | fire the volley — 2 bolts, up to 5 at power 3 |
| B, hold 0.5 s | charge (meter over the hull); release fires the heavy bolt: one 2 hp streak, 0.5 s cooldown |
| B, tapped twice within 0.4 s | the bomb: clears every enemy needle, 3 hp to every foe |
| START | begin / restart |

**The bomb is the second B-tap, not SELECT.** SELECT has no key binding
in the live keymap (the CLI's premise note — `arcade1 --live` maps
arrows/WASD, Z=A, X=B, Enter=START only), so a SELECT bomb could not be
fired in a play window. Two quick X taps work live and on the pad.

Bombs are earned every 3000 points (the HUD counts them) and dropped by
kills. Foes also leave pickups behind — deterministic, by ship kind:

| drop | colour | effect |
|---|---|---|
| P | green | power +1, three levels: centre shot, then the four-bolt fan |
| S | cyan | shield: absorbs one hit (the ring round the hull), breaks |
| B | orange | bomb charge +1 |

Drops drift down at the clouds' rule (1 px/frame faster than the ground)
and slide toward your column, so a kill's reward is catchable by
steering. An unhurt sentry drops S, a tank drops B, an ace drops P
(bomb charge at full power), and every fifth kill pays out regardless.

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
| orb_p | `spritegen/out/fx/projectiles/orb_green_strip.png` | 16x16 x4 | 11 |
| orb_s | `.../orb_cyan_strip.png` | 16x16 x4 | 12 |
| orb_b | `.../orb_orange_strip.png` | 16x16 x4 | 13 |

The fleet's six kinds map to ships by silhouette separation (card 11.1):
diver = foe_a, weaver = foe_b, plus the four above. The orb strips are
the pickups (card 11.2); their colour is the label. Banks 14–15 are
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
