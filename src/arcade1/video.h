/* ARCADE-1 video device (milestone 13).
 *
 * The second real MMIO peripheral: it lets a guest RV32 program control the
 * screen. Decisions are pinned in docs.md ("Video decisions, pinned at M13"
 * and "Sprite decisions, pinned at M19"):
 *
 *   - Extremely simple, per docs.md §17: CLEAR, SET_PIXEL and PRESENT, driven
 *     through parameter registers + one command register. M19 added two more
 *     synchronous commands on top: FILL (solid rectangle) and SPRITE
 *     (1-bpp image blit), so the per-pixel loop lives in the device.
 *   - The device draws DIRECTLY into the machine's scanout framebuffer (the
 *     same RGB565 buffer Libretro reads), so the chain is:
 *         RV32 program -> MMIO -> video device -> software renderer -> Libretro
 *   - Single buffer. PRESENT only counts executions: buffering / frame
 *     flipping is deliberately NOT decided here (docs.md: do not finalize the
 *     graphics architecture yet).
 *   - Registers live in the upper half of the one MMIO window (the M11 single
 *     handler contract): 0x000..0x0FF is the timer, 0x100.. is this device.
 *
 * No dependency on libretro or any host frontend.
 */

#ifndef ARCADE1_VIDEO_H
#define ARCADE1_VIDEO_H

#include <stdint.h>

/* --- Registers (byte offsets within the MMIO window) ---------------------- */

#define ARCADE1_VIDEO_REG_BASE   0x100u  /* first video offset; mux split     */
#define ARCADE1_VIDEO_REG_X      0x100u  /* R/W : draw X coordinate           */
#define ARCADE1_VIDEO_REG_Y      0x104u  /* R/W : draw Y coordinate           */
#define ARCADE1_VIDEO_REG_COLOR  0x108u  /* R/W : RGB565 colour (masked 16b)  */
#define ARCADE1_VIDEO_REG_CMD    0x10Cu  /* W   : command; see below          */
#define ARCADE1_VIDEO_REG_STATUS 0x110u  /* R   : PRESENT commands executed   */
#define ARCADE1_VIDEO_REG_ADDR   0x114u  /* R/W : 1-bpp image address         */
#define ARCADE1_VIDEO_REG_W      0x118u  /* R/W : width in pixels             */
#define ARCADE1_VIDEO_REG_H      0x11Cu  /* R/W : height in pixels            */
/* M20 (docs.md "Tilemap decisions, pinned at M20"): four more registers for
 * the TILEMAP command. The device reads a COLSxROWS grid of 32-bit cells from
 * MAP_ADDR and blits the tile set at TILE_ADDR. X/Y are the map origin on
 * screen and W/H are one tile's size (reused from FILL/SPRITE). */
#define ARCADE1_VIDEO_REG_MAP_ADDR  0x120u  /* R/W : grid of 32-bit cells     */
#define ARCADE1_VIDEO_REG_TILE_ADDR 0x124u  /* R/W : tile-set image data      */
#define ARCADE1_VIDEO_REG_COLS      0x128u  /* R/W : grid width in cells      */
#define ARCADE1_VIDEO_REG_ROWS      0x12Cu  /* R/W : grid height in cells     */
/* M21 (docs.md "Scrolling decisions, pinned at M21"): a 2D camera offset.
 * The two WORLD-space commands — SPRITE and TILEMAP — draw at
 * (X - CAM_X, Y - CAM_Y); the primitives (CLEAR/SET_PIXEL/FILL) stay in
 * screen space and are never scrolled (they are the HUD). A camera of (0,0)
 * is the power-on default and reproduces M19/M20 exactly. */
#define ARCADE1_VIDEO_REG_CAM_X    0x130u  /* R/W : camera X (signed pixels)  */
#define ARCADE1_VIDEO_REG_CAM_Y    0x134u  /* R/W : camera Y (signed pixels)  */

/* M27 (docs.md "Color decisions, pinned at M27"): a 256-entry XRGB8888 palette
 * inside the device, addressed through an index register. PAL_INDEX selects
 * the entry; a PAL_DATA write stores value&0xFFFFFFFF into that entry and then
 * auto-increments the index (wrapping 255 -> 0), so a guest uploads a whole
 * block with one PAL_INDEX write followed by N PAL_DATA writes. A PAL_DATA
 * read returns the entry at the current index without incrementing. The
 * palette is what the 4-bit commands (SPRITE4/TILEMAP4) colour their pixels
 * with; the 1-bit commands (FILL/SPRITE/...) ignore it entirely.
 * v0.5 (M30) widens this to 16 banks x 256 entries (4096) and PAL_INDEX to
 * 12 bits; 8-bpp and 32-bpp RGBA sprites index it the same way (value 1..255
 * for 8-bpp, value 1..15 for 4-bpp; entry 0 of each bank is unused). */
