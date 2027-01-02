#include "arcade1.h"
#include "project.h"
#include "text.h"
#include "shmup_levels.h"

#include <stdint.h>

#define SCREEN_W 960
#define SCREEN_H 540
#define TILE_SIZE 32
#define MAP_COLS 30
#define MAP_MAX_ROWS 600
#define MAP_LAYERS 3
#define MAP_VIS_ROWS 18
#define PLAYER_SHOT_MAX 32
#define ENEMY_MAX 64
#define ENEMY_SHOT_MAX 64
#define ASSET_BASE 0x60000000u
#define LEVEL_RECORD_TYPE 0x534Du
#define TILE_RECORD_TYPE 0x5443u
#define LEVEL_RECORD_NAME "shmup.level"
#define MAP_EVENT_MAX 512
#define MAP_CHUNK_MAX 7
#define EDIT_VIEW_TOP 64
#define EDIT_VIEW_BOTTOM 448
#define EDIT_VIEW_ROWS ((EDIT_VIEW_BOTTOM - EDIT_VIEW_TOP) / TILE_SIZE)

#define STATE_TITLE 0
#define STATE_PLAY 1
#define STATE_WIN 2
#define STATE_LOSE 3
#define STATE_ERROR 4
#define STATE_EDITOR 5
#define STATE_TEST_PLAY 6
#define START_X 468
#define START_Y 500
#define LIVES_START 3
#define INITIAL_INVULN 90
#define HIT_INVULN 60
#define RESPAWN_INVULN 150
#define RAM_DAMAGE 2

int state = STATE_TITLE;
int frame_no;
int map_rows = 1;
int map_loaded;
int asset_loaded;
int level_loaded;
int scroll_px;
int px = START_X;
int py = START_Y;
int px_fp = START_X << 8;
int py_fp = START_Y << 8;
int world_distance;
int shots_fired;
int player_speed_q8_8;
int player_hull = 3;
int player_max_hull = 3;
int lives = LIVES_START;
int invuln = INITIAL_INVULN;
int fire_cooldown;
int score;
int kills;
int enemies_alive;
int enemy_shots_alive;
int prev_pad;
int level_error;
int title_choice;
int editor_layer;
int editor_cursor_x;
int editor_cursor_row;
int editor_selection_w = 1;
int editor_selection_h = 1;
int editor_enemy_count = 1;
int editor_enemy_spacing = 32;
int editor_paint_count;
int editor_enemy_place_count;
int editor_enemy_remove_count;
int editor_save_count;
int editor_reload_count;
int editor_test_count;
int editor_return_count;
int editor_dirty;
int editor_reload_confirmation;
int editor_tile_choice_count;
int editor_test_cursor_x;
int editor_test_cursor_row;
int editor_probe_tile;
int editor_probe_enemy_count;

static uint8_t map_cells[MAP_LAYERS][MAP_COLS * MAP_MAX_ROWS];
static uint8_t level_payload[ARCADE1_PROJECT_MAX_RECORD];
static uint8_t chunk_payload[ARCADE1_PROJECT_MAX_RECORD];
static uint8_t level_event_data[MAP_EVENT_MAX * 24];

/* SPRITE_RGBA_BATCH instance record: the 16-byte layout pinned in SPEC.md
 * 5.6 / src/arcade1/video.c.  One persistent table per map layer because
 * the command FIFO executes at PRESENT, after all layers were queued. */
struct rgba_inst {
    int16_t x;
    int16_t y;
    uint32_t addr;
    uint8_t w;
    uint8_t h;
    uint8_t bank;
    uint8_t flags;
    uint8_t alpha;
    uint8_t reserved[3];
};
typedef char rgba_inst_size_check[(sizeof(struct rgba_inst) == 16) ? 1 : -1];

static struct rgba_inst map_inst[MAP_LAYERS][MAP_VIS_ROWS * MAP_COLS];
static struct rgba_inst editor_enemy_inst[MAP_VIS_ROWS * MAP_COLS];
static uint32_t tile_addr[256];
static uint8_t tile_w[256];
static uint8_t tile_h[256];

static const uint8_t *player_asset;
static const uint8_t *projectile_asset;
static uint32_t player_pixel_addr;
static uint32_t projectile_pixel_addr;
static int player_width;
static int player_height;
static int player_hitbox_width;
static int player_hitbox_height;
static int projectile_width;
static int projectile_height;
static int projectile_hitbox_width;
static int projectile_hitbox_height;
static int projectile_vy_q8_8;
static int projectile_damage;
static int primary_cooldown;
static int auto_repeat;

static uint32_t level_ship_id = 0x00001001u;
static uint32_t level_weapon_id = 0x00002001u;
static uint32_t level_score_id = 0x00003001u;
static uint32_t level_scroll_id = 0x00004001u;
static uint8_t *level_events;
static const uint8_t *level_overrides;
static int level_event_count;
int level_override_count;
static int level_event_cursor;
static int level_clock;
static int level_tile_rows;
static int level_chunk_count;
static uint32_t level_chunk_ids[MAP_CHUNK_MAX];
static uint32_t level_record_id;
static int level_from_project;
static uint32_t row_scroll_distance[MAP_MAX_ROWS];
static int row_scroll_position[MAP_MAX_ROWS];

static int editor_scroll_px;
static int editor_test_active;
static uint32_t editor_enemy_asset_id;
static int editor_tile_id = 0x21;
static int editor_status;
static uint8_t editor_repeat_held[3][4];
static uint8_t editor_repeat_timer[3][4];
static int editor_a_held;
static int editor_a_cancelled;
static int editor_b_held;
static int editor_b_cancelled;
static int editor_select_held;
static int editor_select_cancelled;
static int editor_start_pending;
static int editor_test_chord_handled;
static int editor_reload_chord_handled;

enum {
    EDIT_REPEAT_MOVE,
    EDIT_REPEAT_RESIZE,
    EDIT_REPEAT_OPTIONS
};

static const unsigned editor_directions[4] = {
    BTN_UP, BTN_DOWN, BTN_LEFT, BTN_RIGHT
};

static int score_chain_window;
static int score_mult_max = 1;
static int score_threshold_count = 1;
static int score_thresholds[8];
static int score_chain;
static int score_chain_timer;

static int scroll_key_count;
static uint32_t scroll_keys[16];
static int scroll_steps[16];

struct motion_cfg {
    int kind;
    int vx_q8;
    int vy_q8;
    int min_x;
    int max_x;
    int target_y;
    int hover_ticks;
};

struct fire_cfg {
    int present;
    int pattern;
    int cooldown;
    int first_delay;
    int tell;
    const uint8_t *projectile_asset;
    uint32_t proj_pixel_addr;
    int proj_width;
    int proj_height;
    int proj_hitbox_width;
    int proj_hitbox_height;
    int speed_y_q8;
    int speed_x_q8;
    int spread_q8;
    int damage;
};

struct player_shot {
    int32_t x_fp;
    int32_t y_fp;
    int active;
};

struct enemy {
    int active;
    const uint8_t *asset;
    uint32_t pixel_addr;
    int width;
    int height;
    int hitbox_width;
    int hitbox_height;
    int hp;
    int max_hp;
    int score_value;
    int32_t x_fp;
    int32_t y_fp;
    struct motion_cfg motion;
    struct fire_cfg fire;
    int fire_timer;
};

struct enemy_shot {
    int active;
    const uint8_t *asset;
    uint32_t pixel_addr;
    int32_t x_fp;
    int32_t y_fp;
    int32_t vx_q8;
    int32_t vy_q8;
    int width;
    int height;
    int hitbox_width;
    int hitbox_height;
    int damage;
};

static struct player_shot player_shots[PLAYER_SHOT_MAX];
static struct enemy enemies[ENEMY_MAX];
static struct enemy_shot enemy_shots[ENEMY_SHOT_MAX];

static uint16_t read_u16(const uint8_t *p)
{
    return (uint16_t)p[0] | (uint16_t)((uint16_t)p[1] << 8);
}

static void tile_record_name(int index, char name[15])
{
    static const char prefix[] = "shmup.tile.";

    memcpy(name, prefix, sizeof prefix);
    name[11] = (char)('0' + (index / 100) % 10);
    name[12] = (char)('0' + (index / 10) % 10);
    name[13] = (char)('0' + index % 10);
    name[14] = '\0';
}

static int16_t read_s16(const uint8_t *p)
{
    return (int16_t)read_u16(p);
}

