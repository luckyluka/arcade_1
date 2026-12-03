/* Rainy Pixel Village — deterministic ambient ARCADE-1 demonstrator.
 *
 * This guest has no combat, score, game-over state or player input.
 * A generated rainy_village_world.h supplies the seed, schedules and
 * placements; walkdemo_sheet.h supplies cached, Arc1-assetc-produced
 * humanoid idle/walk frames.
 */
#include "asset.h"
#include "walkdemo_sheet.h"
#include "rainy_village_world.h"

#define SKY_TOP       ((4u << 11) | (18u << 5) | 30u)
#define SKY_HORIZON   ((7u << 11) | (28u << 5) | 34u)
#define CLOUD         ((14u << 11) | (22u << 5) | 26u)
#define CLOUD_LIGHT   ((18u << 11) | (34u << 5) | 34u)
#define GROUND        ((7u << 11) | (34u << 5) | 8u)
#define GROUND_EDGE   ((10u << 11) | (40u << 5) | 10u)
#define PATH_COLOR    ((20u << 11) | (25u << 5) | 12u)
#define WATER         ((2u << 11) | (24u << 5) | 30u)
#define WATER_LIGHT   ((6u << 11) | (38u << 5) | 38u)
#define RAIN_COLOR    ((12u << 11) | (40u << 5) | 36u)
#define LAMP_OFF      ((12u << 11) | (28u << 5) | 8u)
#define LAMP_ON       ((31u << 11) | (56u << 5) | 20u)
#define TRUNK         ((12u << 11) | (18u << 5) | 6u)
#define LEAF          ((3u << 11) | (30u << 5) | 5u)
#define LEAF_LIGHT    ((5u << 11) | (42u << 5) | 8u)
#define HOUSE_A       ((18u << 11) | (25u << 5) | 12u)
#define HOUSE_B       ((20u << 11) | (18u << 5) | 10u)
#define ROOF_A        ((10u << 11) | (12u << 5) | 8u)
#define ROOF_B        ((14u << 11) | (16u << 5) | 10u)

int ambient_frame;
int npc_x[AMBIENT_NPC_COUNT];
int npc_facing[AMBIENT_NPC_COUNT];
int npc_moving[AMBIENT_NPC_COUNT];
int lamp_lit[AMBIENT_LAMP_COUNT];
int rain_phase;

static anim_state npc_walk[AMBIENT_NPC_COUNT];
static anim_state npc_idle[AMBIENT_NPC_COUNT];

static unsigned modulo_unsigned(unsigned v, unsigned m)
{
    return m ? v % m : 0u;
}

static void upload_palette(void)
{
    int i;
    for (i = 0; i < 16; i++)
        arcade1_pal(hero_frames[0].bank * 16 + i, hero_palette[i]);
}

static void init_animations(void)
{
    int i;
    unsigned t = arcade1_timer_count();
    for (i = 0; i < AMBIENT_NPC_COUNT; i++) {
        npc_walk[i].frames = walk_frames;
        npc_walk[i].steps = WALK_STEPS;
        npc_walk[i].ms = WALK_MS;
        npc_walk[i].mode = ANIM_LOOP;
        npc_walk[i].last = t;
        npc_walk[i].sub = 0u;
        npc_walk[i].step = 0;
        npc_walk[i].dir = 1;
        npc_walk[i].done = 0;

        npc_idle[i].frames = idle_frames;
        npc_idle[i].steps = IDLE_STEPS;
        npc_idle[i].ms = IDLE_MS;
        npc_idle[i].mode = ANIM_LOOP;
        npc_idle[i].last = t;
        npc_idle[i].sub = 0u;
        npc_idle[i].step = 0;
        npc_idle[i].dir = 1;
        npc_idle[i].done = 0;
    }
}

