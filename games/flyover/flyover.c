/* FLYOVER — a prototype for ARCADE-1.
 *
 * You fly a delta fighter over patchwork farmland while waves of enemy
 * fighters dive at you: the D-pad flies, A fires. Every sprite is
 * spritegen art (ships keyed from cutouts, fx from fx.py) compiled by
 * arc1-assetc from games/flyover/assets.json — prep_art.py regenerates
 * both that manifest and the art strips.
 *
 * Freestanding C for RV32IM: no libc, 32-bit arithmetic only, and fully
 * deterministic — the LCG seeds to 12345 at power-on, so the spawn
 * schedule, the wave formations and the clouds are a pure function of
 * the frame count (GAME_DEV_GUIDE's rule; observable state lives in the
 * file-scope globals below, read by name with --vars).
 *
 *   arcade1 run flyover.arc1 --input demo_input.txt \
 *       --vars state,score,lives,kills,wave,px,py
 *
 * States: 0 = the title, 1 = flying, 2 = game over. START begins and
 * restarts.
 */
#include "arcade1.h"
#include "asset.h"
#include "assets.h"
#include "text.h"

#define SCREEN_W 480
#define SCREEN_H 270
#define HUD_H    16
#define BAND_H   16          /* ground band height, px */
#define FIELD_W  96          /* vertical field boundary spacing */

#define BTN_UP     0x1u
#define BTN_DOWN   0x2u
#define BTN_LEFT   0x4u
#define BTN_RIGHT  0x8u
#define BTN_A      0x10u
#define BTN_START  0x40u

/* --- pools --------------------------------------------------------------- */
#define FOE_MAX   16
#define SH_MAX    24          /* bolts + needles, one pool, team-tagged */
#define BOOM_MAX  8
#define CLOUD_N   4           /* few, wide: haze over the fields, not clutter */
#define CLOUD_H   9           /* three 3 px steps, the puff's total height    */

/* --- observable state: file-scope globals, the tools read them by name -- */
int state = 0;                /* 0 title, 1 flying, 2 game over */
int score = 0;
int lives = 3;
int px = 219, py = 222;       /* the player's top-left */
int kills = 0;
int wave = 0;
int shots = 0;                /* bolts fired */
int enemies = 0;              /* foes alive */
int hits_taken = 0;
int frame_no = 0;
int scroll = 0;               /* how far the world has scrolled, px */

/* --- internal state ------------------------------------------------------ */
static int fire_timer, invuln, spawn_timer, prev_pad, title_t;
static int snd_timer, snd_len, snd_f0, snd_f1;
static unsigned c_hud, c_score, c_lives, c_panel, c_edge, c_title, c_sub;
static unsigned c_haze[3];     /* the cloud's crown, body and shadow        */
static unsigned ground_col[8];
static int clouds[CLOUD_N][3];              /* x, y, w */

struct foe  { int x, y, kind, hp, vx, vy, fire; };
struct shot { int x, y, vx, vy, team, age; }; /* team 0 = yours, 1 = theirs */
struct boom { int x, y, big, age; };          /* age < 0 = free */
static struct foe  foes[FOE_MAX];
static struct shot shs[SH_MAX];
static struct boom booms[BOOM_MAX];

/* the audio: one tone at a time, with a pitch sweep (SPEC.md §6) */
#define AUDIO_FREQ (*(volatile unsigned int *)(ARCADE1_MMIO_BASE + +0x300u))
#define AUDIO_CTRL (*(volatile unsigned int *)(ARCADE1_MMIO_BASE + +0x304u))

static void sfx(int f0, int f1, int len)
{
    snd_f0 = f0;
    snd_f1 = f1;
    snd_len = len;
    snd_timer = len;
}

static void sfx_update(void)
{
    int f, t;
    if (snd_timer <= 0)
        return;
    snd_timer--;
    if (snd_timer <= 0) {
        __asm__ volatile ("" ::: "memory");
        AUDIO_CTRL = 0;
        return;
    }
    t = snd_len - snd_timer;
    f = snd_f0 + ((snd_f1 - snd_f0) * t) / snd_len;
    if (f < 30)
        f = 30;
    __asm__ volatile ("" ::: "memory");
    AUDIO_FREQ = (unsigned int)f;
    AUDIO_CTRL = 1;
}

/* --- helpers ------------------------------------------------------------- */

static int overlap(int ax, int ay, int aw, int ah,
                   int bx, int by, int bw, int bh)
{
    return ax < bx + bw && bx < ax + aw && ay < by + bh && by < ay + ah;
}

/* 32-bit avalanche hash: the ground's field colours come from this, never
 * from a table that could drift between builds. */
