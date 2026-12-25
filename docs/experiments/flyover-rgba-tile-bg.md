# FLYOVER RGBA tile backgrounds

| | |
|---|---|
| Date | 2026-12-25 |
| Found by | replacing the 960×540 INDEXED8 background layers with tile backgrounds |
| Where | `games/flyover/flyover.c`, `games/flyover/gen_bg_tiles.py`, `games/flyover/bg_tiles_assets.h` |
| Status | Integrated and verified; uncommitted working-tree change |

## Why not the native tilemap command

The hardware `TILEMAP4` format is 4 bpp (16 colours per palette, 15 usable)
and there is no native 8 bpp / 32 bpp tilemap command. That loses the
full-colour look the 256-colour bitmap layers had. Instead the 32×32
32-bit RGBA tiles are submitted through the sprite batch command
`gfx_sprite_rgba_batch()` (`SPRITE_RGBA_BATCH`) as a software tilemap.

## Implementation

- Four biomes (`sky`, `farm`, `forest`, `strat`), each a 30×68 map of
  32×32 tiles: **960×2160 px**, vertically wrapping. The visible playfield
  is 30×18 tiles, covering 540 px at any sub-tile scroll offset.
- `gen_bg_tiles.py` is deterministic and Python-stdlib only: procedural
  noise tiles, neighbour-aware autotile masks, interior variants, and a
  separate transparent cloud overlay map/tiles for the stratosphere.
  Generated header: `bg_tiles_assets.h` (3,698,809 B source).
- `draw_ground()` packs the visible base tiles into one batch (opaque),
  then compacts and draws the nonzero cloud overlay cells as a second
  alpha-blended batch. Batch instances use the 16-byte layout from
  `gfx.h`; the compile-time size check guards the ABI.
- Background palette bank 6 is no longer needed for the biome layer (RGBA
  pixels carry their own colour); the existing bank 6 upload remains the
  legacy `boom_b` palette.
- Pixel words are `0xAABBGGRR`, so little-endian RV32 memory order is
  R,G,B,A.

## Measurements and checks

- ROM: **1,496,384 B** (down from 2,489,432 B with `bg8_assets.h`),
  well under the 4 MiB cap.
- Guest warning pass under `-Wall -Wextra -Wpedantic`: clean.
- `arcade1 test`: 600 frames pass, no stray/OOB/truncation.
- Replay determinism (`demo_input.txt`, 6401 frames, `--var-every 60`):
  two runs byte-identical.
- `gen_bg_tiles.py --check`: passes (runtime ~41 s).
- Scorecard: `death_restart` passes. `boss_run` fails on the pre-existing
  unrelated `ships[].speed_fp = 255` edit documented in
  `docs/experiments/flyover-half-size-ships.md`, not on the background
  change.

## Notes

- `apply_biome()` now only sets `band_h`; the tile tables are selected by
  `biome` inside `draw_ground()`.
- The old `bg8_assets.h` / `gen_bg.py` pipeline remains in the tree but
  is no longer included by the game.
- Visual pass: full frames across all four biomes were captured and
  inspected; the river-corner cut material and stratosphere cloud texture
  were adjusted before the final checks.
