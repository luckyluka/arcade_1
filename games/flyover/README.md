# FLYOVER

A prototype for ARCADE-1: you choose one of three fighters and fly it over
four sections — sky, farmland, forest, stratosphere — while six kinds of
enemy attack in authored set pieces and a boss guards every tenth wave.
D-pad flies, A fires, B is the charged shot, START pauses in flight.

States (card 11.4): 0 = attract/title, 1 = flying (START toggles the
pause), 2 = game-over summary, 3 = ship select.

## Choosable ships (card 11.8)

Pressing START, A or B on the title skips the attract into ship select
(`state 3`, LEFT/RIGHT to cycle, A or START to launch). All ship stats
live in `ships[]` (`const struct ship_def *sd` in flight):

| ship | speed | hull | fire delay | volley | bomb dmg | heavy dmg / charge |
|---|---|---|---|---|---|---|
| Delta | 3.0 px/f | 3 | 9 f | balanced fan | 3 | 2 / 30 f |
| Needle | 4.0 px/f | 2 | 7 f | tight centre | 2 | 2 / 24 f |
| Bulwark | 2.25 px/f | 5 | 12 f | wide spread | 5 | 3 / 36 f |

(Hull is `ships[].hull`, reloaded on every respawn — the values above
are the card-11.6 retune: Delta 4→3, Needle 3→2, Bulwark 6→5. There is
no `PLAYER_HP` `#define` any more: nothing ever read it, so card 11.4
deleted it and the table is the only hull number.)

**Determinism note:** nothing in the game calls `arcade1_rand()` any
more — spawns, drops, structures, flak and the level script are pure
functions of `dist`, `scroll` and `wave`. `arcade1.h` has no
`arcade1_srand()` API, but its `static unsigned arcade1_rng_state`
lives in the guest translation unit, so `start_game()` still resets it
to `12345u`, and the title's flight is the generated `attract.h`
script counted by `attract_t++`, not the LCG. Lingering on title or
select never shifts wave positions.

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

## Attract, pause and the summary (card 11.4)

The shell is a four-state machine over two pad streams: `host` is the
real pad (menu edges, via `prev_host`) and `flight()` reads its own
`prev_pad`, written only inside `flight()`. That split is what lets the
attract fly a script containing START presses without ever opening the
pause.

- **0 — attract.** The demo session baked into `attract.h` flies behind
  the logo. `gen_attract.py` reads `demo_input.txt` and writes the RLE
  table (`ATTRACT_N` segments, `ATTRACT_LEN` frames); `--check` (in
  `make verify`) fails if the header is stale, `--print-frames` tells
  the Makefile how long the session is. START, A or B skips to ship
  select. Without input it loops on the baked pilot's natural death
  (~5900 frames ≈ 98 s) and, belt and braces, when the script runs out.
  The attract's own resets are silent — the launch tone belongs to
  `start_game()`.
- **1 — flight.** START toggles `paused`. While paused nothing
  advances: no `frame_no`, no scroll, no timers, no collisions — only
  the tone channel runs out, so a sound cut by the pause ends instead
  of hanging. B while paused abandons the run to the title
  (`attract_reset()` → state 0).
- **2 — summary.** `SCORE`, `BEST nnnnnn THIS SESSION`, `WAVE` and
  `KILLS`, `SHOTS` and `LANDED`, `ACCURACY %` (`hits_landed * 100 /
  shots`), `HITS TAKEN`, then `PRESS START` back to the attract. The
  death blast still finishes here (its first frame is the white flash).
- **3 — ship select.** Unchanged: LEFT/RIGHT cycle, A or START launch.

`hi_score` is written only on a state-1 death and never cleared, so it
survives restarts and attract loops — but it is **session-only**: RAM is
volatile and the machine has nowhere to persist it, hence the label on
the summary. `hits_landed` counts bolts that connected (the same three
collision sites `shots` is counted at), which is what makes the
accuracy figure consistent.

Measured on the shipped demo (`demo_input.txt`, 6401 frames): the pause
opens at f1601 and holds 120 frozen frames; the final death lands at
f5908 (`state=2` to f6040, `score 2200`, `hi_score 2200`); START at
f6041 returns to the attract with `hi_score` still 2200.

## Controls and mechanics

| input | effect |
|---|---|
| arrows / WASD | fly (ship speed: Delta 3.0, Needle 4.0, Bulwark 2.25 px/frame) |
| A | fire the volley — 2 bolts, up to 5 at power 3 |
| B, hold to charge | meter over the hull (30 / 24 / 36 frames by ship); release fires the heavy bolt: one 2 hp streak, 0.5 s cooldown |
| B, tapped twice within 0.4 s | the bomb: clears every enemy needle and deals the ship's `bomb_dmg` to every foe (Delta 3, Needle 2, Bulwark 5) |
| START | skip the attract → ship select; pause / resume in flight; leave the summary → attract |
| B, while paused | abandon the run and return to the title |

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

