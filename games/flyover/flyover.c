/* FLYOVER — a vertical shooter for ARCADE-1.
 *
 * You fly a delta fighter over patchwork farmland while a fleet attacks
 * in composed waves (card 11.1): the D-pad flies, A fires, B charges
 * (card 11.2). Every sprite is spritegen art (ships keyed from cutouts,
 * fx from fx.py) compiled by arc1-assetc from games/flyover/assets.json
 * — prep_art.py regenerates both that manifest and the art strips.
 *
 * The fleet — kind, behaviour, hit points, score:
 *   0 diver   straight dive, no gun                    1 hp   100
 *   1 weaver  bounces across, leans a needle at you    2 hp   250
 *   2 sentry  descends to a hover line, aimed needle   3 hp   300
 *   3 dart    fast zigzag strafer, no gun              1 hp   200
 *   4 tank    slow hull, 3-needle spray                5 hp   400
 *   5 ace     matches your column, twin bolts           4 hp   500
 *
 * Which kinds spawn, how many and how fast is the wave composition
 * table below: waves 1-2 are divers only, and each new kind enters at
 * a fixed wave (sentry 4, dart 5, tank 7, ace 8), so the difficulty
 * curve is a pure function of `wave` — no timers, no dice beyond the
 * LCG. A gun foe marks itself (a red bar under the hull) for the last
 * 0.4 s before it shoots: the readable tell.
 *
 * Weapons and pickups (card 11.2):
 *   A      normal volley — 2..5 bolts, the spread grows with `power`
 *   B hold charge 0.5 s; release fires one heavy bolt (2 hp, long cd)
 *   B tap  twice within 0.4 s = the bomb: clears every enemy needle
 *          and deals 3 hp to every foe (SELECT is unbound in the live
 *          keymap, so the bomb cannot live there — README)
 *   bomb   earned every 3000 points, also dropped by tanks and every
 *          5th kill; count shown in the HUD
 *   drops  kills leave pickups behind: P power (3 levels), S shield
 *          (absorbs one hit, ring round the hull), B bomb charge.
 *          Which drop is a pure function of the kind + `kills`.
 *
 * Freestanding C for RV32IM: no libc, 32-bit arithmetic only, and fully
 * deterministic — the LCG seeds to 12345 at power-on, so the spawn
 * schedule, the wave formations and the clouds are a pure function of
 * the frame count (GAME_DEV_GUIDE's rule; observable state lives in the
 * file-scope globals below, read by name with --vars).
 *
 *   arcade1 run flyover.arc1 --input demo_input.txt \
 *       --vars state,score,lives,kills,wave,power,shield,bombs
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
#define BTN_B      0x20u
#define BTN_START  0x40u

/* --- pools --------------------------------------------------------------- */
#define FOE_MAX   16
#define SH_MAX    32          /* bolts + needles, one pool, team-tagged;
                               * the power-3 volley is 5 wide, so the
                               * player needs headroom over the fleet's */
#define BOOM_MAX  8
#define PICK_MAX  8           /* pickups on the field at once          */
#define CLOUD_N   4           /* few, wide: haze over the fields, not clutter */
#define CLOUD_H   9           /* three 3 px steps, the puff's total height    */

/* the pickup kinds — indices into drop_ref and the collect switch */
#define PICK_POWER  0
#define PICK_SHIELD 1
#define PICK_BOMB   2

/* the fleet's kinds — indices into foe_hp/foe_pts/fleet_tab and the
 * sprite tables (foe_ref) */
#define FOE_DIVER  0
#define FOE_WEAVER 1
#define FOE_SENTRY 2
#define FOE_DART   3
#define FOE_TANK   4
#define FOE_ACE    5
#define FOE_KINDS  6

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
/* fleet mix, spawned this game — the evidence that the composition
 * table changes with the wave (card 11.1's acceptance) */
