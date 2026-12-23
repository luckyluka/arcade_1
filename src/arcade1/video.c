/* ARCADE-1 video device (milestone 13) implementation.
 *
 * See video.h. Register state plus synchronous commands that draw into the
 * machine's scanout framebuffer; no clock, no host input, no buffering
 * policy. M19 (docs.md "Sprite decisions, pinned at M19") added FILL and
 * SPRITE: device-side rectangle fills and 1-bpp image blits with transparent
 * bits, so the per-pixel loop no longer runs in the guest.
 */

#include "video.h"

#include "machine.h"   /* for the screen geometry only (ARCADE1_WIDTH/HEIGHT) */

#include <string.h>    /* memset: the per-frame stats reset (task C counters) */
#include <stdlib.h>    /* malloc/calloc/free: B2 record buffers (inspect only) */

/* --- M29: where the device may read -------------------------------------- *
 * The device fetches image bytes from the integer addresses the guest hands
 * it in ADDR / MAP_ADDR / TILE_ADDR. Only two ranges are guest memory: the
 * ROM (0..ROM_SIZE) and RAM (RAM_BASE..+RAM_SIZE). Anything else reads back
 * as zero, so a stray pointer or a mangled cast draws nothing at all — and
 * does so silently. skipped_ops counts the draws that hit such an address
 * so a host can notice (arcade1 run warns; --strict fails). Pure
 * diagnostics: it never changes what is drawn, only what can be seen. */
static int video_src_ok(uint64_t addr)
{
    return (addr < (uint64_t)ARCADE1_ROM_SIZE) ||
           (addr >= (uint64_t)ARCADE1_RAM_BASE &&
            addr < (uint64_t)ARCADE1_RAM_BASE + (uint64_t)ARCADE1_RAM_SIZE) ||
           (addr >= (uint64_t)ARCADE1_ASSET_BASE &&
            addr < (uint64_t)ARCADE1_ASSET_BASE + (uint64_t)ARCADE1_ASSET_SIZE);
}

/* M27/M30: power-on palette ------------------------------------------------ *
 * A fixed 16-colour default (an EGA-like set) occupies entries 0..15 of bank
 * 0; entry 0 is black (the transparent/empty colour), and every other entry
 * (16..4095 in v0.5, 16..255 in v0.4) is black too. The guest rewrites any
 * entry through PAL_INDEX/PAL_DATA. The exact XRGB8888 values are pinned in
 * docs.md "Color decisions, pinned at M27". */
static const uint32_t k_default_palette[16] = {
    0x00000000u, /*  0 black         */
    0x000000FFu, /*  1 blue          */
    0x00007D00u, /*  2 green         */
    0x00007DFFu, /*  3 cyan          */
    0x00FF0000u, /*  4 red           */
    0x00FF00FFu, /*  5 magenta       */
    0x00AD5500u, /*  6 brown         */
    0x00ADAAADu, /*  7 light gray    */
    0x00525552u, /*  8 dark gray     */
    0x005255FFu, /*  9 light blue    */
    0x0052FF52u, /* 10 light green   */
    0x0052FFFFu, /* 11 light cyan    */
    0x00FF5552u, /* 12 light red     */
    0x00FF55FFu, /* 13 light magenta */
    0x00FFFF00u, /* 14 yellow        */
    0x00FFFFFFu, /* 15 white         */
};

/* --- Lifecycle ------------------------------------------------------------ */

void arcade1_video_reset(arcade1_video_t *v)
{
    v->x        = 0u;
    v->y        = 0u;
    v->color    = 0u;
    v->addr     = 0u;
    v->w        = 0u;
    v->h        = 0u;
    v->map_addr  = 0u;
    v->tile_addr = 0u;
    v->cols      = 0u;
    v->rows      = 0u;
    v->cam_x     = 0u;
    v->cam_y     = 0u;
    /* Power-on palette: entry 0 = black, 1..15 = the fixed default set,
     * 16..255 = black. Deterministic on every reset. */
    memcpy(v->palette, k_default_palette, sizeof k_default_palette);
    memset(v->palette + 16, 0,
           sizeof v->palette - sizeof k_default_palette);
    v->pal_index = 0u;
    v->pal_bank  = 0u;
    v->flags     = 0u;
    v->presents = 0u;
    arcade1_video_stats_begin_frame(v);   /* counters start clean too */
    v->frame_totals = v->stats;           /* and read as zero until a frame */
    /* B2 recording is a host session, not power-on state: a reset drops it
     * (the buffers are host-owned between record_start and record_stop, so
     * never reset while recording). Nulling here is also what makes a direct
     * arcade1_video_reset(&local_v) safe — the dispatch reads v->rec. */
    v->rec = NULL;
    v->owner = NULL;
    v->rec_count = 0;
    v->rec_cur_id = 0;
    /* v0.4 compositor state */
    v->video_mode = 0u;                   /* legacy RGB565 mode by default */
    for (int n = 0; n < 4; n++) {
        v->layer_base[n]  = 0u;
        v->layer_xoff[n]  = 0;
        v->layer_yoff[n]  = 0;
        v->layer_alpha[n] = 0u;
        v->layer_ctrl[n]  = 0u;
    }
    v->layer_ctrl[0] = ARCADE1_LAYER_CTRL_ENABLE;   /* layer 0 enabled, alpha 255 */
    v->layer_alpha[0] = 255u;
    v->oam_addr = 0u;
    v->oam_count = 0u;
    v->fifo_head = 0u;
    v->fifo_tail = 0u;
    v->fifo_count = 0u;
    memset(v->fifo, 0, sizeof v->fifo);
    /* fb_front/fb_back point to the machine's own arrays (set by arcade1_init);
     * they survive resets, just like framebuffer/rom/ram/store_pc. */
}

/* --- Host-side work counters (DEVICE_BUDGET.md, BEFORE_M25 task C) -------- *
 * Measurement only: these fields only ever increment, are never exposed over
 * MMIO, and are not part of any state hash, so they cannot affect behaviour.
 * See video.h for what each metric means. */

void arcade1_video_stats_begin_frame(arcade1_video_t *v)
{
    memset(&v->stats, 0, sizeof v->stats);
}

void arcade1_video_stats_end_frame(arcade1_video_t *v)
{
    v->frame_totals = v->stats;
}

const arcade1_video_stats_t *arcade1_video_stats(const arcade1_video_t *v)
{
    return &v->stats;
}

const arcade1_video_stats_t *arcade1_video_frame_totals(const arcade1_video_t *v)
{
    return &v->frame_totals;
}

/* --- Commands (run synchronously at the VIDEO_CMD write) ------------------ */

/* --- The pixel-plot choke point (HD experiment H1) ------------------------
 *
 * Every framebuffer store in the machine goes through video_plot() or
 * arcade1_video_draw_px(); together they are the only places that know the
 * physical geometry. Coordinates are LOGICAL — the guest's 480x270 grid — and
 * all clipping is expressed in that same grid, before expansion.
 *
 * At the default ARCADE1_HD_SCALE = 1 the k x k loop below is a single store
 * (plus a single owner store while recording), exactly what each call site had
 * before it, so the compiled behaviour is unchanged. With a scale it writes
 * the k x k physical block whose top-left corner is logical (x, y):
 * nearest-neighbour expansion, no filtering.
 *
 * pixels_written is counted inside video_plot() and nowhere else, k^2 per
 * logical pixel, so "k^2 times the k=1 value, exactly, for every command
 * type" holds by construction rather than by each command remembering to
 * multiply. The host's own drawing (test pattern, D-pad indicator, demo
 * square) is not a guest command and never counted — so it goes through
 * arcade1_video_draw_px(), which does not count either. */
static void video_plot_block(arcade1_video_t *v, int64_t x, int64_t y,
                             uint16_t c, uint16_t *owner, uint16_t owner_id)
{
    const int64_t px0 = x * ARCADE1_HD_SCALE;
    const int64_t py0 = y * ARCADE1_HD_SCALE;
    int64_t py, px;

    for (py = py0; py < py0 + ARCADE1_HD_SCALE; py++) {
        uint16_t *const row = &v->framebuffer[py * (int64_t)ARCADE1_FB_STRIDE];
        uint16_t *const row_o = (owner != 0)
            ? &owner[py * (int64_t)ARCADE1_FB_STRIDE] : 0;

        for (px = px0; px < px0 + ARCADE1_HD_SCALE; px++) {
            row[px] = c;
            if (row_o != 0)
                row_o[px] = owner_id;
        }
    }
}

/* One logical pixel of a guest command. */
static void video_plot(arcade1_video_t *v, int64_t x, int64_t y, uint16_t c,
                       uint16_t *owner, uint16_t owner_id)
{
    video_plot_block(v, x, y, c, owner, owner_id);
    v->stats.pixels_written += (uint32_t)(ARCADE1_HD_SCALE * ARCADE1_HD_SCALE);
}

/* One logical pixel of the host's own drawing (machine.c): same block, no
 * accounting, because the host never counted these writes either. */
void arcade1_video_draw_px(arcade1_video_t *v, int64_t x, int64_t y,
                           uint16_t c)
{
    video_plot_block(v, x, y, c, 0, 0);
}

static void video_clear(arcade1_video_t *v)
{
    const uint16_t c = (uint16_t)v->color;

    v->stats.cmds_clear++;
    v->stats.commands++;
    if (v->framebuffer == 0)
        return;
    {                                       /* owner is NULL when not recording */
        uint16_t *const owner = v->owner;
        const uint16_t id = (uint16_t)v->rec_cur_id;
        unsigned y, x;

        for (y = 0; y < (unsigned)ARCADE1_HEIGHT; y++)
            for (x = 0; x < (unsigned)ARCADE1_WIDTH; x++)
                video_plot(v, (int64_t)x, (int64_t)y, c, owner, id);
    }
}

static void video_set_pixel(arcade1_video_t *v)
{
    const uint16_t c = (uint16_t)v->color;

    v->stats.cmds_set_pixel++;
    v->stats.commands++;
    if (v->framebuffer == 0)
        return;
    /* Out-of-range coordinates are stored in the register (and readable back)
     * but the plot is clipped: nothing is written outside the screen. */
    if (v->x < (uint32_t)ARCADE1_WIDTH && v->y < (uint32_t)ARCADE1_HEIGHT)
        /* clipped away: no plot at all, so pixels_written is untouched */
        video_plot(v, (int64_t)v->x, (int64_t)v->y, c, v->owner,
                   (uint16_t)v->rec_cur_id);
}

static void video_present(arcade1_video_t *v)
{
    v->stats.cmds_present++;
    v->stats.commands++;
    v->presents++;

    if ((v->video_mode & ARCADE1_VIDEO_MODE_COMPOSITOR) != 0u) {
        /* Compositor mode: drain FIFO into back buffer, composite layers,
         * swap front/back, then convert front buffer to RGB565 scanout. */
        arcade1_video_drain_fifo(v);
        arcade1_video_composite(v);
        arcade1_video_convert_to_rgb565(v);
    }
    /* Legacy mode: PRESENT only counts executions; the framebuffer already
     * holds the RGB565 output from synchronous commands. */
}

/* --- M19: FILL and SPRITE -------------------------------------------------- *
 *
 * Both draw a WxH block of pixels at (X, Y) into the scanout framebuffer,
 * row-major, clipped to the screen. Pixel-for-pixel identical to the old
 * per-pixel SET_PIXEL loop (docs.md "Sprite decisions, pinned at M19"), so
 * the framebuffer bytes do not change; only the per-pixel loop now lives in
 * the device.
 *
 * Semantics of the clip: X/Y are SIGNED coordinates and W/H are sizes; the
 * device draws the intersection of [x, x+w) x [y, y+h) with the screen,
 * computed in 64-bit. For every value the guest API can produce (int x/y,
 * positive w/h) this is exactly what the old wrapped per-pixel loop drew —
 * a negative origin shows its right/bottom part, an overhang off the
 * right/bottom edge is cut — but no coordinate can wrap around an edge. */