static uint32_t read_u32(const uint8_t *p)
{
    return (uint32_t)p[0] | (uint32_t)p[1] << 8 |
           (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;
}

static void write_u16(uint8_t *p, uint16_t value)
{
    p[0] = (uint8_t)value;
    p[1] = (uint8_t)(value >> 8);
}

static void write_u32(uint8_t *p, uint32_t value)
{
    p[0] = (uint8_t)value;
    p[1] = (uint8_t)(value >> 8);
    p[2] = (uint8_t)(value >> 16);
    p[3] = (uint8_t)(value >> 24);
}

static uint32_t crc32_table[256];
static int crc32_table_ready;

static void crc32_init_table(void)
{
    uint32_t index;

    for (index = 0; index < 256u; index++) {
        uint32_t value = index;
        int bit;
        for (bit = 0; bit < 8; bit++)
            value = (value >> 1) ^ (0xEDB88320u & (0u - (value & 1u)));
        crc32_table[index] = value;
    }
    crc32_table_ready = 1;
}

static uint32_t crc32_bytes(const uint8_t *data, uint32_t size)
{
    uint32_t crc = 0xFFFFFFFFu;
    uint32_t index;

    if (!crc32_table_ready)
        crc32_init_table();
    for (index = 0; index < size; index++)
        crc = crc32_table[(crc ^ data[index]) & 0xFFu] ^ (crc >> 8);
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
    uint32_t behavior_offset;
    uint16_t asset_count;
    uint16_t behavior_count;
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
        asset_offset < 48 || asset_offset % 4 != 0 ||
        asset_offset + (uint32_t)asset_count * entry_bytes > total_bytes)
        return 0;

    behavior_offset = read_u32(pack + 32);
    behavior_count = read_u16(pack + 36);
    if (behavior_count == 0 || behavior_count > 4096 ||
        read_u16(pack + 38) != 12 || behavior_offset < 48 ||
        behavior_offset % 4 != 0 ||
        behavior_offset + (uint32_t)behavior_count * 12u > total_bytes)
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

static void load_tile_lookup(void)
{
    const uint8_t *pack = asset_data();
    uint32_t asset_offset = read_u32(pack + 24);
    uint16_t asset_count = read_u16(pack + 28);
    uint16_t index;
    int key;

    for (key = 0; key < 256; key++) {
        tile_addr[key] = 0u;
        tile_w[key] = 0u;
        tile_h[key] = 0u;
    }
    for (index = 0; index < asset_count; index++) {
        const uint8_t *entry = pack + asset_offset + (uint32_t)index * 32u;
        if (entry[4] != 4)
            continue;
        key = entry[6];
        if (key == 0)
            continue;
        tile_addr[key] = ASSET_BASE + read_u32(entry + 16);
        tile_w[key] = (uint8_t)read_u16(entry + 24);
        tile_h[key] = (uint8_t)read_u16(entry + 26);
    }
}

static int load_fire_block(const uint8_t *fire, struct fire_cfg *cfg,
                           int allow_disabled)
{
    const uint8_t *projectile;
    int pattern;

    cfg->present = 0;
    if (!fire)
        return 0;
    pattern = fire[0];
    if (pattern == 0 && allow_disabled) {
        int index;
        for (index = 0; index < 24; index++)
            if (fire[index] != 0)
                return 0;
        return 1;
    }
    if (pattern < 1 || pattern > 4)
        return 0;
    cfg->present = 1;
    cfg->pattern = pattern;
    cfg->cooldown = read_u16(fire + 2);
    cfg->first_delay = read_u16(fire + 4);
    cfg->tell = read_u16(fire + 6);
    projectile = find_asset_id(read_u32(fire + 8));
    if (!projectile || projectile[4] != 3)
        return 0;
    cfg->projectile_asset = projectile;
    cfg->proj_pixel_addr = ASSET_BASE + read_u32(projectile + 16);
    cfg->proj_width = read_u16(projectile + 24);
    cfg->proj_height = read_u16(projectile + 26);
    cfg->proj_hitbox_width = fire[19] ? fire[19] : cfg->proj_width;
    cfg->proj_hitbox_height = fire[20] ? fire[20] : cfg->proj_height;
    if (cfg->proj_width <= 0 || cfg->proj_height <= 0 ||
        cfg->proj_hitbox_width <= 0 || cfg->proj_hitbox_height <= 0)
        return 0;
    cfg->speed_y_q8 = read_s16(fire + 12);
    cfg->speed_x_q8 = read_s16(fire + 14);
    cfg->spread_q8 = read_u16(fire + 16);
    cfg->damage = fire[18];
    if (cfg->cooldown < 1 || cfg->cooldown > 3600 ||
        cfg->first_delay > 3600 || cfg->tell > 600 ||
        cfg->damage < 1 || fire[1] != 0 || fire[21] != 0 ||
        read_u16(fire + 22) != 0)
        return 0;
    if (pattern == 2) {
        if (cfg->speed_x_q8 < 0 || cfg->spread_q8 != 0)
            return 0;
    } else if (pattern == 3 || pattern == 4) {
        if (cfg->speed_x_q8 != 0 || cfg->spread_q8 == 0)
            return 0;
    } else {
        if (cfg->spread_q8 != 0)
            return 0;
    }
    return 1;
}

static int load_fire_cfg(uint32_t fire_id, struct fire_cfg *cfg)
{
    const uint8_t *fire;

    cfg->present = 0;
    if (fire_id == 0)
        return 1;
    fire = find_behavior(fire_id, 3);
    return load_fire_block(fire, cfg, 0);
}

static int load_motion_block(const uint8_t *motion, struct motion_cfg *cfg)
{
    int kind;

    if (!motion)
        return 0;
    kind = motion[0];
    if (kind < 0 || kind > 3 || motion[1] != 0 ||
        read_u16(motion + 2) != 0)
        return 0;
    cfg->kind = kind;
    cfg->vx_q8 = read_s16(motion + 4);
    cfg->vy_q8 = read_s16(motion + 6);
    cfg->min_x = read_s16(motion + 8);
    cfg->max_x = read_s16(motion + 10);
    cfg->target_y = read_s16(motion + 12);
    cfg->hover_ticks = read_u16(motion + 14);
    if (kind == 1) {
        if (cfg->vx_q8 == 0 || cfg->min_x < 0 ||
            cfg->min_x >= cfg->max_x || cfg->max_x > 959 ||
            cfg->target_y != 0 || cfg->hover_ticks != 0)
            return 0;
    } else if (kind == 2) {
        if (cfg->vx_q8 == 0 || cfg->min_x < 0 ||
            cfg->min_x >= cfg->max_x || cfg->max_x > 959 ||
            cfg->target_y != 0 || cfg->hover_ticks != 0)
            return 0;
    } else if (kind == 3) {
        if (cfg->vy_q8 != 0 || cfg->target_y != 0 ||
            cfg->hover_ticks != 0)
            return 0;
        if (cfg->vx_q8 != 0 &&
            (cfg->min_x < 0 || cfg->min_x >= cfg->max_x ||
             cfg->max_x > 959))
            return 0;
    } else {
        if (cfg->min_x != 0 || cfg->max_x != 0 ||
            cfg->target_y != 0 || cfg->hover_ticks != 0)
            return 0;
    }
    return 1;
}

static int load_motion_cfg(uint32_t motion_id, struct motion_cfg *cfg)
{
    return load_motion_block(find_behavior(motion_id, 2), cfg);
}

static const uint8_t *find_level_override(uint32_t asset_id)
{
    int index;

    for (index = 0; index < level_override_count; index++) {
        const uint8_t *entry = level_overrides + (uint32_t)index * 48u;
        if (read_u32(entry) == asset_id)
            return entry;
    }
    return 0;
}

static int validate_level_override(const uint8_t *entry)
{
    const uint8_t *asset = find_asset_id(read_u32(entry));
    uint16_t mask = read_u16(entry + 4);
    uint16_t hp = read_u16(entry + 6);
    struct motion_cfg motion;
    struct fire_cfg fire;
    int index;

    if (!asset || asset[4] != 2 || mask == 0 || (mask & ~7u) != 0 ||
        ((mask & 1u) != 0 ? (hp < 1 || hp > 255) : hp != 0))
        return 0;
    if ((mask & 2u) != 0) {
        if (!load_motion_block(entry + 8, &motion))
            return 0;
    } else {
        for (index = 8; index < 24; index++)
            if (entry[index] != 0)
                return 0;
    }
    if ((mask & 4u) != 0) {
        if (!load_fire_block(entry + 24, &fire, 1))
            return 0;
    } else {
        for (index = 24; index < 48; index++)
            if (entry[index] != 0)
                return 0;
    }
    return 1;
}

static int load_player_profiles(uint32_t ship_id, uint32_t weapon_id)
{
    const uint8_t *ship = find_behavior(ship_id, 5);
    const uint8_t *weapon = find_behavior(weapon_id, 6);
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
    player_pixel_addr = ASSET_BASE + read_u32(player_asset + 16);
    player_width = read_u16(player_asset + 24);
    player_height = read_u16(player_asset + 26);
    player_hitbox_width = read_u16(ship + 8);
    player_hitbox_height = read_u16(ship + 10);
    player_max_hull = read_u16(ship + 4);
    player_hull = player_max_hull;
    player_speed_q8_8 = read_u16(ship + 6);
    auto_repeat = (read_u16(weapon + 6) & 1u) != 0;

    fire = find_behavior(read_u32(weapon), 3);
    if (!fire || fire[0] != 1)
        return 0;
    projectile_id = read_u32(fire + 8);
    projectile_asset = find_asset_id(projectile_id);
    if (!projectile_asset || projectile_asset[4] != 3)
        return 0;
    projectile_pixel_addr = ASSET_BASE + read_u32(projectile_asset + 16);
    projectile_width = read_u16(projectile_asset + 24);
    projectile_height = read_u16(projectile_asset + 26);
    projectile_hitbox_width = fire[19] ? fire[19] : projectile_width;
    projectile_hitbox_height = fire[20] ? fire[20] : projectile_height;
    projectile_vy_q8_8 = read_s16(fire + 12);
    projectile_damage = fire[18];
    primary_cooldown = read_u16(fire + 2);
    return player_width > 0 && player_height > 0 &&
           player_hitbox_width > 0 && player_hitbox_height > 0 &&
           player_speed_q8_8 > 0 && player_max_hull > 0 &&
           projectile_width > 0 && projectile_height > 0 &&
           projectile_hitbox_width > 0 && projectile_hitbox_height > 0 &&
           projectile_vy_q8_8 < 0 && primary_cooldown > 0 &&
           projectile_damage > 0;
}

static int load_score_profile(uint32_t score_id)
{
    const uint8_t *p = find_behavior(score_id, 7);
    int index;

    if (!p)
        return 0;
    score_chain_window = read_u16(p);
    score_mult_max = p[2];
    score_threshold_count = p[3];
    if (score_chain_window < 1 || score_chain_window > 3600 ||
        score_mult_max < 1 || score_mult_max > 8 ||
        score_threshold_count < 1 || score_threshold_count > 8)
        return 0;
    for (index = 0; index < 8; index++)
        score_thresholds[index] = read_u16(p + 4 + index * 2);
    if (score_thresholds[0] != 0)
        return 0;
    for (index = 1; index < score_threshold_count; index++)
        if (score_thresholds[index] <= score_thresholds[index - 1])
            return 0;
    for (index = score_threshold_count; index < 8; index++)
        if (score_thresholds[index] != 0)
            return 0;
    return 1;
}

static int load_scroll_profile(uint32_t scroll_id)
{
    const uint8_t *p = find_behavior(scroll_id, 8);
    int count;
    int index;

    if (!p)
        return 0;
    count = p[0];
    if (count < 2 || count > 16 || p[1] != 0 || read_u16(p + 2) != 0)
        return 0;
    for (index = 0; index < count; index++) {
        const uint8_t *key = p + 4 + index * 8;
        int altitude = read_s16(key + 4);
        int step = key[6];
        int biome = key[7];

        if (altitude < 0 || altitude > 1000 ||
            step < 1 || step > 3 || biome < 0 || biome > 3)
            return 0;
        if (index > 0 && read_u32(key) <= scroll_keys[index - 1])
            return 0;
        scroll_keys[index] = read_u32(key);
        scroll_steps[index] = step;
    }
    scroll_key_count = count;
    return 1;
}

static int scroll_step_at(uint32_t distance)
{
    int index;
    int step = scroll_steps[0];

    for (index = 0; index < scroll_key_count; index++) {
        if (distance < scroll_keys[index])
            break;
        step = scroll_steps[index];
    }
    return step;
}

static void build_row_triggers(void)
{
    uint32_t distance = 0;
    int scroll = 0;
    int row = 1;

    row_scroll_distance[0] = 0;
    row_scroll_position[0] = 0;
    while (row < level_tile_rows) {
        distance += 2;
        scroll += scroll_step_at(distance);
        while (row < level_tile_rows && scroll >= row * TILE_SIZE) {
            row_scroll_distance[row++] = distance;
            row_scroll_position[row - 1] = scroll;
        }
    }
}

static uint32_t trigger_for_row(int row)
{
    uint32_t distance = row_scroll_distance[row];
    return level_clock == 1 ? distance / 2u : distance;
}

static int row_for_trigger(uint32_t trigger)
{
    uint32_t distance = level_clock == 1 ? trigger * 2u : trigger;
    int low = 0;
    int high = level_tile_rows;

    while (low + 1 < high) {
        int mid = low + (high - low) / 2;
        if (row_scroll_distance[mid] <= distance)
            low = mid;
        else
            high = mid;
    }
    return low;
}

static int load_level_header(const uint8_t *level, uint32_t bytes)
{
    const uint8_t *pack = asset_data();
    uint32_t total_bytes;
    uint16_t event_count;
    uint16_t override_count;
    uint16_t tile_rows;
    uint16_t chunk_count;
    uint32_t events_offset;
    uint32_t overrides_offset;
    uint32_t chunks_offset;
    int index;

    if (bytes < 80 || level[0] != 'S' || level[1] != 'M' ||
        level[2] != 'L' || level[3] != 'V' ||
        read_u16(level + 4) != 1 || read_u16(level + 6) != 80)
        return 0;
    total_bytes = read_u32(level + 8);
    if (total_bytes != bytes || total_bytes > 32768 ||
        crc32_bytes(level + 80, bytes - 80) != read_u32(level + 12))
        return 0;
    if (read_u32(level + 16) != read_u32(pack + 16) ||
        read_u32(level + 20) != read_u32(pack + 20))
        return 0;
    if (read_u32(level + 36) != 0)
        return 0;
    tile_rows = read_u16(level + 48);
    event_count = read_u16(level + 50);
    override_count = read_u16(level + 52);
    chunk_count = read_u16(level + 54);
    if (tile_rows < 1 || tile_rows > MAP_MAX_ROWS ||
        event_count > 512 || override_count > 128 ||
        chunk_count != (uint16_t)((tile_rows + 89) / 90))
        return 0;
    level_clock = level[56];
    if ((level_clock != 1 && level_clock != 2) ||
        level[57] != 0 || read_u16(level + 58) != MAP_COLS ||
        read_u32(level + 72) != 0 || read_u32(level + 76) != 0)
        return 0;
    events_offset = read_u32(level + 60);
    overrides_offset = read_u32(level + 64);
    chunks_offset = read_u32(level + 68);
    if (events_offset != 80 ||
        overrides_offset != 80u + (uint32_t)event_count * 24u ||
        chunks_offset != overrides_offset + (uint32_t)override_count * 48u ||
        chunks_offset + (uint32_t)chunk_count * 4u != total_bytes)
        return 0;
    for (index = 0; index < event_count; index++) {
        const uint8_t *ev = level + events_offset + (uint32_t)index * 24u;
        uint8_t opcode = ev[4];
        if (ev[5] != 0 || ev[7] != 0 || read_u32(ev + 20) != 0)
            return 0;
        if (opcode == 1) {
            const uint8_t *asset = find_asset_id(read_u32(ev + 8));
            const uint8_t *profile;
            struct motion_cfg motion;
            struct fire_cfg fire;
            int x = read_s16(ev + 12);
            int y = read_s16(ev + 14);
            int spacing_x = read_s16(ev + 16);
            int spacing_y = read_s16(ev + 18);

            if (ev[6] < 1 || ev[6] > 16 || !asset || asset[4] != 2)
                return 0;
            if (x < -2048 || x > 2047 || y < -2048 || y > 2047 ||
                spacing_x < -2048 || spacing_x > 2047 ||
                spacing_y < -2048 || spacing_y > 2047)
                return 0;
            profile = find_behavior(read_u32(asset + 8), 1);
            if (!profile || profile[0] == 0 ||
                (profile[1] & ~1u) != 0 || (profile[1] & 1u) != 0 ||
                read_u32(profile + 12) != 0 ||
                !load_motion_cfg(read_u32(profile + 4), &motion) ||
                !load_fire_cfg(read_u32(profile + 8), &fire))
                return 0;
        } else if (opcode == 2) {
            if (ev[6] != 0 || read_u32(ev + 8) != 0 ||
                read_s16(ev + 12) != 0 || read_s16(ev + 14) != 0 ||
                read_s16(ev + 16) != 0 || read_s16(ev + 18) != 0)
                return 0;
        } else {
            return 0;
        }
        if (index > 0 &&
            read_u32(ev) < read_u32(ev - 24))
            return 0;
    }
    for (index = 0; index < override_count; index++) {
        const uint8_t *entry =
            level + overrides_offset + (uint32_t)index * 48u;
        int previous;

        if (!validate_level_override(entry))
            return 0;
        for (previous = 0; previous < index; previous++)
            if (read_u32(entry) ==
                read_u32(level + overrides_offset +
                         (uint32_t)previous * 48u))
                return 0;
    }
    for (index = 0; index < chunk_count; index++) {
        uint32_t id = read_u32(level + chunks_offset + (uint32_t)index * 4u);
        int previous;

        if (id == 0)
            return 0;
        for (previous = 0; previous < index; previous++)
            if (id == read_u32(level + chunks_offset +
                               (uint32_t)previous * 4u))
                return 0;
    }
    level_ship_id = read_u32(level + 28);
    level_weapon_id = read_u32(level + 32);
    level_score_id = read_u32(level + 40);
    level_scroll_id = read_u32(level + 44);
    level_tile_rows = tile_rows;
    level_overrides = level + overrides_offset;
    level_override_count = override_count;
    memcpy(level_event_data, level + events_offset,
           (uint32_t)event_count * 24u);
    level_events = level_event_data;
    level_event_count = event_count;
    level_chunk_count = chunk_count;
    for (index = 0; index < chunk_count; index++)
        level_chunk_ids[index] =
            read_u32(level + chunks_offset + (uint32_t)index * 4u);
    level_event_cursor = 0;
    return 1;
}

static int decode_layer(const uint8_t *chunk, uint32_t chunk_bytes,
                        int layer, int first_row, int rows,
                        uint32_t *next_offset)
{
    const uint8_t *descriptor = chunk + 16 + layer * 16;
    uint32_t row_offsets = read_u32(descriptor + 4);
    uint32_t data_offset = read_u32(descriptor + 8);
    uint32_t data_bytes = read_u32(descriptor + 12);
    uint32_t row_end = row_offsets + (uint32_t)(rows + 1) * 2u;
    uint32_t expected_data = (row_end + 3u) & ~3u;
    uint32_t data_end = data_offset + data_bytes;
    uint32_t expected_next = (data_end + 3u) & ~3u;
    int row;

    if (descriptor[0] != (uint8_t)layer || descriptor[1] != 1 ||
        read_u16(descriptor + 2) != 0 || row_offsets != *next_offset ||
        data_offset != expected_data || data_bytes > 5400 ||
        expected_next > chunk_bytes)
        return 0;
    for (uint32_t pad = row_end; pad < data_offset; pad++)
        if (chunk[pad] != 0)
            return 0;
    for (uint32_t pad = data_end; pad < expected_next; pad++)
        if (chunk[pad] != 0)
            return 0;
    if (read_u16(chunk + row_offsets) != 0 ||
        read_u16(chunk + row_offsets + (uint32_t)rows * 2u) != data_bytes)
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
            if (cursor + 2u > data_offset + end)
                return 0;
            uint8_t run = chunk[cursor++];
            uint8_t tile = chunk[cursor++];
            int step;

            if (run == 0 || run > MAP_COLS || col + run > MAP_COLS ||
                (tile != 0 && tile_addr[tile] == 0u))
                return 0;
            for (step = 0; step < run; step++)
                map_cells[layer][(first_row + row) * MAP_COLS + col++] = tile;
        }
        if (col != MAP_COLS)
            return 0;
    }
    *next_offset = expected_next;
    return 1;
}

