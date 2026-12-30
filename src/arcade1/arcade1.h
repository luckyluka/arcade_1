#ifndef ARCADE1_H
#define ARCADE1_H
#include "gfx.h"

/* The freestanding runtime (crt0.S) provides exactly these three libc
 * functions — the ones GCC emits on its own for struct copies, array
 * initialisers and aggregate zeroing. Nothing else libc exists: no printf,
 * no malloc, no string functions. (Signatures match GCC's builtins on
 * rv32 where size_t is `unsigned`.) */
void *memcpy(void *dst, const void *src, unsigned n);
void *memmove(void *dst, const void *src, unsigned n);
void *memset(void *dst, int c, unsigned n);

#define BTN_UP 0x1u
#define BTN_DOWN 0x2u
#define BTN_LEFT 0x4u
#define BTN_RIGHT 0x8u
#define BTN_A 0x10u
#define BTN_B 0x20u
#define BTN_START 0x40u
#define BTN_SELECT 0x80u
#define REG_INPUT_PAD (GFX_MMIO_BASE + 0x200u)

/* The screen. The machine is 480x270 in v0.4 and 960x540 in v0.5
 * (ARCADE1_V05 build); these are the SAME numbers the VM is compiled with.
 * The games that define their own SCREEN_W/SCREEN_H are repeating them.
 * `arcade1 info` is the authority. */
#ifdef ARCADE1_V05
#define ARCADE1_SCREEN_W 960
#define ARCADE1_SCREEN_H 540
#else
#define ARCADE1_SCREEN_W 480
#define ARCADE1_SCREEN_H 270
#endif

static inline unsigned arcade1_pad(void){ return *(volatile unsigned int*)REG_INPUT_PAD; }

/* Frame time from the timer device (MMIO offset 0x00, read-only): +1 per
 * machine frame, no host clock anywhere, so the count is a pure function
 * of frames executed and identical across hosts. This is the time source
 * for asset.h's anim_tick(); read it once per frame. Wave 3. */
static inline unsigned arcade1_timer_count(void){ return *(volatile unsigned int*)(ARCADE1_MMIO_BASE + 0x00u); }

static inline void arcade1_clear(unsigned c){ gfx_clear(c); }
static inline void arcade1_rect(int x,int y,int w,int h,unsigned c){ gfx_rect(x,y,w,h,c); }
/* Every command — including PRESENT — goes out through gfx_cmd() (gfx.h),
 * the single barriered writer of GFX_REG_CMD; see "Compiler barrier" there. */
static inline void arcade1_present(void){ gfx_present(); }

static inline void arcade1_pal(int i,unsigned rgb){ GFX_REG_PAL_INDEX=i; GFX_REG_PAL_DATA=rgb; }
static inline void arcade1_cam(int x,int y){ GFX_REG_CAM_X=x; GFX_REG_CAM_Y=y; }
static inline void arcade1_flags(unsigned f){ GFX_REG_FLAGS=f; }

/* --- v0.4 compositor mode -------------------------------------------------- */

/* Switch the video device to v0.4 compositor mode (bit0 of VIDEO_MODE).
 * In legacy mode (bit0 = 0) the device behaves as v0.1: RGB565 framebuffer,
 * single-buffered, layer 0 opaque. Call once at startup before any drawing. */
static inline void arcade1_compositor_mode(int on)
{
    GFX_REG_VIDEO_MODE = on ? GFX_MODE_COMPOSITOR : 0u;
}

/* Configure layer `n` (0..3): base address of its tilemap cell array / sprite
 * list in guest RAM, scroll offset (signed pixels), global alpha 0..255, and
 * control (bit0 enable, bits1-3 priority). Power-on: layer 0 enabled,
 * alpha 255, priority 0; layers 1-3 disabled. */
static inline void arcade1_layer_config(int n, const void *base, int xoff,
                                        int yoff, unsigned int alpha,
                                        unsigned int ctrl)
{
    GFX_REG_LAYER_BASE(n)  = (unsigned int)base;
    GFX_REG_LAYER_XOFF(n)  = (unsigned int)xoff;
    GFX_REG_LAYER_YOFF(n)  = (unsigned int)yoff;
    GFX_REG_LAYER_ALPHA(n) = alpha & 0xFFu;
    GFX_REG_LAYER_CTRL(n)  = ctrl;
}