#define ARCADE1_VIDEO_REG_PAL_INDEX 0x138u /* R/W : palette entry index 0..4095 (v0.5) or 0..255 (v0.4) */
#define ARCADE1_VIDEO_REG_PAL_DATA  0x13Cu /* R/W : entry data (XRGB8888); write
                                             * auto-increments PAL_INDEX       */
/* M27: the palette BANK a 4-bit sprite draws from, and its flip FLAGS. A
 * 4-bit pixel value v (1..15) becomes PALETTE[PAL_BASE + v] where
 * PAL_BASE = (PAL_BANK & 0xF) * 16 in v0.4 (16 banks of 16 colours in the
 * 256 entries) or * 256 in v0.5 (16 banks of 256 colours in 4096 entries).
 * An 8-bit pixel value v (1..255) uses the same base. FLAGS only affects
 * SPRITE4/SPRITE8 (TILEMAP4 takes its flips per cell): bit0 = flip X,
 * bit1 = flip Y. */
#define ARCADE1_VIDEO_REG_PAL_BANK 0x140u  /* R/W : palette bank 0..15 (SPRITE4/8)*/
#define ARCADE1_VIDEO_REG_FLAGS    0x144u  /* R/W : bit0 flipX, bit1 flipY     */

/* --- v0.4 compositor registers ------------------------------------------ *
 * VIDEO_MODE: bit0 = 1 selects the compositor (32-bit XRGB8888,
 * double-buffered, layered). bit0 = 0 selects legacy v0.1 behaviour
 * (RGB565, single-buffered, synchronous commands). v0.5 adds bit1: 960x540
 * geometry, 4096-entry palette, 8-bpp/RGBA commands. A v0.5 guest sets
 * bit0|bit1 (0x3); v0.4 guests set bit0 only (0x1) or stay in legacy. */
#define ARCADE1_VIDEO_REG_VIDEO_MODE 0x198u /* R/W : bit0 compositor, bit1 v0.5 */

/* v0.5 palette geometry: 16 banks x 256 entries. v0.4: 16 x 16 in 256. */
#ifdef ARCADE1_V05
#define ARCADE1_PAL_ENTRIES 4096u
#define ARCADE1_PAL_STRIDE  256u
#else
#define ARCADE1_PAL_ENTRIES 256u
#define ARCADE1_PAL_STRIDE  16u
#endif

/* Layer control registers (4 layers x 20 bytes, base 0x148). Each layer
 * has BASE, XOFF, YOFF, ALPHA, CTRL (5 registers = 20 bytes per layer). */
#define ARCADE1_VIDEO_REG_LAYER_BASE(n)  (0x148u + (n) * 20u)
#define ARCADE1_VIDEO_REG_LAYER_XOFF(n)  (0x14Cu + (n) * 20u)
#define ARCADE1_VIDEO_REG_LAYER_YOFF(n)  (0x150u + (n) * 20u)
#define ARCADE1_VIDEO_REG_LAYER_ALPHA(n) (0x154u + (n) * 20u)
#define ARCADE1_VIDEO_REG_LAYER_CTRL(n)  (0x158u + (n) * 20u)

/* OAM sprite table (v0.4): table address and entry count in guest RAM. */
#define ARCADE1_VIDEO_REG_OAM_ADDR  0x1A0u /* R/W : OAM table address          */
#define ARCADE1_VIDEO_REG_OAM_COUNT 0x1A4u /* R/W : OAM entry count 0..255     */

/* One queued compositor command, snapped at push time: the drain reads these
 * fields instead of the live registers, so a frame that issues several
 * commands before PRESENT executes each with its own geometry. */
typedef struct arcade1_fifo_entry {
    uint32_t cmd;       /* command opcode */
    uint32_t x, y;      /* origin (screen space for CLEAR/FILL/blits, world for SPRITE/TILEMAP) */
    uint32_t w, h;      /* size */
    uint32_t addr;      /* image / cell / table address */
    uint32_t color;     /* RGB565 colour for CLEAR/SET_PIXEL/FILL/1-bpp SPRITE */
    uint32_t pal_bank;  /* palette bank for SPRITE4/8 */
    uint32_t flags;     /* flip bits */
    uint32_t map_addr, tile_addr, cols, rows;  /* TILEMAP/TILEMAP4 */
    uint32_t cam_x, cam_y;  /* camera at issue time */
} arcade1_fifo_entry_t;

