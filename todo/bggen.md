# bggen: background generator for ARCADE-1

Status: design v2. Matches SPEC v0.5 (M30) plus the v0.6 amendment (asset window and bitmap layers).
Lives in `arcade1/spritegen/bggen/`. Companion files: `bggen-milestones.md` (build cards), `spec-v0.6-amendment.md`.

## 1. Goal

Generate coherent, scrollable background layers for ARCADE-1 stages without a human painter,
using local SD 1.5 + LCM-LoRA (Quadro M2000M, 4 GB VRAM), and pack them into the VM's asset window.

Principle: **code decides the layout, SD only adds detail.** SD never sees the whole stage.
Every SD tile starts from the same low-res master, so structure and colour stay consistent.

## 2. Target constraints (from the spec)

- Logical screen 960x540, shown 2x on 1080p. No hardware rotation.
- Vertical shmup playfield: a 320 px column centred at x = 320..639. Side panels (320 px each) hold HUD / static art.
- Bitmap layer formats:
  - INDEXED8: one byte per pixel, 0 = transparent, 1..255 = palette colour (so max 255 colours), hard edges, no per-pixel alpha.
  - RGBA32: straight (non-premultiplied) alpha, soft edges.
- Up to 4 layers per scene. Layer slot index = priority (0 = back).
- Scroll is integer pixels; the guest keeps fractions.
- Assets are NOT in guest ROM (4 MiB). They live in the ASSET window (default 128 MiB) loaded from the `.arc1` v2 `ASET` section.
- No floating point in the machine. bggen runs on the host, so floats are fine there, but its output must be deterministic.

## 3. Layer kinds

| kind   | typical size       | format   | wraps | use                                  |
|--------|--------------------|----------|-------|--------------------------------------|
| scroll | 320 x 6000..8000   | INDEXED8 | no    | ground (mountains, valley, city)     |
| loop   | 960 x 540 (or 1080)| RGBA32   | in Y  | far sky, mid cloud wisps, front overlay clouds |

Why ground is only 320 wide: it is where the gameplay happens, it costs a third of the memory, and a 320 px
layer fits one SD tile across, so there is no horizontal tiling to blend. The guest centres it with XOFF = -320.

Orientation: content scrolls DOWN the screen, so new content enters at the top. Therefore the **stage start is the
bottom row of the image** and the guest scrolls YOFF from (height - 540) down to 0.
bggen writes images already in this orientation (regions are listed in play order, first region = bottom).
Do not flip at pack time: flipping would invert the light direction baked into shading.

## 4. Pipeline

```
stage.yaml
  1. master    procedural low-res RGB(+coverage) per layer         (CPU, numpy)
  2. upscale   tiled img2img over the master                       (GPU, diffusers)
  3. blend     feathered accumulation + colour matching            (CPU)
  4. finish    quantise (INDEXED8) or attach alpha (RGBA32)        (CPU)
  5. pack      raw layer data + palette + descriptors -> aset.bin
               + layers.h + manifest.json                          (CPU)
```

Steps 1, 3, 4, 5 never need a GPU. Step 2 has a `--dry` mode (plain bicubic upscale) so the whole pipeline
and the VM integration can be tested without SD.

## 5. stage.yaml

Layers are listed back to front. List index = layer slot = priority. Maximum 4.

```yaml
name: stage3
title: Thunder Ridge
seed: 3003
style: "painted, soft clean shapes, top-down aerial view, game background, no text"
negative: "text, ui, characters, photo, frame, border, noise, horizon, perspective"
palette: ["#1b2a49", "#3b5b92", "#8fb3d9", "#f2f7ff", "#5d7a4a", "#2f4a2a"]   # guides ramps + quantiser seed

layers:
  - name: ground
    kind: scroll
    width: 320
    height: 8000
    format: indexed8
    palette_bank: 12            # 0..15, shared with sprites, pick unused banks
    quantize: {colors: 255, dither: none}   # dither: none | fs
    speed: 1.0                  # relative to world speed (guest uses it)
    x_offset: -320              # centres a 320 px layer on 960
    master_scale: 2             # master is 160 x 4000
    regions:                    # PLAY ORDER: first = stage start = bottom of the image
      - {len: 0.15, kind: clouds,    density: 0.9, colors: [3, 2]}
      - {len: 0.45, kind: mountains, ridges: 3,    colors: [1, 4]}
      - {len: 0.40, kind: mountains, ridges: 5, snow: true, colors: [0, 3]}
    prompts:
      clouds:    "dense white clouds seen from above, blue shadows"
      mountains: "rocky mountain ridges seen from above, green slopes, light snow"

  - name: wisps
    kind: loop
    width: 960
    height: 540                 # 540 or 1080
    format: rgba32
    speed: 1.4
    alpha: 140                  # LAYER_N_ALPHA the guest sets, informational
    overlay: false              # true = drawn at PRESENT over sprites
    master_scale: 4
    regions:
      - {len: 1.0, kind: clouds, density: 0.25, colors: [3, 2], coverage_alpha: true}
    prompts:
      clouds: "thin wispy clouds seen from above, soft edges"
```

`len` values in a layer must sum to 1.0. `colors: [a, b]` are two palette indices: the shadow and light ends of the ramp.

## 6. Procedural master (step 1)

Written in `noise.py` + `master.py`, numpy/scipy only, fully deterministic from `seed` (derive one sub-seed per layer and region).

Helpers: `fbm(seed, shape, octaves, persistence, scale)`, `ridged(seed, shape, ...)`, and periodic (wrap-in-Y) variants
for loop layers (lattice indexed modulo the height, so the texture tiles vertically by construction).

