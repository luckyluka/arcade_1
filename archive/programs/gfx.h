/* ARCADE-1 guest graphics API (milestone 14, extended for v0.4 compositor).
 *
 * This is a tiny convenience layer for RV32 guest programs. It is NOT part
 * of the machine's public C API — the actual machine API is in
 * src/arcade1/machine.h. This header only wraps the video device's MMIO
 * registers (docs.md M13, extended at M19 and M27).
 *
 * Coordinates are top-left based. Colors are RGB565 (5-6-5).
 * The API is synchronous: every call returns after the device has drawn.
 */
#ifndef ARCADE_GFX_H
#define ARCADE_GFX_H

#include "arcade1_map.h"   /* the shared guest memory map (MMIO base, etc.) */
#include <stdint.h>

/* Video device registers (window base + offsets). */
#define GFX_MMIO_BASE ARCADE1_MMIO_BASE

#define GFX_REG_X     (*(volatile unsigned int *)(GFX_MMIO_BASE + 0x100))
#define GFX_REG_Y     (*(volatile unsigned int *)(GFX_MMIO_BASE + 0x104))
#define GFX_REG_COLOR (*(volatile unsigned int *)(GFX_MMIO_BASE + 0x108))
#define GFX_REG_CMD   (*(volatile unsigned int *)(GFX_MMIO_BASE + 0x10C))
#define GFX_REG_STATUS (*(volatile unsigned int *)(GFX_MMIO_BASE + 0x110))
#define GFX_REG_ADDR  (*(volatile unsigned int *)(GFX_MMIO_BASE + 0x114))
#define GFX_REG_W     (*(volatile unsigned int *)(GFX_MMIO_BASE + 0x118))
#define GFX_REG_H     (*(volatile unsigned int *)(GFX_MMIO_BASE + 0x11C))
/* M20 tilemap registers (docs.md "Tilemap decisions, pinned at M20"). */
#define GFX_REG_MAP_ADDR  (*(volatile unsigned int *)(GFX_MMIO_BASE + 0x120))
#define GFX_REG_TILE_ADDR (*(volatile unsigned int *)(GFX_MMIO_BASE + 0x124))
#define GFX_REG_COLS      (*(volatile unsigned int *)(GFX_MMIO_BASE + 0x128))
#define GFX_REG_ROWS      (*(volatile unsigned int *)(GFX_MMIO_BASE + 0x12C))
/* M21 camera registers (docs.md "Scrolling decisions, pinned at M21"). */
#define GFX_REG_CAM_X     (*(volatile unsigned int *)(GFX_MMIO_BASE + 0x130))
#define GFX_REG_CAM_Y     (*(volatile unsigned int *)(GFX_MMIO_BASE + 0x134))
/* M27 palette + 4-bit registers (docs.md "Color decisions, pinned at M27"). */
#define GFX_REG_PAL_INDEX (*(volatile unsigned int *)(GFX_MMIO_BASE + 0x138))
#define GFX_REG_PAL_DATA  (*(volatile unsigned int *)(GFX_MMIO_BASE + 0x13C))
#define GFX_REG_PAL_BANK  (*(volatile unsigned int *)(GFX_MMIO_BASE + 0x140))
#define GFX_REG_FLAGS     (*(volatile unsigned int *)(GFX_MMIO_BASE + 0x144))
/* v0.4: video mode / compatibility */
#define GFX_REG_VIDEO_MODE (*(volatile unsigned int *)(GFX_MMIO_BASE + 0x198))
/* v0.4: layer control registers (4 layers x 16 bytes, base 0x148) */
#define GFX_REG_LAYER_BASE(n)  (*(volatile unsigned int *)(GFX_MMIO_BASE + 0x148 + (n) * 20))
#define GFX_REG_LAYER_XOFF(n)  (*(volatile unsigned int *)(GFX_MMIO_BASE + 0x14C + (n) * 20))
#define GFX_REG_LAYER_YOFF(n)  (*(volatile unsigned int *)(GFX_MMIO_BASE + 0x150 + (n) * 20))
#define GFX_REG_LAYER_ALPHA(n) (*(volatile unsigned int *)(GFX_MMIO_BASE + 0x154 + (n) * 20))
#define GFX_REG_LAYER_CTRL(n)  (*(volatile unsigned int *)(GFX_MMIO_BASE + 0x158 + (n) * 20))
/* v0.4: OAM sprite table */
#define GFX_REG_OAM_ADDR  (*(volatile unsigned int *)(GFX_MMIO_BASE + 0x1A0))
#define GFX_REG_OAM_COUNT (*(volatile unsigned int *)(GFX_MMIO_BASE + 0x1A4))
/* v0.4: command FIFO */
#define GFX_REG_VIDEO_FIFO  (*(volatile unsigned int *)(GFX_MMIO_BASE + 0x1A8))
#define GFX_REG_VIDEO_STAT  (*(volatile unsigned int *)(GFX_MMIO_BASE + 0x1AC))
/* 0x110 (STATUS, PRESENT count) exists but the API never needs to read it. */