static void draw_cloud(unsigned t)
{
    int x;
    x = (int)modulo_unsigned((unsigned)(20u + t / 18u), 520u) - 20;
    arcade1_rect(x, 24, 64, 10, CLOUD);
    arcade1_rect(x + 12, 18, 38, 8, CLOUD_LIGHT);
    arcade1_rect(x + 210, 45, 72, 12, CLOUD);
    arcade1_rect(x + 224, 38, 42, 8, CLOUD_LIGHT);
}

static void draw_building(int i)
{
    int x = ambient_building_x[i];
    int y = ambient_building_y[i];
    int w = ambient_building_w[i];
    int h = ambient_building_h[i];
    int roof = ambient_building_roof[i];
    int win = ambient_building_window[i];
    int cx = x + w / 2;
    int k;

    arcade1_rect(x, y, w, h, ((w + i) & 1) ? HOUSE_A : HOUSE_B);
    arcade1_rect(x - 3, y + h - 4, w + 6, 4, GROUND_EDGE);

    if (roof == 0) {
        for (k = 0; k < w / 2; k++) {
            arcade1_rect(cx - k, y - k / 2 - 12, k * 2 + 2, 2, GROUND_EDGE);
        }
    } else if (roof == 1) {
        arcade1_rect(x - 5, y - 14, w + 10, 14, GROUND_EDGE);
        arcade1_rect(x, y - 10, w, 10, (win & 1) ? ROOF_A : ROOF_B);
    } else {
        arcade1_rect(x - 7, y - 12, w + 14, 12, GROUND_EDGE);
        arcade1_rect(x - 2, y - 8, w + 4, 8, (win & 1) ? ROOF_A : ROOF_B);
    }

    arcade1_rect(cx - 8, y + 22, 16, 24, (unsigned)TRUNK);
    arcade1_rect(cx - 5, y + 25, 10, 21, (unsigned)GROUND);

    for (k = 0; k < 2; k++) {
        int wx = x + 12 + k * (w / 2);
        int wy = y + 18;
        unsigned color = lamp_lit[win % AMBIENT_LAMP_COUNT]
                         ? LAMP_ON : (unsigned)((win & 1) ? 21u : 20u);
        arcade1_rect(wx, wy, 12, 12, color);
        arcade1_rect(wx + 3, wy + 3, 6, 6, (unsigned)SKY_HORIZON);
    }
}

static void draw_trees(unsigned t)
{
    int i;
    for (i = 0; i < AMBIENT_TREE_COUNT; i++) {
        int x = ambient_tree_x[i];
        int y = ambient_tree_y[i];
        int size = ambient_tree_size[i];
        int sway = ((int)modulo_unsigned(t + (unsigned)ambient_tree_phase[i], 120u) < 60)
                   ? 1 : -1;
        int trunk_h = 24 + size * 4;
        int canopy = 18 + size * 3;

        arcade1_rect(x - 2, y - trunk_h + 12, 4, trunk_h, TRUNK);
        arcade1_rect(x - canopy + sway, y - trunk_h, canopy * 2, canopy, LEAF);
        arcade1_rect(x - canopy / 2 + sway, y - trunk_h - 6, canopy, 10, LEAF_LIGHT);
    }
}

static void draw_lamps(unsigned t)
{
    int i;
    for (i = 0; i < AMBIENT_LAMP_COUNT; i++) {
        int x = ambient_lamp_x[i];
        int y = ambient_lamp_y[i];
        unsigned phase = (unsigned)(ambient_lamp_phase[i] + (int)t);
        lamp_lit[i] = ((phase / 90u) & 1u) != 0u;
        arcade1_rect(x - 2, y - 30, 4, 30, TRUNK);
        arcade1_rect(x - 8, y - 34, 16, 6, GROUND_EDGE);
        arcade1_rect(x - 5, y - 32, 10, 10,
                     lamp_lit[i] ? LAMP_ON : LAMP_OFF);
    }
}

