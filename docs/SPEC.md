# SPEC — ARCADE-1 machine contract, v0.6 (architecture revision M31)

This document is the normative machine contract. It replaces SPEC v0.4.
`arcade1 info` prints the constants compiled from the same macros as the VM
and is authoritative where this document and the implementation differ.

**v0.6 changes.** The machine gains a read-only ASSET window loaded from a
new `.arc1` v2 `ASET` section, with bitmap scroll layers and command `0xE`
defined as v0.6 increments. Existing v0.4 and v0.5 images remain compatible.

**v0.5 changes.** The machine gains a 960×540 logical mode, 8-bit indexed
sprites with a 16-bank × 256-entry palette, and 32-bit RGBA sprites with
per-pixel alpha. v0.4 remains available as a separate build/compatibility
mode: 480×270, RGB565 scanout, 16 banks × 16 entries, 1/4-bpp sprites.
v0.5 is a new machine contract, not a patch: it changes the register map,
image formats, palette size and display geometry, so `.arc1` images and
goldens must be rebuilt/migrated (§10–§11).

## 1. Overview

v0.5 upgrades the fixed-function 2D arcade compositor:

- **v0.6 additions**: read-only ASSET window, bitmap scroll layers and
  `.arc1` v2.

- **960×540 logical mode** (v0.5), shown at 2× integer scale on 1080p;
  v0.4 remains 480×270.
- **32-bit XRGB8888 internal compositing** at either resolution; the v0.5
  scanout is RGB565 for host compatibility (see §5.1 and the open-decision
  note: an XRGB8888 scanout is a separate host-adapter increment).
- **8-bpp indexed sprites**: one byte per pixel, 0 transparent, 1..255
  colours, 16 palette banks of 256 XRGB8888 entries (4096 entries total).
- **32-bit RGBA sprites**: four bytes per pixel (R,G,B,A), real per-pixel
  alpha, source-over blending, deterministic fixed-point.
- **New commands** `SPRITE8`, `SPRITE_RGBA`, `SPRITE8_BATCH`,
  `SPRITE_RGBA_BATCH` (0xA–0xD). Existing 1-bpp/4-bpp, TILEMAP,
  TILEMAP4 and `SPRITE4_BATCH` keep their semantics.
- **Four priority layers** with per-layer global alpha and scroll offsets,
  OAM sprite table in guest RAM (256 entries × 16 bytes), a 256-entry
  command FIFO, per-sprite alpha, palette/tint, nearest-neighbour scaling,
  and rotation optionally available via fixed-point 2x2 inverse transform.
  Tilemap cell attributes (flip, palette bank, priority layer, alpha per
  cell) are unchanged. `SPRITE4_BATCH` (0x9u) remains the bullet/particle
  primitive for 4-bit sprites; the new 8-bpp/RGBA batch commands extend it.
- **Palette** in v0.5: 16 banks × 256 entries, `PAL_INDEX` 12-bit
  (0..4095), `PAL_BANK` 0..15. A 4-bpp pixel `v` (1..15) selects
  `PALETTE[bank×256 + v]`; an 8-bpp pixel `v` (1..255) selects the same
  base; entry 0 of each bank is unused/transparent.

v0.4 compatibility mode keeps the v0.4 geometry, RGB565 scanout, 256-entry
16×16 palette and 1/4-bpp formats. It is selected by the build (v0.4
binary) or by `VIDEO_MODE` bit0-only on a v0.5-capable device; new v0.5
guests set bit1 as well. The v0.5 build is the default for new work; the
shipped v0.4 games remain valid on the v0.4 machine and are not silently
redrawn at 960×540.

## 2. Memory map

| Address range | Device | Size | Notes |
|---|---|---|---|
| `0x00000000`–`0x003FFFFF` | ROM | 4 MiB | guest program image |
| `0x20000000`–`0x2007FFFF` | RAM | 512 KiB | zeroed at reset; stack grows down from top |
| `0x40000000`–`0x40000FFF` | MMIO | 4 KiB | timer / video / input / audio |
| `0x60000000`–`0x67FFFFFF` | ASSET | 128 MiB | read-only, zero-filled without an ASET section |
| everything else | — | — | reads 0, writes ignored |