/* VIDEO_CMD values (docs.md register table). */
#define GFX_CMD_CLEAR     0x1u
#define GFX_CMD_SET_PIXEL 0x2u
#define GFX_CMD_PRESENT   0x3u
#define GFX_CMD_FILL      0x4u
#define GFX_CMD_SPRITE    0x5u
#define GFX_CMD_TILEMAP   0x6u
#define GFX_CMD_SPRITE4   0x7u
#define GFX_CMD_TILEMAP4  0x8u
#define GFX_CMD_SPRITE4_BATCH 0x9u  /* blit N 4-bit sprites from a RAM table */
/* v0.5 (M30): 8-bit indexed and 32-bit RGBA sprites and batches. */
#define GFX_CMD_SPRITE8           0xAu  /* blit 8-bit indexed image at ADDR */
#define GFX_CMD_SPRITE_RGBA       0xBu  /* blit 32-bpp RGBA image at ADDR    */
#define GFX_CMD_SPRITE8_BATCH     0xCu  /* blit N 8-bit indexed sprites     */
#define GFX_CMD_SPRITE_RGBA_BATCH 0xDu  /* blit N RGBA sprites              */
#define GFX_CMD_BITMAP_LAYERS     0xEu  /* composite v0.6 non-overlay bitmap layers */

/* VIDEO_MODE bit0: 1 = v0.4 compositor mode, 0 = legacy RGB565 mode.
 * v0.5 adds bit1: 960x540, 4096-entry palette, 8-bpp/RGBA commands. */
#define GFX_MODE_COMPOSITOR 0x1u
#define GFX_MODE_V05        0x2u

/* VIDEO_STATUS bit flags (read-only). */
#define GFX_STAT_FIFO_FULL   0x1u
#define GFX_STAT_FIFO_EMPTY  0x2u
#define GFX_STAT_COMPOSITING 0x4u

/* --- Compiler barrier (M29: the device reads RAM) --------------------------
 * The video device reads guest memory through the INTEGER addresses in its
 * registers (image at ADDR, cells at MAP_ADDR, tiles at TILE_ADDR, OAM at
 * OAM_ADDR). That access is invisible to the compiler, so without help GCC is
 * free to sink or delete the stores that fill those tables — and the device
 * then reads stale/zero bytes and silently draws nothing.
 *
 * THE RULE: SDK helpers are barriers. Every command goes out through
 * gfx_cmd() below, which brackets the CMD write with GFX_BARRIER(). When you
 * poke GFX_REG_CMD yourself, add the barrier yourself too. */
#define GFX_BARRIER() __asm__ volatile ("" ::: "memory")

static inline __attribute__((always_inline)) void gfx_cmd(unsigned int cmd)
{
    GFX_BARRIER();
    GFX_REG_CMD = cmd;
    GFX_BARRIER();
}