/* Enable or disable layer `n`. */
static inline void arcade1_layer_enable(int n, int enable)
{
    GFX_REG_LAYER_CTRL(n) = enable ? 1u : 0u;
}

/* Set the OAM (sprite attribute table) address in guest RAM and entry count
 * (0..255). The compositor walks this table each frame. */
static inline void arcade1_oam_config(const void *oam_addr, int count)
{
    GFX_REG_OAM_ADDR  = (unsigned int)oam_addr;
    GFX_REG_OAM_COUNT = (unsigned int)(count & 0xFFu);
}

/* Sprite entry flags bit positions (stored at OAM entry +8): bit0 hflip,
 * bit1 vflip, bits 2-3 priority layer, bits 4-7 per-sprite alpha 0..15. */
#define ARCADE1_OAM_HFLIP  0x1u
#define ARCADE1_OAM_VFLIP  0x2u
#define ARCADE1_OAM_LAYER_SHIFT 2
#define ARCADE1_OAM_ALPHA_SHIFT 4

static inline unsigned arcade1_oam_flags(int hflip, int vflip, int layer,
                                         int alpha)
{
    return ((hflip ? ARCADE1_OAM_HFLIP : 0u) |
            (vflip ? ARCADE1_OAM_VFLIP : 0u) |
            ((unsigned int)(layer & 3) << ARCADE1_OAM_LAYER_SHIFT) |
            ((unsigned int)(alpha & 0xF) << ARCADE1_OAM_ALPHA_SHIFT));
}


/* --- Drawing helpers -------------------------------------------------------
 * Thin wrappers over the gfx.h commands — they only name the parameters and
 * issue the registers + command, adding no behaviour of their own. The full
 * contracts (clipping, transparency, ignore rules) are documented on the
 * gfx_* functions in gfx.h. Units, stated once:
 *   - sprite/tilemap x/y are WORLD pixels (the device subtracts the camera);
 *   - img/cells/tiles are byte addresses and may point into ROM or RAM;
 *   - tilemap cells are 32-bit words (see the cell layouts in gfx.h);
 *   - 4-bit images pack TWO pixels per byte, the LEFT pixel in the HIGH
 *     nibble, rows of tile_w/2 bytes (tile_w even). */

/* 1-bit sprite: h rows of (w+7)/8 bytes, MSB = leftmost pixel, set bits are
 * drawn in `color`, clear bits transparent. */
static inline void arcade1_sprite(int x,int y,const void *img,int w,int h,unsigned color){ gfx_sprite(x,y,img,w,h,color); }

/* 4-bit sprite from palette bank `bank` (0..15); flags: bit0 = flip X,
 * bit1 = flip Y. Pixel value 0 is transparent, v draws PALETTE[bank*16+v]. */
static inline void arcade1_sprite4(int x,int y,const void *img,int w,int h,unsigned bank,unsigned flags){ gfx_sprite4(x,y,img,w,h,bank,flags); }

/* Draw N 4-bit sprites from an instance table in guest RAM with one command.
 * Each instance is 16 bytes (see SPRITE4_BATCH): x, y, addr, w, h, bank,
 * flags, alpha. count = number of instances; stride = bytes between them
 * (0 = 16). The bullet/particle primitive. */
static inline void arcade1_sprite4_batch(const void *table, int count, int stride){ gfx_sprite4_batch(table, count, stride); }

/* --- v0.5 (M30): 8-bit indexed and 32-bit RGBA sprites ------------------- *
 * Compositor mode only (VIDEO_MODE = GFX_MODE_COMPOSITOR | GFX_MODE_V05).
 * SPRITE8: one byte/pixel, 0 transparent, 1..255 -> PALETTE[bank*256+v].
 * SPRITE_RGBA: 4 bytes/pixel R,G,B,A, per-pixel alpha source-over. The
 * batch instance format is the 16-byte SPRITE4_BATCH layout; +12 alpha is
 * 0 = skip / 255 = opaque (8-bpp) or a per-pixel alpha multiplier (RGBA).
 * See gfx.h for the full format notes. */