/* Clip the on-screen window of the block [x, x+w) x [y, y+h). X/Y are SIGNED
 * coordinates and W/H are sizes; the result is the intersection with the
 * screen, computed in 64-bit so no coordinate can wrap. */
static void video_clip(int64_t x, int64_t y, uint64_t w, uint64_t h,
                       int64_t *x0, int64_t *x1, int64_t *y0, int64_t *y1)
{
    const int64_t xw = x + (int64_t)w;   /* 64-bit: cannot overflow */
    const int64_t yh = y + (int64_t)h;

    *x0 = (x > 0) ? x : 0;
    *x1 = (xw < (int64_t)ARCADE1_WIDTH) ? xw : (int64_t)ARCADE1_WIDTH;
    *y0 = (y > 0) ? y : 0;
    *y1 = (yh < (int64_t)ARCADE1_HEIGHT) ? yh : (int64_t)ARCADE1_HEIGHT;
    if (*x0 > *x1) *x0 = *x1;   /* fully off-screen -> empty range */
    if (*y0 > *y1) *y0 = *y1;
}

static void video_fill(arcade1_video_t *v)
{
    int64_t x0, x1, y0, y1, px, py;

    v->stats.cmds_fill++;
    v->stats.commands++;
    if (v->framebuffer == 0)
        return;

    video_clip((int32_t)v->x, (int32_t)v->y, v->w, v->h, &x0, &x1, &y0, &y1);

    {                                       /* owner is NULL when not recording */
        uint16_t *const owner = v->owner;
        const uint16_t id = (uint16_t)v->rec_cur_id;

        for (py = y0; py < y1; py++)
            for (px = x0; px < x1; px++)
                video_plot(v, px, py, (uint16_t)v->color, owner, id);
    }
    /* Every pixel of the clipped window is written (a fill has no
     * transparency), so pixels_written — counted inside video_plot(), once
     * per logical pixel times k^2 — is exactly the work done. */
}

/* Fetch one byte of a 1-bpp image. The device only ever reads guest ROM
 * (0x00000000..0x0003FFFF) and RAM (0x20000000..0x2000FFFF); anything else —
 * in particular the MMIO window — reads as 0 bits, so a sprite/tile can never
 * have side effects on other devices and these fetches are not CPU accesses
 * (the stray-access counter stays untouched). */
static uint8_t video_fetch_byte(const arcade1_video_t *v, uint64_t addr)
{
    if (addr < (uint32_t)ARCADE1_ROM_SIZE)
        return v->rom[addr];
    if (addr >= (uint32_t)ARCADE1_RAM_BASE &&
        addr < (uint32_t)(ARCADE1_RAM_BASE + ARCADE1_RAM_SIZE))
        return v->ram[addr - ARCADE1_RAM_BASE];
    if (addr >= (uint32_t)ARCADE1_ASSET_BASE &&
        addr < (uint32_t)(ARCADE1_ASSET_BASE + ARCADE1_ASSET_SIZE))
        return v->asset ? v->asset[addr - ARCADE1_ASSET_BASE] : 0u;
    return 0u;
}

/* Blit one WxH 1-bpp image at (src_addr) onto the screen at the SIGNED
 * origin (x, y), tinting set bits with `color` and leaving clear bits
 * untouched (transparent). This is the single pixel pipeline shared by the
 * SPRITE command and by each cell of the TILEMAP command. Rows are padded to
 * whole bytes; MSB is the leftmost pixel. When the image hangs off the
 * left/top of the screen the image column/row is recovered from the clipped
 * screen coordinate (64-bit subtraction, so it cannot wrap). */
static void video_blit_1bpp(arcade1_video_t *v, uint64_t src_addr,
                            int64_t x, int64_t y, uint64_t w, uint64_t h,
                            uint16_t color)
{
    int64_t x0, x1, y0, y1, sx, sy;
    uint16_t *const owner = v->owner;      /* B2: loop-invariant provenance  */
    const uint16_t  id    = (uint16_t)v->rec_cur_id;

    if (v->framebuffer == 0)
        return;

    video_clip(x, y, w, h, &x0, &x1, &y0, &y1);

    /* M29 diagnostics: an out-of-window source fetches zeros, so every
     * examined pixel of this blit is work that drew nothing. Counted after
     * clipping, like bytes_fetched, and it never changes what is drawn. */
    if (!video_src_ok(src_addr))
        v->stats.skipped_ops += (uint32_t)((x1 - x0) * (y1 - y0));

    for (sy = y0; sy < y1; sy++) {
        const uint64_t row = (uint64_t)(sy - y);
        for (sx = x0; sx < x1; sx++) {
            const uint64_t col = (uint64_t)(sx - x);
            const uint64_t byte_addr = src_addr +
                row * ((w + 7u) / 8u) + col / 8u;
            const uint8_t bits = video_fetch_byte(v, byte_addr);

            /* The reference reads one byte per pixel EXAMINED (no caching),
             * so that is the fetch work this blit really cost. */
            v->stats.bytes_fetched++;

            /* Set bits are drawn in color; clear bits are transparent. */
            if ((bits & (uint8_t)(0x80u >> (col & 7u))) != 0u)
                /* transparent pixels plot nothing and are never counted */
                video_plot(v, sx, sy, color, owner, id);
        }
    }
}

/* M21: SPRITE is a WORLD-space command, so the camera is subtracted from its
 * origin — the guest keeps the sprite at a fixed world position and only the
 * camera moves. Primitives (CLEAR/SET_PIXEL/FILL) stay screen-space. */
static void video_sprite(arcade1_video_t *v)
{
    v->stats.cmds_sprite++;
    v->stats.commands++;
    video_blit_1bpp(v, v->addr,
                    (int32_t)v->x - (int32_t)v->cam_x,
                    (int32_t)v->y - (int32_t)v->cam_y,
                    v->w, v->h, (uint16_t)v->color);
}

/* --- M27: SPRITE4 (paletted 4-bit blit) ----------------------------------- *
 * The 4-bit image format (docs.md "Color decisions, pinned at M27"): two
 * pixels per byte, the leftmost pixel in the HIGH nibble, rows padded to
 * whole bytes, and the WIDTH MUST BE EVEN (so a row is exactly W/2 bytes with
 * no padding). Pixel value 0 is transparent; value v (1..15) draws
 * PALETTE[pal_bank*16 + v]. This is the single pixel pipeline shared by the
 * SPRITE4 command and by each cell of TILEMAP4. Clipping is identical to the
 * 1-bpp path (signed origin, 64-bit, intersection with the screen).
 *
 * Invalid sizes are ignored, exactly: a zero width/height draws nothing, and
 * an ODD width draws nothing (the format has no meaning for it). The image
 * column/row is recovered from the clipped screen coordinate and then the
 * flips are applied, so a flipped sprite that hangs off an edge still shows
 * the correct image pixels. */
static void video_blit_4bpp(arcade1_video_t *v, uint64_t src_addr,
                            int64_t x, int64_t y, uint64_t w, uint64_t h,
                            uint8_t pal_bank, int flip_x, int flip_y)
{
    int64_t x0, x1, y0, y1, sx, sy;
    const uint64_t stride = (w + 1u) / 2u;   /* bytes per row (even w: w/2) */
    const uint32_t *pal = &v->palette[(uint32_t)pal_bank * 16u];
    uint16_t *const owner = v->owner;      /* B2: loop-invariant provenance  */
    const uint16_t  id    = (uint16_t)v->rec_cur_id;

    if (v->framebuffer == 0)
        return;
    if (w == 0u || h == 0u)
        return;
    if ((w & 1u) != 0u)
        return;                      /* width must be even: odd W draws nothing */

    video_clip(x, y, w, h, &x0, &x1, &y0, &y1);

    /* M29 diagnostics: same as the 1-bpp path — out-of-window source, so
     * every examined pixel here fetched zero and drew nothing. */
    if (!video_src_ok(src_addr))
        v->stats.skipped_ops += (uint32_t)((x1 - x0) * (y1 - y0));

    for (sy = y0; sy < y1; sy++) {
        uint64_t row = (uint64_t)(sy - y);
        if (flip_y) row = h - 1u - row;
        for (sx = x0; sx < x1; sx++) {
            uint64_t col = (uint64_t)(sx - x);
            uint8_t byte, nib;

            if (flip_x) col = w - 1u - col;
            byte = video_fetch_byte(v, src_addr + row * stride + col / 2u);
            nib = ((col & 1u) != 0u) ? (uint8_t)(byte & 0x0Fu)
                                     : (uint8_t)(byte >> 4);
            if (nib != 0u)
                /* value 0 is transparent: plots nothing, never counted */
                video_plot(v, sx, sy,
                           (uint16_t)(((pal[nib] >> 19) & 0x1Fu) << 11 |
                                      ((pal[nib] >> 10) & 0x3Fu) << 5 |
                                      ((pal[nib] >> 3)  & 0x1Fu)),
                           owner, id);
        }
    }
    /* bytes fetched: one per two pixels examined (two 4-bit pixels share a
     * byte), counting only the clipped window like the 1-bpp path. */
    v->stats.bytes_fetched +=
        (uint32_t)(((uint64_t)(x1 - x0) * (uint64_t)(y1 - y0)) / 2u);
}

/* SPRITE4 is WORLD-space like SPRITE (camera subtracted), takes its palette
 * bank from PAL_BANK and its flips from FLAGS. */
static void video_sprite4(arcade1_video_t *v)
{
    v->stats.cmds_sprite4++;
    v->stats.commands++;
    video_blit_4bpp(v, v->addr,
                    (int32_t)v->x - (int32_t)v->cam_x,
                    (int32_t)v->y - (int32_t)v->cam_y,
                    v->w, v->h, v->pal_bank,
                    (v->flags & 1u) != 0u, (v->flags & 2u) != 0u);
}

static void video_blit_4bpp_batch(arcade1_video_t *v, uint64_t table_addr,
                                  uint32_t count, uint32_t stride,
                                  uint8_t def_bank,
                                  int flip_x, int flip_y);

static void video_sprite4_batch(arcade1_video_t *v)
{
    video_blit_4bpp_batch(v, v->addr, v->x, v->y, v->pal_bank & 0xFFu,
                          (v->flags & 1u) != 0u, (v->flags & 2u) != 0u);
}

/* --- M20: TILEMAP --------------------------------------------------------- *
 * Draw a COLSxROWS grid of cells in one command. Each cell is one 32-bit
 * little-endian word: bits [15:0] = tile index (0 = empty, skipped), bits
 * [31:16] = RGB565 tint for that tile. Tile N (>= 1) has its 1-bpp image at
 * tile_addr + (N-1) * tile_bytes, tile_bytes = H * ceil(W/8); the image
 * format is exactly the SPRITE one. Cell (col, row) lands at
 * (X + col*W, Y + row*H); each tile clips to the screen like a sprite.
 * Per-cell colour is the one "tile attribute" both shipped games need
 * (Tetris' 7 piece colours, Breakout's per-row brick colours).
 *
 * M21: TILEMAP is WORLD-space, so the camera is subtracted from the origin.
 * It also WINDOWs: only the columns/rows even partially on screen are
 * visited, so a map far larger than the screen costs only its visible cells
 * in fetches/bandwidth (the M23 question). Skipping a fully off-screen cell
 * cannot change a pixel — the per-tile clip would have drawn nothing for it
 * anyway — so the framebuffer is identical to visiting every cell. */
