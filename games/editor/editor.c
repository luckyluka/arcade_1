#include "arcade1.h"
#include "project.h"

#define PREG(base) (*(volatile unsigned int *)(ARCADE1_MMIO_BASE + 0x400u + (base)))
#define PREG_VERSION 0x00u
#define PREG_CMD     0x04u
#define PREG_STATUS  0x08u
#define PREG_ID      0x0Cu
#define PREG_ADDR    0x10u
#define PREG_LEN     0x14u
#define PREG_NAME    0x18u
#define PREG_TYPE    0x1Cu
#define PREG_RESULT  0x20u

#define SCREEN_W 960
#define SCREEN_H 540

#define TILE 32

#define TOP_H 64
#define GRID_H 448
#define BOTTOM_H 28

#define GRID_X 0
#define GRID_Y TOP_H

#define GRID_COLS 30
#define GRID_ROWS 14

#define MIN_SEL_W 1
#define MIN_SEL_H 1

#define MAX_SEL_W GRID_COLS
#define MAX_SEL_H GRID_ROWS

#define TILE_COUNT 6

#define PROJECT_NAME    "main"
#define PROJECT_TYPE    2
#define PROJECT_VERSION 1

static uint32_t project_id;
static int project_ready;
static int project_missing;

/* ------------------------------------------------------------------------- */
/* Colours                                                                    */
/* ------------------------------------------------------------------------- */

#define COL_BG         arcade1_rgb(18, 18, 22)
#define COL_TOOLBAR    arcade1_rgb(30, 30, 36)
#define COL_TOOLBAR2   arcade1_rgb(24, 24, 29)
#define COL_GRID       arcade1_rgb(52, 52, 60)

#define COL_SELECT     arcade1_rgb(255, 220, 80)
#define COL_SELECT2    arcade1_rgb(255, 245, 160)

/* ------------------------------------------------------------------------- */
/* Editor state                                                               */
/* ------------------------------------------------------------------------- */

static unsigned level[GRID_ROWS][GRID_COLS];

static int sel_x = 0;
static int sel_y = 0;

static int sel_w = 4;
static int sel_h = 4;

static int active_tile = 0;

static unsigned previous_pad = 0;

static unsigned tile_colours[TILE_COUNT];

static void load_project(void)
{
    static const char name[] = PROJECT_NAME;
    uint32_t addr = (uint32_t)(uintptr_t)name;

    memset(level, 0, sizeof(level));

    PREG(PREG_NAME) = addr;
    PREG(PREG_CMD) = ARCADE1_PROJECT_FIND;
    if (PREG(PREG_STATUS) != ARCADE1_STORE_OK) {
        if (PREG(PREG_STATUS) == ARCADE1_STORE_NOT_FOUND) {
            project_missing = 1;
            project_ready = 0;
        }
        return;
    }
    project_id = PREG(PREG_ID);

    PREG(PREG_ID) = project_id;
    PREG(PREG_ADDR) = (uint32_t)(uintptr_t)level;
    PREG(PREG_LEN) = sizeof(level);
    PREG(PREG_CMD) = ARCADE1_PROJECT_READ;
    if (PREG(PREG_STATUS) != ARCADE1_STORE_OK ||
        PREG(PREG_RESULT) != sizeof(level)) {
        memset(level, 0, sizeof(level));
        return;
    }
    project_ready = 1;
    project_missing = 0;
}

static void save_project(void)
{
    if (project_ready) {
        PREG(PREG_ID) = project_id;
        PREG(PREG_TYPE) = PROJECT_TYPE | (PROJECT_VERSION << 16);
        PREG(PREG_ADDR) = (uint32_t)(uintptr_t)level;
        PREG(PREG_LEN) = sizeof(level);
        PREG(PREG_CMD) = ARCADE1_PROJECT_UPDATE;
        return;
    }

    if (project_missing) {
        static const char name[] = PROJECT_NAME;
        PREG(PREG_NAME) = (uint32_t)(uintptr_t)name;
        PREG(PREG_TYPE) = PROJECT_TYPE | (PROJECT_VERSION << 16);
        PREG(PREG_ADDR) = (uint32_t)(uintptr_t)level;
        PREG(PREG_LEN) = sizeof(level);
        PREG(PREG_CMD) = ARCADE1_PROJECT_CREATE;
        if (PREG(PREG_STATUS) == ARCADE1_STORE_OK) {
            project_id = PREG(PREG_ID);
            project_ready = 1;
            project_missing = 0;
        }
    }
}

static void init_tile_colours(void)
{
    tile_colours[0] = arcade1_rgb(65, 110, 55);
    tile_colours[1] = arcade1_rgb(80, 78, 82);
    tile_colours[2] = arcade1_rgb(45, 85, 130);
    tile_colours[3] = arcade1_rgb(150, 55, 30);
    tile_colours[4] = arcade1_rgb(35, 75, 45);
    tile_colours[5] = arcade1_rgb(70, 65, 60);
}