The framebuffer is **device-internal** and is not mapped into the guest
address space. In v0.5 the compositor holds two 960×540 × 4-byte XRGB8888
buffers (4,147,200 B total) and the scanout is a 960×540 RGB565 buffer
(1,036,800 B); v0.4 uses two 480×270 XRGB8888 buffers (1,036,800 B) and a
480×270 RGB565 scanout (259,200 B). The guest reaches it through video
commands/registers and the OAM table in RAM.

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
device-internal back buffer (32-bit XRGB8888, 960×540 in v0.5, 480×270 in
v0.4) and swaps it with the front (scan-out) buffer on `PRESENT`. The guest
drives it through parameter registers, a command register, an OAM table in
RAM, and a command FIFO.

### 5.1 Framebuffer

- v0.5: 960 × 540 pixels. v0.4: 480 × 270 pixels. Pinned per build; the
  v0.5 build compiles with `ARCADE1_WIDTH=960`, `ARCADE1_HEIGHT=540`.
- Internal compositor buffers are 32-bit XRGB8888 (4 bytes/pixel): two
  buffers, 4,147,200 B in v0.5, 1,036,800 B in v0.4.
- v0.5 scanout is RGB565 (2 bytes/pixel): 1,036,800 B. v0.4 scanout is the
  same 480×270 RGB565 format (259,200 B). The compositor blends in 8-bit
  per channel and quantizes once at scanout; this is the v0.5 host-compatible
  choice. An XRGB8888 scanout is a separate increment that changes the host
  capture/Libretro contract and is not implied by the 8-bpp/RGBA formats.
- `PRESENT` swaps front/back and increments `STATUS`.
- Power-on: both buffers cleared to black, front buffer visible.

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
| `0x138` | `PAL_INDEX` | R/W | palette entry index; v0.5 0..4095 (12-bit), v0.4 0..255 |
| `0x13C` | `PAL_DATA` | R/W | **XRGB8888 entry** at `PAL_INDEX`; write stores and auto-increments (wraps 4095→0 in v0.5, 255→0 in v0.4); read returns entry without incrementing |
| `0x140` | `PAL_BANK` | R/W | palette bank 0..15, used by `SPRITE4`/`SPRITE8`; power-on 0 |
| `0x144` | `FLAGS` | R/W | bit0 = flip X, bit1 = flip Y, used by `SPRITE4`/`SPRITE8`; power-on 0 |
| `0x198` | `VIDEO_MODE` | R/W | bit0 = compositor mode (1 = v0.4/v0.5 compositor, 0 = legacy RGB565); bit1 = v0.5 mode (960×540, 8-bpp/RGBA, 4096-entry palette). Power-on 0. |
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
| `0x158 + N×20` | `LAYER_N_CTRL` | R/W | bit0 enable; bits 1–3 priority 0..3; bit4 BITMAP; bit5 OVERLAY; others ignored |

Layer 0 is the background floor; higher-priority layers draw on top. The
compositor scans each output line front-to-back (highest priority first): for
each pixel it fetches the topmost enabled layer with a non-transparent texel,
blends with layers below using per-layer alpha, and writes the result to the
back buffer.

