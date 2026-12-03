/* prng_harness.c -- M5.5: execute the spec'd PRNG's op script in C.
 *
 * The seeds (SEEDS) and the script (OPS) mirror tools/gen_prng.py
 * literally -- one authority per file, two implementations. The
 * harness prints {"seeds": [...], "runs": [{seed, out}]} on stdout and
 * tests/test_m55_gen.py deep-compares it against BOTH
 * tests/prng_vectors.json (the recorded vectors) and a Python walk of
 * the same OPS: header == JSON == Python, so the three can never
 * drift apart. Build: make -C c prng-harness (SAN=1 for the _san
 * binary). */
#include <inttypes.h>
#include <stdio.h>

#include "gen/prng.h"

/* tools/gen_prng.py: SEEDS = [0, 1, -1, 42, 4093, 65537] */
static const int64_t SEEDS[] = {0, 1, -1, 42, 4093, 65537};
#define NSEEDS ((int)(sizeof SEEDS / sizeof SEEDS[0]))

/* tools/gen_prng.py: OPS, in order --
 *   16x next, 4x below(2), 4x below(7), 6x below(100),
 *   4x randint(3, 17), 4x choice(5), 4x shuffle(5), 4x flip,
 *   6x roll60                                               (52 ops)
 * k: 0 = next, 1 = below(a), 2 = randint(a, b), 3 = choice(a)
 *    (below(a)), 4 = shuffle(a), 5 = flip, 6 = roll60. */
typedef struct {
    int k;
    int64_t a, b;
} hop;
static const hop OPS[] = {
    {0, 0, 0}, {0, 0, 0}, {0, 0, 0}, {0, 0, 0}, {0, 0, 0}, {0, 0, 0},
    {0, 0, 0}, {0, 0, 0}, {0, 0, 0}, {0, 0, 0}, {0, 0, 0}, {0, 0, 0},
    {0, 0, 0}, {0, 0, 0}, {0, 0, 0}, {0, 0, 0},
    {1, 2, 0}, {1, 2, 0}, {1, 2, 0}, {1, 2, 0},
    {1, 7, 0}, {1, 7, 0}, {1, 7, 0}, {1, 7, 0},
    {1, 100, 0}, {1, 100, 0}, {1, 100, 0},
    {1, 100, 0}, {1, 100, 0}, {1, 100, 0},
    {2, 3, 17}, {2, 3, 17}, {2, 3, 17}, {2, 3, 17},
    {3, 5, 0}, {3, 5, 0}, {3, 5, 0}, {3, 5, 0},
    {4, 5, 0}, {4, 5, 0}, {4, 5, 0}, {4, 5, 0},
    {5, 0, 0}, {5, 0, 0}, {5, 0, 0}, {5, 0, 0},
    {6, 0, 0}, {6, 0, 0}, {6, 0, 0},
    {6, 0, 0}, {6, 0, 0}, {6, 0, 0},
};
#define NOPS ((int)(sizeof OPS / sizeof OPS[0]))

int main(void) {
    printf("{\"seeds\":[");
    for (int s = 0; s < NSEEDS; s++)
        printf("%s%" PRId64, s ? "," : "", SEEDS[s]);
    printf("],\"runs\":[");
    for (int s = 0; s < NSEEDS; s++) {
        af_prng p;
        af_prng_seed(&p, SEEDS[s]);
        printf("%s{\"seed\":%" PRId64 ",\"out\":[", s ? "," : "", SEEDS[s]);
        for (int o = 0; o < NOPS; o++) {
            const hop *h = &OPS[o];
            printf("%s", o ? "," : "");
            switch (h->k) {
            case 0: /* uint64 as a decimal STRING: JSON has no u64 and
                    * the vectors file must stay int64-safe for the
                    * M4.1 corpus contract (see tools/gen_prng.py). */
                printf("\"%" PRIu64 "\"", af_prng_next(&p));
                break;
            case 1:
                printf("%" PRIu64, af_prng_below(&p, (uint64_t)h->a));
                break;
            case 2:
                printf("%" PRId64, af_prng_randint(&p, h->a, h->b));
                break;
            case 3: /* choice(n) == below(n): the caller indexes */
                printf("%" PRIu64, af_prng_below(&p, (uint64_t)h->a));
                break;
            case 4: {
                int64_t xs[16] = {0,  1,  2,  3,  4,  5,  6,  7,
                                  8,  9,  10, 11, 12, 13, 14, 15};
                af_prng_shuffle(&p, xs, (size_t)h->a, sizeof *xs);
                putchar('[');
                for (int64_t x = 0; x < h->a; x++)
                    printf("%s%" PRId64, x ? "," : "", xs[x]);
                putchar(']');
                break;
            }
            case 5:
                fputs(af_prng_flip(&p) ? "true" : "false", stdout);
                break;
            default:
                fputs(af_prng_roll60(&p) ? "true" : "false", stdout);
                break;
            }
        }
        printf("]}");
    }
    printf("]}\n");
    return 0;
}
