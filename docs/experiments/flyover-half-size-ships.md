# FLYOVER half-size ship art: scorecard sensitivity to `speed_fp`

| | |
|---|---|
| Date | 2026-12-25 |
| Found by | halving the drawn player/enemy ships without changing gameplay |
| Where | `games/flyover/flyover.c`, `games/flyover/ship8_half_assets.h` |
| Status | **Open**; halving is gameplay-neutral, but the tree's unrelated `speed_fp = 255` breaks `boss_run` |

## What changed

The 8-bpp ships are drawn through `gfx_sprite8()` at 1:1, with no compositor
scale option. `gen_ship8_half.py` therefore emits a deterministic 2x2
box-downsampled `ship8_half_assets.h` (half dimensions, original palettes),
and `flyover.c` includes that header instead of the full-size kits. The
sprite draw paths automatically centre the smaller art on the same points.

Gameplay geometry was deliberately left at its pre-change values: legacy
collision boxes, full-size reference widths/heights (`SHIP8_*_W * 2`),
legacy muzzle offsets, wall-bounce bounds, tell-bar placement and blast
centring. `death_restart` passes on 18001 frames in this configuration.

## Contradiction found

The current working tree already had `ships[].speed_fp` set to `255` for all
three ships, compared with `48` / `64` / `36` in `HEAD`. With `255`,
`boss_run` reaches wave 12 and fights all three bosses, but ends with
`lives=1`, `boss_hp=32`, `n_boss=3` at frame 60001, so two checks fail
(`lives >= 2`, third boss cleared). With the `HEAD` speed values restored in
a temporary build (gameplay geometry otherwise identical), the same scenario
ends at `lives=2`, `score=24900`, `boss_hp=0`, `n_boss=3` and passes.
The halving code does not alter the result: the failure belongs to the
existing `speed_fp = 255` edit, which was left untouched.
