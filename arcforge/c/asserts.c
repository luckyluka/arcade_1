/* asserts.c -- the oracle's run_tests (M4.3), arcforge_ref.py:2014.
 *
 * Three separate contracts have to hold at once:
 *
 *   ROWS   -- {"assert", "status", "observed", "expected"} in that order,
 *             one per assertion naming a KNOWN kind; an unknown kind
 *             produces neither a row nor a diagnostic (the oracle's elif
 *             chain simply falls through).
 *   DIAGS  -- E_TEST_FAILED per failed row at "/tests/<i>", then the four
 *             implicit checks in the oracle's order: palette budget,
 *             clipping, minimum feature size, feature occlusion.
 *   RAISES -- a required field that is absent is the oracle's KeyError, a
 *             value of the wrong shape its TypeError, an empty px/pts list
 *             its ValueError. All of them end the run with -1, which the
 *             command turns into exit 1 with an EMPTY stdout.
 *
 * Floats appear only where the oracle itself uses them -- the two ratio
 * assertions (silhouette_area, cell_fill) -- and only to be rounded:
 * round(x, 4) is printf("%.4f") followed by a parse back (round-half-even
 * on the exact binary value, which is what Python's round and glibc's
 * printf both do), and dump_json prints a float with "%.4f" again, so the
 * rounded double serialises back to the oracle's text. No float touches a
 * decision here or anywhere in the raster (arcforge AGENTS rule 4).
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "asserts.h"
#include "json.h"
#include "raster.h"
#include "validate.h"

/* ---- helpers ------------------------------------------------------------ */

/* obj/arr setters that free the node on failure: the C tool's ownership
 * rule is that these take the value only on success. */
static int put(af_json *o, const char *k, af_json *v) {
    if (!o || !v) return -1;
    if (af_json_obj_put(o, k, v)) {
        af_json_free(v);
        return -1;
    }
    return 0;
}

static int push1(af_json *a, af_json *v) {
    if (!a || !v) return -1;
    if (af_json_arr_push(a, v)) {
        af_json_free(v);
        return -1;
    }
    return 0;
}

/* [x, y] -- the observed value of anchor_inside_canvas. */
static int push_pair(af_json *a, int64_t x, int64_t y) {
    af_json *p = af_json_arr();
    af_json *xv = af_json_int(x);
    af_json *yv = af_json_int(y);
    if (!p || !xv || !yv) {
        af_json_free(p);
        af_json_free(xv);
        af_json_free(yv);
        return -1;
    }
    if (push1(p, xv)) {
        af_json_free(p);
        return -1;
    }
    if (push1(p, yv)) {
        af_json_free(p);
        return -1;
    }
    return push1(a, p);
}

/* a // b with Python's floor semantics (b > 0). */
static int64_t fdiv(int64_t a, int64_t b) {
    int64_t q = a / b;
    if ((a % b) != 0 && a < 0) q--;
    return q;
}

/* round(x, 4): printf("%.4f") then parse it back. */
static double round4(double x) {
    char b[64];
    snprintf(b, sizeof b, "%.4f", x);
    return strtod(b, NULL);
}

/* null-safe string equality (the grid's part is NULL for an outline). */
static int se(const char *a, const char *b) {
    return a == b || (a && b && strcmp(a, b) == 0);
}

/* The oracle's numeric comparison operands: a field the schema pins to a
 * number. Anything else is Python's TypeError -> the caller raises. */
static int num_of(const af_json *v, double *out) {
    if (v && v->type == AF_JSON_INT) {
        *out = (double)v->i;
        return 0;
    }
    if (v && v->type == AF_JSON_FLOAT) {
        *out = v->d;
        return 0;
    }
    if (v && v->type == AF_JSON_BOOL) {
        *out = v->b ? 1 : 0;
        return 0;
    }
    return -1;
}

/* t.get(key, default) for a numeric field: absent -> `dflt` (an int in the
 * oracle, hence the exact integers 0 and 1 below). */
static int num_or(const af_json *t, const char *key, double dflt,
                  double *out) {
    const af_json *v = af_json_get(t, key);
    if (!v) {
        *out = dflt;
        return 0;
    }
    return num_of(v, out);
}

static const af_json *str_or_null(const af_json *t, const char *key) {
    const af_json *v = af_json_get(t, key);
    return v && v->type == AF_JSON_STRING ? v : NULL;
}

/* ---- frame groups: name groups in first-seen order ----------------------
 * The oracle's renders dict is built with setdefault in entries order, so
 * groups come out first-seen and each group's frames keep their order --
 * exactly what the M4.2 frame hashing already relies on. */
typedef struct {
    size_t *first; /* index of each group's first frame */
    size_t ng;
} grps;

static int groups_build(const af_renders *r, grps *g) {
    g->first = (size_t *)malloc((r->nframes ? r->nframes : 1) *
                                sizeof *g->first);
    if (!g->first) return -1;
    g->ng = 0;
    for (size_t k = 0; k < r->nframes; k++) {
        int seen = 0;
        for (size_t i = 0; i < g->ng && !seen; i++)
            if (!strcmp(r->frames[g->first[i]].name, r->frames[k].name))
                seen = 1;
        if (!seen) g->first[g->ng++] = k;
    }
    return 0;
}

/* ---- the palette: {(ramp, tone)} over every frame ----------------------- */

typedef struct {
    const char *ramp, *tone;
} col;

typedef struct {
    col *v;
    size_t n, cap;
    int bad;
} colset;