int n_diver = 0, n_weaver = 0, n_sentry = 0;
int n_dart = 0, n_tank = 0, n_ace = 0;
/* weapons and pickups (card 11.2) — the lock vars of the acceptance */
int power = 0;                /* 0..3: the volley's level            */
int shield = 0;               /* 1 = one hit still buffered          */
int bombs = 0;                /* bomb charges in store               */
int charge = 0;               /* B held: frames of charge, 0..30     */
int picks = 0;                /* pickups collected this game         */
int n_drops = 0;              /* pickups dropped this game           */

/* --- internal state ------------------------------------------------------ */
static int fire_timer, invuln, spawn_timer, prev_pad, title_t;
static int last_tap;          /* frame of the last B tap: the bomb's
                               * second-tap window (24 f)              */
static int bomb_mark;         /* score at the last free bomb: every
                               * 3000 points the store refills        */
static int snd_timer, snd_len, snd_f0, snd_f1;
static unsigned c_hud, c_score, c_lives, c_panel, c_edge, c_title, c_sub;
static unsigned c_warn;        /* the pre-shot tell's red bar            */
static unsigned c_shield;      /* the ring round a buffered hull         */
static unsigned c_haze[3];     /* the cloud's crown, body and shadow        */
static unsigned ground_col[8];
static int clouds[CLOUD_N][3];              /* x, y, w */

/* t = frames alive (the dart's strafe rhythm, the sentry's shift timer);
 * hold = the sentry's hover line, y. Both set for every kind so spawn
 * needs no branching beyond the movement table. */
struct foe  { int x, y, kind, hp, vx, vy, fire, t, hold; };
struct shot { int x, y, vx, vy, team, age, dmg; }; /* team 0 = yours, 1 = theirs */
struct boom { int x, y, big, age; };          /* age < 0 = free */
struct drop { int x, y, kind, age; };         /* age < 0 = free  */
static struct foe  foes[FOE_MAX];
static struct shot shs[SH_MAX];
static struct boom booms[BOOM_MAX];
static struct drop drops[PICK_MAX];

/* --- the fleet's tables --------------------------------------------------- */
static const unsigned char foe_hp[FOE_KINDS] =
    { 1, 2, 3, 1, 5, 4 };
static const int foe_pts[FOE_KINDS] =
    { 100, 250, 300, 200, 400, 500 };

/* Wave composition: how many of each kind spawn at wave 1..8 (row
 * wave-1); from wave 9 on the wave-8 mix stands, plus divers — capped
 * at four extra, and the fleet itself caps at 12 alive. The kinds enter
 * in order: sentry at 4, dart at 5, tank at 7, ace at 8, so wave 1 is
 * two divers and the demo's wave 7 is a mixed, tense sky. Columns are
 * FOE_DIVER..FOE_ACE. */
static const unsigned char fleet_tab[8][FOE_KINDS] = {
    { 2, 0, 0, 0, 0, 0 },   /* wave 1  */
    { 3, 0, 0, 0, 0, 0 },   /* wave 2  */
    { 2, 1, 0, 0, 0, 0 },   /* wave 3  */
    { 2, 1, 1, 0, 0, 0 },   /* wave 4  — sentry enters */
    { 2, 1, 1, 1, 0, 0 },   /* wave 5  — dart enters   */
    { 2, 2, 1, 1, 0, 0 },   /* wave 6  */
    { 2, 2, 1, 1, 1, 0 },   /* wave 7  — tank enters   */
    { 2, 2, 1, 1, 1, 1 },   /* wave 8  — ace enters    */
};

/* Difficulty step: +0 at waves 1-3, +1 at 4-7, +2 from 8 (capped).
 * Speeds add it; the demo's wave 7 gets +1 — tense, not unfair. */
static int wscale(void)
{
    int s = wave / 4;
    return s > 2 ? 2 : s;
}

/* One sprite per kind — the draw and collision paths share it. */
static const sprite4_ref *foe_ref(int kind)
{
    switch (kind) {
    case FOE_SENTRY: return &sentry_frames[0];
    case FOE_DART:   return &dart_frames[0];
    case FOE_TANK:   return &tank_frames[0];
    case FOE_ACE:    return &ace_frames[0];
    default:         return kind == FOE_WEAVER ? &foe_b_frames[0]
                                               : &foe_a_frames[0];
    }
}