/* Command FIFO (v0.4): commands are pushed here instead of executing
 * synchronously when in compositor mode. */
#define ARCADE1_VIDEO_REG_VIDEO_FIFO  0x1A8u /* W   : push command word       */
#define ARCADE1_VIDEO_REG_VIDEO_STAT  0x1ACu /* R   : status flags            */

/* Command FIFO: 256 snapped entries, circular buffer. */
#define ARCADE1_VIDEO_FIFO_DEPTH 256u

/* VIDEO_MODE bit0: 1 = v0.4 compositor mode, 0 = legacy RGB565 mode. */
#define ARCADE1_VIDEO_MODE_COMPOSITOR 0x1u

/* VIDEO_STATUS bit flags (read-only). */
#define ARCADE1_VIDEO_STAT_FIFO_FULL    0x1u
#define ARCADE1_VIDEO_STAT_FIFO_EMPTY   0x2u
#define ARCADE1_VIDEO_STAT_COMPOSITING  0x4u

/* Layer CTRL bit fields. */
#define ARCADE1_LAYER_CTRL_ENABLE   0x1u  /* bit0: layer enabled           */
#define ARCADE1_LAYER_CTRL_PRI_SHIFT 1    /* bits 1-3: priority 0..3       */
#define ARCADE1_LAYER_CTRL_PRI_MASK   0xEu
#define ARCADE1_LAYER_CTRL_BITMAP     0x10u
#define ARCADE1_LAYER_CTRL_OVERLAY    0x20u

/* OAM sprite entry flags (stored at OAM entry offset +8). */
#define ARCADE1_OAM_FLAG_HFLIP      0x1u   /* bit0: flip X                 */
#define ARCADE1_OAM_FLAG_VFLIP      0x2u   /* bit1: flip Y                 */
#define ARCADE1_OAM_FLAG_LAYER_SHIFT 2     /* bits 2-3: priority layer     */
#define ARCADE1_OAM_FLAG_ALPHA_SHIFT 4     /* bits 4-7: per-sprite alpha   */
#define ARCADE1_OAM_FLAG_LAYER_MASK   0xCu
#define ARCADE1_OAM_FLAG_ALPHA_MASK   0xF0u

/* VIDEO_CMD values. Any other value is ignored. */
#define ARCADE1_VIDEO_CMD_CLEAR     0x1u  /* fill the screen with COLOR       */
#define ARCADE1_VIDEO_CMD_SET_PIXEL 0x2u  /* plot COLOR at (X, Y), clipped    */
#define ARCADE1_VIDEO_CMD_PRESENT   0x3u  /* swap buffers + increment STATUS  */
#define ARCADE1_VIDEO_CMD_FILL      0x4u  /* solid WxH rect at (X, Y)         */
#define ARCADE1_VIDEO_CMD_SPRITE    0x5u  /* blit 1-bpp image at ADDR at (X,Y) */
#define ARCADE1_VIDEO_CMD_TILEMAP   0x6u  /* draw the COLSxROWS tile grid     */
#define ARCADE1_VIDEO_CMD_SPRITE4   0x7u  /* blit 4-bit image at ADDR at (X,Y) */
#define ARCADE1_VIDEO_CMD_TILEMAP4 0x8u  /* draw the COLSxROWS grid of 4-bit
                                           * tiles                            */
#define ARCADE1_VIDEO_CMD_SPRITE4_BATCH 0x9u /* blit N 4-bit sprites from an
                                               * instance table in guest RAM */
/* v0.5 (M30): 8-bit indexed and 32-bit RGBA sprites and their batches.
 * 0xA/B draw one sprite; 0xC/D draw N from a 16-byte instance table in
 * guest RAM (same layout as 0x9, with +12 alpha as a 0..255 multiplier:
 * 0 = skip, 255 = opaque/none). These four are compositor-mode only. */
#define ARCADE1_VIDEO_CMD_SPRITE8         0xAu /* blit 8-bit indexed image at ADDR */
#define ARCADE1_VIDEO_CMD_SPRITE_RGBA     0xBu /* blit 32-bpp RGBA image at ADDR    */
#define ARCADE1_VIDEO_CMD_SPRITE8_BATCH   0xCu /* blit N 8-bit indexed sprites     */
#define ARCADE1_VIDEO_CMD_SPRITE_RGBA_BATCH 0xDu /* blit N RGBA sprites           */
#define ARCADE1_VIDEO_CMD_BITMAP_LAYERS 0xEu /* composite non-overlay bitmap layers */