static int colset_add(colset *s, const char *ramp, const char *tone) {
    for (size_t i = 0; i < s->n; i++)
        if (se(s->v[i].ramp, ramp) && se(s->v[i].tone, tone)) return 0;
    if (s->n == s->cap) {
        size_t nc = s->cap ? s->cap * 2 : 32;
        col *nv = (col *)realloc(s->v, nc * sizeof *nv);
        if (!nv) return -1;
        s->v = nv;
        s->cap = nc;
    }
    s->v[s->n].ramp = ramp;
    s->v[s->n].tone = tone;
    s->n++;
    return 0;
}

static void cb_color(void *ctx, int64_t x, int64_t y, const af_pix *v) {
    (void)x;
    (void)y;
    colset *s = (colset *)ctx;
    if (!s->bad && colset_add(s, v->ramp, v->tone)) s->bad = 1;
}

static int collect_colors(const af_renders *r, colset *s) {
    memset(s, 0, sizeof *s);
    for (size_t k = 0; k < r->nframes && !s->bad; k++)
        af_grid_walk(&r->frames[k].grid, cb_color, s);
    if (s->bad) {
        free(s->v);
        memset(s, 0, sizeof *s);
        return -1;
    }
    return 0;
}

/* ---- (seq, part) sets: the occlusion check ----------------------------- */

typedef struct {
    int64_t seq;
    const char *part; /* borrowed from the IR; NULL == JSON null */
} sp;

typedef struct {
    sp *v;
    size_t n, cap;
} spset;

static int sp_has(const spset *s, int64_t seq, const char *part) {
    for (size_t i = 0; i < s->n; i++)
        if (s->v[i].seq == seq && se(s->v[i].part, part)) return 1;
    return 0;
}

static int sp_add(spset *s, int64_t seq, const char *part) {
    if (sp_has(s, seq, part)) return 0;
    if (s->n == s->cap) {
        size_t nc = s->cap ? s->cap * 2 : 16;
        sp *nv = (sp *)realloc(s->v, nc * sizeof *nv);
        if (!nv) return -1;
        s->v = nv;
        s->cap = nc;
    }
    s->v[s->n].seq = seq;
    s->v[s->n].part = part;
    s->n++;
    return 0;
}

static void spset_free(spset *s) {
    free(s->v);
    s->v = NULL;
    s->n = s->cap = 0;
}

typedef struct {
    spset *s;
    int bad;
} spctx;

static void cb_seen(void *ctx, int64_t x, int64_t y, const af_pix *v) {
    (void)x;
    (void)y;
    spctx *c = (spctx *)ctx;
    if (!c->bad && sp_add(c->s, v->seq, v->part)) c->bad = 1;
}

/* one feature name and its (seq, part) pairs */
typedef struct {
    const char *name; /* borrowed from the drawable's src */
    spset set;
} feat;

/* ---- bbox_margin's scan ------------------------------------------------- */

typedef struct {
    int64_t W, H, m;
    size_t n;
} bbox;

static void cb_bbox(void *ctx, int64_t x, int64_t y, const af_pix *v) {
    (void)v;
    bbox *b = (bbox *)ctx;
    int64_t d = x < y ? x : y;
    int64_t e = b->W - 1 - x;
    int64_t f = b->H - 1 - y;
    if (e < d) d = e;
    if (f < d) d = f;
    if (!b->n || d < b->m) b->m = d;
    b->n++;
}

/* ---- centre of mass / orphan pixels ------------------------------------ */

typedef struct {
    int64_t sx, sy, n;
} com;

static void cb_com(void *ctx, int64_t x, int64_t y, const af_pix *v) {
    (void)v;
    com *c = (com *)ctx;
    c->sx += x;
    c->sy += y;
    c->n++;
}

typedef struct {
    const af_gmap *g;
    int64_t n;
} orph;

static void cb_orph(void *ctx, int64_t x, int64_t y, const af_pix *v) {
    (void)v;
    orph *o = (orph *)ctx;
    if (!af_grid_has(o->g, x + 1, y) && !af_grid_has(o->g, x - 1, y) &&
        !af_grid_has(o->g, x, y + 1) && !af_grid_has(o->g, x, y - 1))
        o->n++;
}

/* ---- res(): one result row (+ its diagnostic when it failed) ------------ */

typedef struct {
    af_json *results;
    af_json *diags;
} tctx;

/* Takes ownership of `observed` and `expected`; NULL means the oracle's
 * Python None, which the row serialises as null and the diagnostic
 * omits (D() drops a None value). */
static int res(tctx *c, size_t i, const af_json *t, int ok,
               af_json *observed, af_json *expected, const char *msg) {
    const af_json *a = t ? af_json_get(t, "assert") : NULL;
    af_json *row = NULL, *as = NULL, *st = NULL, *ro = NULL, *re = NULL;
    int rc = -1;

    if (a && a->type == AF_JSON_STRING) {
        row = af_json_obj();
        as = af_json_clone(a);
        st = af_json_str(ok ? "PASS" : "FAIL");
        ro = observed ? af_json_clone(observed) : af_json_null();
        re = expected ? af_json_clone(expected) : af_json_null();
        if (row && as && st && ro && re) {
            int bad = 0;
            if (put(row, "assert", as)) bad = 1;
            as = NULL;
            if (!bad && put(row, "status", st)) bad = 1;
            st = NULL;
            if (!bad && put(row, "observed", ro)) bad = 1;
            ro = NULL;
            if (!bad && put(row, "expected", re)) bad = 1;
            re = NULL;
            if (!bad && push1(c->results, row)) bad = 1;
            if (!bad) {
                row = NULL;
                rc = 0;
            }
        }
    }
    af_json_free(row);
    af_json_free(as);
    af_json_free(st);
    af_json_free(ro);
    af_json_free(re);

    if (rc == 0 && !ok) {
        char p[64];
        char automatic[320];
        snprintf(p, sizeof p, "/tests/%zu", i);
        if (!msg) {
            snprintf(automatic, sizeof automatic, "assertion '%s' failed",
                     a->s);
            msg = automatic;
        }
        af_json *d = af_diag("E_TEST_FAILED", p, msg,
                             observed ? af_json_clone(observed) : NULL,
                             expected ? af_json_clone(expected) : NULL,
                             NULL, NULL);
        if (!d || push1(c->diags, d)) {
            af_json_free(d);
            rc = -1;
        }
    }
    af_json_free(observed);
    af_json_free(expected);
    return rc;
}

