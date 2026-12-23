# bggen build cards

Companion to `bggen.md` (design) and `spec-v0.6-amendment.md` (VM contract).
Hand these to a coding agent one card at a time.

## Rules for the agent

- Do one card at a time. Stop when its acceptance tests pass. Commit with the card id, e.g. `M2: finish + pack (dry path)`.
- Do not start the next card unless asked.
- Cards M0-M2 and M4-M8 are in `arcade1/spritegen` (use its `.venv`). Cards M3a-M3c are in the `arcade_1` VM repo.
- Everything is deterministic from the stage `seed`: same yaml in, same bytes out. Test it.
- No GPU needed for M0-M3, M5-M7 and the `--dry` paths. SD code stays in `upscale.py`.
- Do not change the spec silently. If the spec and the VM source disagree, `arcade1 info` and the C VM are authoritative: stop and report the mismatch.
- Numbers in the design (strength 0.40, overlap 128, 255 colours, ...) are starting points. Do not treat them as verified.

Suggested order: M0, M1, M2, M3a, M3b, M3c, M4, M5, M6, M7, M8.
(The VM cards come before the SD cards so the layer format is proven with dry output first.)

---

## M0: skeleton
Repo: spritegen. Depends on: none.

Goal: package, CLI, config loader.

Do:
- Create `spritegen/bggen/` per the layout in `bggen.md` section 12.
- `cli.py` with subcommands `master upscale blend finish pack all info`; each prints "not implemented" for now.
- `config.py`: load `stage.yaml` into dataclasses (Stage, Layer, Region), validate: max 4 layers, `len` sums to 1.0 per layer, formats `indexed8|rgba32`, kinds `scroll|loop`, `palette_bank` 0..15, loop width/height set, scroll width <= 4096, height <= 65535.
- `stages/stage1.yaml` as in `bggen.md` section 5 (adapt to the stage 1 layers in M7's table).
- `.gitignore` for `work/` and `build/`. pytest set up.

Accept:
- `python -m bggen.cli all stages/stage1.yaml` loads the config and exits 0.
- Invalid configs (5 layers, `len` sums to 0.9, bad format) fail with a clear message; tested.

---

## M1: procedural master
Repo: spritegen. Depends on: M0.

Goal: CPU-only master images for clouds, mountains, valley.

Do:
- `noise.py`: `fbm`, `ridged`, periodic-in-Y variants (lattice indexed mod height). Seeded, numpy only.
- `master.py`: for each layer render `width/master_scale x height/master_scale`. Regions stack in play order with the first region at the BOTTOM rows; 5% gradient blend at boundaries; light from top-left; colour ramps from `colors: [shadow, light]` palette indices.
- Kinds: `clouds` (with `coverage_alpha` mask output), `mountains` (ridges, optional snow), `valley` (river, forest).
- Write `work/<stage>/<layer>/master.png` (+ `mask.png` for alpha layers).
- Loop layers use the periodic noise so the master tiles vertically.

Accept:
- `bggen master stages/stage1.yaml` writes master files; two runs are byte-identical; a different seed differs.
- No hard horizontal line at region boundaries (test: max row-to-row mean colour jump below a threshold).
- Loop master: row 0 and row H-1 are continuous (jump similar to any interior row jump), tested.
- Visual check: a contact sheet `work/<stage>/contact.png` of all masters, produced by `bggen master`.

---

## M2: finish + pack (dry path)
Repo: spritegen. Depends on: M1.

Goal: end-to-end CPU pipeline that produces the files the VM consumes, using bicubic instead of SD.

Do:
- `upscale.py`: only the `--dry` path for now: bicubic master -> `full.png` (and loop wrap handled by periodic master).
- `finish.py`: INDEXED8 = median-cut quantise to <= 255 colours (index 0 never used), optional `dither: fs`; palette 256 x u32 XRGB8888 with entry 0 = 0. RGBA32 = RGB from full.png + alpha from the master mask (upsampled, blurred) or 255; dilate RGB into transparent area.
- `pack.py`: `aset.bin` (16-byte aligned: pixel data, palettes, 32-byte descriptors per the amendment 5.9.2), `layers.h`, `manifest.json` with CRC-32 per blob. Accepts several stage yamls into one blob.
- `bggen info build/manifest.json`: prints per-layer size and total vs 128 MiB.

Accept:
- `bggen all stages/stage1.yaml --dry && bggen pack stages/stage1.yaml --out build/` succeeds.
- Tests: no pixel with index 0 in INDEXED8 output; descriptor bytes parse back to the yaml values; offsets in `layers.h` equal manifest offsets; unpacking a layer's raw data and palette to PNG reproduces `final` exactly; identical bytes on two runs.

---

## M3a: VM: asset window + `.arc1` v2
Repo: arcade_1 (VM). Depends on: M2 output for a sample (any blob works for tests).

Do:
0. Read `src/arcade1/` and `SPEC.md` first. Write `notes/v06-plan.md` listing where the memory bus, MMIO dispatch, loader, PRESENT/frame logic and the sprite source checks live. Compare with the amendment, especially how immediate commands (SPRITE8, SPRITE_RGBA_BATCH, ...) are ordered against the four layers. Report any mismatch before coding it.
1. Memory bus: ASSET region at 0x60000000, size `ARCADE1_ASSET_SIZE` (default 128 MiB), read-only, zero without an ASET section.
2. Loader: `.arc1` v2 (header, section table, `ROM ` required once 1..4 MiB, `ASET` optional once, zlib flag, per-section CRC-32, table CRC-32). Keep v1 and raw `.bin` loading unchanged.
3. Sprite/tile/map source address validation accepts ROM, RAM and ASSET.
4. Packer tool (`arc1pack` or the existing one): build v2 from `rom.bin` and optional `aset.bin`, `--zlib` flag.
5. `arcade1 info` prints ASSET_BASE and ASSET_SIZE.
6. SPEC.md: apply the patch list from the amendment (sections 0-4 only for this card).

Accept:
- Unit tests: v2 image loads; flipped CRC rejected; ASET larger than ASSET_SIZE rejected; unknown fourcc ignored; zlib and raw ASET give identical memory.
- Test ROM reads ASSET bytes and a SPRITE8 whose source is in ASSET draws correctly (golden).
- All existing v0.4 and v0.5 goldens are unchanged.

---

## M3b: VM: bitmap layers + command 0xE
Repo: arcade_1 (VM). Depends on: M3a.

Do:
- `LAYER_N_CTRL` bits 4 (BITMAP) and 5 (OVERLAY), active only when `VIDEO_MODE` bit1 = 1.
- Descriptor decode (amendment 5.9.2), sampling with integer XOFF/YOFF, loop flags with floor modulo, transparent outside when not looping, layer alpha with the same integer source-over formula as RGBA sprites, stride, overflow-safe range check (use 64-bit arithmetic).
- Command 0xE `BITMAP_LAYERS` (register and FIFO): composite OVERLAY=0 layers ascending priority, ties by lower slot. PRESENT composites OVERLAY=1 layers before the swap. 0xE ignored in legacy mode.
- Bad descriptor, zero size, unknown format or out-of-range data: draw nothing, no side effects.
- SPEC.md: apply the rest of the patch list (section 5.9, command table row, PRESENT text).

Accept (each as a golden hash test):
- INDEXED8 layer with palette bank and index 0 transparent; RGBA32 with partial alpha.
- Layer narrower than the screen placed with XOFF = -320; negative YOFF with loop_y; clamped (non-loop) outside = transparent.
- Layer alpha 0 skipped; alpha 128 blends as the formula says.
- OVERLAY layer draws over sprites, non-overlay draws under them.
- Two layers with different priorities and equal priority tie-break.
- v0.4/v0.5 goldens unchanged.

---

## M3c: VM: demo ROM with bggen dry output
Repo: arcade_1 (VM) + spritegen. Depends on: M3b, M2.

Do:
- Demo ROM (C, existing SDK) that loads `build/layers.h` addresses, uploads palettes with `PAL_DATA`, sets up stage 1 layers (far, mid, front OVERLAY), scrolls them at three speeds with fixed-point accumulation, and moves a placeholder ship with the D-pad.
- Build `demo.arc1` with `rom.bin` + `aset.bin` (v2, zlib).
- Golden hashes for 600 frames with a scripted input.

Accept:
- Runs at 60 fps at 1080p in the libretro build without dropped frames.
- Overlay clouds pass over the ship.
- Golden hashes identical across two runs.

---

## M4: tiled upscale (GPU)
Repo: spritegen. Depends on: M2.

Do:
- `upscale.py` real path per `bggen.md` section 7: tile size, overlap, img2img strength 0.40, LCM 5 steps, guidance 1.5, per-tile seed = stage seed + index, region prompt under the tile centre, fp16, attention slicing, VAE tiling, one tile resident, time per tile logged.
- Tiles written to `work/<stage>/<layer>/tiles/` with positions; resumable (skip existing).
- Loop layers: circular padding of 128 rows before processing, crop after.
- `--dry` still works and is the default for tests.

Accept:
- A 320x2000 ground test and a 960x540 loop test complete on the M2000M without OOM.
- Kill the run midway and rerun: it resumes and finishes with the same output.
- With strength 0.0 the output equals the base (tested).

---

## M5: blend + colour matching
Repo: spritegen. Depends on: M4.

Do:
- `blend.py`: LAB mean/std match of each tile to its base crop, cosine feather accumulation, no feather at the image's outer borders, `full.png`.
- Wire `blend` into `all`, between upscale and finish.

Accept:
- No visible seams on a 320x4000 test (also verified by a test: mean absolute difference across overlap seams below a threshold).
- Per-row mean colour of `full.png` stays within 25 (0-255 scale) of the master's per-row mean (tested).
- Loop layer: tile it vertically twice, no seam (row-jump test as in M1).

---

## M6: loop layers end to end
Repo: spritegen. Depends on: M5.

Do:
- Make sure loop layers use periodic master, wrap-padded upscale, blend and RGBA finish with alpha from the master mask.
- `overlay: true` flag carried into `layers.h`.
- Optional cloud softening pass: light blur of alpha at the edges.

Accept:
- Far (opaque), mid (wisps, alpha) and front (overlay wisps) loops generated for stage 1 with SD, packed, and visible in the M3c demo ROM.
- Alpha has soft edges (test: alpha histogram has intermediate values); no dark fringes visible in the demo.

---

## M7: city kind and the five stage files
Repo: spritegen. Depends on: M6.

Do:
- Add `city` region kind to `master.py`.
- Write `stages/stage1..5.yaml`:

| stage | title | layers (back to front) |
|-------|-------|------------------------|
| 1 | High Sky | far loop (sky + far clouds, opaque), mid loop (wisps), front loop (overlay wisps) |
| 2 | Cloud Sea | far loop (storm sky), mid loop (dense clouds), front loop (overlay storm wisps) |
| 3 | Thunder Ridge | ground scroll (starts with a cloud bank, then mountains), mid loop (wisps) |
| 4 | Green Valley | ground scroll (cloud bank, then valley with river and forest), mid loop (wisps) |
| 5 | City Ground | ground scroll (cloud bank, then valley edge, then city), mid loop (wisps) |

- Ground heights 6000-8000, width 320, palette banks chosen so they do not collide with sprite banks.
- Stages 3-5 start with a cloud region so the descent looks continuous.

Accept:
- `bggen all stages/stageN.yaml --dry` works for all five; `bggen pack stages/*.yaml --out build/` produces one blob under 128 MiB (printed by `bggen info`).
- Descriptor and header tests from M2 pass for all five stages.

---

## M8: full run and review
Repo: spritegen + arcade_1. Depends on: M7.

Do:
- Run all five stages with SD. Record time per stage and VRAM peak in `notes/bggen-run.md`.
- Demo ROM cycles through the five stages; screenshot each stage.
- List what looks wrong (seams, banding, odd objects, palette clashes) with proposed parameter changes. Do not tune beyond that without being asked.

Accept:
- All five stages packed and playable in the demo ROM, total ASET size reported.
- `notes/bggen-run.md` exists with timings and a problem list.

---

## Later (do not start unless asked)
- ControlNet tile pass if VRAM allows.
- Ground-locked object sprites placed by the master (turrets, houses).
- Descent zoom (needs per-layer integer zoom in the spec).
- DRAW_LAYER register so immediate sprite commands can sit between bitmap layers.
- Palette upload from the ASET section at stage load.
