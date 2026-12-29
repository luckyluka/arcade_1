/* BLAZING — a dragon-themed vertical shmup for ARCADE-1.
 *
 * Same mechanics as flyover: fly a dragon over the land, A fires, B charges
 * a firebolt / double-tap B drops a firebomb, pick one of three dragons
 * before launch. Every tenth wave a boss dragon appears. Ground targets
 * stand on the low ground band. Fully deterministic (no rng).
 *
 * Art: procedural dragon sprites from games/blazing/dragons.h (gen_dragons.py),
 * styled on the blazing reference — dark scaled hide, golden belly, fire.
 */
#include "arcade1.h"
#include "text.h"
#include "dragons.h"

#define SW 960
#define SH 540

/* ---------- palette (dragon theme) ---------- */
#define C_SKY     0x121018u   /* dark violet night */
#define C_GROUND  0x1c1410u   /* scorched earth */
#define C_GROUND2 0x2a1c14u
#define C_LAVA    0x4a1808u   /* ground band glow */
#define C_HUD     0xe8e0c8u
#define C_SCORE   0xffd966u
#define C_LIVES   0xa8d8ffu
#define C_WARN    0xff4040u
#define C_HP      0x4ce05au
#define C_FIRE    0xff8c1au
#define C_GOLD    0xffcc4au

/* ---------- ships (dragon breeds) ---------- */
/* speed px/f, hull, fire delay, volley, bomb dmg, heavy charge frames */
#define SPD0 3,  4,  9,  0, 3, 30   /* Ember  */
#define SPD1 4,  3,  7,  1, 2, 24   /* Spark  */
#define SPD2 2,  6, 12,  2, 5, 36   /* Magma  */

#define SHIP_COUNT 3
#define SHIP_W SPR_PLAYER_0_W
#define SHIP_H SPR_PLAYER_0_H

/* ---------- foes ---------- */
#define FOE_MAX 16
#define FOE_KINDS 6
#define FOE_DIVER 0
#define FOE_WEAVER 1
#define FOE_SENTRY 2
#define FOE_DART 3
#define FOE_TANK 4
#define FOE_ACE 5
#define FOE_BOSS 6

#define MAX_SHOTS 5

/* ---------- state ---------- */
static int state;      /* 0 attract 1 flying 2 summary 3 select */
static int paused;
static int invuln;     /* player invuln frames */
static int hit_t;      /* hit feedback timer */

static int px, py;     /* player pos (centre) */
static int ship;       /* chosen dragon 0..2 */
static int maxhull, hull;
static int power;      /* 0..2 shot level */
static int shield;     /* shield frames left */
static int bombs;
static unsigned score, hi_score;
static int lives;
static int wave;
static int dist;       /* scroll distance */
static int band_h;     /* ground band height */
static int alt_ground; /* 1 = low altitude (ground targets active) */

/* shot */
#define SH_MAX 24
struct shot { int x, y, vx, vy, dmg, age, team; }; /* team 0 player 1 foe */
static struct shot shs[SH_MAX];

/* foe */
struct foe { int x, y, vx, vy, hp, kind, fire, tell, lean; };
static struct foe foes[FOE_MAX];
static struct foe boss;
static int boss_active;

/* boom */
#define BOOM_MAX 8
struct boom { int x, y, age, w, h; };
static struct boom booms[BOOM_MAX];

/* pickup */
#define PICK_MAX 8
struct drop { int x, y, age, kind; }; /* kind 0 power 1 shield 2 bomb */
static struct drop drops[PICK_MAX];

/* ground target */
#define GOBJ_MAX 10
struct gobj { int x, y, kind, st, hp, fire; };
static struct gobj gobjs[GOBJ_MAX];
static const unsigned char go_w[GOBJ_MAX] = {44, 60};
static const unsigned char go_h[GOBJ_MAX] = {30, 40};

/* forward declarations (used before definition) */
static void start_game(void);
static void player_do_shoot(void);
static void player_charge_release(void);
static void player_bomb(void);
static void boss_spawn(void);

/* audio */
static int snd_f0, snd_f1, snd_len, snd_timer;

