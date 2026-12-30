# Minimal ARCADE-1 game: developer quickstart

This is the shortest working path from `main()` to a playable ROM. For the
full machine contract use `arcade1 info` (the authority), then `SPEC.md`,
`CHEATSHEET.md`, and `SDK.md`.

## 1. The mental model

An ARCADE-1 game is a freestanding C program for RV32IM:

- No libc: no `printf`, `malloc`, files, or wall-clock time. Keep to 32-bit
  arithmetic.
- `#include "arcade1.h"` gives you the pad, drawing helpers, colours, and
  deterministic RNG.
- **One loop iteration = one 60 fps frame.** The frame is not finished until
  you call `arcade1_present()`. Forgetting it freezes the game on frame 0.
- Constants from the current machine: **960x540**, **60 fps**, 4 MiB ROM,
  512 KiB RAM, 1,000,000 instructions/frame. Verify with
  `build/arcade1 info`.

The typical frame is:

```c
for (;;) {
    unsigned pad = arcade1_pad();   /* read input */
    /* update game state */
    arcade1_clear(bg);              /* draw */
    /* draw entities */
    arcade1_present();              /* end the frame */
}
```

## 2. Complete minimal example

This game moves an 8x8 sprite, shows a target box, and increments `score` on
an A press. It uses only `arcade1.h`, no external assets.

```c
#include "arcade1.h"

/* The machine is 960x540 (`arcade1 info`). Define the size explicitly:
 * the SDK header falls back to 480x270 unless ARCADE1_V05 is defined. */
#define SCREEN_W 960
#define SCREEN_H 540

/* Observable state: file-scope globals are read by --vars. If the game
 * never reads a global, -Os may delete it; declare it volatile if needed. */
int px = 460;
int py = 300;
int score = 0;
unsigned frame_no = 0;

/* 1-bit sprite: 8 rows, 1 byte/row, MSB = left pixel; set bits are opaque. */
static const unsigned char ship_img[8] = {
    0x18, 0x18, 0x3C, 0x5A, 0xFF, 0x7E, 0x3C, 0x18
};

/* Colours are 16-bit RGB565; always build them with arcade1_rgb(). */
#define COL_BG     arcade1_rgb(0x10, 0x18, 0x30)
#define COL_TARGET arcade1_rgb(0xFF, 0xC0, 0x20)
#define COL_SHIP   arcade1_rgb(0xE0, 0xF0, 0xFF)
#define COL_BLINK  arcade1_rgb(0xFF, 0x40, 0x40)

int main(void)
{
    unsigned prev_pad = 0;

    for (;;) {                              /* one frame per iteration */
        unsigned pad = arcade1_pad();
        unsigned pressed = pad & ~prev_pad; /* new presses only */
        prev_pad = pad;

        if (pad & BTN_LEFT)  px -= 4;
        if (pad & BTN_RIGHT) px += 4;
        if (pad & BTN_UP)    py -= 4;
        if (pad & BTN_DOWN)  py += 4;
        if (px < 0) px = 0;
        if (px > SCREEN_W - 8) px = SCREEN_W - 8;
        if (py < 0) py = 0;
        if (py > SCREEN_H - 8) py = SCREEN_H - 8;

        if (pressed & BTN_A)
            score++;

        arcade1_clear(COL_BG);
        arcade1_rect((SCREEN_W - 32) / 2,
                     (SCREEN_H - 32) / 2, 32, 32, COL_TARGET);
        arcade1_sprite(px, py, ship_img, 8, 8,
                       (score & 1) ? COL_BLINK
                       : (frame_no & 16) ? COL_BG : COL_SHIP);

        frame_no++;
        arcade1_present();                  /* REQUIRED: ends the frame */
    }
}
```

Save it as `game.c` and build/run from the repository root:

```sh
build/arcade1 build game.c game.arc1
build/arcade1 run game.arc1 --frames 60 --quiet --vars px,py,score,frame_no
```

`arcade1 build` writes `game.arc1` and `game.syms`. It compiles the guest
with the SDK headers embedded in the CLI; the only toolchain dependencies
are `riscv64-unknown-elf-gcc`, `objcopy`, and optionally `nm`.

For the warning pass (the guest build enables no `-W` flags):

```sh
riscv64-unknown-elf-gcc -march=rv32im -mabi=ilp32 -Os -ffreestanding \
  -nostdlib -nostartfiles -msmall-data-limit=0 -Wall -Wextra -Wpedantic \
  -fsyntax-only -Iarchive/programs game.c
```

## 3. The API in one screen

All helpers live in `arcade1.h` (which includes `gfx.h`).

### Frame and input