static int decode_chunk(const uint8_t *chunk, uint32_t chunk_bytes,
                        int expected_first_row, int expected_rows)
{
    int first_row;
    int rows;
    int layer;
    uint32_t next_offset = 64;

    if (chunk_bytes < 64 || chunk[0] != 'S' || chunk[1] != 'M' ||
        chunk[2] != 'T' || chunk[3] != 'C' || read_u16(chunk + 4) != 1 ||
        read_u16(chunk + 6) != 64 || chunk_bytes % 4u != 0 ||
        chunk[12] != MAP_COLS ||
        chunk[13] != MAP_LAYERS || read_u16(chunk + 14) != 0)
        return 0;
    first_row = read_u16(chunk + 8);
    rows = read_u16(chunk + 10);
    if (first_row != expected_first_row || rows != expected_rows ||
        rows < 1 || rows > 90 || first_row + rows > MAP_MAX_ROWS)
        return 0;
    for (layer = 0; layer < MAP_LAYERS; layer++)
        if (!decode_layer(chunk, chunk_bytes, layer, first_row, rows,
                          &next_offset))
            return 0;
    if (next_offset != chunk_bytes)
        return 0;
    if (first_row + rows > map_rows)
        map_rows = first_row + rows;
    return 1;
}

static void draw_map(int view_scroll_px, int view_top, int view_bottom)
{
    int first_row = view_scroll_px / TILE_SIZE;
    int last_row = (view_bottom - view_top + view_scroll_px - 1) /
                   TILE_SIZE;
    int layer;

    if (last_row >= map_rows)
        last_row = map_rows - 1;
    if (first_row < 0)
        first_row = 0;
    if (first_row > last_row)
        return;

    for (layer = 0; layer < MAP_LAYERS; layer++) {
        struct rgba_inst *batch = map_inst[layer];
        int count = 0;
        int row;
        int y = view_bottom - TILE_SIZE - first_row * TILE_SIZE +
                view_scroll_px;

        for (row = first_row; row <= last_row; row++, y -= TILE_SIZE) {
            const uint8_t *cells = &map_cells[layer][row * MAP_COLS];
            int x = 0;
            int col;

            for (col = 0; col < MAP_COLS; col++, x += TILE_SIZE) {
                uint8_t tile = cells[col];
                uint32_t addr;

                if (tile == 0)
                    continue;
                addr = tile_addr[tile];
                if (addr == 0u)
                    continue;
                batch[count].x = (int16_t)x;
                batch[count].y = (int16_t)y;
                batch[count].addr = addr;
                batch[count].w = tile_w[tile];
                batch[count].h = tile_h[tile];
                batch[count].bank = 0u;
                batch[count].flags = 0u;
                batch[count].alpha = 255u;
                batch[count].reserved[0] = 0u;
                batch[count].reserved[1] = 0u;
                batch[count].reserved[2] = 0u;
                count++;
            }
        }
        if (count > 0)
            arcade1_sprite_rgba_batch(batch, count,
                                      (int)sizeof(batch[0]));
    }
}

static int read_project_record(uint32_t id, uint16_t type,
                               uint8_t *buffer, uint32_t *bytes)
{
    arcade1_project_info_t info;

    if (arcade1_project_read(id, buffer, ARCADE1_PROJECT_MAX_RECORD,
                             &info) != A1P_OK ||
        info.type != type || info.version != 1 || info.size == 0)
        return 0;
    *bytes = info.size;
    return 1;
}

static int load_project_chunks(void)
{
    uint32_t chunks_offset = read_u32(level_payload + 68);
    uint32_t chunk_count = read_u16(level_payload + 54);

    map_rows = 0;
    for (uint32_t index = 0; index < chunk_count; index++) {
        uint32_t id = read_u32(level_payload + chunks_offset + index * 4u);
        uint32_t bytes;
        int first_row = (int)index * 90;
        int rows = level_tile_rows - first_row;

        if (rows > 90)
            rows = 90;
        if (!read_project_record(id, TILE_RECORD_TYPE, chunk_payload, &bytes) ||
            !decode_chunk(chunk_payload, bytes, first_row, rows))
            return 0;
    }
    return map_rows == level_tile_rows;
}

static int load_builtin_level(int tiny)
{
    const uint8_t *level = tiny ? tiny_level : test_level;
    uint32_t level_bytes = tiny ? (uint32_t)sizeof tiny_level :
                                  (uint32_t)sizeof test_level;
    const uint8_t *chunk = tiny ? tiny_chunk : test_chunk;
    uint32_t chunk_bytes = tiny ? (uint32_t)sizeof tiny_chunk :
                                  (uint32_t)sizeof test_chunk;
    int rows = tiny ? 1 : 90;

    level_record_id = 0;
    level_from_project = 0;
    memcpy(level_payload, level, level_bytes);
    if (!load_level_header(level_payload, level_bytes))
        return 0;
    map_rows = 0;
    memcpy(chunk_payload, chunk, chunk_bytes);
    return decode_chunk(chunk_payload, chunk_bytes, 0, rows) &&
           map_rows == level_tile_rows;
}

static int load_selected_level(int tiny)
{
    uint32_t project_state = arcade1_project_state();
    uint32_t id;
    uint32_t bytes;
    uint32_t status;

    if (project_state == A1P_STATE_NONE || project_state == A1P_STATE_EMPTY)
        return load_builtin_level(tiny);
    if (project_state == A1P_STATE_CORRUPT ||
        project_state == A1P_STATE_NEWER) {
        level_error = 1;
        return 0;
    }
    if (project_state != A1P_STATE_VALID) {
        level_error = 1;
        return 0;
    }

    status = arcade1_project_find(LEVEL_RECORD_NAME, &id);
    if (status == A1P_NOT_FOUND)
        return load_builtin_level(tiny);
    if (status != A1P_OK ||
        !read_project_record(id, LEVEL_RECORD_TYPE, level_payload, &bytes) ||
        !load_level_header(level_payload, bytes) || !load_project_chunks()) {
        level_error = 2;
        return 0;
    }
    level_record_id = id;
    level_from_project = 1;
    return 1;
}

