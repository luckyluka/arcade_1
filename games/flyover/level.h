#ifndef FLYOVER_LEVEL_H
#define FLYOVER_LEVEL_H

/* Level script for FLYOVER (card 11.6): authored moments keyed to `dist`.
 * Sorted by `at`; sizeof(struct ev) == 8 bytes (< 12).
 *
 * Ops:
 *   EV_PIECE      a = PIECE_*, x = authored x/dir, b = count/param
 *   EV_GROUND     a = GO_*,    x = authored x,     b = unused
 *   EV_STRUCT     a = GST_*,   x = authored x,     b = authored y
 *   EV_FLAK       a = x0,      x = x1,      b = burst_ms   flak zone
 *   EV_BOSS       a = boss #,  x = 0,              b = 0 (holds until clear)
 *   EV_WAIT_CLEAR a = 0,       x = 0,              b = 0 (holds until clear)
 *   EV_BEAT       a = 0,       x = 0,              b = 0 (increments wave)
 *   EV_BANNER     a = id,      x = 0,              b = 0 (sets banner)
 */

#define EV_PIECE      0
#define EV_GROUND     1
#define EV_STRUCT     6
#define EV_FLAK       7
#define EV_BOSS       2
#define EV_WAIT_CLEAR 3
#define EV_BEAT       4
#define EV_BANNER     5

#define PIECE_WALL     0
#define PIECE_RAIN     1
#define PIECE_PINCER   2
#define PIECE_SWEEP    3
#define PIECE_NEST     4
#define PIECE_CURTAIN  5
#define PIECE_MIRROR   6
#define PIECE_COLUMN_G 7
#define PIECE_SILENCE  8
#define PIECE_SWARM    9
#define PIECE_AMBUSH   10
#define PIECE_COUNT    11

/* Ground structure kinds (EV_STRUCT, a = GST_*) */
#define GST_AIRSTRIP   0   /* runway: parked fighters take off if not shot */
#define GST_BRIDGE     1   /* flank turrets + core; core death → chain     */
#define GST_RADAR_BNK  2   /* radar speeds nearby turrets; snipe it first  */
#define GST_CONVOY     3   /* 3 moving armored cars; lead your shots       */
#define GST_KINDS      4

struct ev {
    unsigned short at;
    unsigned char  op;
    unsigned char  a;
    short          x;
    short          b;          /* signed: EV_STRUCT y can be negative (-40) */
};