/* One sprite per pickup kind (P green, S cyan, B orange — the orb
 * strips' colours are the labels). */
static const sprite4_ref *drop_ref(int kind)
{
    if (kind == PICK_SHIELD) return &orb_s_frames[0];
    if (kind == PICK_BOMB)   return &orb_b_frames[0];
    return &orb_p_frames[0];
}

static int drop_frames(int kind)
{
    if (kind == PICK_SHIELD) return ORB_S_FRAMES;
    if (kind == PICK_BOMB)   return ORB_B_FRAMES;
    return ORB_P_FRAMES;
}

/* Your volley per power level: dx from the hull and vx per bolt, -1 = no
 * slot. p0 wingtips; p1 adds the centre shot; p2 widens it into a
 * four-bolt fan; p3 keeps both (centre + fan). */
static const signed char vol_dx[4][5] = {
    {  2, 32, -1, -1, -1 },
    {  2, 32, 17, -1, -1 },
    {  2, 32, 10, 24, -1 },
    {  2, 32, 17, 10, 24 },
};
static const signed char vol_vx[4][5] = {
    { 0,  0,  0,  0, 0 },
    { 0,  0,  0,  0, 0 },
    { 0,  0, -1,  1, 0 },
    { 0,  0,  0, -1, 1 },
};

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

    /* the fourteen spritegen palettes land in banks 0..13 (assets.h declares
     * them; asset_sprite4 selects the bank per draw, this loads them) */
    gfx_pal_upload(0 * 16, player_palette, 16);
    gfx_pal_upload(1 * 16, foe_a_palette, 16);
    gfx_pal_upload(2 * 16, foe_b_palette, 16);
    gfx_pal_upload(3 * 16, bolt_palette, 16);
    gfx_pal_upload(4 * 16, needle_palette, 16);
    gfx_pal_upload(5 * 16, boom_s_palette, 16);
    gfx_pal_upload(6 * 16, boom_b_palette, 16);
    gfx_pal_upload(7 * 16, sentry_palette, 16);
    gfx_pal_upload(8 * 16, dart_palette, 16);
    gfx_pal_upload(9 * 16, tank_palette, 16);
    gfx_pal_upload(10 * 16, ace_palette, 16);
    gfx_pal_upload(11 * 16, orb_p_palette, 16);
    gfx_pal_upload(12 * 16, orb_s_palette, 16);
    gfx_pal_upload(13 * 16, orb_b_palette, 16);

    c_hud    = arcade1_rgb(0x18, 0x1C, 0x28);
    c_score  = arcade1_rgb(0xFF, 0xE0, 0x60);
    c_lives  = arcade1_rgb(0x7B, 0xE3, 0xF7);
    c_panel  = arcade1_rgb(0x10, 0x14, 0x24);
    c_edge   = arcade1_rgb(0x42, 0x59, 0x7B);
    c_title  = arcade1_rgb(0xFF, 0xE0, 0x60);
    c_sub    = arcade1_rgb(0xDE, 0xE7, 0xF7);
    /* the pre-shot tell: one saturated red no field colour reaches, so
     * the bar under a gun foe reads as warning, never as terrain */
    c_warn   = arcade1_rgb(0xFF, 0x40, 0x40);
    /* the shield ring: brighter than the lives cyan, one step the HUD
     * never uses, so it reads as a bubble, not as a number */
    c_shield = arcade1_rgb(0x8C, 0xF0, 0xFF);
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
    for (i = 0; i < PICK_MAX; i++)
        drops[i].age = -1;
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
    for (i = 0; i < PICK_MAX; i++)
        drops[i].age = -1;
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
    shs[s].dmg = 1;
    shs[s].age = 0;
}

