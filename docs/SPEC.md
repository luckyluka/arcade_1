# SPEC — ARCADE-1 machine contract, v0.4 (architecture revision M27)

This document is the normative machine contract. It replaces SPEC v0.1.
`arcade1 info` prints the constants compiled from the same macros as the VM
and is authoritative where this document and the implementation differ.

## 1. Overview

v0.4 upgrades the fixed-function 2D arcade compositor:

- **32-bit XRGB8888 framebuffer**, double buffered (front = scan-out, back =
  compositor target; PRESENT swaps them)
- **2–4 priority layers** with per-layer global alpha and scroll offsets
- **OAM sprite table** in guest RAM: 256 sprite entries × 16 bytes
- **Command FIFO** (256 entries) decoupling CPU submission from compositor
  drain
- Per-sprite alpha, palette/tint, nearest-neighbour scaling; rotation
  optionally available via fixed-point 2x2 inverse transform
- Tilemap cell attributes (flip, palette bank, priority layer, alpha per cell)
- **SPRITE4_BATCH command** (0x9u): draws N 4-bit sprites from an instance
  table in guest RAM with one FIFO entry — the bullet/particle primitive

**Explicitly NOT a modern GPU:** no programmable shaders, no geometry
pipeline, no render-to-texture, no mipmaps, no z-buffer, no 3D.

## 2. Memory map

| Address range | Device | Size | Notes |
|---|---|---|---|
| `0x00000000`–`0x003FFFFF` | ROM | 4 MiB | guest program image |
| `0x20000000`–`0x2007FFFF` | RAM | 512 KiB | zeroed at reset; stack grows down from top |
| `0x40000000`–`0x40000FFF` | MMIO | 4 KiB | timer / video / input / audio |
| everything else | — | — | reads 0, writes ignored |

The framebuffer is **device-internal** (two 480×270 × 4-byte XRGB8888 buffers =
1,036,800 B total) and is not mapped into the guest address space. The guest
reaches it through video commands/registers and the OAM table in RAM.

RAM top = `0x2007FFFF`; stack initial SP = `0x20080000`.

## 3. MMIO window and device map

One 4 KiB window at **0x40000000**, serviced by a **single muxed handler** that
dispatches on the byte offset within the window:

| Offset range | Device |
|---|---|
| `0x000..0x0FF` | Timer |
| `0x100..0x1FF` | Video |
| `0x200..0x2FF` | Input |
| `0x300..0x3FF` | Audio |
| anything else | reads 0, writes ignored |

The register tables below (§4–§7) are normative.

## 4. Timer

Unchanged from v0.1. Exposes frame time to the guest; deterministic — one tick
per completed frame, no wall-clock.

| Offset | Register | Access | Behaviour |
|---|---|---|---|
| `0x00` | `TIMER_COUNT` | R | tick count, +1 per completed frame while enabled |
| `0x04` | `TIMER_CTRL` | R/W | bit0 = enable; other bits ignored on write, read as 0 |

Power-on: count = 0, enabled.

## 5. Video

The video device is a **fixed-function 2D compositor**. It renders into a
device-internal back buffer (32-bit XRGB8888, 320×240) and swaps it with the
front (scan-out) buffer on `PRESENT`. The guest drives it through parameter
registers, a command register, an OAM table in RAM, and a command FIFO.

### 5.1 Framebuffer

- 480 × 270 pixels, XRGB8888 (4 bytes/pixel), 518,400 B per buffer
- Two buffers: front (scanned out) and back (composited this frame)
- `PRESENT` swaps front/back and increments `STATUS`
- Power-on: both buffers cleared to black, front buffer visible

### 5.2 Video registers (offsets from MMIO window base, `0x100..0x1FF`)