Drops fall at a flat 3 px/frame — independent of `scroll_v`, so they
out-run the ground at any altitude — and slide toward your column, so a
kill's reward is catchable by steering. An unhurt sentry drops S, a tank
drops B, an ace drops P (bomb charge at full power), and every fifth kill
pays out regardless.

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
- Ground scroll speed `scroll_v(alt)` rises as you descend (`1` at
  `>= 650`, `2` at `350..649`, `3` below `350`). **Rule:** every
  ground-locked layer (`scroll`, `gobjs_update`, `gstructs_update`, and
  the background layer's Y offset) moves with `scroll_v(alt)`.

| biome | alt band | background tile map | ground band |
|---|---|---|---|
| 3 stratosphere | 1000–750 | `strat`: indigo atmosphere with RGBA cloud overlay | 24 px |
| 0 sky | 749–450 | `sky`: green river valley, woodland and fields | 32 px |
| 1 farmland | 449–200 | `farm`: golden harvest fields and a winding creek | 24 px |
| 2 forest | 199–0 | `forest`: dark forest canopy cut by a river | 32 px |

Every 10th wave (10, 20, …) spawns **the boss alone** instead of a
fleet wave: `ship8_013` at 55x64 (half-size kit; 110×128 source), hp
`20+4*wave` (60 at wave 10), 2000 points. It descends to a hover line (y 56), patrols wall to wall, and
fans five needles through the same telegraphed tell bar every gun foe
shows; ramming it costs 3 hp instead of insta-killing, and its kill
pays out power (a bomb charge at full power). The HP bar under the HUD
is scaled to the hp it entered with, so it never rescales mid-fight.

The playfield background is a **32-bit RGBA software tilemap** drawn by
`draw_ground()` before any sprite, ground object or structure. Each biome
owns a 30×68 map of 32×32 tiles (960×2160 px, vertically wrapping,
generated into `bg_tiles_assets.h` by `gen_bg_tiles.py`). The visible
30×18 tiles (960×540 px at any sub-tile scroll offset) are packed into
the 16-byte `SPRITE_RGBA_BATCH` instance format and submitted through
`gfx_sprite_rgba_batch()`: an opaque base batch first, then a second
alpha-blended batch for the stratosphere's clouds. Tiles are procedural
and deterministic; no palette bank is involved, and `apply_biome()` now
only changes `band_h`. Terrain scrolls down as `scroll` grows and wraps
at the 68-row seam; the old bitmap layers, procedural rect ground,
`gfield`/`tree` sprites and hash-placed decorations are no longer drawn.
`band_h` remains the horizon height for flak bursts and turret fire
positions. Section transitions and background placement are pure
functions of `dist` and `scroll`.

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
- Ship hull (`ships[].hull`): Delta `4` → `3`, Needle `3` → `2`,
  Bulwark `6` → `5`

## Build and run

```sh
build/arcade1 build games/flyover/flyover.c games/flyover/flyover.arc1
build/arcade1 run games/flyover/flyover.arc1 \
    --frames 6401 --input games/flyover/demo_input.txt \
    --var-every 60 --vars state,paused,score,lives,hi_score,hits_landed,shots
```

The gate is one command (it also runs the level lint, the `attract.h`
freshness check, the warning pass, the smoke run, a byte-identical
double run of the **whole** 6401-frame session at `--var-every 60`, the
two evidence greps for `paused=1` and `state=2`, and the GST regression
test):

```sh
make verify G=flyover
```

`arcade1 capture ... --capture-dir DIR --capture-every K --format png`
dumps frames for a look; `arcade1 inspect games/flyover/flyover.arc1`
prints the last frame's STRAY/video-command/ROM report, and
`arcade1 run ... --bench` adds `WORK_PX_MAX` / `WORK_INST_MAX` — the
per-frame pixel and instruction peaks the budget audit is built from.

`attract.h` is generated — never hand-edited. Edit `demo_input.txt`
(the session), then:

```sh
python3 games/flyover/gen_attract.py            # rewrite attract.h
python3 games/flyover/gen_attract.py --check    # exit 1 if it is stale
python3 games/flyover/gen_attract.py --print-frames   # echo the length
```

## The art

Every sprite is spritegen output compiled by arc1-assetc:

| sprite | source | size | bank |
|---|---|---|---|
| player | `spritegen/out/ships/cutouts/ship_010.png` | 42x40 | 0 |
| foe_a | `.../ship_003.png` | 34x36 | 1 |
| foe_b | `.../ship_016.png` | 34x36 | 2 |
| bolt, needle | `spritegen/out/fx/projectiles/{bolt_cyan,needle_red}_strip.png` | 8x20 x4, 2x20 x4 | 3 (shared) |
| runway, parked, flank, core, radar_dish, bunker, convoy | `spritegen/out/flyover_pack/ground/*.png` (SD 1.5 + LCM) | 10x8 … 30x30 | 4 (shared, 7 sprites) |
| boom_s, boom_b | `spritegen/out/fx/explosion/boom_{small,big}_strip.png` | 32x32 x12, 64x64 x12 | 5 (shared) |
| sentry | `.../ship_060.png` | 22x36 | 7 |
| dart | `.../ship_045.png` | 12x28 | 8 |
| tank | `.../ship_052.png` | 32x48 | 9 |
| ace | `.../ship_018.png` | 42x40 | 10 |
| orb_p, orb_s, orb_b | `spritegen/out/fx/projectiles/orb_{green,cyan,orange}_strip.png` | 16x16 x4 | 11 (shared) |
| biome backgrounds (4) | `gen_bg_tiles.py` (procedural RGBA tiles + maps) | 32x32 tiles, 30x68 | none (RGBA batch) |
| gfield_0 … gfield_7 | `spritegen/out/flyover_pack/ground/gfield_*.png` (`gen_gfield.py`) | 16x16 | 12 (legacy, not drawn) |
| — | — | — | **13 free** |
| boss | `.../cutouts/ship_072.png` (widest unused cutout) | 94x96 | 14 |
| tree | `spritegen/out/terrain/forest_00.png` (canopy disc) | 40x40 | 15 (legacy, not drawn) |

The fleet's six kinds map to ships by silhouette separation (card 11.1):
diver = foe_a, weaver = foe_b, plus the four above. The orb strips are
the pickups (card 11.2); their colour is the label.

**Runtime ships are half-size styled 32-bit RGBA kits.** The table above
is the legacy 4-bpp `assets.h` metadata (still used for a few legacy
reference sizes). `flyover.c` draws the `ship8_*_rgba` sprites from
`ship8_half_rgba.h`, generated deterministically by
`gen_ship8_half_rgba.py` from the full-size `ship8_*_assets.h` kits
(`003`, `007`–`016`): each frame is 2x2 box-downsampled to half width and
height (64 px tall: player `007` 39×64, enemies 38–60×64, boss `013`
55×64) with proportional edge alpha, then repainted into a muted
material palette (steel-blue, warm stone, rust, deep ink) with the same
procedural grain, top-left lighting and edge bevel as the RGBA tile
backgrounds. No palette bank is needed. The compositor has no scale
command, so shipping the half-size arrays at 1:1 is what puts the ships
at half visual size; gameplay hitboxes, muzzle offsets, wall bounds and
blast placement keep their legacy coordinates/dimensions. Run
`python3 games/flyover/gen_ship8_half_rgba.py` to regenerate and
`--check` to test staleness. The older `ship8_half_assets.h` /
`gen_ship8_half.py` 8-bpp kit remains in the tree but is no longer drawn.

The four **biome backgrounds** are not sprite sheets: `gen_bg_tiles.py`
procedurally generates 32×32 32-bit RGBA tiles (autotiled against
neighbours, with variants for interior tiles), the 30×68 maps, and the
transparent stratosphere cloud tiles/map into `bg_tiles_assets.h`
(about 3.7 MB of source). It uses only the Python standard library and
is deterministic (no clock, no unseeded randomness, sorted iteration).
Freshness check:

```sh
python3 games/flyover/gen_bg_tiles.py          # regenerate header
python3 games/flyover/gen_bg_tiles.py --check  # exit 1 if stale
```

The earlier 960×540 `INDEXED8` `bggen`/`gen_bg.py` pipeline
(`bg8_assets.h`, `spritegen/stages/flyover_bg.yaml`) is no longer
included by the game.

**Banks are shared** since `fa3d2bf`: `arc1_assetc.py` merges a shared
bank's unique colours into one `bank_N_palette` (≤16 colours, validated)
and `SHARED_BANKS` in `prep_art.py` names the groups — banks 3, 4, 11
and 12 above. The seven `flyover_pack/ground` parts are Stable
Diffusion 1.5 + LCM output (`spritegen/flyover_pack.py`, seeded, so
regenerable) whose `raw/` intermediates are ignored by git; the old
procedural `gfield`/`tree` stamps (`gen_gfield.py`, bank 12) and
`ground8_assets.h` are legacy and no longer drawn. The RGBA tile
backgrounds need no palette; bank 6 carries the legacy `boom_b` palette
in the current upload order.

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

`arcade1_rng_state` powers on at 12345 and `start_game()` resets it to
the same value — but the game no longer calls `arcade1_rand()` at all
(card `be37b6c` replaced the last shot timers with unit-index offsets).
The spawn schedule, drops, ground structures, flak and the level script
are pure functions of `dist`, `scroll`, `wave` and the frame count, so
the same input script always produces the same `state hash` and
`fb hash`. Observable state lives in the file-scope globals (`state`,
`paused`, `score`, `lives`, `kills`, `wave`, `px`, `py`, `power`,
`shield`, `bombs`, `biome`, `boss_hp`, `ev_i`, `ev_dropped`, `banner`,
`hi_score`, `hits_landed`, `shots`, `gst_*`, ...) and is read by name
with `--vars`. No libc, 32-bit arithmetic only, one
`arcade1_present()` per frame.
