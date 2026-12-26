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

## As of bdf8e17

`HEAD = bdf8e17360c9fc571bf951c5e658c1364a06e035` (short `bdf8e17`). All numbers below come from an isolated `git archive HEAD games/flyover` build, not the dirty working tree (the uncommitted half-size ship restyle was not used). Harness: `tools/t0d_timing.py`; its temporary patches live only in a temp directory and are removed on exit.

### 1. Ground draw command, format, palette, cloud pass

- **Command at HEAD:** `SPRITE_RGBA_BATCH` (`GFX_CMD_SPRITE_RGBA_BATCH = 0xDu`, `archive/programs/gfx.h:71`), **not** `SPRITE8_BATCH`. `draw_ground()` issues two RGBA batches through `gfx_sprite_rgba_batch()`:
  - base: `games/flyover/flyover.c:2737-2738` — `gfx_sprite_rgba_batch(bg_base_inst, BG_TILE_COLS * BG_VIS_ROWS, (int)sizeof(bg_base_inst[0]));`
  - cloud: `games/flyover/flyover.c:2763-2764` — `gfx_sprite_rgba_batch(bg_cloud_inst, n, (int)sizeof(bg_cloud_inst[0]));`
  - wrapper: `archive/programs/gfx.h:330-339` sets `GFX_REG_ADDR/X/Y` and calls `gfx_cmd(GFX_CMD_SPRITE_RGBA_BATCH)`.
- **Tile format:** 32x32 RGBA, 4 bytes/pixel, 16-byte instance table. `games/flyover/gen_bg_tiles.py:4-9`: "four biomes of 32x32 RGBA tiles, 30x68 tile maps ... 16 bytes per instance, little-endian pixel words 0xAABBGGRR so memory order is R,G,B,A." `games/flyover/bg_tiles_assets.h:5-12`: `BG_TILE_TS 32`, `BG_TILE_COLS 30`, `BG_TILE_ROWS 68`, `BG_TILE_BIOME_COUNT 4`, `BG_TILE_PIXELS`, and "Each unsigned int is 0xAABBGGRR; little-endian memory order is R,G,B,A as SPRITE_RGBA expects."
- **Palette bank / entries:** none. `archive/programs/gfx.h:288`: `+10 uint8 bank (0 = use PAL_BANK; ignored for RGBA)`. `src/arcade1/video.c:1277-1280` reads `w`, `h`, `flags`, `alpha` (no bank) and `:1288-1290` calls `video_blit_rgba_32`; the RGBA path (`video.c:1205-1245`) uses per-pixel R,G,B,A plus the global alpha multiplier, no palette. `games/flyover/README.md:162-163`: "no palette bank is involved". Palette entries used by ground: **0**.
- **Cloud/overlay pass:** still RGBA, second `SPRITE_RGBA_BATCH` at `flyover.c:2763-2764`, guarded by `if (cloud_tiles && cloud_map)` at `flyover.c:2740`; only strat has cloud tables/maps (`bg_tiles_assets.h:34984-34996`). Cloud tiles carry per-pixel alpha (`gen_bg_tiles.py:451-482`).
- **History note:** commits `d955733`/`10c36d2` did draw ground through `SPRITE8_BATCH` with bank 6 (`git show 10c36d2:games/flyover/flyover.c:763-768` uploads `ground8_pal_main` to bank 6 and entry 16 seam; `:2865-2866` calls `gfx_sprite8_batch`), but `a589d2a` replaced that with the RGBA tilemap. The T0d card's `SPRITE8_BATCH` premise is stale at HEAD.

### 2. Unique tiles per biome and bytes occupied (script)

`python3 tools/t0d_timing.py` parses `bg_tiles_assets.h`, hashes each 1024-word tile, and cross-checks ELF symbol sizes from the isolated HEAD build:

```text
sky         arrays= 97 unique= 97 tile_bytes= 397312 elf_symbols= 97 elf_bytes= 397312
farm        arrays=103 unique=103 tile_bytes= 421888 elf_symbols=103 elf_bytes= 421888
forest      arrays= 43 unique= 43 tile_bytes= 176128 elf_symbols= 43 elf_bytes= 176128
strat       arrays=  1 unique=  1 tile_bytes=   4096 elf_symbols=  1 elf_bytes=   4096
strat_cloud arrays= 18 unique= 18 tile_bytes=  73728 elf_symbols= 18 elf_bytes=  73728
total       unique=262 tile_bytes=1073152 elf_bytes=1073152
maps        count=5 bytes=10200 header_bytes=10200
ptr_tables  bytes=1112
tile_total  bytes=1084464
rom         file=1590268 used=1590252 cap=4194304
header_src  bytes=3698809
```