/* Fill the whole screen with color (RGB565). */
static inline void gfx_clear(unsigned int color)
{
    GFX_REG_COLOR = color;
    gfx_cmd(GFX_CMD_CLEAR);
}

/* Fill a solid rectangle of `color` with its top-left corner at (x, y).
 * w/h <= 0 draws nothing. Parts outside the screen are clipped by the device. */
static inline void gfx_rect(int x, int y, int w, int h, unsigned int color)
{
    if (w <= 0 || h <= 0)
        return;
    GFX_REG_COLOR = color;
    GFX_REG_X     = (unsigned int)x;
    GFX_REG_Y     = (unsigned int)y;
    GFX_REG_W     = (unsigned int)w;
    GFX_REG_H     = (unsigned int)h;
    gfx_cmd(GFX_CMD_FILL);
}

/* Draw a 1-bits-per-pixel image at (x, y). Set bits drawn in `color`,
 * clear bits transparent. World-space (camera-subtracted) like all sprite
 * commands; clipped to the screen. */
static inline void gfx_sprite(int x, int y, const void *img,
                              int w, int h, unsigned int color)
{
    if (w <= 0 || h <= 0)
        return;
    GFX_REG_COLOR = color;
    GFX_REG_X     = (unsigned int)x;
    GFX_REG_Y     = (unsigned int)y;
    GFX_REG_ADDR  = (unsigned int)img;
    GFX_REG_W     = (unsigned int)w;
    GFX_REG_H     = (unsigned int)h;
    gfx_cmd(GFX_CMD_SPRITE);
}

/* Draw a cols x rows tilemap of 32-bit cells at top-left (x, y).
 * Cell low 16 bits = tile index (0 = empty); high bits = tint/attribs.
 * World-space; windowed to on-screen cells only. */
static inline void gfx_tilemap(int x, int y, const void *cells,
                               const void *tiles, int cols, int rows,
                               int tile_w, int tile_h)
{
    if (cols <= 0 || rows <= 0 || tile_w <= 0 || tile_h <= 0)
        return;
    GFX_REG_X         = (unsigned int)x;
    GFX_REG_Y         = (unsigned int)y;
    GFX_REG_MAP_ADDR  = (unsigned int)cells;
    GFX_REG_TILE_ADDR = (unsigned int)tiles;
    GFX_REG_COLS      = (unsigned int)cols;
    GFX_REG_ROWS      = (unsigned int)rows;
    GFX_REG_W         = (unsigned int)tile_w;
    GFX_REG_H         = (unsigned int)tile_h;
    gfx_cmd(GFX_CMD_TILEMAP);
}

/* Set the camera to world pixel (cam_x, cam_y). Sprites and tilemaps are
 * world-space (drawn at x - cam_x, y - cam_y). Primitives are screen-space. */
static inline void gfx_camera(int cam_x, int cam_y)
{
    GFX_REG_CAM_X = (unsigned int)cam_x;
    GFX_REG_CAM_Y = (unsigned int)cam_y;
}

/* --- v0.4 layer control -------------------------------------------------- */

/* Configure layer `n` (0..3): base address of its cell array / sprite list,
 * scroll offset, global alpha 0..255, and control (bit0 enable, bits1-3
 * priority). Power-on: layer 0 enabled, alpha 255, priority 0; others off. */
static inline void gfx_layer_config(int n, unsigned int base, int xoff,
                                    int yoff, unsigned int alpha,
                                    unsigned int ctrl)
{
    GFX_REG_LAYER_BASE(n)  = base;
    GFX_REG_LAYER_XOFF(n)  = (unsigned int)xoff;
    GFX_REG_LAYER_YOFF(n)  = (unsigned int)yoff;
    GFX_REG_LAYER_ALPHA(n) = alpha & 0xFFu;
    GFX_REG_LAYER_CTRL(n)  = ctrl;
}

/* Enable/disable layer `n`. */
static inline void gfx_layer_enable(int n, int enable)
{
    GFX_REG_LAYER_CTRL(n) = enable ? 1u : 0u;
}