static int encode_tile_chunk(int chunk_index, uint8_t *out, uint32_t *bytes)
{
    int first_row = chunk_index * 90;
    int rows = level_tile_rows - first_row;
    uint32_t next_offset = 64;
    int layer;

    if (rows > 90)
        rows = 90;
    if (rows < 1)
        return 0;
    memset(out, 0, 64);
    for (layer = 0; layer < MAP_LAYERS; layer++) {
        uint32_t row_offsets = next_offset;
        uint32_t row_end = row_offsets + (uint32_t)(rows + 1) * 2u;
        uint32_t data_offset = (row_end + 3u) & ~3u;
        uint32_t data_bytes = 0;
        uint32_t data_end;
        uint32_t padded_end;
        int row;
        uint8_t *descriptor = out + 16 + layer * 16;

        descriptor[0] = (uint8_t)layer;
        descriptor[1] = 1;
        write_u32(descriptor + 4, row_offsets);
        write_u32(descriptor + 8, data_offset);
        memset(out + row_end, 0, data_offset - row_end);
        write_u16(out + row_offsets, 0);
        for (row = 0; row < rows; row++) {
            const uint8_t *cells =
                map_cells[layer] + (first_row + row) * MAP_COLS;
            int col = 0;

            while (col < MAP_COLS) {
                uint8_t tile = cells[col];
                int run = 1;
                while (col + run < MAP_COLS &&
                       cells[col + run] == tile)
                    run++;
                if (data_bytes + 2u > 5400u)
                    return 0;
                out[data_offset + data_bytes++] = (uint8_t)run;
                out[data_offset + data_bytes++] = tile;
                col += run;
            }
            write_u16(out + row_offsets + (uint32_t)(row + 1) * 2u,
                      (uint16_t)data_bytes);
        }
        write_u32(descriptor + 12, data_bytes);
        data_end = data_offset + data_bytes;
        padded_end = (data_end + 3u) & ~3u;
        while (data_end < padded_end)
            out[data_end++] = 0;
        next_offset = padded_end;
    }
    if (next_offset > ARCADE1_PROJECT_MAX_RECORD)
        return 0;
    out[0] = 'S';
    out[1] = 'M';
    out[2] = 'T';
    out[3] = 'C';
    write_u16(out + 4, 1);
    write_u16(out + 6, 64);
    write_u16(out + 8, (uint16_t)first_row);
    write_u16(out + 10, (uint16_t)rows);
    out[12] = MAP_COLS;
    out[13] = MAP_LAYERS;
    *bytes = next_offset;
    return 1;
}

static int find_or_create_chunk_id(int index, uint32_t *id, int *exists)
{
    char name[15];
    uint32_t status;

    if (level_from_project) {
        *id = level_chunk_ids[index];
        *exists = 1;
        return *id != 0;
    }
    tile_record_name(index, name);
    status = arcade1_project_find(name, id);
    if (status == A1P_OK) {
        *exists = 1;
        return 1;
    }
    if (status == A1P_NOT_FOUND) {
        *id = 0;
        *exists = 0;
        return 1;
    }
    return 0;
}

static int save_level_project(void)
{
    uint32_t new_ids[MAP_CHUNK_MAX];
    int exists[MAP_CHUNK_MAX];
    uint32_t manifest_id = level_record_id;
    int create_manifest = manifest_id == 0;
    uint32_t status;
    uint32_t old_overrides_offset;
    uint32_t new_overrides_offset;
    uint32_t new_chunks_offset;
    uint32_t manifest_bytes;
    int index;

    if (level_event_count > MAP_EVENT_MAX ||
        level_chunk_count < 1 || level_chunk_count > MAP_CHUNK_MAX)
        return 0;
    old_overrides_offset = read_u32(level_payload + 64);
    new_overrides_offset = 80u + (uint32_t)level_event_count * 24u;
    new_chunks_offset = new_overrides_offset +
                        (uint32_t)level_override_count * 48u;
    manifest_bytes = new_chunks_offset + (uint32_t)level_chunk_count * 4u;
    if (manifest_bytes > ARCADE1_PROJECT_MAX_RECORD)
        return 0;
    if (create_manifest) {
        status = arcade1_project_find(LEVEL_RECORD_NAME, &manifest_id);
        if (status == A1P_OK)
            create_manifest = 0;
        else if (status != A1P_NOT_FOUND)
            return 0;
    }
    for (index = 0; index < level_chunk_count; index++) {
        arcade1_project_info_t info;

        if (!find_or_create_chunk_id(index, &new_ids[index], &exists[index]))
            return 0;
        if (exists[index] &&
            (arcade1_project_read(new_ids[index], chunk_payload,
                                  sizeof(chunk_payload), &info) != A1P_OK ||
             info.type != TILE_RECORD_TYPE || info.version != 1))
            return 0;
    }
    for (index = 0; index < level_chunk_count; index++) {
        uint32_t chunk_bytes;

        if (!encode_tile_chunk(index, chunk_payload, &chunk_bytes))
            return 0;
        if (exists[index]) {
            status = arcade1_project_update(new_ids[index],
                                            TILE_RECORD_TYPE, 1,
                                            chunk_payload, chunk_bytes);
        } else {
            char name[15];
            tile_record_name(index, name);
            status = arcade1_project_create(name, TILE_RECORD_TYPE, 1,
                                            chunk_payload, chunk_bytes,
                                            &new_ids[index]);
        }
        if (status != A1P_OK)
            return 0;
    }

    memcpy(chunk_payload, level_payload, 80);
    memcpy(chunk_payload + 80, level_event_data,
           (uint32_t)level_event_count * 24u);
    memcpy(chunk_payload + new_overrides_offset,
           level_payload + old_overrides_offset,
           (uint32_t)level_override_count * 48u);
    for (index = 0; index < level_chunk_count; index++)
        write_u32(chunk_payload + new_chunks_offset + (uint32_t)index * 4u,
                  new_ids[index]);
    write_u32(chunk_payload + 8, manifest_bytes);
    write_u16(chunk_payload + 50, (uint16_t)level_event_count);
    write_u32(chunk_payload + 64, new_overrides_offset);
    write_u32(chunk_payload + 68, new_chunks_offset);
    write_u32(chunk_payload + 12,
              crc32_bytes(chunk_payload + 80, manifest_bytes - 80u));

    if (create_manifest) {
        status = arcade1_project_create(LEVEL_RECORD_NAME, LEVEL_RECORD_TYPE,
                                        1, chunk_payload, manifest_bytes,
                                        &manifest_id);
    } else {
        status = arcade1_project_update(manifest_id, LEVEL_RECORD_TYPE, 1,
                                        chunk_payload, manifest_bytes);
    }
    if (status != A1P_OK)
        return 0;

    memcpy(level_payload, chunk_payload, manifest_bytes);
    level_record_id = manifest_id;
    level_from_project = 1;
    for (index = 0; index < level_chunk_count; index++)
        level_chunk_ids[index] = new_ids[index];
    level_overrides = level_payload + new_overrides_offset;
    editor_save_count++;
    return 1;
}

static int overlaps(int ax, int ay, int aw, int ah,
                    int bx, int by, int bw, int bh)
{
    return ax < bx + bw && ax + aw > bx &&
           ay < by + bh && ay + ah > by;
}

static int current_multiplier(void)
{
    int mult = 1;
    int index;

    for (index = 1; index < score_threshold_count; index++)
        if (score_chain >= score_thresholds[index])
            mult++;
    if (mult > score_mult_max)
        mult = score_mult_max;
    return mult;
}

static void add_kill_score(int base_score)
{
    score += base_score * current_multiplier();
    score_chain++;
    score_chain_timer = score_chain_window;
    kills++;
}

static int spawn_enemy(uint32_t asset_id, int x, int y)
{
    const uint8_t *asset = find_asset_id(asset_id);
    const uint8_t *profile;
    uint32_t profile_id;
    uint32_t motion_id;
    uint32_t fire_id;
    struct enemy *e = 0;
    struct motion_cfg motion;
    struct fire_cfg fire;
    const uint8_t *override;
    int index;
    int hitbox_w;
    int hitbox_h;

    if (!asset || asset[4] != 2)
        return 0;
    profile_id = read_u32(asset + 8);
    profile = find_behavior(profile_id, 1);
    if (!profile)
        return 0;
    if ((profile[1] & ~1u) != 0 || (profile[1] & 1u) != 0)
        return 0;
    motion_id = read_u32(profile + 4);
    fire_id = read_u32(profile + 8);
    if (read_u32(profile + 12) != 0)
        return 0;
    if (!load_motion_cfg(motion_id, &motion) ||
        !load_fire_cfg(fire_id, &fire))
        return 0;
    override = find_level_override(asset_id);
    if (override) {
        uint16_t mask = read_u16(override + 4);
        if ((mask & 2u) != 0 &&
            !load_motion_block(override + 8, &motion))
            return 0;
        if ((mask & 4u) != 0 &&
            !load_fire_block(override + 24, &fire, 1))
            return 0;
    }
    for (index = 0; index < ENEMY_MAX; index++) {
        if (!enemies[index].active) {
            e = &enemies[index];
            break;
        }
    }
    if (!e)
        return 0;
    hitbox_w = read_u16(profile + 16);
    hitbox_h = read_u16(profile + 18);
    if (hitbox_w == 0)
        hitbox_w = read_u16(asset + 24);
    if (hitbox_h == 0)
        hitbox_h = read_u16(asset + 26);
    e->active = 1;
    e->asset = asset;
    e->pixel_addr = ASSET_BASE + read_u32(asset + 16);
    e->width = read_u16(asset + 24);
    e->height = read_u16(asset + 26);
    e->hitbox_width = hitbox_w;
    e->hitbox_height = hitbox_h;
    e->hp = override && (read_u16(override + 4) & 1u) != 0
                ? read_u16(override + 6) : profile[0];
    e->max_hp = e->hp;
    e->score_value = read_u16(profile + 2);
    e->x_fp = (int32_t)x << 8;
    e->y_fp = (int32_t)y << 8;
    e->motion = motion;
    e->fire = fire;
    e->fire_timer = fire.present ? fire.first_delay : 0;
    enemies_alive++;
    return e->hp > 0 && e->width > 0 && e->height > 0 &&
           e->hitbox_width > 0 && e->hitbox_height > 0;
}

static void run_level_events(void)
{
    uint32_t now = level_clock == 1 ? (uint32_t)frame_no :
                                      (uint32_t)world_distance;

    while (level_event_cursor < level_event_count) {
        const uint8_t *ev = level_events +
                            (uint32_t)level_event_cursor * 24u;
        uint32_t trigger = read_u32(ev);
        uint8_t opcode = ev[4];

        if (trigger > now)
            break;
        if (opcode == 1) {
            int count = ev[6];
            int x = read_s16(ev + 12);
            int y = read_s16(ev + 14);
            int spacing_x = read_s16(ev + 16);
            int spacing_y = read_s16(ev + 18);
            uint32_t asset_id = read_u32(ev + 8);
            int copy;

            for (copy = 0; copy < count; copy++)
                (void)spawn_enemy(asset_id,
                                  x + copy * spacing_x,
                                  y + copy * spacing_y);
            level_event_cursor++;
        } else if (opcode == 2) {
            if (enemies_alive > 0)
                break;
            level_event_cursor++;
        } else {
            level_event_cursor = level_event_count;
            break;
        }
    }
}

