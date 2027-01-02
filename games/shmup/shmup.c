#include "arcade1.h"
#include "text.h"

#include <stdint.h>

#define SCREEN_W 960
#define SCREEN_H 540
#define TILE_SIZE 32
#define MAP_COLS 30
#define MAP_MAX_ROWS 600
#define MAP_LAYERS 3
#define PLAYER_SHOT_MAX 32
#define ASSET_BASE 0x60000000u
#define SHIP_PROFILE_ID 0x00001001u
#define WEAPON_PROFILE_ID 0x00002001u

int state = 1;
int frame_no;
int map_rows = 1;
int map_loaded;
int asset_loaded;
int scroll_px;
int px = 468;
int py = 500;
int world_distance;
int shots_fired;
int player_speed_q8_8;
int player_hull = 3;
int fire_cooldown;

static uint8_t map_cells[MAP_LAYERS][MAP_COLS * MAP_MAX_ROWS];
static const uint8_t *player_asset;
static const uint8_t *projectile_asset;
static int player_width;
static int player_height;
static int projectile_width;
static int projectile_height;
static int projectile_vy_q8_8;
static int projectile_damage;
static int primary_cooldown;
static int auto_repeat;

struct player_shot {
    int32_t x_fp;
    int32_t y_fp;
    int active;
};

static struct player_shot player_shots[PLAYER_SHOT_MAX];

static const uint8_t tiny_chunk[] = {
    0x53,0x4D,0x54,0x43,0x01,0x00,0x40,0x00,0x00,0x00,0x01,0x00,0x1E,0x03,0x00,0x00,
    0x00,0x01,0x00,0x00,0x40,0x00,0x00,0x00,0x44,0x00,0x00,0x00,0x02,0x00,0x00,0x00,
    0x01,0x01,0x00,0x00,0x48,0x00,0x00,0x00,0x4C,0x00,0x00,0x00,0x02,0x00,0x00,0x00,
    0x02,0x01,0x00,0x00,0x50,0x00,0x00,0x00,0x54,0x00,0x00,0x00,0x02,0x00,0x00,0x00,
    0x00,0x00,0x02,0x00,0x1E,0x21,0x00,0x00,0x00,0x00,0x02,0x00,0x1E,0x00,0x00,0x00,
    0x00,0x00,0x02,0x00,0x1E,0x00,0x00,0x00
};

static uint16_t read_u16(const uint8_t *p)
{
    return (uint16_t)p[0] | (uint16_t)((uint16_t)p[1] << 8);
}