/* ---------- helpers ---------- */
static int overlap(int ax, int ay, int aw, int ah,
                   int bx, int by, int bw, int bh)
{
    return ax < bx + bw && bx < ax + aw && ay < by + bh && by < ay + ah;
}

static unsigned hash(unsigned x)
{
    x *= 2654435761u;
    x ^= x >> 13;
    x *= 2654435761u;
    return x;
}

static void sfx(int f0, int f1, int len)
{
    snd_f0 = f0; snd_f1 = f1; snd_len = len; snd_timer = len;
}

static void sfx_update(void)
{
    int f, t;
    if (snd_timer <= 0) return;
    snd_timer--;
    if (snd_timer <= 0) return;
    t = snd_len - snd_timer;
    f = snd_f0 + ((snd_f1 - snd_f0) * t) / snd_len;
    if (f < 30) f = 30;
    /* audio via MMIO not exposed in this header; keep tone channel silent-safe */
    (void)f;
}

static void score_add(unsigned pts, int chain_add)
{
    score += pts;
    if (score > hi_score) hi_score = score;
}

static void spawn_boom(int x, int y, int w, int h)
{
    int i;
    for (i = 0; i < BOOM_MAX; i++)
        if (booms[i].age < 0) { booms[i].x = x; booms[i].y = y;
                                booms[i].age = 0; booms[i].w = w; booms[i].h = h;
                                sfx(120, 60, 12); return; }
}

/* ---------- shot pool ---------- */
static void shot_spawn(int x, int y, int vx, int vy, int dmg, int team)
{
    int i;
    for (i = 0; i < SH_MAX; i++)
        if (shs[i].age < 0) { shs[i].x = x; shs[i].y = y; shs[i].vx = vx;
                              shs[i].vy = vy; shs[i].dmg = dmg; shs[i].age = 0;
                              shs[i].team = team; return; }
}

static void shots_update(void)
{
    int i;
    for (i = 0; i < SH_MAX; i++) {
        struct shot *s = &shs[i];
        if (s->age < 0) continue;
        s->x += s->vx; s->y += s->vy; s->age++;
        if (s->y < -40 || s->y > SH + 40 || s->x < -40 || s->x > SW + 40)
            s->age = -1;
    }
}

/* ---------- foe pool ---------- */
static void foe_spawn(int kind, int x, int y, int vx, int vy, int hp)
{
    int i;
    for (i = 0; i < FOE_MAX; i++)
        if (foes[i].hp <= 0) { foes[i].kind = kind; foes[i].x = x; foes[i].y = y;
                               foes[i].vx = vx; foes[i].vy = vy; foes[i].hp = hp;
                               foes[i].fire = 0; foes[i].tell = 0; foes[i].lean = 0;
                               return; }
}

static void foes_update(void)
{
    int i;
    for (i = 0; i < FOE_MAX; i++) {
        struct foe *f = &foes[i];
        if (f->hp <= 0) continue;
        f->x += f->vx; f->y += f->vy;
        /* bounce weavers at screen edges */
        if (f->kind == FOE_WEAVER) {
            if (f->x <= 0 || f->x >= SW - 40) f->vx = -f->vx;
        }
        if (f->y > SH + 60) f->hp = 0; /* off bottom */
        /* gun tell */
        if (f->fire > 0) {
            f->fire--;
            if (f->fire <= 24 && f->fire > 0) f->tell = 1;
            else f->tell = 0;
        }
    }
}

/* ---------- ground targets ---------- */
static void gobjs_update(void)
{
    int i;
    for (i = 0; i < GOBJ_MAX; i++) {
        struct gobj *g = &gobjs[i];
        if (g->st == 0) continue;
        g->y += 2; /* scroll with ground */
        if (g->y > SH) g->st = 0;
        if (g->fire > 0) g->fire--;
    }
}