- Unique tiles: sky **97**, farm **103**, forest **43**, strat base **1**, strat cloud **18**; total **262** unique (244 base + 18 cloud). Every array in each biome is unique (`unique == arrays`).
- Tile payload: 262 x 4096 = **1,073,152 B**.
- Maps: 5 maps (4 base + 1 cloud) x 2040 B = **10,200 B**.
- Pointer tables (`bg_tiles_*`, `bg_cloud_tiles_strat`, `bg_tile_tables/maps`, `bg_cloud_tables/maps`): **1,112 B**.
- Total tile-related bytes in ROM: **1,084,464 B**.
- ROM: file **1,590,268 B**; `inspect` reports `ROM_USED 1590252 / 4194304`; tile-related is 68.2% of `ROM_USED`. Generated header source: **3,698,809 B**.
- The earlier T0c "524 total" figure was stale/double-counted; the current header has 262 unique arrays.

### 3. Host ms/frame over 600 headless frames

`python3 tools/t0d_timing.py` builds isolated HEAD variants and runs `build/arcade1 run <rom> --frames 600 --bench --quiet` five times each. CPU: `Intel(R) Core(TM) i7-6820HQ CPU @ 2.70GHz`.

| variant | patch | median ms/frame | range | p95 | max | WORK_PX_AVG | WORK_INST_AVG |
|---|---|---:|---:|---:|---:|---:|---:|
| full | HEAD `draw_ground()` | 6.0613 | 5.9711..6.2074 | 7.4366 | 12.1175 | 823270.12 | 23530.70 |
| baseonly | cloud pass disabled | 4.1317 | 4.0726..4.1547 | 5.4429 | 9.9783 | 635872.46 | 16911.96 |
| clear | `draw_ground()` call replaced by `gfx_clear(0)` | 1.2886 | 1.2843..1.3345 | 2.0093 | 2.7778 | 117472.46 | 6918.22 |

- Pixel counts per pass (from `WORK_PX_AVG` differences): base **518,400.00 px/frame** (exact 960x540; 540 instances x 1024 = 552,960 attempted, clipped); cloud **187,397.66 px/frame** average (min 149,467, max 265,638 at scroll 600, computed from cloud tile alpha); total ground **705,797.66 px/frame** average.
- Timing deltas from medians: full - clear = **4.7727 ms/frame**; baseonly - clear = **2.8431 ms/frame**; full - baseonly = **1.9296 ms/frame**. Host timing is load-sensitive; the range column shows the spread.
- Hashes: full state `0x427EDA761B98091D` fb `0xA5AF18DF628C7996`; baseonly state `0x9C262FDDE04EF9DA` fb `0x9969A3222C5A037D`; clear state `0xFA20DD485A0CE57E` fb `0x00C47756F7BBDDAE`. State hashes differ because the variants leave different `bg_base_inst`/`bg_cloud_inst` RAM contents.

### 4. Playtest golden hashes with d955733 and 10c36d2

- **unknown: no stored playtest golden hash files exist at `7ebf14c`, `d955733`, `10c36d2`, or HEAD.** `git ls-tree -r --name-only d955733 | grep -i golden` lists only archived round files, no FLYOVER goldens. The playtest README at `d955733` (`games/flyover/playtest/README.md:18-19`) says the scorecard checks "strict video draws, byte-identical replays, and named-game outcomes"; `scorecard.py:172-174` defines `strict` as returncode 0 and `deterministic` as two runs of the same ROM producing identical stdout. There is no stored-hash comparison, so no golden hash change can be reported.
- Measured old-ROM hashes (not goldens; 600 frames, no input): `7ebf14c` state `0xD676279B929D0C52` fb `0xCD80C99BC3CADDD6`; `d955733` state `0x7B47B56FB9293E06` fb `0x2306EB967C7F5FCA`; `10c36d2` state `0xC192F6796947C8D3` fb `0x2306EB967C7F5FCA`. Frame hashes changed between `7ebf14c` and `d955733`; fb hash was unchanged between `d955733` and `10c36d2` in this 600-frame run.

### 5. Compositor capabilities (`src/arcade1/video.c`)