/* --- v0.4 OAM sprite table ----------------------------------------------- */

/* Set the OAM table address and entry count (0..255). */
static inline void gfx_oam_config(const void *oam_addr, int count)
{
    GFX_REG_OAM_ADDR  = (unsigned int)oam_addr;
    GFX_REG_OAM_COUNT = (unsigned int)(count & 0xFFu);
}

/* Sprite entry flags bit positions (stored in OAM entry +8). */
#define OAM_FLAG_HFLIP  0x1u   /* bit0: flip X */
#define OAM_FLAG_VFLIP  0x2u   /* bit1: flip Y */
#define OAM_FLAG_LAYER_SHIFT 2 /* bits 2-3: priority layer 0..3 */
#define OAM_FLAG_ALPHA_SHIFT 4 /* bits 4-7: per-sprite alpha 0..15 */

/* Build a sprite entry's flags field. */
static inline unsigned oam_flags(int hflip, int vflip, int layer, int alpha)
{
    return ((hflip ? 1u : 0u) |
            (vflip ? 2u : 0u) |
            ((unsigned int)(layer & 3) << OAM_FLAG_LAYER_SHIFT) |
            ((unsigned int)(alpha & 0xF) << OAM_FLAG_ALPHA_SHIFT));
}

/* --- v0.4 palette -------------------------------------------------------- */

/* Upload `n` XRGB8888 entries to the palette starting at entry `start`.
 * v0.4: start 0..255 (16 banks of 16). v0.5: start 0..4095 (16 banks of
 * 256); the device's PAL_INDEX is 12-bit. */
static inline void gfx_pal_upload(unsigned int start,
                                  const unsigned int *data, int n)
{
    GFX_REG_PAL_INDEX = start;
    for (int i = 0; i < n; i++)
        GFX_REG_PAL_DATA = data[i];
}

/* Set the palette bank (0..15) that gfx_sprite4()/gfx_sprite8() draw from.
 * In v0.5 a 4-bpp pixel v (1..15) uses PALETTE[bank*256 + v] and an 8-bpp
 * pixel v (1..255) uses the same base; entry 0 of the bank is unused. */
static inline void gfx_pal_bank(unsigned int bank)
{
    GFX_REG_PAL_BANK = bank & 0xFu;
}

/* Set the sprite flip flags: bit0 = flip X, bit1 = flip Y. */
static inline void gfx_flip(unsigned int flags)
{
    GFX_REG_FLAGS = flags & 0x3u;
}

/* Draw a 4-bit image at top-left (x, y). Odd width draws nothing.
 * Pixel value 0 is transparent; v draws PALETTE[bank*16 + v]. */
static inline void gfx_sprite4(int x, int y, const void *img, int w, int h,
                               unsigned int bank, unsigned int flags)
{
    if (w <= 0 || h <= 0)
        return;
    GFX_REG_X        = (unsigned int)x;
    GFX_REG_Y        = (unsigned int)y;
    GFX_REG_ADDR     = (unsigned int)img;
    GFX_REG_W        = (unsigned int)w;
    GFX_REG_H        = (unsigned int)h;
    GFX_REG_PAL_BANK = bank & 0xFu;
    GFX_REG_FLAGS    = flags & 0x3u;
    gfx_cmd(GFX_CMD_SPRITE4);
}

/* Draw N 4-bit sprites from an instance table in guest RAM with one
 * command. Each instance is 16 bytes (see SPRITE4_BATCH in video.h):
 *   +0  int16_t x, +2  int16_t y, +4  uint32_t addr (sprite pixel data),
 *   +8  uint8_t  w, +9  uint8_t  h, +10 uint8_t  bank (0 = use default),
 *   +11 uint8_t  flags, +12 uint8_t  alpha (0 = skip), +13..15 reserved.
 *
 * `count` = number of instances. `stride` = bytes between instances (0 = 16).
 * This is the bullet/particle primitive: one FIFO entry draws the whole
 * batch instead of one per sprite. */