static void gobj_spawn(int kind, int x)
{
    int i;
    for (i = 0; i < GOBJ_MAX; i++)
        if (gobjs[i].st == 0) { gobjs[i].kind = kind; gobjs[i].x = x;
                                gobjs[i].y = -go_h[kind];
                                gobjs[i].st = 1; gobjs[i].hp = (kind == 0) ? 3 : 5;
                                gobjs[i].fire = 60; return; }
}

/* ---------- pickups ---------- */
static void drop_spawn(int x, int y, int kind)
{
    int i;
    for (i = 0; i < PICK_MAX; i++)
        if (drops[i].age < 0) { drops[i].x = x; drops[i].y = y;
                                drops[i].age = 0; drops[i].kind = kind; return; }
}

static void drops_update(void)
{
    int i;
    for (i = 0; i < PICK_MAX; i++) {
        struct drop *d = &drops[i];
        if (d->age < 0) continue;
        d->y += 3; d->age++;
        if (d->y > SH) d->age = -1;
    }
}

/* ---------- player input / flight ---------- */
static unsigned prev_host;
static int btn_edge(unsigned btn)
{
    unsigned pad = arcade1_pad();
    unsigned edge = pad & ~prev_host;
    prev_host = pad;
    return (edge & btn) != 0;
}

static void player_move(int vx, int vy)
{
    int spd;
    switch (ship) { case 0: spd = 3; break; case 1: spd = 4; break; default: spd = 2; break; }
    px += vx * spd; py += vy * spd;
    if (px < SHIP_W / 2) px = SHIP_W / 2;
    if (px > SW - SHIP_W / 2) px = SW - SHIP_W / 2;
    if (py < 60) py = 60;
    if (py > SH - 40) py = SH - 40;
}

static int fire_cd;

static void player_do_shoot(void)
{
    int i, nshots = 2 + power;
    int offs_x[MAX_SHOTS] = {0, -14, 14, -24, 24};
    int offs_y[MAX_SHOTS] = {0, -8, -8, -14, -14};
    int vx_off[MAX_SHOTS] = {0, -1, 1, -2, 2};
    for (i = 0; i < nshots; i++)
        shot_spawn(px + offs_x[i], py - SHIP_H / 2 - 10 + offs_y[i],
                   vx_off[i], -8, 1, 0);
    sfx(260, 340, 6);
}

static void player_charge_release(void)
{
    /* heavy firebolt */
    shot_spawn(px, py - SHIP_H / 2 - 10, 0, -12, 2, 0);
    sfx(160, 420, 10);
}

static void player_bomb(void)
{
    int i;
    if (bombs <= 0) return;
    bombs--;
    /* clear all enemy needles/shots and damage all foes */
    for (i = 0; i < SH_MAX; i++)
        if (shs[i].age >= 0 && shs[i].team == 1) shs[i].age = -1;
    for (i = 0; i < FOE_MAX; i++)
        if (foes[i].hp > 0) { foes[i].hp -= 3; if (foes[i].hp <= 0) { score_add(100, 1); spawn_boom(foes[i].x, foes[i].y, 40, 40); } }
    spawn_boom(px, py, 96, 96);
    sfx(80, 200, 20);
}

/* ---------- collisions ---------- */
static void collide_player_foe(void)
{
    int i;
    if (invuln > 0 || shield > 0) return;
    for (i = 0; i < FOE_MAX; i++) {
        struct foe *f = &foes[i];
        if (f->hp <= 0) continue;
        if (overlap(px - 10, py - 20, 20, 40, f->x - 14, f->y - 14, 28, 28)) {
            /* ram */
            if (shield > 0) { shield = 0; f->hp = 0; spawn_boom(px, py, 40, 40); return; }
            hull--;
            invuln = 60; hit_t = 16;
            sfx(100, 60, 12);
            spawn_boom(px, py, 32, 32);
            if (hull <= 0) { lives--; if (lives < 0) state = 2; else { hull = maxhull; invuln = 120; } }
            return;
        }
    }
}

