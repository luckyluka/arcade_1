/* FLYOVER — a vertical shooter for ARCADE-1.
 *
 * You fly a fighter over four sections — sky, farmland, forest,
 * stratosphere — while a fleet attacks in composed waves (cards 11.1,
 * 11.3, 11.6): the D-pad flies, A fires, B charges (card 11.2), and you
 * pick one of three ships before launch (card 11.8). Every sprite is
 * spritegen art (ships keyed from cutouts, fx from fx.py, ground parts
 * from the SD pack) compiled by arc1-assetc from games/flyover/assets.json
 * — prep_art.py regenerates both that manifest and the art strips. The
 * runtime ships are half-size 32-bit RGBA repaints in ship8_half_rgba.h
 * (gen_ship8_half_rgba.py) styled with the same muted palette and
 * procedural grain/light as the backgrounds. The four background biomes
 * are 30x68 maps of 32x32 32-bit RGBA tiles in bg_tiles_assets.h, drawn
 * as two software tilemap batches (opaque base plus stratosphere cloud
 * overlay) through gfx_sprite_rgba_batch().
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
 * curve is a pure function of `wave` — no timers, no dice: nothing in
 * the game calls `arcade1_rand()`. A gun foe marks itself (a red bar
 * under the hull) for the last 0.4 s before it shoots: the readable tell.
 *
 * Difficulty knobs (the DIFFICULTY block below): a slow opening — the
 * first wave arrives after 3 s, the gap between waves starts at ~4 s
 * and shrinks every wave down to a floor, foes fall at a per-kind
 * percent of their speed (foe_speed_pct) and slower still in waves 1-2,
 * and needles fall at 3 px/frame (retuned from 2 in card 11.6).
 * Everything there is a plain #define; change the numbers, not the logic.
 *
 * Hull: each life has the chosen ship's hull points (`ships[].hull` —
 * Delta 3, Needle 2, Bulwark 5 — the bar in the HUD). A
 * needle costs 1, ramming a foe costs RAM_DMG; a shield still eats any
 * one hit whole. At 0 hp a life is lost and the hull refills.
 * Altitude and the ground: the level sets the ship's height. Sky and
 * stratosphere are high — your shots hit planes only. Farmland and forest
 * are low (the HUD says LOW): the ground scrolls down, turrets and
 * barns stand on it, and your shots (and a bomb, harder) hit them too.
 * A destroyed one leaves rubble that scrolls away with the ground.
 *
 * Weapons and pickups (card 11.2):
 *   A      normal volley — 2..5 bolts, the spread grows with `power`
 *   B hold charge (30/24/36 frames by ship); release fires one heavy
 *          bolt (2 hp, long cooldown)
 *   B tap  twice within 0.4 s = the bomb: clears every enemy needle
 *          and deals the ship's bomb_dmg (3/2/5) to every foe (SELECT
 *          is unbound in the live keymap, so the bomb cannot live
 *          there — README)
 *   bomb   earned every 3000 points, also dropped by tanks and every
 *          5th kill; count shown in the HUD
 *   drops  kills leave pickups behind: P power (3 levels), S shield
 *          (absorbs one hit, ring round the hull), B bomb charge.
 *          Which drop is a pure function of the kind + `kills`.
 *
 * Sections and a boss (card 11.3): the world is four altitude biomes —
 * sky, farmland, forest, stratosphere — each with its own generated
 * 32-bit RGBA tilemap, selected when `biome` changes.
 * Every 10th wave spawns the boss alone instead of the fleet: hp
 * 20+4*wave, descends to a hover line, patrols and fans five needles
 * through the same tell bar every gun foe shows; 2000 points. Killing
 * it detonates a shockwave: every enemy needle and every foe still
 * alive is destroyed (with score and drops), then the spawn clock and a
 * short invulnerability give a breather. No fleet spawns while a boss
 * lives. The look is a `biome` table lookup — no timers, no dice.
 *
 * Freestanding C for RV32IM: no libc, 32-bit arithmetic only, and fully
 * deterministic — every spawn, drop, structure and shot rhythm is a pure
 * function of `dist`, `scroll`, `wave` and the frame count (arcade1.h's
 * LCG is seeded to 12345 and never called). Observable state lives in
 * the file-scope globals below, read by name with --vars.
 *
 *   arcade1 run flyover.arc1 --input demo_input.txt \
 *       --vars state,paused,score,lives,hi_score,hits_landed,shots
 *
 * States: 0 = the attract, which flies the baked script (attract.h,
 * generated from demo_input.txt by gen_attract.py) behind the logo —
 * START/A/B skips to select; 1 = flying — START pauses, B while paused
 * quits to the title; 2 = the game-over summary; 3 = ship select.
 */
#include "arcade1.h"
#include "asset.h"
#include "level.h"
#include "text.h"
#ifndef A2_SPRITES
#define A2_SPRITES 1
#endif
#if A2_SPRITES
#include "sprites_rgba.h"
/* The A2 player art is 48x60 but the gameplay box and hit box stay on
 * the 24x24 player cell (12x12 hit box at its centre). */
#define PLAYER_W 24
#define PLAYER_H 24
#else
#include "assets.h"
#include "ship8_half_rgba.h"
#include "orb_pickup_assets.h"
#include "effects/bolt_cyan/bolt_cyan_assets.h"
#include "effects/needle_cyan/needle_cyan_assets.h"
#include "boom_combined_assets.h"
#endif
#include "bg_tiles_assets.h"
#ifdef FLYOVER_W0_STAGE
#include "w0_stage.h"
#endif

#if !A2_SPRITES
/* 8-bpp effect frame tables (each _fNN is a separate static array) */
static const unsigned char *const bolt_cyan_frames[BOLT_CYAN_FRAMES] = {
    bolt_cyan_f00, bolt_cyan_f01, bolt_cyan_f02, bolt_cyan_f03
};
static const unsigned char *const needle_cyan_frames[NEEDLE_CYAN_FRAMES] = {
    needle_cyan_f00, needle_cyan_f01, needle_cyan_f02, needle_cyan_f03
};
static const unsigned char *const boom_big_frames[BOOM_BIG_FRAMES] = {
    boom_big_f00, boom_big_f01, boom_big_f02, boom_big_f03,
    boom_big_f04, boom_big_f05, boom_big_f06, boom_big_f07,
    boom_big_f08, boom_big_f09, boom_big_f10, boom_big_f11
};
static const unsigned char *const boom_small_frames[BOOM_SMALL_FRAMES] = {
    boom_small_f00, boom_small_f01, boom_small_f02, boom_small_f03,
    boom_small_f04, boom_small_f05, boom_small_f06, boom_small_f07,
    boom_small_f08, boom_small_f09, boom_small_f10, boom_small_f11
};
#endif

#define SCREEN_W 960
#define SCREEN_H 540
#define HUD_H    32
/* Ground geometry is per-biome now (band_h below): the section table picks
 * the band height that ground fire and flak bursts stand on. */

#define BTN_UP     0x1u
#define BTN_DOWN   0x2u
#define BTN_LEFT   0x4u
#define BTN_RIGHT  0x8u
#define BTN_A      0x10u
#define BTN_B      0x20u
#define BTN_START  0x40u

/* the attract script, generated from demo_input.txt — after the BTN_*
 * defines because the table is written with those names */
#include "attract.h"

/* --- DIFFICULTY ----------------------------------------------------------
 * The one place to make the game easier or harder. All values are frames
 * (60 = 1 s) or px/frame. "was" is the value before the slow-start pass. */
#define FIRST_WAVE_T    180   /* frames before wave 1 arrives (was 90)      */
#define SPAWN_START     260   /* base gap between waves (was 140)           */
#define SPAWN_STEP      12    /* the gap shrinks this much per wave         */
#define SPAWN_MIN       100   /* ...but never below this (was 92)           */
#define EASY_WAVES      3     /* waves below this are extra slow...         */
#define EASY_PCT        60    /* ...at this % of the speeds below           */
#define FIRST_SHOT_MIN  70    /* a gun foe's first shot, min delay (was 40) */
#define WEAVER_FIRE_MIN 90    /* weaver reload, min (was 60)                */
#define NEEDLE_VY       3     /* enemy needle fall speed (retuned 11.6; was 2) */
#define ACE_BOLT_VY     5     /* the ace's twin bolts (retuned 11.6; was 4) */
#define BOSS_RELIEF_T   150   /* min spawn pause after a boss kill (2.5 s)  */
#define BOSS_RELIEF_INV 60    /* invulnerable frames after a boss kill      */
#define RAM_DMG         2     /* hull points a collision with a foe costs   */
#define HIT_INVULN      60    /* invulnerable frames after a non-fatal hit  */
#define CHAIN_T         120   /* frames before kill chain breaks (2 s)      */
#define CLEAR_CHAIN_CAP 3     /* max chain steps from one bomb / shockwave  */
#define ALT_TOP         1000  /* starting altitude (stratosphere)           */
#define ALT_GROUND      350   /* below this, shots/bombs hit ground objects */
#define DIST_STEP       2     /* px flown per flying frame (constant rate)  */
#define GOBJ_MAX        10    /* ground objects alive at once               */
#define GOBJ_SPACING    80    /* scroll px between ground-object slots      */

/* --- pools --------------------------------------------------------------- */
#define FOE_MAX   16
#define SH_MAX    32          /* bolts + needles, one pool, team-tagged;
                               * the power-3 volley is 5 wide, so the
                               * player needs headroom over the fleet's */
#define BOOM_MAX  8
#define PICK_MAX  8           /* pickups on the field at once          */
/* the pickup kinds — indices into drop_ref and the collect switch */#define PICK_POWER  0
#define PICK_SHIELD 1
#define PICK_BOMB   2

/* the fleet's kinds — indices into foe_hp/foe_pts/fleet_tab and the
 * sprite tables (foe_ref). 9 fleet kinds; the boss rides at index 9
 * (== FOE_KINDS), which is the last slot of every table. */
#define FOE_DIVER  0
#define FOE_WEAVER 1
#define FOE_SENTRY 2
#define FOE_DART   3
#define FOE_TANK   4
#define FOE_ACE    5
#define FOE_SHARK  6
#define FOE_SLIME  7
#define FOE_JACK   8
#define FOE_KINDS  9
/* the boss is a kind for damage/ref purposes but never a fleet kind:
 * wave 10, 20, ... spawn it INSTEAD of a wave composition. Index 9
 * (== FOE_KINDS) is the last slot of every fleet table. */
#define FOE_BOSS   9

/* --- observable state: file-scope globals, the tools read them by name -- */
int state = 0;                /* 0 attract/title, 1 flying, 2 summary,
                                   3 ship select                       */
int paused = 0;               /* 1 = flight frozen by START (state 1)   */
int hi_score = 0;             /* best score this session — never reset  */
int hits_landed = 0;          /* your bolts that connected with a target */
int ship = 0;                 /* chosen ship index, 0..SHIP_COUNT-1  */
int score = 0;
int lives = 3;
int hp = 3;                   /* hull points left on this life       */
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
int n_shark = 0, n_slime = 0, n_jack = 0;
/* weapons and pickups (card 11.2) — the lock vars of the acceptance */
int power = 0;                /* 0..3: the volley's level            */
int shield = 0;               /* 1 = one hit still buffered          */
int bombs = 0;                /* bomb charges in store               */
int charge = 0;               /* B held: frames of charge, 0..30     */
int picks = 0;                /* pickups collected this game         */
int n_drops = 0;              /* pickups dropped this game           */
/* sections and the boss (card 11.3) — biome is the boundary evidence,
 * the rest is the look it selects and the boss fight's state */
int biome = 0;                /* 0 sky, 1 farmland, 2 forest, 3 strat */
int band_h = 16;              /* ground band height, px              */
int n_boss = 0;               /* bosses faced this game              */
int boss_hp = 0;              /* the live boss's hp; 0 = none        */
int boss_max = 0;             /* hp it entered with — the bar's scale */
/* altitude and the ground layer — continuous dive from ALT_TOP down to
 * 0 as a pure function of `dist`. `altitude` (0/1) flips at ALT_GROUND. */
int dist = 0;                 /* px flown this game (constant-rate)  */
int alt = ALT_TOP;            /* current altitude, ALT_TOP..0        */
int altitude = 0;             /* 0 high, 1 low (alt < ALT_GROUND)    */
int gkills = 0;               /* ground objects destroyed this game  */
int n_gobj = 0;               /* ground objects spawned this game    */
/* chain scoring (card 11.9) */
int chain = 0;                /* kills in the current streak         */
int mult = 1;                 /* score multiplier, 1..8              */
int chain_t = 0;              /* frames left before streak breaks    */
int best_chain = 0;           /* highest chain reached this game     */
/* level script (card 11.6) */
int ev_i = 0;                 /* script cursor in level[]            */
int ev_dropped = 0;           /* tail units dropped by cap           */
int banner = 0;               /* current banner id (EV_BANNER)       */
int flak_active = 0;          /* 1 while an AA flak zone fires       */
/* ground structure observables (card 11.5) — recomputed from the live pool
 * each frame, plus the spawned/takeoff counters that only ever increase */
int gst_spawned = 0;          /* structures spawned this game        */
int gst_spawned_airstrip = 0; /* GST_AIRSTRIP spawned                */
int gst_spawned_bridge = 0;   /* GST_BRIDGE spawned                  */
int gst_spawned_radar = 0;    /* GST_RADAR_BNK spawned               */
int gst_spawned_convoy = 0;   /* GST_CONVOY spawned                  */
int gst_alive = 0;            /* structures with st == 1             */
int gst_parts_alive = 0;      /* parts with st == 1                  */
int gst_takeoffs = 0;         /* parked fighters that became foes    */

#ifdef FLYOVER_W0_STAGE
/* W0 walking-skeleton debug stage observables.  Compiled into the
 * flyover_w0.arc1 debug build only; the normal ROM excludes this block so
 * G0 stays byte-identical. */
int w0_stage_active = 1;      /* 1 = this build flies the W0 stage    */
int w0_air_spawned = 0;       /* 1 once the first .lvl wave fired     */
int w0_stage_clear = 0;       /* 1 once the clear trigger fired       */
int w0_target_hp = 0;         /* remaining hp of the .lvl target      */
int w0_target_alive = 0;      /* 1 while the target is alive          */
int w0_target_kills = 0;      /* ground targets destroyed this run    */
int w0_wave_dist = 0;         /* dist at the first wave trigger       */
int w0_target_dist = 0;       /* dist when the target became active   */
int w0_clear_dist = 0;        /* dist when stage_end fired            */
int w0_waiting_clear = 0;     /* 1 while wait_clear holds the cursor  */
#endif

/* --- internal state ------------------------------------------------------ */
static int fire_timer, invuln, spawn_timer, prev_pad, prev_host;
static int attract_t;         /* frames flown since the attract (re)start */
static int wait_clear;        /* 1 while EV_BOSS/EV_WAIT_CLEAR holds */
static int flak_x0, flak_x1;  /* flak zone x bounds                   */
static int flak_timer;        /* frames until next flak burst         */
static int hit_t;             /* frames left of a non-fatal hit's feedback:
                               * fast flicker, red ring, edge flash       */
static int alt_flash;         /* HUD flash frames on ALT_GROUND crossing  */
static int px_fp, py_fp;      /* 4.4 fixed-point player position          */
static int raw_score;         /* unmultiplied score for free-bomb pacing  */
static int chain_flash;       /* HUD flash frames on new best_chain       */
static int in_clear;          /* 1 during bomb / boss_shockwave           */
static int clear_chain_left;  /* remaining chain steps in this clear      */
static int last_tap;          /* frame of the last B tap: the bomb's
                               * second-tap window (24 f)              */
static int bomb_mark;         /* score at the last free bomb: every
                               * 3000 points the store refills        */
static int applied = -1;      /* biome whose table is loaded; -1 = none */
#if A2_SPRITES
static int a2_bank;           /* player bank: -1 left, 0 centre, 1 right */
static int a2_muzzle;         /* frames left on the muzzle flash        */
#endif
static int snd_timer, snd_len, snd_f0, snd_f1;
static unsigned c_hud, c_score, c_lives, c_panel, c_edge, c_title, c_sub;
static unsigned c_warn;        /* the pre-shot tell's red bar            */
static unsigned c_hp;          /* the hull bar's filled segments         */
static unsigned c_go[8];       /* ground objects: dark, steel, wall, roof,
                                * rubble, windows, concrete (runway/bridge) */
static unsigned c_shield;      /* the ring round a buffered hull         */
/* Software tilemap for the RGBA biome background.  The batch instance
 * layout is the 16-byte SPRITE_RGBA_BATCH format from gfx.h (+12 alpha is
 * 0 = skip, 255 = no change; the per-pixel alpha still blends).  The
 * visible playfield is 30x18 32px tiles: 960 px wide and enough rows to
 * cover the 540px screen at any sub-tile scroll offset. */
#define BG_VIS_ROWS 18
struct bg_inst {
    short x, y;
    unsigned addr;
    unsigned char w, h, bank, flags, alpha;
    unsigned char pad[3];
};
typedef char bg_inst_layout_check[(sizeof(struct bg_inst) == 16) ? 1 : -1];
static struct bg_inst bg_base_inst[BG_TILE_COLS * BG_VIS_ROWS];
static struct bg_inst bg_cloud_inst[BG_TILE_COLS * BG_VIS_ROWS];

/* t = frames alive (the dart's strafe rhythm, the sentry's shift timer);
 * hold = the sentry's hover line, y. Both set for every kind so spawn
 * needs no branching beyond the movement table. */
#define PATH_NONE    0
#define PATH_SWEEP_R 1
#define PATH_SWEEP_L 2
#define PATH_CROSS_R 3
#define PATH_CROSS_L 4
#define PATH_LOOP    5
#define PATH_AMBUSH  6
#define PATH_WEAVE   7
#define PATH_COUNT   8

struct foe  { int x, y, kind, hp, vx, vy, fire, t, hold, ay, path, unit_idx; };
/* A2 projectile styles (the legacy draw path ignores spr). */
#define SHOT_NEEDLE 0
#define SHOT_P1     1
#define SHOT_P2     2
#define SHOT_P3     3
#define SHOT_HEAVY  4
#define SHOT_ORB_S  5
#define SHOT_ORB_M  6
#define SHOT_RING   7
#define SHOT_BEAM   8
/* Explosion classes: x,y are the blast centre under A2. */
#define BOOM_SMALL  0
#define BOOM_MED    1
#define BOOM_LARGE  2
#define BOOM_BOMB   3
struct shot { int x, y, vx, vy, team, age, dmg, spr; }; /* team 0 = yours, 1 = theirs */
struct boom { int x, y, big, age; };          /* age < 0 = free */
struct drop { int x, y, kind, age; };         /* age < 0 = free  */
static struct foe  foes[FOE_MAX];
static struct shot shs[SH_MAX];
static struct boom booms[BOOM_MAX];
static struct drop drops[PICK_MAX];

/* --- the ground layer ----------------------------------------------------- */
/* Things that stand on the ground and scroll with it. st: 0 free, 1
 * alive, 2 rubble (a wreck that keeps scrolling away). They exist only
 * in low-altitude sections, and only your shots from a low section can
 * hurt them — a pure function of `scroll`, no timers, no dice. */
#define GO_TURRET   0         /* fixed gun: aimed needle every ~2 s     */
#define GO_BUILDING 1         /* no gun: a barn, a depot — score only   */
#define GO_KINDS    2
struct gobj { int x, y, kind, st, hp, fire; };
static struct gobj gobjs[GOBJ_MAX];
static const unsigned char go_hp[GO_KINDS]  = { 3, 4 };
static const int           go_pts[GO_KINDS] = { 150, 100 };
#if A2_SPRITES
/* A2 ground art: a 36x36 turret base with barrel, a 64x48 AA battery. */
static const unsigned char go_w[GO_KINDS]   = { 36, 64 };
static const unsigned char go_h[GO_KINDS]   = { 44, 48 };
#else
static const unsigned char go_w[GO_KINDS]   = { 44, 60 };
static const unsigned char go_h[GO_KINDS]   = { 44, 52 };
#endif