/* ------------------------------------------------------------------------- */

static void draw_grid(void)
{
    int x;
    int y;

    arcade1_rect(
        GRID_X,
        GRID_Y,
        SCREEN_W,
        GRID_H,
        COL_BG
    );

    /*
     * Draw existing level tiles.
     */
    for (y = 0; y < GRID_ROWS; y++) {
        for (x = 0; x < GRID_COLS; x++) {

            unsigned tile = level[y][x];

            if (tile != 0) {

                unsigned c = tile_colours[tile - 1];

                arcade1_rect(
                    x * TILE + 2,
                    GRID_Y + y * TILE + 2,
                    TILE - 3,
                    TILE - 3,
                    c
                );
            }
        }
    }

    /*
     * Vertical grid lines.
     */
    for (x = 0; x <= SCREEN_W; x += TILE) {

        arcade1_rect(
            x,
            GRID_Y,
            1,
            GRID_H,
            COL_GRID
        );
    }

    /*
     * Horizontal grid lines.
     */
    for (y = 0; y <= GRID_H; y += TILE) {

        arcade1_rect(
            GRID_X,
            GRID_Y + y,
            SCREEN_W,
            1,
            COL_GRID
        );
    }
}

/* ------------------------------------------------------------------------- */

static void draw_tile_preview(
    int x,
    int y,
    unsigned colour,
    int selected
)
{
    /*
     * Slot.
     */
    arcade1_rect(
        x,
        y,
        48,
        48,
        selected ? COL_SELECT : COL_TOOLBAR2
    );

    /*
     * Tile.
     */
    arcade1_rect(
        x + 5,
        y + 5,
        38,
        38,
        colour
    );

    /*
     * Highlight.
     */
    arcade1_rect(
        x + 6,
        y + 6,
        36,
        3,
        arcade1_rgb(255, 255, 255)
    );
}

/* ------------------------------------------------------------------------- */

static void draw_top_toolbar(void)
{
    int i;
    int x = 8;

    arcade1_rect(
        0,
        0,
        SCREEN_W,
        TOP_H,
        COL_TOOLBAR
    );

    for (i = 0; i < TILE_COUNT; i++) {

        draw_tile_preview(
            x,
            8,
            tile_colours[i],
            i == active_tile
        );

        x += 56;
    }

    arcade1_rect(
        0,
        TOP_H - 1,
        SCREEN_W,
        1,
        COL_GRID
    );
}

/* ------------------------------------------------------------------------- */

static void draw_bottom_toolbar(void)
{
    int x;

    arcade1_rect(
        0,
        TOP_H + GRID_H,
        SCREEN_W,
        BOTTOM_H,
        COL_TOOLBAR2
    );

    for (x = 12; x < 140; x += 32) {

        arcade1_rect(
            x,
            TOP_H + GRID_H + 6,
            20,
            16,
            COL_GRID
        );
    }

    arcade1_rect(
        0,
        TOP_H + GRID_H,
        SCREEN_W,
        1,
        COL_GRID
    );
}

/* ------------------------------------------------------------------------- */

static void draw_selection(void)
{
    int x = sel_x * TILE;
    int y = GRID_Y + sel_y * TILE;

    int w = sel_w * TILE;
    int h = sel_h * TILE;

    /*
     * Selection outline.
     */
    arcade1_rect(
        x,
        y,
        w,
        3,
        COL_SELECT2
    );

    arcade1_rect(
        x,
        y + h - 3,
        w,
        3,
        COL_SELECT2
    );

    arcade1_rect(
        x,
        y,
        3,
        h,
        COL_SELECT2
    );

    arcade1_rect(
        x + w - 3,
        y,
        3,
        h,
        COL_SELECT2
    );

    /*
     * Corner handles.
     */
    arcade1_rect(
        x,
        y,
        8,
        8,
        COL_SELECT
    );

    arcade1_rect(
        x + w - 8,
        y,
        8,
        8,
        COL_SELECT
    );

    arcade1_rect(
        x,
        y + h - 8,
        8,
        8,
        COL_SELECT
    );

    arcade1_rect(
        x + w - 8,
        y + h - 8,
        8,
        8,
        COL_SELECT
    );
}

/* ------------------------------------------------------------------------- */

static void fill_selection(void)
{
    int x;
    int y;

    unsigned value = (unsigned)(active_tile + 1);

    for (y = 0; y < sel_h; y++) {
        for (x = 0; x < sel_w; x++) {

            int gx = sel_x + x;
            int gy = sel_y + y;

            if (gx >= 0 &&
                gx < GRID_COLS &&
                gy >= 0 &&
                gy < GRID_ROWS) {

                level[gy][gx] = value;
            }
        }
    }
}

