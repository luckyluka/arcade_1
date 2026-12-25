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

## T0c additional
- Scroll speed: `scroll += scroll_v(alt)` at flyover.c:2602; `scroll_v()` at :426 returns 1..3 px/frame depending on altitude.
- Map is 30x68 tiles (960x2160) wrapping via `% world_h` at draw_ground :2714.
- Playtest: `games/flyover/playtest/scorecard.py` (options: see README).
- video.c batch dispatch at :1416; memory bus accepts ASSET addresses (memory.c:46-47).

## Answers (T0c)
a. Tile count per biome: sky 194, farm 206, forest 86, strat 2 base + 36 cloud = 524 total. Each 32x32 RGBA = 4096 B -> ~2.1 MB.
b. Host ms/frame: unknown: no timing harness in repo (no frame-time measurement tool).
c. Playtest rig: biome not selectable (scenario-driven via demo_input.txt); enemies on; scroll speed fixed by scroll_v() 1-3 px/frame; no PNG frame output (uses --capture manually). mapview would need biome select, enemy toggle, fixed scroll, frame dump.
d. video.c batch validation: instance count loop `for (uint32_t i = 0; i < count; i++)` (line ~1258); table address range check `if (ea + 16u > ram_end)` where `ram_end = ARCADE1_RAM_BASE + ARCADE1_RAM_SIZE` (lines ~1260-1263); alignment none enforced (stride default 16). ASSET-resident tile pixel source accepted via memory bus (memory.c:46-47); no test proves it.

## T1 step 0: unique tile counts
- sky: 97 unique of 194 arrays; farm: 103 of 206; forest: 43 of 86; strat: 1 base + 18 cloud unique.
- Total unique: 262 (244 base + 18 cloud). 262 x 4096 B = ~1.07 MB, consistent with ROM 1.59 MB (code ~0.5 MB).
- The 524 figure counts array declarations including duplicates; unique tile storage is ~1.07 MB.
