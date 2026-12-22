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
    unsigned short a;
    short          x;
    short          b;          /* signed: EV_STRUCT y can be negative (-40) */
};

static const struct ev level[] = {
    /* === SECTION 1: STRATOSPHERE -> SKY (dist 0..43200) ================= */
    /* Opening lull: no foe for the first 1200 px */
    {     0, EV_BANNER, 1,   0,   0 },
    {   200, EV_BEAT,   0,   0,   0 },

    /* Ramp 1 (1200..6000) */
    {  1200, EV_PIECE,  PIECE_WALL,    400,  160 },
    {  2400, EV_PIECE,  PIECE_RAIN,     160, 720 },
    {  3600, EV_PIECE,  PIECE_SWEEP,     0,  80 },
    {  4800, EV_PIECE,  PIECE_SILENCE, 440,   2 },

    /* Peak 1 (6000..10800) */
    {  6000, EV_BEAT,   0,   0,   0 },
    {  6000, EV_PIECE,  PIECE_PINCER,   60,   2 },
    {  7400, EV_PIECE,  PIECE_SWARM,   400,   6 },
    {  8800, EV_PIECE,  PIECE_MIRROR,  440,   1 },
    { 10000, EV_PIECE,  PIECE_SILENCE, 320,   2 },

    /* Ramp 2 (10800..16800) */
    { 11200, EV_BEAT,   0,   0,   0 },
    { 11200, EV_PIECE,  PIECE_NEST,    400,   3 },
    { 12800, EV_PIECE,  PIECE_WALL,    240,  152 },
    { 14400, EV_PIECE,  PIECE_SWEEP,     1,  120 },
    { 15600, EV_PIECE,  PIECE_SILENCE, 560,   2 },

    /* Peak 2 (16800..22800) */
    { 16800, EV_BEAT,   0,   0,   0 },
    { 16800, EV_PIECE,  PIECE_CURTAIN, 360,   2 },
    { 18400, EV_PIECE,  PIECE_RAIN,    760,  160 },
    { 20000, EV_PIECE,  PIECE_PINCER,   90,   3 },
    { 21200, EV_PIECE,  PIECE_SILENCE, 440,   3 },
    { 21800, EV_PIECE,  PIECE_AMBUSH,  480,   3 },

    /* Ramp 3 (22800..28800) */
    { 22800, EV_BEAT,   0,   0,   0 },
    { 22800, EV_PIECE,  PIECE_SWARM,   440,   8 },
    { 24400, EV_PIECE,  PIECE_NEST,    360,   4 },
    { 26000, EV_PIECE,  PIECE_MIRROR,  400,   1 },
    { 27200, EV_PIECE,  PIECE_SILENCE, 400,   2 },

    /* Peak 3 (28800..36000) */
    { 28800, EV_BEAT,   0,   0,   0 },
    { 28800, EV_PIECE,  PIECE_WALL,    600,  144 },
    { 30400, EV_PIECE,  PIECE_CURTAIN, 320,   2 },
    { 32000, EV_PIECE,  PIECE_SWEEP,     0,  100 },
    { 33600, EV_PIECE,  PIECE_PINCER,   80,   3 },
    { 34800, EV_PIECE,  PIECE_SILENCE, 480,   3 },

    /* Pre-boss push & Section 1 Mid-Boss (36000..43200) */
    { 36000, EV_BEAT,   0,   0,   0 },
    { 36000, EV_PIECE,  PIECE_RAIN,    200,  760 },
    { 37600, EV_PIECE,  PIECE_NEST,    440,   4 },
    { 39200, EV_PIECE,  PIECE_SWARM,   360,   8 },
    { 40800, EV_PIECE,  PIECE_SILENCE, 440,   3 },
    { 42000, EV_BEAT,   0,   0,   0 },
    { 42000, EV_BOSS,   1,   0,   0 },

    /* === SECTION 2 STUB: FARMLAND (dist 43200..52800) ================== */
    { 43200, EV_BANNER, 2,   0,   0 },
    { 43600, EV_BEAT,   0,   0,   0 },
    { 43600, EV_GROUND, 1, 280,   0 },
    { 44400, EV_STRUCT, GST_AIRSTRIP, 200, -80 },
    { 44400, EV_PIECE,  PIECE_COLUMN_G, 240,  3 },
    { 45200, EV_FLAK,   180, 440,   60 },   /* AA flak over the airstrip */
    { 47000, EV_STRUCT, GST_BRIDGE,     320, -80 },
    { 46000, EV_PIECE,  PIECE_PINCER,    72,  2 },
    { 47600, EV_PIECE,  PIECE_CURTAIN,  400,  2 },
    { 49200, EV_PIECE,  PIECE_SILENCE,  440,  3 },
    { 50400, EV_BEAT,   0,   0,   0 },
    { 50400, EV_BOSS,   2,   0,   0 },

    /* === SECTION 3 STUB: FOREST (dist 52800..62400) ==================== */
    { 52800, EV_BANNER, 3,   0,   0 },
    { 53200, EV_BEAT,   0,   0,   0 },
    { 53200, EV_GROUND, 0, 560,   0 },
    { 54000, EV_PIECE,  PIECE_NEST,     400,  3 },
    { 54400, EV_STRUCT, GST_RADAR_BNK,  240, -80 },
    { 54800, EV_FLAK,   120, 360,   60 },   /* AA flak over radar */
    { 55600, EV_PIECE,  PIECE_SWEEP,      1,  96 },
    { 57000, EV_STRUCT, GST_CONVOY,     160, -80 },
    { 57200, EV_PIECE,  PIECE_MIRROR,   440,   1 },
    { 57400, EV_FLAK,   480, 760,   60 },  /* AA flak over convoy route */
    { 58800, EV_PIECE,  PIECE_SILENCE,  440,  3 },
    { 60000, EV_BEAT,   0,   0,   0 },
    { 60000, EV_BOSS,   3,   0,   0 },
};

#define LEVEL_N ((int)(sizeof(level) / sizeof(level[0])))

#endif /* FLYOVER_LEVEL_H */