static inline void arcade1_sprite8(int x,int y,const void *img,int w,int h,unsigned bank,unsigned flags){ gfx_sprite8(x,y,img,w,h,bank,flags); }
static inline void arcade1_sprite_rgba(int x,int y,const void *img,int w,int h,unsigned flags){ gfx_sprite_rgba(x,y,img,w,h,flags); }
static inline void arcade1_sprite8_batch(const void *table,int count,int stride){ gfx_sprite8_batch(table,count,stride); }
static inline void arcade1_sprite_rgba_batch(const void *table,int count,int stride){ gfx_sprite_rgba_batch(table,count,stride); }
static inline void arcade1_bitmap_layers(void){ gfx_bitmap_layers(); }

/* 1-bit tilemap: cols*rows 32-bit cells; cell [15:0] = tile index (0 = empty,
 * background shows through), cell [31:16] = RGB565 tint for set bits. Tile
 * N (>=1) lives at tiles + (N-1)*tile_h*((tile_w+7)/8). */
static inline void arcade1_tilemap(int x,int y,const void *cells,const void *tiles,int cols,int rows,int tile_w,int tile_h){ gfx_tilemap(x,y,cells,tiles,cols,rows,tile_w,tile_h); }

/* 4-bit tilemap: cols*rows 32-bit cells; cell [15:0] = tile index (0 = empty),
 * [19:16] = palette bank, [20] = flip X, [21] = flip Y (the global PAL_BANK/
 * FLAGS registers are ignored — every cell carries its own). Tile N (>=1)
 * lives at tiles + (N-1)*(tile_w/2*tile_h). */
static inline void arcade1_tilemap4(int x,int y,const void *cells,const void *tiles,int cols,int rows,int tile_w,int tile_h){ gfx_tilemap4(x,y,cells,tiles,cols,rows,tile_w,tile_h); }

/* One pixel, screen space (the device subtracts nothing — a pixel is never
 * scrolled, so it is HUD-safe by construction). Registers first, then the
 * barriered gfx_cmd() write like every other helper; the device clips
 * off-screen pixels. ROADMAP_V3 card A6. */
static inline void arcade1_pixel(int x,int y,unsigned color){
    GFX_REG_COLOR=color;
    GFX_REG_X=(unsigned)x;
    GFX_REG_Y=(unsigned)y;
    gfx_cmd(GFX_CMD_SET_PIXEL);
}

static unsigned arcade1_rng_state=12345;
static inline unsigned arcade1_rng(void){ arcade1_rng_state=arcade1_rng_state*1664525u+1013904223u; return arcade1_rng_state; }
/* Random in [0, n) taken from the LCG's HIGH bits (its low bits are weak —
 * GAME_DEV_GUIDE's determinism rule). Consumes exactly one arcade1_rng()
 * step, so it obeys the same program-order contract; arcade1_rng itself is
 * unchanged. n <= 1 returns 0. ROADMAP_V3 card A6. */
static inline int arcade1_rand(int n){
    unsigned r;
    if(n<=1)
        return 0;
    r=arcade1_rng()>>16;                /* the well-mixed high bits */
    return (int)(r%(unsigned)n);
}
static inline int arcade1_fp_mul(int a,int b){ return (int)((long long)a*b>>16); }

/* --- Colours ----------------------------------------------------------------
 *
 * Two colour paths exist:
 *
 *   Direct colour (COLOR register, used by arcade1_rect/FILL/CLEAR):
 *     16-bit RGB565: 5 bits red, 6 bits green, 5 bits blue. The device
 *     masks the colour register to 16 bits, so a 24-bit literal
 *     (0xE8C0A0) is truncated SILENTLY — you get a different colour
 *     (0xC0A0) and no error. Build colours with arcade1_rgb():
 *
 *         arcade1_rect(x, y, w, h, arcade1_rgb(0xE8, 0xC0, 0xA0));
 *
 *     which returns 0xEE14 — the colour you meant. (The host counts every
 *     colour write that carried bits above 15: `arcade1 inspect` reports
 *     VIDEO_COLOR_TRUNC, `arcade1 run --strict` fails on it.)
 *
 *   Palette entries (M27, used by SPRITE4/TILEMAP4):
 *     32-bit XRGB8888: 8 bits red, 8 bits green, 8 bits blue, top byte
 *     unused. Palette banks hold full-precision colours; the hardware
 *     converts to the scanout's RGB565 at PRESENT.
 */
static inline unsigned arcade1_rgb(unsigned r, unsigned g, unsigned b){
    return ((r>>3)<<11) | ((g>>2)<<5) | (b>>3);
}

#endif