/* --- multi-part ground structures (authored, tied to dist) ------------
 * Ground structures replace the hash-scattered gobjs. Each is a set of
 * parts anchored in world space, scrolling with the ground. Parts can be
 * damaged independently; structure-level logic runs per kind. All state
 * is deterministic: no arcade1_rand(), pure functions of dist/frame. */

/* part roles */
#define GP_RUNWAY   0   /* indestructible runway / bridge strip        */
#define GP_PARKED   1   /* parked fighter: destructible, takes off     */
#define GP_FLANK    2   /* bridge flank turret: destructible, fires    */
#define GP_CORE     3   /* bridge core: destructible, death → chain    */
#define GP_RADAR    4   /* radar dish: destructible, speeds turrets    */
#define GP_BUNKER   5   /* bunker: destructible, score only            */
#define GP_CAR      6   /* convoy car: destructible, moving            */
#define GPART_KINDS 7

#define GST_MAX   4
#define GPART_MAX 12

struct gpart { int x, y, w, h, role, hp, st; }; /* st: 0 gone, 1 alive */
struct gstruct {
    int x, y;           /* anchor, world coords */
    int kind;           /* GST_* */
    int st;             /* 0 free, 1 active, 2 dying */
    int nparts;
    struct gpart parts[GPART_MAX];
    int vx;             /* convoy x movement (px/frame) */
    int sub;            /* sub-timer: takeoff / chain / fire-rate */
};
static struct gstruct gstructs[GST_MAX];
static const int gstruct_pts[GST_KINDS] = { 400, 800, 600, 500 };

static void gstruct_init(struct gstruct *gs, int kind, int x, int y);
static void gstructs_update(int step);
static void gstructs_draw(void);
static void collide_structs(void);
static void flak_update(void);
static void gstruct_takeoff(struct gstruct *gs, int pi);
static void attract_reset(void);   /* init_world() boots into the attract */
static void flight(unsigned pad);  /* one frame of world simulation      */
/* --- altitude profile and tables (card 11.7, stretched 11.6) ----------- */
/* Keyframes (dist, alt): linearly interpolated in integer math. Level
 * flight = two keyframes with equal alt; last keyframe holds. */
static const struct { unsigned short dist; short alt; } profile[] = {
    {     0, 1000 },          /* stratosphere */
    {  4000,  740 },          /* enter sky */
    { 15000,  560 },          /* hold sky across Section 1 */
    { 21600,  440 },          /* enter farmland (Section 2) */
    { 23000,  340 },          /* cross ALT_GROUND */
    { 26400,  190 },          /* enter forest (Section 3) */
    { 31200,    0 },          /* treetops (holds) */
};
#define PROFILE_N ((int)(sizeof(profile) / sizeof(profile[0])))

static int alt_at(int d)
{
    int i;
    if (d <= (int)profile[0].dist)
        return profile[0].alt;
    for (i = 1; i < PROFILE_N; i++) {
        if (d <= (int)profile[i].dist) {
            int d0 = profile[i - 1].dist, d1 = profile[i].dist;
            int a0 = profile[i - 1].alt,  a1 = profile[i].alt;
            return a0 + ((a1 - a0) * (d - d0)) / (d1 - d0);
        }
    }
    return profile[PROFILE_N - 1].alt;
}

/* Biome band table on `alt`: first row with alt >= min_alt wins. */
static const struct { short min_alt; unsigned char biome; } alt_biome_tab[] = {
    { 750, 3 },               /* stratosphere */
    { 450, 0 },               /* sky          */
    { 200, 1 },               /* farmland     */
    {   0, 2 },               /* forest       */
};

static int biome_of(int a)
{
    int i;
    for (i = 0; i < 4; i++)
        if (a >= alt_biome_tab[i].min_alt)
            return alt_biome_tab[i].biome;
    return 2;
}

/* Ground scroll speed rises as you descend (1 at top .. 3 at bottom).
 * Rule: every ground-locked thing (scroll, clouds, gobjs) moves with
 * scroll_v(alt); dist stays constant-rate so script timing never shifts. */
static const struct { short min_alt; unsigned char step; } scroll_tab[] = {
    { 650, 1 },
    { 350, 2 },
    {   0, 3 },
};

static int scroll_v(int a)
{
    int i;
    for (i = 0; i < 3; i++)
        if (a >= scroll_tab[i].min_alt)
            return scroll_tab[i].step;
    return 3;
}

/* per section: the chance (%) a slot holds an object and which kind the
 * slot's hash picks (4 entries, chosen by hash bits) */
static const unsigned char go_chance[4] = { 0, 50, 65, 0 };
static const unsigned char go_pick[4][4] = {
    { 0, 0, 0, 0 },           /* sky: none (high altitude)               */
    { 1, 1, 0, 1 },           /* farmland: barns, the odd turret         */
    { 0, 0, 1, 0 },           /* forest: hidden turrets                  */
    { 0, 0, 0, 0 },           /* stratosphere: no ground                 */
};

/* --- the fleet's tables --------------------------------------------------- */
static const unsigned char foe_hp[FOE_KINDS + 1] =
    { 1, 2, 3, 1, 5, 4, 3, 2, 1, 0 };   /* boss hp is set at spawn: 20+4*wave */
static const int foe_pts[FOE_KINDS + 1] =
    { 100, 250, 300, 200, 400, 500, 350, 300, 450, 2000 };

/* FALL SPEED, top to bottom, as a percent of each kind's own vy (the
 * vy values live in spawn_foe: diver 2+, weaver 1+, sentry 1, dart 4+,
 * tank 1-2, ace 2, boss 2). 100 = the old speed, 50 = half. Whole
 * pixels can't go below 1 px/frame, so foes carry a fractional
 * remainder (ay). Sideways motion is not scaled. Order: diver,
 * weaver, sentry, dart, tank, ace, shark, slime, jack, boss. */
static const unsigned char foe_speed_pct[FOE_KINDS + 1] =
    { 70, 70, 80, 50, 100, 80, 90, 60, 85, 100 };

/* Wave composition: how many of each kind spawn at wave 1..8 (row
 * wave-1); from wave 9 on the wave-8 mix stands, plus divers — capped
 * at four extra, and the fleet itself caps at 12 alive. The kinds enter
 * in order: sentry at 4, dart at 5, tank at 7, ace at 8, then shark,
 * slime, jack join at wave 9 (all in the wave-8 row). Columns are
 * FOE_DIVER..FOE_JACK. */
static const unsigned char fleet_tab[8][FOE_KINDS] = {
    { 2, 0, 0, 0, 0, 0, 0, 0, 0 },   /* wave 1  */
    { 3, 0, 0, 0, 0, 0, 0, 0, 0 },   /* wave 2  */
    { 2, 1, 0, 0, 0, 0, 0, 0, 0 },   /* wave 3  */
    { 2, 1, 1, 0, 0, 0, 0, 0, 0 },   /* wave 4  — sentry enters */
    { 2, 1, 1, 1, 0, 0, 0, 0, 0 },   /* wave 5  — dart enters   */
    { 2, 2, 1, 1, 0, 0, 0, 0, 0 },   /* wave 6  */
    { 2, 2, 1, 1, 1, 0, 0, 0, 0 },   /* wave 7  — tank enters   */
    { 2, 2, 1, 1, 1, 1, 1, 1, 1 },   /* wave 8  — ace enters; shark/slime/jack join late */
};

/* Difficulty step: +0 at waves 1-3, +1 at 4-7, +2 from 8 (capped).
 * Speeds add it; the demo's wave 7 gets +1 — tense, not unfair. */
static int wscale(void)
{
    int s = wave / 4;
    return s > 2 ? 2 : s;
}

#if A2_SPRITES
/* --- A2 sprite-table helpers -------------------------------------------
 * Every runtime sprite comes from the generated id-indexed table in
 * sprites_rgba.h (built from sprite_registry.json).  Coordinates here are
 * screen pixels; a2_draw_center() centres an image on (cx,cy). */
static int a2_angle16(int vx, int vy)
{
    static const short dx[16] = {
        0, 383, 707, 924, 1000, 924, 707, 383,
        0, -383, -707, -924, -1000, -924, -707, -383
    };
    static const short dy[16] = {
        -1000, -924, -707, -383, 0, 383, 707, 924,
        1000, 924, 707, 383, 0, -383, -707, -924
    };
    int i, best = 0, bestd = -2147483647;
    if (vx == 0 && vy == 0)
        return 8;
    for (i = 0; i < 16; i++) {
        int d = vx * dx[i] + vy * dy[i];
        if (d > bestd) {
            bestd = d;
            best = i;
        }
    }
    return best;
}

static int a2_angle8(int vx, int vy)
{
    static const short dx[8] = { 0, 707, 1000, 707, 0, -707, -1000, -707 };
    static const short dy[8] = { -1000, -707, 0, 707, 1000, 707, 0, -707 };
    int i, best = 0, bestd = -2147483647;
    if (vx == 0 && vy == 0)
        return 4;
    for (i = 0; i < 8; i++) {
        int d = vx * dx[i] + vy * dy[i];
        if (d > bestd) {
            bestd = d;
            best = i;
        }
    }
    return best;
}

static void a2_draw_id(int id, int x, int y, unsigned flags)
{
    const spr_rgba_t *s;
    if (id < 1 || id >= SPR_RGBA_COUNT)
        return;
    s = &spr_rgba_table[id];
    if (!s->pix)
        return;
    gfx_sprite_rgba(x, y, s->pix, s->w, s->h, flags);
}

static void a2_draw_center(int id, int cx, int cy, unsigned flags)
{
    const spr_rgba_t *s;
    if (id < 1 || id >= SPR_RGBA_COUNT)
        return;
    s = &spr_rgba_table[id];
    if (!s->pix)
        return;
    gfx_sprite_rgba(cx - (int)s->w / 2, cy - (int)s->h / 2,
                    s->pix, s->w, s->h, flags);
}

static int a2_frame_id(int first, int count, int period, int age)
{
    int f = 0;
    if (count > 1 && period > 0)
        f = (age / period) % count;
    return first + f;
}

/* Animate using the period recorded in the registry table. */
static int a2_anim(int first, int count, int age)
{
    int period = 0;
    if (first >= 1 && first < SPR_RGBA_COUNT)
        period = spr_rgba_table[first].period;
    return a2_frame_id(first, count, period, age);
}

/* Aircraft shadows sit a constant (+8,+12) px down-right of the sprite. */
static void a2_draw_center_shadow(int id, int cx, int cy, unsigned flags)
{
    a2_draw_center(id, cx + 8, cy + 12, flags);
}

static int a2_foe_bank(const struct foe *f)
{
    return f->vx < 0 ? -1 : (f->vx > 0 ? 1 : 0);
}

static int a2_foe_heli_id(int first, int age)
{
    return a2_frame_id(first, 4, 8, age);
}

/* Ground turret: base centred on (cx,cy), barrel rotated toward (tx,ty). */
static void a2_draw_turret(int cx, int cy, int tx, int ty)
{
    int ang = a2_angle16(tx - cx, ty - cy);
    a2_draw_id(SPR_ID_G_TURRET_BASE, cx - 18, cy - 18, 0);
    a2_draw_id(SPR_ID_G_TURRET_BARREL_A0 + ang, cx - 8, cy - 14, 0);
}

/* One ground object at its box top-left (x,y). Used by the live pool and
 * by the W0 stage target, so both stay on the same A1 art. */
static void a2_draw_gobj(int kind, int x, int y, int fire)
{
    if (kind == GO_TURRET) {
        int cx = x + (int)go_w[GO_TURRET] / 2;
        int cy = y + 8 + 18;
        a2_draw_turret(cx, cy, px + PLAYER_W / 2, py + PLAYER_H / 2);
        if (altitude && fire <= 24 &&
            y + (int)go_h[GO_TURRET] + 8 <= SCREEN_H)
            arcade1_rect(x + (int)go_w[GO_TURRET] / 2 - 10,
                         y + (int)go_h[GO_TURRET] + 2, 20, 4, c_warn);
    } else {
        int f = fire <= 24 ? 1 : (frame_no / 10) & 1;
        a2_draw_id(SPR_ID_G_AA_BATTERY_F0 + f, x, y, 0);
    }
}

/* Explosion classes: 0 small (32 px), 1 medium (64 px), 2 large
 * (128 px), 3 player bomb blast (160 px). */
static const unsigned char a2_boom_count[4] = { 6, 8, 10, 8 };
static const unsigned char a2_boom_dur[4]   = { 18, 24, 36, 30 };
static const unsigned short a2_boom_first[4] = {
    SPR_ID_FX_EXPL_S_F0, SPR_ID_FX_EXPL_M_F0,
    SPR_ID_FX_EXPL_L_F0, SPR_ID_FX_BOMB_BLAST_F0
};

static int a2_boom_class(int cls)
{
    return (cls < 0 || cls > 3) ? 0 : cls;
}

static void a2_draw_boom(const struct boom *b)
{
    int cls = a2_boom_class(b->big);
    int n = a2_boom_count[cls], f;
    if (b->age < 0)
        return;
    f = (b->age * n) / a2_boom_dur[cls];
    if (f >= n)
        f = n - 1;
    a2_draw_center(a2_boom_first[cls] + f, b->x, b->y, 0);
}

static void a2_draw_shot(const struct shot *s)
{
    if (s->team == 0) {
        if (s->spr == SHOT_HEAVY) {
            int ang = a2_angle16(s->vx, s->vy);
            a2_draw_center(SPR_ID_MISSILE_P_A0 + ang, s->x, s->y, 0);
        } else {
            int base = s->spr == SHOT_P2 ? SPR_ID_SHOT_P2_P1 :
                       s->spr == SHOT_P3 ? SPR_ID_SHOT_P3_P1 :
                                           SPR_ID_SHOT_P1_P1;
            a2_draw_center(a2_anim(base, 2, s->age), s->x, s->y, 0);
        }
    } else {
        int ang = a2_angle16(s->vx, s->vy);
        switch (s->spr) {
        case SHOT_ORB_S:
            a2_draw_center(a2_anim(SPR_ID_EB_ORB_S_F0, 2, s->age),
                           s->x, s->y, 0);
            break;
        case SHOT_ORB_M:
            a2_draw_center(a2_anim(SPR_ID_EB_ORB_M_F0, 2, s->age),
                           s->x, s->y, 0);
            break;
        case SHOT_RING:
            a2_draw_center(a2_anim(SPR_ID_EB_RING_F0, 2, s->age),
                           s->x, s->y, 0);
            break;
        case SHOT_BEAM:
            a2_draw_center(a2_anim(SPR_ID_EB_BEAM_F0, 2, s->age),
                           s->x, s->y, 0);
            break;
        default:
            a2_draw_center(SPR_ID_EB_NEEDLE_A0 + ang, s->x, s->y, 0);
            break;
        }
    }
}

static void a2_draw_drop(const struct drop *d)
{
    int base = d->kind == PICK_SHIELD ? SPR_ID_PK_MEDAL_SPIN_0 :
               d->kind == PICK_BOMB ? SPR_ID_PK_BOMB_SPIN_0 :
                                      SPR_ID_PK_POWER_SPIN_0;
    a2_draw_id(a2_anim(base, 4, frame_no), d->x, d->y, 0);
}

static void a2_foe_draw(const struct foe *f)
{
    unsigned fl = (f->vy < 0) ? 0u : 2u;
    int bank = a2_foe_bank(f);
    int id;
    switch (f->kind) {
    case FOE_DIVER:
        a2_draw_center_shadow(SPR_ID_E_SCOUT_SHADOW, f->x, f->y, fl);
        a2_draw_center(SPR_ID_E_SCOUT, f->x, f->y, fl);
        break;
    case FOE_WEAVER:
    case FOE_ACE:
        if (f->kind == FOE_ACE && f->vx == 0)
            bank = 0;
        id = bank < 0 ? SPR_ID_E_INTERCEPTOR_BANK_L :
             bank > 0 ? SPR_ID_E_INTERCEPTOR_BANK_R :
                        SPR_ID_E_INTERCEPTOR_BANK_C;
        a2_draw_center_shadow(SPR_ID_E_INTERCEPTOR_SHADOW, f->x, f->y, fl);
        a2_draw_center(id, f->x, f->y, fl);
        break;
    case FOE_SENTRY:
    case FOE_SHARK:
        a2_draw_center_shadow(SPR_ID_E_HELI_SHADOW, f->x, f->y, fl);
        a2_draw_center(a2_foe_heli_id(SPR_ID_E_HELI_F0, frame_no),
                       f->x, f->y, fl);
        a2_draw_center(a2_foe_heli_id(SPR_ID_E_HELI_ROTOR_0, frame_no + 2),
                       f->x, f->y, fl);
        break;
    case FOE_DART:
    case FOE_SLIME:
        a2_draw_center(a2_frame_id(SPR_ID_E_DRONE_SPIN_0, 4, 8, frame_no),
                       f->x, f->y, fl);
        break;
    case FOE_TANK: {
        int hp0 = foe_hp[FOE_TANK];
        int dmg = (f->hp * 3 > hp0 * 2) ? 0 :
                  (f->hp * 3 > hp0) ? 1 : 2;
        id = dmg == 0 ? SPR_ID_E_CARRIER :
             dmg == 1 ? SPR_ID_E_CARRIER_DAMAGED :
                        SPR_ID_E_CARRIER_CRITICAL;
        a2_draw_center_shadow(SPR_ID_E_CARRIER_SHADOW, f->x, f->y, fl);
        a2_draw_center(id, f->x, f->y, fl);
        if (dmg > 0)
            a2_draw_center(a2_frame_id(SPR_ID_FX_SMOKE_F0, 6, 12, frame_no),
                           f->x - 24 + dmg * 8, f->y - 8, 0);
        break;
    }
    case FOE_JACK:
        a2_draw_center_shadow(SPR_ID_M_GUNSHIP_SHADOW, f->x, f->y, fl);
        a2_draw_center(a2_frame_id(SPR_ID_M_GUNSHIP_F0, 4, 8, frame_no),
                       f->x, f->y, fl);
        a2_draw_center(a2_frame_id(SPR_ID_M_GUNSHIP_ROTOR_0, 4, 8,
                                   frame_no + 2), f->x, f->y, fl);
        break;
    case FOE_BOSS: {
        int topx = f->x - 84;
        int topy = f->y - 96;
        int dmg = (boss_max > 0 && f->hp * 3 > boss_max * 2) ? 0 :
                  (boss_max > 0 && f->hp * 3 > boss_max) ? 1 : 2;
        int tcx = (px + PLAYER_W / 2) - (topx + 38);
        int tcy = (py + PLAYER_H / 2) - (topy + 48);
        int ang = a2_angle16(tcx, tcy);
        a2_draw_id(SPR_ID_B_ARM_L_ARM_L_D0 + dmg, topx + 0, topy + 48, 0);
        a2_draw_id(SPR_ID_B_ARM_R_ARM_R_D0 + dmg, topx + 112, topy + 48, 0);
        a2_draw_id(SPR_ID_B_BODY_BODY_D0 + dmg, topx + 36, topy + 48, 0);
        a2_draw_id(SPR_ID_B_TURRET_L_TURRET_L_A0 + ang,
                   topx + 20, topy + 30, 0);
        tcx = (px + PLAYER_W / 2) - (topx + 130);
        tcy = (py + PLAYER_H / 2) - (topy + 48);
        ang = a2_angle16(tcx, tcy);
        a2_draw_id(SPR_ID_B_TURRET_R_TURRET_R_A0 + ang,
                   topx + 112, topy + 30, 0);
        a2_draw_id(SPR_ID_B_CORE_CORE_D0 + ((frame_no / 8) & 1),
                   topx + 68, topy + 80, 0);
        break;
    }
    default:
        break;
    }
}