static inline void gfx_sprite4_batch(const void *table, int count, int stride)
{
    if (count <= 0)
        return;
    GFX_REG_ADDR     = (unsigned int)table;
    GFX_REG_X        = (unsigned int)count;
    GFX_REG_Y        = (unsigned int)(stride > 0 ? stride : 0);
    gfx_cmd(GFX_CMD_SPRITE4_BATCH);
}

/* --- v0.5 8-bit indexed and RGBA sprites (M30) --------------------------- *
 *
 * SPRITE8: one byte per pixel, row-major, any width. Pixel 0 is transparent;
 * v 1..255 draws PALETTE[bank*256 + v]. No even-width constraint, no
 * per-pixel alpha (hard edges). SPRITE_RGBA: four bytes per pixel in memory
 * order R,G,B,A, row-major, any width; per-pixel alpha source-over blends
 * onto the back buffer. Both are compositor-mode only (VIDEO_MODE bit0|1).
 *
 * The batch forms use the same 16-byte instance layout as
 * SPRITE4_BATCH: +0 int16 x, +2 int16 y, +4 uint32 addr, +8 uint8 w,
 * +9 uint8 h, +10 uint8 bank (0 = use PAL_BANK; ignored for RGBA),
 * +11 uint8 flags (bit0 hflip, bit1 vflip), +12 uint8 alpha (0 = skip,
 * 255 = opaque/no change), +13..15 reserved. `stride` 0 = 16. */
static inline void gfx_sprite8(int x, int y, const void *img, int w, int h,
                               unsigned int bank, unsigned int flags)
{
    if (w <= 0 || h <= 0)
        return;
    GFX_REG_X        = (unsigned int)x;
    GFX_REG_Y        = (unsigned int)y;
    GFX_REG_ADDR     = (unsigned int)img;
    GFX_REG_W        = (unsigned int)w;
    GFX_REG_H        = (unsigned int)h;
    GFX_REG_PAL_BANK = bank & 0xFu;
    GFX_REG_FLAGS    = flags & 0x3u;
    gfx_cmd(GFX_CMD_SPRITE8);
}

static inline void gfx_sprite_rgba(int x, int y, const void *img, int w,
                                  int h, unsigned int flags)
{
    if (w <= 0 || h <= 0)
        return;
    GFX_REG_X     = (unsigned int)x;
    GFX_REG_Y     = (unsigned int)y;
    GFX_REG_ADDR  = (unsigned int)img;
    GFX_REG_W     = (unsigned int)w;
    GFX_REG_H     = (unsigned int)h;
    GFX_REG_FLAGS = flags & 0x3u;
    gfx_cmd(GFX_CMD_SPRITE_RGBA);
}

static inline void gfx_sprite8_batch(const void *table, int count, int stride)
{
    if (count <= 0)
        return;
    GFX_REG_ADDR = (unsigned int)table;
    GFX_REG_X    = (unsigned int)count;
    GFX_REG_Y    = (unsigned int)(stride > 0 ? stride : 0);
    gfx_cmd(GFX_CMD_SPRITE8_BATCH);
}

static inline void gfx_sprite_rgba_batch(const void *table, int count,
                                        int stride)
{
    if (count <= 0)
        return;
    GFX_REG_ADDR = (unsigned int)table;
    GFX_REG_X    = (unsigned int)count;
    GFX_REG_Y    = (unsigned int)(stride > 0 ? stride : 0);
    gfx_cmd(GFX_CMD_SPRITE_RGBA_BATCH);
}

/* Composite v0.6 non-overlay bitmap layers onto the back buffer. */
static inline void gfx_bitmap_layers(void)
{
    gfx_cmd(GFX_CMD_BITMAP_LAYERS);
}

/* Draw a cols x rows tilemap of 4-bit tiles. Each cell supplies its own
 * palette bank and flips; PAL_BANK/FLAGS are ignored. */