| Offset | Register | Access | Behaviour |
|--------|----------|--------|-----------|
| `0x100` | `X` | R/W | draw X; signed, clipped to screen |
| `0x104` | `Y` | R/W | draw Y; signed, clipped to screen |
| `0x108` | `COLOR` | R/W | RGB565, masked to 16 bits |
| `0x10C` | `CMD` | W | command (see table below); other values ignored |
| `0x110` | `STATUS` | R | count of `PRESENT` commands executed |
| `0x114` | `ADDR` | R/W | image / source address (SPRITE, TILEMAP source) |
| `0x118` | `W` | R/W | width in pixels |
| `0x11C` | `H` | R/W | height in pixels |
| `0x120` | `MAP_ADDR` | R/W | TILEMAP cell-array address (ROM or RAM) |
| `0x124` | `TILE_ADDR` | R/W | TILEMAP tile-set image address |
| `0x128` | `COLS` | R/W | TILEMAP grid width in cells (0 = draws nothing) |
| `0x12C` | `ROWS` | R/W | TILEMAP grid height in cells (0 = draws nothing) |
| `0x130` | `CAM_X` | R/W | camera X, signed pixels; power-on 0 |
| `0x134` | `CAM_Y` | R/W | camera Y, signed pixels; power-on 0 |
| `0x138` | `PAL_INDEX` | R/W | palette entry index 0..255 |
| `0x13C` | `PAL_DATA` | R/W | **XRGB8888 entry** at `PAL_INDEX`; write stores and auto-increments (wraps 255→0); read returns entry without incrementing |
| `0x140` | `PAL_BANK` | R/W | palette bank 0..15, used by `SPRITE4`; power-on 0 |
| `0x144` | `FLAGS` | R/W | bit0 = flip X, bit1 = flip Y, used by `SPRITE4`; power-on 0 |
| `0x198` | `VIDEO_MODE` | R/W | bit0 = compositor mode (1 = v0.4 compositor, 0 = legacy RGB565); power-on 0 |
| `0x1A0` | `OAM_ADDR` | R/W | RAM address of the OAM table |
| `0x1A4` | `OAM_COUNT` | R/W | number of sprite entries (0..255) |
| `0x1A8` | `VIDEO_FIFO` | W | push a command word into the FIFO |
| `0x1AC` | `VIDEO_STATUS` | R | bit0 = FIFO full, bit1 = FIFO empty, bit2 = compositor busy |

### 5.3 Layer control registers (`0x148..0x1FF`, 4 layers)

Each layer `N` (0..3) occupies 20 bytes:

| Offset | Register | Access | Behaviour |
|--------|----------|--------|-----------|
| `0x148 + N×20` | `LAYER_N_BASE` | R/W | RAM address of the layer's tilemap cell array or sprite list |
| `0x14C + N×20` | `LAYER_N_XOFF` | R/W | layer scroll X, signed pixels |
| `0x150 + N×20` | `LAYER_N_YOFF` | R/W | layer scroll Y, signed pixels |
| `0x154 + N×20` | `LAYER_N_ALPHA` | R/W | layer global alpha 0..255 (0 = fully transparent) |
| `0x158 + N×20` | `LAYER_N_CTRL` | R/W | bit0 = enable; bits 1–3 = priority 0..3; other bits ignored |

Layer 0 is the background floor; higher-priority layers draw on top. The
compositor scans each output line front-to-back (highest priority first): for
each pixel it fetches the topmost enabled layer with a non-transparent texel,
blends with layers below using per-layer alpha, and writes the result to the
back buffer.

Layer `BASE` points into guest RAM; tilemaps and sprite lists live in RAM,
not in the framebuffer.

### 5.4 OAM sprite table

The sprite attribute table lives in guest RAM. Its address and count are set
through two dedicated registers:

| Offset | Register | Access | Behaviour |
|--------|----------|--------|-----------|
| `0x1A0` | `OAM_ADDR` | R/W | RAM address of the OAM table |
| `0x1A4` | `OAM_COUNT` | R/W | number of sprite entries (0..255) |

