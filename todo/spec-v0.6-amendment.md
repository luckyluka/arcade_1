# SPEC v0.6 amendment: asset window and bitmap scroll layers

Applies on top of SPEC v0.5 (architecture revision M30). Additive: v0.5 ROMs and goldens run unchanged.
The C VM and `arcade1 info` stay authoritative; if the VM source disagrees with this text on a point marked
[verify], stop and report it before implementing.

## 0. Patch list for SPEC.md

Apply these edits to the existing sections, then add the new sections below.

| Where in SPEC.md | Change |
|---|---|
| Title, intro | "v0.6 (architecture revision M31)". Add the paragraph in 0.1. |
| §1 Overview | Add one bullet: "v0.6 adds a read-only ASSET window, bitmap scroll layers and `.arc1` v2." |
| §2 Memory map | Add the ASSET row (section 1 below). "everything else reads 0, writes ignored" stays. |
| §5.3 Layer control | Add `LAYER_N_CTRL` bits 4 and 5 and the bitmap meaning of `BASE` (section 2.1). |
| §5.5 Command FIFO | `PRESENT` text: "also composites OVERLAY bitmap layers before the swap". |
| §5.6 Commands | Add row `E  BITMAP_LAYERS` (section 2.4). |
| §5.7 Invalid sizes | "source address outside ROM/RAM draws nothing" becomes "outside ROM/RAM/ASSET". |
| New §5.9 | Bitmap layers (sections 2.2 to 2.5). |
| §9 | Add §9.1 `.arc1` v2 (section 3). Note: the v1 table says `payload_size` 1..4096 while the ROM window is 4 MiB; confirm against the loader [verify]. v2 allows 1..4 MiB. |
| §10 rule 3 | "The memory map is fixed (§2), as extended by v0.6 (ASSET)." |
| §10 rule 8b | Add rule 8c: "v0.6 adds ASSET, bitmap layers (INDEXED8, RGBA32), command 0xE, `.arc1` v2." |
| §11 | Add "v0.5 to v0.6: no migration needed; v0.5 ROMs run unchanged. v0.6 features need `VIDEO_MODE` bit1 = 1." |

### 0.1 Intro paragraph
**v0.6 changes.** The machine gains a read-only ASSET memory window loaded from the new `.arc1` v2 `ASET`
section, bitmap scroll layers (large indexed or RGBA bitmaps with integer scroll, wrap and alpha in the existing
four layer slots), and command 0xE `BITMAP_LAYERS`. No existing register, command or format changes meaning.

## 1. Memory map (§2)

| Address range | Device | Size | Notes |
|---|---|---|---|
| `0x60000000` .. `0x60000000 + ARCADE1_ASSET_SIZE - 1` | ASSET | build constant, default 128 MiB (`0x08000000`) | read-only, zero-filled if no ASET section |

- Writes are ignored; reads outside the window return 0 (no faulting).
- The guest may read ASSET with normal loads. The video device reads it for image sources and bitmap layers.
- Image-source addresses (`ADDR`, `TILE_ADDR`, `MAP_ADDR`, batch instance `addr`) may point into ASSET.
- `arcade1 info` prints `ASSET_BASE` and `ASSET_SIZE`.

## 2. Bitmap layers (§5.3, §5.6, new §5.9)

### 2.1 `LAYER_N_CTRL` and `LAYER_N_BASE` (§5.3)

| bits | meaning |
|---|---|
| 0 | enable (unchanged) |
| 1-3 | priority 0..3 (unchanged; orders bitmap layers within a pass) |
| 4 | BITMAP: `LAYER_N_BASE` is the address of a bitmap descriptor |
| 5 | OVERLAY: composited at `PRESENT` instead of at `BITMAP_LAYERS` |
| 6-31 | ignored, read as 0 (as in v0.5) |

Bits 4 and 5 are read/write only when `VIDEO_MODE` bit1 = 1; otherwise they are ignored and read as 0.
`LAYER_N_XOFF`, `LAYER_N_YOFF`, `LAYER_N_ALPHA` keep their v0.5 registers; their bitmap meaning is in 2.3.

Bitmap layers do not take part in the per-pixel topmost-layer fetch used for tilemap and sprite layers.
They are composited in the two explicit passes of 2.4. [verify] the v0.5 text does not say how immediate
commands (`SPRITE8`, `SPRITE_RGBA_BATCH`, ...) order against the four layers; this amendment does not change that order.

### 2.2 Bitmap descriptor (§5.9.2, 32 bytes, little-endian; in ROM, RAM or ASSET)

| offset | type | field |
|---|---|---|
| +0 | u8 | format: 1 = INDEXED8, 2 = RGBA32; anything else draws nothing |
| +1 | u8 | flags: bit0 = loop_y, bit1 = loop_x |
| +2 | u16 | width in pixels, 1..4096 |
| +4 | u16 | height in pixels, 1..65535 |
| +6 | u16 | palette bank 0..15 (INDEXED8 only; ignored for RGBA32) |
| +8 | u32 | `data_addr`: first pixel, row-major |
| +12 | u32 | `stride` in bytes; 0 means width x bytes per pixel |
| +16 | 16 B | reserved, should be 0, ignored |