static void collide_shots_foes(void)
{
    int i, j;
    for (i = 0; i < SH_MAX; i++) {
        struct shot *s = &shs[i];
        if (s->age < 0 || s->team != 0) continue;
        for (j = 0; j < FOE_MAX; j++) {
            struct foe *f = &foes[j];
            if (f->hp <= 0) continue;
            if (overlap(s->x - 4, s->y - 8, 8, 16, f->x - 14, f->y - 14, 28, 28)) {
                s->age = -1;
                f->hp -= s->dmg;
                spawn_boom(s->x, s->y, 16, 16);
                if (f->hp <= 0) {
                    int pts = (f->kind == FOE_BOSS) ? 2000 : 100;
                    score_add(pts, 1);
                    /* drop */
                    {
                        int r = hash((unsigned)(score + j)) % 4;
                        int kind = (r == 0) ? 0 : (r == 1) ? 1 : 2;
                        drop_spawn(f->x, f->y, kind);
                    }
                    spawn_boom(f->x, f->y, 32, 32);
                }
                return;
            }
        }
    }
}

static void collide_shots_player(void)
{
    int i;
    if (invuln > 0) return;
    for (i = 0; i < SH_MAX; i++) {
        struct shot *s = &shs[i];
        if (s->age < 0 || s->team != 1) continue;
        if (overlap(s->x - 4, s->y - 8, 8, 16, px - 10, py - 20, 20, 40)) {
            s->age = -1;
            if (shield > 0) { shield = 0; spawn_boom(px, py, 24, 24); return; }
            hull--;
            invuln = 60; hit_t = 16;
            sfx(100, 60, 12);
            spawn_boom(px, py, 32, 32);
            if (hull <= 0) { lives--; if (lives < 0) state = 2; else { hull = maxhull; invuln = 120; } }
            return;
        }
    }
}

static void collide_shots_ground(void)
{
    int i, j;
    if (!alt_ground) return;
    for (i = 0; i < SH_MAX; i++) {
        struct shot *s = &shs[i];
        if (s->age < 0 || s->team != 0) continue;
        for (j = 0; j < GOBJ_MAX; j++) {
            struct gobj *g = &gobjs[j];
            if (g->st == 0) continue;
            if (overlap(s->x - 4, s->y - 8, 8, 16, g->x, g->y, go_w[g->kind], go_h[g->kind])) {
                s->age = -1;
                g->hp--;
                spawn_boom(s->x, s->y, 16, 16);
                if (g->hp <= 0) { g->st = 0; score_add(200, 2); spawn_boom(g->x + go_w[g->kind]/2, g->y + go_h[g->kind]/2, 40, 40); drop_spawn(g->x + go_w[g->kind]/2, g->y, 2); }
                return;
            }
        }
    }
}

static void collide_pickups(void)
{
    int i;
    for (i = 0; i < PICK_MAX; i++) {
        struct drop *d = &drops[i];
        if (d->age < 0) continue;
        if (overlap(d->x - 8, d->y - 8, 16, 16, px - 10, py - 20, 20, 40)) {
            d->age = -1;
            if (d->kind == 0) { if (power < 2) power++; sfx(300, 500, 6); }
            else if (d->kind == 1) { shield = 1; sfx(200, 400, 8); }
            else { bombs++; sfx(140, 260, 8); }
            spawn_boom(d->x, d->y, 20, 20);
        }
    }
}

static void booms_update(void)
{
    int i;
    for (i = 0; i < BOOM_MAX; i++)
        if (booms[i].age >= 0) { booms[i].age++; if (booms[i].age > 10) booms[i].age = -1; }
}

/* ---------- spawning / waves ---------- */
static int spawn_cd;
static void update_wave(void)
{
    wave = dist / 1500 + 1;
    if (wave > 60) wave = 60;
    if (spawn_cd > 0) spawn_cd--;
    if (spawn_cd <= 0) {
        int kind = wave % 6;
        int x = 140 + (hash((unsigned)dist) % (SW - 280));
        int hp = 1 + wave / 6;
        int vy = 1 + wave / 4;
        foe_spawn(kind, x, -50, 0, vy, hp);
        spawn_cd = 70 - wave * 2;
        if (spawn_cd < 25) spawn_cd = 25;
        if (alt_ground && (wave % 5 == 0))
            gobj_spawn(wave % 2, 150 + (hash((unsigned)wave) % (SW - 300)));
    }
    if (wave % 10 == 0 && wave > 0 && !boss_active)
        boss_spawn();
}