Each sprite entry is 16 bytes:

| Offset | Field | Meaning |
|--------|-------|---------|
| `+0` | `x` | signed 16-bit screen X |
| `+2` | `y` | signed 16-bit screen Y |
| `+4` | `tile` | tile index into the layer's tile sheet |
| `+6` | `palette` | palette bank index 0..15 |
| `+8` | `flags` | bit0 = hflip, bit1 = vflip, bits 2–3 = priority layer, bits 4–7 = alpha 0..15 |
| `+10..+15` | reserved | future scale_x / scale_y / rotation |

The compositor walks OAM each frame, clips each sprite to the screen, fetches
tile data (1-bpp or 4-bpp), tints with the palette, applies per-sprite alpha,
and writes to the back buffer in priority order.

Up to 256 sprite entries may be active per frame; each entry costs 16 bytes
of guest RAM (4 KiB for a full table).

### 5.5 Command FIFO

| Offset | Register | Access | Behaviour |
|--------|----------|--------|-----------|
| `0x1A8` | `VIDEO_FIFO` | W | push a command word into the FIFO |
| `0x1AC` | `VIDEO_STATUS` | R | bit0 = FIFO full, bit1 = FIFO empty, bit2 = compositor busy |

- CPU writes command words into `VIDEO_FIFO` via `sw`
- Compositor drains the FIFO during blanking / between frames
- `PRESENT` (both a register command and a FIFO command) swaps front/back
  buffers and increments `STATUS`
- FIFO depth: 256 entries × 4 bytes = 1 KiB
- Power-on: FIFO empty, compositor idle

### 5.6 Commands (`CMD` or FIFO word)

| Value | Command | Behaviour |
|---|---|---|
| 1 | `CLEAR` | fill whole screen with `COLOR` |
| 2 | `SET_PIXEL` | plot `COLOR` at (`X`,`Y`), clipped |
| 3 | `PRESENT` | swap front/back buffers, increment `STATUS`, end frame |
| 4 | `FILL` | fill `W`×`H` rectangle at (`X`,`Y`) with `COLOR`, clipped |
| 5 | `SPRITE` | blit 1-bpp image at `ADDR`, `W`×`H`, at (`X`,`Y`) |
| 6 | `TILEMAP` | draw `COLS`×`ROWS` grid of 32-bit cells at `MAP_ADDR`, tile set at `TILE_ADDR` |
| 7 | `SPRITE4` | blit 4-bpp image at `ADDR`, `W`×`H`, at (`X`,`Y`), palette bank from `PAL_BANK`, flips from `FLAGS` |
| 8 | `TILEMAP4` | draw `COLS`×`ROWS` grid of 4-bit tiles; each cell supplies its own palette bank and flips |
| 9 | `SPRITE4_BATCH` | blit N 4-bit sprites from an instance table in guest RAM at `ADDR`; `X` = instance count, `Y` = stride (0 = 16); each instance is 16 bytes: +0 int16 x, +2 int16 y, +4 uint32 addr (sprite pixel data), +8 uint8 w, +9 uint8 h, +10 uint8 bank (0 = use `PAL_BANK`), +11 uint8 flags (bit0 hflip, bit1 vflip), +12 uint8 alpha (0 = skip), +13..15 reserved |

World-space vs screen-space: `SPRITE` and `TILEMAP` draw at
(`X − CAM_X`, `Y − CAM_Y`). `CLEAR`, `SET_PIXEL` and `FILL` are screen-space
(HUD). `CAM_X`/`CAM_Y` power on at (0,0).

### 5.7 Image formats

**1-bpp** (SPRITE, TILEMAP tiles): row-major, rows padded to whole bytes,
MSB = leftmost. Set bits drawn in command colour; clear bits transparent.

