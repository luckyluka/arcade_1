#include "arcade1.h"
#include "stage1_layers.h"

#define SHIP_W 32
#define SHIP_H 32

static unsigned char ship_rgba[SHIP_W * SHIP_H * 4];
static int ship_x;
static int ship_y;
static int far_acc;
static int mid_acc;
static int front_acc;
static unsigned frame_state;

static void init_ship(void)
{
    int y;
    for (y = 0; y < SHIP_H; y++) {
        int x;
        for (x = 0; x < SHIP_W; x++) {
            unsigned char *p = ship_rgba + (y * SHIP_W + x) * 4;
            p[0] = 0;
            p[1] = 0;
            p[2] = 0;
            p[3] = 0;
            if (y >= 4 && y < 28) {
                int cx = SHIP_W / 2;
                int nose = x >= cx - 3 && x <= cx + 3;
                int body = x >= cx - 8 && x <= cx + 8;
                int wing = y >= 12 && x >= 2 && x < SHIP_W - 2;
                if (nose || body || wing) {
                    p[0] = wing ? 30 : 220;
                    p[1] = wing ? 90 : 230;
                    p[2] = wing ? 220 : 255;
                    p[3] = 255;
                }
            }
            if ((x < 7 || x > SHIP_W - 8) && y >= 15 && y < 22) {
                p[0] = 245;
                p[1] = 50;
                p[2] = 50;
                p[3] = 255;
            }
        }
    }
}

int main(void)
{
    init_ship();
    ship_x = (ARCADE1_SCREEN_W - SHIP_W) / 2;
    ship_y = ARCADE1_SCREEN_H - SHIP_H - 32;
    far_acc = 0;
    mid_acc = 0;
    front_acc = 0;
    frame_state = 0;

    GFX_REG_VIDEO_MODE = GFX_MODE_COMPOSITOR | GFX_MODE_V05;

    arcade1_layer_config(
        0, (const void *)STAGE1_FAR_DESC,
        STAGE1_FAR_X_OFFSET, 0, STAGE1_FAR_ALPHA,
        0x11u);
    arcade1_layer_config(
        1, (const void *)STAGE1_MID_DESC,
        STAGE1_MID_X_OFFSET, 0, STAGE1_MID_ALPHA,
        0x16u);
    arcade1_layer_config(
        2, (const void *)STAGE1_FRONT_DESC,
        STAGE1_FRONT_X_OFFSET, 0, STAGE1_FRONT_ALPHA,
        0x34u);

    for (;;) {
        unsigned pad = arcade1_pad();

        if (pad & BTN_LEFT)
            ship_x -= 3;
        if (pad & BTN_RIGHT)
            ship_x += 3;
        if (pad & BTN_UP)
            ship_y -= 3;
        if (pad & BTN_DOWN)
            ship_y += 3;

        if (ship_x < 0)
            ship_x = 0;
        if (ship_x > ARCADE1_SCREEN_W - SHIP_W)
            ship_x = ARCADE1_SCREEN_W - SHIP_W;
        if (ship_y < 0)
            ship_y = 0;
        if (ship_y > ARCADE1_SCREEN_H - SHIP_H)
            ship_y = ARCADE1_SCREEN_H - SHIP_H;

        far_acc += 1;
        mid_acc += 2;
        front_acc += 3;
        GFX_REG_LAYER_YOFF(0) = (unsigned int)((far_acc >> 8) % STAGE1_FAR_HEIGHT);
        GFX_REG_LAYER_YOFF(1) = (unsigned int)((mid_acc >> 8) % STAGE1_MID_HEIGHT);
        GFX_REG_LAYER_YOFF(2) = (unsigned int)((front_acc >> 8) % STAGE1_FRONT_HEIGHT);

        arcade1_clear(0x0000);
        arcade1_bitmap_layers();
        arcade1_sprite_rgba(ship_x, ship_y, ship_rgba,
                            SHIP_W, SHIP_H, 0);
        frame_state = ship_x ^ (ship_y << 16);
        arcade1_present();
    }
}
