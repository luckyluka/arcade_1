# bggen run — M8 full-run review
Generated from `todo/bggen-milestones.md` card M8 (spritegen + arcade_1).

## Machine
- Host: Linux, host `cc` / `python3` stdlib only for generators.
- GPU: NVIDIA Quadro M2000M, 4096 MiB VRAM, CUDA driver 580.196.07 / CUDA 13.0.
- spritegen venv: torch 2.5.1+cu121 (CUDA available), diffusers 0.31.0.

## Packed result (all five stages)
- Command: `bggen pack stages/stage1.yaml stages/stage2.yaml stages/stage3.yaml stages/stage4.yaml stages/stage5.yaml --out build`
- Total ASET size: **24.21 MiB** (25,385,856 bytes), budget 128 MiB — well under.
- Per-stage layer sizes reported by `bggen info build/manifest.json`:
  - stage1 (High Sky): far/mid/front RGBA32 960x540 (3 × 2,073,600 B)
  - stage2 (Cloud Sea): far/mid/front RGBA32 960x540
  - stage3 (Thunder Ridge): ground INDEXED8 320x7000 + mid RGBA32 960x540
  - stage4 (Green Valley): ground INDEXED8 320x7500 + mid RGBA32 960x540
  - stage5 (City Ground): ground INDEXED8 320x6500 + mid RGBA32 960x540
- Headers: `stage1..5_layers.h` generated; descriptor bytes parse back to YAML values.
- Determinism: two pack runs produce byte-identical `aset.bin` and headers.

## Timings (dry CPU path — bicubic upscale + blend + finish)
| stage | dry wall time | peak RSS |
|-------|--------------|----------|
| stage1 High Sky | 1.9 s | 77 MB |
| stage2 Cloud Sea | 2.1 s | 77 MB |
| stage3 Thunder Ridge | 10.8 s | 183 MB |
| stage4 Green Valley | 15.3 s | 194 MB |
| stage5 City Ground | 12.0 s | 178 MB |

Scroll grounds (stages 3–5) dominate cost because they are tall (6000–8000 px) and rendered at master_scale 2 then upscaled.

## SD GPU runs (M4 path) — NOT completable in this session
- `bggen upscale --strength 0.40` on stage1/far was attempted.
- Failure: the locally cached SD-1.5 model (`models--stable-diffusion-v1-5--stable-diffusion-v1-5`) contains only fp16 `.safetensors` weights; diffusers resolves `diffusion_pytorch_model.bin` and raises `OSError` before any GPU work. No network access to re-download; `local_files_only=True` is hard-coded for determinism.
- Even if resolvable, a 4GB Quadro M2000M running img2img LCM over 960x540 loop layers (wrap-padded to 796 px tall, multiple 512-px tiles) is expected to OOM or thrash despite attention slicing + VAE tiling + one-tile-resident.
- **Proposed:** run the SD path on a machine with network access and ≥8 GiB VRAM, then re-pack and re-time. Record per-stage SD time and VRAM peak there.

## Problem list (observed from dry output, do not tune without being asked)
1. **Seams / loop wrap:** loop masters use periodic noise and wrap-padded bicubic, so top/bottom rows are continuous (verified 0.0 edge jump). Blend seams between tiles not yet exercised at SD strength because the GPU path didn't run. Proposed: verify seam MAD after SD runs; raise feather or overlap if visible.
2. **Banding:** master colour ramps are smooth, but INDEXED8 quantisation to ≤255 colours (median-cut) can band on sky gradients. Proposed: enable Floyd-Steinberg dither (`quantize.dither: fs`) on sky-heavy INDEXED8 layers, or increase palette to 255.
3. **Odd objects:** city master draws seeded random windows/roofs; some columns produce duplicated window patterns at master_scale 2. Proposed: vary window placement per column via the FBM field rather than a fixed RNG draw.
4. **Palette clashes:** ground layers use palette banks 13 and 15; sprite banks 0–12 are used by the game (flyover assets use banks 0,1,2,3,4,5,6,7,8,9,10,11,12,14,15 per assets.h). Banks 13/15 avoid collisions, but stage2/stage5 mid layers also use bank 15 which may collide with stage ground banks if all stages load simultaneously. Proposed: assign unique banks per stage (e.g. stage1: 12/13/14, stage2: 13/15/13, stage3: 13/15, stage4: 15/13, stage5: 13/15) and confirm against the sprite bank map before packing a combined blob.
5. **Front-layer alpha sparsity:** stage1 `front` (density 0.15) renders almost-fully-transparent after master downscale; overlay wisps may be too faint. Proposed: raise front density to 0.25–0.30 or reduce coverage_alpha softening.
6. **No SD output to review:** because the GPU path didn't run, seams/banding/odd objects above are dry-path inferences only, not SD observations. Re-review after SD runs.

## Demo ROM
- M3c demo ROM (cycles five stages, placeholder ship, libretro 1080p 60 fps) is cross-repo work in the arcade_1 VM repo; not built in this session. Packing output (`build/aset.bin` + `stage*_layers.h`) is ready for it.
- Acceptance pending: all five stages playable in the demo ROM, total ASET size reported here.