**4-bpp** (SPRITE4, TILEMAP4 tiles): two pixels per byte, leftmost pixel in
the HIGH nibble, row-major, width must be even. Pixel value 0 transparent;
value `v` (1..15) draws `PALETTE[bank×16 + v]`.

**TILEMAP cell** (32-bit little-endian word): bits `[15:0]` = tile index
(`0` = empty, skipped); bits `[16–17]` = palette bank; bit 18 = hflip; bit 19
= vflip; bits 20–21 = priority layer; bits 22–23 = alpha; bits `[31:24]`
reserved.

**Palette**: 256-entry XRGB8888 table organised as 16 banks of 16 colours. A
4-bit pixel value `v` (1..15) selects `PALETTE[bank×16 + v]`; value 0 is
transparent. Entries uploaded through `PAL_INDEX`/`PAL_DATA` as full 32-bit
XRGB8888 values. Power-on: entry 0 = black, entries 1..15 = fixed 16-colour
default, entries 16..255 = black.

Invalid sizes: zero `W` or `H` draws nothing; odd `W` for 4-bpp draws nothing;
source address outside ROM/RAM draws nothing with no side effects.

Power-on: all parameters zeroed, `STATUS` = 0, palette at default.

### 5.8 Display conformance

The presented frame is the **front-buffer contents at the end of the frame**
(§8 "Frame boundaries"). `PRESENT` swaps buffers and increments `STATUS`. How
an implementation double-buffers or scans out is not specified, as long as the
viewer sees the front buffer at frame end.

## 6. Audio

Unchanged from v0.1. Single square-wave tone channel.

| Offset | Register | Access | Behaviour |
|---|---|---|---|
| `0x300` | `AUDIO_FREQ` | R/W | tone frequency in Hz (0 = constant level while enabled) |
| `0x304` | `AUDIO_CTRL` | R/W | bit0 = tone enable; other bits ignored, read as 0 |

Power-on: `AUDIO_FREQ` = 440 Hz, `AUDIO_CTRL` = enabled.

## 7. Input

Unchanged from v0.1. Read-only 8-button pad register.

| Offset | Register | Access | Bits |
|---|---|---|---|
| `0x200` | `INPUT_PAD` | R | bit0 up, bit1 down, bit2 left, bit3 right, bit4 A, bit5 B, bit6 start, bit7 select |

Read-only; writes ignored. Reflects the host-supplied controller state for the
current frame.

## 8. Timing, frame protocol and determinism

- **Display:** 480×270 drawable region (scales 2× to 960×540, 4× to 1920×1080),
  **60 fps**. Pinned — see `ARCADE1_WIDTH`/`ARCADE1_HEIGHT`.
- **Device cost:** pixel-bound, not instruction-bound. Tilemap command is
  windowed (only on-screen cells visited/fetched).
- **Audio:** 48,000 Hz stereo; 800 stereo frames per 60 fps video frame.
- **Frame protocol (present-yield):** guest `main()` is an infinite loop whose
  body ends in `PRESENT`. `arcade1_run_frame()` runs guest instructions until
  the next `PRESENT` or the cap. One guest iteration = one host frame.
- **Instruction cap:** at most 1,000,000 instructions per frame (safety cap,
  not part of the game contract).
- **Timer:** exactly 1 tick per completed frame.
- **Determinism (hard requirement):** the machine is a pure function of
  (ROM, reset state, per-frame input sequence). No interrupts, no wall-clock,
  no entropy, no floating point. Same ROM + same input ⇒ identical per-frame
  hash sequence and identical final framebuffer across runs and hosts.

### Frame boundaries

`arcade1_run_frame()` ends the frame at the first of:

1. **`PRESENT` executed.** The `sw` writing `CMD = PRESENT` completes; `STATUS`
   increments; the frame ends; no instruction after it runs this frame.
2. **`pc` unchanged.** A step leaves `pc` identical (self-loop). The condition
   is re-tested from a fresh baseline every frame.
3. **Step cap.** 1,000,000 steps executed.