static void video_tilemap(arcade1_video_t *v)
{
    uint32_t col, row;
    uint64_t tile_bytes;
    int64_t ox, oy, w, h;
    int64_t col_start, col_end, row_start, row_end;

    v->stats.cmds_tilemap++;
    v->stats.commands++;
    if (v->framebuffer == 0)
        return;
    /* A zero size or an empty grid draws nothing (also avoids /0 below). */
    if (v->w == 0 || v->h == 0 || v->cols == 0 || v->rows == 0)
        return;

    tile_bytes = (uint64_t)v->h * (((uint64_t)v->w + 7u) / 8u);

    /* Map origin on screen after the camera (world minus camera). */
    ox = (int32_t)v->x - (int32_t)v->cam_x;
    oy = (int32_t)v->y - (int32_t)v->cam_y;
    w  = (int64_t)v->w;
    h  = (int64_t)v->h;

    /* Visible column window: first col whose right edge > 0, last col (excl)
     * whose left edge < WIDTH. floor/ceil in 64-bit, clamped to the grid. */
    col_start = (ox < 0) ? ((-ox) / w) : 0;           /* floor(-ox / w)     */
    if (col_start < 0) col_start = 0;
    if (col_start > (int64_t)v->cols) col_start = (int64_t)v->cols;
    {
        const int64_t num = (int64_t)ARCADE1_WIDTH - ox;
        col_end = (num <= 0) ? 0 : ((num + w - 1) / w);   /* ceil(num / w)  */
    }
    if (col_end < 0) col_end = 0;
    if (col_end > (int64_t)v->cols) col_end = (int64_t)v->cols;

    row_start = (oy < 0) ? ((-oy) / h) : 0;           /* floor(-oy / h)     */
    if (row_start < 0) row_start = 0;
    if (row_start > (int64_t)v->rows) row_start = (int64_t)v->rows;
    {
        const int64_t num = (int64_t)ARCADE1_HEIGHT - oy;
        row_end = (num <= 0) ? 0 : ((num + h - 1) / h);   /* ceil(num / h)  */
    }
    if (row_end < 0) row_end = 0;
    if (row_end > (int64_t)v->rows) row_end = (int64_t)v->rows;

    /* Windowed cell count: what the guest asked for, minus the cells the
     * camera pushed off screen (those are never visited, never fetched). */
    v->stats.cells_visited +=
        (uint32_t)((col_end - col_start) * (row_end - row_start));

    for (row = (uint32_t)row_start; row < (uint32_t)row_end; row++) {
        for (col = (uint32_t)col_start; col < (uint32_t)col_end; col++) {
            const uint64_t cell_addr = (uint64_t)v->map_addr +
                ((uint64_t)row * v->cols + col) * 4u;
            /* One little-endian 32-bit cell, assembled from byte fetches. */
            const uint32_t cell =
                (uint32_t)video_fetch_byte(v, cell_addr) |
                ((uint32_t)video_fetch_byte(v, cell_addr + 1u) << 8) |
                ((uint32_t)video_fetch_byte(v, cell_addr + 2u) << 16) |
                ((uint32_t)video_fetch_byte(v, cell_addr + 3u) << 24);
            const uint32_t index = cell & 0xFFFFu;

            v->stats.bytes_fetched += 4u;   /* the 32-bit cell, byte by byte */

            /* M29 diagnostics: an out-of-window cell table reads back as
             * all zeros, so this cell drew nothing at all. Counted once
             * per cell; drawing is untouched. */
            if (!video_src_ok(cell_addr))
                v->stats.skipped_ops++;

            if (index == 0u)
                continue;   /* empty cell: background shows through */

            video_blit_1bpp(v,
                            (uint64_t)v->tile_addr +
                                (uint64_t)(index - 1u) * tile_bytes,
                            ox + (int64_t)col * w,
                            oy + (int64_t)row * h,
                            v->w, v->h, (uint16_t)(cell >> 16));
        }
    }
}

/* --- M27: TILEMAP4 --------------------------------------------------------- *
 * Like TILEMAP but each tile is a 4-bit image of size W x H (tile size); tile
 * N (>= 1) has its image at tile_addr + (N-1) * (W/2 * H) bytes (W is the even
 * tile width, so W/2 bytes per row). Each 32-bit little-endian cell carries a
 * per-cell palette bank and flips:
 *     [15:0]  tile index (0 = empty, skipped)
 *     [19:16] palette bank (PAL_BASE = bank*16)
 *     [20]    flip X
 *     [21]    flip Y
 *     [31:22] reserved, ignored
 * Windowing, camera and clipping rules are exactly TILEMAP's; PAL_BANK/FLAGS
 * are ignored here (the cell supplies bank + flips). Invalid tile sizes (zero
 * or an odd W) draw nothing via the shared 4-bit blit. */
static void video_tilemap4(arcade1_video_t *v)
{
    uint32_t col, row;
    uint64_t tile_bytes;
    int64_t ox, oy, w, h;
    int64_t col_start, col_end, row_start, row_end;

    v->stats.cmds_tilemap4++;
    v->stats.commands++;
    if (v->framebuffer == 0)
        return;
    if (v->w == 0 || v->h == 0 || v->cols == 0 || v->rows == 0)
        return;

    tile_bytes = ((uint64_t)v->w / 2u) * (uint64_t)v->h;   /* even W: W/2 * H */

    ox = (int32_t)v->x - (int32_t)v->cam_x;
    oy = (int32_t)v->y - (int32_t)v->cam_y;
    w  = (int64_t)v->w;
    h  = (int64_t)v->h;

    /* Visible column window (same arithmetic as TILEMAP). */
    col_start = (ox < 0) ? ((-ox) / w) : 0;
    if (col_start < 0) col_start = 0;
    if (col_start > (int64_t)v->cols) col_start = (int64_t)v->cols;
    {
        const int64_t num = (int64_t)ARCADE1_WIDTH - ox;
        col_end = (num <= 0) ? 0 : ((num + w - 1) / w);
    }
    if (col_end < 0) col_end = 0;
    if (col_end > (int64_t)v->cols) col_end = (int64_t)v->cols;

    row_start = (oy < 0) ? ((-oy) / h) : 0;
    if (row_start < 0) row_start = 0;
    if (row_start > (int64_t)v->rows) row_start = (int64_t)v->rows;
    {
        const int64_t num = (int64_t)ARCADE1_HEIGHT - oy;
        row_end = (num <= 0) ? 0 : ((num + h - 1) / h);
    }
    if (row_end < 0) row_end = 0;
    if (row_end > (int64_t)v->rows) row_end = (int64_t)v->rows;

    v->stats.cells_visited +=
        (uint32_t)((col_end - col_start) * (row_end - row_start));

    for (row = (uint32_t)row_start; row < (uint32_t)row_end; row++) {
        for (col = (uint32_t)col_start; col < (uint32_t)col_end; col++) {
            const uint64_t cell_addr = (uint64_t)v->map_addr +
                ((uint64_t)row * v->cols + col) * 4u;
            const uint32_t cell =
                (uint32_t)video_fetch_byte(v, cell_addr) |
                ((uint32_t)video_fetch_byte(v, cell_addr + 1u) << 8) |
                ((uint32_t)video_fetch_byte(v, cell_addr + 2u) << 16) |
                ((uint32_t)video_fetch_byte(v, cell_addr + 3u) << 24);
            const uint32_t index = cell & 0xFFFFu;

            v->stats.bytes_fetched += 4u;   /* the 32-bit cell, byte by byte */

            /* M29 diagnostics: an out-of-window cell table reads back as
             * all zeros, so this cell drew nothing at all. Counted once
             * per cell; drawing is untouched. */
            if (!video_src_ok(cell_addr))
                v->stats.skipped_ops++;

            if (index == 0u)
                continue;   /* empty cell: background shows through */

            video_blit_4bpp(v,
                            (uint64_t)v->tile_addr +
                                (uint64_t)(index - 1u) * tile_bytes,
                            ox + (int64_t)col * w,
                            oy + (int64_t)row * h,
                            v->w, v->h,
                            (uint8_t)((cell >> 16) & 0x0Fu),  /* pal bank  */
                            ((cell >> 20) & 1u) != 0u,        /* flip X    */
                            ((cell >> 21) & 1u) != 0u);       /* flip Y    */
        }
    }
}

/* --- v0.4 compositor: 32-bit XRGB8888 pixel helpers --------------------- */

/* XRGB8888 layout: bits 24-31 unused, 16-23 red, 8-15 green, 0-7 blue. */
static inline uint32_t pack_xrgb8888(unsigned r, unsigned g, unsigned b)
{
    return (uint32_t)((r & 0xFFu) << 16) | ((g & 0xFFu) << 8) | (b & 0xFFu);
}

static inline unsigned xr_get_r(uint32_t c) { return (unsigned)((c >> 16) & 0xFFu); }
static inline unsigned xr_get_g(uint32_t c) { return (unsigned)((c >> 8)  & 0xFFu); }
static inline unsigned xr_get_b(uint32_t c) { return (unsigned)(c & 0xFFu); }

/* v0.5 (M30): 16 banks x 256 entries; v0.4: 16 banks x 16 entries in 256.
 * A pixel value v (1..255 for 8-bpp, 1..15 for 4-bpp) indexes this base. */
#ifdef ARCADE1_V05
static inline uint32_t pal_base(uint8_t bank) { return (uint32_t)bank * 256u; }
#else
static inline uint32_t pal_base(uint8_t bank) { return (uint32_t)bank * 16u; }
#endif

/* Alpha-blend src onto dst with alpha 0..255. Returns XRGB8888. */
static uint32_t video_alpha_blend(uint32_t src, uint32_t dst, uint8_t alpha)
{
    if (alpha == 0u) return dst;
    if (alpha == 255u) return src;
    unsigned sa = (unsigned)alpha;
    unsigned da = 255u - sa;
    unsigned r = (xr_get_r(src) * sa + xr_get_r(dst) * da) / 255u;
    unsigned g = (xr_get_g(src) * sa + xr_get_g(dst) * da) / 255u;
    unsigned b = (xr_get_b(src) * sa + xr_get_b(dst) * da) / 255u;
    return pack_xrgb8888(r, g, b);
}

/* --- v0.6: bitmap scroll layers ---------------------------------------- */

static int video_v06_active(const arcade1_video_t *v)
{
#ifdef ARCADE1_V05
    return (v->video_mode & 0x3u) == 0x3u;
#else
    return 0;
#endif
}

static int video_address_range_ok(uint64_t addr, uint64_t size)
{
    if (size == 0)
        return 0;
    if (addr > UINT64_MAX - size)
        return 0;
    const uint64_t end = addr + size;
    if (addr < (uint64_t)ARCADE1_ROM_SIZE)
        return end <= (uint64_t)ARCADE1_ROM_SIZE;
    if (addr >= (uint64_t)ARCADE1_RAM_BASE &&
        addr < (uint64_t)ARCADE1_RAM_BASE + (uint64_t)ARCADE1_RAM_SIZE)
        return end <= (uint64_t)ARCADE1_RAM_BASE +
                     (uint64_t)ARCADE1_RAM_SIZE;
    if (addr >= (uint64_t)ARCADE1_ASSET_BASE &&
        addr < (uint64_t)ARCADE1_ASSET_BASE + (uint64_t)ARCADE1_ASSET_SIZE)
        return end <= (uint64_t)ARCADE1_ASSET_BASE +
                     (uint64_t)ARCADE1_ASSET_SIZE;
    return 0;
}

static uint16_t video_fetch_u16(const arcade1_video_t *v, uint64_t addr)
{
    return (uint16_t)video_fetch_byte(v, addr) |
           ((uint16_t)video_fetch_byte(v, addr + 1u) << 8);
}