- **Sprite alpha:** RGBA has per-pixel alpha plus a global alpha multiplier, source-over. `video_blit_rgba_32` (`video.c:1205-1245`): `aa = (unsigned)a * global_alpha / 255u` (`:1230`), skip `aa == 0` (`:1235`), `fb_back[pix] = (aa == 255u) ? src : video_alpha_blend(src, dst, aa)` (`:1240-1241`). 8bpp has pixel 0 transparent and global alpha source-over (`video.c:1108-1144`). Batch `+12 alpha` is a global multiplier (`gfx.h:289-290`, `video.c:1146-1148`, `:1247-1248`). 1bpp/4bpp have no alpha (`video_blit_1bpp_32` `:934-963`, `video_blit_4bpp_32` `:967+`).
- **Tint/multiply vs source-over:** only source-over. `video_alpha_blend` (`video.c:683-693`) computes `(src * sa + dst * da) / 255u` per channel; there is no multiply/tint blend mode. Flags are only hflip/vflip (`gfx.h:289`, `video.c:1188-1189`, `:1285-1286`). 1bpp `COLOR` is replacement tint, not multiply (`video.c:934-963`).
- **Per-layer alpha:** v0.6 bitmap layers check `layer_alpha[slot]` in `video_composite_bitmap_layer` (`video.c:753-758`); 8bpp layer blends with `alpha` (`:823-832`); RGBA layer uses `effective = pixel_alpha * alpha / 255u` (`:842-851`). OAM layers 1-3 use `layer_alpha[layer]` in `arcade1_video_composite` (`:1448-1455`), combine per-sprite alpha (`:1485-1488`), and blend at `:1521`. Layer 0 is the back buffer copied opaque (`:1442-1444`; init `layer_alpha[0] = 255u` at `:103-104`).
- **Full-screen translucent rect:** no. `CLEAR` (`video_clear_32`, `video.c:902-914`) and `FILL` (`video_fill_32`, `:917-932`) write opaque RGB565->XRGB8888 via `video_plot_32`; no alpha parameter (`gfx.h:103-122`). A full-screen translucent effect is only possible as a full-screen RGBA sprite (per-pixel alpha), an 8bpp sprite with global alpha (pixel 0 transparent), or a v0.6 bitmap layer with layer alpha; not as `FILL`/`CLEAR`.
- **Multiply/tint pass possible today?** **No.** The compositor has only source-over alpha blending; there is no multiply/tint blend mode, no color-modulation register/flag, and `FILL`/`CLEAR` are opaque. A lighting multiply/tint layer needs a VM change; otherwise bake shadows/tint into alpha decor tiles/sprites (source-over black/colored alpha approximates darkening, not true multiply).

### 6. Batch validation lines and max instances/frame

- **RGBA batch (`SPRITE_RGBA_BATCH`, used now):** `src/arcade1/video.c:1250-1294`.
  - count: early return `if (v->fb_back == 0 || count == 0u) return;` (`:1254-1255`); loop `for (uint32_t i = 0; i < count; i++)` (`:1263`); no upper cap on `count`.
  - stride/alignment: `if (stride < 16u) stride = 16u;` (`:1256-1257`); no alignment check; table address can be any byte address (bytes read individually at `:1269-1271`).
  - table address range: `ram_end = ARCADE1_RAM_BASE + ARCADE1_RAM_SIZE` (`:1261`); `ea = table_addr + i * stride` (`:1264`); `if (ea + 16u > ram_end) { skipped_ops += 1u; continue; }` (`:1265-1268`). Upper-bound only; no explicit lower-bound check.
  - per-instance skip: `if (w == 0u || h == 0u || alpha == 0u) continue;` (`:1282-1283`); bank is ignored (not read at `:1277-1280`).
- **8bpp batch (`SPRITE8_BATCH`, not used by ground at HEAD):** `video.c:1149-1197`; same stride floor 16 (`:1155-1156`), count loop (`:1162`), range check (`:1163-1167`), no alignment; bank from `+10` with 0 -> `def_bank` (`:1178`, `:1182-1184`); alpha skip (`:1185`).
- **Max instances/frame FLYOVER uses now:**
  - base: fixed **540** (`BG_TILE_COLS * BG_VIS_ROWS` = 30 x 18; `flyover.c:2737`), 8,640 B table.
  - cloud: compacted nonzero cells (`flyover.c:2740-2764`); over the 600-frame headless run (biome 3 strat, scroll 1..600): min **161**, max **276** at scroll 576, avg **200.19**; total max **816** instances/frame. Theoretical max over the full 68-row map: **304** cloud at scroll 800 -> **844** total. (`bg_cloud_inst` is allocated 540 x 16 = 8,640 B; max used over 600 frames is 276 x 16 = 4,416 B, theoretical 304 x 16 = 4,864 B.)

### 7. Premises in `docs/flyover-tile-pipeline.md` now wrong / needing change