static unsigned hash(unsigned x)
{
    x *= 2654435761u;
    x ^= x >> 13;
    x *= 2654435761u;
    return x;
}

static void init_world(void)
{
    int i;

    /* the seven spritegen palettes land in banks 0..6 (assets.h declares
     * them; asset_sprite4 selects the bank per draw, this loads them) */
    gfx_pal_upload(0 * 16, player_palette, 16);
    gfx_pal_upload(1 * 16, foe_a_palette, 16);
    gfx_pal_upload(2 * 16, foe_b_palette, 16);
    gfx_pal_upload(3 * 16, bolt_palette, 16);
    gfx_pal_upload(4 * 16, needle_palette, 16);
    gfx_pal_upload(5 * 16, boom_s_palette, 16);
    gfx_pal_upload(6 * 16, boom_b_palette, 16);

    c_hud    = arcade1_rgb(0x18, 0x1C, 0x28);
    c_score  = arcade1_rgb(0xFF, 0xE0, 0x60);
    c_lives  = arcade1_rgb(0x7B, 0xE3, 0xF7);
    c_panel  = arcade1_rgb(0x10, 0x14, 0x24);
    c_edge   = arcade1_rgb(0x42, 0x59, 0x7B);
    c_title  = arcade1_rgb(0xFF, 0xE0, 0x60);
    c_sub    = arcade1_rgb(0xDE, 0xE7, 0xF7);
    /* the haze sits in one narrow blue-grey band, a whole step below the
     * bolts and the HUD: visible as sky, never as a target */
    c_haze[0] = arcade1_rgb(0x9C, 0xB2, 0xC6);  /* lit crown    */
    c_haze[1] = arcade1_rgb(0x88, 0xA0, 0xB6);  /* body         */
    c_haze[2] = arcade1_rgb(0x78, 0x90, 0xA6);  /* shadowed base */
    ground_col[0] = arcade1_rgb(0x2E, 0x5A, 0x28);  /* deep green   */
    ground_col[1] = arcade1_rgb(0x3E, 0x74, 0x33);  /* meadow       */
    ground_col[2] = arcade1_rgb(0x55, 0x8C, 0x3A);  /* light green  */
    ground_col[3] = arcade1_rgb(0x74, 0x94, 0x40);  /* olive        */
    ground_col[4] = arcade1_rgb(0x8C, 0x7A, 0x3C);  /* wheat        */
    ground_col[5] = arcade1_rgb(0x6B, 0x53, 0x33);  /* ploughed     */
    ground_col[6] = arcade1_rgb(0x2B, 0x4E, 0x63);  /* water        */
    ground_col[7] = arcade1_rgb(0x47, 0x6B, 0x36);  /* grass        */
    for (i = 0; i < FOE_MAX; i++)
        foes[i].hp = 0;
    for (i = 0; i < SH_MAX; i++)
        shs[i].age = -1;
    for (i = 0; i < BOOM_MAX; i++)
        booms[i].age = -1;
    for (i = 0; i < CLOUD_N; i++) {               /* seeded, never time */
        clouds[i][0] = arcade1_rand(SCREEN_W);
        clouds[i][1] = HUD_H + arcade1_rand(SCREEN_H - HUD_H);
        clouds[i][2] = 40 + arcade1_rand(4) * 12;   /* 40..76 px wide */
    }
}

static void pools_clear(void)
{
    int i;
    for (i = 0; i < FOE_MAX; i++)
        foes[i].hp = 0;
    for (i = 0; i < SH_MAX; i++)
        shs[i].age = -1;
    for (i = 0; i < BOOM_MAX; i++)
        booms[i].age = -1;
    enemies = 0;
}

/* --- world update -------------------------------------------------------- */

/* The clouds hang between you and the fields, so they travel the way the
 * world does — upward — and one px per frame faster than the ground scrolls
 * (3 against its 2 in flight, 2 against its 1 on the title): the parallax of
 * a NEAR layer, which is what keeps them from sliding down the fields toward
 * you. Falling downward at 3 px/frame was the exact motion of an incoming
 * needle (fire_needle: vy = 3), in the brightest colour on screen. */
static void clouds_update(int step)
{
    int i;
    step++;
    for (i = 0; i < CLOUD_N; i++) {
        clouds[i][1] -= step;
        if (clouds[i][1] < HUD_H - CLOUD_H) {  /* off the top: re-enter low */
            clouds[i][1] = SCREEN_H;
            clouds[i][0] = arcade1_rand(SCREEN_W);
        }
    }
}