static uint32_t video_fetch_u32(const arcade1_video_t *v, uint64_t addr)
{
    return (uint32_t)video_fetch_byte(v, addr) |
           ((uint32_t)video_fetch_byte(v, addr + 1u) << 8) |
           ((uint32_t)video_fetch_byte(v, addr + 2u) << 16) |
           ((uint32_t)video_fetch_byte(v, addr + 3u) << 24);
}

static uint64_t video_floor_mod64(int64_t value, uint64_t size)
{
    if (size == 0)
        return 0;
    int64_t m = value % (int64_t)size;
    if (m < 0)
        m += (int64_t)size;
    return (uint64_t)m;
}

static void video_composite_bitmap_layer(arcade1_video_t *v, int slot,
                                         uint32_t *target)
{
    const uint32_t ctrl = v->layer_ctrl[slot];
    const uint32_t alpha = v->layer_alpha[slot];
    if ((ctrl & ARCADE1_LAYER_CTRL_ENABLE) == 0u ||
        (ctrl & ARCADE1_LAYER_CTRL_BITMAP) == 0u ||
        alpha == 0u)
        return;

    const uint64_t desc_addr = v->layer_base[slot];
    if (!video_address_range_ok(desc_addr, 32u))
        return;

    const uint8_t format = video_fetch_byte(v, desc_addr);
    const uint8_t flags = video_fetch_byte(v, desc_addr + 1u);
    const uint16_t width = video_fetch_u16(v, desc_addr + 2u);
    const uint16_t height = video_fetch_u16(v, desc_addr + 4u);
    if (width == 0u || height == 0u)
        return;
    if (format != 1u && format != 2u)
        return;

    const uint16_t palette_bank = video_fetch_u16(v, desc_addr + 6u);
    const uint32_t data_addr = video_fetch_u32(v, desc_addr + 8u);
    const uint32_t stride32 = video_fetch_u32(v, desc_addr + 12u);
    const uint64_t bpp = format == 1u ? 1u : 4u;
    const uint64_t stride = stride32 == 0u ? (uint64_t)width * bpp
                                           : (uint64_t)stride32;
    if (stride == 0u ||
        ((uint64_t)height != 0u &&
         stride > UINT64_MAX / (uint64_t)height))
        return;
    const uint64_t range_size = stride * (uint64_t)height;
    if (!video_address_range_ok((uint64_t)data_addr, range_size))
        return;

    const int loop_y = (flags & 1u) != 0u;
    const int loop_x = (flags & 2u) != 0u;
    const int32_t xoff = v->layer_xoff[slot];
    const int32_t yoff = v->layer_yoff[slot];

    for (int64_t sy = 0; sy < (int64_t)ARCADE1_HEIGHT; sy++) {
        const int64_t ly_signed = sy + (int64_t)yoff;
        uint64_t ly;
        if (loop_y) {
            ly = video_floor_mod64(ly_signed, height);
        } else {
            if (ly_signed < 0 || ly_signed >= (int64_t)height)
                continue;
            ly = (uint64_t)ly_signed;
        }

        for (int64_t sx = 0; sx < (int64_t)ARCADE1_WIDTH; sx++) {
            const int64_t lx_signed = sx + (int64_t)xoff;
            uint64_t lx;
            if (loop_x) {
                lx = video_floor_mod64(lx_signed, width);
            } else {
                if (lx_signed < 0 || lx_signed >= (int64_t)width)
                    continue;
                lx = (uint64_t)lx_signed;
            }

            const uint64_t pa =
                (uint64_t)data_addr + ly * stride + lx * bpp;
            uint32_t src;
            if (format == 1u) {
                const uint8_t px = video_fetch_byte(v, pa);
                v->stats.bytes_fetched++;
                if (px == 0u)
                    continue;
                src = v->palette[((uint32_t)palette_bank & 0xFu) * 256u + px];
                if (alpha == 255u) {
                    target[(uint64_t)sy * ARCADE1_WIDTH + (uint64_t)sx] = src;
                    v->stats.pixels_written++;
                } else {
                    const uint64_t pix =
                        (uint64_t)sy * ARCADE1_WIDTH + (uint64_t)sx;
                    target[pix] =
                        video_alpha_blend(src, target[pix],
                                          (uint8_t)alpha);
                    v->stats.pixels_written++;
                }
            } else {
                const uint8_t r = video_fetch_byte(v, pa);
                const uint8_t g = video_fetch_byte(v, pa + 1u);
                const uint8_t b = video_fetch_byte(v, pa + 2u);
                const uint8_t pixel_alpha = video_fetch_byte(v, pa + 3u);
                v->stats.bytes_fetched += 4u;
                if (pixel_alpha == 0u)
                    continue;
                const uint8_t effective =
                    (uint8_t)((unsigned)pixel_alpha * alpha / 255u);
                if (effective == 0u)
                    continue;
                src = pack_xrgb8888(r, g, b);
                const uint64_t pix =
                    (uint64_t)sy * ARCADE1_WIDTH + (uint64_t)sx;
                target[pix] = effective == 255u
                    ? src
                    : video_alpha_blend(src, target[pix], effective);
                v->stats.pixels_written++;
            }
        }
    }
}

static void video_composite_bitmap_pass(arcade1_video_t *v, int overlay,
                                        uint32_t *target)
{
    if (!video_v06_active(v))
        return;
    for (uint32_t priority = 0u; priority <= 3u; priority++) {
        for (int slot = 0; slot < 4; slot++) {
            const uint32_t ctrl = v->layer_ctrl[slot];
            if ((ctrl & 0xEu) != (priority << 1))
                continue;
            const int is_overlay =
                (ctrl & ARCADE1_LAYER_CTRL_OVERLAY) != 0u;
            if (is_overlay == overlay)
                video_composite_bitmap_layer(v, slot, target);
        }
    }
}

/* Clip a signed block to the screen, 64-bit safe. */
static void video_clip_32(int64_t x, int64_t y, uint64_t w, uint64_t h,
                          int64_t *x0, int64_t *x1, int64_t *y0, int64_t *y1)
{
    const int64_t xw = x + (int64_t)w;
    const int64_t yh = y + (int64_t)h;
    *x0 = (x > 0) ? x : 0;
    *x1 = (xw < (int64_t)ARCADE1_WIDTH) ? xw : (int64_t)ARCADE1_WIDTH;
    *y0 = (y > 0) ? y : 0;
    *y1 = (yh < (int64_t)ARCADE1_HEIGHT) ? yh : (int64_t)ARCADE1_HEIGHT;
    if (*x0 > *x1) *x0 = *x1;
    if (*y0 > *y1) *y0 = *y1;
}

/* Plot one XRGB8888 pixel into the back buffer. */
static void video_plot_32(arcade1_video_t *v, int64_t x, int64_t y, uint32_t c)
{
    if (x < 0 || x >= (int64_t)ARCADE1_WIDTH || y < 0 || y >= (int64_t)ARCADE1_HEIGHT)
        return;
    if (v->fb_back == 0)
        return;
    v->fb_back[(uint64_t)y * (uint64_t)ARCADE1_WIDTH + (uint64_t)x] = c;
    v->stats.pixels_written++;
}

/* Clear the back buffer to COLOR (RGB565, converted to XRGB8888). */
static void video_clear_32(arcade1_video_t *v)
{
    v->stats.cmds_clear++;
    v->stats.commands++;
    if (v->fb_back == 0)
        return;
    uint32_t c = pack_xrgb8888(
        (unsigned)((v->color >> 11) & 0x1Fu) * 255u / 31u,
        (unsigned)((v->color >> 5)  & 0x3Fu) * 255u / 63u,
        (unsigned)(v->color & 0x1Fu) * 255u / 31u);
    for (uint64_t i = 0; i < (uint64_t)ARCADE1_WIDTH * ARCADE1_HEIGHT; i++)
        v->fb_back[i] = c;
}

/* Fill a clipped WxH rectangle in the back buffer with COLOR. */
static void video_fill_32(arcade1_video_t *v)
{
    int64_t x0, x1, y0, y1, px, py;
    v->stats.cmds_fill++;
    v->stats.commands++;
    if (v->fb_back == 0)
        return;
    video_clip_32((int32_t)v->x, (int32_t)v->y, v->w, v->h, &x0, &x1, &y0, &y1);
    uint32_t c = pack_xrgb8888(
        (unsigned)((v->color >> 11) & 0x1Fu) * 255u / 31u,
        (unsigned)((v->color >> 5)  & 0x3Fu) * 255u / 63u,
        (unsigned)(v->color & 0x1Fu) * 255u / 31u);
    for (py = y0; py < y1; py++)
        for (px = x0; px < x1; px++)
            video_plot_32(v, px, py, c);
}

/* Blit one 1-bpp image into the back buffer, tinted with COLOR. */
static void video_blit_1bpp_32(arcade1_video_t *v, uint64_t src_addr,
                               int64_t x, int64_t y, uint64_t w, uint64_t h,
                               uint16_t color)
{
    int64_t x0, x1, y0, y1, sx, sy;
    uint32_t c = pack_xrgb8888(
        (unsigned)((color >> 11) & 0x1Fu) * 255u / 31u,
        (unsigned)((color >> 5)  & 0x3Fu) * 255u / 63u,
        (unsigned)(color & 0x1Fu) * 255u / 31u);

    if (v->fb_back == 0)
        return;
    video_clip_32(x, y, w, h, &x0, &x1, &y0, &y1);

    if (!video_src_ok(src_addr))
        v->stats.skipped_ops += (uint32_t)((x1 - x0) * (y1 - y0));

    for (sy = y0; sy < y1; sy++) {
        const uint64_t row = (uint64_t)(sy - y);
        for (sx = x0; sx < x1; sx++) {
            const uint64_t col = (uint64_t)(sx - x);
            const uint64_t byte_addr = src_addr +
                row * ((w + 7u) / 8u) + col / 8u;
            const uint8_t bits = video_fetch_byte(v, byte_addr);
            v->stats.bytes_fetched++;
            if ((bits & (uint8_t)(0x80u >> (col & 7u))) != 0u)
                video_plot_32(v, sx, sy, c);
        }
    }
}

/* Blit one 4-bpp image into the back buffer, paletted. */
static void video_blit_4bpp_32(arcade1_video_t *v, uint64_t src_addr,
                               int64_t x, int64_t y, uint64_t w, uint64_t h,
                               uint8_t pal_bank, int flip_x, int flip_y)
{
    int64_t x0, x1, y0, y1, sx, sy;
    const uint64_t stride = (w + 1u) / 2u;
    const uint32_t *pal = &v->palette[pal_base(pal_bank)];

    if (v->fb_back == 0)
        return;
    if (w == 0u || h == 0u)
        return;
    if ((w & 1u) != 0u)
        return;

    video_clip_32(x, y, w, h, &x0, &x1, &y0, &y1);

    if (!video_src_ok(src_addr))
        v->stats.skipped_ops += (uint32_t)((x1 - x0) * (y1 - y0));

    for (sy = y0; sy < y1; sy++) {
        uint64_t row = (uint64_t)(sy - y);
        if (flip_y) row = h - 1u - row;
        for (sx = x0; sx < x1; sx++) {
            uint64_t col = (uint64_t)(sx - x);
            uint8_t byte, nib;
            if (flip_x) col = w - 1u - col;
            byte = video_fetch_byte(v, src_addr + row * stride + col / 2u);
            nib = ((col & 1u) != 0u) ? (uint8_t)(byte & 0x0Fu)
                                     : (uint8_t)(byte >> 4);
            v->stats.bytes_fetched++;
            if (nib != 0u)
                video_plot_32(v, sx, sy, pal[nib]);
        }
    }
    v->stats.bytes_fetched +=
        (uint32_t)(((uint64_t)(x1 - x0) * (uint64_t)(y1 - y0)) / 2u);
}