After `PRESENT`, the next frame starts at the instruction after `PRESENT`. After
a self-loop or the cap, it resumes at the stopping point.

`instret` and step count are diagnostic, not conformance.

## 9. Program model and image format (`.arc1`)

Unchanged from v0.1. Flat RV32IM image entered at reset vector 0x0000. Bare
metal: no libc, no OS, no SDK at runtime.

The **`.arc1` v1** container:

| offset | size | field |
|---|---|---|
| 0 | 4 | magic `"ARC1"` |
| 4 | 1 | version (1) |
| 5 | 1 | reserved, must be 0 |
| 6 | 2 | reserved, must be 0 |
| 8 | 4 | payload_size (LE u32, 1..4096) |
| 12 | 4 | payload_crc32 (LE u32, IEEE CRC-32) |
| 16 | N | payload (flat RV32IM ROM image) |

CRC-32 covers payload only; IEEE poly `0xEDB88320`. Raw flat `.bin` remains
accepted for backward compatibility.

## 10. Compatibility rules (v0.4 contract)

These make v0.4 a contract:

1. **The C VM is the reference.** Any other implementation conforms iff it
   produces, for every ROM + input script, the same per-frame framebuffer,
   same audio samples, same observable device-register behaviour as
   `src/arcade1/`.
2. **Determinism is mandatory.** Same ROM + same input ⇒ identical output,
   byte for byte, every run and every host. No interrupt, entropy,
   wall-clock, or FP.
3. **The memory map is fixed** (§2): ROM at 0x00000000, RAM at 0x20000000,
   MMIO at 0x40000000, at the sizes given.
4. **The register map is fixed** (§3–§7). Offsets, access rights, power-on
   values, command semantics are part of the contract.
5. **No faulting.** Bad reads return 0, bad writes ignored; the machine never
   traps.
6. **The frame protocol is present-yield** (§8). Frame boundaries follow the
   three rules; the 1,000,000-instruction cap is a safety net.
7. **`.arc1` v1 is the image format** (§9); raw `.bin` remains accepted.
8. **Included features (v0.4):** 32-bit XRGB8888 framebuffer, double
    buffering, priority layers, per-layer alpha, OAM sprite table (256
    entries), per-sprite alpha, palette/tint, nearest-neighbour scaling,
    tilemap cell attributes, command FIFO (256 entries), `SPRITE4_BATCH`
    batch draw command, fixed-point trig SDK helpers (`fx_sin`, `fx_cos`,
    `fx_mul`). Rotation and bilinear scaling are optional per-sprite
    extensions, not required for conformance.
9. **Excluded features stay excluded** for v0.4: interrupts, entropy/RNG,
   floating point, programmable shaders, geometry pipeline, render-to-texture,
   mipmaps, anisotropic filtering, post-processing, 3D, z-buffer, stencil,
   filesystem/dynamic allocation/threading.

Any change to rules 2–6 is a breaking change to the v0.4 contract and
requires a version bump and documented migration. The shipped games plus the
Scroll demo run against committed golden images and are the regression suite
that must continue to pass. A change to those golden files is a behaviour
change and must be justified in the commit message with the spec section it
moves.

## 11. Migration from v0.1

v0.1 games built as `.arc1` still load and run under v0.4 in **legacy mode**:

- Front buffer interpreted as RGB565 (compositor reads byte pairs as 16-bit
  pixels), single-buffered, layer 0 opaque alpha=255
- OAM empty; sprite commands via legacy synchronous MMIO still work
- `VIDEO_MODE` compatibility bit selects legacy vs. compositor mode at reset

Legacy mode must not constrain the new graphics model; if it complicates the
compositor it is dropped and old games must be rebuilt for v0.4.

Every v0.4 `.arc1` hash differs from its v0.1 counterpart because the machine
contract changed. All games must be rebuilt and their goldens regenerated.