static const struct ev level[] = {
    /* === SECTION 1: STRATOSPHERE -> SKY (dist 0..21600) ================= */
    /* Opening lull: no foe for the first 600 px */
    {     0, EV_BANNER, 1,   0,   0 },
    {   100, EV_BEAT,   0,   0,   0 },

    /* Ramp 1 (600..3000) */
    {   600, EV_PIECE,  PIECE_WALL,    200,  80 },
    {  1200, EV_PIECE,  PIECE_RAIN,     80, 360 },
    {  1800, EV_PIECE,  PIECE_SWEEP,     0,  40 },
    {  2400, EV_PIECE,  PIECE_SILENCE, 220,   2 },

    /* Peak 1 (3000..5400) */
    {  3000, EV_BEAT,   0,   0,   0 },
    {  3000, EV_PIECE,  PIECE_PINCER,   30,   2 },
    {  3700, EV_PIECE,  PIECE_SWARM,   200,   6 },
    {  4400, EV_PIECE,  PIECE_MIRROR,  220,   1 },
    {  5000, EV_PIECE,  PIECE_SILENCE, 160,   2 },

    /* Ramp 2 (5400..8400) */
    {  5600, EV_BEAT,   0,   0,   0 },
    {  5600, EV_PIECE,  PIECE_NEST,    200,   3 },
    {  6400, EV_PIECE,  PIECE_WALL,    120,  76 },
    {  7200, EV_PIECE,  PIECE_SWEEP,     1,  60 },
    {  7800, EV_PIECE,  PIECE_SILENCE, 280,   2 },

    /* Peak 2 (8400..11400) */
    {  8400, EV_BEAT,   0,   0,   0 },
    {  8400, EV_PIECE,  PIECE_CURTAIN, 180,   2 },
    {  9200, EV_PIECE,  PIECE_RAIN,    380,  80 },
    { 10000, EV_PIECE,  PIECE_PINCER,   45,   3 },
    { 10600, EV_PIECE,  PIECE_SILENCE, 220,   3 },
    { 10900, EV_PIECE,  PIECE_AMBUSH,  240,   3 },

    /* Ramp 3 (11400..14400) */
    { 11400, EV_BEAT,   0,   0,   0 },
    { 11400, EV_PIECE,  PIECE_SWARM,   220,   8 },
    { 12200, EV_PIECE,  PIECE_NEST,    180,   4 },
    { 13000, EV_PIECE,  PIECE_MIRROR,  200,   1 },
    { 13600, EV_PIECE,  PIECE_SILENCE, 200,   2 },

    /* Peak 3 (14400..18000) */
    { 14400, EV_BEAT,   0,   0,   0 },
    { 14400, EV_PIECE,  PIECE_WALL,    300,  72 },
    { 15200, EV_PIECE,  PIECE_CURTAIN, 160,   2 },
    { 16000, EV_PIECE,  PIECE_SWEEP,     0,  50 },
    { 16800, EV_PIECE,  PIECE_PINCER,   40,   3 },
    { 17400, EV_PIECE,  PIECE_SILENCE, 240,   3 },

    /* Pre-boss push & Section 1 Mid-Boss (18000..21600) */
    { 18000, EV_BEAT,   0,   0,   0 },
    { 18000, EV_PIECE,  PIECE_RAIN,    100, 380 },
    { 18800, EV_PIECE,  PIECE_NEST,    220,   4 },
    { 19600, EV_PIECE,  PIECE_SWARM,   180,   8 },
    { 20400, EV_PIECE,  PIECE_SILENCE, 220,   3 },
    { 21000, EV_BEAT,   0,   0,   0 },
    { 21000, EV_BOSS,   1,   0,   0 },

    /* === SECTION 2 STUB: FARMLAND (dist 21600..26400) ================== */
    { 21600, EV_BANNER, 2,   0,   0 },
    { 21800, EV_BEAT,   0,   0,   0 },
    { 21800, EV_GROUND, 1, 140,   0 },
    { 22200, EV_STRUCT, GST_AIRSTRIP, 100, -40 },
    { 22200, EV_PIECE,  PIECE_COLUMN_G, 120,  3 },
    { 22600, EV_FLAK,   90, 220,   60 },   /* AA flak over the airstrip */
    { 23500, EV_STRUCT, GST_BRIDGE,     160, -40 },
    { 23000, EV_PIECE,  PIECE_PINCER,    36,  2 },
    { 23800, EV_PIECE,  PIECE_CURTAIN,  200,  2 },
    { 24600, EV_PIECE,  PIECE_SILENCE,  220,  3 },
    { 25200, EV_BEAT,   0,   0,   0 },
    { 25200, EV_BOSS,   2,   0,   0 },

    /* === SECTION 3 STUB: FOREST (dist 26400..31200) ==================== */
    { 26400, EV_BANNER, 3,   0,   0 },
    { 26600, EV_BEAT,   0,   0,   0 },
    { 26600, EV_GROUND, 0, 280,   0 },
    { 27000, EV_PIECE,  PIECE_NEST,     200,  3 },
    { 27200, EV_STRUCT, GST_RADAR_BNK, 120, -40 },
    { 27400, EV_FLAK,   60, 180,   60 },   /* AA flak over radar */
    { 27800, EV_PIECE,  PIECE_SWEEP,      1, 48 },
    { 28500, EV_STRUCT, GST_CONVOY,     80, -40 },
    { 28600, EV_PIECE,  PIECE_MIRROR,   220,  1 },
    { 28700, EV_FLAK,   240, 380,   60 },  /* AA flak over convoy route */
    { 29400, EV_PIECE,  PIECE_SILENCE,  220,  3 },
    { 30000, EV_BEAT,   0,   0,   0 },
    { 30000, EV_BOSS,   3,   0,   0 },
};

#define LEVEL_N ((int)(sizeof(level) / sizeof(level[0])))

#endif /* FLYOVER_LEVEL_H */