/* --- v0.4 compositor: SPRITE4 batch (bullet/particle blitter) ------------ *
 *
 * One command draws N 4-bit sprites from an instance table in guest RAM.
 * Each instance is 16 bytes:
 *   +0  int16_t x      draw X (world coords, camera subtracted)
 *   +2  int16_t y      draw Y
 *   +4  uint32_t addr  pointer to this sprite's 4-bit pixel data
 *   +8  uint8_t  w     width in pixels (must be even)
 *   +9  uint8_t  h     height in pixels
 *   +10 uint8_t  bank  palette bank (0 = use command's PAL_BANK)
 *   +11 uint8_t  flags bit0 hflip, bit1 vflip
 *   +12 uint8_t  alpha 0 = skip, >0 = draw (per-instance alpha later)
 *   +13..15 reserved
 *
 * This is the bullet/particle primitive: hundreds of bullets cost one FIFO
 * entry instead of one per sprite, keeping the 256-command frame budget
 * usable for dense patterns. */
static void video_blit_4bpp_batch(arcade1_video_t *v, uint64_t table_addr,
                                  uint32_t count, uint32_t stride,
                                  uint8_t def_bank,
                                  int flip_x, int flip_y)
{
    if (v->fb_back == 0 || count == 0u)
        return;
    if (stride < 16u)
        stride = 16u;

    int64_t cam_x = (int64_t)v->cam_x;
    int64_t cam_y = (int64_t)v->cam_y;
    uint64_t ram_end = (uint64_t)ARCADE1_RAM_BASE + (uint64_t)ARCADE1_RAM_SIZE;

    for (uint32_t i = 0; i < count; i++) {
        uint64_t ea = table_addr + (uint64_t)i * (uint64_t)stride;
        if (ea + 16u > ram_end) {
            v->stats.skipped_ops += 1u;
            continue;
        }
        uint8_t b[16];
        for (int k = 0; k < 16; k++)
            b[k] = v->ram[ea - ARCADE1_RAM_BASE + (uint64_t)k];

        int16_t sx = (int16_t)((uint16_t)b[0] | ((uint16_t)b[1] << 8));
        int16_t sy = (int16_t)((uint16_t)b[2] | ((uint16_t)b[3] << 8));
        uint64_t sheet_addr = (uint64_t)b[4] | ((uint64_t)b[5] << 8) |
                              ((uint64_t)b[6] << 16) | ((uint64_t)b[7] << 24);
        uint8_t w = b[8];
        uint8_t h = b[9];
        uint8_t bank = b[10];
        uint8_t flags = b[11];
        uint8_t alpha = b[12];

        if (bank == 0u)
            bank = def_bank;
        if (w == 0u || h == 0u || alpha == 0u)
            continue;
        if ((w & 1u) != 0u)
            continue;   /* width must be even */

        int hflip = ((flags & 1u) != 0u) || flip_x;
        int vflip = ((flags & 2u) != 0u) || flip_y;

        int64_t ox = (int64_t)sx - cam_x;
        int64_t oy = (int64_t)sy - cam_y;

        int64_t x0, x1, y0, y1;
        video_clip_32(ox, oy, (uint64_t)w, (uint64_t)h, &x0, &x1, &y0, &y1);

        const uint64_t istride = (uint64_t)(w + 1u) / 2u;
        const uint32_t pal_base_i = pal_base(bank);

        for (int64_t sy2 = y0; sy2 < y1; sy2++) {
            uint64_t row = (uint64_t)(sy2 - oy);
            if (vflip)
                row = (uint64_t)h - 1u - row;
            for (int64_t sx2 = x0; sx2 < x1; sx2++) {
                uint64_t col = (uint64_t)(sx2 - ox);
                uint8_t byte, nib;
                if (hflip)
                    col = (uint64_t)w - 1u - col;
                byte = video_fetch_byte(v, sheet_addr + row * istride + col / 2u);
                nib = ((col & 1u) != 0u) ? (uint8_t)(byte & 0x0Fu)
                                         : (uint8_t)(byte >> 4);
                v->stats.bytes_fetched++;
                if (nib != 0u)
                    video_plot_32(v, sx2, sy2,
                        v->palette[pal_base_i + (uint32_t)nib]);
            }
        }
        v->stats.bytes_fetched +=
            (uint32_t)(((uint64_t)(x1 - x0) * (uint64_t)(y1 - y0)) / 2u);
    }
    v->stats.cmds_sprite4_batch++;
    v->stats.commands++;
}

/* --- v0.5 compositor: 8-bit indexed sprites (M30) ----------------------- *
 *
 * One byte per pixel, row-major, any width. Pixel 0 is transparent; v 1..255
 * draws PALETTE[bank*256 + v] (v0.4 keeps the 4-bpp path at bank*16). The
 * optional global alpha 0..255 source-over blends the palette colour onto
 * the back buffer; 255 replaces it. Used by SPRITE8 (0xA) and the per-
 * instance path of SPRITE8_BATCH (0xC). */
static void video_blit_8bpp_32(arcade1_video_t *v, uint64_t src_addr,
                               int64_t x, int64_t y, uint64_t w, uint64_t h,
                               uint8_t pal_bank, int flip_x, int flip_y,
                               uint8_t global_alpha)
{
    int64_t x0, x1, y0, y1, sx, sy;
    const uint64_t stride = w;
    const uint32_t *pal = &v->palette[pal_base(pal_bank)];

    if (v->fb_back == 0 || w == 0u || h == 0u)
        return;
    video_clip_32(x, y, w, h, &x0, &x1, &y0, &y1);

    if (!video_src_ok(src_addr))
        v->stats.skipped_ops += (uint32_t)((x1 - x0) * (y1 - y0));

    for (sy = y0; sy < y1; sy++) {
        uint64_t row = (uint64_t)(sy - y);
        if (flip_y) row = h - 1u - row;
        for (sx = x0; sx < x1; sx++) {
            uint64_t col = (uint64_t)(sx - x);
            uint8_t px;
            if (flip_x) col = w - 1u - col;
            px = video_fetch_byte(v, src_addr + row * stride + col);
            v->stats.bytes_fetched++;
            if (px == 0u)
                continue;
            if (global_alpha == 255u)
                video_plot_32(v, sx, sy, pal[px]);
            else
                video_plot_32(v, sx, sy,
                    video_alpha_blend(pal[px],
                        v->fb_back[(uint64_t)sy * ARCADE1_WIDTH +
                                   (uint64_t)sx], global_alpha));
        }
    }
}

/* N 8-bit sprites from a 16-byte instance table in guest RAM. Same layout
 * as SPRITE4_BATCH; +10 bank 0 = use PAL_BANK, +12 alpha is a 0..255 global
 * multiplier (0 = skip). One FIFO entry draws the whole batch. */
static void video_blit_8bpp_batch(arcade1_video_t *v, uint64_t table_addr,
                                  uint32_t count, uint32_t stride,
                                  uint8_t def_bank, int flip_x, int flip_y)
{
    if (v->fb_back == 0 || count == 0u)
        return;
    if (stride < 16u)
        stride = 16u;

    int64_t cam_x = (int64_t)v->cam_x;
    int64_t cam_y = (int64_t)v->cam_y;
    uint64_t ram_end = (uint64_t)ARCADE1_RAM_BASE + (uint64_t)ARCADE1_RAM_SIZE;

    for (uint32_t i = 0; i < count; i++) {
        uint64_t ea = table_addr + (uint64_t)i * (uint64_t)stride;
        if (ea + 16u > ram_end) {
            v->stats.skipped_ops += 1u;
            continue;
        }
        uint8_t b[16];
        for (int k = 0; k < 16; k++)
            b[k] = v->ram[ea - ARCADE1_RAM_BASE + (uint64_t)k];

        int16_t sx = (int16_t)((uint16_t)b[0] | ((uint16_t)b[1] << 8));
        int16_t sy = (int16_t)((uint16_t)b[2] | ((uint16_t)b[3] << 8));
        uint64_t sheet_addr = (uint64_t)b[4] | ((uint64_t)b[5] << 8) |
                              ((uint64_t)b[6] << 16) | ((uint64_t)b[7] << 24);
        uint8_t w = b[8];
        uint8_t h = b[9];
        uint8_t bank = b[10];
        uint8_t flags = b[11];
        uint8_t alpha = b[12];

        if (bank == 0u)
            bank = def_bank;
        bank &= 0x0Fu;
        if (w == 0u || h == 0u || alpha == 0u)
            continue;

        int hflip = ((flags & 1u) != 0u) || flip_x;
        int vflip = ((flags & 2u) != 0u) || flip_y;

        video_blit_8bpp_32(v, sheet_addr,
            (int64_t)sx - cam_x, (int64_t)sy - cam_y, w, h, bank,
            hflip, vflip, alpha);
    }
    v->stats.cmds_sprite8_batch++;
    v->stats.commands++;
}

/* --- v0.5 compositor: 32-bit RGBA sprites (M30) -------------------------- *
 * Four bytes per pixel in memory order R,G,B,A, row-major, any width. Alpha
 * 0 is transparent, 255 opaque; intermediate values source-over blend onto
 * the back buffer. The optional global alpha multiplies the per-pixel alpha
 * (0 = skip, 255 = no change). Used by SPRITE_RGBA (0xB) and the per-
 * instance path of SPRITE_RGBA_BATCH (0xD). */
static void video_blit_rgba_32(arcade1_video_t *v, uint64_t src_addr,
                               int64_t x, int64_t y, uint64_t w, uint64_t h,
                               int flip_x, int flip_y, uint8_t global_alpha)
{
    int64_t x0, x1, y0, y1, sx, sy;
    const uint64_t stride = w * 4u;

    if (v->fb_back == 0 || w == 0u || h == 0u)
        return;
    video_clip_32(x, y, w, h, &x0, &x1, &y0, &y1);

    if (!video_src_ok(src_addr))
        v->stats.skipped_ops += (uint32_t)((x1 - x0) * (y1 - y0));

    for (sy = y0; sy < y1; sy++) {
        uint64_t row = (uint64_t)(sy - y);
        if (flip_y) row = h - 1u - row;
        for (sx = x0; sx < x1; sx++) {
            uint64_t col = (uint64_t)(sx - x);
            if (flip_x) col = w - 1u - col;
            const uint64_t pa = src_addr + row * stride + col * 4u;
            uint8_t r = video_fetch_byte(v, pa + 0u);
            uint8_t g = video_fetch_byte(v, pa + 1u);
            uint8_t b = video_fetch_byte(v, pa + 2u);
            uint8_t a = video_fetch_byte(v, pa + 3u);
            uint8_t aa = (uint8_t)((unsigned)a * global_alpha / 255u);
            uint32_t src, dst;
            uint64_t pix;

            v->stats.bytes_fetched += 4u;
            if (aa == 0u)
                continue;
            src = pack_xrgb8888(r, g, b);
            pix = (uint64_t)sy * ARCADE1_WIDTH + (uint64_t)sx;
            dst = v->fb_back[pix];
            v->fb_back[pix] = (aa == 255u) ? src
                                           : video_alpha_blend(src, dst, aa);
            v->stats.pixels_written++;
        }
    }
}

/* N RGBA sprites from a 16-byte instance table in guest RAM. +12 alpha is
 * a 0..255 global multiplier applied to each pixel's alpha (0 = skip).
 * One FIFO entry draws the whole batch. */