In legacy and v0.5 mode, layer `BASE` points into guest RAM for tilemaps and
sprite lists. In v0.6 mode, bit4 makes `BASE` point to a 32-byte bitmap
descriptor. Bit5 marks a bitmap layer for the overlay pass. Bits4–5 are
ignored and read as 0 outside v0.6 mode.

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
of guest RAM (4 KiB for a full table). OAM sprites are 1-bpp tiles tinted
with a palette colour; the v0.5 8-bpp and RGBA sprites are issued with the
new commands/batches below and do not use OAM tiles.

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
- Each FIFO entry snapshots the command and its parameter registers
  (`X`, `Y`, `W`, `H`, `ADDR`, `COLOR`, `PAL_BANK`, `FLAGS`, `MAP_ADDR`,
  `TILE_ADDR`, `COLS`, `ROWS`, `CAM_X`, `CAM_Y`) when queued. It does **not**
  snapshot the contents of guest memory referenced by those addresses.
  Commands execute when `PRESENT` drains the FIFO, so instance tables, image
  data, tile/cell maps and bitmap descriptors must remain unchanged until that
  drain. Mutating a batch instance table after issuing a command but before
  `PRESENT` changes what the earlier queued command draws.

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
| A | `SPRITE8` | blit 8-bit indexed image at `ADDR`, `W`×`H`, at (`X`,`Y`), palette bank `PAL_BANK`, flips from `FLAGS`; pixel 0 transparent, `v` 1..255 draws `PALETTE[bank×256 + v]`; any width, no even constraint; compositor mode only |
| B | `SPRITE_RGBA` | blit 32-bit RGBA image at `ADDR` (4 bytes/pixel, memory order R,G,B,A), `W`×`H`, at (`X`,`Y`), flips from `FLAGS`; per-pixel alpha source-over onto the back buffer; optional instance/global alpha not used by this single command; compositor mode only |
| C | `SPRITE8_BATCH` | like 9 but 8-bit indexed sprites; instance 16 bytes with the same layout, `+12` alpha is a 0..255 global multiplier (0 = skip, 255 = opaque), applied with source-over; compositor mode only |
| D | `SPRITE_RGBA_BATCH` | like B but N sprites from the instance table; `+12` alpha is a 0..255 global multiplier applied to each pixel's alpha; compositor mode only |
| E | `BITMAP_LAYERS` | composite enabled non-overlay bitmap layers onto the back buffer, ascending priority then slot; v0.6 mode only |

World-space vs screen-space: `SPRITE`, `SPRITE4`, `SPRITE8`, `SPRITE_RGBA`
and the TILEMAP commands draw at (`X − CAM_X`, `Y − CAM_Y`). `CLEAR`,
`SET_PIXEL` and `FILL` are screen-space (HUD). `CAM_X`/`CAM_Y` power on at
(0,0). The 0xA–0xD commands are ignored in legacy mode.

### 5.7 Image formats

**1-bpp** (SPRITE, TILEMAP tiles): row-major, rows padded to whole bytes,
MSB = leftmost. Set bits drawn in command colour; clear bits transparent.

**4-bpp** (SPRITE4, TILEMAP4 tiles): two pixels per byte, leftmost pixel in
the HIGH nibble, row-major, width must be even. Pixel value 0 transparent;
value `v` (1..15) draws `PALETTE[bank×256 + v]` in v0.5 (or
`PALETTE[bank×16 + v]` in v0.4).

**8-bpp** (SPRITE8, SPRITE8_BATCH): one byte per pixel, row-major, any
width. Pixel value 0 transparent; value `v` (1..255) draws
`PALETTE[bank×256 + v]`. There is no even-width constraint and no
per-pixel alpha; hard edges only.

**32-bpp RGBA** (SPRITE_RGBA, SPRITE_RGBA_BATCH): four bytes per pixel in
memory order R, G, B, A, row-major, any width. Alpha 0 is transparent;
alpha 255 is opaque; intermediate values source-over blend onto the
back buffer with fixed-point arithmetic
`out = src×a/255 + dst×(255−a)/255` per channel. The batch instance's
`+12` alpha multiplies the per-pixel alpha (0 = skip, 255 = no change).
`SPRITE_RGBA` has no global alpha; use the batch form for one.

**TILEMAP cell** (32-bit little-endian word): bits `[15:0]` = tile index
(`0` = empty, skipped); bits `[16–17]` = palette bank; bit 18 = hflip; bit 19
= vflip; bits 20–21 = priority layer; bits 22–23 = alpha; bits `[31:24]`
reserved. TILEMAP/TILEMAP4 remain 1-bpp/4-bpp tile formats in v0.5; 8-bpp
and RGBA are sprite commands/batches, not tilemap cells.