/* ---- the run ----------------------------------------------------------- */

/* Every pool of compiled shapes the assertions walk: the base list plus
 * each frame state's list (the oracle's `[ir["drawables"]] +
 * list(states.values())`). Returns -1 on a KeyError. */
static int each_shape(const af_json *ir, int (*cb)(void *, const af_json *),
                      void *ctx) {
    const af_json *ds = af_json_get(ir, "drawables");
    if (!ds || ds->type != AF_JSON_ARRAY) return -1;
    for (size_t i = 0; i < ds->n; i++)
        if (cb(ctx, ds->items[i])) return -1;
    /* the oracle's `list(states.values())`: the C IR stores the same maps
     * as an array of {params, swap, drawables} objects */
    const af_json *states = af_json_get(ir, "states");
    if (states && states->type == AF_JSON_ARRAY) {
        for (size_t i = 0; i < states->n; i++) {
            const af_json *st = states->items[i];
            const af_json *sd = st && st->type == AF_JSON_OBJECT
                                    ? af_json_get(st, "drawables")
                                    : NULL;
            if (!sd || sd->type != AF_JSON_ARRAY) continue;
            for (size_t k = 0; k < sd->n; k++)
                if (cb(ctx, sd->items[k])) return -1;
        }
    }
    return 0;
}

typedef struct {
    int64_t obs;
    int have;
} minfeat;

static int mf_cb(void *ctx, const af_json *d) {
    minfeat *m = (minfeat *)ctx;
    int64_t w, h;
    if (af_shape_extent(d, &w, &h)) return -1;
    if (w && h) {
        int64_t v = w < h ? w : h;
        if (!m->have || v < m->obs) {
            m->obs = v;
            m->have = 1;
        }
    }
    return 0;
}