static void update_enemy_motion(struct enemy *e, int scroll_step)
{
    int min_fp;
    int max_fp;

    if (e->motion.kind == 0) {
        e->x_fp += e->motion.vx_q8;
        e->y_fp += e->motion.vy_q8;
        return;
    }
    if (e->motion.kind == 1 || e->motion.kind == 3) {
        if (e->motion.kind == 1)
            e->y_fp += e->motion.vy_q8;
        else
            e->y_fp += scroll_step << 8;
        if (e->motion.vx_q8 != 0) {
            min_fp = e->motion.min_x << 8;
            max_fp = e->motion.max_x << 8;
            e->x_fp += e->motion.vx_q8;
            if (e->x_fp < min_fp) {
                e->x_fp = min_fp;
                e->motion.vx_q8 = -e->motion.vx_q8;
                if (e->motion.vx_q8 < 0)
                    e->motion.vx_q8 = -e->motion.vx_q8;
            } else if (e->x_fp > max_fp) {
                e->x_fp = max_fp;
                e->motion.vx_q8 = -e->motion.vx_q8;
                if (e->motion.vx_q8 > 0)
                    e->motion.vx_q8 = -e->motion.vx_q8;
            }
        }
        return;
    }
    {
        int speed = e->motion.vx_q8 < 0 ? -e->motion.vx_q8 :
                                          e->motion.vx_q8;
        int target_x = (px + player_width / 2) << 8;
        int delta = target_x - e->x_fp;

        if (delta > speed)
            delta = speed;
        else if (delta < -speed)
            delta = -speed;
        e->x_fp += delta;
        e->y_fp += e->motion.vy_q8;
        if (e->motion.min_x < e->motion.max_x) {
            min_fp = e->motion.min_x << 8;
            max_fp = e->motion.max_x << 8;
            if (e->x_fp < min_fp)
                e->x_fp = min_fp;
            else if (e->x_fp > max_fp)
                e->x_fp = max_fp;
        }
    }
}

static int spawn_enemy_shot(const struct fire_cfg *fire,
                            int x_fp, int y_fp, int vx_q8, int vy_q8)
{
    int index;

    for (index = 0; index < ENEMY_SHOT_MAX; index++) {
        struct enemy_shot *shot = &enemy_shots[index];
        if (shot->active)
            continue;
        shot->active = 1;
        shot->asset = fire->projectile_asset;
        shot->pixel_addr = fire->proj_pixel_addr;
        shot->x_fp = x_fp;
        shot->y_fp = y_fp;
        shot->vx_q8 = vx_q8;
        shot->vy_q8 = vy_q8;
        shot->width = fire->proj_width;
        shot->height = fire->proj_height;
        shot->hitbox_width = fire->proj_hitbox_width;
        shot->hitbox_height = fire->proj_hitbox_height;
        shot->damage = fire->damage;
        enemy_shots_alive++;
        return 1;
    }
    return 0;
}

static void fire_enemy_weapon(struct enemy *e)
{
    const struct fire_cfg *fire = &e->fire;
    int x_fp = e->x_fp;
    int y_fp = e->y_fp;

    if (!fire->present)
        return;
    if (fire->pattern == 1) {
        (void)spawn_enemy_shot(fire, x_fp, y_fp,
                               fire->speed_x_q8, fire->speed_y_q8);
    } else if (fire->pattern == 2) {
        int target_x = (px + player_width / 2) << 8;
        int target_y = (py + player_height / 2) << 8;
        int dx_fp = target_x - x_fp;
        int dy_fp = target_y - y_fp;
        int dx = dx_fp >> 8;
        int dy = dy_fp >> 8;
        int denom = dy < 0 ? -dy : dy;
        int vx;

        if (denom < 1)
            denom = 1;
        vx = (fire->speed_y_q8 * dx) / denom;
        if (vx > fire->speed_x_q8)
            vx = fire->speed_x_q8;
        if (vx < -fire->speed_x_q8)
            vx = -fire->speed_x_q8;
        (void)spawn_enemy_shot(fire, x_fp, y_fp, vx, fire->speed_y_q8);
    } else if (fire->pattern == 3) {
        int d;
        for (d = -1; d <= 1; d++)
            (void)spawn_enemy_shot(fire, x_fp, y_fp,
                                   d * fire->spread_q8, fire->speed_y_q8);
    } else {
        int d;
        for (d = -2; d <= 2; d++)
            (void)spawn_enemy_shot(fire, x_fp, y_fp,
                                   d * fire->spread_q8, fire->speed_y_q8);
    }
}

static void update_enemies(int scroll_step)
{
    int index;

    for (index = 0; index < ENEMY_MAX; index++) {
        struct enemy *e = &enemies[index];
        int y_px;

        if (!e->active)
            continue;
        update_enemy_motion(e, scroll_step);
        y_px = e->y_fp >> 8;
        if (y_px > SCREEN_H || y_px < -320) {
            e->active = 0;
            enemies_alive--;
            continue;
        }
        if (e->fire.present) {
            if (e->fire_timer > 0)
                e->fire_timer--;
            if (e->fire_timer == 0) {
                fire_enemy_weapon(e);
                e->fire_timer = e->fire.cooldown;
            }
        }
    }
}

static void reset_flight(void)
{
    int index;

    state = STATE_PLAY;
    frame_no = 0;
    world_distance = 0;
    scroll_px = 0;
    px_fp = START_X << 8;
    py_fp = START_Y << 8;
    px = START_X;
    py = START_Y;
    player_hull = player_max_hull;
    lives = LIVES_START;
    invuln = INITIAL_INVULN;
    fire_cooldown = 0;
    score = 0;
    kills = 0;
    shots_fired = 0;
    enemies_alive = 0;
    enemy_shots_alive = 0;
    score_chain = 0;
    score_chain_timer = 0;
    editor_test_active = 0;
    level_event_cursor = 0;
    for (index = 0; index < PLAYER_SHOT_MAX; index++)
        player_shots[index].active = 0;
    for (index = 0; index < ENEMY_MAX; index++)
        enemies[index].active = 0;
    for (index = 0; index < ENEMY_SHOT_MAX; index++)
        enemy_shots[index].active = 0;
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
    int max_x_fp = (SCREEN_W - player_width) << 8;
    int min_y_fp = 34 << 8;
    int max_y_fp = (SCREEN_H - player_height) << 8;
    int index;

    if (pad & BTN_LEFT)
        px_fp -= player_speed_q8_8;
    if (pad & BTN_RIGHT)
        px_fp += player_speed_q8_8;
    if (pad & BTN_UP)
        py_fp -= player_speed_q8_8;
    if (pad & BTN_DOWN)
        py_fp += player_speed_q8_8;
    if (px_fp < 0)
        px_fp = 0;
    else if (px_fp > max_x_fp)
        px_fp = max_x_fp;
    if (py_fp < min_y_fp)
        py_fp = min_y_fp;
    else if (py_fp > max_y_fp)
        py_fp = max_y_fp;
    px = px_fp >> 8;
    py = py_fp >> 8;

    if (fire_cooldown > 0)
        fire_cooldown--;
    if ((pad & BTN_A) && fire_cooldown == 0)
        fire_primary();
    if (!auto_repeat && !(pad & BTN_A))
        fire_cooldown = 0;

    for (index = 0; index < PLAYER_SHOT_MAX; index++) {
        struct player_shot *shot = &player_shots[index];
        int x;
        int y;
        if (!shot->active)
            continue;
        shot->y_fp += projectile_vy_q8_8;
        x = shot->x_fp >> 8;
        y = shot->y_fp >> 8;
        if (y < -48 || y > 548 || x < -24 || x > 984)
            shot->active = 0;
    }
}

static void update_enemy_shots(void)
{
    int index;

    for (index = 0; index < ENEMY_SHOT_MAX; index++) {
        struct enemy_shot *shot = &enemy_shots[index];
        int x;
        int y;

        if (!shot->active)
            continue;
        shot->x_fp += shot->vx_q8;
        shot->y_fp += shot->vy_q8;
        x = shot->x_fp >> 8;
        y = shot->y_fp >> 8;
        if (y < -48 || y > 548 || x < -24 || x > 984) {
            shot->active = 0;
            enemy_shots_alive--;
        }
    }
}

static void damage_player(int damage)
{
    if ((state != STATE_PLAY && state != STATE_TEST_PLAY) ||
        invuln > 0 || damage <= 0)
        return;
    player_hull -= damage;
    if (player_hull > 0) {
        invuln = HIT_INVULN;
        score_chain /= 2;
        if (score_chain == 0)
            score_chain_timer = 0;
        return;
    }
    score_chain = 0;
    score_chain_timer = 0;
    lives--;
    if (lives <= 0) {
        lives = 0;
        player_hull = 0;
        invuln = 0;
        state = STATE_LOSE;
        return;
    }
    player_hull = player_max_hull;
    px_fp = START_X << 8;
    py_fp = START_Y << 8;
    px = START_X;
    py = START_Y;
    invuln = RESPAWN_INVULN;
}

static void collide_player_shots(void)
{
    int shot_index;
    int enemy_index;

    for (shot_index = 0; shot_index < PLAYER_SHOT_MAX; shot_index++) {
        struct player_shot *shot = &player_shots[shot_index];
        int sx;
        int sy;

        if (!shot->active)
            continue;
        sx = (shot->x_fp >> 8) - projectile_hitbox_width / 2;
        sy = (shot->y_fp >> 8) - projectile_hitbox_height / 2;
        for (enemy_index = 0; enemy_index < ENEMY_MAX; enemy_index++) {
            struct enemy *e = &enemies[enemy_index];
            int ex;
            int ey;

            if (!e->active)
                continue;
            ex = (e->x_fp >> 8) - e->hitbox_width / 2;
            ey = (e->y_fp >> 8) - e->hitbox_height / 2;
            if (!overlaps(sx, sy,
                          projectile_hitbox_width, projectile_hitbox_height,
                          ex, ey, e->hitbox_width, e->hitbox_height))
                continue;
            shot->active = 0;
            e->hp -= projectile_damage;
            if (e->hp <= 0) {
                e->active = 0;
                enemies_alive--;
                add_kill_score(e->score_value);
            }
            break;
        }
    }
}

static void collide_player_damage(void)
{
    int plx;
    int ply;
    int index;

    if ((state != STATE_PLAY && state != STATE_TEST_PLAY) || invuln > 0)
        return;
    plx = px + (player_width - player_hitbox_width) / 2;
    ply = py + (player_height - player_hitbox_height) / 2;

    for (index = 0; index < ENEMY_SHOT_MAX; index++) {
        struct enemy_shot *shot = &enemy_shots[index];
        int sx;
        int sy;

        if (!shot->active)
            continue;
        sx = (shot->x_fp >> 8) - shot->hitbox_width / 2;
        sy = (shot->y_fp >> 8) - shot->hitbox_height / 2;
        if (!overlaps(sx, sy, shot->hitbox_width, shot->hitbox_height,
                      plx, ply, player_hitbox_width, player_hitbox_height))
            continue;
        shot->active = 0;
        enemy_shots_alive--;
        damage_player(shot->damage);
        return;
    }

    for (index = 0; index < ENEMY_MAX; index++) {
        struct enemy *e = &enemies[index];
        int ex;
        int ey;

        if (!e->active)
            continue;
        ex = (e->x_fp >> 8) - e->hitbox_width / 2;
        ey = (e->y_fp >> 8) - e->hitbox_height / 2;
        if (!overlaps(ex, ey, e->hitbox_width, e->hitbox_height,
                      plx, ply, player_hitbox_width, player_hitbox_height))
            continue;
        e->active = 0;
        enemies_alive--;
        damage_player(RAM_DAMAGE);
        return;
    }
}