static void foe_box(int kind, int *cx, int *cy, int *cw, int *ch,
                    int *w, int *h)
{
    int bw = 0, bh = 0, sw = 0, sh = 0;
    switch (kind) {
    case FOE_DIVER:  sw = 30;  sh = 34;  bw = 18; bh = 20; break;
    case FOE_WEAVER: sw = 40;  sh = 46;  bw = 22; bh = 22; break;
    case FOE_SENTRY: sw = 56;  sh = 56;  bw = 24; bh = 24; break;
    case FOE_DART:   sw = 20;  sh = 20;  bw = 12; bh = 12; break;
    case FOE_TANK:   sw = 112; sh = 84;  bw = 64; bh = 36; break;
    case FOE_ACE:    sw = 40;  sh = 46;  bw = 22; bh = 22; break;
    case FOE_SHARK:  sw = 56;  sh = 56;  bw = 24; bh = 24; break;
    case FOE_SLIME:  sw = 20;  sh = 20;  bw = 12; bh = 12; break;
    case FOE_JACK:   sw = 96;  sh = 88;  bw = 48; bh = 36; break;
    case FOE_BOSS:   sw = 168; sh = 192; bw = 96; bh = 96; break;
    default: break;
    }
    if (cx) *cx = -(bw / 2);
    if (cy) *cy = -(bh / 2);
    if (cw) *cw = bw;
    if (ch) *ch = bh;
    if (w)  *w = sw;
    if (h)  *h = sh;
}
#else
/* One sprite per kind — the draw and collision paths share it. */
static const sprite4_ref *foe_ref(int kind)
{
    switch (kind) {
    case FOE_BOSS:   return &boss_frames[0];
    case FOE_SENTRY: return &sentry_frames[0];
    case FOE_DART:   return &dart_frames[0];
    case FOE_TANK:   return &tank_frames[0];
    case FOE_ACE:    return &ace_frames[0];
    default:         return kind == FOE_WEAVER ? &foe_b_frames[0]
                                               : &foe_a_frames[0];
    }
}

/* Collision box and size for the RGBA ship kinds.  The legacy gameplay
 * boxes and full-size reference dimensions stay unchanged so halving the
 * drawn art does not alter hit detection, wall bounce or blast placement. */
static void foe_box(int kind, int *cx, int *cy, int *cw, int *ch,
                    int *w, int *h)
{
    int x = 0, y = 0, bw = 0, bh = 0, sw = 0, sh = 0;
    switch (kind) {
    case 0:  x=24; y=50; bw=30; bh=28; sw=SHIP8_003_W*2; sh=SHIP8_003_H*2; break;
    case 1:  x=32; y=50; bw=40; bh=28; sw=SHIP8_008_W*2; sh=SHIP8_008_H*2; break;
    case 2:  x=24; y=50; bw=40; bh=28; sw=SHIP8_009_W*2; sh=SHIP8_009_H*2; break;
    case 3:  x=28; y=50; bw=40; bh=28; sw=SHIP8_010_W*2; sh=SHIP8_010_H*2; break;
    case 4:  x=33; y=50; bw=40; bh=28; sw=SHIP8_011_W*2; sh=SHIP8_011_H*2; break;
    case 5:  x=40; y=50; bw=40; bh=28; sw=SHIP8_012_W*2; sh=SHIP8_012_H*2; break;
    case 6:  x=35; y=50; bw=40; bh=28; sw=SHIP8_014_W*2; sh=SHIP8_014_H*2; break;
    case 7:  x=55; y=50; bw=40; bh=28; sw=SHIP8_015_W*2; sh=SHIP8_015_H*2; break;
    case 8:  x=45; y=50; bw=40; bh=28; sw=SHIP8_016_W*2; sh=SHIP8_016_H*2; break;
    case 9:  x=35; y=50; bw=40; bh=28; sw=SHIP8_013_W*2; sh=SHIP8_013_H*2; break;
    default: break;
    }
    if (cx) *cx = x;
    if (cy) *cy = y;
    if (cw) *cw = bw;
    if (ch) *ch = bh;
    if (w)  *w = sw;
    if (h)  *h = sh;
}

/* One sprite per pickup kind (P green, S cyan, B orange — the orb
 * strips' colours are the labels). */
static int drop_frames(int kind)
{
    if (kind == PICK_SHIELD) return ORB_CYAN_FRAMES;
    if (kind == PICK_BOMB)   return ORB_ORANGE_FRAMES;
    return ORB_GREEN_FRAMES;
}

static const unsigned char *drop_frame(int kind, int idx)
{
    if (kind == PICK_SHIELD)
        return idx == 0 ? orb_cyan_f00 : idx == 1 ? orb_cyan_f01 :
               idx == 2 ? orb_cyan_f02 : orb_cyan_f03;
    if (kind == PICK_BOMB)
        return idx == 0 ? orb_orange_f00 : idx == 1 ? orb_orange_f01 :
               idx == 2 ? orb_orange_f02 : orb_orange_f03;
    return idx == 0 ? orb_green_f00 : idx == 1 ? orb_green_f01 :
           idx == 2 ? orb_green_f02 : orb_green_f03;
}
#endif

/* --- choosable ships (card 11.8) ----------------------------------------- */
#define SHIP_COUNT 3
struct ship_def {
    const char *name;
    unsigned char speed_fp;     /* 4.4 fixed-point px/frame (48 = 3.0) */
    unsigned char hull;         /* starting and respawn HP             */
    unsigned char fire_delay;   /* frames between normal volleys       */
    unsigned char volley;       /* index into vol_dx / vol_vx          */
    unsigned char bolt_dmg;     /* normal bolt damage                  */
    unsigned char bomb_dmg;     /* bomb damage to foes                 */
    unsigned char charge_frames;/* B hold frames for heavy bolt        */
    unsigned char heavy_dmg;    /* heavy bolt damage                   */
    unsigned char spread_bar;   /* 1..5 stat bar for select screen     */
};

static const struct ship_def ships[SHIP_COUNT] = {
    /* Delta: balanced (hull retuned 4 -> 3 in card 11.6) */
    { "DELTA",   255, 3,  9, 0, 1, 3, 30, 2, 3 },
    /* Needle: fast, 2 hull, tight dense volley, weak bomb */
    { "NEEDLE",  255, 2,  7, 1, 1, 2, 24, 2, 2 },
    /* Bulwark: slow, 5 hull, wide spread, strong bomb, slower fire */
    { "BULWARK", 255, 5, 12, 2, 1, 5, 36, 3, 5 },
};
static const struct ship_def *sd = &ships[0];

/* Your volley per ship and power level: dx from the hull and vx per bolt,
 * -1 = no slot. */
static const signed char vol_dx[SHIP_COUNT][4][5] = {
    {   /* 0: Delta */
        {  2, 32, -1, -1, -1 },
        {  2, 32, 17, -1, -1 },
        {  2, 32, 10, 24, -1 },
        {  2, 32, 17, 10, 24 },
    },
    {   /* 1: Needle (narrow, centre-focused) */
        { 12, 22, -1, -1, -1 },
        { 12, 17, 22, -1, -1 },
        {  8, 17, 26, 17, -1 },
        {  8, 14, 20, 26, 17 },
    },
    {   /* 2: Bulwark (wide spread) */
        {  0, 34, -1, -1, -1 },
        {  0, 34, 17, -1, -1 },
        {  0, 34,  8, 26, -1 },
        {  0, 34, 17,  6, 28 },
    },
};
static const signed char vol_vx[SHIP_COUNT][4][5] = {
    {   /* 0: Delta */
        {  0,  0,  0,  0,  0 },
        {  0,  0,  0,  0,  0 },
        {  0,  0, -1,  1,  0 },
        {  0,  0,  0, -1,  1 },
    },
    {   /* 1: Needle */
        {  0,  0,  0,  0,  0 },
        {  0,  0,  0,  0,  0 },
        {  0,  0,  0,  0,  0 },
        { -1,  0,  0,  1,  0 },
    },
    {   /* 2: Bulwark */
        {  0,  0,  0,  0,  0 },
        { -1,  1,  0,  0,  0 },
        { -1,  1,  0,  0,  0 },
        { -2,  2,  0, -1,  1 },
    },
};

/* the audio: one tone at a time, with a pitch sweep (SPEC.md §6) */
#define AUDIO_FREQ (*(volatile unsigned int *)(ARCADE1_MMIO_BASE + 0x300u))
#define AUDIO_CTRL (*(volatile unsigned int *)(ARCADE1_MMIO_BASE + 0x304u))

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

/* Collision boxes are deliberately separate from the drawn art.  Under
 * A2 the player's 48x60 sprite gets a 12x12 hit box at the centre of the
 * 24x24 player cell; the old build keeps its legacy boxes. */
static void player_box(int *x, int *y, int *w, int *h)
{
#if A2_SPRITES
    *x = px + 6;
    *y = py + 6;
    *w = 12;
    *h = 12;
#else
    *x = px + player_frames[0].cx;
    *y = py + player_frames[0].cy;
    *w = player_frames[0].cw;
    *h = player_frames[0].ch;
#endif
}

static void shot_box(const struct shot *s, int *x, int *y, int *w, int *h)
{
#if A2_SPRITES
    if (s->team == 0) {
        if (s->dmg > 1) {
            *w = 6; *h = 16;
        } else {
            *w = 4; *h = 12;
        }
    } else {
        *w = 4; *h = 10;
    }
    *x = s->x - *w / 2;
    *y = s->y - *h / 2;
#else
    if (s->team == 0) {
        *x = s->x + bolt_frames[0].cx;
        *y = s->y + bolt_frames[0].cy;
        *w = bolt_frames[0].cw;
        *h = bolt_frames[0].ch;
    } else {
        *x = s->x + needle_frames[0].cx;
        *y = s->y + needle_frames[0].cy;
        *w = needle_frames[0].cw;
        *h = needle_frames[0].ch;
    }
#endif
}

static void drop_box(const struct drop *d, int *x, int *y, int *w, int *h)
{
#if A2_SPRITES
    *x = d->x;
    *y = d->y;
    *w = 24;
    *h = 24;
#else
    *x = d->x + 20;
    *y = d->y + 20;
    *w = 24;
    *h = 24;
#endif
}

/* 32-bit avalanche hash: ground-object slots derive from this, never from
 * a table that could drift between builds. */
static unsigned hash(unsigned x)
{
    x *= 2654435761u;
    x ^= x >> 13;
    x *= 2654435761u;
    return x;
}

/* --- sections (card 11.3) ------------------------------------------------ */
/* Four sections, one per five waves: biome = ((wave-1)/5) & 3.
 *  0 SKY           1 FARMLAND     2 FOREST       3 STRATOSPHERE
 * Each section has a 30x68 map of 32-bit RGBA 32x32 tiles
 * (bg_tiles_assets.h), drawn as a vertically wrapping software tilemap.
 * `band_h` stays: ground fire, flak bursts and ground-gated shots still
 * use the section's horizon band height. */
static const unsigned char band_tab[4]  = { 32, 24, 32, 48 };

/* Load a section's look. The background tile tables are selected directly
 * from `biome` in draw_ground(), so only the ground band changes here. */
static void apply_biome(int b)
{
    band_h = band_tab[b];
}

static void init_world(void)
{
    int i;

    /* v0.5 compositor mode: bit0 compositor, bit1 v0.5. Required for
     * SPRITE8 (0xA) commands; legacy mode silently drops them. */
    GFX_REG_VIDEO_MODE = 0x3u;

#if !A2_SPRITES
    /* the sixteen spritegen palettes land in banks 0..15 — every bank is
     * full after card 11.3 (assets.h declares them; asset_sprite4 selects
     * the bank per draw, this loads them) */
    gfx_pal_upload(0 * 256, player_palette, 16);
    gfx_pal_upload(1 * 256, foe_a_palette, 16);
    gfx_pal_upload(2 * 256, foe_b_palette, 16);
    gfx_pal_upload(3 * 256, bank_3_palette, 16);
    gfx_pal_upload(4 * 256, bank_4_palette, 16);
    gfx_pal_upload(5 * 256, boom_s_palette, 16);
    gfx_pal_upload(6 * 256, boom_b_palette, 16);
    gfx_pal_upload(7 * 256, sentry_palette, 16);
    gfx_pal_upload(8 * 256, dart_palette, 16);
    gfx_pal_upload(9 * 256, tank_palette, 16);
    gfx_pal_upload(10 * 256, ace_palette, 16);
    gfx_pal_upload(11 * 256, bank_11_palette, 16);
    gfx_pal_upload(12 * 256, bank_12_palette, 16);
    /* effect palettes: banks freed by replacing 4-bpp bolts/needles/booms */
    gfx_pal_upload(0 * 256, needle_cyan_pal_main, 256);   /* bank 0: was player */
    gfx_pal_upload(3 * 256, bolt_cyan_pal_main, 256);     /* bank 3: was bolt/needle 4-bpp */
    gfx_pal_upload(5 * 256, boom_combined_pal_main, 256);   /* bank 5: boom_s+boom_b (shared) */
    /* bank 6: legacy boom_b palette; RGBA tile backgrounds need no bank */
    gfx_pal_upload(15 * 256, orb_pickup_pal_main, 256);   /* bank 15: pickup orbs (shared) */
#else
    (void)0;
#endif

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
    c_hp     = arcade1_rgb(0x4C, 0xE0, 0x5A);
    c_go[0]  = arcade1_rgb(0x2A, 0x2D, 0x35);   /* dark base / barrel */
    c_go[1]  = arcade1_rgb(0x8A, 0x93, 0xA3);   /* steel turret       */
    c_go[2]  = arcade1_rgb(0xB0, 0x92, 0x6E);   /* building wall      */
    c_go[3]  = arcade1_rgb(0xC0, 0x5A, 0x48);   /* building roof      */
    c_go[4]  = arcade1_rgb(0x3A, 0x33, 0x2D);   /* rubble             */
    c_go[5]  = arcade1_rgb(0x20, 0x28, 0x38);   /* windows            */
    c_go[6]  = arcade1_rgb(0x9A, 0x9E, 0xA6);   /* concrete: runway / bridge spans */
c_go[7]  = arcade1_rgb(0x18, 0x1C, 0x24);   /* shadow / grounding pad */

    /* the shield ring: brighter than the lives cyan, one step the HUD
     * never uses, so it reads as a bubble, not as a number */
    c_shield = arcade1_rgb(0x8C, 0xF0, 0xFF);
    /* update() calls apply_biome() before the first draw */
    for (i = 0; i < FOE_MAX; i++)
        foes[i].hp = 0;
    for (i = 0; i < SH_MAX; i++)
        shs[i].age = -1;
    for (i = 0; i < BOOM_MAX; i++)
        booms[i].age = -1;
    for (i = 0; i < PICK_MAX; i++)
        drops[i].age = -1;
    /* boot straight into the attract, so frame 0 is a flying title rather
     * than an uninitialised world (card 11.4) */
    attract_reset();
#ifdef FLYOVER_W0_STAGE
    /* The W0 debug build is a debug start option: boot straight into the
     * stage flight instead of the attract/select screens. */
    if (w0_stage_active) {
        state = 1;
        paused = 0;
    }
#endif
}

static void pools_clear(void)
{
    int i, p;
    for (i = 0; i < FOE_MAX; i++)
        foes[i].hp = 0;
    for (i = 0; i < SH_MAX; i++)
        shs[i].age = -1;
    for (i = 0; i < BOOM_MAX; i++)
        booms[i].age = -1;
    for (i = 0; i < PICK_MAX; i++)
        drops[i].age = -1;
    for (i = 0; i < GOBJ_MAX; i++)
        gobjs[i].st = 0;
    /* A restart must not inherit the last run's ground structures: they
     * keep scrolling into the new game, because nothing else clears them
     * (found in card 11.4, where the attract resets itself on every loop).
     * Measured with an airstrip on screen at the quit: without this the
     * ghost stayed gst_alive=1 through the attract, the select and 280
     * frames of the NEXT game. Parts are cleared with the parent — the
     * old "the parent's st hides them all" is true for drawing and
     * collision, but gst_parts_alive counts parts on their own, so a
     * cleared parent with live parts reports 4 structures' worth of
     * nothing (and, frozen out of gstructs_update, they never scroll
     * away either). */
    for (i = 0; i < GST_MAX; i++) {
        gstructs[i].st = 0;
        for (p = 0; p < GPART_MAX; p++)
            gstructs[i].parts[p].st = 0;
    }
    enemies = 0;
}

/* --- world update -------------------------------------------------------- */

/* The clouds hang between you and the fields, so they travel the way the
 * world does — upward — and one px per frame faster than the ground scrolls
 * (3 against its 2 in flight, 2 against its 1 on the title): the parallax of
 * a NEAR layer, which is what keeps them from sliding down the fields toward
 * you. Falling downward was the exact motion of an incoming needle, in the
 * brightest colour on screen. */

static void fire_needle(struct foe *f)
{
    int s;
    int ew, eh;
    for (s = 0; s < SH_MAX; s++)
        if (shs[s].age < 0)
            break;
    if (s == SH_MAX)
        return;
#if A2_SPRITES
    foe_box(f->kind, 0, 0, 0, 0, &ew, &eh);
    shs[s].x = f->x;
    shs[s].y = f->y + eh / 2 - 2;
    shs[s].vx = (px + PLAYER_W / 2 > f->x) ? 1 : -1;  /* lean at you */
#else
    (void)ew; (void)eh;
    shs[s].x = f->x + 16;
    shs[s].y = f->y + 30;
    shs[s].vx = (px + PLAYER_W / 2 > f->x + 17) ? 1 : -1;  /* lean at you */
#endif
    shs[s].vy = NEEDLE_VY;
    shs[s].team = 1;
    shs[s].dmg = 1;
    shs[s].spr = SHOT_NEEDLE;
    shs[s].age = 0;
}

/* The sentry leads its shot: vx = the drift that closes the horizontal
 * gap by the time the needle has fallen `dy` at NEEDLE_VY, clamped to
 * ±NEEDLE_VY so a close-range snap never becomes a sideways bullet. */
static void fire_aimed(struct foe *f)
{
    int s, dx, dy, v;
    int mx, my;
    for (s = 0; s < SH_MAX; s++)
        if (shs[s].age < 0)
            break;
    if (s == SH_MAX)
        return;
#if A2_SPRITES
    {
        int ew, eh;
        foe_box(f->kind, 0, 0, 0, 0, &ew, &eh);
        mx = f->x;
        my = f->y + eh / 2 - 2;
    }
#else
    mx = f->x + 17;
    my = f->y + 30;
#endif
    dx = (px + PLAYER_W / 2) - mx;
    dy = (py + PLAYER_H / 2) - my;
    if (dy < 24)
        dy = 24;                     /* muzzle-to-player, never ~0 */
    v = (NEEDLE_VY * dx) / dy;
    if (v > NEEDLE_VY)
        v = NEEDLE_VY;
    if (v < -NEEDLE_VY)
        v = -NEEDLE_VY;
#if A2_SPRITES
    shs[s].x = mx;
    shs[s].y = my;
#else
    shs[s].x = f->x + 16;
    shs[s].y = f->y + 30;
#endif
    shs[s].vx = v;
    shs[s].vy = NEEDLE_VY;
    shs[s].team = 1;
    shs[s].dmg = 1;
    shs[s].spr = SHOT_NEEDLE;
    shs[s].age = 0;
}

/* The tank's spray: three needles, one straight and two fanning 1 px per
 * frame — a wall to fly through or around, not a sniper. */
static void fire_spray(struct foe *f)
{
    int d;
    int mx, my;
#if A2_SPRITES
    {
        int ew, eh;
        foe_box(f->kind, 0, 0, 0, 0, &ew, &eh);
        mx = f->x;
        my = f->y + eh / 2 - 4;
    }
#else
    mx = f->x + 16;
    my = f->y + 40;
#endif
    for (d = -1; d <= 1; d++) {
        int s;
        for (s = 0; s < SH_MAX; s++)
            if (shs[s].age < 0)
                break;
        if (s == SH_MAX)
            return;
        shs[s].x = mx;
        shs[s].y = my;
        shs[s].vx = d;
        shs[s].vy = NEEDLE_VY;
        shs[s].team = 1;
        shs[s].dmg = 1;
        shs[s].spr = SHOT_NEEDLE;
        shs[s].age = 0;
    }
}

/* The ace's twin bolts: straight and fast (ACE_BOLT_VY) from both
 * wingtips — your own volley, mirrored back at you. */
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
#if A2_SPRITES
        shs[s].x = f->x + (side ? 10 : -10);
        shs[s].y = f->y + 10;
#else
        shs[s].x = f->x + (side ? ACE_W - 6 : 2);
        shs[s].y = f->y + 20;