int af_run_tests(const af_json *ir, const af_renders *r,
                 af_json **results_out, af_json **diags_out) {
    *results_out = NULL;
    *diags_out = NULL;
    if (!ir || ir->type != AF_JSON_OBJECT || !r) return -1;

    const af_json *asset = af_json_get(ir, "asset");
    const af_json *wn = af_json_get(ir, "W");
    const af_json *hn = af_json_get(ir, "H");
    if (!asset || asset->type != AF_JSON_OBJECT || !wn ||
        wn->type != AF_JSON_INT || !hn || hn->type != AF_JSON_INT)
        return -1;
    const int64_t W = wn->i, H = hn->i;
    const double area = (double)W * (double)H;

    const af_json *tests = af_json_get(asset, "tests");
    if (tests && tests->type != AF_JSON_ARRAY) return -1;
    const size_t ntests = tests ? tests->n : 0;

    af_json *results = af_json_arr();
    af_json *diags = af_json_arr();
    if (!results || !diags) {
        af_json_free(results);
        af_json_free(diags);
        return -1;
    }
    tctx c;
    c.results = results;
    c.diags = diags;

    grps g;
    if (groups_build(r, &g)) {
        af_json_free(results);
        af_json_free(diags);
        return -1;
    }
    colset cols;
    if (collect_colors(r, &cols)) {
        free(g.first);
        af_json_free(results);
        af_json_free(diags);
        return -1;
    }

    int rc = 0;

    for (size_t i = 0; i < ntests && rc == 0; i++) {
        const af_json *t = tests->items[i];
        if (!t || t->type != AF_JSON_OBJECT) {
            rc = -1;
            break;
        }
        const af_json *an = af_json_get(t, "assert");
        if (!an) {
            rc = -1; /* KeyError */
            break;
        }
        if (an->type != AF_JSON_STRING) continue; /* matches no kind */
        const char *a = an->s;

        if (!strcmp(a, "dimensions")) {
            af_json *obs = af_json_arr();
            if (!obs) {
                rc = -1;
                break;
            }
            if (push1(obs, af_json_int(W)) || push1(obs, af_json_int(H))) {
                af_json_free(obs);
                rc = -1;
                break;
            }
            af_json *ex = af_json_clone(af_json_get(t, "expected"));
            rc = res(&c, i, t, af_json_equal(obs, ex), obs, ex, NULL);

        } else if (!strcmp(a, "palette_size")) {
            const af_json *mx = af_json_get(t, "max");
            double mxv;
            if (!mx || num_of(mx, &mxv)) {
                rc = -1;
                break;
            }
            char nb[64], eb[80];
            af_num4(mx, nb, sizeof nb);
            snprintf(eb, sizeof eb, "<= %s", nb);
            rc = res(&c, i, t, (double)cols.n <= mxv, af_json_int((int64_t)cols.n),
                     af_json_str(eb), NULL);

        } else if (!strcmp(a, "feature_present")) {
            const af_json *rn = str_or_null(t, "recipe");
            const af_json *feats = af_json_get(ir, "features");
            if (!rn || !feats || feats->type != AF_JSON_ARRAY) {
                rc = -1;
                break;
            }
            int ok = 0;
            for (size_t k = 0; k < feats->n && !ok; k++)
                ok = feats->items[k]->type == AF_JSON_STRING &&
                     !strcmp(feats->items[k]->s, rn->s);
            char eb[600], mb[700];
            snprintf(eb, sizeof eb, "contains %s", rn->s);
            snprintf(mb, sizeof mb,
                     "feature '%s' is not in the compiled asset", rn->s);
            rc = res(&c, i, t, ok, af_json_clone(feats), af_json_str(eb), mb);

        } else if (!strcmp(a, "silhouette_area")) {
            double mnv, mxv;
            if (num_or(t, "min", 0, &mnv) || num_or(t, "max", 1, &mxv) ||
                area == 0) {
                rc = -1;
                break;
            }
            double frac = (double)af_grid_n(&r->frames[0].grid) / area;
            char b1[64], b2[64], eb[160];
            const af_json *mn = af_json_get(t, "min");
            const af_json *mx = af_json_get(t, "max");
            if (mn) af_num4(mn, b1, sizeof b1);
            else snprintf(b1, sizeof b1, "0");
            if (mx) af_num4(mx, b2, sizeof b2);
            else snprintf(b2, sizeof b2, "1");
            snprintf(eb, sizeof eb, "%s..%s", b1, b2);
            rc = res(&c, i, t, mnv <= frac && frac <= mxv,
                     af_json_float(round4(frac)), af_json_str(eb), NULL);

        } else if (!strcmp(a, "bbox_margin")) {
            double mnv;
            if (num_or(t, "min", 0, &mnv)) {
                rc = -1;
                break;
            }
            bbox bb;
            bb.W = W;
            bb.H = H;
            bb.m = 0;
            bb.n = 0;
            for (size_t k = 0; k < r->nframes; k++)
                af_grid_walk(&r->frames[k].grid, cb_bbox, &bb);
            if (!bb.n) {
                rc = -1; /* min() of an empty sequence */
                break;
            }
            char b1[64], eb[80];
            const af_json *mn = af_json_get(t, "min");
            if (mn) af_num4(mn, b1, sizeof b1);
            else snprintf(b1, sizeof b1, "0");
            snprintf(eb, sizeof eb, ">= %s", b1);
            rc = res(&c, i, t, (double)bb.m >= mnv, af_json_int(bb.m),
                     af_json_str(eb),
                     "opaque pixels come closer to the canvas edge than "
                     "allowed (outline included)");

        } else if (!strcmp(a, "anchor_inside_canvas") ||
                   !strcmp(a, "baseline_stable")) {
            const af_json *anchors = af_json_get(ir, "anchors");
            if (!anchors || anchors->type != AF_JSON_OBJECT) {
                rc = -1;
                break;
            }
            const af_json *ak = af_json_get(t, "anchor");
            const af_json *an = ak && ak->type == AF_JSON_STRING
                                    ? af_json_get(anchors, ak->s)
                                    : NULL;
            if (!an) {
                af_json *ex = af_sorted_strs(anchors);
                if (!ex) {
                    rc = -1;
                    break;
                }
                rc = res(&c, i, t, 0, af_json_clone(ak), ex, "unknown anchor");
                continue;
            }
            const af_json *part = str_or_null(an, "part");
            const af_json *at = af_json_get(an, "at");
            int64_t ax, ay;
            if (!part || !at || at->type != AF_JSON_ARRAY || at->n < 2 ||
                at->items[0]->type != AF_JSON_INT ||
                at->items[1]->type != AF_JSON_INT) {
                rc = -1;
                break;
            }
            ax = at->items[0]->i;
            ay = at->items[1]->i;

            if (!strcmp(a, "anchor_inside_canvas")) {
                int ok = 1, bad = 0;
                af_json *obs = af_json_arr();
                if (!obs) {
                    rc = -1;
                    break;
                }
                for (size_t k = 0; k < r->nframes; k++) {
                    int64_t ox, oy;
                    if (af_part_offset(r->frames[k].offsets, part->s, &ox,
                                       &oy)) {
                        bad = 1;
                        break;
                    }
                    int64_t x = ax + ox, y = ay + oy;
                    if (!(x >= 0 && x < W && y >= 0 && y < H)) ok = 0;
                    if (k == 0 && push_pair(obs, x, y)) {
                        bad = 1;
                        break;
                    }
                }
                if (bad) {
                    af_json_free(obs);
                    rc = -1;
                    break;
                }
                rc = res(&c, i, t, ok, obs,
                         af_json_str("inside canvas in every frame"), NULL);
            } else {
                /* baseline_stable: the anchor's y across every frame */
                double mxv;
                const af_json *mx = af_json_get(t, "max");
                int bad = 0, have = 0;
                int64_t lo = 0, hi = 0;
                if (!mx || num_of(mx, &mxv)) {
                    rc = -1;
                    break;
                }
                for (size_t k = 0; k < r->nframes && !bad; k++) {
                    int64_t ox, oy;
                    if (af_part_offset(r->frames[k].offsets, part->s, &ox,
                                       &oy)) {
                        bad = 1;
                        break;
                    }
                    int64_t y = ay + oy;
                    if (!have) {
                        lo = hi = y;
                        have = 1;
                    } else {
                        if (y < lo) lo = y;
                        if (y > hi) hi = y;
                    }
                }
                if (bad || !have) {
                    rc = -1;
                    break;
                }
                int64_t spread = hi - lo;
                char nb[64], mb[400], eb[80];
                af_num4(mx, nb, sizeof nb);
                snprintf(eb, sizeof eb, "<= %s", nb);
                snprintf(mb, sizeof mb,
                         "anchor '%s' floats %lldpx between frames (feet "
                         "must not float)",
                         ak && ak->type == AF_JSON_STRING ? ak->s : "None",
                         (long long)spread);
                rc = res(&c, i, t, (double)spread <= mxv,
                         af_json_int(spread), af_json_str(eb), mb);
            }

        } else if (!strcmp(a, "root_stable")) {
            const af_json *mx = af_json_get(t, "max");
            double mxv;
            int64_t disp = 0;
            int bad = 0;
            if (!mx || num_of(mx, &mxv)) {
                rc = -1;
                break;
            }
            for (size_t k = 0; k < r->nframes && !bad; k++) {
                int64_t ox, oy;
                if (af_part_offset(r->frames[k].offsets, "root", &ox, &oy)) {
                    bad = 1;
                    break;
                }
                int64_t ax = ox < 0 ? -ox : ox;
                int64_t ay = oy < 0 ? -oy : oy;
                if (ax > disp) disp = ax;
                if (ay > disp) disp = ay;
            }
            if (bad) {
                rc = -1;
                break;
            }
            char nb[64], eb[80];
            af_num4(mx, nb, sizeof nb);
            snprintf(eb, sizeof eb, "<= %s", nb);
            rc = res(&c, i, t, (double)disp <= mxv, af_json_int(disp),
                     af_json_str(eb), NULL);

        } else if (!strcmp(a, "frame_count")) {
            const af_json *mx = af_json_get(t, "max");
            double mxv;
            int64_t n = 0;
            if (!mx || num_of(mx, &mxv)) {
                rc = -1;
                break;
            }
            for (size_t k = 0; k < r->nframes; k++)
                if (strcmp(r->frames[k].name, "base") != 0) n++;
            char nb[64], eb[80];
            af_num4(mx, nb, sizeof nb);
            snprintf(eb, sizeof eb, "<= %s", nb);
            rc = res(&c, i, t, (double)n <= mxv, af_json_int(n),
                     af_json_str(eb), NULL);

        } else if (!strcmp(a, "pivot_stable")) {
            const af_json *anchors = af_json_get(ir, "anchors");
            const af_json *mx = af_json_get(t, "max");
            double mxv;
            int64_t disp = 0;
            int bad = 0;
            if (!anchors || anchors->type != AF_JSON_OBJECT || !mx ||
                num_of(mx, &mxv)) {
                rc = -1;
                break;
            }
            const af_json *org = af_json_get(anchors, "origin");
            if (!org) {
                af_json *ex = af_sorted_strs(anchors);
                if (!ex) {
                    rc = -1;
                    break;
                }
                rc = res(&c, i, t, 0, af_json_str("origin"), ex,
                         "no 'origin' anchor");
                continue;
            }
            const af_json *part = str_or_null(org, "part");
            const af_json *at = af_json_get(org, "at");
            int64_t bx, by;
            if (!part || !at || at->type != AF_JSON_ARRAY || at->n < 2 ||
                at->items[0]->type != AF_JSON_INT ||
                at->items[1]->type != AF_JSON_INT) {
                rc = -1;
                break;
            }
            bx = at->items[0]->i;
            by = at->items[1]->i;
            for (size_t k = 0; k < r->nframes && !bad; k++) {
                int64_t ox, oy;
                if (af_part_offset(r->frames[k].offsets, part->s, &ox, &oy)) {
                    bad = 1;
                    break;
                }
                int64_t px = bx + ox, py = by + oy;
                int64_t dx = px - bx, dy = py - by;
                if (dx < 0) dx = -dx;
                if (dy < 0) dy = -dy;
                if (dx > disp) disp = dx;
                if (dy > disp) disp = dy;
            }
            if (bad) {
                rc = -1;
                break;
            }
            char nb[64], eb[80];
            af_num4(mx, nb, sizeof nb);
            snprintf(eb, sizeof eb, "<= %s", nb);
            rc = res(&c, i, t, (double)disp <= mxv, af_json_int(disp),
                     af_json_str(eb),
                     "the origin anchor drifts from its base-frame position");

        } else if (!strcmp(a, "min_feature")) {
            const af_json *mn = af_json_get(t, "min");
            double mnv;
            minfeat mf;
            mf.obs = 0;
            mf.have = 0;
            if (!mn || num_of(mn, &mnv) || each_shape(ir, mf_cb, &mf)) {
                rc = -1;
                break;
            }
            if (!mf.have) mf.obs = 0;
            char nb[64], eb[96];
            af_num4(mn, nb, sizeof nb);
            /* the ROW's expected is bare ">= 2" (the "px on both axes"
             * suffix belongs only to W_FEATURE_TOO_SMALL's diagnostic) */
            snprintf(eb, sizeof eb, ">= %s", nb);
            rc = res(&c, i, t, (double)mf.obs >= mnv, af_json_int(mf.obs),
                     af_json_str(eb),
                     "a compiled shape is thinner than the minimum (all "
                     "shapes count: the 'detail' marker is documentation-"
                     "only)");

        } else if (!strcmp(a, "cell_fill")) {
            double mnv, mxv;
            if (num_or(t, "min", 0, &mnv) || num_or(t, "max", 1, &mxv) ||
                area == 0) {
                rc = -1;
                break;
            }
            double lo = 0, hi = 0;
            for (size_t k = 0; k < r->nframes; k++) {
                double v = (double)af_grid_n(&r->frames[k].grid) / area;
                if (k == 0 || v < lo) lo = v;
                if (k == 0 || v > hi) hi = v;
            }
            lo = round4(lo);
            hi = round4(hi);
            char b1[64], b2[64], eb[160];
            const af_json *mn = af_json_get(t, "min");
            const af_json *mx = af_json_get(t, "max");
            if (mn) af_num4(mn, b1, sizeof b1);
            else snprintf(b1, sizeof b1, "0");
            if (mx) af_num4(mx, b2, sizeof b2);
            else snprintf(b2, sizeof b2, "1");
            snprintf(eb, sizeof eb, "%s..%s", b1, b2);
            af_json *obs = af_json_arr();
            if (!obs || push1(obs, af_json_float(lo)) ||
                push1(obs, af_json_float(hi))) {
                af_json_free(obs);
                rc = -1;
                break;
            }
            rc = res(&c, i, t, lo >= mnv && hi <= mxv, obs, af_json_str(eb),
                     "cell opacity ratio outside the declared band");

        } else if (!strcmp(a, "seamless")) {
            const af_json *axes = af_json_get(t, "axes");
            const af_json *style = af_json_get(ir, "style");
            const af_json *outline = style ? af_json_get(style, "outline")
                                           : NULL;
            const af_json *olr = outline ? af_json_get(outline, "ramp") : NULL;
            if (!axes || axes->type != AF_JSON_ARRAY || !style ||
                !outline || !olr) {
                rc = -1;
                break;
            }
            int has_x = 0, has_y = 0;
            for (size_t k = 0; k < axes->n; k++) {
                const af_json *v = axes->items[k];
                if (v && v->type == AF_JSON_STRING) {
                    if (!strcmp(v->s, "x")) has_x = 1;
                    if (!strcmp(v->s, "y")) has_y = 1;
                }
            }
            const char *olr_s = olr->type == AF_JSON_STRING ? olr->s : NULL;
            int64_t violations = 0;
            for (size_t k = 0; k < r->nframes; k++) {
                const af_gmap *g = &r->frames[k].grid;
                af_pix p;
                if (has_x)
                    for (int64_t y = 0; y < H; y++) {
                        if (!af_grid_lookup(g, 0, y, &p)) violations++;
                        else if (olr_s && se(p.ramp, olr_s)) violations++;
                        if (!af_grid_lookup(g, W - 1, y, &p)) violations++;
                        else if (olr_s && se(p.ramp, olr_s)) violations++;
                    }
                if (has_y)
                    for (int64_t x = 0; x < W; x++) {
                        if (!af_grid_lookup(g, x, 0, &p)) violations++;
                        else if (olr_s && se(p.ramp, olr_s)) violations++;
                        if (!af_grid_lookup(g, x, H - 1, &p)) violations++;
                        else if (olr_s && se(p.ramp, olr_s)) violations++;
                    }
            }
            rc = res(&c, i, t, violations == 0, af_json_int(violations),
                     af_json_str("0"),
                     "tileable borders carry transparent or outline pixels");

        } else if (!strcmp(a, "jitter_max")) {
            const af_json *mx = af_json_get(t, "max");
            double mxv;
            int64_t worst = 0;
            int bad = 0;
            if (!mx || num_of(mx, &mxv)) {
                rc = -1;
                break;
            }
            for (size_t gi = 0; gi < g.ng && !bad; gi++) {
                const char *nm = r->frames[g.first[gi]].name;
                if (!strcmp(nm, "base")) continue;
                size_t cnt = 0;
                for (size_t k = 0; k < r->nframes; k++)
                    if (!strcmp(r->frames[k].name, nm)) cnt++;
                int64_t *xy = (int64_t *)malloc((cnt ? cnt : 1) * 2 *
                                                sizeof *xy);
                size_t nc = 0;
                if (!xy) {
                    bad = 1;
                    break;
                }
                for (size_t k = 0; k < r->nframes; k++) {
                    if (strcmp(r->frames[k].name, nm)) continue;
                    com cm;
                    cm.sx = cm.sy = cm.n = 0;
                    af_grid_walk(&r->frames[k].grid, cb_com, &cm);
                    if (cm.n) {
                        xy[2 * nc] = fdiv(cm.sx, cm.n);
                        xy[2 * nc + 1] = fdiv(cm.sy, cm.n);
                        nc++;
                    }
                }
                for (size_t k = 1; k < nc; k++) {
                    int64_t dx = xy[2 * k] - xy[2 * (k - 1)];
                    int64_t dy = xy[2 * k + 1] - xy[2 * (k - 1) + 1];
                    if (dx < 0) dx = -dx;
                    if (dy < 0) dy = -dy;
                    if (dx > worst) worst = dx;
                    if (dy > worst) worst = dy;
                }
                free(xy);
            }
            if (bad) {
                rc = -1;
                break;
            }
            char nb[64], eb[80];
            af_num4(mx, nb, sizeof nb);
            snprintf(eb, sizeof eb, "<= %s", nb);
            rc = res(&c, i, t, (double)worst <= mxv, af_json_int(worst),
                     af_json_str(eb),
                     "centre of mass jumps between consecutive frames");

        } else if (!strcmp(a, "orphan_pixels")) {
            const af_json *mx = af_json_get(t, "max");
            double mxv;
            int64_t worst = 0;
            char where[400];
            snprintf(where, sizeof where, "None");
            if (!mx || num_of(mx, &mxv)) {
                rc = -1;
                break;
            }
            for (size_t gi = 0; gi < g.ng; gi++) {
                const char *nm = r->frames[g.first[gi]].name;
                size_t fi = 0;
                for (size_t k = 0; k < r->nframes; k++) {
                    if (strcmp(r->frames[k].name, nm)) continue;
                    orph o;
                    o.g = &r->frames[k].grid;
                    o.n = 0;
                    af_grid_walk(&r->frames[k].grid, cb_orph, &o);
                    if (o.n > worst) {
                        worst = o.n;
                        snprintf(where, sizeof where, "('%s', %zu)", nm, fi);
                    }
                    fi++;
                }
            }
            char nb[64], eb[80], mb[512];
            af_num4(mx, nb, sizeof nb);
            snprintf(eb, sizeof eb, "<= %s", nb);
            snprintf(mb, sizeof mb, "isolated single pixel(s) in frame %s",
                     where);
            rc = res(&c, i, t, (double)worst <= mxv, af_json_int(worst),
                     af_json_str(eb), mb);
        }
        /* an unknown kind: no row, no diagnostic (the oracle's fall-through) */
    }

    /* ---- implicit checks, always on ------------------------------------ */
    const af_json *style = af_json_get(ir, "style");
    const af_json *max_colors = style ? af_json_get(style, "max_colors")
                                      : NULL;
    double mcv;
    if (rc == 0 && (!style || !max_colors || num_of(max_colors, &mcv)))
        rc = -1;

    if (rc == 0 && (double)cols.n > mcv) {
        char nb[64], eb[80];
        af_num4(max_colors, nb, sizeof nb);
        snprintf(eb, sizeof eb, "<= %s", nb);
        af_json *d = af_diag("E_PALETTE_BUDGET", "/style_pack",
                             "palette budget exceeded",
                             af_json_int((int64_t)cols.n), af_json_str(eb),
                             NULL, NULL);
        if (!d || push1(diags, d)) {
            af_json_free(d);
            rc = -1;
        }
    }

    if (rc == 0) {
        const af_json *cp = af_json_get(ir, "clip_policy");
        int is_error = !cp || (cp->type == AF_JSON_STRING &&
                               !strcmp(cp->s, "error"));
        for (size_t gi = 0; gi < g.ng && rc == 0; gi++) {
            const char *nm = r->frames[g.first[gi]].name;
            size_t n = 0;
            for (size_t k = 0; k < r->nframes; k++) {
                if (strcmp(r->frames[k].name, nm)) continue;
                const af_frame *f = &r->frames[k];
                if (f->clipped) {
                    char p[512], m[320];
                    if (!strcmp(nm, "base")) snprintf(p, sizeof p, "/");
                    else snprintf(p, sizeof p, "/animations/%s/%zu", nm, n);
                    af_json *d;
                    if (is_error) {
                        snprintf(m, sizeof m,
                                 "%lld pixel(s) fall outside the canvas and "
                                 "clip_policy is 'error'",
                                 (long long)f->clipped);
                        d = af_diag("E_CLIPPED", p, m,
                                    af_json_int(f->clipped),
                                    af_json_str("0"), NULL, NULL);
                    } else {
                        snprintf(m, sizeof m,
                                 "%lld pixel(s) fall outside the canvas and "
                                 "were clipped",
                                 (long long)f->clipped);
                        d = af_diag("W_CLIPPED", p, m,
                                    af_json_int(f->clipped), NULL, NULL,
                                    NULL);
                        /* severity defaults to "error"; set it back */
                        if (d) {
                            af_json *sv = af_json_str("warning");
                            if (!sv || af_json_obj_set(d, "severity", sv)) {
                                af_json_free(sv);
                                af_json_free(d);
                                d = NULL;
                            }
                        }
                    }
                    if (!d || push1(diags, d)) {
                        af_json_free(d);
                        rc = -1;
                    }
                }
                n++;
            }
        }
    }

    if (rc == 0) {
        const af_json *minf = style ? af_json_get(style, "min_feature_px")
                                    : NULL;
        double mv = 0;
        /* `if minf and minf > 1`: a falsy value skips the check without
         * ever comparing, a truthy non-number is Python's TypeError. */
        int falsy = !minf || minf->type == AF_JSON_NULL ||
                    (minf->type == AF_JSON_BOOL && !minf->b) ||
                    (minf->type == AF_JSON_INT && minf->i == 0) ||
                    (minf->type == AF_JSON_FLOAT && minf->d == 0) ||
                    (minf->type == AF_JSON_STRING && minf->slen == 0);
        if (!falsy && num_of(minf, &mv)) {
            rc = -1;
        } else if (!falsy && mv > 1) {
            const af_json *ds = af_json_get(ir, "drawables");
            if (!ds || ds->type != AF_JSON_ARRAY) {
                rc = -1;
            } else {
                char nb[64];
                af_num4(minf, nb, sizeof nb);
                for (size_t k = 0; k < ds->n && rc == 0; k++) {
                    const af_json *d0 = ds->items[k];
                    int64_t w, h;
                    if (af_shape_extent(d0, &w, &h)) {
                        rc = -1;
                        break;
                    }
                    int64_t m = w < h ? w : h;
                    if ((double)m >= mv) continue;
                    const af_json *src = str_or_null(d0, "src");
                    if (!src) {
                        rc = -1;
                        break;
                    }
                    char kind[700];
                    const char *colon = strchr(src->s, ':');
                    const char *rest = colon ? colon + 1 : "";
                    if (colon) {
                        size_t n = (size_t)(colon - src->s);
                        if (n >= sizeof kind) n = sizeof kind - 1;
                        memcpy(kind, src->s, n);
                        kind[n] = 0;
                    } else {
                        snprintf(kind, sizeof kind, "%s", src->s);
                    }
                    char p[1500], m2[900], eb[160];
                    if (!strcmp(kind, "feature"))
                        snprintf(p, sizeof p, "/features/%s", rest);
                    else
                        snprintf(p, sizeof p, "/%s/%s", kind, rest);
                    snprintf(m2, sizeof m2,
                             "shape of '%s' is %lldx%lldpx, below "
                             "min_feature_px %s",
                             src->s, (long long)w, (long long)h, nb);
                    snprintf(eb, sizeof eb, ">= %spx on both axes", nb);
                    af_json *obs = af_json_arr();
                    if (!obs || push1(obs, af_json_int(w)) ||
                        push1(obs, af_json_int(h))) {
                        af_json_free(obs);
                        rc = -1;
                        break;
                    }
                    af_json *d = af_diag("W_FEATURE_TOO_SMALL", p, m2, obs,
                                         af_json_str(eb), NULL, NULL);
                    if (!d) {
                        rc = -1;
                        break;
                    }
                    af_json *sv = af_json_str("warning");
                    if (!sv || af_json_obj_set(d, "severity", sv)) {
                        af_json_free(sv);
                        af_json_free(d);
                        rc = -1;
                        break;
                    }
                    if (push1(diags, d)) {
                        af_json_free(d);
                        rc = -1;
                    }
                }
            }
        }
    }

    if (rc == 0) {
        const af_json *ds = af_json_get(ir, "drawables");
        feat *feats = NULL;
        size_t nf = 0, capf = 0;
        int bad = 0;
        if (!ds || ds->type != AF_JSON_ARRAY) {
            rc = -1;
        } else {
            for (size_t k = 0; k < ds->n && !bad; k++) {
                const af_json *d0 = ds->items[k];
                const af_json *src = str_or_null(d0, "src");
                if (!src) {
                    rc = -1;
                    bad = 1;
                    break;
                }
                if (strncmp(src->s, "feature:", 8) != 0) continue;
                const char *fname = src->s + 8;
                const af_json *sq = d0 && d0->type == AF_JSON_OBJECT
                                        ? af_json_get(d0, "seq")
                                        : NULL;
                const af_json *pt = d0 && d0->type == AF_JSON_OBJECT
                                        ? af_json_get(d0, "part")
                                        : NULL;
                if (!sq || sq->type != AF_JSON_INT || !pt) {
                    rc = -1;
                    bad = 1;
                    break;
                }
                size_t fi;
                for (fi = 0; fi < nf; fi++)
                    if (!strcmp(feats[fi].name, fname)) break;
                if (fi == nf) {
                    if (nf == capf) {
                        size_t nc = capf ? capf * 2 : 4;
                        feat *nv = (feat *)realloc(feats, nc * sizeof *nv);
                        if (!nv) {
                            bad = 1;
                            rc = -1;
                            break;
                        }
                        feats = nv;
                        capf = nc;
                    }
                    feats[nf].name = fname;
                    memset(&feats[nf].set, 0, sizeof feats[nf].set);
                    nf++;
                }
                const char *ps = pt->type == AF_JSON_STRING ? pt->s : NULL;
                if (sp_add(&feats[fi].set, sq->i, ps)) {
                    bad = 1;
                    rc = -1;
                }
            }

            if (!bad && nf) {
                spset seen;
                spctx sc;
                memset(&seen, 0, sizeof seen);
                sc.s = &seen;
                sc.bad = 0;
                for (size_t k = 0; k < r->nframes && !sc.bad; k++)
                    af_grid_walk(&r->frames[k].grid, cb_seen, &sc);
                if (sc.bad) {
                    rc = -1;
                } else {
                    /* sorted(feat): byte order of the feature names */
                    for (size_t a2 = 1; a2 < nf; a2++) {
                        feat key = feats[a2];
                        size_t j = a2;
                        while (j && strcmp(feats[j - 1].name, key.name) > 0) {
                            feats[j] = feats[j - 1];
                            j--;
                        }
                        feats[j] = key;
                    }
                    for (size_t k = 0; k < nf && rc == 0; k++) {
                        int hit = 0;
                        for (size_t m = 0; m < feats[k].set.n && !hit; m++)
                            hit = sp_has(&seen, feats[k].set.v[m].seq,
                                         feats[k].set.v[m].part);
                        if (hit) continue;
                        char p[900], m2[900];
                        snprintf(p, sizeof p, "/features/%s",
                                 feats[k].name);
                        snprintf(m2, sizeof m2,
                                 "feature '%s' is fully occluded in every "
                                 "frame",
                                 feats[k].name);
                        af_json *d = af_diag("W_OCCLUDED", p, m2, NULL, NULL,
                                             NULL, NULL);
                        if (!d) {
                            rc = -1;
                            break;
                        }
                        af_json *sv = af_json_str("warning");
                        if (!sv || af_json_obj_set(d, "severity", sv)) {
                            af_json_free(sv);
                            af_json_free(d);
                            rc = -1;
                            break;
                        }
                        if (push1(diags, d)) {
                            af_json_free(d);
                            rc = -1;
                        }
                    }
                }
                spset_free(&seen);
            }
            for (size_t k = 0; k < nf; k++) spset_free(&feats[k].set);
            free(feats);
        }
    }

    free(g.first);
    free(cols.v);

    if (rc != 0) {
        af_json_free(results);
        af_json_free(diags);
        return -1;
    }
    *results_out = results;
    *diags_out = diags;
    return 0;
}