static void update_score_chain(void)
{
    if (score_chain_timer > 0) {
        score_chain_timer--;
        if (score_chain_timer == 0)
            score_chain = 0;
    }
}

static void draw_player(void)
{
    int index;

    if (invuln == 0 || ((invuln / 4) & 1) == 0)
        arcade1_sprite_rgba(px, py,
            (const void *)(uintptr_t)player_pixel_addr,
            player_width, player_height, 0);
    for (index = 0; index < PLAYER_SHOT_MAX; index++) {
        const struct player_shot *shot = &player_shots[index];
        if (!shot->active)
            continue;
        arcade1_sprite_rgba((shot->x_fp >> 8) - projectile_width / 2,
            (shot->y_fp >> 8) - projectile_height / 2,
            (const void *)(uintptr_t)projectile_pixel_addr,
            projectile_width, projectile_height, 0);
    }
}

static void draw_enemies(void)
{
    int index;

    for (index = 0; index < ENEMY_MAX; index++) {
        const struct enemy *e = &enemies[index];
        if (!e->active)
            continue;
        arcade1_sprite_rgba((e->x_fp >> 8) - e->width / 2,
            (e->y_fp >> 8) - e->height / 2,
            (const void *)(uintptr_t)e->pixel_addr,
            e->width, e->height, 0);
    }
    for (index = 0; index < ENEMY_SHOT_MAX; index++) {
        const struct enemy_shot *shot = &enemy_shots[index];
        if (!shot->active)
            continue;
        arcade1_sprite_rgba((shot->x_fp >> 8) - shot->width / 2,
            (shot->y_fp >> 8) - shot->height / 2,
            (const void *)(uintptr_t)shot->pixel_addr,
            shot->width, shot->height, 0);
    }
}

static void draw_hud(void)
{
    unsigned color = arcade1_rgb(230, 238, 245);

    arcade1_rect(0, 0, 448, 30, arcade1_rgb(5, 9, 16));
    text_draw(8, 8, "SCORE", color);
    text_u32(56, 8, (unsigned)score, 6, color);
    text_draw(112, 8, "LIVES", color);
    text_u32(160, 8, (unsigned)lives, 1, color);
    text_draw(184, 8, "HULL", color);
    text_u32(232, 8, (unsigned)player_hull, 2, color);
    text_draw(264, 8, "FOES", color);
    text_u32(312, 8, (unsigned)enemies_alive, 2, color);
    text_draw(344, 8, "SHOTS", color);
    text_u32(400, 8, (unsigned)shots_fired, 3, color);
}

static void draw_end_screen(int win)
{
    unsigned title_color = win ? arcade1_rgb(120, 240, 150) :
                                 arcade1_rgb(255, 90, 80);
    unsigned text_color = arcade1_rgb(230, 238, 245);

    arcade1_clear(win ? arcade1_rgb(8, 26, 38) :
                       arcade1_rgb(34, 8, 14));
    text_draw(win ? 436 : 444, 210, win ? "STAGE CLEAR" : "GAME OVER",
              title_color);
    text_draw(432, 260, "SCORE", text_color);
    text_u32(480, 260, (unsigned)score, 6, text_color);
    text_draw(436, 310, "PRESS START", arcade1_rgb(220, 220, 160));
}

static int find_enemy_asset(void)
{
    const uint8_t *pack = asset_data();
    uint32_t offset = read_u32(pack + 24);
    uint16_t count = read_u16(pack + 28);
    uint16_t index;

    for (index = 0; index < count; index++) {
        const uint8_t *entry = pack + offset + (uint32_t)index * 32u;
        if (entry[4] == 2)
            return (int)read_u32(entry);
    }
    return 0;
}

static void editor_keep_cursor_visible(void)
{
    int desired = editor_cursor_row * TILE_SIZE -
                  (EDIT_VIEW_ROWS / 2) * TILE_SIZE;
    int max_scroll = (level_tile_rows - 1) * TILE_SIZE;

    if (desired < 0)
        desired = 0;
    if (desired > max_scroll)
        desired = max_scroll;
    editor_scroll_px = desired;
}

static void editor_update_probe(void)
{
    int index;
    int x = editor_cursor_x * TILE_SIZE + TILE_SIZE / 2;
    uint32_t trigger = trigger_for_row(editor_cursor_row);

    editor_probe_tile = editor_layer < MAP_LAYERS
        ? map_cells[editor_layer][editor_cursor_row * MAP_COLS +
                                  editor_cursor_x] : 0;
    editor_probe_enemy_count = 0;
    for (index = 0; index < level_event_count; index++) {
        const uint8_t *event = level_event_data + (uint32_t)index * 24u;
        int count;
        int spacing;
        int copy;

        if (event[4] != 1 || read_u32(event) != trigger)
            continue;
        count = event[6];
        spacing = read_s16(event + 16);
        for (copy = 0; copy < count; copy++) {
            if (read_s16(event + 12) + copy * spacing == x) {
                editor_probe_enemy_count++;
                break;
            }
        }
    }
}

static void editor_paint_selection(int erase)
{
    int row;
    int col;
    int value = erase ? 0 : editor_tile_id;

    for (row = editor_cursor_row;
         row < editor_cursor_row + editor_selection_h && row < map_rows;
         row++) {
        for (col = editor_cursor_x;
             col < editor_cursor_x + editor_selection_w && col < MAP_COLS;
             col++) {
            uint8_t *cell =
                &map_cells[editor_layer][row * MAP_COLS + col];
            if (*cell != (uint8_t)value)
                editor_dirty = 1;
            *cell = (uint8_t)value;
            editor_paint_count++;
        }
    }
}

static int editor_insert_enemy(void)
{
    uint32_t trigger = trigger_for_row(editor_cursor_row);
    int x = editor_cursor_x * TILE_SIZE + TILE_SIZE / 2;
    int insert = 0;
    int index;
    uint8_t *event;

    if (level_event_count >= MAP_EVENT_MAX || editor_enemy_asset_id == 0)
        return 0;
    while (insert < level_event_count) {
        const uint8_t *existing =
            level_event_data + (uint32_t)insert * 24u;
        if (existing[4] == 2 || read_u32(existing) > trigger)
            break;
        insert++;
    }
    for (index = level_event_count; index > insert; index--) {
        int byte;
        for (byte = 0; byte < 24; byte++)
            level_event_data[index * 24 + byte] =
                level_event_data[(index - 1) * 24 + byte];
    }
    event = level_event_data + (uint32_t)insert * 24u;
    memset(event, 0, 24);
    write_u32(event, trigger);
    event[4] = 1;
    event[6] = (uint8_t)editor_enemy_count;
    write_u32(event + 8, editor_enemy_asset_id);
    write_u16(event + 12, (uint16_t)x);
    write_u16(event + 14, SCREEN_H - TILE_SIZE / 2);
    write_u16(event + 16, (uint16_t)editor_enemy_spacing);
    level_event_count++;
    editor_enemy_place_count++;
    editor_dirty = 1;
    return 1;
}

static int editor_remove_enemy(void)
{
    uint32_t trigger = trigger_for_row(editor_cursor_row);
    int x = editor_cursor_x * TILE_SIZE + TILE_SIZE / 2;
    int index;

    for (index = 0; index < level_event_count; index++) {
        const uint8_t *event = level_event_data + (uint32_t)index * 24u;
        int count;
        int spacing;
        int copy;

        if (event[4] != 1 || read_u32(event) != trigger)
            continue;
        count = event[6];
        spacing = read_s16(event + 16);
        for (copy = 0; copy < count; copy++) {
            if (read_s16(event + 12) + copy * spacing != x)
                continue;
            for (; index + 1 < level_event_count; index++) {
                int byte;
                for (byte = 0; byte < 24; byte++)
                    level_event_data[index * 24 + byte] =
                        level_event_data[(index + 1) * 24 + byte];
            }
            level_event_count--;
            editor_enemy_remove_count++;
            editor_dirty = 1;
            return 1;
        }
    }
    return 0;
}

static void editor_next_tile(int direction)
{
    int next = editor_tile_id;
    int tries;

    for (tries = 0; tries < 255; tries++) {
        next += direction;
        if (next < 1)
            next = 255;
        else if (next > 255)
            next = 1;
        if (tile_addr[next] != 0u) {
            editor_tile_id = next;
            editor_tile_choice_count++;
            return;
        }
    }
}

static void editor_reset_repeaters(void)
{
    memset(editor_repeat_held, 0, sizeof editor_repeat_held);
    memset(editor_repeat_timer, 0, sizeof editor_repeat_timer);
}

static unsigned editor_repeat(unsigned pad, int context, int enabled)
{
    unsigned pressed = 0;
    int direction;

    for (direction = 0; direction < 4; direction++) {
        unsigned button = editor_directions[direction];
        uint8_t *held = &editor_repeat_held[context][direction];
        uint8_t *timer = &editor_repeat_timer[context][direction];

        if (!enabled || !(pad & button)) {
            *held = 0;
            *timer = 0;
        } else if (!*held) {
            *held = 1;
            *timer = 15;
            pressed |= button;
        } else if (*timer > 0) {
            (*timer)--;
        } else {
            *timer = 3;
            pressed |= button;
        }
    }
    return pressed;
}

static void editor_track_button(unsigned pad, unsigned button,
                                unsigned cancel_mask, int *held,
                                int *cancelled, int *released)
{
    if (pad & button) {
        if (!*held) {
            *held = 1;
            *cancelled = 0;
        }
        if (pad & cancel_mask)
            *cancelled = 1;
    } else if (*held) {
        if (prev_pad & cancel_mask)
            *cancelled = 1;
        *released = !*cancelled;
        *held = 0;
        *cancelled = 0;
    }
}

static void editor_enter(unsigned pad)
{
    state = STATE_EDITOR;
    editor_cursor_x = MAP_COLS / 2;
    editor_cursor_row = 0;
    editor_layer = 0;
    editor_selection_w = 1;
    editor_selection_h = 1;
    editor_scroll_px = 0;
    editor_dirty = 0;
    editor_reload_confirmation = 0;
    editor_status = 0;
    editor_start_pending = 0;
    editor_test_chord_handled = 0;
    editor_reload_chord_handled = 0;
    editor_a_held = (pad & BTN_A) != 0;
    editor_a_cancelled = editor_a_held;
    editor_b_held = (pad & BTN_B) != 0;
    editor_b_cancelled = editor_b_held;
    editor_select_held = (pad & BTN_SELECT) != 0;
    editor_select_cancelled = editor_select_held;
    editor_reset_repeaters();
    if (tile_addr[editor_tile_id] == 0u) {
        int tile;
        for (tile = 1; tile < 256; tile++)
            if (tile_addr[tile] != 0u) {
                editor_tile_id = tile;
                break;
            }
    }
}

static void editor_return_from_test(void)
{
    state = STATE_EDITOR;
    editor_test_active = 0;
    editor_a_held = 1;
    editor_a_cancelled = 1;
    editor_b_held = 1;
    editor_b_cancelled = 1;
    editor_select_held = 1;
    editor_select_cancelled = 1;
    editor_start_pending = 0;
    editor_reset_repeaters();
    editor_cursor_x = editor_test_cursor_x;
    editor_cursor_row = editor_test_cursor_row;
    editor_return_count++;
}

static void editor_start_test(void)
{
    uint32_t distance = row_scroll_distance[editor_cursor_row];
    uint32_t now;

    editor_test_cursor_x = editor_cursor_x;
    editor_test_cursor_row = editor_cursor_row;
    reset_flight();
    world_distance = (int)distance;
    frame_no = level_clock == 1 ? (int)(distance / 2u) : 0;
    scroll_px = row_scroll_position[editor_cursor_row];
    px_fp = (editor_cursor_x * TILE_SIZE + TILE_SIZE / 2 -
             player_width / 2) << 8;
    px = px_fp >> 8;
    now = level_clock == 1 ? (uint32_t)frame_no : (uint32_t)world_distance;
    while (level_event_cursor < level_event_count &&
           read_u32(level_event_data +
                    (uint32_t)level_event_cursor * 24u) < now)
        level_event_cursor++;
    state = STATE_TEST_PLAY;
    editor_test_active = 1;
    editor_start_pending = 0;
    editor_reset_repeaters();
    editor_test_count++;
}