/* ------------------------------------------------------------------------- */

static void erase_selection(void)
{
    int x;
    int y;

    for (y = 0; y < sel_h; y++) {
        for (x = 0; x < sel_w; x++) {

            int gx = sel_x + x;
            int gy = sel_y + y;

            if (gx >= 0 &&
                gx < GRID_COLS &&
                gy >= 0 &&
                gy < GRID_ROWS) {

                level[gy][gx] = 0;
            }
        }
    }
}

/* ------------------------------------------------------------------------- */
/* Movement                                                                   */
/* ------------------------------------------------------------------------- */

static void move_left(void)
{
    if (sel_x > 0)
        sel_x--;
}

static void move_right(void)
{
    if (sel_x < GRID_COLS - sel_w)
        sel_x++;
}

static void move_up(void)
{
    if (sel_y > 0)
        sel_y--;
}

static void move_down(void)
{
    if (sel_y < GRID_ROWS - sel_h)
        sel_y++;
}

/* ------------------------------------------------------------------------- */
/* Resizing                                                                   */
/* ------------------------------------------------------------------------- */

static void resize_left(void)
{
    /*
     * Grow/shrink from the left edge.
     *
     * Moving the left edge right makes the selection smaller.
     */
    if (sel_w > MIN_SEL_W) {

        sel_x++;
        sel_w--;
    }
}

static void resize_right(void)
{
    if (sel_x + sel_w < GRID_COLS)
        sel_w++;
}

static void resize_up(void)
{
    if (sel_h > MIN_SEL_H) {

        sel_y++;
        sel_h--;
    }
}

static void resize_down(void)
{
    if (sel_y + sel_h < GRID_ROWS)
        sel_h++;
}

/* ------------------------------------------------------------------------- */
/* Input                                                                      */
/* ------------------------------------------------------------------------- */

static void handle_input(void)
{
    unsigned pad = arcade1_pad();

    int a_pressed =
        (pad & BTN_A) && !(previous_pad & BTN_A);

    int b_pressed =
        (pad & BTN_B) && !(previous_pad & BTN_B);

    int left_pressed =
        (pad & BTN_LEFT) && !(previous_pad & BTN_LEFT);

    int right_pressed =
        (pad & BTN_RIGHT) && !(previous_pad & BTN_RIGHT);

    int up_pressed =
        (pad & BTN_UP) && !(previous_pad & BTN_UP);

    int down_pressed =
        (pad & BTN_DOWN) && !(previous_pad & BTN_DOWN);

    /*
     * A + direction = resize.
     *
     * A must already be held when the direction is pressed.
     */
    if (pad & BTN_A) {

        if (left_pressed)
            resize_left();

        if (right_pressed)
            resize_right();

        if (up_pressed)
            resize_up();

        if (down_pressed)
            resize_down();

    } else {

        /*
         * Direction alone = move.
         */
        if (left_pressed)
            move_left();

        if (right_pressed)
            move_right();

        if (up_pressed)
            move_up();

        if (down_pressed)
            move_down();
    }

    /*
     * A without a direction = paint.
     *
     * Only do this if A was pressed and no direction was pressed
     * during this input event.
     */
    if (a_pressed &&
        !left_pressed &&
        !right_pressed &&
        !up_pressed &&
        !down_pressed) {

        fill_selection();
    }

    /*
     * B + START = save.
     */
    int save_pressed =
        (pad & BTN_B) &&
        (pad & BTN_START) &&
        (!(previous_pad & BTN_B) ||
         !(previous_pad & BTN_START));

    if (save_pressed) {
         active_tile = TILE_COUNT - 1;
        save_project();
    } else {
        /*
         * B = erase.
         */
        if (b_pressed)
            erase_selection();

        /*
         * START = next tile.
         */
        if ((pad & BTN_START) && !(previous_pad & BTN_START)) {

        active_tile++;

            if (active_tile >= TILE_COUNT)
                active_tile = 0;
        }
    }

    /*
     * SELECT = previous tile.
     */
    if ((pad & BTN_SELECT) && !(previous_pad & BTN_SELECT)) {

        active_tile--;

        if (active_tile < 0)
            active_tile = TILE_COUNT - 1;
    }

    previous_pad = pad;
}

/* ------------------------------------------------------------------------- */

int main(void)
{
    init_tile_colours();
    load_project();

    for (;;) {

        handle_input();

        arcade1_clear(COL_BG);

        draw_top_toolbar();
        draw_grid();
        draw_bottom_toolbar();
        draw_selection();

        arcade1_present();
    }

    return 0;
}