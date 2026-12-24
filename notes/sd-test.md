# bggen SD test — card M2c part G

A single stage, `spritegen/stages/sdtest.yaml`, pushed through the real GPU
path on the machine that has to run it.

## Machine

- GPU: NVIDIA Quadro M2000M, **4096 MiB** VRAM, driver 580.196.07 / CUDA 13.0.
- spritegen venv: torch 2.5.1+cu121 (CUDA available), diffusers 0.31.0.
- Model: `stable-diffusion-v1-5/stable-diffusion-v1-5`, **fp16 `.safetensors`
  from the local cache only** (`local_files_only=True`, `variant="fp16"`),
  LCM-LoRA `latent-consistency/lcm-lora-sdv1-5` +
  `loras/pixelart.safetensors` (style, weight 0.8).
- One pipeline per run, loaded by `bggen/sd.py`, released in `finally`.

## The stage

| layer | kind | size | format | tiles |
|---|---|---|---|---|
| `ground` | scroll | 960x2000 | INDEXED8, bank 13 | 10 |
| `wisps` | loop | 960x540 | RGBA32, alpha 150 | 4 |

`ground` is clouds (rows 0-800) then mountains with snow (rows 800-2000);
`wisps` is a coverage-alpha cloud loop. Ground tile positions come from
`tile_positions(960)`: x = 0, 448 (512 wide, 64 overlap), y = 0, 384, 768,
1152, 1488 (512 tall, 128 overlap).

## Commands and measured time

```sh
bggen master  stages/sdtest.yaml
bggen upscale stages/sdtest.yaml --strength 0.40     # + blend + finish below
bggen blend   stages/sdtest.yaml
bggen finish  stages/sdtest.yaml
```

| step | result |
|---|---|
| `upscale --strength 0.40` (steps 5, guidance 1.5) | **212.056 s** total, **14 tiles** |
| seconds per tile | mean **14.687**, min 14.372, max 15.517 (first tile 15.517 = warm-up) |
| peak VRAM | **`torch.cuda.max_memory_allocated()` = 3036 MiB**, `max_memory_reserved()` = 3200 MiB |
| `blend` | 2.755 s |
| `finish` | 74.209 s (median cut + FS dither over 1.92 M pixels) |
| **no OOM** | tile size stayed at **512x512**; the 384-tall retry was not needed |

3036 MiB of 4096 MiB: about 1 GiB of headroom, so 512x512 tiles are safe on
this card. These numbers are from the run made **after** the loop-sky fix
below; the first run measured 209.102 s / 3034 MiB and is superseded.

## Seam score

Mean absolute row-to-row difference over the tile-overlap rows, divided by
the same measure over interior rows. 1.0 = the seam is no more visible than
the rest of the image.

| image | seam | interior | ratio | worst row step |
|---|---|---|---|---|
| `ground/full.png` (SD blend) | 1.135 | 1.075 | **1.055** | 3.0 |
| `ground/final.png` (quantised) | 2.530 | 2.487 | **1.017** | 5.6 |
| `wisps/full.png` (SD blend) | 0.336 | 0.262 | **1.282** | 0.7 |
| `wisps/final.png` (quantised) | 0.335 | 0.262 | **1.282** | 0.7 |

Overlap rows are y = 384, 768, 1152, 1488 for the ground and the two padded
loop boundaries for the wisps. Ratios near 1.0 mean no visible banding at
the tile joins; the quantiser does not make it worse. The wisps ratio sits
above 1 only because its interior is now almost flat: in absolute terms the
wrap differs by a third of one level out of 255, against a worst interior
step of 0.7.

The wisps row also checks the loop-sky fix — before it that layer measured
seam 0.382 against an interior of 0.403 **and** carried a 20-30 level jump
between rows 0 and last (`docs/experiments/bggen-loop-sky-seam.md`). Row
mean luminance of `wisps/base.png` now runs 163.1 .. 176.4 with rows 0 and
last both 163.1: a 13.3-level swing over the whole height, not a line.

## Visual check

- `work/sdtest/compare.png` — base | SD | quantised, full 960x2000 panels.
- `work/sdtest/compare_zoom.png` — the same three, rows 300-812 at 1:1.

The SD panel keeps the base's colour layout (the LAB match is doing its job)
and adds texture; the quantised panel follows the SD panel, not the base.

## Kill + resume

1. Deleted `work/sdtest/ground/tiles/` and started
   `bggen upscale stages/sdtest.yaml --strength 0.40 --resume`.
2. `kill -9` after **55 s**: 3 of 10 ground tiles written, **no
   `manifest.json`** for that layer.
3. `--resume` again: rc 0, `params_hash` unchanged
   (`1e63b701ead42153` before and after), all 10 tiles present.

**Finding — resume is per layer, not per tile.** `upscale_gpu` writes a
layer's `manifest.json` only after that layer's whole tile loop, so a kill
mid-layer leaves no manifest, the skip test (`existing_hash == params_hash`)
never fires, and the 3 finished tiles are re-rendered (**0 reused, 10
re-rendered**). The `wisps` layer, whose manifest survived, was skipped
entirely. Output is unaffected — the tiles are byte-identical either way —
but a mid-layer kill costs that layer again. Writing the manifest after each
tile would fix it; not done here (separate change, no card asked for it).

## Determinism (informational)

Deleted `work/sdtest/` and ran master → upscale → blend → finish again from
scratch, after the loop-sky fix. All **nine** outputs are byte-identical
between the two runs:

| file | sha256 (first 16) |
|---|---|
| `ground/final.indexed8.bin` | `b05ffb1fa8e90d86` |
| `ground/final.palette.bin` | `457ba43a5611ee6f` |
| `ground/final.png` | `4dd0ecdfd8d898fc` |
| `ground/base.png` | `6d79d66b1706c4c2` |
| `ground/full.png` | `badf599fb7d97db8` |
| `wisps/final.rgba32.bin` | `16e0835524564ae8` |
| `wisps/final.png` | `62e79f6d6c643369` |
| `wisps/base.png` | `da8cb34c8637fa70` |
| `wisps/full.png` | `4b8d5b9e967fdcb3` |

Seeds are `stage.seed + tile_index`, so the SD pass is reproducible on this
GPU. The ground outputs are unchanged by the loop-sky fix (it only touches
loop layers), which is a useful cross-check that the fix went where it was
meant to.

## Deviations found while running

1. **The LCM-LoRA needs an explicit `weight_name` offline.**
   `load_lora_weights(LORA_ID, local_files_only=True)` raised
   *"When using the offline mode, you must specify a `weight_name`"* —
   diffusers cannot guess the file name from the hub without network.
   `bggen/sd.py` now passes `weight_name="pytorch_lora_weights.safetensors"`
   (the file in the cache). The legacy scripts (`gen.py`, `batch.py`, …) do
   not pass `local_files_only` and so are unaffected by this.
2. **Resume granularity**, described above.
3. **The loop sky ramp did not wrap** — a pre-existing seam that card D's
   brighter sky exposed. Fixed in `master.py`, documented in
   `docs/experiments/bggen-loop-sky-seam.md`. It changed `wisps` (a loop
   layer), which is why the wisps rows above differ from the first run of
   this test; the kill/resume measurement predates that fix but exercises
   `upscale.py`, which did not change.
4. The five dry stages were re-run after both the `srgb_to_lab` fix
   (`docs/experiments/bggen-lab-roundtrip.md`) and the loop-sky fix; the
   pack output in `spritegen/build/` comes from those runs.