static int editor_reload_level(void)
{
    if (!load_selected_level(0) ||
        !load_player_profiles(level_ship_id, level_weapon_id) ||
        !load_score_profile(level_score_id) ||
        !load_scroll_profile(level_scroll_id)) {
        editor_status = 6;
        return 0;
    }
    build_row_triggers();
    if (editor_cursor_row >= level_tile_rows)
        editor_cursor_row = level_tile_rows - 1;
    if (editor_cursor_x >= MAP_COLS)
        editor_cursor_x = MAP_COLS - 1;
    editor_keep_cursor_visible();
    editor_dirty = 0;
    editor_reload_confirmation = 0;
    editor_reset_repeaters();
    editor_reload_count++;
    editor_status = 2;
    editor_update_probe();
    return 1;
}

static void update_editor(unsigned pad)
{
    unsigned directions = pad & (BTN_UP | BTN_DOWN | BTN_LEFT | BTN_RIGHT);
    unsigned move_pressed;
    unsigned resize_pressed;
    unsigned option_pressed;
    int action_a = 0;
    int action_b = 0;
    int select_release = 0;
    int select_chord;
    int resize_chord;
    int start_edge = (pad & BTN_START) && !(prev_pad & BTN_START);
    int start_release = !(pad & BTN_START) && (prev_pad & BTN_START);

    editor_track_button(pad, BTN_A,
                        BTN_UP | BTN_DOWN | BTN_LEFT | BTN_RIGHT | BTN_START,
                        &editor_a_held, &editor_a_cancelled, &action_a);
    editor_track_button(pad, BTN_B,
                        BTN_UP | BTN_DOWN | BTN_LEFT | BTN_RIGHT | BTN_START,
                        &editor_b_held, &editor_b_cancelled, &action_b);
    editor_track_button(pad, BTN_SELECT,
                        BTN_UP | BTN_DOWN | BTN_LEFT | BTN_RIGHT,
                        &editor_select_held, &editor_select_cancelled,
                        &select_release);
    if ((pad & (BTN_A | BTN_B)) == (BTN_A | BTN_B)) {
        editor_a_cancelled = 1;
        editor_b_cancelled = 1;
        action_a = 0;
        action_b = 0;
    }

    select_chord = (pad & BTN_SELECT) && directions;
    resize_chord = editor_layer < MAP_LAYERS &&
                   (pad & BTN_A) && directions && !select_chord;
    if (!(pad & BTN_A) || !(pad & BTN_START))
        editor_test_chord_handled = 0;
    if (!(pad & BTN_B) || !(pad & BTN_START))
        editor_reload_chord_handled = 0;

    if (editor_reload_confirmation) {
        if (action_a) {
            (void)editor_reload_level();
        } else if (action_b) {
            editor_reload_confirmation = 0;
            editor_status = 8;
        }
        return;
    }
    if ((pad & (BTN_A | BTN_START)) == (BTN_A | BTN_START) &&
        !editor_test_chord_handled) {
        editor_test_chord_handled = 1;
        editor_a_cancelled = 1;
        editor_start_pending = 0;
        editor_start_test();
        return;
    }
    if ((pad & (BTN_B | BTN_START)) == (BTN_B | BTN_START) &&
        !editor_reload_chord_handled) {
        editor_reload_chord_handled = 1;
        editor_b_cancelled = 1;
        editor_start_pending = 0;
        if (editor_dirty) {
            editor_reload_confirmation = 1;
            editor_status = 7;
        } else {
            (void)editor_reload_level();
        }
        return;
    }
    if (start_edge)
        editor_start_pending = 1;
    if (start_release && editor_start_pending) {
        editor_start_pending = 0;
        if (save_level_project()) {
            editor_dirty = 0;
            editor_status = 1;
        } else {
            editor_status = 6;
        }
        return;
    }
    move_pressed = editor_repeat(pad, EDIT_REPEAT_MOVE,
                                 directions && !select_chord &&
                                 !resize_chord);
    resize_pressed = editor_repeat(pad, EDIT_REPEAT_RESIZE, resize_chord);
    option_pressed = editor_repeat(pad, EDIT_REPEAT_OPTIONS, select_chord);

    if (select_release) {
        editor_layer = (editor_layer + 1) % (MAP_LAYERS + 1);
        editor_status = 0;
    }
    if (select_chord && option_pressed) {
        if (editor_layer == 3) {
            if (option_pressed & BTN_UP) {
                if (editor_enemy_count < 16)
                    editor_enemy_count++;
            } else if (option_pressed & BTN_DOWN) {
                if (editor_enemy_count > 1)
                    editor_enemy_count--;
            } else if (option_pressed & BTN_RIGHT) {
                if (editor_enemy_spacing < 256)
                    editor_enemy_spacing += 8;
            } else if (option_pressed & BTN_LEFT) {
                if (editor_enemy_spacing > 0)
                    editor_enemy_spacing -= 8;
            }
        } else if (option_pressed & BTN_RIGHT) {
            editor_next_tile(1);
        } else if (option_pressed & BTN_LEFT) {
            editor_next_tile(-1);
        }
        return;
    }
    if (resize_chord) {
        if ((resize_pressed & BTN_RIGHT) && editor_selection_w < MAP_COLS -
                                                     editor_cursor_x)
            editor_selection_w++;
        else if ((resize_pressed & BTN_LEFT) && editor_selection_w > 1)
            editor_selection_w--;
        else if ((resize_pressed & BTN_DOWN) && editor_selection_h < map_rows -
                                                        editor_cursor_row)
            editor_selection_h++;
        else if ((resize_pressed & BTN_UP) && editor_selection_h > 1)
            editor_selection_h--;
        return;
    }
    if (move_pressed) {
        if ((move_pressed & BTN_LEFT) && editor_cursor_x > 0)
            editor_cursor_x--;
        if ((move_pressed & BTN_RIGHT) && editor_cursor_x + 1 < MAP_COLS)
            editor_cursor_x++;
        if ((move_pressed & BTN_UP) && editor_cursor_row + 1 < map_rows)
            editor_cursor_row++;
        if ((move_pressed & BTN_DOWN) && editor_cursor_row > 0)
            editor_cursor_row--;
        if (editor_selection_w > MAP_COLS - editor_cursor_x)
            editor_selection_w = MAP_COLS - editor_cursor_x;
        if (editor_selection_h > map_rows - editor_cursor_row)
            editor_selection_h = map_rows - editor_cursor_row;
        editor_keep_cursor_visible();
    }
    if (editor_layer == MAP_LAYERS) {
        if (action_a) {
            if (editor_insert_enemy())
                editor_status = 3;
        } else if (action_b) {
            if (editor_remove_enemy())
                editor_status = 4;
        }
    } else if (action_a) {
        editor_paint_selection(0);
        editor_status = 5;
    } else if (action_b) {
        editor_paint_selection(1);
        editor_status = 5;
    }
    editor_update_probe();
}

static void draw_editor_enemies(void)
{
    int marker_count = 0;
    int index;

    for (index = 0; index < level_event_count; index++) {
        const uint8_t *event = level_event_data + (uint32_t)index * 24u;
        const uint8_t *asset;
        int row;
        int x;
        int y;
        int copy;
        int count;
        int spacing;

        if (event[4] != 1)
            continue;
        asset = find_asset_id(read_u32(event + 8));
        if (!asset)
            continue;
        row = row_for_trigger(read_u32(event));
        x = read_s16(event + 12);
        y = EDIT_VIEW_BOTTOM - TILE_SIZE / 2 - row * TILE_SIZE +
            editor_scroll_px;
        count = event[6];
        spacing = read_s16(event + 16);
        if (read_u16(asset + 24) > 255 || read_u16(asset + 26) > 255)
            continue;
        if (y < EDIT_VIEW_TOP - 16 || y > EDIT_VIEW_BOTTOM + 16)
            continue;
        for (copy = 0; copy < count; copy++) {
            int marker_x = x + copy * spacing;
            if (marker_x < -8 || marker_x >= SCREEN_W + 8)
                continue;
            if (marker_count >= MAP_VIS_ROWS * MAP_COLS)
                goto submit_batch;
            editor_enemy_inst[marker_count].x =
                (int16_t)(marker_x - read_u16(asset + 24) / 2);
            editor_enemy_inst[marker_count].y =
                (int16_t)(y - read_u16(asset + 26) / 2);
            editor_enemy_inst[marker_count].addr =
                ASSET_BASE + read_u32(asset + 16);
            editor_enemy_inst[marker_count].w = (uint8_t)read_u16(asset + 24);
            editor_enemy_inst[marker_count].h = (uint8_t)read_u16(asset + 26);
            editor_enemy_inst[marker_count].bank = 0;
            editor_enemy_inst[marker_count].flags = 0;
            editor_enemy_inst[marker_count].alpha = 255;
            editor_enemy_inst[marker_count].reserved[0] = 0;
            editor_enemy_inst[marker_count].reserved[1] = 0;
            editor_enemy_inst[marker_count].reserved[2] = 0;
            marker_count++;
        }
    }
submit_batch:
    if (marker_count > 0)
        arcade1_sprite_rgba_batch(editor_enemy_inst, marker_count,
                                  (int)sizeof(editor_enemy_inst[0]));
}