**Palette**: v0.5 has a 4096-entry XRGB8888 table organised as 16 banks of
256 colours; v0.4 has 256 entries organised as 16 banks of 16. A pixel value
`v` (1..255 for 8-bpp, 1..15 for 4-bpp) selects `PALETTE[bank×256 + v]`
(v0.5) or `PALETTE[bank×16 + v]` (v0.4); value 0 is transparent. Entries
are uploaded through `PAL_INDEX`/`PAL_DATA` as full 32-bit XRGB8888 values;
`PAL_INDEX` is 12-bit in v0.5 (0..4095) and 8-bit in v0.4. Power-on v0.5:
all entries black except bank 0 entries 1..15 = the fixed 16-colour default;
v0.4: entry 0 = black, entries 1..15 = the fixed default, 16..255 = black.

Invalid sizes: zero `W` or `H` draws nothing; odd `W` for 4-bpp draws nothing;
source address outside ROM/RAM/ASSET draws nothing with no side effects.

Power-on: all parameters zeroed, `STATUS` = 0, palette at default.

### 5.8 Display conformance

The presented frame is the **front-buffer contents at the end of the frame**
(§8 "Frame boundaries"). `PRESENT` swaps buffers and increments `STATUS`. How
an implementation double-buffers or scans out is not specified, as long as the
viewer sees the front buffer at frame end.

### 5.9 Bitmap layers

A 32-byte bitmap descriptor has this little-endian layout:

| offset | field |
|---|---|
| +0 | u8 format (1 = INDEXED8, 2 = RGBA32) |
| +1 | u8 flags (bit0 = loop_y, bit1 = loop_x) |
| +2 | u16 width 1..4096 |
| +4 | u16 height 1..65535 |
| +6 | u16 palette bank (INDEXED8) |
| +8 | u32 data address |
| +12 | u32 stride (0 = width × bytes/pixel) |
| +16 | 16 reserved bytes |

The data range must be wholly within ROM, RAM or ASSET. INDEXED8 index 0 is
transparent; RGBA32 bytes are R,G,B,A and use straight-alpha source-over.
Sampling uses signed layer X/Y offsets and wraps floor-modulo when a loop flag
is set. `0xE` composites non-overlay bitmap layers in priority order. `PRESENT`
composites overlay bitmap layers over sprites before the buffer swap.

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

- **Display:** v0.5 960×540 drawable region, 60 fps, shown at 2× integer
  scale on 1920×1080 (4× to 3840×2160). v0.4 480×270, shown at 4× to
  1920×1080. Pinned per build — see `ARCADE1_WIDTH`/`ARCADE1_HEIGHT`.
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
| 8 | 4 | payload_size (LE u32, 1..4 MiB) |
| 12 | 4 | payload_crc32 (LE u32, IEEE CRC-32) |
| 16 | N | payload (flat RV32IM ROM image) |

CRC-32 covers payload only; IEEE poly `0xEDB88320`. Raw flat `.bin` remains
accepted for backward compatibility.

### 9.1 `.arc1` v2

The v2 container is a table of named sections followed by contiguous section
data:

| offset | size | field |
|---|---|---|
| 0 | 4 | magic `"ARC1"` |
| 4 | 1 | version = 2 |
| 5 | 1 | reserved = 0 |
| 6 | 2 | section_count (LE u16, 1..8) |
| 8 | 4 | table_crc32 (IEEE CRC-32 over section table bytes) |
| 12 | 4 | reserved = 0 |
| 16 | 20 × n | section table |
| ... | ... | section data in table order |

Each section table entry is 20 bytes:

| offset | field |
|---|---|
| +0 | fourcc (four ASCII bytes) |
| +4 | u32 flags (bit0 = zlib compressed) |
| +8 | u32 stored_size |
| +12 | u32 raw_size |
| +16 | u32 raw_crc32 over decompressed bytes |

