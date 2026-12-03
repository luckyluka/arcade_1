# ARCADE-1 Ambient World Foundation

This is the host-side foundation for deterministic offline ambient worlds.
The first world is **Rainy Pixel Village**.

It is deliberately small: fixed camera, static village geometry, rain,
lamps, trees, river animation, and three cached walk-sprite NPCs. It has
no combat, score, player input, game-over state, AI, networking or uploader.

## Architecture

```text
world seed
  -> deterministic stdlib PRNG
  -> world.json + manifest.json
  -> generated rainy_village_world.h
  -> RV32 guest
  -> existing ArcForge/arc1-assetc cached sprites
  -> fixed 480x270 60 FPS simulation
  -> PNG frame capture or FFmpeg
```

The host generator is [tools/ambient_world.py](../tools/ambient_world.py).
The guest is [rainy_village.c](../programs/ambient/rainy_village.c).

The guest reuses the cached
[walkdemo sprite sheet](../programs/experimental/walkdemo_sheet.h) instead
of recompiling or generating an image per frame.

## Deterministic seed

The seed controls:

- building positions and variants,
- tree positions and variants,
- NPC positions, variants, speed and phase,
- lamp phases,
- rain positions and speed,
- river phase.

The generator uses a fixed LCG:

```text
state = state * 1664525 + 1013904223 mod 2^32
```

It has no wall-clock source and no `random.Random`.

## Generate

```bash
python3 tools/ambient_world.py generate \
  --seed 4107 \
  --frames 3600 \
  --out out/rainy_village-4107
```

The output is:

```text
out/rainy_village-4107/
  world.json
  manifest.json
  seed.txt
  rainy_village_world.h
```

The manifest contains the world ID, seed, simulation version, frame count,
FPS, 480×270 resolution, world hash, cached assets and entity count.

## Build and preview

```bash
make rainy-village AMBIENT_SEED=4107 AMBIENT_FRAMES=360
build/arcade1 run programs/build/rainy_village.arc1 \
  --frames 360 \
  --capture-dir out/rainy-village-preview \
  --format png \
  --quiet
```

Or use the host render command:

```bash
python3 tools/ambient_world.py render \
  --seed 4107 \
  --frames 360 \
  --output out/rainy-village-preview
```

With FFmpeg available:

```bash
python3 tools/ambient_world.py render \
  --seed 4107 \
  --frames 360 \
  --output out/rainy-village-preview \
  --ffmpeg-out out/rainy-village-preview.mp4
```

## Fixed-timestep animation

At 60 FPS:

```text
frame 3600 = exactly one minute
```

Animation and environmental motion use `arcade1_timer_count()` or frame
numbers derived from it. They do not use host elapsed time or CPU speed.

NPC schedules are deterministic walking/stopping cycles. Rain and river
motion derive directly from the frame number and the generated seed
tables.

## Tests

Run:

```bash
make test-rainy-village AMBIENT_SEED=4107 AMBIENT_FRAMES=360
```

The test verifies:

- repeated seed generation is byte-identical,
- a changed seed changes `world.json`,
- manifest resolution/frame/seed fields,
- repeated guest runs have the same PNG and frame hashes,
- named simulation state advances,
- the 360-frame result matches the committed rainy-village golden.

## Caching

The guest uploads one cached walkdemo palette once and draws references
from the generated sheet header. It does not parse a manifest or compile
sprites in the guest loop.

World and asset setup belong in the host pipeline. Only deterministic
positions and frame state belong in the guest.

## Next expansion

The next cards should add only:

- more cached body plans and variants,
- a generated tilemap scene,
- an explicit camera keyframe path,
- direct FFmpeg stdin streaming,
- longer-frame regression and performance metrics.

Do not add a general ECS, game engine, LLM, uploader or free-form DSL for
the next milestone.