/* --- Host-side work counters (DEVICE_BUDGET.md, BEFORE_M25 task C) --------- *
 *
 * MEASUREMENT ONLY. These count what the device actually did during the
 * current frame, so a per-frame work budget can be sized from data rather
 * than guessed. They are deliberately NOT guest-visible (no MMIO register
 * exposes them), NOT part of any state hash (state_hash covers CPU+RAM;
 * fb_hash covers the framebuffer), and they never affect behaviour — the
 * fields only ever increment.
 *
 *   commands, by type   how many of each command the guest issued
 *   pixels_written      framebuffer writes AFTER clipping; a transparent
 *                       1-bpp bit writes nothing and is not counted
 *   bytes_fetched       guest-memory reads the device performed: TILEMAP
 *                       cell bytes + sprite bitmap bytes (1 per 1-bpp pixel
 *                       examined, 1 per 8-bpp pixel, 4 per RGBA pixel). The
 *                       reference blitter reads one byte per pixel EXAMINED,
 *                       so this is a fetch count, not a distinct-byte count
 *                       (a caching implementation would read fewer; see
 *                       DEVICE_BUDGET.md).
 *   cells_visited       TILEMAP cells after windowing (a windowed-out cell
 *                       is never visited and costs nothing)
 */
typedef struct arcade1_video_stats {
    uint32_t cmds_clear;      /* CLEAR commands executed                  */
    uint32_t cmds_set_pixel;  /* SET_PIXEL commands executed              */
    uint32_t cmds_fill;       /* FILL commands executed                   */
    uint32_t cmds_sprite;     /* SPRITE commands executed                 */
    uint32_t cmds_tilemap;    /* TILEMAP commands executed                */
    uint32_t cmds_sprite4;    /* SPRITE4 commands executed (M27)          */
    uint32_t cmds_sprite4_batch; /* SPRITE4_BATCH commands executed        */
    uint32_t cmds_sprite8;      /* SPRITE8 commands executed (v0.5)          */
    uint32_t cmds_sprite_rgba;  /* SPRITE_RGBA commands executed (v0.5)      */
    uint32_t cmds_sprite8_batch;/* SPRITE8_BATCH commands executed (v0.5)    */
    uint32_t cmds_sprite_rgba_batch; /* SPRITE_RGBA_BATCH executed (v0.5)  */
    uint32_t cmds_tilemap4;   /* TILEMAP4 commands executed (M27)         */
    uint32_t cmds_present;    /* PRESENT commands executed                */
    uint32_t commands;        /* total commands executed (all types)      */
    uint32_t pixels_written;  /* framebuffer writes after clipping        */
    uint32_t bytes_fetched;   /* cell + bitmap byte reads from guest mem  */
    uint32_t cells_visited;   /* TILEMAP cells after windowing            */
    uint32_t skipped_ops;     /* M29: draws whose source address fell
                               * outside ROM/RAM (pixels/cells that read
                               * zero and therefore drew nothing). Pure
                               * diagnostics: it never changes what is
                               * drawn, it only makes an invisible mistake
                               * countable.                               */
    uint32_t color_trunc;     /* ROADMAP_V4 card 4.4: COLOR-register writes
                               * that carried bits above 15 — a 24-bit
                               * literal where RGB565 was meant. The colour
                               * is masked exactly as before (the draw is
                               * unchanged); the counter only makes the
                               * silent truncation visible.                */
} arcade1_video_stats_t;

/* --- B2 (ROADMAP_V3 §5): command records ---------------------------------- *
 *
 * When (and only when) a host asks — `arcade1 inspect --commands`/`--at` —
 * the device records what each command did during the recorded frame. Field
 * set pinned by card B2: {id, type, x, y, w, h, addr, flags, camera,
 * pc_of_issuing_store, px_written, clipped, oob}.
 *
 *   id        1-based position in the record list. 0 means "no command":
 *             the per-pixel owner buffer uses it for never-written pixels
 *             and for commands beyond the 4096 cap.
 *   x, y      X/Y registers at execution, signed as the guest API means them
 *   addr      source pointer: ADDR for SPRITE/SPRITE4, MAP_ADDR for
 *             TILEMAP/TILEMAP4, 0 otherwise (TILE_ADDR has no slot in the
 *             pinned field set)
 *   camera    CAM_X in bits 15..0, CAM_Y in bits 31..16 (raw halves)
 *   pc        PC of the store that issued the command — valid because the
 *             machine wires store_pc to &cpu->pc and exec.c commits cpu->pc
 *             only AFTER an instruction retires, so a store's own MMIO
 *             write still sees its own PC. 0 if not wired.
 *   px_written framebuffer writes the command made (pixels_written delta)
 *   clipped   1 when part of the requested rectangle fell off-screen
 *   oob       source reads outside ROM/RAM (skipped_ops delta; M29) */