`ROM ` is required exactly once and contains 1..4 MiB loaded at
`0x00000000`. `ASET` is optional at most once and contains up to 128 MiB
loaded at `0x60000000`. Unknown fourcc values are ignored. Invalid sizes,
duplicates, CRCs or decompression reject the whole image. Raw `.bin` images
and v1 containers remain accepted.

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
8b. **Included features (v0.5):** everything in v0.4, plus 960×540 geometry,
     16×256 palette/12-bit `PAL_INDEX`, 8-bpp indexed sprites (commands 0xA
     and 0xC), and 32-bpp RGBA sprites with per-pixel alpha (commands 0xB
     and 0xD, source-over). 4-bpp sprites select `bank×256 + v` in v0.5.
9. **Excluded features stay excluded** for v0.4: interrupts, entropy/RNG,
   floating point, programmable shaders, geometry pipeline, render-to-texture,
   mipmaps, anisotropic filtering, post-processing, 3D, z-buffer, stencil,
   filesystem/dynamic allocation/threading.

Any change to rules 2–6 is a breaking change to the v0.4/v0.5 contract and
requires a version bump and documented migration. The v0.5 contract adds:
960×540 geometry; 8-bpp and 32-bpp RGBA sprite commands; a 4096-entry
palette with a 12-bit `PAL_INDEX`; and the 0xA–0xD command codes. The v0.4
contract remains available as a separate build/mode. The shipped games plus
the Scroll demo run against committed golden images and are the regression
suite that must continue to pass on v0.4; a v0.5 game has its own goldens.
A change to those golden files is a behaviour change and must be justified
in the commit message with the spec section it moves.

## 11. Migration

### v0.1 → v0.4 (historical)

v0.1 games built as `.arc1` still load and run under v0.4 in **legacy mode**:

- Front buffer interpreted as RGB565 (compositor reads byte pairs as 16-bit
  pixels), single-buffered, layer 0 opaque alpha=255
- OAM empty; sprite commands via legacy synchronous MMIO still work
- `VIDEO_MODE` compatibility bit selects legacy vs. compositor mode at reset

Legacy mode must not constrain the new graphics model; if it complicates the
compositor it is dropped and old games must be rebuilt for v0.4.

### v0.4 → v0.5

v0.5 is a new machine build/mode, not a patch. To move a game:

1. **Build for v0.5**: `ARCADE1_WIDTH=960`, `ARCADE1_HEIGHT=540`,
   `VIDEO_MODE = 0x3` (compositor + v0.5), and the new SDK entry points.
2. **Scale the world**: all logical coordinates, sizes, HUD text positions,
   camera bounds and collision boxes multiply by 2 (or are re-authored).
   The `.arc1` image is rebuilt; old 480×270 images clip at 480×270 on a
   v0.5 build and are not auto-scaled.
3. **Re-palette**: upload 256-entry banks (or keep 16-entry 4-bpp banks at
   `bank×256 + 0..15`). `PAL_INDEX` is now 12-bit.
4. **Re-pack art**: 8-bpp indexed sprites (any width, 0 transparent,
   1..255) and/or 32-bpp RGBA sprites (R,G,B,A bytes, per-pixel alpha).
   `SPRITE4_BATCH` remains for 4-bit art. The asset packer must emit the new
   formats; 48 px/15 colours is no longer a machine limit.
5. **Goldens**: regenerate per-frame hashes and captures for the new
   resolution/formats; keep the v0.4 goldens for the v0.4 build.
6. **Host path**: v0.5 scanout is RGB565 for v0.5.0, so existing capture,
   `--live` and Libretro paths work with the larger buffer. An XRGB8888
   scanout would change those paths and is a separate increment.

Old v0.4 games run on the v0.4 machine unchanged. A v0.5 build does not
transparently upscale a 480×270 guest; migration is explicit.