| call | purpose |
|---|---|
| `arcade1_pad()` | current buttons: `BTN_UP` `0x1`, `BTN_DOWN` `0x2`, `BTN_LEFT` `0x4`, `BTN_RIGHT` `0x8`, `BTN_A` `0x10`, `BTN_B` `0x20`, `BTN_START` `0x40`, `BTN_SELECT` `0x80` |
| `arcade1_present()` | finish the frame; must be called every loop |
| `arcade1_timer_count()` | frame counter, +1 per machine frame (no host time) |

Buttons are usually edge-detected with `pad & ~prev_pad`; a held button is
one press, not a repeat.

### Drawing

| call | space | notes |
|---|---|---|
| `arcade1_clear(rgb565)` | screen | fills the whole screen |
| `arcade1_rect(x, y, w, h, rgb565)` | screen | clipped solid rectangle |
| `arcade1_pixel(x, y, rgb565)` | screen | single pixel |
| `arcade1_sprite(x, y, img, w, h, rgb565)` | world | 1-bit sprite, MSB-left rows |
| `arcade1_sprite4(x, y, img, w, h, bank, flags)` | world | 4-bit palettised; even width required |
| `arcade1_sprite8(x, y, img, w, h, bank, flags)` | world | 8-bit palettised; `0` is transparent |
| `arcade1_sprite_rgba(x, y, img, w, h, flags)` | world | 32-bit RGBA with per-pixel alpha (compositor mode) |
| `arcade1_tilemap(...)` / `arcade1_tilemap4(...)` | world | tile grids |
| `arcade1_cam(cx, cy)` / `gfx_camera(cx, cy)` | — | moves world-space sprites/tilemaps; screen primitives stay fixed (HUD-safe) |

`flags`: bit 0 flips X, bit 1 flips Y. Keep RGB values as
`arcade1_rgb(r, g, b)`; a raw 24-bit literal is truncated and `--strict`
will fail.

### Palette art and modes

The basic example works in the default RGB565 mode. For palettised art
switch once at startup:

```c
GFX_REG_VIDEO_MODE = GFX_MODE_COMPOSITOR | GFX_MODE_V05;
```

Upload 32-bit XRGB8888 palette entries with
`gfx_pal_upload(bank * 256, pal, count)` (256 entries per bank in v0.5),
then draw with `arcade1_sprite4` / `arcade1_sprite8`. Palette entry 0 is
transparent for 4/8-bit sprites. Older v0.4-era helpers and some notes use
`bank * 16`; do not mix that with v0.5 (`GFX_MODE_V05`) palette indexing.

### State, randomness, determinism

- Put anything you want to inspect in a **file-scope global** (`score`,
  `lives`, `state`, `frame_no`, ...). Locals do not exist in the symbol
  table.
- Never use host time or unseeded randomness. Use `arcade1_rand(n)` for
  `[0, n)` from the built-in LCG; it advances deterministically in program
  order.
- The same ROM + same input script must produce byte-identical output.

## 4. Testing and debugging from the CLI

```sh
# Scripted input: frames are inclusive; later lines win; none = idle.
cat > play.txt <<'EOF'
0   29  right a
30  59  none
EOF

build/arcade1 run game.arc1 --input play.txt --frames 60 \
    --quiet --vars px,py,score,frame_no --var-every 30

# Capture the final frame (PNG or PPM by extension).
build/arcade1 run game.arc1 --frames 60 --capture frame.png

# Play live: arrows/WASD, Z = A, X = B, Enter = START, R/Esc = quit.
build/arcade1 run game.arc1 --live --record session.txt
```

A press is an edge: if a script holds A over frames `6..40`, the game sees
one press on frame 6. Release for one frame before the next intended press.
Use `--strict` to fail on bad draw addresses/colour truncation, and
`--pad-trace pad.txt` to see exactly which frames carried which buttons.

## 5. Where to go next

- `docs/CHEATSHEET.md` — concise API traps and sprite/tilemap formats.
- `docs/SDK.md` — every `arcade1 run`, `capture`, `inspect`, `test`, and
  golden-file option.
- `docs/SPEC.md` — memory map, devices, instruction cap, determinism.
- Existing code to read: `games/flyover/flyover.c` and
  `games/bggen_demo/bggen_demo.c`. The older
  `archive/programs/example_pong.c`, `example_snake.c`, and
  `example_color.c` are also useful read-only references; the archived
  `tests/` / `make check` suite is not run in this repository.

For larger art, keep generated asset headers beside the game source and
`#include` them (see `games/flyover/gen_bg_tiles.py` and
`games/flyover/gen_ship8_half_rgba.py` for deterministic generators).
`arcade1 build` compiles C/headers; it does not convert PNGs by itself.