- **Lines 3-5:** "Status: proposal. Nothing implemented." Wrong: the ground tile pipeline is implemented at HEAD (`flyover.c:2701-2766`, `gen_bg_tiles.py`, `bg_tiles_assets.h`); T0/T0c/T0d are done. The "I have not read the code" note is stale. The parenthetical "32x32 RGBA tiles, 30x68 maps per biome, `gen_bg_tiles.py`, `draw_ground()` with two `SPRITE_RGBA_BATCH` passes" is correct at HEAD.
- **Lines 14, 22, 73:** "Tile size and pixel scale are parameters" / "32 px tiles as a parameter" — current code hardcodes `TS = 32` (`gen_bg_tiles.py:20`) and `BG_TILE_TS 32` (`bg_tiles_assets.h:5`); S0 settled ship 48 px, but tile size is not yet parameterized. T1 must parameterize it.
- **Lines 16-17, 157, 264:** "ROM size can grow" / "ROM is not a hard limit" — current ROM cap is **4,194,304 B** (`inspect` / `arcade1 info`); raising it needs a spec/version bump, loader and `arcade1 info` update (the document itself says so at line 160). 1,000 RGBA tiles = 4,096,000 B alone leaves only 98,304 B of the 4 MiB cap, so the current cap is still a hard limit for that budget. The ASSET window does exist (`src/arcade1/memory.h:49-50`, `src/arcade1/rom.c:166-168`), but FLYOVER does not use it.
- **Lines 58-59:** "Optional later: ground tiles as INDEXED8 ... generator takes the format as a per-layer compile option" — not implemented; the current generator only emits RGBA (`gen_bg_tiles.py:4-9`, `emit_header` `:579-673`). The historical 8bpp ground was removed in `a589d2a`.
- **Lines 132-134:** "Cost per opaque pass is about 553k pixels." Measured base pass writes **518,400 px/frame** (960x540 clipped; 540 x 1024 = 552,960 attempted). Correct the budget to 518,400.
- **Lines 138-140, 267:** "Light layer: one full-screen multiply/tint pass" / open decision 7 — the compositor has no multiply/tint, only source-over alpha, and `FILL`/`CLEAR` are opaque (item 5). Bake shadows/tint into alpha decor tiles/sprites or change the VM.
- **Lines 149-164 budgets:**
  - line 149: 262 unique tiles = **1,073,152 B** tile payload; total tile-related **1,084,464 B** (maps 10,200 + pointer tables 1,112); ROM file **1,590,268 B** (payload 1,590,252 B). "1.07 MB of 1.59 MB" is tile payload only; clarify.
  - line 152: 1,000 tiles ~4 MB = 4,096,000 B, which exceeds the current 4 MiB ROM once code/maps are included; needs a ROM-cap raise or ASSET.
  - line 154: current maps are **u8** (5 maps x 2040 = 10,200 B), not u16; "4 u16 layers about 16 KB" is a future T3 format.
  - line 155: instance table is 8.6 KB/layer allocated; base 540 x 16 = 8,640 B; cloud allocated 8,640 B, max used 276 x 16 = 4,416 B over 600 frames (theoretical 304 x 16 = 4,864 B).
  - lines 157-158, 264: "Keep RGBA for all tile layers" is true at HEAD (ground is RGBA, no palette bank); the wrong premise is the T0d/T1 statement that ground is `SPRITE8_BATCH`. If T1 wants INDEXED8 as a per-layer option, it must be added; the measurement does not show RGBA is too slow (ground ~4.77 ms/frame of 6.06 ms total; base ~2.84 ms, cloud ~1.93 ms on the i7-6820HQ).
- **Line 195 (T0d card):** "The ground now draws through `SPRITE8_BATCH` (commits d955733 and 10c36d2)" — wrong at HEAD `bdf8e17`; those commits did use `SPRITE8_BATCH` bank 6, but `a589d2a` replaced it with two `SPRITE_RGBA_BATCH` passes.
- **Line 216 (T1 card):** "Use the tile format found in T0d (the ground is now drawn through `SPRITE8_BATCH`)" — wrong; T1 should use RGBA (or add a format option) based on HEAD.
- **Lines 11, 48-53:** "designer can replace tile by tile later, with no change to maps or code" / stable names — current generator has no name registry or `art/tiles/<name>.png` override; tile ids are array indices (`gen_bg_tiles.py:540-546`, `emit_header` `:598-610`). This is T1 work, not a current capability.
- **Line 161:** "Use the ASSET window (already in v0.6)" — the ASSET window and `.arc1` v2 `ASET` loader do exist (`memory.h:49-50`, `rom.c:166-168`), but FLYOVER is still v0.5 mode (`flyover.c:686-688` sets `GFX_REG_VIDEO_MODE = 0x3u`) and does not use ASET; T7 still needs the pack/loader integration.