static void video_blit_rgba_batch(arcade1_video_t *v, uint64_t table_addr,
                                  uint32_t count, uint32_t stride,
                                  int flip_x, int flip_y)
{
    if (v->fb_back == 0 || count == 0u)
        return;
    if (stride < 16u)
        stride = 16u;

    int64_t cam_x = (int64_t)v->cam_x;
    int64_t cam_y = (int64_t)v->cam_y;
    uint64_t ram_end = (uint64_t)ARCADE1_RAM_BASE + (uint64_t)ARCADE1_RAM_SIZE;

    for (uint32_t i = 0; i < count; i++) {
        uint64_t ea = table_addr + (uint64_t)i * (uint64_t)stride;
        if (ea + 16u > ram_end) {
            v->stats.skipped_ops += 1u;
            continue;
        }
        uint8_t b[16];
        for (int k = 0; k < 16; k++)
            b[k] = v->ram[ea - ARCADE1_RAM_BASE + (uint64_t)k];

        int16_t sx = (int16_t)((uint16_t)b[0] | ((uint16_t)b[1] << 8));
        int16_t sy = (int16_t)((uint16_t)b[2] | ((uint16_t)b[3] << 8));
        uint64_t sheet_addr = (uint64_t)b[4] | ((uint64_t)b[5] << 8) |
                              ((uint64_t)b[6] << 16) | ((uint64_t)b[7] << 24);
        uint8_t w = b[8];
        uint8_t h = b[9];
        uint8_t flags = b[11];
        uint8_t alpha = b[12];

        if (w == 0u || h == 0u || alpha == 0u)
            continue;

        int hflip = ((flags & 1u) != 0u) || flip_x;
        int vflip = ((flags & 2u) != 0u) || flip_y;

        video_blit_rgba_32(v, sheet_addr,
            (int64_t)sx - cam_x, (int64_t)sy - cam_y, w, h,
            hflip, vflip, alpha);
    }
    v->stats.cmds_sprite_rgba_batch++;
    v->stats.commands++;
}

/* --- v0.4 compositor: command FIFO ------------------------------------- */

static void video_fifo_push(arcade1_video_t *v, uint32_t cmd)
{
    if (v->fifo_count >= ARCADE1_VIDEO_FIFO_DEPTH)
        return;   /* FIFO full: drop (status flag set by reader) */
    arcade1_fifo_entry_t *e = &v->fifo[v->fifo_head];
    /* Snapshot every parameter register the drain's blitters read, so each
     * queued command executes with the geometry it was issued with, not the
     * last command's. */
    e->cmd     = cmd;
    e->x       = v->x;
    e->y       = v->y;
    e->w       = v->w;
    e->h       = v->h;
    e->addr    = v->addr;
    e->color   = v->color;
    e->pal_bank = v->pal_bank;
    e->flags   = v->flags;
    e->map_addr = v->map_addr;
    e->tile_addr = v->tile_addr;
    e->cols    = v->cols;
    e->rows    = v->rows;
    e->cam_x   = v->cam_x;
    e->cam_y   = v->cam_y;
    v->fifo_head = (v->fifo_head + 1u) & (ARCADE1_VIDEO_FIFO_DEPTH - 1u);
    v->fifo_count++;
}

static arcade1_fifo_entry_t video_fifo_pop(arcade1_video_t *v)
{
    arcade1_fifo_entry_t empty;
    memset(&empty, 0, sizeof empty);
    empty.cmd = 0xFFFFFFFFu;   /* empty sentinel */
    if (v->fifo_count == 0u)
        return empty;
    arcade1_fifo_entry_t e = v->fifo[v->fifo_tail];
    v->fifo_tail = (v->fifo_tail + 1u) & (ARCADE1_VIDEO_FIFO_DEPTH - 1u);
    v->fifo_count--;
    return e;
}

/* Drain the FIFO into the back buffer (layer 0). Executes each queued
 * command exactly as the legacy path would, but into fb_back (XRGB8888). */
void arcade1_video_drain_fifo(arcade1_video_t *v)
{
    while (v->fifo_count > 0u) {
        arcade1_fifo_entry_t e = video_fifo_pop(v);
        uint32_t cmd = e.cmd;

        /* Restore this command's snapped register set so the blitters below
         * (which read v->*) execute with this command's own geometry. */
        v->x       = e.x;
        v->y       = e.y;
        v->w       = e.w;
        v->h       = e.h;
        v->addr    = e.addr;
        v->color   = e.color;
        v->pal_bank = (uint8_t)e.pal_bank;
        v->flags   = (uint8_t)e.flags;
        v->map_addr = e.map_addr;
        v->tile_addr = e.tile_addr;
        v->cols    = e.cols;
        v->rows    = e.rows;
        v->cam_x   = e.cam_x;
        v->cam_y   = e.cam_y;

        switch (cmd) {
        case ARCADE1_VIDEO_CMD_CLEAR:     video_clear_32(v);     break;
        case ARCADE1_VIDEO_CMD_SET_PIXEL: {
            int64_t x = (int32_t)v->x, y = (int32_t)v->y;
            if (x >= 0 && x < (int64_t)ARCADE1_WIDTH &&
                y >= 0 && y < (int64_t)ARCADE1_HEIGHT)
                video_plot_32(v, x, y,
                    pack_xrgb8888(
                        (unsigned)((v->color >> 11) & 0x1Fu) * 255u / 31u,
                        (unsigned)((v->color >> 5)  & 0x3Fu) * 255u / 63u,
                        (unsigned)(v->color & 0x1Fu) * 255u / 31u));
            v->stats.cmds_set_pixel++;
            v->stats.commands++;
            break;
        }
        case ARCADE1_VIDEO_CMD_FILL:      video_fill_32(v);      break;
        case ARCADE1_VIDEO_CMD_SPRITE:    video_blit_1bpp_32(v, v->addr,
            (int32_t)v->x - (int32_t)v->cam_x,
            (int32_t)v->y - (int32_t)v->cam_y, v->w, v->h, (uint16_t)v->color);
            v->stats.cmds_sprite++;
            v->stats.commands++;
            break;
        case ARCADE1_VIDEO_CMD_TILEMAP:   /* handled inline below */ break;
        case ARCADE1_VIDEO_CMD_SPRITE4:   video_blit_4bpp_32(v, v->addr,
            (int32_t)v->x - (int32_t)v->cam_x,
            (int32_t)v->y - (int32_t)v->cam_y, v->w, v->h, v->pal_bank,
            (v->flags & 1u) != 0u, (v->flags & 2u) != 0u);
            v->stats.cmds_sprite4++;
            v->stats.commands++;
            break;
        case ARCADE1_VIDEO_CMD_SPRITE4_BATCH:  video_blit_4bpp_batch(v,
            v->addr, v->x, v->y, v->pal_bank & 0xFFu,
            (v->flags & 1u) != 0u, (v->flags & 2u) != 0u);
            break;
        case ARCADE1_VIDEO_CMD_SPRITE8:     video_blit_8bpp_32(v,
            v->addr, (int32_t)v->x - (int32_t)v->cam_x,
            (int32_t)v->y - (int32_t)v->cam_y, v->w, v->h, v->pal_bank,
            (v->flags & 1u) != 0u, (v->flags & 2u) != 0u, 255u);
            v->stats.cmds_sprite8++;
            v->stats.commands++;
            break;
        case ARCADE1_VIDEO_CMD_SPRITE_RGBA: video_blit_rgba_32(v,
            v->addr, (int32_t)v->x - (int32_t)v->cam_x,
            (int32_t)v->y - (int32_t)v->cam_y, v->w, v->h,
            (v->flags & 1u) != 0u, (v->flags & 2u) != 0u, 255u);
            v->stats.cmds_sprite_rgba++;
            v->stats.commands++;
            break;
        case ARCADE1_VIDEO_CMD_SPRITE8_BATCH:
            video_blit_8bpp_batch(v, v->addr, v->x, v->y,
                v->pal_bank & 0xFFu,
                (v->flags & 1u) != 0u, (v->flags & 2u) != 0u);
            break;
        case ARCADE1_VIDEO_CMD_SPRITE_RGBA_BATCH:
            video_blit_rgba_batch(v, v->addr, v->x, v->y,
                (v->flags & 1u) != 0u, (v->flags & 2u) != 0u);
            break;
        case ARCADE1_VIDEO_CMD_TILEMAP4:  /* handled inline below */ break;
        case ARCADE1_VIDEO_CMD_BITMAP_LAYERS:
            video_composite_bitmap_pass(v, 0, v->fb_back);
            break;
        case ARCADE1_VIDEO_CMD_PRESENT:   /* no-op in drain (PRESENT ends) */ break;
        default:                          break;   /* ignored */
        }
    }
}

/* --- v0.4 compositor: OAM sprite table --------------------------------- */

/* --- v0.4 compositor: layer compositing --------------------------------- */

/* Composite all enabled layers from fb_back onto fb_front, then swap.
 * Layer 0 is the back buffer itself (commands already drawn there).
 * Layers 1-3 draw their OAM sprites on top with alpha + scroll. */
void arcade1_video_composite(arcade1_video_t *v)
{
    if (v->fb_back == 0 || v->fb_front == 0)
        return;

    /* Start: copy back buffer (layer 0) to front. */
    for (uint64_t i = 0; i < (uint64_t)ARCADE1_WIDTH * ARCADE1_HEIGHT; i++)
        v->fb_front[i] = v->fb_back[i];

    /* Composite layers 1-3 in priority order (highest priority drawn last
     * = on top). Simple bubble: draw layer 1, then 2, then 3. */
    for (int layer = 1; layer < 4; layer++) {
        if ((v->layer_ctrl[layer] & ARCADE1_LAYER_CTRL_ENABLE) == 0u)
            continue;
        if ((v->layer_ctrl[layer] & ARCADE1_LAYER_CTRL_BITMAP) != 0u)
            continue;
        uint8_t a = (uint8_t)v->layer_alpha[layer];
        if (a == 0u)
            continue;

        /* Draw this layer's OAM sprites into a temp buffer, then alpha-blend
         * the whole layer onto front. We do it pixel-by-pixel instead. */
        int64_t lx = v->layer_xoff[layer];
        int64_t ly = v->layer_yoff[layer];

        /* Temporarily apply layer scroll to OAM drawing by drawing sprites
         * shifted, then blending each pixel onto front. */
        if (v->oam_addr != 0u && v->oam_count != 0u &&
            v->oam_addr + (uint64_t)v->oam_count * 16u <=
                (uint64_t)ARCADE1_RAM_BASE + (uint64_t)ARCADE1_RAM_SIZE) {
            for (uint32_t i = 0; i < v->oam_count; i++) {
                uint64_t entry_addr = (uint64_t)v->oam_addr + (uint64_t)i * 16u;
                uint8_t b[16];
                for (int k = 0; k < 16; k++)
                    b[k] = v->ram[entry_addr - ARCADE1_RAM_BASE + (uint64_t)k];

                int16_t sx = (int16_t)((uint16_t)b[0] | ((uint16_t)b[1] << 8));
                int16_t sy = (int16_t)((uint16_t)b[2] | ((uint16_t)b[3] << 8));
                uint16_t tile = (uint16_t)(b[4] | (b[5] << 8));
                uint16_t pal = (uint16_t)(b[6] | (b[7] << 8));
                uint16_t fl = (uint16_t)(b[8] | (b[9] << 8));

                int sprite_layer = (int)((fl >> 2) & 3u);
                if (sprite_layer != layer)
                    continue;

                int hflip = (fl & ARCADE1_OAM_FLAG_HFLIP) != 0u;
                int vflip = (fl & ARCADE1_OAM_FLAG_VFLIP) != 0u;
                int alpha = (int)((fl >> 4) & 0xFu);
                uint8_t a8 = (uint8_t)((alpha * 255u) / 15u);
                /* Combine per-sprite alpha with layer alpha. */
                a8 = (uint8_t)((unsigned)a8 * a / 255u);

                if (v->w == 0 || v->h == 0)
                    continue;

                int64_t ox = (int64_t)sx + lx;
                int64_t oy = (int64_t)sy + ly;

                int64_t x0, x1, y0, y1;
                video_clip_32(ox, oy, (uint64_t)v->w, (uint64_t)v->h, &x0, &x1, &y0, &y1);

                uint64_t tile_bytes = (uint64_t)v->h * (((uint64_t)v->w + 7u) / 8u);
                uint64_t src_addr = (uint64_t)v->tile_addr + (uint64_t)tile * tile_bytes;

                for (int64_t sy2 = y0; sy2 < y1; sy2++) {
                    const uint64_t row = (uint64_t)(sy2 - oy);
                    for (int64_t sx2 = x0; sx2 < x1; sx2++) {
                        const uint64_t col = (uint64_t)(sx2 - ox);
                        const uint64_t byte_addr = src_addr +
                            row * ((v->w + 7u) / 8u) + col / 8u;
                        const uint8_t bits = video_fetch_byte(v, byte_addr);
                        v->stats.bytes_fetched++;
                        int bitcol = (int)(col & 7u);
                        if (hflip) bitcol = 7 - bitcol;
                        int bitrow = (int)(row & 7u);
                        if (vflip) bitrow = 7 - bitrow;
                        if ((bits & (uint8_t)(0x80u >> bitcol)) != 0u) {
                            uint64_t pix = (uint64_t)sy2 * ARCADE1_WIDTH + (uint64_t)sx2;
                            uint32_t dst = v->fb_front[pix];
                            uint32_t src = pack_xrgb8888(
                                (unsigned)((pal >> 11) & 0x1Fu) * 255u / 31u,
                                (unsigned)((pal >> 5)  & 0x3Fu) * 255u / 63u,
                                (unsigned)(pal & 0x1Fu) * 255u / 31u);
                            v->fb_front[pix] = video_alpha_blend(src, dst, a8);
                        }
                    }
                }
            }
        }
    }

    /* v0.6 overlay bitmap pass: over immediate sprites and OAM, before swap. */
    video_composite_bitmap_pass(v, 1, v->fb_back);

    /* Swap front/back. */
    uint32_t *tmp = v->fb_front;
    v->fb_front = v->fb_back;
    v->fb_back = tmp;
}