static void draw_river(unsigned t)
{
    int y = AMBIENT_RIVER_Y;
    int x;
    arcade1_rect(0, y, AMBIENT_WORLD_WIDTH, AMBIENT_WORLD_HEIGHT - y, WATER);
    for (x = 0; x < AMBIENT_WORLD_WIDTH; x += 24) {
        int wx = (int)modulo_unsigned((unsigned)(x + t / 2u + AMBIENT_RIVER_PHASE),
                                      480u);
        arcade1_rect(wx, y + 8 + ((x / 24) & 3), 14, 2, WATER_LIGHT);
    }
}

static void draw_rain(unsigned t)
{
    int i;
    rain_phase = (int)modulo_unsigned(t, 270u);
    for (i = 0; i < AMBIENT_RAIN_COUNT; i++) {
        int x = (ambient_rain_x[i] + (int)((t * (unsigned)ambient_rain_speed[i]) / 2u)
                 + rain_phase / 12) % AMBIENT_WORLD_WIDTH;
        int y = (ambient_rain_y[i] + (int)(t * (unsigned)ambient_rain_speed[i]))
                % AMBIENT_WORLD_HEIGHT;
        int k;
        if (x < 0)
            x += AMBIENT_WORLD_WIDTH;
        for (k = 0; k < ambient_rain_length[i]; k++)
            arcade1_pixel(x - k / 3, y - k, RAIN_COLOR);
    }
}

static void update_npcs(unsigned t)
{
    int i;
    for (i = 0; i < AMBIENT_NPC_COUNT; i++) {
        unsigned cycle = (unsigned)(ambient_npc_walk_frames[i] +
                                    ambient_npc_stop_frames[i]);
        unsigned p = modulo_unsigned(t + (unsigned)ambient_npc_phase[i], cycle);
        int span = ambient_npc_x1[i] - ambient_npc_x0[i];
        int delta;
        int x;

        if (p < (unsigned)ambient_npc_walk_frames[i]) {
            delta = (int)(p * (unsigned)ambient_npc_speed[i]);
            if (span > 0) {
                int period = span * 2;
                int pos = period ? (delta % period) : 0;
                if (pos > span) {
                    x = ambient_npc_x1[i] - (pos - span);
                    npc_facing[i] = 1;
                } else {
                    x = ambient_npc_x0[i] + pos;
                    npc_facing[i] = 0;
                }
            } else {
                x = ambient_npc_x0[i];
                npc_facing[i] = 0;
            }
            npc_moving[i] = 1;
        } else {
            x = npc_x[i];
            npc_moving[i] = 0;
        }
        npc_x[i] = x;
    }
}

static void draw_npcs(unsigned t)
{
    int i;
    for (i = 0; i < AMBIENT_NPC_COUNT; i++) {
        const sprite4_ref *fr;
        unsigned flags = npc_facing[i] ? 1u : 0u;
        if (npc_moving[i]) {
            fr = anim_tick(&npc_walk[i], t);
        } else {
            fr = anim_tick(&npc_idle[i], t);
        }
        asset_sprite4(fr, npc_x[i], ambient_npc_y[i] - fr->h + 2, flags);
    }
}

int main(void)
{
    int i;
    upload_palette();
    init_animations();
    for (i = 0; i < AMBIENT_NPC_COUNT; i++)
        npc_x[i] = ambient_npc_x0[i];

    for (;;) {
        unsigned t = arcade1_timer_count();
        ambient_frame = (int)t;
        update_npcs(t);

        arcade1_clear(SKY_TOP);
        draw_cloud(t);
        arcade1_clear(SKY_TOP);
        arcade1_rect(0, 100, 480, 138, SKY_HORIZON);
        draw_cloud(t);

        for (i = 0; i < AMBIENT_BUILDING_COUNT; i++)
            draw_building(i);

        draw_trees(t);
        arcade1_rect(0, 204, 480, 24, GROUND);
        arcade1_rect(0, 228, 480, 10, PATH_COLOR);
        arcade1_rect(0, 238, 480, 32, WATER);

        draw_river(t);
        draw_lamps(t);
        draw_npcs(t);
        draw_rain(t);
        arcade1_present();
    }
}