/* ---------- boss ---------- */
static void boss_spawn(void)
{
    boss.x = SW / 2; boss.y = -60; boss.vx = 1; boss.vy = 1;
    boss.hp = 20 + 4 * wave; boss.kind = FOE_BOSS; boss.fire = 0;
    boss_active = 1;
    sfx(100, 300, 30);
}

static void boss_update(void)
{
    if (!boss_active) return;
    boss.x += boss.vx; boss.y += boss.vy;
    if (boss.y > 90) boss.vy = 0;
    if (boss.x <= 60 || boss.x >= SW - 60) boss.vx = -boss.vx;
    boss.fire++;
    if (boss.fire > 90) { boss.fire = 0; /* fan needles */
        int a;
        for (a = 0; a < 5; a++)
            shot_spawn(boss.x + (a - 2) * 24, boss.y + 40, (a - 2) * 2, 6, 1, 1);
    }
    if (boss.hp <= 0) {
        boss_active = 0;
        score_add(2000, 1);
        spawn_boom(boss.x, boss.y, 96, 96);
        /* shockwave clears shots */
        { int i; for (i = 0; i < SH_MAX; i++) if (shs[i].age >= 0 && shs[i].team == 1) shs[i].age = -1; }
        invuln = 120;
    }
}

static void boss_draw(void)
{
    if (!boss_active) return;
    arcade1_sprite_rgba(boss.x - SPR_BOSS_W / 2, boss.y - SPR_BOSS_H / 2,
                        spr_boss_rgba, SPR_BOSS_W, SPR_BOSS_H, 0u);
    /* hp bar under boss */
    {
        int w = 96 * boss.hp / (20 + 4 * wave);
        if (w < 0) w = 0;
        arcade1_rect(boss.x - 48, boss.y - 50, w, 6, C_HP);
    }
}

/* ---------- draw ---------- */
static void draw_ground(void)
{
    int y = SH - band_h;
    gfx_clear(C_SKY);
    /* ground band */
    arcade1_rect(0, y, SW, band_h, C_GROUND);
    arcade1_rect(0, y, SW, 6, C_LAVA);
    /* ground targets */
    {
        int i;
        for (i = 0; i < GOBJ_MAX; i++) {
            struct gobj *g = &gobjs[i];
            if (g->st == 0) continue;
            arcade1_rect(g->x, g->y, go_w[g->kind], go_h[g->kind], C_GROUND2);
            if (g->fire <= 24 && g->fire > 0)
                arcade1_rect(g->x + go_w[g->kind] / 2 - 8, g->y + go_h[g->kind] + 2, 16, 4, C_WARN);
        }
    }
}

static void draw_hud(void)
{
    char buf[16];
    text_draw(10, 10, "SCORE", C_SCORE);
    text_u32(10, 20, (unsigned)score, 6, C_SCORE);
    text_draw(10, 40, "LIVES", C_LIVES);
    text_u32(60, 40, (unsigned)lives, 2, C_LIVES);
    text_draw(10, 60, "BOMBS", C_HUD);
    text_u32(60, 60, (unsigned)bombs, 2, C_HUD);
    text_draw(700, 10, "WAVE", C_HUD);
    text_u32(760, 10, (unsigned)wave, 3, C_HUD);
    /* hull bar */
    {
        int w = 60 * hull / maxhull;
        if (w < 0) w = 0;
        arcade1_rect(10, SH - 20, w, 6, C_HP);
        arcade1_rect(10 + w, SH - 20, 60 - w, 6, 0x332a20u);
    }
    text_draw(80, SH - 22, "HP", C_HUD);
}

static void draw_player(void)
{
    int flags = 0u;
    if (invuln > 0 && (invuln / 4) % 2) return; /* blink */
    arcade1_sprite_rgba(px - SHIP_W / 2, py - SHIP_H,
                        spr_player_0_rgba, SHIP_W, SHIP_H, flags);
}

