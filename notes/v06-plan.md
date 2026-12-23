# M31 v0.6 implementation plan

## Where the pieces live

- `src/arcade1/memory.h/.c`: ROM, RAM, MMIO address resolution and little-endian
  bus loads/stores. ASSET will be an attached host allocation at
  `0x60000000`, read-only through the bus.
- `src/arcade1/rom.h/.c`: v1 flat `.arc1` parsing. v2 parsing and host-side
  zlib decompression will be added here; v1 and raw images remain accepted.
- `src/libretro/libretro.c`: Libretro content loading. It will parse v2
  through `rom.c`, load ROM and ASET into the bus.
- `archive/tools/arcade1.c`: headless CLI loading and v1/v2 image handling.
- `archive/tools/packarc1.c`: v1/v2 host packer entry point.
- `src/arcade1/video.h/.c`: palette, layer registers, image fetches, sprite,
  tilemap, batch commands and PRESENT/frame logic. Sprite/tile/map fetches
  will accept ASSET as a source. Immediate commands already execute directly
  in compositor mode in FIFO drain order; v0.6 bitmap M3b will preserve this
  existing ordering and add two explicit bitmap passes.

## Amendment comparison

- ASSET and v2 are additive and do not alter v1 layouts or payload semantics.
- The v1 payload size remains limited to `ARCADE1_ROM_SIZE`; v2 `ROM ` uses
  the same ROM limit.
- The C VM currently has no ASSET region or v2 sections.
- Immediate command ordering in `video.c` is unchanged by this plan: FIFO
  entries execute in FIFO order, while bitmap layers are later cards M3b.
