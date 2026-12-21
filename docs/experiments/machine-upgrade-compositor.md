# docs/experiments/machine-upgrade-compositor.md

## Machine Upgrade: Enhanced 16-bit Arcade Compositor

**Status:** design proposal (not implemented)  
**Scope:** `src/arcade1/` machine contract + SPEC.md; no game code changes required  
**Goal:** a visibly richer 2D arcade machine — 32-bit color, layered parallax,
scaled/rotated sprites, double-buffered scan-out — while staying a *fixed-function
arcade compositor*, not a programmable GPU.

---

### 1. What stays the same

- RV32IM core, flat little-endian memory map, ROM/RAM/MMIO regions
- Determinism: no wall-clock, no unseeded RNG, no interrupts, no async events
- `.arc1` v1 envelope (16-byte header + flat RV32IM image + CRC-32)
- Guest `main()` loops `update/draw` ending in PRESENT; one guest iteration per
  host frame
- Device MMIO window routed to timer/video/input/audio; 32-bit `lw`/`sw` only
- The C VM remains the reference implementation; FPGA mirrors it

---

### 1.5 Proposal assessment

The following table reflects the agreed keep/defer/no decisions for the
upgrade. Items marked ✅ are included in this design; items marked ❌ are
explicitly excluded; items marked 🟡 are deferred or strongly considered.

| Proposal | Assessment | Keep? | Why |
|---|---:|:---:|---|
| 32-bit XRGB8888 framebuffer | 9/10 | ✅ Yes | Enough color depth for smooth artwork, gradients, transparency, effects, UI |
| Double buffering | 9/10 | ✅ Yes | Clean presentation, no tearing |
| 2–4 priority layers | 10/10 | ✅ Yes | Backgrounds, parallax, terrain, sprites, effects, UI |
| OAM sprite table | 10/10 | ✅ Yes | Proper sprite model, moves rendering off CPU MMIO |
| 1-bpp / 4-bpp tile sources | 9/10 | ✅ Yes | Compact assets even with 32-bit framebuffer |
| 8-bpp / indexed assets | 10/10 | ✅ Yes | Bridge between pixel art and richer artwork |
| Per-sprite alpha | 10/10 | ✅ Yes | Smoke, particles, shadows, UI, glows |
| Layer alpha | 9/10 | ✅ Yes | Parallax atmosphere, fades, overlays, transitions |
| Nearest-neighbour scaling | 10/10 | ✅ Yes | Cheap, works for pixel art and 2D sprites |
| Bilinear scaling | 8/10 | 🟢 Probably | Worth it if non-pixel-art graphics are supported; validate FPGA resources |
| Rotation | 7/10 | 🟢 Maybe | Useful for vehicles/effects, but substantial hardware complexity |
| Fixed-point scaling | 10/10 | ✅ Yes | Deterministic compromise |
| Fixed-point rotation | 7/10 | 🟢 Maybe | Only if rotation is part of the visual vocabulary |
| Palette/tint | 9/10 | ✅ Yes | Visual variation without duplicating assets |
| Tilemap cell attributes | 9/10 | ✅ Yes | Efficient large backgrounds/terrain, deterministic |
| Command FIFO | 8–16 entries | ✅ Strongly consider | Decouples CPU submission from compositor drain; small and cheap |
| FPGA line compositor | 9/10 | ✅ Strongly consider | Rich 32-bit visuals without two full framebuffers in BRAM; complex FSM |
| 320×240 native resolution | 8/10 | 🟢 Probably | Constrained arcade resolution, works with external HDMI scaling |
| Full 32-bit 320×240 framebuffer | 9/10 | ✅ Yes | ~307 KB per buffer, ~614 KB double-buffered; reasonable if BRAM allows |
| Legacy RGB565 mode | 8/10 | 🟢 Yes if cheap | Compatibility, but must not constrain the new graphics model |
| Arbitrary programmable shaders | 1/10 | ❌ No | Breaks the fixed-function machine model |
| Geometry / rasterization | 2/10 | ❌ No | Not needed for a 2D machine |
| Render-to-texture | 4/10 | 🟡 Later | Increases machine complexity quickly |
| Mipmaps | 2/10 | ❌ No | Not justified |
| Advanced filtering | 4/10 | 🟡 Later | Bilinear is probably enough |
| 3D / Z-buffer / stencil | 1/10 | ❌ No | Completely different machine philosophy |