The range `[data_addr, data_addr + stride * height)` must lie wholly inside ROM, RAM or ASSET
(compute with 64-bit arithmetic so it cannot overflow); otherwise the layer draws nothing, with no side effects.
Zero width or height also draws nothing.

### 2.3 Sampling (§5.9.3)

For screen pixel (sx, sy) the layer pixel is (lx, ly) = (sx + XOFF, sy + YOFF), with XOFF/YOFF the signed integer pixel
registers. Equivalent: layer pixel (x, y) appears at screen (x - XOFF, y - YOFF), consistent with the camera rule of §5.6.

- loop flag set on an axis: the coordinate wraps with floor modulo (correct for negative values).
- loop flag clear on an axis: outside [0, size) the pixel is transparent.
- INDEXED8: value 0 is transparent; v = 1..255 draws `PALETTE[bank*256 + v]`, opaque.
- RGBA32: bytes R, G, B, A in memory order, **straight (non-premultiplied)** alpha; A = 0 transparent.
- Effective alpha = `pixel_alpha * LAYER_N_ALPHA / 255` (integer, rounded down); INDEXED8 opaque pixels use alpha 255.
  `LAYER_N_ALPHA` = 0 skips the layer. Blend with the same integer source-over formula as RGBA sprites (§5.7).
- `CAM_X` / `CAM_Y` are ignored (screen-space).
- A layer narrower than the screen is positioned with `XOFF`: a 320 px layer centred on 960 uses `XOFF = -320`.
- Scrolling is whole pixels. Sub-pixel speeds are the guest's job: accumulate in fixed point (`fx_mul` etc.) and write the integer part.

### 2.4 Passes and command 0xE (§5.6)

| Value | Command | Behaviour |
|---|---|---|
| E | `BITMAP_LAYERS` | composite every enabled BITMAP layer with OVERLAY = 0 onto the back buffer, ascending priority, ties by lower slot first. Valid as a register command and as a FIFO word. Ignored in legacy mode or when `VIDEO_MODE` bit1 = 0. |

- Guests issue `BITMAP_LAYERS` right after `CLEAR` and before sprites.
- `PRESENT`: before swapping buffers and incrementing `STATUS`, composite every enabled BITMAP layer with OVERLAY = 1 over the back buffer, same ordering.
- Everything else in the v0.5 command order is unchanged.

### 2.5 Cost note (informative)
Pixel-bound. Four full-screen RGBA layers at 960x540 and 60 fps is about 124 million pixel blends per second.
Fine for the PC/libretro VM; budget it before an FPGA target.

## 3. `.arc1` v2 container (§9.1)

v1 images and raw `.bin` stay accepted. v2 layout:

| offset | size | field |
|---|---|---|
| 0 | 4 | magic `"ARC1"` |
| 4 | 1 | version = 2 |
| 5 | 1 | reserved = 0 |
| 6 | 2 | `section_count` 1..8 (LE u16) |
| 8 | 4 | `table_crc32` (IEEE CRC-32 over the section table bytes) |
| 12 | 4 | reserved = 0 |
| 16 | 20 x n | section table |
| ... | ... | section data, contiguous, in table order |

Section table entry (20 bytes, little-endian):

| offset | field |
|---|---|
| +0 | fourcc (4 ASCII bytes) |
| +4 | u32 flags (bit0 = zlib compressed) |
| +8 | u32 `stored_size` |
| +12 | u32 `raw_size` |
| +16 | u32 `raw_crc32` (IEEE, over the decompressed bytes) |

- `"ROM "`: required, exactly once, `raw_size` 1..4 MiB, loaded at `0x00000000`.
- `"ASET"`: optional, at most once, `raw_size` <= `ARCADE1_ASSET_SIZE`, loaded at `ASSET_BASE`.
- Unknown fourcc: ignored. Any CRC, size or duplicate-section failure rejects the whole image (a loader error, not a guest-visible fault).
- Decompression is host-side and must be deterministic (same bytes out on every host).
- The determinism hash of a run covers ROM and ASET.

## 4. Budget (informative)

| asset | INDEXED8 | RGBA32 |
|---|---|---|
| ground 320 x 8000 | 2.56 MB | 10.24 MB |
| ground 960 x 8000 | 7.68 MB | 30.72 MB |
| loop 960 x 540 | 1.04 MB | 2.07 MB |

Example: one stage = ground 320x8000 INDEXED8 + two 960x540 RGBA loops = 6.7 MB; five stages about 33.5 MB, inside 128 MiB.
Large RGBA sprites can also live in ASSET, which removes the 4 MiB ROM ceiling for art.

## 5. Compatibility and conformance

- Pure addition. v0.4 and v0.5 behaviour, register map and goldens do not change; a change to those goldens is a bug.
- A v0.6 ROM has its own goldens. Required golden cases are listed in card M3b of `bggen-milestones.md`.
- Contract version bumps to v0.6 (new memory region and command code, §10 rule 3).

## 6. Open items

- Per-layer integer zoom (descent effect) and per-scanline X offset.
- `DRAW_LAYER` register so immediate sprite commands can sit between bitmap layers (today: bitmap layers are either under everything drawn after `BITMAP_LAYERS`, or over everything at `PRESENT`).
- Palette upload from the ASET section at stage load.
- Compressed texture format for large RGBA layers.