/* The sentry leads its shot: vx = the drift that closes the horizontal
 * gap by the time the needle has fallen `dy` at vy 3, clamped to ±3 so a
 * close-range snap never becomes a sideways bullet. */
static void fire_aimed(struct foe *f)
{
    int s, dx, dy, v;
    for (s = 0; s < SH_MAX; s++)
        if (shs[s].age < 0)
            break;
    if (s == SH_MAX)
        return;
    dx = (px + PLAYER_W / 2) - (f->x + 17);
    dy = (py + PLAYER_H / 2) - (f->y + 30);
    if (dy < 24)
        dy = 24;                     /* muzzle-to-player, never ~0 */
    v = (3 * dx) / dy;
    if (v > 3)
        v = 3;
    if (v < -3)
        v = -3;
    shs[s].x = f->x + 16;
    shs[s].y = f->y + 30;
    shs[s].vx = v;
    shs[s].vy = 3;
    shs[s].team = 1;
    shs[s].dmg = 1;
    shs[s].age = 0;
}

/* The tank's spray: three needles, one straight and two fanning 1 px per
 * frame — a wall to fly through or around, not a sniper. */
static void fire_spray(struct foe *f)
{
    int d;
    for (d = -1; d <= 1; d++) {
        int s;
        for (s = 0; s < SH_MAX; s++)
            if (shs[s].age < 0)
                break;
        if (s == SH_MAX)
            return;
        shs[s].x = f->x + 16;
        shs[s].y = f->y + 40;
        shs[s].vx = d;
        shs[s].vy = 3;
        shs[s].team = 1;
        shs[s].dmg = 1;
        shs[s].age = 0;
    }
}

/* The ace's twin bolts: straight and fast (vy 5) from both wingtips —
 * your own volley, mirrored back at you. */
static void fire_twin(struct foe *f)
{
    int side;
    for (side = 0; side < 2; side++) {
        int s;
        for (s = 0; s < SH_MAX; s++)
            if (shs[s].age < 0)
                break;
        if (s == SH_MAX)
            return;
        shs[s].x = f->x + (side ? ACE_W - 6 : 2);
        shs[s].y = f->y + 20;
        shs[s].vx = 0;
        shs[s].vy = 5;
        shs[s].team = 1;
        shs[s].dmg = 1;
        shs[s].age = 0;
    }
}

/* One foe enters the field: hp, first-shot delay, hover line and the
 * movement table from the header's fleet list. The n_* counters are the
 * observable mix (--vars evidence that composition follows the wave). */
static void spawn_foe(int s, int k, int x, int y)
{
    struct foe *f = &foes[s];
    f->x = x;
    f->y = y;
    f->kind = k;
    f->hp = foe_hp[k];
    f->t = 0;
    f->fire = 40 + arcade1_rand(60);          /* first shot: never early */
    f->hold = HUD_H + 14 + arcade1_rand(4) * 16;  /* sentry hover line   */
    switch (k) {
    case FOE_WEAVER:
        f->vx = 1;
        f->vy = 1 + wscale();
        break;
    case FOE_SENTRY:
        f->vx = arcade1_rand(2) ? 1 : -1;     /* drifts down, then sways */
        f->vy = 1;
        break;
    case FOE_DART:
        f->vx = arcade1_rand(2) ? 1 : -1;
        f->vy = 4 + wscale();                 /* the fastest thing up there */
        break;
    case FOE_TANK:
        f->vx = 0;
        f->vy = wave >= 8 ? 2 : 1;            /* slow is the hull's identity */
        break;
    case FOE_ACE:
        f->vx = 0;
        f->vy = 2;
        break;
    default:                                  /* diver: pure gravity */
        f->vx = 0;
        f->vy = 2 + wscale();
        break;
    }
    switch (k) {                              /* the mix counters */
    case FOE_WEAVER: n_weaver++; break;
    case FOE_SENTRY: n_sentry++; break;
    case FOE_DART:   n_dart++;   break;
    case FOE_TANK:   n_tank++;   break;
    case FOE_ACE:    n_ace++;    break;
    default:         n_diver++;  break;
    }
    enemies++;
}