static uint32_t read_u32(const uint8_t *p)
{
    return (uint32_t)p[0] | (uint32_t)p[1] << 8 |
           (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;
}

static uint32_t crc32_bytes(const uint8_t *data, uint32_t size)
{
    uint32_t crc = 0xFFFFFFFFu;
    uint32_t index;
    int bit;

    for (index = 0; index < size; index++) {
        crc ^= data[index];
        for (bit = 0; bit < 8; bit++)
            crc = (crc >> 1) ^ (0xEDB88320u & (0u - (crc & 1u)));
    }
    return ~crc;
}

static const uint8_t *asset_data(void)
{
    return (const uint8_t *)(uintptr_t)ASSET_BASE;
}

static const uint8_t *find_asset_id(uint32_t asset_id)
{
    const uint8_t *pack = asset_data();
    uint32_t asset_offset = read_u32(pack + 24);
    uint16_t asset_count = read_u16(pack + 28);
    uint16_t index;

    for (index = 0; index < asset_count; index++) {
        const uint8_t *entry = pack + asset_offset + (uint32_t)index * 32u;
        if (read_u32(entry) == asset_id)
            return entry;
    }
    return 0;
}

static const uint8_t *find_behavior(uint32_t behavior_id, uint8_t kind)
{
    const uint8_t *pack = asset_data();
    uint32_t behavior_offset = read_u32(pack + 32);
    uint16_t behavior_count = read_u16(pack + 36);
    uint16_t index;

    for (index = 0; index < behavior_count; index++) {
        const uint8_t *entry = pack + behavior_offset + (uint32_t)index * 12u;
        if (read_u32(entry) == behavior_id && entry[4] == kind)
            return pack + read_u32(entry + 8);
    }
    return 0;
}

static int validate_asset_pack(void)
{
    const uint8_t *pack = asset_data();
    uint32_t total_bytes;
    uint32_t asset_offset;
    uint16_t asset_count;
    uint16_t entry_bytes;
    uint16_t index;

    if (pack[0] != 'S' || pack[1] != 'M' ||
        pack[2] != 'A' || pack[3] != 'P' ||
        read_u16(pack + 4) != 1 || read_u16(pack + 6) != 48)
        return 0;

    total_bytes = read_u32(pack + 8);
    if (total_bytes < 48 || total_bytes > 0x08000000u ||
        crc32_bytes(pack + 48, total_bytes - 48) != read_u32(pack + 12))
        return 0;

    asset_offset = read_u32(pack + 24);
    asset_count = read_u16(pack + 28);
    entry_bytes = read_u16(pack + 30);
    if (asset_count == 0 || asset_count > 4096 || entry_bytes != 32 ||
        asset_offset < 48 ||
        asset_offset + (uint32_t)asset_count * entry_bytes > total_bytes)
        return 0;

    for (index = 0; index < asset_count; index++) {
        const uint8_t *entry = pack + asset_offset + (uint32_t)index * 32u;
        uint8_t kind = entry[4];
        uint8_t format = entry[5];
        uint8_t frames = entry[7];
        uint32_t pixel_offset = read_u32(entry + 16);
        uint32_t pixel_bytes = read_u32(entry + 20);
        uint32_t expected = (uint32_t)read_u16(entry + 24) *
                            read_u16(entry + 26) * frames * 4u;

        if (kind < 1 || kind > 5 || format != 1 || frames == 0 ||
            read_u32(entry) == 0 || pixel_bytes != expected ||
            pixel_offset < 48 || pixel_offset + pixel_bytes > total_bytes)
            return 0;
    }
    return 1;
}

static const uint8_t *find_tile_asset(uint8_t tile_key)
{
    const uint8_t *pack = asset_data();
    uint32_t asset_offset = read_u32(pack + 24);
    uint16_t asset_count = read_u16(pack + 28);
    uint16_t index;

    for (index = 0; index < asset_count; index++) {
        const uint8_t *entry = pack + asset_offset + (uint32_t)index * 32u;
        if (entry[4] == 4 && entry[6] == tile_key)
            return entry;
    }
    return 0;
}

static int load_player_profiles(void)
{
    const uint8_t *ship = find_behavior(SHIP_PROFILE_ID, 5);
    const uint8_t *weapon = find_behavior(WEAPON_PROFILE_ID, 6);
    const uint8_t *fire;
    uint32_t player_id;
    uint32_t projectile_id;

    if (!ship || !weapon || read_u16(weapon + 4) != 0 ||
        (read_u16(weapon + 6) & ~1u) != 0)
        return 0;
    player_id = read_u32(ship);
    player_asset = find_asset_id(player_id);
    if (!player_asset || player_asset[4] != 1)
        return 0;
    player_width = read_u16(player_asset + 24);
    player_height = read_u16(player_asset + 26);
    player_hull = read_u16(ship + 4);
    player_speed_q8_8 = read_u16(ship + 6);
    auto_repeat = (read_u16(weapon + 6) & 1u) != 0;

    fire = find_behavior(read_u32(weapon), 3);
    if (!fire || fire[0] != 1)
        return 0;
    projectile_id = read_u32(fire + 8);
    projectile_asset = find_asset_id(projectile_id);
    if (!projectile_asset || projectile_asset[4] != 3)
        return 0;
    projectile_width = fire[19] ? fire[19] : read_u16(projectile_asset + 24);
    projectile_height = fire[20] ? fire[20] : read_u16(projectile_asset + 26);
    projectile_vy_q8_8 = (int16_t)read_u16(fire + 12);
    projectile_damage = fire[18];
    primary_cooldown = read_u16(fire + 2);
    return player_width > 0 && player_height > 0 &&
           player_speed_q8_8 > 0 && player_hull > 0 &&
           projectile_width > 0 && projectile_height > 0 &&
           projectile_vy_q8_8 < 0 && primary_cooldown > 0;
}

static int decode_layer(const uint8_t *chunk, uint32_t chunk_bytes,
                        int layer, int first_row, int rows)
{
    const uint8_t *descriptor = chunk + 16 + layer * 16;
    uint32_t row_offsets = read_u32(descriptor + 4);
    uint32_t data_offset = read_u32(descriptor + 8);
    uint32_t data_bytes = read_u32(descriptor + 12);
    int row;

    if (descriptor[0] != (uint8_t)layer || descriptor[1] != 1 ||
        read_u16(descriptor + 2) != 0 || row_offsets % 4 != 0 ||
        data_offset % 4 != 0 || row_offsets < 64 || data_bytes > 5400 ||
        row_offsets + (uint32_t)(rows + 1) * 2u > chunk_bytes ||
        data_offset + data_bytes > chunk_bytes)
        return 0;

    for (row = 0; row < rows; row++) {
        uint16_t start = read_u16(chunk + row_offsets + (uint32_t)row * 2u);
        uint16_t end = read_u16(chunk + row_offsets + (uint32_t)(row + 1) * 2u);
        uint32_t cursor;
        int col = 0;

        if (start > end || end > data_bytes)
            return 0;
        cursor = data_offset + start;
        while (cursor < data_offset + end) {
            uint8_t run = chunk[cursor++];
            uint8_t tile = chunk[cursor++];
            int step;

            if (run == 0 || run > MAP_COLS || col + run > MAP_COLS)
                return 0;
            for (step = 0; step < run; step++)
                map_cells[layer][(first_row + row) * MAP_COLS + col++] = tile;
        }
        if (col != MAP_COLS)
            return 0;
    }
    return 1;
}

static int decode_chunk(const uint8_t *chunk, uint32_t chunk_bytes)
{
    int first_row;
    int rows;
    int layer;

    if (chunk_bytes < 64 || chunk[0] != 'S' || chunk[1] != 'M' ||
        chunk[2] != 'T' || chunk[3] != 'C' || read_u16(chunk + 4) != 1 ||
        read_u16(chunk + 6) != 64 || chunk[12] != MAP_COLS ||
        chunk[13] != MAP_LAYERS || read_u16(chunk + 14) != 0)
        return 0;
    first_row = read_u16(chunk + 8);
    rows = read_u16(chunk + 10);
    if (first_row < 0 || rows < 1 || rows > 90 ||
        first_row + rows > MAP_MAX_ROWS)
        return 0;
    for (layer = 0; layer < MAP_LAYERS; layer++)
        if (!decode_layer(chunk, chunk_bytes, layer, first_row, rows))
            return 0;
    if (first_row + rows > map_rows)
        map_rows = first_row + rows;
    return 1;
}

static void draw_map(void)
{
    int layer;
    int row;
    int col;

    for (layer = 0; layer < MAP_LAYERS; layer++) {
        for (row = 0; row < map_rows; row++) {
            int y = SCREEN_H - TILE_SIZE - row * TILE_SIZE + scroll_px;
            if (y <= -TILE_SIZE || y >= SCREEN_H)
                continue;
            for (col = 0; col < MAP_COLS; col++) {
                uint8_t tile = map_cells[layer][row * MAP_COLS + col];
                const uint8_t *entry;
                uint32_t pixel_offset;
                int width;
                int height;

                if (tile == 0)
                    continue;
                entry = find_tile_asset(tile);
                if (!entry)
                    continue;
                width = read_u16(entry + 24);
                height = read_u16(entry + 26);
                pixel_offset = read_u32(entry + 16);
                arcade1_sprite_rgba(col * TILE_SIZE, y,
                    (const void *)(uintptr_t)(ASSET_BASE + pixel_offset),
                    width, height, 0);
            }
        }
    }
}

static void fire_primary(void)
{
    int index;

    for (index = 0; index < PLAYER_SHOT_MAX; index++) {
        struct player_shot *shot = &player_shots[index];
        if (shot->active)
            continue;
        shot->x_fp = (px + player_width / 2) << 8;
        shot->y_fp = py << 8;
        shot->active = 1;
        shots_fired++;
        fire_cooldown = primary_cooldown;
        return;
    }
}

static void update_player(unsigned pad)
{
    int step = player_speed_q8_8;
    int max_x = SCREEN_W - player_width;
    int max_y = SCREEN_H - player_height;
    int index;

    if (pad & BTN_LEFT)
        px -= (step + 255) >> 8;
    if (pad & BTN_RIGHT)
        px += (step + 255) >> 8;
    if (pad & BTN_UP)
        py -= (step + 255) >> 8;
    if (pad & BTN_DOWN)
        py += (step + 255) >> 8;
    if (px < 0)
        px = 0;
    if (px > max_x)
        px = max_x;
    if (py < 34)
        py = 34;
    if (py > max_y)
        py = max_y;

    if (fire_cooldown > 0)
        fire_cooldown--;
    if ((pad & BTN_A) && fire_cooldown == 0)
        fire_primary();

    for (index = 0; index < PLAYER_SHOT_MAX; index++) {
        struct player_shot *shot = &player_shots[index];
        int y;
        if (!shot->active)
            continue;
        shot->y_fp += projectile_vy_q8_8;
        y = shot->y_fp >> 8;
        if (y + projectile_height < 0)
            shot->active = 0;
    }
}

static void draw_player(void)
{
    uint32_t pixel_offset = read_u32(player_asset + 16);
    int index;

    arcade1_sprite_rgba(px, py,
        (const void *)(uintptr_t)(ASSET_BASE + pixel_offset),
        player_width, player_height, 0);
    for (index = 0; index < PLAYER_SHOT_MAX; index++) {
        const struct player_shot *shot = &player_shots[index];
        uint32_t shot_offset;
        if (!shot->active)
            continue;
        shot_offset = read_u32(projectile_asset + 16);
        arcade1_sprite_rgba((shot->x_fp >> 8) - projectile_width / 2,
            (shot->y_fp >> 8) - projectile_height / 2,
            (const void *)(uintptr_t)(ASSET_BASE + shot_offset),
            projectile_width, projectile_height, 0);
    }
}

int main(void)
{
    GFX_REG_VIDEO_MODE = GFX_MODE_COMPOSITOR | GFX_MODE_V05;
    arcade1_cam(0, 0);
    asset_loaded = validate_asset_pack();
    map_loaded = asset_loaded && decode_chunk(tiny_chunk,
                                               (uint32_t)sizeof tiny_chunk);
    if (map_loaded)
        map_loaded = load_player_profiles();
    state = map_loaded ? 1 : 3;

    for (;;) {
        frame_no++;
        world_distance += 2;
        update_player(arcade1_pad());
        arcade1_clear(arcade1_rgb(7, 12, 24));
        if (state == 1) {
            draw_map();
            draw_player();
            text_draw(8, 8, "SHMUP PLAY", arcade1_rgb(230, 238, 245));
            text_u32(96, 8, (unsigned)shots_fired, 4,
                     arcade1_rgb(230, 238, 245));
        } else {
            text_draw(8, 8, asset_loaded ? "MAP ERROR" : "ASET ERROR",
                      arcade1_rgb(255, 96, 80));
        }
        arcade1_present();
    }
}