static void fire_needle(struct foe *f)
{
    int s;
    for (s = 0; s < SH_MAX; s++)
        if (shs[s].age < 0)
            break;
    if (s == SH_MAX)
        return;
    shs[s].x = f->x + 16;
    shs[s].y = f->y + 30;
    shs[s].vx = (px + PLAYER_W / 2 > f->x + 17) ? 1 : -1;  /* lean at you */
    shs[s].vy = 3;
    shs[s].team = 1;
    shs[s].age = 0;
}

static void spawn_wave(void)
{
    int i, s;
    int kind = wave & 1;                /* 0 = straight divers, 1 = weavers */
    int base = 30 + arcade1_rand(110);  /* formation x, from the LCG */
    wave++;
    for (i = 0; i < 3 && enemies < 12; i++) {
        for (s = 0; s < FOE_MAX; s++)
            if (foes[s].hp <= 0)
                break;
        if (s == FOE_MAX)
            return;
        foes[s].x = base + i * 90 + arcade1_rand(30);
        foes[s].y = HUD_H - 40 - i * 26;
        foes[s].kind = kind;
        foes[s].hp = kind ? 2 : 1;
        foes[s].vx = kind ? 1 : 0;
        foes[s].vy = kind ? 1 : 2;
        foes[s].fire = 50 + arcade1_rand(60);
        enemies++;
    }
}

static void foes_update(void)
{
    int i;
    for (i = 0; i < FOE_MAX; i++) {
        struct foe *f = &foes[i];
        if (f->hp <= 0)
            continue;
        f->x += f->vx;
        f->y += f->vy;
        if (f->kind) {                          /* weavers bounce + shoot */
            if (f->x < 4) {
                f->x = 4;
                f->vx = 1;
            } else if (f->x > SCREEN_W - 38) {
                f->x = SCREEN_W - 38;
                f->vx = -1;
            }
            if (--f->fire <= 0) {
                f->fire = 60 + arcade1_rand(60);
                if (f->y > HUD_H)
                    fire_needle(f);
            }
        }
        if (f->y > SCREEN_H) {                  /* slipped past: recycle */
            f->hp = 0;
            enemies--;
        }
    }
}

static void shots_update(void)
{
    int i;
    for (i = 0; i < SH_MAX; i++) {
        struct shot *s = &shs[i];
        if (s->age < 0)
            continue;
        s->x += s->vx;
        s->y += s->vy;
        s->age++;
        if (s->y < -24 || s->y > SCREEN_H + 4 ||
            s->x < -12 || s->x > SCREEN_W + 12)
            s->age = -1;
    }
}

static void booms_update(void)
{
    int i;
    for (i = 0; i < BOOM_MAX; i++) {
        struct boom *b = &booms[i];
        if (b->age < 0)
            continue;
        b->age++;
        if (b->age >= (b->big ? BOOM_B_FRAMES * 3 : BOOM_S_FRAMES * 2))
            b->age = -1;
    }
}

static void spawn_boom(int x, int y, int big)
{
    int i;
    for (i = 0; i < BOOM_MAX; i++)
        if (booms[i].age < 0)
            break;
    if (i == BOOM_MAX)
        return;
    booms[i].x = x;
    booms[i].y = y;
    booms[i].big = big;
    booms[i].age = 0;
}

static void fire_bolt(void)
{
    int s, n = 0;
    for (s = 0; s < SH_MAX && n < 2; s++) {
        if (shs[s].age >= 0)
            continue;
        shs[s].x = px + (n ? PLAYER_W - 10 : 2);
        shs[s].y = py + 4;
        shs[s].vx = 0;
        shs[s].vy = -7;
        shs[s].team = 0;
        shs[s].age = 0;
        n++;
    }
    shots += n;
    fire_timer = 9;
    sfx(1600, 800, 5);
}

static void player_hit(void)
{
    lives--;
    hits_taken++;
    spawn_boom(px + PLAYER_W / 2 - 32, py + PLAYER_H / 2 - 32, 1);
    sfx(600, 40, 45);
    if (lives <= 0) {
        state = 2;
        return;
    }
    invuln = 150;
    px = (SCREEN_W - PLAYER_W) / 2;
    py = SCREEN_H - PLAYER_H - 8;
    fire_timer = 30;
}

