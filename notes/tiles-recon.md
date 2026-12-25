# tiles-recon.md — T0 recon for FLYOVER all-tiled background pipeline

## Current biomes
Four biomes: `sky`, `farm`, `forest`, `strat`. Defined in `gen_bg_tiles.py:19` (`BIOMES = ("sky", "farm", "forest", "strat")`).

## Tile count per biome
30x68 tile maps (960x2160 px), 32x32 tiles: `gen_bg_tiles.py:17-18` (`TS=32`, `COLS=30`, `ROWS=68`). Visible playfield 30x18. Cloud overlay map/tiles for strat. Exact per-biome tile counts need parsing `bg_tiles_assets.h` (3,698,809 B).

## ROM usage
ROM cap 4,194,304 B (`arcade1 info`). Current ROM `games/flyover/flyover.arc1` = 1,590,268 B. `bg_tiles_assets.h` = 3,698,809 B source. Free ~2.6 MB.

## draw_ground frame cost
`games/flyover/flyover.c:2701` `draw_ground()`. Builds 30x18=540 opaque base instances into `bg_base_inst` (16 B each, ~8.6 KB) plus compacted cloud batch. One `SPRITE_RGBA_BATCH` per pass. Instance count fixed at `BG_TILE_COLS * BG_VIS_ROWS`.

## Map generation
Procedural in `gen_bg_tiles.py` (integer hashes, no randomness). Biome tile tables selected by `biome` in `draw_ground()` (`flyover.c:2709`).

## Tile id stability
Ids are array indices into generated tile tables; no name registry. Regeneration may renumber (not guaranteed stable).

## Playtest rig
`games/flyover/playtest/scorecard.py` and `README.md`. Renders 600 frames, checks vars.

## SPRITE_RGBA_BATCH limits
Layout 16 B/instance (`gfx.h`); batch count passed as int. No documented instance cap found; 540 used comfortably.

## Additional measurements (T0)
- Build time with bg_tiles_assets.h: ~2.3 s (`build/arcade1 build`).
- ROM usage: 1,590,268 B of 4,194,304 B (~38%).
- ASSET region defined at 0x60000000, size ARCADE1_ASSET_SIZE (`src/arcade1/memory.c:46-47`); bus resolves REGION_ASSET (`memory.c:141-142`), so tile data can live there.
- SPRITE_RGBA_BATCH address handling: video.c dispatches batch at line 1416; memory bus accepts ASSET addresses.