typedef struct arcade1_video_cmd {
    uint16_t id;
    uint8_t  type;
    uint8_t  flags;
    int32_t  x;
    int32_t  y;
    uint32_t w;
    uint32_t h;
    uint32_t addr;
    uint32_t camera;
    uint32_t pc;
    uint32_t px_written;
    uint8_t  clipped;
    uint8_t  _pad[3];
    uint32_t oob;           /* examined pixels that read outside ROM/RAM —
                            * can reach w*h <= 480*270, so it is wide   */
} arcade1_video_cmd_t;

#define ARCADE1_VIDEO_REC_MAX 4096u   /* card B2: "up to 4,096 records"      */

/* --- Device state --------------------------------------------------------- */

typedef struct arcade1_video {
    /* --- Framebuffers (v0.4) ------------------------------------------- */
    uint16_t *framebuffer;   /* machine scanout buffer (RGB565); set once
                              * at init; the device borrows it, does not own
                              * it. In compositor mode this holds the
                              * composited RGB565 output after PRESENT.   */
    const uint8_t *rom;      /* guest ROM/RAM, borrowed the same way; the
                              * SPRITE/TILEMAP commands fetch bytes here    */
    uint8_t *ram;
    const uint8_t *asset;
    uint32_t x, y;           /* parameter registers                       */
    uint32_t color;          /* RGB565, kept masked to 16 bits            */
    uint32_t addr;           /* image data address (SPRITE source)        */
    uint32_t w, h;           /* width/height in pixels (FILL/SPRITE)      */
    uint32_t map_addr;       /* cell array address (TILEMAP source, M20)  */
    uint32_t tile_addr;      /* tile-set image address (TILEMAP, M20)     */
    uint32_t cols, rows;     /* grid size in cells (TILEMAP, M20)         */
    uint32_t cam_x, cam_y;   /* camera offset (SPRITE/TILEMAP origin, M21)*/
    uint32_t palette[ARCADE1_PAL_ENTRIES]; /* XRGB8888 palette (M27/M30) */
    uint32_t pal_index;      /* PAL_INDEX register (auto-increment target) */
    uint8_t  pal_bank;       /* PAL_BANK register (SPRITE4/8 bank, M27/M30) */
    uint8_t  flags;          /* FLAGS register (bit0 flipX, bit1 flipY)   */
    uint32_t presents;       /* PRESENT commands executed (STATUS)        */
    arcade1_video_stats_t stats;        /* work done so far this frame    */
    arcade1_video_stats_t frame_totals; /* snapshot at end of last frame  */

    /* --- v0.4 compositor state ---------------------------------------- */
    uint32_t video_mode;         /* bit0 = 1: compositor mode active      */
    uint32_t layer_base[4];      /* layer N cell/sprite list address      */
    int32_t  layer_xoff[4];      /* layer N scroll X (signed)             */
    int32_t  layer_yoff[4];      /* layer N scroll Y (signed)             */
    uint32_t layer_alpha[4];     /* layer N global alpha 0..255           */
    uint32_t layer_ctrl[4];      /* layer N enable + priority             */
    uint32_t oam_addr;           /* OAM table address in guest RAM        */
    uint32_t oam_count;          /* OAM entry count (0..255)              */

    /* Command FIFO: 256 snapped entries, circular buffer. */
    arcade1_fifo_entry_t fifo[ARCADE1_VIDEO_FIFO_DEPTH];   /* commands pushed by the guest */
    uint32_t fifo_head;          /* next write slot                       */
    uint32_t fifo_tail;          /* next read slot                        */
    uint32_t fifo_count;         /* entries currently in FIFO             */

    /* Internal 32-bit XRGB8888 buffers (device-internal, guest-invisible).
     * Allocated by the machine; the device borrows them. */
    uint32_t *fb_front;          /* scanned-out buffer                    */
    uint32_t *fb_back;           /* compositor target this frame          */

    /* --- B2 recording (host-side, inspect only; off unless record_start) --
     * Disabled cost: one NULL check at the command dispatch; the clear and
     * fill loops are hand-versioned so the disabled loops compile back to
     * exactly the pre-recording ones, and the blits carry one loop-invariant
     * NULL check per written pixel (measured at baseline, see
     * docs/experiments/arcade1-inspect.md). No hash can change: state_hash
     * covers CPU+RAM+stray, fb_hash the framebuffer — never this state. */
    const uint32_t *store_pc;  /* wired by the machine: &cpu->pc           */
    arcade1_video_cmd_t *rec;  /* record list (malloc'd while recording)   */
    uint32_t rec_count;        /* records captured (cap 4096)              */
    uint32_t rec_cur_id;       /* id stamped into pixels; 0 = none          */
    uint16_t *owner;           /* per-pixel last-writer id (calloc'd)      */
} arcade1_video_t;