static void draw_editor(void)
{
    static const char *layer_names[] = {
        "BACK", "MID", "FRONT", "ENEMIES"
    };
    unsigned white = arcade1_rgb(226, 235, 244);
    unsigned muted = arcade1_rgb(156, 176, 195);
    unsigned dark = arcade1_rgb(6, 10, 18);
    int cursor_y = EDIT_VIEW_BOTTOM - TILE_SIZE / 2 -
                   editor_cursor_row * TILE_SIZE + editor_scroll_px;
    int selection_y = cursor_y - (editor_selection_h - 1) * TILE_SIZE -
                     TILE_SIZE / 2;
    int selection_height = editor_selection_h * TILE_SIZE;

    arcade1_clear(arcade1_rgb(7, 12, 24));
    draw_map(editor_scroll_px, EDIT_VIEW_TOP, EDIT_VIEW_BOTTOM);
    draw_editor_enemies();
    arcade1_rect(editor_cursor_x * TILE_SIZE, selection_y,
                 editor_selection_w * TILE_SIZE, 2,
                 arcade1_rgb(252, 218, 112));
    arcade1_rect(editor_cursor_x * TILE_SIZE,
                 selection_y + selection_height - 2,
                 editor_selection_w * TILE_SIZE, 2,
                 arcade1_rgb(252, 218, 112));
    arcade1_rect(editor_cursor_x * TILE_SIZE, selection_y,
                 2, selection_height,
                 arcade1_rgb(252, 218, 112));
    arcade1_rect(editor_cursor_x * TILE_SIZE +
                 editor_selection_w * TILE_SIZE - 2,
                 selection_y, 2, selection_height,
                 arcade1_rgb(252, 218, 112));
    arcade1_rect(0, 0, SCREEN_W, EDIT_VIEW_TOP, dark);
    arcade1_rect(0, EDIT_VIEW_BOTTOM, SCREEN_W,
                 SCREEN_H - EDIT_VIEW_BOTTOM, dark);
    text_draw(8, 8, "EDITOR", white);
    text_draw(72, 8, "LAYER", muted);
    text_draw(120, 8, layer_names[editor_layer], white);
    if (editor_layer < MAP_LAYERS) {
        text_draw(224, 8, "TILE", muted);
        text_u32(264, 8, (unsigned)editor_tile_id, 3, white);
        text_draw(304, 8, "SEL", muted);
        text_u32(344, 8, (unsigned)editor_selection_w, 2, white);
        text_draw(360, 8, "X", muted);
        text_u32(376, 8, (unsigned)editor_selection_h, 2, white);
        text_draw(392, 8, "Y", muted);
    } else {
        text_draw(224, 8, "COUNT", muted);
        text_u32(272, 8, (unsigned)editor_enemy_count, 2, white);
        text_draw(296, 8, "SPACING", muted);
        text_u32(360, 8, (unsigned)editor_enemy_spacing, 3, white);
    }
    text_draw(440, 8, "ROW", muted);
    text_u32(472, 8, (unsigned)editor_cursor_row, 3, white);
    text_draw(504, 8, "X", muted);
    text_u32(520, 8, (unsigned)editor_cursor_x, 2, white);
    text_draw(8, 32, "ARROWS/WASD MOVE  TAB/RSHIFT SELECT", muted);
    text_draw(344, 32, "Z=A  X=B (RELEASE)", muted);
    text_draw(8, 468, "ENTER RELEASE=SAVE  Z+ENTER TEST  X+ENTER RELOAD",
              white);
    if (editor_layer < MAP_LAYERS)
        text_draw(8, 492, "Z+D-PAD RESIZE  TAB/RSHIFT+LEFT/RIGHT TILE ID",
                  muted);
    else
        text_draw(8, 492,
                  "TAB/RSHIFT+UP/DOWN COUNT  TAB/RSHIFT+LEFT/RIGHT SPACING",
                  muted);
    if (editor_status == 1)
        text_draw(8, 520, "SAVED", arcade1_rgb(110, 240, 150));
    else if (editor_status == 2)
        text_draw(8, 520, "RELOADED", arcade1_rgb(110, 240, 150));
    else if (editor_status == 3)
        text_draw(8, 520, "ENEMY PLACED", arcade1_rgb(250, 180, 90));
    else if (editor_status == 4)
        text_draw(8, 520, "ENEMY REMOVED", arcade1_rgb(250, 180, 90));
    else if (editor_status == 5)
        text_draw(8, 520, "MAP UPDATED", arcade1_rgb(250, 180, 90));
    else if (editor_status == 6)
        text_draw(8, 520, "SAVE/LOAD ERROR - PROJECT STORE",
                  arcade1_rgb(255, 96, 80));
    else if (editor_reload_confirmation)
        text_draw(8, 520, "UNSAVED CHANGES: A RELOAD  B CANCEL",
                  arcade1_rgb(255, 208, 112));
    else if (editor_status == 8)
        text_draw(8, 520, "RELOAD CANCELLED", muted);
}

static void draw_title(void)
{
    unsigned white = arcade1_rgb(226, 235, 244);
    unsigned accent = arcade1_rgb(120, 210, 255);
    unsigned muted = arcade1_rgb(156, 176, 195);

    arcade1_clear(arcade1_rgb(7, 12, 24));
    arcade1_rect(300, 112, 360, 4, accent);
    text_draw(420, 144, "SHMUP STAGE", white);
    text_draw(424, 192, title_choice == 0 ? "> PLAY" : "  PLAY",
              title_choice == 0 ? accent : white);
    text_draw(424, 224, title_choice == 1 ? "> EDIT" : "  EDIT",
              title_choice == 1 ? accent : white);
    text_draw(240, 328, "ARROWS SELECT   A / START CONFIRM", muted);
    text_draw(320, 360, "PROJECT STORE LEVEL EDITOR", muted);
}

#ifdef SHMUP_STRESS_LEVEL
/* Full-scene render fixture: every map cell in all three layers is filled,
 * and every player-shot, enemy, and enemy-shot pool slot is active. The
 * normal simulation is skipped in this build so the frame stays saturated. */
static const uint8_t *stress_asset_kind(uint8_t kind, const uint8_t *skip)
{
    const uint8_t *pack = asset_data();
    uint32_t asset_offset = read_u32(pack + 24);
    uint16_t asset_count = read_u16(pack + 28);
    uint16_t index;

    for (index = 0; index < asset_count; index++) {
        const uint8_t *entry = pack + asset_offset + (uint32_t)index * 32u;
        if (entry[4] == kind && entry != skip)
            return entry;
    }
    return 0;
}

static void stress_prepare_scene(void)
{
    static int map_filled;
    const uint8_t *enemy_asset;
    const uint8_t *enemy_shot_asset;
    int enemy_w;
    int enemy_h;
    int shot_w;
    int shot_h;
    int layer;
    int row;
    int col;
    int index;

    if (!map_filled) {
        for (layer = 0; layer < MAP_LAYERS; layer++) {
            for (row = 0; row < map_rows; row++) {
                for (col = 0; col < MAP_COLS; col++) {
                    uint8_t tile = 0x21;
                    if (layer < 2)
                        tile = (uint8_t)(0x21 +
                            (layer * 7 + row * 3 + col) % 4);
                    map_cells[layer][row * MAP_COLS + col] = tile;
                }
            }
        }
        map_filled = 1;
    }

    enemy_asset = stress_asset_kind(2, 0);
    enemy_shot_asset = stress_asset_kind(3, projectile_asset);
    if (!enemy_asset || !enemy_shot_asset)
        return;
    enemy_w = read_u16(enemy_asset + 24);
    enemy_h = read_u16(enemy_asset + 26);
    shot_w = read_u16(enemy_shot_asset + 24);
    shot_h = read_u16(enemy_shot_asset + 26);

    state = STATE_PLAY;
    frame_no = 1;
    invuln = 0;
    enemies_alive = ENEMY_MAX;
    enemy_shots_alive = ENEMY_SHOT_MAX;
    shots_fired = PLAYER_SHOT_MAX;

    for (index = 0; index < PLAYER_SHOT_MAX; index++) {
        struct player_shot *shot = &player_shots[index];
        shot->active = 1;
        shot->x_fp = (30 + (index % 16) * 60) << 8;
        shot->y_fp = (420 + (index / 16) * 16) << 8;
    }
    for (index = 0; index < ENEMY_MAX; index++) {
        struct enemy *e = &enemies[index];
        e->active = 1;
        e->asset = enemy_asset;
        e->pixel_addr = ASSET_BASE + read_u32(enemy_asset + 16);
        e->width = enemy_w;
        e->height = enemy_h;
        e->hitbox_width = enemy_w;
        e->hitbox_height = enemy_h;
        e->x_fp = (40 + (index % 8) * 110) << 8;
        e->y_fp = (48 + (index / 8) * 48) << 8;
    }
    for (index = 0; index < ENEMY_SHOT_MAX; index++) {
        struct enemy_shot *shot = &enemy_shots[index];
        shot->active = 1;
        shot->asset = enemy_shot_asset;
        shot->pixel_addr = ASSET_BASE + read_u32(enemy_shot_asset + 16);
        shot->width = shot_w;
        shot->height = shot_h;
        shot->hitbox_width = 4;
        shot->hitbox_height = 10;
        shot->x_fp = (30 + (index % 16) * 60) << 8;
        shot->y_fp = (460 + (index / 16) * 18) << 8;
    }
}
#endif

int main(void)
{
#ifdef SHMUP_TINY_LEVEL
    const int use_tiny_level = 1;
#else
    const int use_tiny_level = 0;
#endif

    GFX_REG_VIDEO_MODE = GFX_MODE_COMPOSITOR | GFX_MODE_V05;
    arcade1_cam(0, 0);
    asset_loaded = validate_asset_pack();
    if (asset_loaded) {
        load_tile_lookup();
        map_loaded = load_selected_level(use_tiny_level);
    } else {
        map_loaded = 0;
        level_error = 3;
    }
    if (map_loaded)
        map_loaded = load_player_profiles(level_ship_id, level_weapon_id) &&
                     load_score_profile(level_score_id) &&
                     load_scroll_profile(level_scroll_id);
    if (map_loaded) {
        build_row_triggers();
        editor_enemy_asset_id = (uint32_t)find_enemy_asset();
        map_loaded = editor_enemy_asset_id != 0;
    }
    level_loaded = map_loaded;
    if (!level_loaded)
        state = STATE_ERROR;

    for (;;) {
        unsigned pad = arcade1_pad();
#ifdef SHMUP_STRESS_LEVEL
        stress_prepare_scene();
#else
        int scroll_step = 0;

        if (state == STATE_TITLE) {
            unsigned pressed = pad & ~prev_pad;
            if (pressed & (BTN_UP | BTN_DOWN))
                title_choice = 1 - title_choice;
            if (pressed & (BTN_A | BTN_START)) {
                if (title_choice == 0)
                    reset_flight();
                else
                    editor_enter(pad);
            }
            frame_no++;
        } else if (state == STATE_EDITOR) {
            update_editor(pad);
            frame_no++;
        } else if (state == STATE_TEST_PLAY &&
                   (pad & BTN_START) && !(prev_pad & BTN_START)) {
            editor_return_from_test();
            frame_no++;
        } else if (state == STATE_PLAY || state == STATE_TEST_PLAY) {
            int invuln_at_start = invuln;

            frame_no++;
            world_distance += 2;
            if (scroll_key_count > 0) {
                scroll_step = scroll_step_at((uint32_t)world_distance);
                scroll_px += scroll_step;
            }
            update_player(pad);
            run_level_events();
            update_enemies(scroll_step);
            update_enemy_shots();
            collide_player_shots();
            if (state == STATE_PLAY || state == STATE_TEST_PLAY)
                collide_player_damage();
            update_score_chain();
            if ((state == STATE_PLAY || state == STATE_TEST_PLAY) &&
                level_event_cursor >= level_event_count &&
                enemies_alive == 0) {
                if (state == STATE_TEST_PLAY)
                    editor_return_from_test();
                else
                    state = STATE_WIN;
            }
            if (editor_test_active &&
                (state == STATE_WIN || state == STATE_LOSE))
                editor_return_from_test();
            /* Collisions saw the value at the start of this tick, so a hit
             * grants its full 60/150 invulnerable ticks from the next tick. */
            if (invuln_at_start > 0)
                invuln--;
        } else if (state == STATE_WIN || state == STATE_LOSE) {
            if ((pad & BTN_START) && !(prev_pad & BTN_START))
                reset_flight();
            else
                frame_no++;
        } else {
            frame_no++;
        }
#endif

        if (state == STATE_PLAY || state == STATE_TEST_PLAY) {
            arcade1_clear(arcade1_rgb(7, 12, 24));
            draw_map(scroll_px, 0, SCREEN_H);
            draw_enemies();
            draw_player();
            draw_hud();
            if (state == STATE_TEST_PLAY)
                text_draw(760, 8, "START: RETURN",
                          arcade1_rgb(220, 220, 160));
        } else if (state == STATE_TITLE) {
            draw_title();
        } else if (state == STATE_EDITOR) {
            draw_editor();
        } else if (state == STATE_WIN) {
            draw_end_screen(1);
        } else if (state == STATE_LOSE) {
            draw_end_screen(0);
        } else {
            arcade1_clear(arcade1_rgb(7, 12, 24));
            text_draw(8, 8, level_error == 1 ? "PROJECT SAVE ERROR" :
                      level_error == 2 ? "LEVEL DATA ERROR" :
                      level_error == 3 ? "ASSET ERROR" : "LEVEL ERROR",
                      arcade1_rgb(255, 96, 80));
        }
        prev_pad = pad;
        arcade1_present();
    }
}