Light comes from the top-left in image space. Region boundaries blend with a 5% gradient.

Region kinds:
- `clouds`: fbm thresholded with a smoothstep to soft coverage; colour ramps shadow to light along the light direction; where there is no cloud, either a sky gradient (opaque layers) or alpha 0 (`coverage_alpha: true`, alpha = coverage).
- `mountains`: ridged-noise heightmap, domain-warped, `ridges` controls the low-frequency count; hillshade from the gradient dotted with the light vector; colour by height (valley green, rock, optional snow).
- `valley`: low-frequency terrain; river centreline x(y) = x0 + A sin(...) + noise with noisy width; banks; forest as fbm blobs darker than grass; optional field patches.
- `city` (added in M7): jittered road grid with slight rotation, building footprints as rectangles with roof colours from the palette, density mask from fbm, park blobs.

The master is a smooth RGB image (plus a coverage mask for alpha layers), not palette-limited. The palette only drives the colour ramps and seeds the quantiser.

## 7. Tiled upscale (step 2)

`upscale.py`, SD isolated in this module.

- Base = bicubic upscale of the master to the final layer size.
- Tiles: width = min(layer width, 512), height 512, vertical overlap 128 (stride 384). A 320-wide ground layer is one tile across (tile 320x512, both multiples of 64). A 960-wide loop uses horizontal tiles of 512 with stride 448 (positions 0 and 448).
- Per tile: img2img from the base crop, strength 0.40, LCM 5 steps, guidance 1.5.
  Prompt = `style` + the region prompt under the tile centre. Seed = stage seed + tile index.
- fp16, attention slicing, VAE tiling; hold one tile at a time; log seconds per tile.
- Resumable: each tile is written to `work/<stage>/<layer>/tiles/` and skipped on rerun.
- `--dry`: skip SD, tile outputs equal the base crop.
- Loop layers (`wrap_y`): pad the base with 128 rows copied from the opposite end (top and bottom), process the padded image, crop back. This keeps the loop seamless.

## 8. Blend (step 3)

`blend.py`.
- Before blending, match each tile's per-channel mean/std in LAB to the base crop it came from (stops colour drift).
- Accumulate tiles with a 2D cosine feather weight, divide by the weight sum. Do not feather at the image's outer borders.
- Output `full.png` per layer.

## 9. Finish (step 4)

- INDEXED8: quantise to at most 255 colours (median cut, optionally Floyd-Steinberg with `dither: fs`). Palette entry 0 is reserved for transparent and must never be used by a pixel. Output indices + a 256-entry palette (entry 0 = 0).
- RGBA32: RGB from the blended image. **Alpha comes from the master's coverage mask**, upsampled and slightly blurred, not from SD. This guarantees soft edges. Dilate RGB into fully transparent areas to avoid dark fringes. Opaque RGBA layers (far sky) use alpha 255.

## 10. Pack (step 5)

`bggen pack stages/*.yaml --out build/` produces:
- `aset.bin`: every layer's raw pixel data (row-major, stride = width x bytes per pixel), each palette (256 x u32 little-endian XRGB8888), and each 32-byte bitmap descriptor (layout in the v0.6 amendment, section 5.9.2). Every item 16-byte aligned.
- `layers.h`: C header with addresses (ASSET_BASE 0x60000000 + offset), for the guest. Per layer: `STAGEn_NAME_DESC`, `STAGEn_NAME_PAL`, width, height, format, palette bank, x_offset, suggested speed, overlay flag, and `STAGEn_NAME_START_YOFF` = height - 540 for scroll layers.
- `manifest.json`: offsets, sizes, CRC-32 of each blob. Used by tests and by `bggen info`.

The `.arc1` v2 file is built from `rom.bin` + `aset.bin` by the VM repo's packer (card M3a).

## 11. CLI

```
bggen master  <stage.yaml> [--layer NAME]
bggen upscale <stage.yaml> [--layer NAME] [--dry] [--resume]
bggen blend   <stage.yaml> [--layer NAME]
bggen finish  <stage.yaml> [--layer NAME]
bggen pack    <stage.yaml...> --out build/
bggen all     <stage.yaml> [--dry]
bggen info    build/manifest.json        # sizes, budget vs ASSET_SIZE
```

Work files: `work/<stage>/<layer>/{master.png, tiles/, full.png, final.*}`. `work/` and `build/` are gitignored.

## 12. Repo layout

```
spritegen/bggen/
  __init__.py  cli.py  config.py
  noise.py  master.py
  upscale.py  blend.py  finish.py  pack.py
stages/stage1.yaml ... stage5.yaml
tests/                      # pytest, CPU only
```
Dependencies: numpy, scipy, pillow, opencv-python-headless, scikit-image (LAB), pyyaml, pytest. diffusers/torch already in the spritegen venv.

## 13. Tuning order

1. The master (everything inherits from it).
2. img2img strength (lower = more consistent, less detail).
3. Overlap size.
4. Quantiser: colour count and dithering (banding vs noise).
5. Prompts, last.

## 14. Known risks

- SD may add text-like marks or unwanted objects; the negative prompt and low strength reduce this. Check outputs visually.
- 255-colour quantisation can band painted gradients; try `dither: fs`, or use RGBA32 for that layer if memory allows.
- All numbers here (strength, overlap, steps, colour counts) are starting points, not verified on the target machine.
- Stage-to-stage continuity: stages 3 to 5 start with a cloud region so the descent reads as continuous. Check the join visually.
- Budget (informative): one stage = ground 320x8000 INDEXED8 (2.56 MB) + two 960x540 RGBA loops (4.15 MB) = about 6.7 MB. Five stages about 33.5 MB, inside the 128 MiB default.