static void collide(void)
{
    int i, j;
    const sprite4_ref *pref = &player_frames[0];

    /* your bolts vs the fleet */
    for (i = 0; i < SH_MAX; i++) {
        struct shot *s = &shs[i];
        if (s->age < 0 || s->team != 0)
            continue;
        for (j = 0; j < FOE_MAX; j++) {
            struct foe *f = &foes[j];
            const sprite4_ref *eref;
            if (f->hp <= 0)
                continue;
            eref = f->kind ? &foe_b_frames[0] : &foe_a_frames[0];
            if (!overlap(s->x + bolt_frames[0].cx, s->y + bolt_frames[0].cy,
                         bolt_frames[0].cw, bolt_frames[0].ch,
                         f->x + eref->cx, f->y + eref->cy,
                         eref->cw, eref->ch))
                continue;
            s->age = -1;
            if (--f->hp <= 0) {
                f->hp = 0;
                enemies--;
                kills++;
                score += f->kind ? 250 : 100;
                spawn_boom(f->x + eref->w / 2 - 16,
                           f->y + eref->h / 2 - 16, 0);
                sfx(900, 220, 12);
            }
            break;                              /* one bolt, one target */
        }
    }
    if (invuln > 0 || state != 1)
        return;

    /* their needles vs you */
    for (i = 0; i < SH_MAX; i++) {
        struct shot *s = &shs[i];
        if (s->age < 0 || s->team != 1)
            continue;
        if (overlap(s->x + needle_frames[0].cx, s->y + needle_frames[0].cy,
                    needle_frames[0].cw, needle_frames[0].ch,
                    px + pref->cx, py + pref->cy, pref->cw, pref->ch)) {
            s->age = -1;
            player_hit();
            return;
        }
    }

    /* ramming */
    for (i = 0; i < FOE_MAX; i++) {
        struct foe *f = &foes[i];
        const sprite4_ref *eref;
        if (f->hp <= 0)
            continue;
        eref = f->kind ? &foe_b_frames[0] : &foe_a_frames[0];
        if (overlap(f->x + eref->cx, f->y + eref->cy, eref->cw, eref->ch,
                    px + pref->cx, py + pref->cy, pref->cw, pref->ch)) {
            f->hp = 0;
            enemies--;
            spawn_boom(f->x + eref->w / 2 - 16,
                       f->y + eref->h / 2 - 16, 0);
            player_hit();
            return;
        }
    }
}

static void start_game(void)
{
    score = 0;
    lives = 3;
    kills = 0;
    wave = 0;
    shots = 0;
    hits_taken = 0;
    px = (SCREEN_W - PLAYER_W) / 2;
    py = SCREEN_H - PLAYER_H - 8;
    fire_timer = 0;
    invuln = 90;
    spawn_timer = 90;               /* first wave arrives quickly */
    pools_clear();
    sfx(520, 1040, 10);
    state = 1;
}

static void update(unsigned pad)
{
    int start = (pad & BTN_START) && !(prev_pad & BTN_START);
    prev_pad = pad;
    frame_no++;

    if (state != 1) {               /* title and game over drift on */
        if (state == 0) {
            scroll += 1;            /* the title's attract-mode drift */
            clouds_update(1);
            {                       /* the ship sweeps across the title */
                int span = SCREEN_W - PLAYER_W;
                int t = title_t++ % (span * 2);
                px = t < span ? t : span * 2 - t;
            }
        }
        booms_update();             /* the death blast must finish, even
                                     * here -- otherwise its first frame
                                     * (the white flash) freezes forever */
        if (start)
            start_game();
        sfx_update();
        return;
    }

    scroll += 2;                    /* the world rushes past beneath you */
    clouds_update(2);
    if (invuln > 0)
        invuln--;
    if (fire_timer > 0)
        fire_timer--;

    if (pad & BTN_RIGHT)
        px += 3;
    if (pad & BTN_LEFT)
        px -= 3;
    if (pad & BTN_DOWN)
        py += 3;
    if (pad & BTN_UP)
        py -= 3;
    if (px < 0)
        px = 0;
    else if (px > SCREEN_W - PLAYER_W)
        px = SCREEN_W - PLAYER_W;
    if (py < HUD_H + 2)
        py = HUD_H + 2;
    else if (py > SCREEN_H - PLAYER_H)
        py = SCREEN_H - PLAYER_H;

    if ((pad & BTN_A) && fire_timer <= 0)
        fire_bolt();

    if (--spawn_timer <= 0) {
        spawn_wave();
        spawn_timer = 140;
    }

    foes_update();
    shots_update();
    booms_update();
    collide();
    sfx_update();
}

/* --- drawing ------------------------------------------------------------- */

static void draw_ground(void)
{
    int i = -1, y;
    arcade1_clear(ground_col[0]);
    for (y = i * BAND_H - scroll % BAND_H; y < SCREEN_H;
         y = ++i * BAND_H - scroll % BAND_H) {
        int row = scroll / BAND_H + i;
        arcade1_rect(0, y, SCREEN_W, BAND_H,
                     ground_col[hash((unsigned)row >> 2) & 7]);
    }
    for (i = 0; i < SCREEN_W; i += FIELD_W)      /* field boundaries */
        arcade1_rect(i, HUD_H, 2, SCREEN_H - HUD_H,
                     ground_col[5]);
}