#endif
        shs[s].vx = 0;
        shs[s].vy = ACE_BOLT_VY;
        shs[s].team = 1;
        shs[s].dmg = 1;
        shs[s].spr = SHOT_NEEDLE;
        shs[s].age = 0;
    }
}

/* The boss's fan: five needles from the hull's underside, vx -2..2 — a
 * wall with gaps to fly between, telegraphed by the same tell bar every
 * gun foe shows (foes_update only decrements `fire` while a shot is
 * coming, so the bar's last-0.4 s range means "firing next" here too). */
static void fire_arc(struct foe *f)
{
    int d;
    for (d = -2; d <= 2; d++) {
        int s;
        for (s = 0; s < SH_MAX; s++)
            if (shs[s].age < 0)
                break;
        if (s == SH_MAX)
            return;
#if A2_SPRITES
        shs[s].x = f->x + d * 12;
        shs[s].y = f->y + 80;
#else
        shs[s].x = f->x + foe_ref(f->kind)->w / 2 - 1 + d * 6;
        shs[s].y = f->y + foe_ref(f->kind)->h - 6;
#endif
        shs[s].vx = d;
        shs[s].vy = NEEDLE_VY;
        shs[s].team = 1;
        shs[s].dmg = 1;
        shs[s].spr = SHOT_NEEDLE;
        shs[s].age = 0;
    }
}

/* A turret's shot: 2-round aimed burst when low. */
static void fire_ground(const struct gobj *g)
{
    int b, dx, dy, v;
#if A2_SPRITES
    int mx = g->x + go_w[g->kind] / 2;
    int my = g->y + 26;
#else
    int mx = g->x + go_w[g->kind] / 2 - 1;
    int my = g->y + go_h[g->kind] - 2;
#endif
    dx = (px + PLAYER_W / 2) - mx;
    dy = (py + PLAYER_H / 2) - my;
    if (dy < 24)
        dy = 24;
    v = (NEEDLE_VY * dx) / dy;
    if (v > NEEDLE_VY)
        v = NEEDLE_VY;
    if (v < -NEEDLE_VY)
        v = -NEEDLE_VY;
    for (b = 0; b < 2; b++) {
        int s;
        for (s = 0; s < SH_MAX; s++)
            if (shs[s].age < 0)
                break;
        if (s == SH_MAX)
            return;
        shs[s].x = mx;
        shs[s].y = my - b * 10;
        shs[s].vx = v;
        shs[s].vy = NEEDLE_VY;
        shs[s].team = 1;
        shs[s].dmg = 1;
        shs[s].spr = SHOT_NEEDLE;
        shs[s].age = 0;
    }
}

/* Sniper column: fast 3-needle vertical line (vy = 6) after a long tell. */
static void fire_sniper(struct foe *f)
{
    int b;
    int mx, my;
#if A2_SPRITES
    {
        int ew, eh;
        foe_box(f->kind, 0, 0, 0, 0, &ew, &eh);
        mx = f->x;
        my = f->y + eh / 2 - 2;
    }
#else
    mx = f->x + foe_ref(f->kind)->w / 2 - 1;
    my = f->y + foe_ref(f->kind)->h;
#endif
    for (b = 0; b < 3; b++) {
        int s;
        for (s = 0; s < SH_MAX; s++)
            if (shs[s].age < 0)
                break;
        if (s == SH_MAX)
            return;
        shs[s].x = mx;
        shs[s].y = my - b * 10;
        shs[s].vx = 0;
        shs[s].vy = 6;
        shs[s].team = 1;
        shs[s].dmg = 1;
        shs[s].spr = SHOT_NEEDLE;
        shs[s].age = 0;
    }
}

/* Slow-drifting lane mine (vy = 1) dropped by ambush/weave foes. */
static void fire_mine(struct foe *f)
{
    int s;
    for (s = 0; s < SH_MAX; s++)
        if (shs[s].age < 0)
            break;
    if (s == SH_MAX)
        return;
#if A2_SPRITES
    shs[s].x = f->x;
    shs[s].y = f->y;
#else
    shs[s].x = f->x + foe_ref(f->kind)->w / 2 - 1;
    shs[s].y = f->y + foe_ref(f->kind)->h / 2;
#endif
    shs[s].vx = 0;
    shs[s].vy = 1;
    shs[s].team = 1;
    shs[s].dmg = 1;
    shs[s].spr = SHOT_NEEDLE;
    shs[s].age = 0;
}

/* One ground slot every GOBJ_SPACING px of scroll: whether it holds an
 * object, which kind and where across is one hash of the slot index — the
 * same ground, every game. Objects enter above the top edge and scroll
 * down at SCROLL_V, locked to the terrain. */
static void spawn_gobj(void)
{
    unsigned h = hash((unsigned)(scroll / GOBJ_SPACING) * 977u + 5u);
    int s, k;
    if ((int)(h % 100u) >= go_chance[biome])
        return;
    for (s = 0; s < GOBJ_MAX; s++)
        if (gobjs[s].st == 0)
            break;
    if (s == GOBJ_MAX)
        return;
    k = go_pick[biome][(h >> 8) & 3u];
    gobjs[s].kind = k;
    gobjs[s].st = 1;
    gobjs[s].hp = go_hp[k];
    gobjs[s].x = 32 + (int)((h >> 16) % (unsigned)(SCREEN_W - 64 - go_w[k]));
    gobjs[s].y = -go_h[k];
    gobjs[s].fire = 70 + (int)((h >> 4) % 60u);
    n_gobj++;
}

static void gobjs_update(int step)
{
    int i;
    for (i = 0; i < GOBJ_MAX; i++) {
        struct gobj *g = &gobjs[i];
        if (g->st == 0)
            continue;
        g->y += step;
        if (g->y > SCREEN_H) {
            g->st = 0;
            continue;
        }
        if (g->st == 1 && g->kind == GO_TURRET && altitude &&
            g->y > HUD_H + 4 && --g->fire <= 0) {
            g->fire = 110 + g->x % 40;
            fire_ground(g);
        }
    }
}

static void spawn_boom(int x, int y, int big);

/* --- chain scoring (card 11.9) ------------------------------------------- */
static const unsigned char chain_min[8] = { 0, 2, 5, 9, 14, 20, 27, 35 };

static int chain_mult(int c)
{
    int i;
    for (i = 7; i > 0; i--)
        if (c >= chain_min[i])
            return i + 1;
    return 1;
}

/* One door for score: every point awarded in the game passes through here
 * (multiplied by `mult`, extending `chain` on kills). `raw_score` tracks
 * unmultiplied points for the free-bomb threshold. */
static void score_add(int pts, int chain_add)
{
    raw_score += pts;
    score += pts * mult;
    if (chain_add > 0) {
        if (in_clear) {
            if (chain_add > clear_chain_left)
                chain_add = clear_chain_left;
            clear_chain_left -= chain_add;
        }
        if (chain_add > 0) {
            chain += chain_add;
            chain_t = CHAIN_T;
            mult = chain_mult(chain);
            if (chain > best_chain) {
                best_chain = chain;
                chain_flash = 16;
            }
        }
    }
}

/* One hit on a ground object: hp, and at 0 it becomes rubble — score,
 * a blast, and the wreck scrolls away with the ground. Ground kills
 * count +2 toward the chain so low flight is worth the risk. */
static void damage_gobj(struct gobj *g, int dmg)
{
    g->hp -= dmg;
    if (g->hp > 0)
        return;
    g->hp = 0;
    g->st = 2;
    gkills++;
    score_add(go_pts[g->kind], 2);
#if A2_SPRITES
    spawn_boom(g->x + go_w[g->kind] / 2, g->y + go_h[g->kind] / 2,
               g->kind == GO_BUILDING ? BOOM_LARGE : BOOM_MED);
#else
    spawn_boom(g->x + go_w[g->kind] / 2 - (g->kind == GO_BUILDING ? 32 : 16),
               g->y + go_h[g->kind] / 2 - (g->kind == GO_BUILDING ? 32 : 16),
               g->kind == GO_BUILDING);
#endif
    sfx(700, 160, 14);
}

/* One foe enters the field: hp, first-shot delay, hover line and the
 * movement table from the header's fleet list. The n_* counters are the
 * observable mix (--vars evidence that composition follows the wave). */
static void spawn_foe(int s, int k, int x, int y, int unit_idx)
{
    struct foe *f = &foes[s];
    f->x = x;
    f->y = y;
    f->kind = k;
    f->hp = foe_hp[k];
    f->t = 0;
    f->ay = 0;                                    /* fall remainder */
    f->path = PATH_NONE;
    f->unit_idx = unit_idx;
    f->fire = 28 + unit_idx * 10;                 /* deterministic first shot */
    f->hold = HUD_H + 14 + (unit_idx & 3) * 16;   /* sentry hover line   */
    switch (k) {
    case FOE_BOSS:                       /* overrides the defaults above */
        f->hp = 20 + 4 * wave;           /* the wave it guards sets the
                                          * fight's length (wave 10: 60) */
        f->hold = HUD_H + 40;            /* a fixed hover line           */
        f->vx = 1;
        f->vy = 2;                       /* enters at a sentry's dive    */
        f->fire = 60;                    /* first fan: one second in     */
        boss_max = f->hp;
        break;
    case FOE_WEAVER:
        f->vx = 1;
        f->vy = 1 + wscale();
        break;
    case FOE_SENTRY:
        f->vx = (unit_idx & 1) ? 1 : -1;      /* drifts down, then sways */
        f->vy = 1;
        break;
    case FOE_DART:
        f->vx = (unit_idx & 1) ? 1 : -1;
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
    case FOE_SHARK:                        /* fast straight dive, no gun */
        f->vx = (unit_idx & 1) ? 1 : -1;
        f->vy = 3 + wscale();
        break;
    case FOE_SLIME:                        /* slow, sways, no gun */
        f->vx = (unit_idx & 1) ? 1 : -1;
        f->vy = 1;
        break;
    case FOE_JACK:                         /* zigzags horizontally, no gun */
        f->vx = (unit_idx & 1) ? 1 : -1;
        f->vy = 2 + wscale();
        break;
    default:                               /* diver: pure gravity */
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
    case FOE_SHARK:  n_shark++;  break;
    case FOE_SLIME:  n_slime++;  break;
    case FOE_JACK:   n_jack++;   break;
    case FOE_BOSS:   n_boss++;   break;       /* not a fleet kind */
    default:         n_diver++;  break;
    }
    enemies++;
}

/* --- level script set pieces and event runner (card 11.6) ---------------- */
/* Filler director toggle per biome (off by default on the authored route). */
static const unsigned char filler_on[4] = { 0, 0, 0, 0 };

/* Spawn a script foe at an authored (x, y) with optional path. Never draws
 * from arcade1_rand() for position or direction; drops tail units on cap. */
static void spawn_foe_at(int k, int x, int y, int path, int vx_override, int unit_idx)
{
    int s;
    if (k != FOE_BOSS && enemies >= 12) {
        ev_dropped++;
        return;
    }
    for (s = 0; s < FOE_MAX; s++)
        if (foes[s].hp <= 0)
            break;
    if (s == FOE_MAX) {
        ev_dropped++;
        return;
    }
    spawn_foe(s, k, x, y, unit_idx);
    foes[s].path = path;
    if (vx_override != 99)
        foes[s].vx = vx_override;
    if (k == FOE_SENTRY)
        foes[s].hold = HUD_H + 28 + (x & 1) * 18;
}

static void spawn_gobj_at(int k, int x)
{
    int s;
    for (s = 0; s < GOBJ_MAX; s++)
        if (gobjs[s].st == 0)
            break;
    if (s == GOBJ_MAX)
        return;
    if (x < 16)
        x = 16;
    if (x > SCREEN_W - 32 - go_w[k])
        x = SCREEN_W - 32 - go_w[k];
    gobjs[s].kind = k;
    gobjs[s].st = 1;
    gobjs[s].hp = go_hp[k];
    gobjs[s].x = x;
    gobjs[s].y = -go_h[k];
    gobjs[s].fire = 70 + (x % 50);
    n_gobj++;
}

/* --- multi-part ground structures ------------------------------------- */
static void gstruct_init(struct gstruct *gs, int kind, int x, int y)
{
    int i, p, fx;
    gs->x = x;
    gs->y = y;
    gs->kind = kind;
    gs->st = 1;
    gs->vx = 0;
    gs->sub = 0;
    gs->nparts = 0;
    for (i = 0; i < GPART_MAX; i++)
        gs->parts[i].st = 0;

    switch (kind) {
    case GST_AIRSTRIP: {
        gs->parts[0].x = x + 0;    gs->parts[0].y = y + 4;
        gs->parts[0].w = 160;      gs->parts[0].h = 8;
        gs->parts[0].role = GP_RUNWAY; gs->parts[0].hp = 0; gs->parts[0].st = 1;
        gs->nparts = 1;
        for (fx = 0; fx < 3; fx++) {
            p = 1 + fx;
            gs->parts[p].x = x + 24 + fx * 52;
            gs->parts[p].y = y - 24;
            gs->parts[p].w = 24;   gs->parts[p].h = 14;
            gs->parts[p].role = GP_PARKED; gs->parts[p].hp = 2; gs->parts[p].st = 1;
            gs->nparts++;
        }
        gs->sub = 150;
        break;
    }
    case GST_BRIDGE: {
        gs->parts[0].x = x + 0;   gs->parts[0].y = y + 8;
        gs->parts[0].w = 60;      gs->parts[0].h = 6;
        gs->parts[0].role = GP_RUNWAY; gs->parts[0].hp = 0; gs->parts[0].st = 1;
        gs->parts[1].x = x + 80;  gs->parts[1].y = y + 8;
        gs->parts[1].w = 60;      gs->parts[1].h = 6;
        gs->parts[1].role = GP_RUNWAY; gs->parts[1].hp = 0; gs->parts[1].st = 1;
        gs->parts[2].x = x + 10;  gs->parts[2].y = y - 12;
        gs->parts[2].w = 22;      gs->parts[2].h = 22;
        gs->parts[2].role = GP_FLANK; gs->parts[2].hp = 3; gs->parts[2].st = 1;
        gs->parts[3].x = x + 108; gs->parts[3].y = y - 12;
        gs->parts[3].w = 22;      gs->parts[3].h = 22;
        gs->parts[3].role = GP_FLANK; gs->parts[3].hp = 3; gs->parts[3].st = 1;
        gs->parts[4].x = x + 55;  gs->parts[4].y = y - 20;
        gs->parts[4].w = 30;      gs->parts[4].h = 30;
        gs->parts[4].role = GP_CORE; gs->parts[4].hp = 6; gs->parts[4].st = 1;
        gs->nparts = 5;
        gs->sub = 0;
        break;
    }
    case GST_RADAR_BNK: {
        gs->parts[0].x = x + 40;  gs->parts[0].y = y - 18;
        gs->parts[0].w = 24;      gs->parts[0].h = 24;
        gs->parts[0].role = GP_RADAR; gs->parts[0].hp = 4; gs->parts[0].st = 1;
        gs->parts[1].x = x + 90;  gs->parts[1].y = y - 12;
        gs->parts[1].w = 30;      gs->parts[1].h = 20;
        gs->parts[1].role = GP_BUNKER; gs->parts[1].hp = 4; gs->parts[1].st = 1;
        gs->parts[2].x = x + 10;  gs->parts[2].y = y - 8;
        gs->parts[2].w = 22;      gs->parts[2].h = 22;
        gs->parts[2].role = GP_FLANK; gs->parts[2].hp = 3; gs->parts[2].st = 1;
        gs->parts[3].x = x + 140; gs->parts[3].y = y - 8;
        gs->parts[3].w = 22;      gs->parts[3].h = 22;
        gs->parts[3].role = GP_FLANK; gs->parts[3].hp = 3; gs->parts[3].st = 1;
        gs->nparts = 4;
        gs->sub = 0;
        break;
    }
    case GST_CONVOY: {
        gs->vx = 1;
        gs->parts[0].x = x + 0;   gs->parts[0].y = y - 12;
        gs->parts[0].w = 28;      gs->parts[0].h = 16;
        gs->parts[0].role = GP_CAR; gs->parts[0].hp = 4; gs->parts[0].st = 1;
        gs->parts[1].x = x + 36;  gs->parts[1].y = y - 12;
        gs->parts[1].w = 28;      gs->parts[1].h = 16;
        gs->parts[1].role = GP_CAR; gs->parts[1].hp = 4; gs->parts[1].st = 1;
        gs->parts[2].x = x + 72;  gs->parts[2].y = y - 12;
        gs->parts[2].w = 28;      gs->parts[2].h = 16;
        gs->parts[2].role = GP_CAR; gs->parts[2].hp = 4; gs->parts[2].st = 1;
        gs->nparts = 3;
        gs->sub = 0;
        break;
    }
    default: break;
    }
}

static void spawn_struct(int kind, int x, int y)
{
    int i;
    for (i = 0; i < GST_MAX; i++)
        if (gstructs[i].st != 1)
            break;
    if (i == GST_MAX)
        return;
    gstruct_init(&gstructs[i], kind, x, y);
    gst_spawned++;
    switch (kind) {
    case GST_AIRSTRIP:   gst_spawned_airstrip++;   break;
    case GST_BRIDGE:     gst_spawned_bridge++;     break;
    case GST_RADAR_BNK:  gst_spawned_radar++;      break;
    case GST_CONVOY:     gst_spawned_convoy++;      break;
    }
}

static void gstruct_takeoff(struct gstruct *gs, int pi)
{
    int p, s;
    if (pi >= 0) {
        if (gs->parts[pi].role != GP_PARKED || gs->parts[pi].st != 1)
            return;
        p = pi;
    } else {
        for (p = 0; p < gs->nparts; p++)
            if (gs->parts[p].role == GP_PARKED && gs->parts[p].st == 1)
                break;
        if (p == gs->nparts)
            return;
    }
    for (s = 0; s < FOE_MAX; s++)
        if (foes[s].hp <= 0)
            break;
    if (s == FOE_MAX)
        return;
    spawn_foe(s, FOE_DIVER, gs->parts[p].x, gs->parts[p].y, 0);
    gs->parts[p].st = 0;
    gst_takeoffs++;
    sfx(900, 220, 12);
}

static void damage_gpart(struct gstruct *gs, int pi, int dmg)
{
    struct gpart *pt = &gs->parts[pi];
    pt->hp -= dmg;
    if (pt->hp > 0)
        return;
    pt->hp = 0;
    pt->st = 0;

    if (gs->kind == GST_BRIDGE && pt->role == GP_CORE) {
        int q;
        gs->st = 2;
        score_add(2000, 3);
        for (q = 0; q < gs->nparts; q++) {
            struct gpart *qt = &gs->parts[q];
            if (qt->st == 1) {
                qt->st = 0;
#if A2_SPRITES
                spawn_boom(qt->x + qt->w / 2, qt->y + qt->h / 2, BOOM_LARGE);
#else
                spawn_boom(qt->x + qt->w / 2 - 16, qt->y + qt->h / 2 - 16, 1);
#endif
            }
        }
#if A2_SPRITES
        spawn_boom(pt->x + pt->w / 2, pt->y + pt->h / 2, BOOM_LARGE);
#else
        spawn_boom(pt->x + pt->w / 2 - 16, pt->y + pt->h / 2 - 16, 1);
#endif
        sfx(1400, 120, 30);
        return;
    }

    score_add(100, 1);
#if A2_SPRITES
    spawn_boom(pt->x + pt->w / 2, pt->y + pt->h / 2,
               (pt->role == GP_CORE || pt->role == GP_PARKED) ?
               BOOM_LARGE : BOOM_MED);
#else
    spawn_boom(pt->x + pt->w / 2 - 16, pt->y + pt->h / 2 - 16,
               pt->role == GP_CORE || pt->role == GP_PARKED);
#endif
    sfx(700, 160, 14);

    if (gs->kind == GST_AIRSTRIP && pt->role == GP_PARKED)
        score_add(200, 0);
    else if (gs->kind == GST_RADAR_BNK && pt->role == GP_RADAR)
        score_add(300, 0);
    else if (gs->kind == GST_CONVOY && pt->role == GP_CAR)
        score_add(100, 0);
}

