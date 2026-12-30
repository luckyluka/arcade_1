# FLYOVER styled RGBA ships

| | |
|---|---|
| Date | 2026-12-26 |
| Found by | matching the ships to the 32-bit RGBA tile-background style |
| Where | `games/flyover/gen_ship8_half_rgba.py`, `games/flyover/ship8_half_rgba.h`, `games/flyover/flyover.c` |
| Status | Integrated and verified; working-tree change |

## Why

The new backgrounds are muted, procedurally grained 32-bit RGBA tiles.
The previous ship path had two problems:

1. The runtime 8-bit palette ships were bright saturated cyan/blue with
   hard dark outlines, visually much louder than the tiles.
2. The first RGBA conversion only expanded each 8-bit index directly to
   RGBA (one flat palette colour per pixel, hard alpha), so it stayed
   pixel-art-flat and still clashed with the tiles.

## Implementation

`gen_ship8_half_rgba.py` now reads the full-size `ship8_*_assets.h` kits
(`003`, `007`–`016`) and emits `ship8_half_rgba.h` with the same
`SHIP8_*_W` / `SHIP8_*_H` macros and `ship8_*_rgba` array names, at the
existing half dimensions (64 px tall; player 39×64, enemies 38–60×64,
boss `013` 55×64):

- 2x2 box downsample with proportional edge alpha (`hits * 255 / 4`).
- Source colours are classified into muted material families
  (steel-blue, warm stone, rust accent, green, deep ink) and mapped to
  3-stop ramps while retaining source luminance detail and 12% of the
  original colour. The old neon blues become slate/teal, white becomes
  warm stone, red becomes rust, black outlines become deep ink.
- Deterministic periodic value-noise grain (same hash/fbm family as
  `gen_bg_tiles.py`), a gentle top-left key light, and a top-left
  silhouette highlight / bottom-right shade for a soft bevel.
- Python stdlib only, no clock/randomness; `--check` verifies the header.
  Generation takes ~0.4 s.

`flyover.c` was already drawing `ship8_*_rgba` through
`gfx_sprite_rgba()`; no gameplay geometry, hitboxes, muzzle offsets or
blast positions changed.

## Verification

- Guest warning pass under `-Wall -Wextra -Wpedantic`: clean.
- `arcade1 test`: 600 frames pass.
- `arcade1 build`: ROM still 1,590,268 B (<< 4 MiB).
- `gen_ship8_half_rgba.py --check` and `gen_bg_tiles.py --check`: ok.
- Determinism: `scorecard.py` reports deterministic `yes` for both
  `death_restart` and `boss_run`; `death_restart` passes.
- Frames captured across all four biomes and ship-select screen; zoomed
  crops checked against the tile backgrounds.
- `boss_run` still fails only on the pre-existing unrelated `speed_fp = 255`
  edit (`lives=1`, `boss_hp=32`), documented in
  `docs/experiments/flyover-half-size-ships.md`.