/* Registers/power-on: parameters zeroed, nothing presented. Keeps the
 * framebuffer/ROM/RAM pointers (set once by the machine at init). */
void arcade1_video_reset(arcade1_video_t *v);

/* The host's side of the pixel-plot choke point (HD experiment H1): expand
 * one LOGICAL pixel into its ARCADE1_HD_SCALE x ARCADE1_HD_SCALE physical
 * block. Identical to the raw store machine.c used to do when k = 1. Never
 * counted in pixels_written — the host's test pattern, pad indicator and demo
 * square are not guest commands and never were. */
void arcade1_video_draw_px(arcade1_video_t *v, int64_t x, int64_t y,
                           uint16_t c);

/* MMIO handler pair for the machine's muxed window handler (docs.md M11
 * contract); ctx is the arcade1_video_t*. Unknown offsets read 0 / ignore
 * writes. Commands execute synchronously at the write (legacy mode) or are
 * pushed into the FIFO (compositor mode). */
uint32_t arcade1_video_mmio_read(void *ctx, uint32_t offset);
void arcade1_video_mmio_write(void *ctx, uint32_t offset, uint32_t value);

/* --- v0.4 compositor (internal, called by machine.c) -------------------- */

/* Composite all layers from fb_back into fb_front, then swap the two
 * buffers. Called at PRESENT in compositor mode. */
void arcade1_video_composite(arcade1_video_t *v);

/* Convert one logical pixel from XRGB8888 (back buffer) to RGB565
 * (scanout framebuffer), writing through the host's pixel-plot choke point.
 * Used when a host needs the RGB565 framebuffer (capture, Libretro). */
void arcade1_video_convert_to_rgb565(arcade1_video_t *v);

/* Drain the command FIFO into the back buffer (layer 0). Called at PRESENT
 * in compositor mode before compositing. */
void arcade1_video_drain_fifo(arcade1_video_t *v);

/* --- Host-side work counters (DEVICE_BUDGET.md, BEFORE_M25 task C) --------- *
 *
 * Measurement only; never guest-visible and never affects behaviour.
 * The machine calls _begin_frame at the start of every arcade1_run_frame and
 * _end_frame just before it returns, so `frame_totals` always holds the work
 * done by the frame that just finished, and `stats` accumulates the current
 * one from zero. */
void arcade1_video_stats_begin_frame(arcade1_video_t *v);
void arcade1_video_stats_end_frame(arcade1_video_t *v);

/* Read-only views for tests/budgets. `stats` is live (this frame, growing);
 * `frame_totals` is the completed last frame. */
const arcade1_video_stats_t *arcade1_video_stats(const arcade1_video_t *v);
const arcade1_video_stats_t *arcade1_video_frame_totals(const arcade1_video_t *v);

/* --- B2: recording control (host-side; `arcade1 inspect` only) ------------ *
 * record_start allocates the record list and the per-pixel owner buffer —
 * the only allocation this device ever does, and it happens only when a host
 * asked for provenance. Commands executed while recording are captured
 * (up to ARCADE1_VIDEO_REC_MAX; beyond the cap they execute unrecorded and
 * stamp pixel ownership with id 0). record_stop frees both buffers and is
 * safe to call at any time. Returns 0 ok, 1 allocation failure (nothing is
 * left half-allocated). store_pc is read only between these calls. */
int  arcade1_video_record_start(arcade1_video_t *v);
void arcade1_video_record_stop(arcade1_video_t *v);

#endif /* ARCADE1_VIDEO_H */