static void gstructs_update(int step)
{
    int i, p;
    for (i = 0; i < GST_MAX; i++) {
        struct gstruct *gs = &gstructs[i];
        if (gs->st != 1)
            continue;
        if (gs->kind == GST_CONVOY) {
            gs->x += gs->vx;
            if (gs->x < 16) { gs->x = 16; gs->vx = 1; }
            if (gs->x > SCREEN_W - 200) { gs->x = SCREEN_W - 200; gs->vx = -1; }
            for (p = 0; p < gs->nparts; p++) {
                gs->parts[p].x = gs->x + p * 36;
                gs->parts[p].y = gs->y - 12;
            }
        } else {
            gs->y += step;
            for (p = 0; p < gs->nparts; p++)
                gs->parts[p].y += step;
        }
        switch (gs->kind) {
        case GST_AIRSTRIP:
            if (gs->sub > 0) {
                if (--gs->sub <= 0) {
                    gstruct_takeoff(gs, -1);
                    gs->sub = 120;
                }
            }
            for (p = 0; p < gs->nparts; p++) {
                struct gpart *pt = &gs->parts[p];
                if (pt->role == GP_PARKED && pt->st == 1 && pt->y > HUD_H + 80)
                    gstruct_takeoff(gs, p);
            }
            break;
        case GST_BRIDGE:
        case GST_RADAR_BNK:
        case GST_CONVOY:
            break;
        }
        if (gs->y > SCREEN_H + 60)
            gs->st = 2;
    }
}

static void gstructs_draw(void)
{
    int i, p;
    for (i = 0; i < GST_MAX; i++) {
        struct gstruct *gs = &gstructs[i];
        if (gs->st != 1)
            continue;
        for (p = 0; p < gs->nparts; p++) {
            struct gpart *pt = &gs->parts[p];
            if (pt->st != 1)
                continue;
            /* grounding: dark shadow pad under each structure part */
            if (pt->role != GP_RUNWAY)
                arcade1_rect(pt->x - 2, pt->y + pt->h, pt->w + 4, 3, c_go[7]);
            switch (pt->role) {
            case GP_RUNWAY: {
                int dx;
                /* apron: darker concrete pad under the runway */
                arcade1_rect(pt->x - 4, pt->y + pt->h, pt->w + 8, 4, c_go[7]);
                arcade1_rect(pt->x, pt->y, pt->w, pt->h, c_go[6]);         /* concrete fill */
                arcade1_rect(pt->x, pt->y, pt->w, 1, c_go[0]);              /* top edge */
                arcade1_rect(pt->x, pt->y + pt->h - 1, pt->w, 1, c_go[0]);  /* bottom edge */
                for (dx = pt->x + 4; dx + 6 <= pt->x + pt->w - 4; dx += 10) /* dashed centre */
                    arcade1_rect(dx, pt->y + pt->h / 2 - 1, 6, 2, c_go[0]);
                break;
            }
#if A2_SPRITES
            case GP_PARKED:
                a2_draw_center_shadow(SPR_ID_E_SCOUT_SHADOW,
                                      pt->x + pt->w / 2,
                                      pt->y + pt->h / 2, 0);
                a2_draw_center(SPR_ID_E_SCOUT, pt->x + pt->w / 2,
                               pt->y + pt->h / 2, 0);
                break;
            case GP_FLANK:
                a2_draw_turret(pt->x + pt->w / 2, pt->y + pt->h / 2,
                               px + PLAYER_W / 2, py + PLAYER_H / 2);
                break;
            case GP_CORE:
                a2_draw_center(SPR_ID_B_CORE_CORE_D0 + ((frame_no / 8) & 1),
                               pt->x + pt->w / 2, pt->y + pt->h / 2, 0);
                break;
            case GP_RADAR:
                a2_draw_center(a2_frame_id(SPR_ID_G_RADAR_A0, 4, 16,
                                           frame_no),
                               pt->x + pt->w / 2, pt->y + pt->h / 2, 0);
                break;
            case GP_BUNKER:
                a2_draw_center(SPR_ID_G_TURRET_BASE,
                               pt->x + pt->w / 2, pt->y + pt->h / 2, 0);
                break;
            case GP_CAR:
                a2_draw_center(SPR_ID_G_TANK_A4,
                               pt->x + pt->w / 2, pt->y + pt->h / 2, 0);
                break;
#else
            case GP_PARKED:
                asset_sprite4(&parked_frames[0], pt->x, pt->y, 0);
                break;
            case GP_FLANK:
                asset_sprite4(&flank_frames[0], pt->x, pt->y, 0);
                break;
            case GP_CORE:
                asset_sprite4(&core_frames[0], pt->x, pt->y, 0);
                break;
            case GP_RADAR:
                asset_sprite4(&radar_dish_frames[0], pt->x, pt->y, 0);
                break;
            case GP_BUNKER:
                asset_sprite4(&bunker_frames[0], pt->x, pt->y, 0);
                break;
            case GP_CAR:
                asset_sprite4(&convoy_frames[0], pt->x, pt->y, 0);
                break;
#endif
            }
        }
    }
}

static void collide_structs(void)
{
    int i, p, j;
    for (i = 0; i < SH_MAX; i++) {
        struct shot *s = &shs[i];
        int sx, sy, sw, sh;
        if (s->age < 0 || s->team != 0)
            continue;
        shot_box(s, &sx, &sy, &sw, &sh);
        for (j = 0; j < GST_MAX; j++) {
            struct gstruct *gs = &gstructs[j];
            if (gs->st != 1)
                continue;
            for (p = 0; p < gs->nparts; p++) {
                struct gpart *pt = &gs->parts[p];
                if (pt->st != 1 || pt->hp <= 0)
                    continue;
                if (!overlap(sx, sy, sw, sh,
                             pt->x, pt->y, pt->w, pt->h))
                    continue;
                s->age = -1;
                damage_gpart(gs, p, s->dmg);
                hits_landed++;              /* accuracy: a bolt connected */
                break;
            }
        }
    }
}

/* --- flak zones -----------------------------------------------------------
 * Scripted AA flak: in an x-window, bursts fire needles upward at the
 * player's column. Burst rate is burst_ms frames; each burst is a tight
 * 3-needle volley. Purely deterministic: driven by dist crossing and a
 * frame counter, never by arcade1_rand(). */
static void flak_update(void)
{
    int s;
    if (!flak_active)
        return;
    if (dist > flak_x1) {           /* left the zone */
        flak_active = 0;
        return;
    }
    if (flak_timer > 0) {
        if (--flak_timer == 0) {
            /* fire a 3-needle volley up from ground at player's column */
#if A2_SPRITES
            int cx = px + PLAYER_W / 2;
            int spread = 6;
#else
            int cx = px + PLAYER_W / 2 - 1;
            int spread = 7;
#endif
            for (s = 0; s < SH_MAX; s++)
                if (shs[s].age < 0)
                    break;
            if (s < SH_MAX) {
                shs[s].x = cx;
                shs[s].y = HUD_H + band_h + 4;
                shs[s].vx = 0;
                shs[s].vy = -6;
                shs[s].team = 1;
                shs[s].dmg = 1;
                shs[s].spr = SHOT_NEEDLE;
                shs[s].age = 0;
            }
            for (s = 0; s < SH_MAX; s++)
                if (shs[s].age < 0)
                    break;
            if (s < SH_MAX) {
                shs[s].x = cx - spread;
                shs[s].y = HUD_H + band_h + 4;
                shs[s].vx = -1;
                shs[s].vy = -6;
                shs[s].team = 1;
                shs[s].dmg = 1;
                shs[s].spr = SHOT_NEEDLE;
                shs[s].age = 0;
            }
            for (s = 0; s < SH_MAX; s++)
                if (shs[s].age < 0)
                    break;
            if (s < SH_MAX) {
                shs[s].x = cx + spread;
                shs[s].y = HUD_H + band_h + 4;
                shs[s].vx = 1;
                shs[s].vy = -6;
                shs[s].team = 1;
                shs[s].dmg = 1;
                shs[s].spr = SHOT_NEEDLE;
                shs[s].age = 0;
            }
            flak_timer = 20;        /* 20 frames between bursts (~1/3 s) */
        }
    }
}

static void spawn_drop_at(int kind, int x, int y)
{
    int i;
    for (i = 0; i < PICK_MAX; i++)
        if (drops[i].age < 0)
            break;
    if (i == PICK_MAX)
        return;
    drops[i].x = x;
    drops[i].y = y;
    drops[i].kind = kind;
    drops[i].age = 0;
    n_drops++;
}

static void piece_wall(int gap_x, int gap_w)
{
    int x, u = 0, row = 0;
    if (gap_w <= 0)
        gap_w = 72;
    for (x = 40; x <= SCREEN_W - 108; x += 96) {
        if (x + 68 > gap_x && x < gap_x + gap_w)
            continue;
        /* staggered rows: top/mid/bottom so the wall reads as a
           formation, not a stamped horizontal line */
        int y = HUD_H - 72 - (row % 3) * 14;
        spawn_foe_at(FOE_DIVER, x, y, PATH_NONE, 0, u++);
        row++;
    }
}

static void piece_rain(int start_x, int end_x)
{
    int i, n = 6;
    for (i = 0; i < n; i++) {
        /* non-linear spacing: tighter in the middle, wider at edges (integer) */
        int t = (i * 1000) / (n - 1);
        int curved = (t * t * (3000 - 2 * t)) / 1000000;
        int x = start_x + ((end_x - start_x) * curved) / 1000;
        int y = HUD_H - 48 - i * 48 - (i & 1) * 16;
        spawn_foe_at(FOE_DIVER, x, y, PATH_NONE, 0, i);
    }
}

static void piece_pincer(int y_off, int pairs)
{
    int i;
    if (pairs <= 0)
        pairs = 2;
    for (i = 0; i < pairs; i++) {
        int y = HUD_H + y_off + i * 52 + (i & 1) * 12;
        spawn_foe_at(FOE_WEAVER, 8, y, PATH_SWEEP_R, 2, i);
        spawn_foe_at(FOE_WEAVER, SCREEN_W - 88, y, PATH_SWEEP_L, -2, i);
    }
}

static void piece_sweep(int dir, int y_band)
{
    int i;
    int y = HUD_H + 60 + y_band;
    int path = dir ? PATH_CROSS_L : PATH_CROSS_R;
    int vx = dir ? -4 : 4;
    for (i = 0; i < 5; i++) {
        int x = dir ? (SCREEN_W + i * 64) : (-40 - i * 64);
        spawn_foe_at(FOE_DART, x, y + (i & 1) * 28, path, vx, i);
    }
}

static void piece_nest(int cx, int divers)
{
    int i;
    spawn_foe_at(FOE_SENTRY, cx - 144, HUD_H - 56, PATH_NONE, 1, 0);
    spawn_foe_at(FOE_SENTRY, cx + 100, HUD_H - 56, PATH_NONE, -1, 1);
    for (i = 0; i < divers; i++)
        spawn_foe_at(FOE_DIVER, cx - 48 + (i % 3) * 48,
                     HUD_H - 96 - i * 52, PATH_NONE, 0, i);
}

static void piece_curtain(int cx, int tanks)
{
    int i;
    if (tanks <= 0)
        tanks = 1;
    for (i = 0; i < tanks; i++) {
        int x = cx + (i - tanks / 2) * 168;
        if (x < 48) x = 48;
        if (x > SCREEN_W - 128) x = SCREEN_W - 128;
        int y = HUD_H - 96 - (i & 1) * 24;
        spawn_foe_at(FOE_TANK, x, y, PATH_NONE, 0, i);
    }
}

static void piece_mirror(int cx, int count)
{
    int i;
    if (count <= 0)
        count = 1;
    for (i = 0; i < count; i++)
        spawn_foe_at(FOE_ACE, cx + i * 96, HUD_H - 80 - i * 48, PATH_NONE, 0, i);
}

static void piece_column_g(int col_x, int count)
{
    int i;
    if (count <= 0)
        count = 3;
    for (i = 0; i < count; i++)
        spawn_gobj_at(i & 1 ? GO_BUILDING : GO_TURRET,
                      col_x + (i & 1) * 88);
    spawn_foe_at(FOE_TANK, col_x, HUD_H - 96, PATH_NONE, 0, i);
}

static void piece_silence(int pickup_x, int count)
{
    int i;
    if (count <= 0)
        count = 2;
    for (i = 0; i < count; i++)
        spawn_drop_at(i % 3, pickup_x + (i - count / 2) * 64,
                      HUD_H - 36 - i * 32);
}

static void piece_swarm(int cx, int count)
{
    int i;
    if (count <= 0)
        count = 6;
    for (i = 0; i < count; i++) {
        int dx = (i - count / 2) * 56;
        int dy = (i < count / 2 ? i : count - 1 - i) * 36;
        int x = cx + dx;
        if (x < 32) x = 32;
        if (x > SCREEN_W - 100) x = SCREEN_W - 100;
        spawn_foe_at(FOE_DIVER, x, HUD_H - 72 - dy, PATH_NONE, 0, i);
    }
}

static void piece_ambush(int cx, int count)
{
    int i;
    if (count <= 0)
        count = 3;
    for (i = 0; i < count; i++) {
        int x = cx + (i - count / 2) * 128;
        if (x < 40) x = 40;
        if (x > SCREEN_W - 112) x = SCREEN_W - 112;
        spawn_foe_at(FOE_WEAVER, x, SCREEN_H + 16 + i * 48, PATH_AMBUSH, 0, i);
    }
}

static void run_piece(int piece, int x, int b)
{
    switch (piece) {
    case PIECE_WALL:     piece_wall(x, b);     break;
    case PIECE_RAIN:     piece_rain(x, b);     break;
    case PIECE_PINCER:   piece_pincer(x, b);   break;
    case PIECE_SWEEP:    piece_sweep(x, b);    break;
    case PIECE_NEST:     piece_nest(x, b);     break;
    case PIECE_CURTAIN:  piece_curtain(x, b);  break;
    case PIECE_MIRROR:   piece_mirror(x, b);   break;
    case PIECE_COLUMN_G: piece_column_g(x, b); break;
    case PIECE_SILENCE:  piece_silence(x, b);  break;
    case PIECE_SWARM:    piece_swarm(x, b);    break;
    case PIECE_AMBUSH:   piece_ambush(x, b);   break;
    default: break;
    }
}

static void level_step(void)
{
    if (wait_clear) {
        if (enemies > 0)
            return;
        wait_clear = 0;
    }
    while (ev_i < LEVEL_N && (int)level[ev_i].at <= dist) {
        const struct ev *e = &level[ev_i++];
        switch (e->op) {
        case EV_PIECE:
            run_piece(e->a, e->x, e->b);
            break;
        case EV_GROUND:
            spawn_gobj_at(e->a, e->x);
            break;
        case EV_STRUCT:
            spawn_struct(e->a, e->x, (int)e->b);
            break;
        case EV_FLAK:
            flak_x0 = e->a;
            flak_x1 = e->x;
            flak_timer = e->b;
            flak_active = 1;
            break;
        case EV_BOSS: {
#if A2_SPRITES
            int bw, bh;
            foe_box(FOE_BOSS, 0, 0, 0, 0, &bw, &bh);
            spawn_foe_at(FOE_BOSS, SCREEN_W / 2, -bh / 2,
                         PATH_NONE, 1, 0);
#else
            spawn_foe_at(FOE_BOSS,
                         (SCREEN_W - foe_ref(FOE_BOSS)->w) / 2,
                         -foe_ref(FOE_BOSS)->h, PATH_NONE, 1, 0);
#endif
            wait_clear = 1;
            return;
        }
        case EV_WAIT_CLEAR:
            if (enemies > 0) {
                wait_clear = 1;
                return;
            }
            break;
        case EV_BEAT:
            wave++;
            break;
        case EV_BANNER:
            banner = e->a;
            break;
        default:
            break;
        }
    }
}

#ifdef FLYOVER_W0_STAGE
/* --- W0 debug stage ------------------------------------------------------
 * One finite 30xN jungle map driven by compiled .lvl tables from stagec.py:
 * row 0 is the stage start drawn at the bottom of the screen, higher rows
 * scroll downward from the top.  Only this guarded block and a handful of
 * guarded call sites exist in flyover.c; the normal build strips all of them. */

static int w0_wave_i;
static int w0_ev_i;
static int w0_target_armed;
/* One persistent batch table per layer: the video FIFO executes queued
 * batches at PRESENT, so layers cannot share one guest buffer. */
static struct bg_inst w0_layer_inst[W0_LAYER_COUNT][W0_MAP_W * BG_VIS_ROWS];

static int w0_row_y(int row)
{
    /* Row 0 sits at the screen bottom at scroll 0; higher rows enter from
     * the top and move downward as scroll grows. */
    return (SCREEN_H - W0_TILE_TS) - row * W0_TILE_TS + scroll;
}

static int w0_alt_at(int d)
{
    int i;
    if (d <= w0_profile[0].dist)
        return (int)w0_profile[0].alt;
    for (i = 1; i < W0_PROFILE_N; i++) {
        if (d <= w0_profile[i].dist) {
            int d0 = w0_profile[i - 1].dist, d1 = w0_profile[i].dist;
            int a0 = w0_profile[i - 1].alt, a1 = w0_profile[i].alt;
            return a0 + ((a1 - a0) * (d - d0)) / (d1 - d0);
        }
    }
    return (int)w0_profile[W0_PROFILE_N - 1].alt;
}

static int w0_scroll_speed(int row, int a)
{
    int i, v = scroll_v(a);
    for (i = 0; i < W0_SCROLL_EVENT_COUNT; i++)
        if (row >= (int)w0_scroll_events[i].row)
            v = (int)w0_scroll_events[i].speed;
    return v;
}

static void w0_reset(void)
{
    w0_air_spawned = 0;
    w0_stage_clear = 0;
    w0_target_hp = 0;
    w0_target_alive = 0;
    w0_target_kills = 0;
    w0_wave_dist = 0;
    w0_target_dist = 0;
    w0_clear_dist = 0;
    w0_waiting_clear = 0;
    w0_wave_i = 0;
    w0_ev_i = 0;
    w0_target_armed = 0;
}

static void w0_target_rect(int *x, int *y, int *w, int *h)
{
#if W0_TARGET_COUNT > 0
    const struct w0_target *t = &w0_targets[0];
    int tw = go_w[t->kind];
    int th = go_h[t->kind];
    *x = (int)t->col * W0_TILE_TS + W0_TILE_TS / 2 - tw / 2;
    *y = w0_row_y((int)t->row) + W0_TILE_TS / 2 - th / 2;
    *w = tw;
    *h = th;
#else
    *x = 0;
    *y = 0;
    *w = 0;
    *h = 0;
#endif
}

/* Spawn one compiled wave.  WALL/line_gap uses its named gap_x/gap_w params
 * to leave an opening; other recipes fall back to a centered line. */
static void w0_spawn_wave(const struct w0_wave *w)
{
    int i;
    int count = (int)w->count;
    int step_x = (int)w->spacing_x > 0 ? (int)w->spacing_x : 64;
    int step_y = (int)w->spacing_y > 0 ? (int)w->spacing_y : 14;
    if (w->layout == W0_LAYOUT_LINE_GAP) {
        int xs[16];
        int nxs = 0, x;
        for (x = 40; x <= SCREEN_W - 108 && nxs < 16; x += step_x) {
            if (x + 68 > (int)w->gap_x &&
                x < (int)w->gap_x + (int)w->gap_w)
                continue;
            xs[nxs++] = x;
        }
        if (nxs == 0) {
            xs[0] = SCREEN_W / 2 - 22;
            nxs = 1;
        }
        for (i = 0; i < count; i++) {
            int slot = i % nxs;
            int band = i / nxs;
            spawn_foe_at((int)w->enemy, xs[slot],
                         HUD_H - 72 - (band % 3) * step_y,
                         (int)w->path, 99, i);
        }
    } else {
        for (i = 0; i < count; i++) {
            int x = (int)w->col * W0_TILE_TS + (int)w->sub_x +
                    (i - (count - 1) / 2) * step_x;
            if (x < 32)
                x = 32;
            if (x > SCREEN_W - 32)
                x = SCREEN_W - 32;
            spawn_foe_at((int)w->enemy, x,
                         HUD_H - 56 - (i % 3) * step_y,
                         (int)w->path, 99, i);
        }
    }
}

