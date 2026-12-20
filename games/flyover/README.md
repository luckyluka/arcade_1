# FLYOVER

A prototype for ARCADE-1: you fly a delta fighter over four sections —
sky, farmland, forest, stratosphere — while waves of enemy fighters dive
at you and a boss guards every tenth wave. D-pad flies, A fires, B is
the charged shot, START begins and restarts.

States: 0 = title, 1 = flying, 2 = game over, 3 = ship select.

## Choosable ships (card 11.8)

Pressing START on the title opens ship select (`state 3`, LEFT/RIGHT to
cycle, A or START to launch). All ship stats live in `ships[]` (`const
struct ship_def *sd` in flight):

| ship | speed | hull | fire delay | volley | bomb dmg | heavy dmg / charge |
|---|---|---|---|---|---|---|
| Delta | 3.0 px/f | 4 | 9 f | balanced fan | 3 | 2 / 30 f |
| Needle | 4.0 px/f | 3 | 7 f | tight centre | 2 | 2 / 24 f |
| Bulwark | 2.25 px/f | 6 | 12 f | wide spread | 5 | 3 / 36 f |

**Determinism note:** `arcade1.h` has no `arcade1_srand()` API, but its
`static unsigned arcade1_rng_state` lives in the guest translation unit,
so `start_game()` resets it to `12345u` directly and title/select cloud
placement uses a hash of `title_t` instead of `arcade1_rand()`. Lingering
on title or select never shifts wave positions.

## Chain scoring (card 11.9)

All score flows through `score_add(pts, chain_add)` (`raw_score` drives
the every-3000 free bomb so multipliers do not flood bombs):

- Air kills add `+1` to `chain`, ground kills add `+2`, and bomb /
  boss-shockwave clears are capped at `CLEAR_CHAIN_CAP = 3` total.
- `chain_t` resets to `CHAIN_T = 120` frames (2 s) on each kill; when it
  hits 0, `chain` resets to `0` and `mult` to `1`.
- `mult` scales `1..8` at `chain` thresholds `{0, 2, 5, 9, 14, 20, 27, 35}`.
- A non-fatal hull hit halves `chain`; losing a life zeroes it.
- The HUD displays `x<mult>` next to `SCORE` with a 2 px decay bar
  underneath, flashing on a new `best_chain`.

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

## Descent, sections and the boss (cards 11.3, 11.7)

Altitude is a continuous dive from `ALT_TOP` (`1000`, stratosphere) down
to `0` (treetops), linearly interpolated in integer math from the ROM
`profile[]` table as a pure function of `dist` (advanced by a constant
`DIST_STEP = 2` px/frame in flight so script timing never shifts):

- `biome` is a threshold lookup on `alt`: `>= 750` stratosphere (3),
  `>= 450` sky (0), `>= 200` farmland (1), `< 200` forest (2).
- `altitude` (`0` high, `1` low) flips at `ALT_GROUND = 350`. Below it,
  ground objects spawn, turrets fire, and your shots/bombs hit them.
  The HUD shows `ALT 0350` (flashing on crossing, red below `350`).
- Ground detail fades in over `ALT_FADE = 200` (`550..350`): smooth slabs
  above `550`, field seams + sparse trees in the fade band, full detail
  below `350`.
- Ground scroll speed `scroll_v(alt)` rises as you descend (`1` at
  `>= 650`, `2` at `350..649`, `3` below `350`). **Rule:** every
  ground-locked layer (`scroll`, `clouds_update`, `gobjs_update`) moves
  with `scroll_v(alt)`.

| biome | alt band | ground / haze | density |
|---|---|---|---|
| 3 stratosphere | 1000–750 | `sky_stratosphere.png`'s eight indigo slabs, no haze | bands 24, no fields, no clouds, no trees |
| 0 sky | 749–450 | the shipped palette, blue-grey haze | bands 16, fields 96, 4 clouds, no trees |
| 1 farmland | 449–200 | shipped palette warm-shifted (harvest), dust-gold haze | bands 12, fields 64, 3 clouds, trees every 4th band row |
| 2 forest | 199–0 | `forest_00.png` canopy greens, canopy mist | bands 16, fields 96, 2 clouds, trees every 2nd band row |

Every 10th wave (10, 20, …) spawns **the boss alone** instead of a
fleet wave: `ship_072` at 94x96, hp `20+4*wave` (60 at wave 10), 2000
points. It descends to a hover line (y 56), patrols wall to wall, and
fans five needles through the same telegraphed tell bar every gun foe
shows; ramming it costs 3 hp instead of insta-killing, and its kill
pays out power (a bomb charge at full power). The HP bar under the HUD
is scaled to the hp it entered with, so it never rescales mid-fight.

The look is table lookup on `biome` — the ground, haze, band height,
field spacing, cloud count and tree step are reloaded only when the
section changes (`apply_biome`). Section transitions, trees and cloud
placement are all pure functions of `scroll` and `wave`.

## Level script & set pieces (card 11.6)

The route is authored ROM data in `level.h` (`struct ev level[]`, 8 bytes
per event, sorted by `at` = `dist`), replacing the old timer-based
`spawn_wave()` director (which stays gated behind `filler_on[biome]`, off
by default). `EV_BEAT` advances `wave`, `EV_BOSS` holds the script until
the boss clears, and `EV_BANNER` sets `banner`.

**Set-piece vocabulary:** `WALL` (full line with gap), `RAIN` (drifting
lane stream), `PINCER` (side-entering `PATH_SWEEP_R`/`L` weavers),
`SWEEP` (horizontal `PATH_CROSS_R`/`L` darts), `NEST` (hovering sentries +
divers), `CURTAIN` (spraying tanks), `MIRROR` (column-matching ace),
`COLUMN_G` (low-altitude ground column + tank), `SILENCE` (breather +
pickups), `SWARM` (no-gun diver cluster).

**Tempo curve & lint (`level_lint.py`, wired into `make verify`):**
- Opening lull: `0` foe HP for the first `600` px (`dist < 600`).
- Section 1 (strat → sky, `dist` `0..21600`): ramp → peak → `SILENCE`
  every ~2400 px → mid-boss at `21000`. Farmland (`21600..26400`) and
  forest (`26400..31200`) stubs follow, each ending in a boss.
- Intensity ceiling: `<= 28` foe HP per 600 px window; no two consecutive
  pieces share a type; no type appears >2 times in 3000 px; every boss is
  preceded by `SILENCE`.

**Retune pass (with the script):**
- `NEEDLE_VY`: `2` → `3` px/frame
- `ACE_BOLT_VY`: `4` → `5` px/frame
- Ship hull (`PLAYER_HP` / `ships[].hull`): Delta `4` → `3`, Needle `3` → `2`,
  Bulwark `6` → `5`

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
| boss | `.../cutouts/ship_072.png` (widest unused cutout) | 94x96 | 14 |
| tree | `spritegen/out/terrain/forest_00.png` (canopy disc) | 40x40 | 15 |

The fleet's six kinds map to ships by silhouette separation (card 11.1):
diver = foe_a, weaver = foe_b, plus the four above. The orb strips are
the pickups (card 11.2); their colour is the label. Bank 14 is the
boss, bank 15 the tree — **all sixteen banks are full**, so no later
card adds art without evicting something.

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