static void spawn_wave(void)
{
    int u = 0;                        /* unit index across the whole wave */
    int k, i, s;
    int base = 30 + arcade1_rand(110);  /* formation x, from the LCG */
    wave++;
    for (k = 0; k < FOE_KINDS; k++) {
        int n = fleet_tab[wave <= 8 ? wave - 1 : 7][k];
        if (wave > 8 && k == FOE_DIVER) {       /* late waves add divers */
            int extra = wave - 8;
            if (extra > 4)
                extra = 4;
            n += extra;
        }
        for (i = 0; i < n; i++) {
            if (enemies >= 12)          /* the fleet caps: 12 alive, 16 slots */
                return;
            for (s = 0; s < FOE_MAX; s++)
                if (foes[s].hp <= 0)
                    break;
            if (s == FOE_MAX)
                return;
            /* staggered entry: a 71 px formation step, four rows deep
             * above the screen — the y offset is the entry delay */
            spawn_foe(s, k,
                      24 + ((base + u * 71 + arcade1_rand(24))
                            % (SCREEN_W - 72)),
                      HUD_H - 32 - (u % 4) * 26);
            u++;
        }
    }
}

static void foes_update(void)
{
    int i;
    for (i = 0; i < FOE_MAX; i++) {
        struct foe *f = &foes[i];
        int w;
        if (f->hp <= 0)
            continue;
        f->t++;
        w = foe_ref(f->kind)->w;
        /* shared wall bounce, sized by the kind's own hull */
        if (f->x < 4) {
            f->x = 4;
            f->vx = 1;
        } else if (f->x > SCREEN_W - w - 4) {
            f->x = SCREEN_W - w - 4;
            f->vx = -1;
        }
        switch (f->kind) {
        case FOE_WEAVER:                    /* bounce + lean a needle */
            if (--f->fire <= 0) {
                f->fire = 60 + arcade1_rand(60);
                if (f->y > HUD_H)
                    fire_needle(f);
            }
            break;
        case FOE_SENTRY:                    /* descend, hover 5 s, dive out */
            if (f->y < f->hold) {
                f->vy = 1;
            } else if (f->t < 300) {
                f->vy = 0;
                if (--f->fire <= 0) {
                    f->fire = 70 + arcade1_rand(50);
                    fire_aimed(f);
                }
            } else {
                f->vy = 2 + wscale();
                f->vx = 0;
                f->fire = 400;              /* not firing on the way out */
            }
            break;
        case FOE_DART:                      /* fast zigzag, no gun */
            if (f->t % 24 == 0)
                f->vx = -f->vx;             /* strafe: flip every 0.4 s */
            break;
        case FOE_TANK:                      /* slow hull, 3-needle spray */
            if (--f->fire <= 0) {
                f->fire = 90 + arcade1_rand(40);
                if (f->y > HUD_H)
                    fire_spray(f);
            }
            break;
        case FOE_ACE: {                     /* matches your column */
            int v = (px - f->x) / 16;       /* up to 2 px/frame of lead */
            if (v > 2)
                v = 2;
            if (v < -2)
                v = -2;
            f->vx = v;
            if (--f->fire <= 0) {
                f->fire = 70 + arcade1_rand(30);
                if (f->y > HUD_H)
                    fire_twin(f);
            }
            break;
        }
        default:                            /* diver: pure gravity */
            break;
        }
        f->x += f->vx;
        f->y += f->vy;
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

/* What a kill leaves behind — pure function of the kind, `kills` and the
 * current store: aces drop power (bomb charge at full power), tanks a
 * bomb charge, an unhurt sentry a shield, and every fifth kill pays out
 * regardless. Deterministic: no dice, no timers. */
static void spawn_drop(const struct foe *f)
{
    int k = -1, i;
    if (f->kind == FOE_ACE)
        k = power < 3 ? PICK_POWER : PICK_BOMB;
    else if (f->kind == FOE_TANK)
        k = PICK_BOMB;
    else if (f->kind == FOE_SENTRY && !shield)
        k = PICK_SHIELD;
    if (k < 0 && kills % 5 == 0)
        k = power < 3 ? PICK_POWER : PICK_BOMB;
    if (k < 0)
        return;
    for (i = 0; i < PICK_MAX; i++)
        if (drops[i].age < 0)
            break;
    if (i == PICK_MAX)
        return;
    drops[i].x = f->x + foe_ref(f->kind)->w / 2 - 8;
    drops[i].y = f->y + foe_ref(f->kind)->h / 2 - 8;
    drops[i].kind = k;
    drops[i].age = 0;
    n_drops++;
}

/* One hit landed (a bolt or the bomb): hp, score, blast, drop — shared
 * so the bomb awards exactly what a shot would. */
static void damage_foe(struct foe *f, int dmg)
{
    const sprite4_ref *eref = foe_ref(f->kind);
    f->hp -= dmg;
    if (f->hp > 0)
        return;
    f->hp = 0;
    enemies--;
    kills++;
    score += foe_pts[f->kind];
    spawn_boom(f->x + eref->w / 2 - 16, f->y + eref->h / 2 - 16, 0);
    spawn_drop(f);
    sfx(900, 220, 12);
}

static void fire_bolt(void)
{
    int s, n = 0, k = power < 0 ? 0 : (power > 3 ? 3 : power);
    for (n = 0; n < 5 && vol_dx[k][n] >= 0; n++) {
        for (s = 0; s < SH_MAX; s++)
            if (shs[s].age < 0)
                break;
        if (s == SH_MAX)
            break;
        shs[s].x = px + vol_dx[k][n];
        shs[s].y = py + 4;
        shs[s].vx = vol_vx[k][n];
        shs[s].vy = -7;
        shs[s].team = 0;
        shs[s].dmg = 1;
        shs[s].age = 0;
    }
    shots += n;
    fire_timer = 9;
    sfx(1600, 800, 5);
}

/* The charged shot: one heavy bolt up the middle (2 hp), drawn as a
 * double-length streak, on a 0.5 s cooldown — hold B for 30 frames and
 * release. */
static void fire_heavy(void)
{
    int s;
    for (s = 0; s < SH_MAX; s++)
        if (shs[s].age < 0)
            break;
    if (s == SH_MAX)
        return;
    shs[s].x = px + PLAYER_W / 2 - 4;
    shs[s].y = py + 2;
    shs[s].vx = 0;
    shs[s].vy = -6;
    shs[s].team = 0;
    shs[s].dmg = 2;
    shs[s].age = 0;
    shots++;
    fire_timer = 30;
    charge = 0;
    sfx(1200, 400, 8);
}

/* The bomb: every enemy needle gone, 3 hp on every foe (kills award
 * score and drops exactly as a bolt would). B tapped twice inside 0.4 s
 * — the card's choice over SELECT, which the live keymap leaves
 * unbound, so a SELECT bomb could not be fired in --live play. */
static void use_bomb(void)
{
    int i;
    bombs--;
    for (i = 0; i < SH_MAX; i++)
        if (shs[i].age >= 0 && shs[i].team == 1)
            shs[i].age = -1;
    for (i = 0; i < FOE_MAX; i++)
        if (foes[i].hp > 0)
            damage_foe(&foes[i], 3);
    spawn_boom(px + PLAYER_W / 2 - 32, py + PLAYER_H / 2 - 32, 1);
    sfx(1400, 120, 30);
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
            eref = foe_ref(f->kind);
            if (!overlap(s->x + bolt_frames[0].cx, s->y + bolt_frames[0].cy,
                         bolt_frames[0].cw, bolt_frames[0].ch,
                         f->x + eref->cx, f->y + eref->cy,
                         eref->cw, eref->ch))
                continue;
            s->age = -1;
            damage_foe(f, s->dmg);
            break;                              /* one bolt, one target */
        }
    }

    /* pickups vs you: touch collects, even mid-invulnerability */
    for (i = 0; i < PICK_MAX; i++) {
        struct drop *d = &drops[i];
        const sprite4_ref *r;
        if (d->age < 0)
            continue;
        r = drop_ref(d->kind);
        if (!overlap(d->x + r->cx, d->y + r->cy, r->cw, r->ch,
                     px + pref->cx, py + pref->cy, pref->cw, pref->ch))
            continue;
        d->age = -1;
        picks++;
        if (d->kind == PICK_POWER) {
            if (power < 3)
                power++;
        } else if (d->kind == PICK_SHIELD) {
            shield = 1;
        } else {
            bombs++;
        }
        sfx(1040, 1560, 8);
    }

    if (invuln > 0 || state != 1)
        return;

    /* their needles vs you — the shield eats the first hit and breaks */
    for (i = 0; i < SH_MAX; i++) {
        struct shot *s = &shs[i];
        if (s->age < 0 || s->team != 1)
            continue;
        if (overlap(s->x + needle_frames[0].cx, s->y + needle_frames[0].cy,
                    needle_frames[0].cw, needle_frames[0].ch,
                    px + pref->cx, py + pref->cy, pref->cw, pref->ch)) {
            s->age = -1;
            if (shield) {
                shield = 0;
                invuln = 45;               /* the break, not a lost life */
                sfx(300, 900, 8);
            } else {
                player_hit();
            }
            return;
        }
    }

    /* ramming */
    for (i = 0; i < FOE_MAX; i++) {
        struct foe *f = &foes[i];
        const sprite4_ref *eref;
        if (f->hp <= 0)
            continue;
        eref = foe_ref(f->kind);
        if (overlap(f->x + eref->cx, f->y + eref->cy, eref->cw, eref->ch,
                    px + pref->cx, py + pref->cy, pref->cw, pref->ch)) {
            f->hp = 0;
            enemies--;
            spawn_boom(f->x + eref->w / 2 - 16,
                       f->y + eref->h / 2 - 16, 0);
            if (shield) {
                shield = 0;
                invuln = 45;
                sfx(300, 900, 8);
            } else {
                player_hit();
            }
            return;
        }
    }
}