static void w0_level_step(void)
{
    /* Waves and targets arm independently on their own triggers; only the
     * ordered event cursor is held by wait_clear. */
    while (w0_wave_i < W0_WAVE_COUNT &&
           dist >= w0_waves[w0_wave_i].trigger_dist) {
        w0_spawn_wave(&w0_waves[w0_wave_i]);
        w0_wave_i++;
        if (!w0_air_spawned) {
            w0_air_spawned = 1;
            w0_wave_dist = dist;
        }
        if (wave < 1)
            wave = 1;
    }
#if W0_TARGET_COUNT > 0
    if (!w0_target_armed && dist >= w0_targets[0].trigger_dist) {
        w0_target_armed = 1;
        w0_target_dist = dist;
        w0_target_hp = w0_targets[0].hp;
        w0_target_alive = (w0_target_hp > 0) ? 1 : 0;
    }
#endif
    while (w0_ev_i < W0_EVENT_COUNT &&
           dist >= w0_events[w0_ev_i].trigger_dist) {
        const struct w0_event *e = &w0_events[w0_ev_i];
        if (e->kind == W0_EV_WAIT_CLEAR && enemies > 0) {
            w0_waiting_clear = 1;
            break;
        }
        w0_ev_i++;
        if (e->kind == W0_EV_WAIT_CLEAR) {
            w0_waiting_clear = 0;
        } else if (e->kind == W0_EV_STAGE_END) {
            w0_stage_clear = 1;
            w0_clear_dist = dist;
        } else if (e->kind == W0_EV_BEAT) {
            wave++;
        } else if (e->kind == W0_EV_BANNER) {
            banner = e->a;
        }
    }
    if (w0_waiting_clear && enemies == 0)
        w0_waiting_clear = 0;
}

static void w0_collide(void)
{
#if W0_TARGET_COUNT > 0
    const struct w0_target *t = &w0_targets[0];
    int tx, ty, tw, th, i;
    if (!w0_target_alive)
        return;
    w0_target_rect(&tx, &ty, &tw, &th);
    if (ty >= SCREEN_H || ty + th <= HUD_H)
        return;
    for (i = 0; i < SH_MAX; i++) {
        struct shot *s = &shs[i];
        int sx, sy, sw, sh;
        if (s->age < 0 || s->team != 0)
            continue;
        shot_box(s, &sx, &sy, &sw, &sh);
        if (!overlap(sx, sy, sw, sh, tx, ty, tw, th))
            continue;
        s->age = -1;
        hits_landed++;
        w0_target_hp -= s->dmg;
        if (w0_target_hp > 0)
            break;
        w0_target_hp = 0;
        w0_target_alive = 0;
        w0_target_kills++;
        gkills++;
        score_add(go_pts[t->kind], 2);
#if A2_SPRITES
        spawn_boom(tx + tw / 2, ty + th / 2, BOOM_MED);
#else
        spawn_boom(tx + tw / 2 - 16, ty + th / 2 - 16,
                   t->kind == GO_BUILDING ? 1 : 0);
#endif
        sfx(700, 160, 14);
        break;
    }
#endif
}

static void w0_draw_ground(void)
{
    int layer, r, c, n;

    for (layer = 0; layer < W0_LAYER_COUNT; layer++) {
        const unsigned short *cells = w0_layers[layer];
        struct bg_inst *batch = w0_layer_inst[layer];
        n = 0;
        for (r = 0; r < W0_MAP_H; r++) {
            int y = w0_row_y(r);
            if (y <= -W0_TILE_TS || y >= SCREEN_H)
                continue;
            for (c = 0; c < W0_MAP_W; c++) {
                unsigned short cell = cells[r * W0_MAP_W + c];
                unsigned id;
                const unsigned int *pix;
                struct bg_inst *in;
                if ((cell & W0_CELL_ID_MASK) == 0)
                    continue;
                id = (unsigned)(cell & W0_CELL_ID_MASK) - 1u;
                pix = w0_tile_table[id];
                if (!pix)
                    continue;
                in = &batch[n++];
                in->x = (short)(c * W0_TILE_TS);
                in->y = (short)y;
                in->addr = (unsigned)pix;
                in->w = (unsigned char)W0_TILE_TS;
                in->h = (unsigned char)W0_TILE_TS;
                in->bank = 0u;
                in->flags = 0u;
                in->alpha = 255u;
            }
        }
        if (n > 0)
            gfx_sprite_rgba_batch(batch, n, (int)sizeof(batch[0]));
    }

#if W0_TARGET_COUNT > 0
    if (w0_target_alive) {
        int tx, ty, tw, th, kind = w0_targets[0].kind;
        w0_target_rect(&tx, &ty, &tw, &th);
        if (ty + th > HUD_H && ty < SCREEN_H) {
#if A2_SPRITES
            a2_draw_gobj(kind, tx, ty, 0);
#else
            if (kind == GO_TURRET) {
                arcade1_rect(tx, ty, tw, th, c_go[0]);
                arcade1_rect(tx + 6, ty + 6, tw - 12, th - 12, c_go[1]);
                arcade1_rect(tx + tw / 2 - 4, ty + th / 2, 8, th / 2 + 4,
                             c_go[0]);
            } else {
                arcade1_rect(tx, ty, tw, th, c_go[2]);
                arcade1_rect(tx + 4, ty + 4, tw - 8, th / 2 - 4, c_go[3]);
                arcade1_rect(tx + 10, ty + th - 18, 12, 12, c_go[5]);
                arcade1_rect(tx + tw - 22, ty + th - 18, 12, 12, c_go[5]);
            }
#endif
        }
    }
#endif
}

static void w0_draw_overlay(void)
{
    if (!w0_stage_clear)
        return;
    arcade1_rect(320, 64, 320, 48, c_panel);
    arcade1_rect(320, 64, 320, 2, c_edge);
    arcade1_rect(320, 110, 320, 2, c_edge);
    text_draw(436, 84, "STAGE CLEAR", c_title);
}
#endif /* FLYOVER_W0_STAGE */

static void spawn_wave(void)
{
    int u = 0;                        /* unit index across the whole wave */
    int k, i, s;
    int base = 30 + (wave * 37) % 110;  /* formation x, deterministic */
    wave++;
    if (wave % 10 == 0) {             /* every 10th wave: the boss, alone */
        for (s = 0; s < FOE_MAX; s++)
            if (foes[s].hp <= 0)
                break;
        if (s < FOE_MAX) {
#if A2_SPRITES
            int bw, bh;
            foe_box(FOE_BOSS, 0, 0, 0, 0, &bw, &bh);
            spawn_foe(s, FOE_BOSS, SCREEN_W / 2, -bh / 2, 0);
#else
            spawn_foe(s, FOE_BOSS,
                      (SCREEN_W - foe_ref(FOE_BOSS)->w) / 2,
                      -foe_ref(FOE_BOSS)->h, 0);   /* fully above the screen */
#endif
        }
        return;
    }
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
                      24 + ((base + u * 71 + ((u * 13) % 24))
                            % (SCREEN_W - 144)),
                      HUD_H - 64 - (u % 4) * 52, u);
            u++;
        }
    }
}

/* Table-driven waypoint paths (dur frames, vx, vy), up to 4 segments. */
struct path_seg { unsigned short dur; signed char vx, vy; };
static const struct path_seg path_tab[PATH_COUNT][4] = {
    { { 0, 0, 0 } },                                                  /* NONE    */
    { { 60,  2, 1 }, { 999,  0, 2 } },                                /* SWEEP_R */
    { { 60, -2, 1 }, { 999,  0, 2 } },                                /* SWEEP_L */
    { { 90,  4, 0 }, { 999,  4, 2 } },                                /* CROSS_R */
    { { 90, -4, 0 }, { 999, -4, 2 } },                                /* CROSS_L */
    { { 45,  2, 2 }, {  45, -2, -2 }, { 999, 0, 2 } },                /* LOOP    */
    { { 55,  0, -3 }, { 35,  1,  0 }, { 999, 0, -3 } },               /* AMBUSH  */
    { { 36,  2, 1 }, {  36, -2,  1 }, {  36, 2, 1 }, { 999, -2, 2 } },/* WEAVE   */
};

static void path_step(struct foe *f)
{
    int i, acc = 0;
    const struct path_seg *p = path_tab[f->path];
    for (i = 0; i < 4 && p[i].dur > 0; i++) {
        acc += p[i].dur;
        if (f->t <= acc || i == 3 || p[i + 1].dur == 0) {
            f->vx = p[i].vx;
            f->vy = p[i].vy;
            break;
        }
    }
    if (f->path == PATH_SWEEP_R || f->path == PATH_SWEEP_L ||
        f->path == PATH_WEAVE) {
        if (--f->fire <= 0) {
            f->fire = WEAVER_FIRE_MIN + (f->unit_idx * 17) % 60;
            if (f->y > HUD_H)
                fire_needle(f);
        }
    } else if (f->path == PATH_AMBUSH) {
        if (--f->fire <= 0) {
            f->fire = 48;
            if (f->y > HUD_H && f->y < SCREEN_H - 20)
                fire_mine(f);
        }
    }
}