static void draw_foes(void)
{
    int i;
    for (i = 0; i < FOE_MAX; i++) {
        struct foe *f = &foes[i];
        if (f->hp <= 0) continue;
        if (f->kind == FOE_BOSS) continue;
        arcade1_sprite_rgba(f->x - SPR_ENEMY_W / 2, f->y - SPR_ENEMY_H,
                            spr_enemy_rgba, SPR_ENEMY_W, SPR_ENEMY_H, 0u);
        if (f->tell)
            arcade1_rect(f->x - 12, f->y + 10, 24, 4, C_WARN);
    }
}

static void draw_shots(void)
{
    int i;
    for (i = 0; i < SH_MAX; i++) {
        struct shot *s = &shs[i];
        if (s->age < 0) continue;
        if (s->team == 0)
            arcade1_sprite_rgba(s->x - 3, s->y - 9,
                                spr_fireball_rgba, 6, 18, 0u);
        else
            arcade1_rect(s->x - 2, s->y - 2, 4, 8, C_FIRE);
    }
}

static void draw_pickups(void)
{
    int i;
    for (i = 0; i < PICK_MAX; i++) {
        struct drop *d = &drops[i];
        if (d->age < 0) continue;
        unsigned col = (d->kind == 0) ? C_GOLD : (d->kind == 1) ? 0xa8d8ffu : 0xff4040u;
        arcade1_sprite_rgba(d->x - 12, d->y - 12, spr_pickup_rgba, 24, 24, 0u);
        arcade1_rect(d->x - 4, d->y - 4, 8, 8, col);
    }
}

static void draw_booms(void)
{
    int i;
    for (i = 0; i < BOOM_MAX; i++) {
        struct boom *b = &booms[i];
        if (b->age < 0) continue;
        arcade1_sprite_rgba(b->x - b->w / 2, b->y - b->h / 2,
                            spr_expl_l_rgba, b->w, b->h, 0u);
    }
}

static void draw_hit_feedback(void)
{
    if (hit_t > 0) {
        int m = 4 + (16 - hit_t);
        arcade1_rect(px - m, py - m, m * 2, m * 2, C_WARN);
    }
}

/* ---------- attract / select / summary ---------- */
static int sel = 0;

static void attract_reset(void)
{
    state = 0; paused = 0; sel = 0;
}

static void attract_update(void)
{
    if (btn_edge(BTN_START) || btn_edge(BTN_A) || btn_edge(BTN_B)) {
        state = 3; sel = 0;
    }
}

static void select_update(void)
{
    unsigned pad = arcade1_pad();
    static int lr_cd;
    if (lr_cd > 0) lr_cd--;
    if (pad & BTN_LEFT) { if (lr_cd <= 0) { sel--; if (sel < 0) sel = 2; lr_cd = 10; } }
    if (pad & BTN_RIGHT) { if (lr_cd <= 0) { sel++; if (sel > 2) sel = 0; lr_cd = 10; } }
    if (btn_edge(BTN_A) || btn_edge(BTN_START)) {
        ship = sel; start_game();
    }
}

static void start_game(void)
{
    int i;
    state = 1; paused = 0; invuln = 60; hit_t = 0;
    px = SW / 2; py = SH - 80;
    switch (ship) { case 0: maxhull = 4; break; case 1: maxhull = 3; break; default: maxhull = 6; break; }
    hull = maxhull; power = 0; shield = 0; bombs = 1;
    score = 0; lives = 3; dist = 0; band_h = 24; alt_ground = 0;
    spawn_cd = 20; boss_active = 0;
    for (i = 0; i < FOE_MAX; i++) foes[i].hp = 0;
    for (i = 0; i < SH_MAX; i++) shs[i].age = -1;
    for (i = 0; i < BOOM_MAX; i++) booms[i].age = -1;
    for (i = 0; i < PICK_MAX; i++) drops[i].age = -1;
    for (i = 0; i < GOBJ_MAX; i++) gobjs[i].st = 0;
    fire_cd = 0;
}

static void summary_update(void)
{
    if (btn_edge(BTN_START)) { attract_reset(); }
}