/* Convert the front buffer (XRGB8888) to the scanout framebuffer (RGB565). */
void arcade1_video_convert_to_rgb565(arcade1_video_t *v)
{
    if (v->fb_front == 0 || v->framebuffer == 0)
        return;
    for (uint64_t y = 0; y < (uint64_t)ARCADE1_HEIGHT; y++) {
        for (uint64_t x = 0; x < (uint64_t)ARCADE1_WIDTH; x++) {
            uint32_t c = v->fb_front[y * ARCADE1_WIDTH + x];
            uint16_t r5 = (uint16_t)((xr_get_r(c) * 31u) / 255u);
            uint16_t g6 = (uint16_t)((xr_get_g(c) * 63u) / 255u);
            uint16_t b5 = (uint16_t)((xr_get_b(c) * 31u) / 255u);
            v->framebuffer[y * ARCADE1_WIDTH + x] =
                (uint16_t)((r5 << 11) | (g6 << 5) | b5);
        }
    }
}

/* --- B2: command recording (host-side; inspect only) ---------------------- */

int arcade1_video_record_start(arcade1_video_t *v)
{
    if (v->rec != NULL || v->owner != NULL)
        return 0;                        /* already recording: harmless no-op */
    v->rec   = malloc(ARCADE1_VIDEO_REC_MAX * sizeof *v->rec);
    v->owner = calloc((size_t)ARCADE1_FB_PHYS, sizeof *v->owner);
    if (v->rec == NULL || v->owner == NULL) {
        free(v->rec);
        free(v->owner);
        v->rec = NULL;
        v->owner = NULL;
        return 1;                        /* nothing half-allocated            */
    }
    v->rec_count  = 0;
    v->rec_cur_id = 0;
    return 0;
}

void arcade1_video_record_stop(arcade1_video_t *v)
{
    free(v->rec);
    free(v->owner);
    v->rec = NULL;
    v->owner = NULL;
    v->rec_count = 0;
    v->rec_cur_id = 0;
}

/* Open the record for `cmd` before it executes: snapshot the registers, the
 * geometry source and the PC of the issuing store, and prime the pixel-stamp
 * id. NULL for an ignored (unknown) command, or once the 4096 cap is reached
 * — the command then executes unrecorded and stamps id 0. */
static arcade1_video_cmd_t *video_rec_begin(arcade1_video_t *v, uint32_t cmd,
                                            uint32_t *px0, uint32_t *oob0)
{
    arcade1_video_cmd_t *r;

    switch (cmd) {
    case ARCADE1_VIDEO_CMD_CLEAR:    case ARCADE1_VIDEO_CMD_SET_PIXEL:
    case ARCADE1_VIDEO_CMD_PRESENT:  case ARCADE1_VIDEO_CMD_FILL:
    case ARCADE1_VIDEO_CMD_SPRITE:   case ARCADE1_VIDEO_CMD_TILEMAP:
    case ARCADE1_VIDEO_CMD_SPRITE4:  case ARCADE1_VIDEO_CMD_TILEMAP4:
    case ARCADE1_VIDEO_CMD_SPRITE8:  case ARCADE1_VIDEO_CMD_SPRITE_RGBA:
    case ARCADE1_VIDEO_CMD_BITMAP_LAYERS:
        break;
    default:
        return NULL;                   /* unknown command: ignored, no record */
    }
    if (v->rec_count >= ARCADE1_VIDEO_REC_MAX) {
        v->rec_cur_id = 0;
        return NULL;
    }
    r = &v->rec[v->rec_count];
    v->rec_count++;
    v->rec_cur_id = v->rec_count;       /* 1-based: 0 in the owner buffer
                                         * means "never written / over cap"  */
    r->id     = (uint16_t)v->rec_cur_id;
    r->type   = (uint8_t)cmd;
    r->flags  = v->flags;
    r->x      = (int32_t)v->x;
    r->y      = (int32_t)v->y;
    r->w      = v->w;
    r->h      = v->h;
    switch (cmd) {
    case ARCADE1_VIDEO_CMD_SPRITE:
    case ARCADE1_VIDEO_CMD_SPRITE4:    r->addr = v->addr;        break;
    case ARCADE1_VIDEO_CMD_TILEMAP:
    case ARCADE1_VIDEO_CMD_TILEMAP4:   r->addr = v->map_addr;    break;
    default:                           r->addr = 0u;             break;
    }
    r->camera = (v->cam_x & 0xFFFFu) | ((v->cam_y & 0xFFFFu) << 16);
    r->pc = (v->store_pc != NULL) ? *v->store_pc : 0u;
    r->px_written = 0;
    r->clipped = 0;
    r->oob = 0;
    *px0 = v->stats.pixels_written;
    *oob0 = v->stats.skipped_ops;
    return r;
}

/* Close the record after execution: the two stats deltas, plus the clipped
 * verdict recomputed for the command's geometry exactly as the drawing paths
 * clip it. Recording-only work — none of this runs when disabled. */
static void video_rec_end(arcade1_video_t *v, arcade1_video_cmd_t *r,
                          uint32_t px0, uint32_t oob0)
{
    int64_t x0, x1, y0, y1;

    r->px_written = v->stats.pixels_written - px0;
    r->oob = v->stats.skipped_ops - oob0;

    switch (r->type) {
    case ARCADE1_VIDEO_CMD_SET_PIXEL:
        r->clipped = !((uint32_t)r->x < (uint32_t)ARCADE1_WIDTH &&
                       (uint32_t)r->y < (uint32_t)ARCADE1_HEIGHT);
        break;
    case ARCADE1_VIDEO_CMD_FILL:
        video_clip((int32_t)r->x, (int32_t)r->y, r->w, r->h,
                   &x0, &x1, &y0, &y1);
        r->clipped = (x0 != (int32_t)r->x) || (y0 != (int32_t)r->y) ||
                     (x1 != (int64_t)(int32_t)r->x + (int64_t)r->w) ||
                     (y1 != (int64_t)(int32_t)r->y + (int64_t)r->h);
        break;
    case ARCADE1_VIDEO_CMD_SPRITE:
    case ARCADE1_VIDEO_CMD_SPRITE4:
    case ARCADE1_VIDEO_CMD_SPRITE8:
    case ARCADE1_VIDEO_CMD_SPRITE_RGBA: {
        const int64_t ox =
            (int64_t)(int32_t)r->x - (int64_t)(int32_t)v->cam_x;
        const int64_t oy =
            (int64_t)(int32_t)r->y - (int64_t)(int32_t)v->cam_y;

        video_clip(ox, oy, r->w, r->h, &x0, &x1, &y0, &y1);
        r->clipped = (x0 != ox) || (y0 != oy) ||
                     (x1 != ox + (int64_t)r->w) ||
                     (y1 != oy + (int64_t)r->h);
        break;
    }
    case ARCADE1_VIDEO_CMD_TILEMAP:
    case ARCADE1_VIDEO_CMD_TILEMAP4: {
        const int64_t ox =
            (int64_t)(int32_t)r->x - (int64_t)(int32_t)v->cam_x;
        const int64_t oy =
            (int64_t)(int32_t)r->y - (int64_t)(int32_t)v->cam_y;
        const int64_t gw = (int64_t)r->w * (int64_t)v->cols;
        const int64_t gh = (int64_t)r->h * (int64_t)v->rows;

        video_clip(ox, oy, gw, gh, &x0, &x1, &y0, &y1);
        r->clipped = (x0 != ox) || (y0 != oy) ||
                     (x1 != ox + gw) || (y1 != oy + gh);
        break;
    }
    default:
        break;   /* CLEAR covers the whole screen, PRESENT draws nothing */
    }
}

/* --- MMIO handlers (ctx is the arcade1_video_t*) -------------------------- */