static inline void gfx_tilemap4(int x, int y, const void *cells,
                                const void *tiles, int cols, int rows,
                                int tile_w, int tile_h)
{
    if (cols <= 0 || rows <= 0 || tile_w <= 0 || tile_h <= 0)
        return;
    GFX_REG_X         = (unsigned int)x;
    GFX_REG_Y         = (unsigned int)y;
    GFX_REG_MAP_ADDR  = (unsigned int)cells;
    GFX_REG_TILE_ADDR = (unsigned int)tiles;
    GFX_REG_COLS      = (unsigned int)cols;
    GFX_REG_ROWS      = (unsigned int)rows;
    GFX_REG_W         = (unsigned int)tile_w;
    GFX_REG_H         = (unsigned int)tile_h;
    gfx_cmd(GFX_CMD_TILEMAP4);
}

/* Mark a frame as presented (counted by the device's STATUS register). */
static inline void gfx_present(void)
{
    gfx_cmd(GFX_CMD_PRESENT);
}

/* --- Fixed-point trigonometry (Q8.8) -------------------------------------- *
 *
 * Binary angles: 0..255 = 0..2*pi (one full turn fits in a byte). Results
 * are Q8.8 fixed-point (int16_t, range -256..255), so bullet math stays in
 * integer arithmetic — no float, no host-dependent rounding, deterministic.
 * fx_mul(a, b) multiplies two Q8.8 values and returns Q8.8. */
static const int16_t fx_sin_tab[256] = {
    0, 6, 13, 19, 25, 31, 38, 44, 50, 56, 62, 68, 74, 80, 86, 92,
    98, 104, 109, 115, 121, 126, 132, 137, 142, 147, 152, 157, 162, 167, 172, 177,
    181, 185, 190, 194, 198, 202, 206, 209, 213, 216, 220, 223, 226, 229, 231, 234,
    237, 239, 241, 243, 245, 247, 248, 250, 251, 252, 253, 254, 255, 255, 256, 256,
    256, 256, 256, 255, 255, 254, 253, 252, 251, 250, 248, 247, 245, 243, 241, 239,
    237, 234, 231, 229, 226, 223, 220, 216, 213, 209, 206, 202, 198, 194, 190, 185,
    181, 177, 172, 167, 162, 157, 152, 147, 142, 137, 132, 126, 121, 115, 109, 104,
    98, 92, 86, 80, 74, 68, 62, 56, 50, 44, 38, 31, 25, 19, 13, 6,
    0, -6, -13, -19, -25, -31, -38, -44, -50, -56, -62, -68, -74, -80, -86, -92,
    -98, -104, -109, -115, -121, -126, -132, -137, -142, -147, -152, -157, -162, -167, -172, -177,
    -181, -185, -190, -194, -198, -202, -206, -209, -213, -216, -220, -223, -226, -229, -231, -234,
    -237, -239, -241, -243, -245, -247, -248, -250, -251, -252, -253, -254, -255, -255, -256, -256,
    -256, -256, -256, -255, -255, -254, -253, -252, -251, -250, -248, -247, -245, -243, -241, -239,
    -237, -234, -231, -229, -226, -223, -220, -216, -213, -209, -206, -202, -198, -194, -190, -185,
    -181, -177, -172, -167, -162, -157, -152, -147, -142, -137, -132, -126, -121, -115, -109, -104,
    -98, -92, -86, -80, -74, -68, -62, -56, -50, -44, -38, -31, -25, -19, -13, -6,
};

static inline int16_t fx_sin(uint8_t angle)
{
    return fx_sin_tab[angle & 0xFFu];
}

static inline int16_t fx_cos(uint8_t angle)
{
    return fx_sin_tab[(angle + 64u) & 0xFFu];
}

static inline int16_t fx_mul(int16_t a, int16_t b)
{
    return (int16_t)(((int32_t)a * (int32_t)b) >> 8);
}

#endif /* ARCADE_GFX_H */