/* The puff is three stepped rows, widest at the base, so the silhouette
 * tapers instead of ending in a hard bar — haze lit from above, in one
 * blue-grey family (c_haze), never white. */
static void draw_clouds(void)
{
    int i;
    for (i = 0; i < CLOUD_N; i++) {
        int x = clouds[i][0], y = clouds[i][1], w = clouds[i][2];
        int s1 = w / 5, s2 = w / 12;       /* shoulder insets */
        arcade1_rect(x + s1, y,           w - 2 * s1, 3, c_haze[0]);
        arcade1_rect(x + s2, y + 3,       w - 2 * s2, 3, c_haze[1]);
        arcade1_rect(x,      y + CLOUD_H - 3, w,      3, c_haze[2]);
    }
}

static void draw_hud(void)
{
    arcade1_rect(0, 0, SCREEN_W, HUD_H, c_hud);
    text_draw(4, 4, "SCORE", 0xFFFFu);
    text_u32(48, 4, (unsigned)score, 6, c_score);
    text_draw(112, 4, "LIVES", 0xFFFFu);
    text_u32(160, 4, (unsigned)lives, 1, c_lives);
    text_draw(192, 4, "WAVE", 0xFFFFu);
    text_u32(232, 4, (unsigned)wave, 2, c_score);
}

static void draw_title(void)
{
    arcade1_rect(140, 88, 200, 96, c_panel);
    arcade1_rect(140, 88, 200, 1, c_edge);
    arcade1_rect(140, 183, 200, 1, c_edge);
    text_draw(212, 100, "FLYOVER", c_title);           /* 7 * 8 = 56  */
    text_draw(196, 124, "PRESS START", c_sub);         /* 11 * 8 = 88 */
    text_draw(172, 148, "D-PAD FLY  A FIRE", c_sub);   /* 17 * 8 = 136 */
}

static void draw_gameover(void)
{
    arcade1_rect(140, 96, 200, 80, c_panel);
    arcade1_rect(140, 96, 200, 1, c_edge);
    arcade1_rect(140, 175, 200, 1, c_edge);
    text_draw(204, 108, "GAME OVER", c_title);         /* 9 * 8 = 72  */
    text_draw(192, 132, "SCORE", 0xFFFFu);
    text_u32(240, 132, (unsigned)score, 6, c_score);
    text_draw(196, 156, "PRESS START", c_sub);
}

static void draw(void)
{
    int i;

    draw_ground();
    draw_clouds();

    for (i = 0; i < FOE_MAX; i++) {            /* flag 2 = flip Y: they dive */
        struct foe *f = &foes[i];
        if (f->hp <= 0)
            continue;
        asset_sprite4(f->kind ? &foe_b_frames[0] : &foe_a_frames[0],
                      f->x, f->y, 2u);
    }

    for (i = 0; i < SH_MAX; i++) {
        struct shot *s = &shs[i];
        if (s->age < 0)
            continue;
        if (s->team == 0)
            asset_sprite4(&bolt_frames[(s->age / 4) % BOLT_FRAMES],
                          s->x, s->y, 0u);
        else
            asset_sprite4(&needle_frames[(s->age / 4) % NEEDLE_FRAMES],
                          s->x, s->y, 0u);
    }

    if (state == 0 ||
        (state == 1 && (!invuln || ((invuln >> 3) & 1) == 0)))
        asset_sprite4(&player_frames[0], px, py, 0u);

    for (i = 0; i < BOOM_MAX; i++) {
        struct boom *b = &booms[i];
        if (b->age < 0)
            continue;
        if (b->big) {
            int f = b->age / 3;
            if (f >= BOOM_B_FRAMES)
                f = BOOM_B_FRAMES - 1;
            asset_sprite4(&boom_b_frames[f], b->x, b->y, 0u);
        } else {
            int f = b->age / 2;
            if (f >= BOOM_S_FRAMES)
                f = BOOM_S_FRAMES - 1;
            asset_sprite4(&boom_s_frames[f], b->x, b->y, 0u);
        }
    }

    draw_hud();
    if (state == 0)
        draw_title();
    else if (state == 2)
        draw_gameover();
}

int main(void)
{
    init_world();
    for (;;) {
        update(arcade1_pad());
        draw();
        arcade1_present();          /* this write ENDS the frame */
    }
}