uint32_t arcade1_video_mmio_read(void *ctx, uint32_t offset)
{
    const arcade1_video_t *v = ctx;

    switch (offset) {
    case ARCADE1_VIDEO_REG_X:      return v->x;
    case ARCADE1_VIDEO_REG_Y:      return v->y;
    case ARCADE1_VIDEO_REG_COLOR:  return v->color;
    case ARCADE1_VIDEO_REG_STATUS: return v->presents;
    case ARCADE1_VIDEO_REG_ADDR:   return v->addr;
    case ARCADE1_VIDEO_REG_W:      return v->w;
    case ARCADE1_VIDEO_REG_H:      return v->h;
    case ARCADE1_VIDEO_REG_MAP_ADDR:  return v->map_addr;
    case ARCADE1_VIDEO_REG_TILE_ADDR: return v->tile_addr;
    case ARCADE1_VIDEO_REG_COLS:      return v->cols;
    case ARCADE1_VIDEO_REG_ROWS:      return v->rows;
    case ARCADE1_VIDEO_REG_CAM_X:     return v->cam_x;
    case ARCADE1_VIDEO_REG_CAM_Y:     return v->cam_y;
    case ARCADE1_VIDEO_REG_PAL_INDEX: return v->pal_index;
    case ARCADE1_VIDEO_REG_PAL_DATA:
        return v->palette[v->pal_index];   /* read entry, no auto-increment */
    case ARCADE1_VIDEO_REG_PAL_BANK:  return v->pal_bank;
    case ARCADE1_VIDEO_REG_FLAGS:     return v->flags;
    case ARCADE1_VIDEO_REG_VIDEO_MODE: return v->video_mode;
    case ARCADE1_VIDEO_REG_LAYER_BASE(0):  return v->layer_base[0];
    case ARCADE1_VIDEO_REG_LAYER_XOFF(0):  return (uint32_t)v->layer_xoff[0];
    case ARCADE1_VIDEO_REG_LAYER_YOFF(0):  return (uint32_t)v->layer_yoff[0];
    case ARCADE1_VIDEO_REG_LAYER_ALPHA(0): return v->layer_alpha[0];
    case ARCADE1_VIDEO_REG_LAYER_CTRL(0):  return v->layer_ctrl[0];
    case ARCADE1_VIDEO_REG_LAYER_BASE(1):  return v->layer_base[1];
    case ARCADE1_VIDEO_REG_LAYER_XOFF(1):  return (uint32_t)v->layer_xoff[1];
    case ARCADE1_VIDEO_REG_LAYER_YOFF(1):  return (uint32_t)v->layer_yoff[1];
    case ARCADE1_VIDEO_REG_LAYER_ALPHA(1): return v->layer_alpha[1];
    case ARCADE1_VIDEO_REG_LAYER_CTRL(1):  return v->layer_ctrl[1];
    case ARCADE1_VIDEO_REG_LAYER_BASE(2):  return v->layer_base[2];
    case ARCADE1_VIDEO_REG_LAYER_XOFF(2):  return (uint32_t)v->layer_xoff[2];
    case ARCADE1_VIDEO_REG_LAYER_YOFF(2):  return (uint32_t)v->layer_yoff[2];
    case ARCADE1_VIDEO_REG_LAYER_ALPHA(2): return v->layer_alpha[2];
    case ARCADE1_VIDEO_REG_LAYER_CTRL(2):  return v->layer_ctrl[2];
    case ARCADE1_VIDEO_REG_LAYER_BASE(3):  return v->layer_base[3];
    case ARCADE1_VIDEO_REG_LAYER_XOFF(3):  return (uint32_t)v->layer_xoff[3];
    case ARCADE1_VIDEO_REG_LAYER_YOFF(3):  return (uint32_t)v->layer_yoff[3];
    case ARCADE1_VIDEO_REG_LAYER_ALPHA(3): return v->layer_alpha[3];
    case ARCADE1_VIDEO_REG_LAYER_CTRL(3):  return v->layer_ctrl[3];
    case ARCADE1_VIDEO_REG_OAM_ADDR:   return v->oam_addr;
    case ARCADE1_VIDEO_REG_OAM_COUNT:  return v->oam_count;
    case ARCADE1_VIDEO_REG_VIDEO_STAT: {
        uint32_t stat = 0u;
        if (v->fifo_count >= 256u)   stat |= ARCADE1_VIDEO_STAT_FIFO_FULL;
        if (v->fifo_count == 0u)     stat |= ARCADE1_VIDEO_STAT_FIFO_EMPTY;
        return stat;
    }
    default:                       return 0u;
    }
}

void arcade1_video_mmio_write(void *ctx, uint32_t offset, uint32_t value)
{
    arcade1_video_t *v = ctx;

    switch (offset) {
    case ARCADE1_VIDEO_REG_X:
        v->x = value;
        return;
    case ARCADE1_VIDEO_REG_Y:
        v->y = value;
        return;
    case ARCADE1_VIDEO_REG_COLOR:
        /* RGB565 is 16 bits. A 24-bit literal (0xE8C0A0) is truncated to
         * its low 16 bits — the draw is exactly as it always was, but the
         * mistake is now countable (ROADMAP_V4 card 4.4). */
        if (value & 0xFFFF0000u)
            v->stats.color_trunc++;
        v->color = value & 0xFFFFu;   /* RGB565 is 16 bits */
        return;
    case ARCADE1_VIDEO_REG_ADDR:
        v->addr = value;              /* SPRITE image source (ROM or RAM) */
        return;
    case ARCADE1_VIDEO_REG_W:
        v->w = value;                 /* FILL/SPRITE width, TILEMAP tile w */
        return;
    case ARCADE1_VIDEO_REG_H:
        v->h = value;                 /* FILL/SPRITE height, TILEMAP tile h */
        return;
    case ARCADE1_VIDEO_REG_MAP_ADDR:
        v->map_addr = value;          /* TILEMAP cell array (ROM or RAM)   */
        return;
    case ARCADE1_VIDEO_REG_TILE_ADDR:
        v->tile_addr = value;         /* TILEMAP tile-set image (ROM/RAM)  */
        return;
    case ARCADE1_VIDEO_REG_COLS:
        v->cols = value;              /* TILEMAP grid width in cells       */
        return;
    case ARCADE1_VIDEO_REG_ROWS:
        v->rows = value;              /* TILEMAP grid height in cells      */
        return;
    case ARCADE1_VIDEO_REG_CAM_X:
        v->cam_x = value;             /* camera X; SPRITE/TILEMAP subtract */
        return;
    case ARCADE1_VIDEO_REG_CAM_Y:
        v->cam_y = value;             /* camera Y; SPRITE/TILEMAP subtract */
        return;
    case ARCADE1_VIDEO_REG_PAL_INDEX:
#ifdef ARCADE1_V05
        v->pal_index = value & 0xFFFu;      /* 12-bit: 4096 entries */
#else
        v->pal_index = value & 0xFFu;       /* 8-bit: 256 entries  */
#endif
        return;
    case ARCADE1_VIDEO_REG_PAL_DATA:
        v->palette[v->pal_index] = value;
#ifdef ARCADE1_V05
        v->pal_index = (v->pal_index + 1u) & 0xFFFu;
#else
        v->pal_index = (v->pal_index + 1u) & 0xFFu;
#endif
        return;
    case ARCADE1_VIDEO_REG_PAL_BANK:
        v->pal_bank = (uint8_t)(value & 0x0Fu);   /* 16 banks of 16 colours */
        return;
    case ARCADE1_VIDEO_REG_FLAGS:
        v->flags = (uint8_t)(value & 0x03u);      /* bit0 flipX, bit1 flipY */
        return;
    case ARCADE1_VIDEO_REG_VIDEO_MODE:
#ifdef ARCADE1_V05
        v->video_mode = value & 0x3u;      /* compositor + v0.5 */
#else
        v->video_mode = value & 0x1u;      /* compositor mode   */
#endif
        return;
    case ARCADE1_VIDEO_REG_LAYER_BASE(0):  v->layer_base[0]  = value; return;
    case ARCADE1_VIDEO_REG_LAYER_XOFF(0):  v->layer_xoff[0]  = (int32_t)value; return;
    case ARCADE1_VIDEO_REG_LAYER_YOFF(0):  v->layer_yoff[0]  = (int32_t)value; return;
    case ARCADE1_VIDEO_REG_LAYER_ALPHA(0): v->layer_alpha[0] = value & 0xFFu; return;
    case ARCADE1_VIDEO_REG_LAYER_CTRL(0):
        v->layer_ctrl[0] = video_v06_active(v)
            ? value & 0x3Fu : value & 0x0Fu;
        return;
    case ARCADE1_VIDEO_REG_LAYER_BASE(1):  v->layer_base[1]  = value; return;
    case ARCADE1_VIDEO_REG_LAYER_XOFF(1):  v->layer_xoff[1]  = (int32_t)value; return;
    case ARCADE1_VIDEO_REG_LAYER_YOFF(1):  v->layer_yoff[1]  = (int32_t)value; return;
    case ARCADE1_VIDEO_REG_LAYER_ALPHA(1): v->layer_alpha[1] = value & 0xFFu; return;
    case ARCADE1_VIDEO_REG_LAYER_CTRL(1):
        v->layer_ctrl[1] = video_v06_active(v)
            ? value & 0x3Fu : value & 0x0Fu;
        return;
    case ARCADE1_VIDEO_REG_LAYER_BASE(2):  v->layer_base[2]  = value; return;
    case ARCADE1_VIDEO_REG_LAYER_XOFF(2):  v->layer_xoff[2]  = (int32_t)value; return;
    case ARCADE1_VIDEO_REG_LAYER_YOFF(2):  v->layer_yoff[2]  = (int32_t)value; return;
    case ARCADE1_VIDEO_REG_LAYER_ALPHA(2): v->layer_alpha[2] = value & 0xFFu; return;
    case ARCADE1_VIDEO_REG_LAYER_CTRL(2):
        v->layer_ctrl[2] = video_v06_active(v)
            ? value & 0x3Fu : value & 0x0Fu;
        return;
    case ARCADE1_VIDEO_REG_LAYER_BASE(3):  v->layer_base[3]  = value; return;
    case ARCADE1_VIDEO_REG_LAYER_XOFF(3):  v->layer_xoff[3]  = (int32_t)value; return;
    case ARCADE1_VIDEO_REG_LAYER_YOFF(3):  v->layer_yoff[3]  = (int32_t)value; return;
    case ARCADE1_VIDEO_REG_LAYER_ALPHA(3): v->layer_alpha[3] = value & 0xFFu; return;
    case ARCADE1_VIDEO_REG_LAYER_CTRL(3):
        v->layer_ctrl[3] = video_v06_active(v)
            ? value & 0x3Fu : value & 0x0Fu;
        return;
    case ARCADE1_VIDEO_REG_OAM_ADDR:   v->oam_addr = value; return;
    case ARCADE1_VIDEO_REG_OAM_COUNT:  v->oam_count = value & 0xFFu; return;
    case ARCADE1_VIDEO_REG_VIDEO_FIFO:
        if ((v->video_mode & ARCADE1_VIDEO_MODE_COMPOSITOR) != 0u)
            video_fifo_push(v, value);
        return;
    case ARCADE1_VIDEO_REG_CMD:
    {
        arcade1_video_cmd_t *rec = NULL;
        uint32_t px0 = 0, oob0 = 0;

        /* B2: when nobody is recording, v->rec is NULL and this is one
         * predicted branch. */
        if (v->rec != NULL)
            rec = video_rec_begin(v, value, &px0, &oob0);

        if ((v->video_mode & ARCADE1_VIDEO_MODE_COMPOSITOR) != 0u) {
            /* Compositor mode: push to FIFO instead of executing synchronously.
             * PRESENT is special: it drains the FIFO, composites, and swaps. */
            if (value == ARCADE1_VIDEO_CMD_PRESENT) {
                video_present(v);
            } else {
                video_fifo_push(v, value);
            }
        } else {
            /* Legacy mode: execute synchronously as before. */
            switch (value) {
            case ARCADE1_VIDEO_CMD_CLEAR:     video_clear(v);     break;
            case ARCADE1_VIDEO_CMD_SET_PIXEL: video_set_pixel(v); break;
            case ARCADE1_VIDEO_CMD_PRESENT:   video_present(v);   break;
            case ARCADE1_VIDEO_CMD_FILL:      video_fill(v);      break;
            case ARCADE1_VIDEO_CMD_SPRITE:    video_sprite(v);    break;
            case ARCADE1_VIDEO_CMD_TILEMAP:   video_tilemap(v);   break;
            case ARCADE1_VIDEO_CMD_SPRITE4:   video_sprite4(v);   break;
            case ARCADE1_VIDEO_CMD_TILEMAP4:  video_tilemap4(v);  break;
            case ARCADE1_VIDEO_CMD_SPRITE4_BATCH:  video_sprite4_batch(v); break;
            case ARCADE1_VIDEO_CMD_SPRITE8:
            case ARCADE1_VIDEO_CMD_SPRITE_RGBA:
            case ARCADE1_VIDEO_CMD_SPRITE8_BATCH:
            case ARCADE1_VIDEO_CMD_SPRITE_RGBA_BATCH:
                break;   /* v0.5 sprite commands are compositor-only */
            default:                          return;             /* ignored */
            }
        }
        if (rec != NULL)
            video_rec_end(v, rec, px0, oob0);
        return;
    }
    default:
        return;   /* Unknown register: ignored. */
    }
}