/* The drops ride the world toward you: 1 px/frame faster than the ground
 * scrolls (the clouds' rule), downward — at needle speed, so a pickup
 * arrives on the same cadence as a threat. They also slide toward your
 * column: a kill's reward should be catchable by steering, not by
 * contorting the weave. */
static void drops_update(void)
{
    int i;
    for (i = 0; i < PICK_MAX; i++) {
        struct drop *d = &drops[i];
        int tx;
        if (d->age < 0)
            continue;
        d->y += 3;
        tx = px + PLAYER_W / 2 - 8;           /* your column, drop-centred */
        if (d->x + 2 < tx)
            d->x += 2;
        else if (d->x - 2 > tx)
            d->x -= 2;
        else if (d->x < tx)
            d->x++;
        else if (d->x > tx)
            d->x--;
        d->age++;
        if (d->y > SCREEN_H)
            d->age = -1;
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
    n_diver = n_weaver = n_sentry = 0;
    n_dart = n_tank = n_ace = 0;
    power = 0;
    shield = 0;
    bombs = 0;
    charge = 0;
    picks = 0;
    n_drops = 0;
    last_tap = -1000;               /* no bomb window carries over      */
    bomb_mark = 0;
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
    int b_rel = !(pad & BTN_B) && (prev_pad & BTN_B);
    int b_held = (pad & BTN_B) != 0;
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

    /* B: hold to charge (30 f = 0.5 s), release fires the heavy bolt; a
     * release before full charge counts as a tap, and two taps inside
     * 24 frames set off the bomb. */
    if (b_held) {
        if (charge < 30)
            charge++;
    } else if (b_rel && charge > 0) {
        if (charge >= 30)
            fire_heavy();
        else if (bombs > 0 && frame_no - last_tap <= 24)
            use_bomb();
        else
            last_tap = frame_no;
        charge = 0;
    }

    if (--spawn_timer <= 0) {
        spawn_wave();
        /* spawn rate is part of the curve: 132 frames after wave 1,
         * 92 from wave 6 on (the fleet grows and arrives faster) */
        spawn_timer = 140 - 8 * (wave < 6 ? wave : 6);
    }

    foes_update();
    shots_update();
    booms_update();
    drops_update();
    collide();
    /* every 3000 points refills the bomb store */
    while (score - bomb_mark >= 3000) {
        bombs++;
        bomb_mark += 3000;
    }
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
    text_draw(264, 4, "BOMB", 0xFFFFu);
    text_u32(304, 4, (unsigned)bombs, 2, c_score);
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
        const sprite4_ref *r;
        if (f->hp <= 0)
            continue;
        r = foe_ref(f->kind);
        asset_sprite4(r, f->x, f->y, 2u);
        /* The tell: a gun foe marks itself for the last 0.4 s before it
         * shoots (fire counts down to 0 only when a shot is coming —
         * divers and darts never decrement it, a diving sentry parks it
         * at 400 — so this range means "firing next"). */
        if (f->fire > 0 && f->fire <= 24 &&
            f->y + r->h + 3 <= SCREEN_H)
            arcade1_rect(f->x + r->w / 2 - 5, f->y + r->h + 1, 10, 2,
                         c_warn);
    }

    for (i = 0; i < SH_MAX; i++) {
        struct shot *s = &shs[i];
        if (s->age < 0)
            continue;
        if (s->team == 0 && s->dmg > 1) {
            /* the heavy bolt reads as one long streak */
            asset_sprite4(&bolt_frames[(s->age / 4) % BOLT_FRAMES],
                          s->x, s->y, 0u);
            asset_sprite4(&bolt_frames[(s->age / 4) % BOLT_FRAMES],
                          s->x, s->y + 12, 0u);
        } else if (s->team == 0)
            asset_sprite4(&bolt_frames[(s->age / 4) % BOLT_FRAMES],
                          s->x, s->y, 0u);
        else
            asset_sprite4(&needle_frames[(s->age / 4) % NEEDLE_FRAMES],
                          s->x, s->y, 0u);
    }

    for (i = 0; i < PICK_MAX; i++) {            /* P green, S cyan, B orange */
        struct drop *d = &drops[i];
        if (d->age < 0)
            continue;
        asset_sprite4(&drop_ref(d->kind)[(frame_no / 4) %
                                         drop_frames(d->kind)],
                      d->x, d->y, 0u);
    }

    if (state == 0 ||
        (state == 1 && (!invuln || ((invuln >> 3) & 1) == 0)))
        asset_sprite4(&player_frames[0], px, py, 0u);

    /* the shield: a cyan ring round the hull while one hit is buffered */
    if (state == 1 && shield) {
        arcade1_rect(px - 2, py - 2, PLAYER_W + 4, 1, c_shield);
        arcade1_rect(px - 2, py + PLAYER_H + 1, PLAYER_W + 4, 1, c_shield);
        arcade1_rect(px - 2, py - 2, 1, PLAYER_H + 4, c_shield);
        arcade1_rect(px + PLAYER_W + 1, py - 2, 1, PLAYER_H + 4, c_shield);
    }

    /* the charge meter: a bar over the hull, yellow and full at ready */
    if (state == 1 && charge > 0) {
        int by = py - 5, bx = px + PLAYER_W / 2 - 9;
        if (by < HUD_H + 1)                 /* never hide it under the HUD */
            by = py + PLAYER_H + 3;
        if (by + 2 <= SCREEN_H) {
            arcade1_rect(bx, by, 18, 2, c_edge);
            arcade1_rect(bx, by, 2 + charge / 2, 2,
                         charge >= 30 ? c_score : c_sub);
        }
    }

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