---

### 2. What changes (machine contract additions)

#### 2.1 Framebuffer: 32-bit XRGB8888, double buffered

- One screen = 320×240 pixels × 4 bytes = 307,200 B per buffer
- Two buffers (front = scan-out, back = compositor target), ping-pong on PRESENT
- MMIO gains a `DISP_ADDR` (which buffer is visible) and `FB_BASE` (back-buffer
  window base, if banked)

#### 2.2 Priority layers: 2–4

Each layer has a small control register block:

| Register | Meaning |
|---|---|
| `LAYER_N_BASE` | framebuffer/RAM address of layer tilemap or sprite list |
| `LAYER_N_XOFF`, `LAYER_N_YOFF` | layer scroll offset (world space) |
| `LAYER_N_ALPHA` | global layer alpha 0..255 (0 = transparent) |
| `LAYER_N_PRI` | priority 0..3 (drawn front-to-back) |
| `LAYER_N_ENABLE` | 0/1 |

The compositor scans each output line front-to-back: for each pixel, fetch the
topmost enabled layer with a non-transparent texel, blend with layers below
using per-layer global alpha, write the result to the back buffer. Opaque layer
0 (background) is the floor.

#### 2.3 Sprite attribute table (OAM)

Instead of inline command registers per sprite, the video device reads an OAM
in RAM. Each sprite entry (16 bytes):

| Offset | Field | Meaning |
|---|---|---|
| 0 | x | signed 16-bit screen x |
| 2 | y | signed 16-bit screen y |
| 4 | tile | tile index into the layer's tile sheet |
| 6 | palette | palette bank index |
| 8 | flags | bit0 hflip, bit1 vflip, bit2-3 priority layer, bit4-7 alpha |
| 10..15 | reserved / future (scale_x, scale_y, rotation) |

The compositor walks OAM each frame, clips to screen, fetches 1-bpp or 4-bpp
tile data, tints with palette, applies per-sprite alpha, writes to the back
buffer in priority order.

#### 2.4 Scaling and rotation

- **Nearest scale:** source address step = fixed-point `1 << subpixel_bits`
- **Bilinear scale:** 4-tap fetch + linear interpolate per channel (one
  multiplier + adder chain per pixel channel)
- **Rotation:** 2x2 inverse transform per output pixel (cos/sin from a small
  LUT or CORDIC; RV32IM M-extension multiply already exists in the core)

All optional per-sprite flags; a plain unscaled, unrotated sprite costs the
same as today's 1-bpp blit.

#### 2.5 Command FIFO

Replace synchronous one-command-at-a-time MMIO with a small FIFO (8–16 entries)
in the video device:

- CPU writes commands into FIFO via `sw` to `VIDEO_CMD` register
- Compositor drains FIFO during blanking / between frames
- PRESENT swaps front/back buffers and increments frame counter
- `VIDEO_STATUS` register: FIFO full/empty, compositor busy/idle

This removes the CPU stall of waiting for each blit to complete before issuing
the next. The FIFO is small (8–16 entries × 64 B ≈ 1 KB BRAM) and cheap, so it
is **strongly consider** rather than defer — OAM moves sprite data to RAM, but
the FIFO still decouples submission from drain across the 60 fps frame
protocol.

#### 2.6 Tilemap per-cell attributes

Extend the 32-bit cell format:

| Bits | Field |
|---|---|
| 0–15 | tile index |
| 16–17 | palette bank |
| 18 | hflip |
| 19 | vflip |
| 20–21 | priority layer |
| 22–23 | alpha |
| 24–31 | reserved |

Windowing (visible column/row only) is unchanged — still bounded by screen size,
not map size.

---

### 3. What this is NOT (not a modern GPU)

Explicitly out of scope, per ARCHITECTURE.md §9 extended:

- Programmable shaders / fragment programs
- Geometry pipeline, vertex transform, model-view-projection matrices
- Render-to-texture / offscreen render targets (beyond the two framebuffers)
- Mipmaps, texture filtering beyond bilinear, anisotropic filtering
- Post-processing (bloom, motion blur, depth of field)
- 3D, z-buffer, stencil

It remains a **fixed-function 2D compositor**: blit, fill, clear, layer, alpha,
scale, rotate. The complexity ceiling is a small FSM + line buffer + multiplier,
not a shader core.

---

### 4. FPGA resource estimates (order of magnitude)

| Feature | Cost |
|---|---|
| 32-bit framebuffer ×2 | ~614 KB BRAM (the binding constraint) |
| OAM (64 sprites × 16 B) | 1 KB BRAM or distributed RAM |
| Layer registers (4 layers × 6 regs) | ~100 LUTs |
| Blend unit (1 multiplier + adder per channel) | ~200–400 LUTs |
| Scale/rotate address gen | ~300–500 LUTs |
| Command FIFO (16 × 64 B) | ~1 KB BRAM |
| Scan-out + arbitration | ~100–200 LUTs |
| FPGA line compositor (alternative to double buffering) | Complex FSM + line buffer; avoids two full framebuffers in BRAM |

Measured from ARCHITECTURE.md §3: true graphics fetch is ~1–11 KB/frame and
~9.2 MB/s framebuffer traffic at 60 fps — trivial for even a small FPGA. BRAM
capacity (two 307 KB buffers) is the real sizing question, not logic speed.
If BRAM is tight, the **FPGA line compositor** is the strongly-considered
alternative: render scanlines on the fly instead of holding two full
framebuffers, at the cost of a more complex FSM.

---

### 5. Impact on games and conformance

Per AGENTS.md rule 7: **any `src/` change changes every game's hash.** This
upgrade requires:

- `SPEC.md` rewritten to v0.4+ with the new memory map, layer registers, OAM
  format, command FIFO, and double-buffering protocol
- All games rebuilt; every `.arc1` hash changes
- Guest SDK headers updated (new MMIO register offsets, OAM struct)
- Determinism re-verified: two identical sessions byte-identical output
- Zero warnings under `-Wall -Wextra -Wpedantic` for every game
- `arcade1 info` prints the new constants (trust rule)

---

### 6. Backward compatibility

Existing RGB565 games can run unchanged if the machine boots in "legacy mode"
and the compatibility cost is cheap:

- Front buffer interpreted as RGB565 (compositor reads pairs of bytes as one
  16-bit pixel), single-buffered, layer 0 opaque alpha=255
- OAM empty; sprite commands via legacy synchronous MMIO still work
- `DISP_ADDR` defaults to buffer 0

A compatibility bit in a `VIDEO_MODE` register selects legacy vs. compositor
mode, detected at reset. Games can opt in to the new features by writing the
new registers. Legacy mode must not constrain the new graphics model — if it
complicates the compositor, it is dropped.

---

### 7. Open questions before implementation

1. BRAM budget: does the target FPGA hold two 307 KB framebuffers + OAM + FIFO,
   or is the FPGA line compositor needed instead?
2. Is one back buffer enough, or is triple buffering needed to avoid compositor
   / scan-out contention?
3. 1-bpp vs 4-bpp tile sources for the upgraded blitter? (4-bpp needs 2× fetch
   but 16 colors per tile without palette indirection)
4. Fixed-point subpixel precision: 4 or 8 fractional bits?
5. Is rotation (2x2 inverse transform per pixel) justified by flyover's visual
   vocabulary, or should it stay deferred?
6. Is bilinear scaling worth the multiplier chain, or is nearest-neighbour
   sufficient for the intended art style?
7. Is legacy RGB565 mode cheap enough to implement without constraining the new
   graphics model?

Document answers in `docs/experiments/` alongside any prototype.

---

### 8. Acceptance before any `src/` change

- [ ] `SPEC.md` v0.4+ written and reviewed
- [ ] FPGA resource estimate validated against target device
- [ ] Legacy-mode compatibility proven (old `.arc1` files still run)
- [ ] Every game rebuilt, warnings zero, determinism OK
- [ ] `arcade1 info` reports new constants
- [ ] Findings recorded in `docs/experiments/` per AGENTS.md rule 9