/* ---------- main update / draw ---------- */
static void update_flying(void)
{
    int i;
    if (paused) {
        if (btn_edge(BTN_START)) paused = 0;
        if (btn_edge(BTN_B)) { attract_reset(); return; }
        return;
    }
    if (btn_edge(BTN_START)) { paused = 1; return; }

    /* movement */
    {
        unsigned pad = arcade1_pad();
        int vx = 0, vy = 0;
        if (pad & BTN_LEFT) vx = -1;
        if (pad & BTN_RIGHT) vx = 1;
        if (pad & BTN_UP) vy = -1;
        if (pad & BTN_DOWN) vy = 1;
        player_move(vx, vy);
    }

    /* fire */
    if (fire_cd > 0) fire_cd--;
    if ((arcade1_pad() & BTN_A) && fire_cd <= 0) { player_do_shoot(); fire_cd = 8; }

    /* B button: tap = charge shot (heavy bolt), double-tap within 24f = bomb */
    static int b_presses, b_window;
    if (b_window > 0) b_window--;
    if (btn_edge(BTN_B)) {
        if (b_presses == 1 && b_window > 0) { player_bomb(); b_presses = 0; b_window = 0; }
        else { b_presses = 1; b_window = 24; }
    }
    if (b_presses == 1 && b_window == 0) { player_charge_release(); b_presses = 0; }

    /* alt ground */
    alt_ground = (dist > 2400) ? 1 : 0;
    band_h = alt_ground ? 40 : 24;

    dist += 2;
    /* wave */
    update_wave();
    boss_update();

    foes_update();
    shots_update();
    gobjs_update();
    drops_update();
    booms_update();

    collide_player_foe();
    collide_shots_foes();
    collide_shots_player();
    collide_shots_ground();
    collide_pickups();

    if (invuln > 0) invuln--;
    if (hit_t > 0) hit_t--;
    sfx_update();
}

static void draw_flying(void)
{
    draw_ground();
    draw_booms();
    draw_foes();
    boss_draw();
    draw_shots();
    draw_pickups();
    draw_player();
    draw_hit_feedback();
    draw_hud();
    if (paused) {
        text_draw(SW / 2 - 28, SH / 2, "PAUSED", C_HUD);
    }
}

/* ---------- main ---------- */
int main(void)
{
    int i;
    GFX_REG_VIDEO_MODE = 0x3u;
    for (i = 0; i < FOE_MAX; i++) foes[i].hp = 0;
    for (i = 0; i < SH_MAX; i++) shs[i].age = -1;
    for (i = 0; i < BOOM_MAX; i++) booms[i].age = -1;
    for (i = 0; i < PICK_MAX; i++) drops[i].age = -1;
    for (i = 0; i < GOBJ_MAX; i++) gobjs[i].st = 0;
    attract_reset();
    prev_host = arcade1_pad();

    for (;;) {
        switch (state) {
        case 0: attract_update(); draw_ground(); text_draw(SW/2-40, SH/2-20, "BLAZING", C_GOLD); text_draw(SW/2-70, SH/2+10, "START to begin", C_HUD); break;
        case 1: update_flying(); draw_flying(); break;
        case 2: summary_update();
                draw_ground(); text_draw(SW/2-40, SH/2, "GAME OVER", C_WARN);
                text_draw(SW/2-50, SH/2+20, "START to restart", C_HUD);
                text_u32(SW/2-20, SH/2+40, (unsigned)score, 6, C_SCORE);
                break;
        case 3: select_update();
                draw_ground(); text_draw(SW/2-60, SH/2-30, "CHOOSE DRAGON", C_HUD);
                text_draw(SW/2-20, SH/2, sel == 0 ? "> Ember" : "  Ember", C_HUD);
                text_draw(SW/2-20, SH/2+20, sel == 1 ? "> Spark" : "  Spark", C_HUD);
                text_draw(SW/2-20, SH/2+40, sel == 2 ? "> Magma" : "  Magma", C_HUD);
                break;
        }
        arcade1_present();
    }
    return 0;
}