static void foes_update(void)
{
    int i;
    for (i = 0; i < FOE_MAX; i++) {
        struct foe *f = &foes[i];
        int w, eh = 0;
        if (f->hp <= 0)
            continue;
        f->t++;
        foe_box(f->kind, 0, 0, 0, 0, &w, &eh);
        /* shared wall bounce for non-cross paths */
        if (f->path != PATH_CROSS_R && f->path != PATH_CROSS_L) {
#if A2_SPRITES
            if (f->x < w / 2 + 8) {
                f->x = w / 2 + 8;
                f->vx = 1;
            } else if (f->x > SCREEN_W - w / 2 - 8) {
                f->x = SCREEN_W - w / 2 - 8;
                f->vx = -1;
            }
#else
            if (f->x < 8) {
                f->x = 8;
                f->vx = 1;
            } else if (f->x > SCREEN_W - w - 8) {
                f->x = SCREEN_W - w - 8;
                f->vx = -1;
            }
#endif
        }
        if (f->path != PATH_NONE && f->path < PATH_COUNT) {
            path_step(f);
        } else switch (f->kind) {
        case FOE_BOSS:                    /* descend, patrol, fan of five */
            if (f->y < f->hold) {
                f->vy = 2;
            } else {
                f->vy = 0;
                if (--f->fire <= 0) {
                    f->fire = 80 + (f->unit_idx * 13) % 40;
                    if (f->y > HUD_H)
                        fire_arc(f);
                }
            }
            break;
        case FOE_WEAVER:                    /* bounce + lean a needle */
            if (--f->fire <= 0) {
            f->fire = WEAVER_FIRE_MIN + (f->unit_idx * 17) % 60;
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
                    f->fire = 75 + (f->unit_idx * 11) % 45;
                    if (f->x < 240 || f->x > SCREEN_W - 280)
                        fire_sniper(f);
                    else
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
                f->fire = 90 + (f->unit_idx * 7) % 40;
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
                f->fire = 70 + (f->unit_idx * 5) % 30;
                if (f->y > HUD_H)
                    fire_twin(f);
            }
            break;
        }
        case FOE_SHARK:                     /* fast straight dive, no gun */
            /* strafe horizontally while falling — a diving hunter */
            if (f->t % 36 == 0)
                f->vx = -f->vx;
            break;
        case FOE_SLIME:                     /* slow sway, no gun */
            if (f->t % 60 == 0)
                f->vx = -f->vx;
            break;
        case FOE_JACK:                      /* horizontal zigzag, no gun */
            if (f->t % 24 == 0)
                f->vx = -f->vx;
            break;
        default:                            /* diver: pure gravity */
            break;
        }
        /* fall speed: vy scaled by the kind's percent (and by EASY_PCT in
         * the opening waves), with the fraction carried in ay. A diving
         * foe flies against the ground scroll, so its screen descent adds
         * scroll_v(alt): relative to the terrain it always moves down
         * toward the player instead of drifting back up with the ground.
         * Hover lines (vy == 0) and upward path legs (negative vy) stay
         * screen-relative. */
        {
            int pct = foe_speed_pct[f->kind];
            if (wave < EASY_WAVES)
                pct = pct * EASY_PCT / 100;
            f->x += f->vx;
            f->ay += f->vy * pct;
            f->y += f->ay / 100;
            f->ay %= 100;
            if (f->vy > 0)
                f->y += scroll_v(alt);
        }
        if ((f->y > SCREEN_H && f->path != PATH_AMBUSH) ||
            f->y < -320 ||
            ((f->path == PATH_CROSS_R || f->path == PATH_CROSS_L) &&
             (f->x < -360 || f->x > SCREEN_W + 360))) {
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
        if (s->y < -48 || s->y > SCREEN_H + 8 ||
            s->x < -24 || s->x > SCREEN_W + 24)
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
#if A2_SPRITES
        if (b->age >= a2_boom_dur[a2_boom_class(b->big)])
            b->age = -1;
#else
        if (b->age >= (b->big ? BOOM_BIG_FRAMES * 3 : BOOM_SMALL_FRAMES * 2))
            b->age = -1;
#endif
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
 * bomb charge, an unhurt sentry a shield, a boss pays out power (a bomb
 * charge at full power), and every fifth kill pays out regardless.
 * Deterministic: no dice, no timers. */
static void spawn_drop(const struct foe *f)
{
    int k = -1, i;
    if (f->kind == FOE_BOSS)
        k = power < 3 ? PICK_POWER : PICK_BOMB;
    else if (f->kind == FOE_ACE)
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
#if A2_SPRITES
    drops[i].x = f->x - 12;
    drops[i].y = f->y - 12;
#else
    drops[i].x = f->x + foe_ref(f->kind)->w / 2 - 16;
    drops[i].y = f->y + foe_ref(f->kind)->h / 2 - 16;
#endif
    drops[i].kind = k;
    drops[i].age = 0;
    n_drops++;
}

static void damage_foe(struct foe *f, int dmg);

/* The boss's death throes: every enemy needle vanishes and every foe
 * still alive goes down with it (kills score and drop exactly as a bolt
 * would, through damage_foe). The reward and the breather in one: the
 * spawn timer is pushed out and the hull is briefly untouchable. The
 * boss itself is already at hp 0 when this runs, so the loop skips it. */
static void boss_shockwave(void)
{
    int i;
    for (i = 0; i < SH_MAX; i++)
        if (shs[i].age >= 0 && shs[i].team == 1)
            shs[i].age = -1;
    in_clear = 1;
    clear_chain_left = CLEAR_CHAIN_CAP;
    for (i = 0; i < FOE_MAX; i++)
        if (foes[i].hp > 0)
            damage_foe(&foes[i], 99);
    in_clear = 0;
    if (spawn_timer < BOSS_RELIEF_T)
        spawn_timer = BOSS_RELIEF_T;
    if (invuln < BOSS_RELIEF_INV)
        invuln = BOSS_RELIEF_INV;
    sfx(1400, 120, 30);
}

/* One hit landed (a bolt or the bomb): hp, score, blast, drop — shared
 * so the bomb awards exactly what a shot would. */
static void damage_foe(struct foe *f, int dmg)
{
    int ebx, eby, ebw, ebh, ew, eh;
    f->hp -= dmg;
    if (f->hp > 0)
        return;
    f->hp = 0;
    enemies--;
    kills++;
    score_add(foe_pts[f->kind], 1);
    foe_box(f->kind, &ebx, &eby, &ebw, &ebh, &ew, &eh);
#if A2_SPRITES
    /* A2 boom coordinates are the blast centre; one class per hull. */
    spawn_boom(f->x, f->y,
               f->kind == FOE_BOSS || f->kind == FOE_TANK ||
               f->kind == FOE_JACK ? BOOM_LARGE :
               (f->kind == FOE_DART || f->kind == FOE_SLIME) ?
               BOOM_SMALL : BOOM_MED);
#else
    /* the boss goes down in the big blast, the fleet in the small one */
    spawn_boom(f->x + ew / 2 - 32, f->y + eh / 2 - 32,
               f->kind == FOE_BOSS);
#endif
    spawn_drop(f);
    sfx(900, 220, 12);
    if (f->kind == FOE_BOSS)
        boss_shockwave();
}

static void fire_bolt(void)
{
    int s, n, k = power < 0 ? 0 : (power > 3 ? 3 : power);
    int v = sd->volley;
    for (n = 0; n < 5 && vol_dx[v][k][n] >= 0; n++) {
        for (s = 0; s < SH_MAX; s++)
            if (shs[s].age < 0)
                break;
        if (s == SH_MAX)
            break;
        shs[s].x = px + vol_dx[v][k][n];
#if A2_SPRITES
        shs[s].y = py - 4;
        shs[s].spr = k >= 3 ? SHOT_P3 : (k >= 2 ? SHOT_P2 : SHOT_P1);
#else
        shs[s].y = py + 8;
#endif
        shs[s].vx = vol_vx[v][k][n];
        shs[s].vy = -7;
        shs[s].team = 0;
        shs[s].dmg = sd->bolt_dmg;
        shs[s].age = 0;
    }
    shots += n;
    fire_timer = sd->fire_delay;
#if A2_SPRITES
    a2_muzzle = 6;
#endif
    sfx(1600, 800, 5);
}

/* The charged shot: one heavy bolt up the middle, drawn as a
 * double-length streak, on a 0.5 s cooldown — hold B for charge_frames
 * and release. */
static void fire_heavy(void)
{
    int s;
    for (s = 0; s < SH_MAX; s++)
        if (shs[s].age < 0)
            break;
    if (s == SH_MAX)
        return;
#if A2_SPRITES
    shs[s].x = px + PLAYER_W / 2;
    shs[s].y = py - 4;
    shs[s].spr = SHOT_HEAVY;
#else
    shs[s].x = px + PLAYER_W / 2 - 8;
    shs[s].y = py + 4;
#endif
    shs[s].vx = 0;
    shs[s].vy = -6;
    shs[s].team = 0;
    shs[s].dmg = sd->heavy_dmg;
    shs[s].age = 0;
    shots++;
    fire_timer = 30;
    charge = 0;
#if A2_SPRITES
    a2_muzzle = 6;
#endif
    sfx(1200, 400, 8);
}

/* The bomb: every enemy needle gone, bomb_dmg hp on every foe (kills
 * award score and drops exactly as a bolt would). B tapped twice inside
 * 0.4 s — the card's choice over SELECT. The live keymap also exposes
 * SELECT (Tab or Right Shift), but this game keeps its B-tap behavior. */
static void use_bomb(void)
{
    int i;
    bombs--;
    for (i = 0; i < SH_MAX; i++)
        if (shs[i].age >= 0 && shs[i].team == 1)
            shs[i].age = -1;
    in_clear = 1;
    clear_chain_left = CLEAR_CHAIN_CAP;
    for (i = 0; i < FOE_MAX; i++)
        if (foes[i].hp > 0)
            damage_foe(&foes[i], sd->bomb_dmg);
    if (altitude)                       /* a low bomb shakes the ground too */
        for (i = 0; i < GOBJ_MAX; i++)
            if (gobjs[i].st == 1)
                damage_gobj(&gobjs[i], 4);
    in_clear = 0;
#if A2_SPRITES
    spawn_boom(px + PLAYER_W / 2, py + PLAYER_H / 2, BOOM_BOMB);
#else
    spawn_boom(px + PLAYER_W / 2 - 64, py + PLAYER_H / 2 - 64, 1);
#endif
    sfx(1400, 120, 30);
}

/* A hit costs hull points, not a life: the hull bar drains, and only at
 * 0 hp does a life go (full hull, back to the start spot, long grace).
 * A non-fatal hit just flickers you for HIT_INVULN frames in place. */
static void player_hit(int dmg)
{
    hits_taken++;
    hp -= dmg;
    if (hp > 0) {                    /* a scratch: halves the chain */
        chain /= 2;
        mult = chain_mult(chain);
        if (chain == 0)
            chain_t = 0;
        invuln = HIT_INVULN;
        hit_t = HIT_INVULN;
        sfx(500, 200, 14);
        return;
    }
    chain = 0;                       /* lost life: zeroes the chain */
    mult = 1;
    chain_t = 0;
    hit_t = 0;
    lives--;
#if A2_SPRITES
    spawn_boom(px + PLAYER_W / 2, py + PLAYER_H / 2, BOOM_LARGE);
#else
    spawn_boom(px + PLAYER_W / 2 - 64, py + PLAYER_H / 2 - 64, 1);
#endif
    sfx(600, 40, 45);
    if (lives <= 0) {
        hp = 0;
        if (state == 0) {
            attract_reset();        /* the attract never shows GAME OVER */
            return;
        }
        if (score > hi_score)       /* session best: recorded on death   */
            hi_score = score;
        paused = 0;
        state = 2;
        return;
    }
    hp = sd->hull;
    invuln = 150;
    px = (SCREEN_W - PLAYER_W) / 2;
    py = SCREEN_H - PLAYER_H - 16;
    px_fp = px << 4;
    py_fp = py << 4;
    fire_timer = 30;
}

static void collide(void)
{
    int i, j;
    int plx, ply, plw, plh;
    player_box(&plx, &ply, &plw, &plh);

    /* your bolts vs the fleet */
    for (i = 0; i < SH_MAX; i++) {
        struct shot *s = &shs[i];
        int sx, sy, sw, sh;
        if (s->age < 0 || s->team != 0)
            continue;
        shot_box(s, &sx, &sy, &sw, &sh);
        for (j = 0; j < FOE_MAX; j++) {
            struct foe *f = &foes[j];
            int ebx, eby, ebw, ebh, ew, eh;
            if (f->hp <= 0)
                continue;
            foe_box(f->kind, &ebx, &eby, &ebw, &ebh, &ew, &eh);
            if (!overlap(sx, sy, sw, sh,
                         f->x + ebx, f->y + eby, ebw, ebh))
                continue;
            s->age = -1;
            damage_foe(f, s->dmg);
            hits_landed++;              /* accuracy: a bolt connected */
            break;                      /* one bolt, one target */
        }
    }

    /* your bolts vs the ground — only from a low section, and only the
     * bolts the fleet did not already take */
    if (altitude)
        for (i = 0; i < SH_MAX; i++) {
            struct shot *s = &shs[i];
            int sx, sy, sw, sh;
            if (s->age < 0 || s->team != 0)
                continue;
            shot_box(s, &sx, &sy, &sw, &sh);
            for (j = 0; j < GOBJ_MAX; j++) {
                struct gobj *g = &gobjs[j];
                if (g->st != 1)
                    continue;
                if (!overlap(sx, sy, sw, sh,
                             g->x, g->y, go_w[g->kind], go_h[g->kind]))
                    continue;
                s->age = -1;
                damage_gobj(g, s->dmg);
                hits_landed++;          /* accuracy: a bolt connected */
                break;
            }
        }

#ifdef FLYOVER_W0_STAGE
    if (w0_stage_active)
        w0_collide();
#endif

    /* your bolts vs authored ground structures */
    collide_structs();

    /* pickups vs you: touch collects, even mid-invulnerability */
    for (i = 0; i < PICK_MAX; i++) {
        struct drop *d = &drops[i];
        int dx, dy, dw, dh;
        if (d->age < 0)
            continue;
        drop_box(d, &dx, &dy, &dw, &dh);
        if (!overlap(dx, dy, dw, dh, plx, ply, plw, plh))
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

    /* the attract takes hits too: it dies back into a fresh loop */
    if (invuln > 0 || (state != 1 && state != 0))
        return;

    /* their needles vs you — the shield eats the first hit and breaks */
    for (i = 0; i < SH_MAX; i++) {
        struct shot *s = &shs[i];
        int sx, sy, sw, sh;
        if (s->age < 0 || s->team != 1)
            continue;
        shot_box(s, &sx, &sy, &sw, &sh);
        if (overlap(sx, sy, sw, sh, plx, ply, plw, plh)) {
            s->age = -1;
            if (shield) {
                shield = 0;
                invuln = 45;               /* the break, not a lost life */
                sfx(300, 900, 8);
            } else {
                player_hit(s->dmg);
            }
            return;
        }
    }

    /* ramming — every foe dies to a collision but the boss: a ram costs
     * you a life and deals 3 hp, it never insta-kills 60 hp */
    for (i = 0; i < FOE_MAX; i++) {
        struct foe *f = &foes[i];
        int ebx, eby, ebw, ebh, ew, eh;
        if (f->hp <= 0)
            continue;
        foe_box(f->kind, &ebx, &eby, &ebw, &ebh, &ew, &eh);
        if (overlap(f->x + ebx, f->y + eby, ebw, ebh,
                    plx, ply, plw, plh)) {
            if (f->kind == FOE_BOSS) {
                damage_foe(f, 3);
            } else {
                f->hp = 0;
                enemies--;
#if A2_SPRITES
                spawn_boom(f->x, f->y, BOOM_MED);
#else
                spawn_boom(f->x + ew / 2 - 32,
                           f->y + eh / 2 - 32, 0);
#endif
            }
            if (shield) {
                shield = 0;
                invuln = 45;
                sfx(300, 900, 8);
            } else {
                player_hit(RAM_DMG);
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
        d->y += 6;
#if A2_SPRITES
        tx = px + PLAYER_W / 2 - 12;           /* your column, drop-centred */
#else
        tx = px + PLAYER_W / 2 - 16;           /* your column, drop-centred */
#endif
        if (d->x + 2 < tx)
            d->x += 4;
        else if (d->x - 2 > tx)
            d->x -= 4;
        else if (d->x < tx)
            d->x += 2;
        else if (d->x > tx)
            d->x -= 2;
        d->age++;
        if (d->y > SCREEN_H)
            d->age = -1;
    }
}

/* Everything a fresh flight resets — the game start, the attract loop and
 * a quit-to-title all come through here. `hi_score` deliberately does NOT
 * appear: the session's best survives every restart (card 11.4). */
static void reset_flight(void)
{
    sd = &ships[ship];
    /* Determinism: reset the LCG so lingering on title/select never
     * shifts wave positions or drops (nothing calls it today; kept so a
     * future arcade1_rand() user cannot inherit a run's state). */
    arcade1_rng_state = 12345u;
    score = 0;
    raw_score = 0;
    chain = 0;
    mult = 1;
    chain_t = 0;
    best_chain = 0;
    chain_flash = 0;
    in_clear = 0;
    lives = 3;
    hp = sd->hull;
    hit_t = 0;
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
    n_boss = 0;
    boss_hp = 0;
    boss_max = 0;
    gkills = 0;
    n_gobj = 0;
    dist = 0;
    alt = alt_at(0);
    altitude = (alt < ALT_GROUND) ? 1 : 0;
    alt_flash = 0;
    ev_i = 0;
    ev_dropped = 0;
    banner = 0;
    flak_active = 0;
    gst_spawned = 0;
    gst_spawned_airstrip = 0;
    gst_spawned_bridge = 0;
    gst_spawned_radar = 0;
    gst_spawned_convoy = 0;
    gst_alive = 0;
    gst_parts_alive = 0;
    gst_takeoffs = 0;
    wait_clear = 0;
    last_tap = -1000;               /* no bomb window carries over      */
    bomb_mark = 0;
    px = (SCREEN_W - PLAYER_W) / 2;
    py = SCREEN_H - PLAYER_H - 16;
    px_fp = px << 4;
    py_fp = py << 4;
    fire_timer = 0;
    invuln = 90;
    spawn_timer = FIRST_WAVE_T;     /* a calm opening: time to find the pad */
#if A2_SPRITES
    a2_bank = 0;
    a2_muzzle = 0;
#endif
#ifdef FLYOVER_W0_STAGE
    if (w0_stage_active) {
        scroll = 0;
        w0_reset();
    }
#endif
    pools_clear();
}

static void start_game(void)
{
    reset_flight();
    paused = 0;
    sfx(520, 1040, 10);          /* the launch tone — never on the attract */
    state = 1;
}

/* The attract loops here: the same world and ship, the baked script from
 * frame 0. Silent, so a looping attract never stacks launch tones. */
static void attract_reset(void)
{
    reset_flight();
    attract_t = 0;
}

/* The baked script's pad for frame t — a linear scan of the generated
 * RLE table (63 segments, so ~60 compares a frame at worst). Frames
 * outside the table hold no buttons, exactly like arcade1's --input. */
static unsigned attract_pad(int t)
{
    int i;
    if (t < 0 || t >= ATTRACT_LEN)
        return 0u;
    for (i = 0; i < ATTRACT_N; i++)
        if (t >= (int)attract_segs[i].f0 && t <= (int)attract_segs[i].f1)
            return attract_segs[i].pad;
    return 0u;
}

/* --- the state machine (card 11.4) ---------------------------------------
 * Two pad streams: `host` is the real pad, tracked by prev_host for the
 * menu edges; the flight reads its own prev_pad, written only by
 * flight(). That split is what lets the attract fly a script that
 * contains START presses without ever opening the pause.
 *
 *   0 attract/title   the baked script flies behind the logo; START, A
 *                     or B skips straight to ship select
 *   1 flight          START toggles the pause; while paused the world
 *                     does not move, B quits to the title
 *   2 summary         the game-over screen; START returns to the attract
 *   3 ship select     LEFT/RIGHT cycle, A or START launches
 */
static void update(unsigned host)
{
    int h_start = (host & BTN_START) && !(prev_host & BTN_START);
    int h_a     = (host & BTN_A)     && !(prev_host & BTN_A);
    int h_b     = (host & BTN_B)     && !(prev_host & BTN_B);

    if (state == 0) {                       /* --- the attract --------- */
        if (h_start || h_a || h_b) {        /* skip in to ship select   */
            sd = &ships[ship];
            hp = sd->hull;
            state = 3;
            prev_pad = prev_host = host;
            return;
        }
        if (attract_t >= ATTRACT_LEN)       /* the script ran out: loop */
            attract_reset();
        flight(attract_pad(attract_t));
        attract_t++;
        prev_host = host;                   /* prev_pad stays the script's */
        return;
    }

    if (state == 3) {                       /* --- ship select --------- */
        dist = 0;
        alt = alt_at(0);
        biome = biome_of(alt);
        if (biome != applied) {
            apply_biome(biome);
            applied = biome;
        }
        altitude = (alt < ALT_GROUND) ? 1 : 0;
        scroll += 1;                        /* the menu drift */
        booms_update();
        if ((host & BTN_LEFT) && !(prev_host & BTN_LEFT)) {
            ship = (ship + SHIP_COUNT - 1) % SHIP_COUNT;
            sd = &ships[ship];
            hp = sd->hull;
        } else if ((host & BTN_RIGHT) && !(prev_host & BTN_RIGHT)) {
            ship = (ship + 1) % SHIP_COUNT;
            sd = &ships[ship];
            hp = sd->hull;
        }
        if (h_start || h_a)
            start_game();
        sfx_update();
        prev_pad = prev_host = host;
        return;
    }

    if (state == 2) {                       /* --- the summary --------- */
        booms_update();             /* the death blast must finish, even
                                     * here -- otherwise its first frame
                                     * (the white flash) freezes forever */
        if (h_start) {                      /* START back to the attract */
            attract_reset();
            state = 0;
        }
        sfx_update();
        prev_pad = prev_host = host;
        return;
    }

    /* --- state 1: flight ---------------------------------------------- */
    if (h_start)
        paused = !paused;
    if (paused) {
        if (h_b) {                          /* B abandons the run        */
            paused = 0;
            attract_reset();
            state = 0;
            prev_pad = prev_host = host;
            return;
        }
        /* Nothing advances: no frame_no, no scroll, no timers — only the
         * tone channel runs out, so a sound cut off by the pause ends
         * instead of hanging at full pitch. */
        sfx_update();
        prev_host = host;
        return;
    }
    flight(host);
    prev_host = host;
}

/* One frame of flight: everything the world does while you are playing —
 * and while the attract plays it for you. `pad` is the host pad in state 1
 * and the baked script in state 0; every edge is taken against prev_pad,
 * which only this function writes, so a scripted START on the title can
 * never be mistaken for the pause. */
static void flight(unsigned pad)
{
    int b_rel = !(pad & BTN_B) && (prev_pad & BTN_B);
    int b_held = (pad & BTN_B) != 0;
    int prev_alt_gate = altitude;
    int step;
    int i;
    prev_pad = pad;
    frame_no++;

#ifdef FLYOVER_W0_STAGE
    if (w0_stage_active) {
        /* W0 debug stage: compiled .lvl altitude profile, scroll speed and
         * finite map. dist still advances for the HUD/state. */
        dist += DIST_STEP;
        alt = w0_alt_at(dist);
        biome = W0_BIOME;
        if (biome != applied) {
            apply_biome(biome);
            applied = biome;
        }
        altitude = (alt < ALT_GROUND) ? 1 : 0;
        if (altitude != prev_alt_gate)
            alt_flash = 24;
        else if (alt_flash > 0)
            alt_flash--;
        step = w0_scroll_speed(scroll / W0_TILE_TS, alt);
        scroll += step;
        if (scroll > W0_MAP_TRAVEL)
            scroll = W0_MAP_TRAVEL;
        w0_level_step();
    } else {
#endif
    /* continuous dive: dist advances at constant rate so script timing
     * never shifts; alt, biome, altitude, detail and scroll_v all derive */
    dist += DIST_STEP;
    alt = alt_at(dist);
    biome = biome_of(alt);
    if (biome != applied) {
        apply_biome(biome);
        applied = biome;
    }
    altitude = (alt < ALT_GROUND) ? 1 : 0;
    if (altitude != prev_alt_gate)
        alt_flash = 24;
    else if (alt_flash > 0)
        alt_flash--;
    step = scroll_v(alt);

    scroll += step;                 /* every ground-locked layer uses step */
    gstructs_update(step);          /* authored multi-part structures */
    /* structure observables: recomputed from the live pool each frame */
    gst_alive = 0;
    gst_parts_alive = 0;
    for (i = 0; i < GST_MAX; i++) {
        struct gstruct *gs = &gstructs[i];
        if (gs->st == 1)
            gst_alive++;
        for (int p = 0; p < gs->nparts; p++)
            if (gs->parts[p].st == 1)
                gst_parts_alive++;
    }
    flak_update();                  /* scripted AA flak bursts            */
#ifdef FLYOVER_W0_STAGE
    }
#endif
    if (invuln > 0)
        invuln--;
    if (hit_t > 0)
        hit_t--;
    if (fire_timer > 0)
        fire_timer--;
#if A2_SPRITES
    if (a2_muzzle > 0)
        a2_muzzle--;
#endif

    if (pad & BTN_RIGHT)
        px_fp += sd->speed_fp;
    if (pad & BTN_LEFT)
        px_fp -= sd->speed_fp;
    if (pad & BTN_DOWN)
        py_fp += sd->speed_fp;
    if (pad & BTN_UP)
        py_fp -= sd->speed_fp;
    if (px_fp < 0)
        px_fp = 0;
    else if (px_fp > ((SCREEN_W - PLAYER_W) << 4))
        px_fp = (SCREEN_W - PLAYER_W) << 4;
    if (py_fp < ((HUD_H + 2) << 4))
        py_fp = (HUD_H + 2) << 4;
    else if (py_fp > ((SCREEN_H - PLAYER_H) << 4))
        py_fp = (SCREEN_H - PLAYER_H) << 4;
    px = px_fp >> 4;
    py = py_fp >> 4;
#if A2_SPRITES
    a2_bank = (pad & BTN_LEFT) ? -1 : ((pad & BTN_RIGHT) ? 1 : 0);
#endif

    if ((pad & BTN_A) && fire_timer <= 0)
        fire_bolt();

    /* B: hold to charge (sd->charge_frames), release fires the heavy bolt;
     * a release before full charge counts as a tap, and two taps inside
     * 24 frames set off the bomb. */
    if (b_held) {
        if (charge < sd->charge_frames)
            charge++;
    } else if (b_rel && charge > 0) {
        if (charge >= sd->charge_frames)
            fire_heavy();
        else if (bombs > 0 && frame_no - last_tap <= 24)
            use_bomb();
        else
            last_tap = frame_no;
        charge = 0;
    }

    /* authored level script keyed to dist; old director gated behind
     * filler_on[biome] (off by default) */
#ifdef FLYOVER_W0_STAGE
    if (!w0_stage_active) {
#endif
    level_step();
    if (filler_on[biome] && boss_hp == 0 && --spawn_timer <= 0) {
        spawn_wave();
        spawn_timer = SPAWN_START - SPAWN_STEP * wave;
        if (spawn_timer < SPAWN_MIN)
            spawn_timer = SPAWN_MIN;
    }
#ifdef FLYOVER_W0_STAGE
    }
#endif

    foes_update();
    gobjs_update(step);
    shots_update();
    booms_update();
    drops_update();
    collide();
    /* the boss's hp for --vars: recomputed from the live pool each frame,
     * 0 the frame it dies */
    boss_hp = 0;
    for (i = 0; i < FOE_MAX; i++)
        if (foes[i].hp > 0 && foes[i].kind == FOE_BOSS)
            boss_hp = foes[i].hp;
    if (chain_t > 0) {
        if (--chain_t == 0) {
            chain = 0;
            mult = 1;
        }
    }
    if (chain_flash > 0)
        chain_flash--;
    /* every 3000 raw points refills the bomb store */
    while (raw_score - bomb_mark >= 3000) {
        bombs++;
        bomb_mark += 3000;
    }
    sfx_update();
}

/* --- drawing ------------------------------------------------------------- */

static void draw_ground(void)
{
#ifdef FLYOVER_W0_STAGE
    if (w0_stage_active) {
        w0_draw_ground();
        return;
    }
#endif
    /* Software tilemap: draw the visible 30x18 32px RGBA tiles as one
     * SPRITE_RGBA_BATCH.  scroll grows downward, so each world tile row r
     * sits at screen y = r*32 + scroll (mod the 68-row map); the top
     * partial row is included, which is why 18 rows cover 540px.  Base
     * tiles are opaque so they cover the back buffer like the old layer;
     * the stratosphere's cloud tiles are a second alpha-blended batch. */
    const unsigned int *const *tiles = bg_tile_tables[biome];
    const unsigned char *map = bg_tile_maps[biome];
    const unsigned int *const *cloud_tiles = bg_cloud_tables[biome];
    const unsigned char *cloud_map = bg_cloud_maps[biome];
    int world_h = BG_TILE_ROWS * BG_TILE_TS;
    int sc = scroll % world_h;
    int b = sc / BG_TILE_TS;
    int off = sc - b * BG_TILE_TS;
    int k, c, n;

    for (k = 0; k < BG_VIS_ROWS; k++) {
        int r = (k - 1 - b) % BG_TILE_ROWS;
        int y = off + (k - 1) * BG_TILE_TS;
        if (r < 0)
            r += BG_TILE_ROWS;
        for (c = 0; c < BG_TILE_COLS; c++) {
            struct bg_inst *in = &bg_base_inst[k * BG_TILE_COLS + c];
            unsigned char tid = map[r * BG_TILE_COLS + c];
            in->x = (short)(c * BG_TILE_TS);
            in->y = (short)y;
            in->addr = (unsigned)tiles[tid];
            in->w = (unsigned char)BG_TILE_TS;
            in->h = (unsigned char)BG_TILE_TS;
            in->bank = 0u;
            in->flags = 0u;
            in->alpha = 255u;
        }
    }
    gfx_sprite_rgba_batch(bg_base_inst, BG_TILE_COLS * BG_VIS_ROWS,
                          (int)sizeof(bg_base_inst[0]));

    if (cloud_tiles && cloud_map) {
        n = 0;
        for (k = 0; k < BG_VIS_ROWS; k++) {
            int r = (k - 1 - b) % BG_TILE_ROWS;
            int y = off + (k - 1) * BG_TILE_TS;
            if (r < 0)
                r += BG_TILE_ROWS;
            for (c = 0; c < BG_TILE_COLS; c++) {
                unsigned char cid = cloud_map[r * BG_TILE_COLS + c];
                struct bg_inst *in;
                if (cid == 0u)
                    continue;
                in = &bg_cloud_inst[n++];
                in->x = (short)(c * BG_TILE_TS);
                in->y = (short)y;
                in->addr = (unsigned)cloud_tiles[cid - 1u];
                in->w = (unsigned char)BG_TILE_TS;
                in->h = (unsigned char)BG_TILE_TS;
                in->bank = 0u;
                in->flags = 0u;
                in->alpha = 255u;
            }
        }
        gfx_sprite_rgba_batch(bg_cloud_inst, n,
                              (int)sizeof(bg_cloud_inst[0]));
    }
}

/* Ground objects are drawn from rects for now (every palette bank is
 * taken): a steel turret on a dark base with a barrel toward you, a
 * barn with a red roof. Rubble is a dark scar. They sit above the
 * terrain and under everything that flies. */
static void draw_gobjs(void)
{
    int i;
    for (i = 0; i < GOBJ_MAX; i++) {
        struct gobj *g = &gobjs[i];
        int w, h;
        if (g->st == 0)
            continue;
        w = go_w[g->kind];
        h = go_h[g->kind];
        if (g->st == 2) {
            arcade1_rect(g->x + 4, g->y + 8, w - 8, h - 16, c_go[4]);
            arcade1_rect(g->x + 12, g->y + 16, w - 24, h - 32, c_go[0]);
        }
#if A2_SPRITES
        else {
            a2_draw_gobj(g->kind, g->x, g->y, g->fire);
        }
#else
        else if (g->kind == GO_TURRET) {
            arcade1_rect(g->x, g->y, w, h, c_go[0]);
            arcade1_rect(g->x + 6, g->y + 6, w - 12, h - 12, c_go[1]);
            arcade1_rect(g->x + w / 2 - 4, g->y + h / 2, 8, h / 2 + 4, c_go[0]);
            if (g->fire <= 24 && altitude && g->y + h + 8 <= SCREEN_H)
                arcade1_rect(g->x + w / 2 - 10, g->y + h + 4, 20, 4, c_warn);
        } else {
            arcade1_rect(g->x, g->y, w, h, c_go[2]);
            arcade1_rect(g->x + 4, g->y + 4, w - 8, h / 2 - 4, c_go[3]);
            arcade1_rect(g->x + 10, g->y + h - 18, 12, 12, c_go[5]);
            arcade1_rect(g->x + w - 22, g->y + h - 18, 12, 12, c_go[5]);
        }
#endif
    }
}

static void draw_hud(void)
{
    unsigned alt_col = (alt_flash > 0 && ((alt_flash >> 2) & 1))
                           ? c_title
                           : (altitude ? c_warn : c_sub);
    unsigned mul_col = (chain_flash > 0 && ((chain_flash >> 2) & 1))
                           ? 0xFFFFu
                           : (mult > 1 ? c_score : c_sub);
    arcade1_rect(0, 0, SCREEN_W, HUD_H, c_hud);
    text_draw(8, 8, "SCORE", 0xFFFFu);
    text_u32(92, 8, (unsigned)score, 6, c_score);
    text_draw(192, 8, "X", mul_col);
    text_u32(208, 8, (unsigned)mult, 1, mul_col);
    if (chain > 0) {
        int cw = (chain_t * 132) / CHAIN_T;
        arcade1_rect(92, 26, 132, 4, c_edge);
        arcade1_rect(92, 26, cw, 4, chain_t < 30 ? c_warn : c_score);
    }
    text_draw(236, 8, "LIVES", 0xFFFFu);
    text_u32(324, 8, (unsigned)lives, 1, c_lives);
    text_draw(356, 8, "WAVE", 0xFFFFu);
    text_u32(428, 8, (unsigned)wave, 2, c_score);
    text_draw(476, 8, "BOMB", 0xFFFFu);
    text_u32(548, 8, (unsigned)bombs, 2, c_score);
    text_draw(596, 8, "HP", 0xFFFFu);          /* the hull bar */
    {
        int i;
        for (i = 0; i < sd->hull; i++)
            arcade1_rect(636 + i * 24, 8, 20, 16,
                         i < hp ? (hp == 1 ? c_warn : c_hp) : c_edge);
    }
    text_draw(816, 8, "ALT", 0xFFFFu);
    text_u32(872, 8, (unsigned)alt, 4, alt_col);
    /* the boss's health bar while it lives, scaled to the hp it entered
     * with (boss_max) so the bar never rescales mid-fight */
    if (state == 1 && boss_hp > 0 && boss_max > 0) {
        int w = (boss_hp * 336) / boss_max;
        arcade1_rect(312, HUD_H + 4, 336, 6, c_edge);
        arcade1_rect(312, HUD_H + 4, w, 6, c_warn);
    }
}

static void draw_title(void)
{
    arcade1_rect(280, 176, 400, 192, c_panel);
    arcade1_rect(280, 176, 400, 2, c_edge);
    arcade1_rect(280, 366, 400, 2, c_edge);
    text_draw(424, 200, "FLYOVER", c_title);           /* 7 * 8 = 56  */
    text_draw(392, 248, "PRESS START", c_sub);         /* 11 * 8 = 88 */
    text_draw(344, 296, "D-PAD FLY  A FIRE", c_sub);   /* 17 * 8 = 136 */
}

static void draw_select(void)
{
    int spd_bar = (sd->speed_fp + 15) >> 4;   /* 4, 3, 2 -> 2..4 */
    int i;
    arcade1_rect(240, 136, 480, 272, c_panel);
    arcade1_rect(240, 136, 480, 2, c_edge);
    arcade1_rect(240, 406, 480, 2, c_edge);
    text_draw(376, 160, "SELECT SHIP", c_title);
    text_draw(296, 200, "<", c_sub);
    text_draw(408, 200, sd->name, c_score);
    text_draw(648, 200, ">", c_sub);
    text_draw(288, 248, "SPD", 0xFFFFu);
    for (i = 0; i < 5; i++)
        arcade1_rect(400 + i * 36, 248, 28, 16, i < spd_bar ? c_lives : c_edge);
    text_draw(288, 280, "HULL", 0xFFFFu);
    for (i = 0; i < 6; i++)
        arcade1_rect(400 + i * 36, 280, 28, 16, i < sd->hull ? c_hp : c_edge);
    text_draw(288, 312, "SPREAD", 0xFFFFu);
    for (i = 0; i < 5; i++)
        arcade1_rect(400 + i * 36, 312, 28, 16,
                     i < sd->spread_bar ? c_score : c_edge);
    text_draw(320, 364, "A/START TO FLY", c_sub);
}

/* The game-over summary (card 11.4). Accuracy is `hits_landed / shots`
 * — bolts that connected out of bolts fired; `hits_taken` is the mirror
 * stat (what got through to you). The hi-score has no persistence to
 * write to (RAM is volatile), so it is labelled as the session's. */
static void draw_gameover(void)
{
    unsigned acc = shots ? (unsigned)(hits_landed * 100 / shots) : 0u;

    arcade1_rect(208, 72, 544, 400, c_panel);
    arcade1_rect(208, 72, 544, 2, c_edge);
    arcade1_rect(208, 470, 544, 2, c_edge);
    text_draw(408, 96, "GAME OVER", c_title);           /* 9 * 8 = 72 */

    text_draw(256, 152, "SCORE", 0xFFFFu);
    text_u32(368, 152, (unsigned)score, 6, c_score);
    text_draw(256, 188, "BEST", 0xFFFFu);
    text_u32(368, 188, (unsigned)hi_score, 6, c_score);
    text_draw(480, 188, "THIS SESSION", c_sub);          /* 12 * 8 = 96 */

    text_draw(256, 236, "WAVE", 0xFFFFu);
    text_u32(368, 236, (unsigned)wave, 3, c_lives);
    text_draw(528, 236, "KILLS", 0xFFFFu);
    text_u32(640, 236, (unsigned)kills, 4, c_lives);

    text_draw(256, 272, "SHOTS", 0xFFFFu);
    text_u32(368, 272, (unsigned)shots, 4, c_sub);
    text_draw(528, 272, "LANDED", 0xFFFFu);
    text_u32(640, 272, (unsigned)hits_landed, 4, c_sub);

    text_draw(256, 308, "ACCURACY", 0xFFFFu);           /* 8 * 8 = 64 */
    text_u32(400, 308, acc, 3, c_score);
    text_draw(448, 308, "%", c_score);
    text_draw(256, 344, "HITS TAKEN", 0xFFFFu);         /* 11 * 8 = 88 */
    text_u32(456, 344, (unsigned)hits_taken, 3, c_warn);

    text_draw(392, 392, "PRESS START", c_sub);          /* 11 * 8 = 88 */
}

/* The pause banner (card 11.4): a window over the frozen world. */
static void draw_pause(void)
{
    arcade1_rect(280, 192, 400, 144, c_panel);
    arcade1_rect(280, 192, 400, 2, c_edge);
    arcade1_rect(280, 334, 400, 2, c_edge);
    text_draw(432, 216, "PAUSED", c_title);             /* 6 * 8 = 48 */
    text_draw(384, 264, "START RESUME", c_sub);         /* 12 * 8 = 96 */
    text_draw(360, 296, "B QUIT TO TITLE", c_sub);      /* 15 * 8 = 120 */
}

static void draw(void)
{
    int i;

    draw_ground();
    draw_gobjs();
    gstructs_draw();

    /* flak burst flash: red flash at ground level where flak fires */
    if (flak_active) {
        arcade1_rect(flak_x0, HUD_H + band_h + 8, flak_x1 - flak_x0, 4,
                     arcade1_rgb(0x40, 0x08, 0x08));
    }

    /* Enemy art is nose-up (like the player); flag 2 flips Y so diving
     * foes face down toward the player. Paths that climb (loop/ambush)
     * flip back nose-up so they never fly board-first. */
    for (i = 0; i < FOE_MAX; i++) {
        struct foe *f = &foes[i];
        if (f->hp <= 0)
            continue;
#if A2_SPRITES
        a2_foe_draw(f);
#else
        {
            const sprite4_ref *r = foe_ref(f->kind);
            unsigned fl = (f->vy < 0) ? 0u : 2u;
            if (f->kind == 0)
                gfx_sprite_rgba(f->x - SHIP8_003_W / 2, f->y - SHIP8_003_H / 2,
                            ship8_003_rgba, SHIP8_003_W, SHIP8_003_H, fl);
            else if (f->kind == 1)
                gfx_sprite_rgba(f->x - SHIP8_008_W / 2, f->y - SHIP8_008_H / 2,
                            ship8_008_rgba, SHIP8_008_W, SHIP8_008_H, fl);
            else if (f->kind == 2)
                gfx_sprite_rgba(f->x - SHIP8_009_W / 2, f->y - SHIP8_009_H / 2,
                            ship8_009_rgba, SHIP8_009_W, SHIP8_009_H, fl);
            else if (f->kind == 3)
                gfx_sprite_rgba(f->x - SHIP8_010_W / 2, f->y - SHIP8_010_H / 2,
                            ship8_010_rgba, SHIP8_010_W, SHIP8_010_H, fl);
            else if (f->kind == 4)
                gfx_sprite_rgba(f->x - SHIP8_011_W / 2, f->y - SHIP8_011_H / 2,
                            ship8_011_rgba, SHIP8_011_W, SHIP8_011_H, fl);
            else if (f->kind == 5)
                gfx_sprite_rgba(f->x - SHIP8_012_W / 2, f->y - SHIP8_012_H / 2,
                            ship8_012_rgba, SHIP8_012_W, SHIP8_012_H, fl);
            else if (f->kind == 6)
                gfx_sprite_rgba(f->x - SHIP8_014_W / 2, f->y - SHIP8_014_H / 2,
                            ship8_014_rgba, SHIP8_014_W, SHIP8_014_H, fl);
            else if (f->kind == 7)
                gfx_sprite_rgba(f->x - SHIP8_015_W / 2, f->y - SHIP8_015_H / 2,
                            ship8_015_rgba, SHIP8_015_W, SHIP8_015_H, fl);
            else if (f->kind == 8)
                gfx_sprite_rgba(f->x - SHIP8_016_W / 2, f->y - SHIP8_016_H / 2,
                            ship8_016_rgba, SHIP8_016_W, SHIP8_016_H, fl);
            else if (f->kind == 9)
                gfx_sprite_rgba(f->x - SHIP8_013_W / 2, f->y - SHIP8_013_H / 2,
                            ship8_013_rgba, SHIP8_013_W, SHIP8_013_H, fl);
            else
                asset_sprite4(r, f->x, f->y, f->vy < 0 ? 2u : 0u);
        }
#endif
        /* The tell: a gun foe marks itself for the last 0.4 s before it
         * shoots (fire counts down to 0 only when a shot is coming —
         * divers and darts never decrement it, a diving sentry parks it
         * at 400 — so this range means "firing next"). */
        {
            int eh = 0, ew = 0;
            foe_box(f->kind, 0, 0, 0, 0, &ew, &eh);
            if (ew != 0 && f->fire > 0 && f->fire <= 24 &&
                f->y + eh + 6 <= SCREEN_H)
                arcade1_rect(f->x + ew / 2 - 10, f->y + eh + 2, 20, 4,
                             c_warn);
        }
    }

#if A2_SPRITES
    for (i = 0; i < SH_MAX; i++) {
        struct shot *s = &shs[i];
        if (s->age < 0)
            continue;
        a2_draw_shot(s);
    }
    for (i = 0; i < PICK_MAX; i++) {
        struct drop *d = &drops[i];
        if (d->age < 0)
            continue;
        a2_draw_drop(d);
    }
#else
    for (i = 0; i < SH_MAX; i++) {
        struct shot *s = &shs[i];
        if (s->age < 0)
            continue;
        if (s->team == 0 && s->dmg > 1) {
            /* the heavy bolt reads as one long streak */
            int f = (s->age / 4) % BOLT_FRAMES;
            gfx_sprite8(s->x - 28, s->y - 28, bolt_cyan_frames[f],
                        BOLT_CYAN_W, BOLT_CYAN_H, 3u, 0u);
            gfx_sprite8(s->x - 28, s->y + 12 - 28, bolt_cyan_frames[f],
                        BOLT_CYAN_W, BOLT_CYAN_H, 3u, 0u);
        } else if (s->team == 0)
            gfx_sprite8(s->x - 28, s->y - 28,
                        bolt_cyan_frames[(s->age / 4) % BOLT_FRAMES],
                        BOLT_CYAN_W, BOLT_CYAN_H, 3u, 0u);
        else
            gfx_sprite8(s->x - 28, s->y - 28,
                        needle_cyan_frames[(s->age / 4) % NEEDLE_FRAMES],
                        NEEDLE_CYAN_W, NEEDLE_CYAN_H, 0u, 0u);
    }

    for (i = 0; i < PICK_MAX; i++) {            /* P green, S cyan, B orange */
        struct drop *d = &drops[i];
        if (d->age < 0)
            continue;
        gfx_sprite8(d->x, d->y,
                    drop_frame(d->kind, (frame_no / 4) % drop_frames(d->kind)),
                    64, 64, 15u, 0u);
    }
#endif

    /* two looks for two kinds of grace: a scratch (hit_t) flickers fast,
     * every 2 frames; a respawn or a shield break blinks slowly, every 8 */
#if A2_SPRITES
    if (state == 0 || state == 3 ||
        (state == 1 && (!invuln ||
                        (((invuln >> (hit_t > 0 ? 1 : 3)) & 1) == 0)))) {
        int cx = px + PLAYER_W / 2;
        int cy = py + PLAYER_H / 2;
        int first = a2_bank < 0 ? SPR_ID_SHIP_PLAYER_BANK_L_F1 :
                    a2_bank > 0 ? SPR_ID_SHIP_PLAYER_BANK_R_F1 :
                                  SPR_ID_SHIP_PLAYER_BANK_C_F1;
        a2_draw_center_shadow(SPR_ID_SHIP_PLAYER_SHADOW, cx, cy, 0);
        a2_draw_center(first + ((frame_no / 6) & 1), cx, cy, 0);
        if (a2_muzzle > 0) {
            int mf = (6 - a2_muzzle) / 2;
            if (mf > 2)
                mf = 2;
            a2_draw_center(SPR_ID_FX_MUZZLE_F0 + mf, cx, py - 4, 0);
        }
    }
#else
    if (state == 0 || state == 3 ||
        (state == 1 && (!invuln ||
                        (((invuln >> (hit_t > 0 ? 1 : 3)) & 1) == 0))))
        gfx_sprite_rgba(px + PLAYER_W / 2 - SHIP8_007_W / 2,
                    py + PLAYER_H - SHIP8_007_H,
                    ship8_007_rgba, SHIP8_007_W, SHIP8_007_H, 0u);
#endif

    /* the hit's feedback — only for a non-fatal hit (a death has its big
     * blast): a red ring that widens off the hull for 16 frames, and a
     * red frame round the playfield for the first 6. The attract takes
     * hits too, so everything except the summary screen shows it. */
    if (state != 2 && hit_t > HIT_INVULN - 16) {
        int m = 4 + (HIT_INVULN - hit_t);          /* 4..34 px, growing */
        arcade1_rect(px - m, py - m, PLAYER_W + 2 * m, 4, c_warn);
        arcade1_rect(px - m, py + PLAYER_H + m - 4, PLAYER_W + 2 * m, 4,
                     c_warn);
        arcade1_rect(px - m, py - m, 4, PLAYER_H + 2 * m, c_warn);
        arcade1_rect(px + PLAYER_W + m - 4, py - m, 4, PLAYER_H + 2 * m,
                     c_warn);
    }
    if (state != 2 && hit_t > HIT_INVULN - 6) {
        arcade1_rect(0, HUD_H, SCREEN_W, 6, c_warn);
        arcade1_rect(0, SCREEN_H - 6, SCREEN_W, 6, c_warn);
        arcade1_rect(0, HUD_H, 6, SCREEN_H - HUD_H, c_warn);
        arcade1_rect(SCREEN_W - 6, HUD_H, 6, SCREEN_H - HUD_H, c_warn);
    }

    /* the shield: a cyan ring round the hull while one hit is buffered */
    if (state != 2 && shield) {
        arcade1_rect(px - 4, py - 4, PLAYER_W + 8, 2, c_shield);
        arcade1_rect(px - 4, py + PLAYER_H + 2, PLAYER_W + 8, 2, c_shield);
        arcade1_rect(px - 4, py - 4, 2, PLAYER_H + 8, c_shield);
        arcade1_rect(px + PLAYER_W + 2, py - 4, 2, PLAYER_H + 8, c_shield);
    }

    /* the charge meter: a bar over the hull, yellow and full at ready */
    if (state != 2 && charge > 0) {
        int by = py - 10, bx = px + PLAYER_W / 2 - 18;
        int fill = (charge * 32) / sd->charge_frames;
        if (by < HUD_H + 2)                 /* never hide it under the HUD */
            by = py + PLAYER_H + 6;
        if (by + 4 <= SCREEN_H) {
            arcade1_rect(bx, by, 36, 4, c_edge);
            arcade1_rect(bx, by, 4 + fill * 2, 4,
                         charge >= sd->charge_frames ? c_score : c_sub);
        }
    }

    for (i = 0; i < BOOM_MAX; i++) {
        struct boom *b = &booms[i];
        if (b->age < 0)
            continue;
#if A2_SPRITES
        a2_draw_boom(b);
#else
        if (b->big) {
            int f = b->age / 3;
            if (f >= BOOM_BIG_FRAMES)
                f = BOOM_BIG_FRAMES - 1;
            gfx_sprite8(b->x - 32, b->y - 32, boom_big_frames[f],
                        BOOM_BIG_W, BOOM_BIG_H, 5u, 0u);
        } else {
            int f = b->age / 2;
            if (f >= BOOM_SMALL_FRAMES)
                f = BOOM_SMALL_FRAMES - 1;
            gfx_sprite8(b->x - 16, b->y - 16, boom_small_frames[f],
                        BOOM_SMALL_W, BOOM_SMALL_H, 5u, 0u);
        }
#endif
    }

    draw_hud();
#ifdef FLYOVER_W0_STAGE
    if (w0_stage_active)
        w0_draw_overlay();
#endif
    if (state == 0)
        draw_title();
    else if (state == 2)
        draw_gameover();
    else if (state == 3)
        draw_select();
    else if (paused)
        draw_pause();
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
