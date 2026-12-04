/* cmd.c -- the rest of the `arcforge` CLI (M4.3).
 *
 * list and describe are pure registry views (no compilation, no
 * raster): they project load_registry() exactly as cmd_list /
 * cmd_describe do, so the projection and the key order are the
 * contract. golden / test / render / lint follow.
 *
 * Ownership notes match the rest of the C tool: af_json_obj_put and
 * af_json_arr_push take a node only on success, so every setter here
 * frees on failure; report/diag constructors take their arguments.
 */
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>

#include "asserts.h"
#include "cmd.h"
#include "expr.h"
#include "gen/prng.h"
#include "json.h"
#include "png.h"
#include "raster.h"
#include "schema.h"
#include "sha256.h"
#include "validate.h"

/* Write a document the way `print(dump_json(v, indent=2))` does. */
static int print_doc(const af_json *v) {
    char *text = af_json_write(v, 2);
    if (!text) {
        fprintf(stderr, "arcforge: out of memory\n");
        return 2;
    }
    fputs(text, stdout);
    fputc('\n', stdout);
    free(text);
    return 0;
}

/* Read a JSON file into a tree (heap), or NULL with g_why-ish stderr. */
static af_json *read_json(const char *path) {
    FILE *f = fopen(path, "rb");
    if (!f) return NULL;
    char *buf = NULL;
    size_t n = 0, cap = 0, c;
    while ((c = (size_t)fgetc(f)) != (size_t)EOF) {
        if (n + 1 > cap) {
            size_t nc = cap ? cap * 2 : 4096;
            char *p = (char *)realloc(buf, nc);
            if (!p) { free(buf); fclose(f); return NULL; }
            buf = p;
            cap = nc;
        }
        buf[n++] = (char)c;
    }
    fclose(f);
    if (!buf) return NULL;
    af_json *out = NULL;
    char err[256];
    if (af_json_parse(buf, n, &out, err, sizeof err)) out = NULL;
    free(buf);
    return out;
}

/* Does `path` exist (the oracle's Path.exists())? */
static int path_exists(const char *path) {
    FILE *f = fopen(path, "rb");
    if (!f) return 0;
    fclose(f);
    return 1;
}


/* Load the registry view ({"archetypes": {...}, ...}) or die trying.
 * Returns NULL with a stderr note and rc 2 -- load_registry() raising is
 * a traceback in the oracle, but the C tool reports its own load errors
 * on stderr the way `--registry-list` already does. */
static af_json *registry_view(const char *argv0) {
    af_find_root(argv0);
    char regdir[1200], err[512];
    snprintf(regdir, sizeof regdir, "%s/registry", af_root());
    af_registry *reg = af_registry_load(regdir, err, sizeof err);
    if (!reg) {
        fprintf(stderr, "arcforge: %s\n", err);
        return NULL;
    }
    af_json *view = af_registry_json(reg, err, sizeof err);
    af_registry_free(reg);
    if (!view) fprintf(stderr, "arcforge: %s\n", err);
    return view;
}

/* ---- list -------------------------------------------------------------- */

/* cmd_list: {kind: {name: value}}, kinds in archetypes/recipes/styles
 * order (or just the one requested), each group in load order. Every
 * recipe row is {category, slot, applies_to, parameters} with
 * `parameters` replaced by its sorted key list; every other value is the
 * document's `description`, "" when absent. */
int af_cmd_list(const char *kind, const char *argv0) {
    static const char *const all[3] = {"archetypes", "recipes", "styles"};
    const char *sel[3];
    int nsel = 0;
    if (kind) {
        sel[nsel++] = kind;
    } else {
        sel[nsel++] = all[0];
        sel[nsel++] = all[1];
        sel[nsel++] = all[2];
    }

    af_json *view = registry_view(argv0);
    if (!view) return 2;

    af_json *out = af_json_obj();
    if (!out) {
        af_json_free(view);
        fprintf(stderr, "arcforge: out of memory\n");
        return 2;
    }

    for (int i = 0; i < nsel; i++) {
        const af_json *grp = af_json_get(view, sel[i]);
        af_json *proj = af_json_obj();
        if (!proj || (grp && grp->type != AF_JSON_OBJECT)) {
            af_json_free(proj);
            af_json_free(out);
            af_json_free(view);
            fprintf(stderr, "arcforge: out of memory\n");
            return 2;
        }
        if (grp) {
            int recipes = strcmp(sel[i], "recipes") == 0;
            for (size_t k = 0; k + 1 < grp->n; k += 2) {
                const af_json *name = grp->items[k];
                const af_json *doc = grp->items[k + 1];
                if (!name || name->type != AF_JSON_STRING) continue;
                if (!recipes) {
                    const af_json *d = af_json_get(doc, "description");
                    af_json *v = (d && d->type == AF_JSON_STRING)
                                     ? af_json_clone(d) : af_json_str("");
                    if (!v || af_json_obj_put(proj, name->s, v) != 0) {
                        af_json_free(v);
                        goto oom;
                    }
                    continue;
                }
                /* r["category"], r["slot"], r["applies_to"],
                 * sorted(r["parameters"]): a missing one is a KeyError in
                 * the oracle -- an exit 1 with an empty stdout. */
                af_json *row = af_json_obj();
                const char *fields[3] = {"category", "slot", "applies_to"};
                af_json *params = NULL;
                for (int f = 0; f < 3 && row; f++) {
                    const af_json *v = af_json_get(doc, fields[f]);
                    af_json *c = v ? af_json_clone(v) : NULL;
                    if (!c || af_json_obj_put(row, fields[f], c) != 0) {
                        af_json_free(c);
                        af_json_free(row);
                        row = NULL;
                    }
                }
                if (row)
                    params = af_sorted_strs(af_json_get(doc, "parameters"));
                if (!row || !params ||
                    af_json_obj_put(row, "parameters", params) != 0) {
                    af_json_free(params);
                    af_json_free(row);
                    af_json_free(proj);
                    af_json_free(out);
                    af_json_free(view);
                    return 1;               /* KeyError -> empty stdout */
                }
                if (af_json_obj_put(proj, name->s, row) != 0) {
                    af_json_free(row);
                    goto oom;
                }
            }
        }
        if (af_json_obj_put(out, sel[i], proj) != 0) {
            af_json_free(proj);
            goto oom;
        }
    }

    af_json_free(view);
    {
        int rc = print_doc(out);
        af_json_free(out);
        return rc;
    }
oom:
    af_json_free(out);
    af_json_free(view);
    fprintf(stderr, "arcforge: out of memory\n");
    return 2;
}

/* ---- describe ---------------------------------------------------------- */

/* cmd_describe: the registry document itself, or a validate-stage report
 * carrying E_UNKNOWN_<KIND> with the P0.6 suggestions and the sorted
 * name list (exit 1). */
int af_cmd_describe(const char *kind, const char *name, const char *argv0) {
    char field[32];
    char code[64];
    snprintf(field, sizeof field, "%ss", kind);          /* recipe -> recipes */
    snprintf(code, sizeof code, "E_UNKNOWN_%s", kind);
    for (char *p = code; *p; p++)
        if (*p >= 'a' && *p <= 'z') *p = (char)(*p - 'a' + 'A');

    af_json *view = registry_view(argv0);
    if (!view) return 2;

    const af_json *table = af_json_get(view, field);
    const af_json *hit = table && table->type == AF_JSON_OBJECT
                             ? af_json_get(table, name) : NULL;
    if (hit) {
        int rc = print_doc(hit);
        af_json_free(view);
        return rc;
    }

    char msg[256];
    snprintf(msg, sizeof msg, "no %s '%s'", kind, name);
    af_json *diags = af_json_arr();
    if (!diags) {
        af_json_free(view);
        fprintf(stderr, "arcforge: out of memory\n");
        return 2;
    }
    /* af_diag() TAKES OWNERSHIP of expected + suggestions, so they are
     * passed straight in -- never freed here again. */
    af_json *word = af_json_str(name);
    af_json *sug = word ? af_close_arr(word, table) : NULL;
    af_json_free(word);
    af_json *d = af_diag(code, "/", msg, NULL, af_sorted_strs(table), sug,
                         NULL);
    if (!d) {
        af_json_free(diags);
        af_json_free(view);
        fprintf(stderr, "arcforge: out of memory\n");
        return 2;
    }
    af_json_arr_push(diags, d);

    af_json *report = af_report("validate", af_json_str(name), diags, NULL);
    af_json_free(view);
    if (!report) {
        fprintf(stderr, "arcforge: out of memory\n");
        return 2;
    }
    int rc = print_doc(report);
    af_json_free(report);
    return rc == 0 ? 1 : rc;
}

/* ---- golden ------------------------------------------------------------ */

/* obj_put that frees the value on failure -- the C tool's ownership rule
 * (af_json_obj_put takes the node only on success). */
static int put(af_json *o, const char *k, af_json *v) {
    if (!o || !v) { af_json_free(v); return -1; }
    if (af_json_obj_put(o, k, v)) { af_json_free(v); return -1; }
    return 0;
}

/* Move every node of `src` onto the end of `dst`, leaving `src` empty.
 * Each slot is cleared as it moves, so freeing `src` afterwards can never
 * touch a node `dst` now owns (even on an OOM mid-move). */
static int move_all(af_json *dst, af_json *src) {
    if (!dst || !src) return 0;
    for (size_t i = 0; i < src->n; i++) {
        af_json *v = src->items[i];
        src->items[i] = NULL;
        if (af_json_arr_push(dst, v)) {
            af_json_free(v);
            return -1;
        }
    }
    src->n = 0;
    return 0;
}

/* Print a report, free it, and return the exit code its status decides
 * (0 PASS / 1 FAIL) -- the oracle's `return 0 if status == "PASS" else 1`. */
static int emit_status(af_json *report) {
    if (!report) {
        fprintf(stderr, "arcforge: out of memory\n");
        return 1;
    }
    const af_json *s = af_json_get(report, "status");
    int pass = s && s->type == AF_JSON_STRING && !strcmp(s->s, "PASS");
    int rc = print_doc(report);
    af_json_free(report);
    return (rc == 0 && pass) ? 0 : 1;
}

/* Print a report that is always an exit 1 (an expansion failure). */
static int emit_fail(af_json *report) {
    if (!report) {
        fprintf(stderr, "arcforge: out of memory\n");
        return 1;
    }
    int rc = print_doc(report);
    af_json_free(report);
    return rc == 0 ? 1 : rc;
}

/* frame_hashes(renders): {"<name>/<i>": hex} -- name groups in first-seen
 * order (the oracle's dict insertion order in render_all), the index
 * counting that name's frames in encounter order, exactly
 * `for name, fs in renders.items() for i, f in enumerate(fs)`. */
static af_json *frame_hashes(const af_renders *r) {
    af_json *out = af_json_obj();
    if (!out) return NULL;
    size_t *first = (size_t *)malloc((r->nframes ? r->nframes : 1) *
                                     sizeof *first);
    if (!first) { af_json_free(out); return NULL; }
    size_t ng = 0;
    for (size_t k = 0; k < r->nframes; k++) {
        int seen = 0;
        for (size_t g = 0; g < ng && !seen; g++)
            if (!strcmp(r->frames[first[g]].name, r->frames[k].name)) seen = 1;
        if (!seen) first[ng++] = k;
    }
    for (size_t g = 0; g < ng; g++) {
        const char *nm = r->frames[first[g]].name;
        size_t idx = 0;
        for (size_t k = 0; k < r->nframes; k++) {
            const af_frame *f = &r->frames[k];
            if (strcmp(f->name, nm)) continue;
            char key[320], hex[65];
            snprintf(key, sizeof key, "%s/%zu", nm, idx);
            af_sha256_hex(f->rgba, (size_t)(r->W * r->H * 4), hex);
            if (put(out, key, af_json_str(hex))) {
                free(first);
                af_json_free(out);
                return NULL;
            }
            idx++;
        }
    }
    free(first);
    return out;
}

static int cmp_str(const void *a, const void *b) {
    return strcmp(*(const char *const *)a, *(const char *const *)b);
}

/* First 12 chars of `v`, or "missing": the oracle's
 * `hashes.get(k, "missing")[:12]`. `out` needs 13 bytes. */
static void short12(const af_json *v, char *out) {
    if (v && v->type == AF_JSON_STRING) {
        size_t n = v->slen < 12 ? v->slen : 12;
        memcpy(out, v->s, n);
        out[n] = 0;
    } else {
        strcpy(out, "missing");
    }
}

int af_cmd_golden(const char *asset, int update, const char *argv0) {
    af_asset_run run;
    if (af_asset_docs_run(asset, argv0, &run)) {
        const char *w = af_validate_why();
        fprintf(stderr, "arcforge: golden: %s\n", w && w[0] ? w : "error");
        return 1;
    }
    if (run.xdiags) {
        af_json *rep = af_report("validate", run.orig_id, run.xdiags, NULL);
        run.orig_id = NULL;
        run.xdiags = NULL;
        int rc = emit_fail(rep);
        af_asset_run_free(&run);
        return rc;
    }

    af_json *diags = af_json_arr();
    af_json *written = af_json_arr();
    if (!diags || !written) {
        af_json_free(diags);
        af_json_free(written);
        af_asset_run_free(&run);
        fprintf(stderr, "arcforge: out of memory\n");
        return 1;
    }

    int64_t total = 0;
    size_t compiled_n = 0;
    int bad = 0;

    for (size_t i = 0; i < run.nd && !bad; i++) {
        if (!run.irs[i]) {                  /* compile failed: keep diags */
            if (move_all(diags, run.doc_diags[i])) bad = 1;
            continue;
        }
        compiled_n++;

        af_renders *R = NULL;
        if (af_render_all(run.irs[i], &R)) { bad = 1; break; }
        af_json *hashes = frame_hashes(R);
        af_renders_free(R);
        if (!hashes) { bad = 1; break; }
        total += (int64_t)(hashes->n / 2);

        const af_json *idn = run.ids->items[i];
        const char *aid = idn->type == AF_JSON_STRING ? idn->s : "?";
        char gpath[1400];
        snprintf(gpath, sizeof gpath, "%s/tests/golden/%s.json",
                 af_root(), aid);

        if (update) {
            af_json *doc = af_json_obj();
            if (!doc || put(doc, "asset", af_json_str(aid)) ||
                put(doc, "frames", af_json_clone(hashes))) {
                af_json_free(doc);
                af_json_free(hashes);
                bad = 1;
                break;
            }
            char *text = af_json_write(doc, 2);
            af_json_free(doc);
            if (!text) { af_json_free(hashes); bad = 1; break; }
            if (!af_write_allowed(gpath)) { /* M5.2b: id traversal */
                free(text);
                af_json_free(hashes);
                bad = 1;
                break;
            }
            FILE *f = fopen(gpath, "wb");
            if (!f) { free(text); af_json_free(hashes); bad = 1; break; }
            fputs(text, f);
            fputc('\n', f);
            fclose(f);
            free(text);
            af_json *wv = af_json_str(gpath);
            if (!wv || af_json_arr_push(written, wv) != 0) {
                af_json_free(wv);
                af_json_free(hashes);
                bad = 1;
                break;
            }
            af_json_free(hashes);
            continue;
        }

        af_json *want = NULL;
        if (path_exists(gpath)) {
            want = read_json(gpath);
            if (!want) { af_json_free(hashes); bad = 1; break; }
            const af_json *chk = af_json_get(want, "frames");
            if (!chk || chk->type != AF_JSON_OBJECT) {
                af_json_free(want);
                af_json_free(hashes);
                bad = 1;                    /* KeyError on ["frames"] */
                break;
            }
        }
        const af_json *wfr = want ? af_json_get(want, "frames") : NULL;

        size_t nkeys = hashes->n / 2 + (wfr ? wfr->n / 2 : 0);
        const char **keys = (const char **)malloc((nkeys ? nkeys : 1) *
                                                  sizeof *keys);
        if (!keys) {
            af_json_free(hashes);
            af_json_free(want);
            bad = 1;
            break;
        }
        size_t nk = 0;
        for (size_t k = 0; k + 1 < hashes->n; k += 2)
            keys[nk++] = hashes->items[k]->s;
        if (wfr)
            for (size_t k = 0; k + 1 < wfr->n; k += 2)
                keys[nk++] = wfr->items[k]->s;
        qsort(keys, nk, sizeof *keys, cmp_str);
        size_t nu = 0;
        for (size_t k = 0; k < nk; k++)
            if (!nu || strcmp(keys[nu - 1], keys[k]) != 0)
                keys[nu++] = keys[k];

        const char *pfx = run.pfxs[i];
        for (size_t k = 0; k < nu && !bad; k++) {
            const af_json *hv = af_json_get(hashes, keys[k]);
            const af_json *wv = wfr ? af_json_get(wfr, keys[k]) : NULL;
            int heq = hv && wv && hv->type == AF_JSON_STRING &&
                      wv->type == AF_JSON_STRING &&
                      hv->slen == wv->slen &&
                      !memcmp(hv->s, wv->s, hv->slen);
            if (heq) continue;
            char obs[16], exp[16], dpath[1700];
            short12(hv, obs);
            short12(wv, exp);
            snprintf(dpath, sizeof dpath, "%s/%s", pfx, keys[k]);
            af_json *d = af_diag("E_GOLDEN_MISMATCH", dpath,
                                 "frame differs from golden",
                                 af_json_str(obs), af_json_str(exp),
                                 NULL, NULL);
            if (!d || af_json_arr_push(diags, d) != 0) {
                af_json_free(d);
                bad = 1;
            }
        }
        free(keys);
        af_json_free(hashes);
        af_json_free(want);
    }

    if (bad) {
        af_json_free(diags);
        af_json_free(written);
        af_asset_run_free(&run);
        return 1;
    }

    if (!compiled_n && diags->n) {
        af_json *aid0 = run.ids->n ? af_json_clone(run.ids->items[0]) : NULL;
        af_json *rep = af_report("validate", aid0, diags, NULL);
        af_json_free(written);
        int rc = emit_fail(rep);
        af_asset_run_free(&run);
        return rc;
    }

    int multi = run.nd > 1;
    af_json *stats = af_json_obj();
    af_json *aid0 = run.ids->n ? af_json_clone(run.ids->items[0]) : NULL;
    int fail = !stats;
    if (!fail && update && !diags->n) {
        af_json *wv = written->n == 1 ? af_json_clone(written->items[0])
                                      : af_json_clone(written);
        fail = put(stats, "written", wv) || put(stats, "frames",
                                                af_json_int(total));
    } else if (!fail) {
        fail = put(stats, "frames", af_json_int(total));
    }
    af_json_free(written);
    if (!fail && multi) {
        af_json *ids = run.ids;
        run.ids = NULL;
        fail = put(stats, "ids", ids);
    }
    if (fail) {
        af_json_free(stats);
        af_json_free(diags);
        af_json_free(aid0);
        af_asset_run_free(&run);
        fprintf(stderr, "arcforge: out of memory\n");
        return 1;
    }
    af_json *rep = af_report("golden", aid0, diags, stats);
    int rc = emit_status(rep);
    af_asset_run_free(&run);
    return rc;
}

/* ---- test --------------------------------------------------------------- */

/* cmd_test: the same document loop as golden, but every compiled
 * document contributes its assertions (results) and its compile +
 * assertion diagnostics, and the report carries `tests` between
 * `diagnostics` and `stats`. Nothing compiled and something to say is a
 * validate-stage report (exit 1). */
int af_cmd_test(const char *asset, const char *argv0) {
    af_asset_run run;
    if (af_asset_docs_run(asset, argv0, &run)) {
        const char *w = af_validate_why();
        fprintf(stderr, "arcforge: test: %s\n", w && w[0] ? w : "error");
        return 1;
    }
    if (run.xdiags) {
        af_json *rep = af_report("validate", run.orig_id, run.xdiags, NULL);
        run.orig_id = NULL;
        run.xdiags = NULL;
        int rc = emit_fail(rep);
        af_asset_run_free(&run);
        return rc;
    }
    if (!run.ids || !run.ids->n) {     /* the oracle's ids[0] IndexError */
        af_asset_run_free(&run);
        return 1;
    }

    af_json *diags = af_json_arr();
    af_json *results = af_json_arr();
    if (!diags || !results) {
        af_json_free(diags);
        af_json_free(results);
        af_asset_run_free(&run);
        fprintf(stderr, "arcforge: out of memory\n");
        return 1;
    }

    int bad = 0;
    for (size_t i = 0; i < run.nd && !bad; i++) {
        if (!run.irs[i]) {            /* compile failed: keep its diags */
            if (move_all(diags, run.doc_diags[i])) bad = 1;
            continue;
        }
        af_renders *R = NULL;
        if (af_render_all(run.irs[i], &R)) {
            bad = 1;
            break;
        }
        af_json *r2 = NULL, *d4 = NULL;
        if (af_run_tests(run.irs[i], R, &r2, &d4)) {
            af_renders_free(R);
            af_json_free(r2);
            af_json_free(d4);
            bad = 1;
            break;
        }
        af_renders_free(R);
        /* diags += prefixed(d3 + d4, pfx); results += r2 */
        if (run.doc_diags[i]) {
            af_prefixed_push(diags, run.doc_diags[i], run.pfxs[i]);
            run.doc_diags[i] = NULL;  /* the shell was consumed */
        }
        if (d4) af_prefixed_push(diags, d4, run.pfxs[i]);
        if (move_all(results, r2)) bad = 1;
        af_json_free(r2);
    }

    if (bad) {
        af_json_free(diags);
        af_json_free(results);
        af_asset_run_free(&run);
        return 1;
    }

    if (!results->n && diags->n) {
        af_json *rep = af_report("validate",
                                 af_json_clone(run.ids->items[0]), diags,
                                 NULL);
        af_json_free(results);
        int rc = emit_fail(rep);
        af_asset_run_free(&run);
        return rc;
    }

    af_json *rep = af_report("test", af_json_clone(run.ids->items[0]), diags,
                             NULL);
    if (!rep) {
        af_json_free(results);
        af_asset_run_free(&run);
        fprintf(stderr, "arcforge: out of memory\n");
        return 1;
    }
    if (put(rep, "tests", results)) {  /* put frees it on failure */
        af_json_free(rep);
        af_asset_run_free(&run);
        return 1;
    }
    if (run.nd > 1) {
        af_json *st = af_json_obj();
        af_json *ids = run.ids;
        run.ids = NULL;
        if (!st || put(st, "ids", ids)) {
            af_json_free(st);
            af_json_free(ids);
            af_json_free(rep);
            af_asset_run_free(&run);
            return 1;
        }
        if (put(rep, "stats", st)) {
            af_json_free(st);
            af_json_free(rep);
            af_asset_run_free(&run);
            return 1;
        }
    }
    int rc = emit_status(rep);
    af_asset_run_free(&run);
    return rc;
}

/* ---- render ------------------------------------------------------------ */

/* pathlib's Path(dir) / name: empty and "." components of dir are
 * dropped, ".." and a leading "//" survive, interior "//" collapse, and
 * a dir with no usable component joins to just `name` (Path("")/x and
 * Path(".")/x are both "x"). Returns a heap string, NULL on OOM. */
static char *path_join(const char *dir, const char *name) {
    if (!dir) dir = "";
    size_t nn = strlen(name), dn = strlen(dir);
    char *out = (char *)malloc(dn + nn + 2);
    if (!out) return NULL;
    size_t n = 0;
    const char *p = dir;
    if (p[0] == '/') {
        out[n++] = '/';
        p++;
        if (p[0] == '/') {
            out[n++] = '/';
            p++;
        }
    }
    while (*p) {
        const char *sl = strchr(p, '/');
        size_t clen = sl ? (size_t)(sl - p) : strlen(p);
        if (clen && !(clen == 1 && p[0] == '.')) {
            if (n && out[n - 1] != '/') out[n++] = '/';
            memcpy(out + n, p, clen);
            n += clen;
        }
        if (!sl) break;
        p = sl + 1;
    }
    if (n && out[n - 1] != '/') out[n++] = '/';
    memcpy(out + n, name, nn);
    n += nn;
    out[n] = 0;
    return out;
}

/* mkdir -p (the oracle's Path.mkdir(parents=True, exist_ok=True)): an
 * existing directory is fine, an existing file or any other error fails.
 * `path` is not modified. M5.2b: also a write chokepoint -- every
 * output directory the CLI creates passes the containment check first
 * (a no-op when unconfined, i.e. always, for the plain CLI). */
static int mkdir_p(const char *path) {
    if (!af_write_allowed(path)) return -1;
    size_t n = strlen(path);
    char *buf = (char *)malloc(n + 1);
    if (!buf) return -1;
    memcpy(buf, path, n + 1);
    int rc = 0;
    for (char *q = buf + 1; *q && !rc; q++) {
        if (*q != '/') continue;
        *q = 0;
        if (mkdir(buf, 0777) != 0 && errno != EEXIST) rc = -1;
        *q = '/';
    }
    if (!rc && (mkdir(buf, 0777) != 0 && errno != EEXIST)) rc = -1;
    if (!rc) {
        struct stat st;
        if (stat(buf, &st) != 0 || !S_ISDIR(st.st_mode)) rc = -1;
    }
    free(buf);
    return rc;
}

/* a + b, heap-joined */
static char *cat2(const char *a, const char *b) {
    size_t na = strlen(a), nb = strlen(b);
    char *s = (char *)malloc(na + nb + 1);
    if (!s) return NULL;
    memcpy(s, a, na);
    memcpy(s + na, b, nb + 1);
    return s;
}

/* a two-element integer array (the atlas `cell` and `pivot`) */
static af_json *iarr(int64_t a, int64_t b) {
    af_json *v = af_json_arr();
    af_json *x = af_json_int(a);
    af_json *y = af_json_int(b);
    if (!v || !x || !y) {
        af_json_free(v);
        af_json_free(x);
        af_json_free(y);
        return NULL;
    }
    if (af_json_arr_push(v, x)) {
        af_json_free(x);
        af_json_free(v);
        af_json_free(y);
        return NULL;
    }
    if (af_json_arr_push(v, y)) {
        af_json_free(y);
        af_json_free(v);
        return NULL;
    }
    return v;
}

/* the oracle's atlas["animations"][n] entry: {row, frames, fps, loop,
 * durations, hit_frames} with durations = [fr.get("hold", 1) ...] and
 * hit_frames = tpl.get("hit_frames", []). NULL when the template is
 * missing a field the oracle would KeyError on (exit 1). */
static af_json *anim_entry(int64_t row, int64_t frames, const af_json *tpl) {
    const af_json *fps = tpl ? af_json_get(tpl, "fps") : NULL;
    const af_json *loop = tpl ? af_json_get(tpl, "loop") : NULL;
    const af_json *tfr = tpl ? af_json_get(tpl, "frames") : NULL;
    if (!fps || !loop || !tfr || tfr->type != AF_JSON_ARRAY) return NULL;
    af_json *e = af_json_obj();
    af_json *durs = af_json_arr();
    if (!e || !durs) {
        af_json_free(e);
        af_json_free(durs);
        return NULL;
    }
    int bad = 0;
    for (size_t i = 0; i < tfr->n && !bad; i++) {
        const af_json *fr = tfr->items[i];
        if (!fr || fr->type != AF_JSON_OBJECT) { /* fr.get on a non-dict */
            bad = 1;
            break;
        }
        const af_json *hold = af_json_get(fr, "hold");
        af_json *hv = hold ? af_json_clone(hold) : af_json_int(1);
        if (!hv || af_json_arr_push(durs, hv)) {
            af_json_free(hv);
            bad = 1;
        }
    }
    const af_json *hit = tpl ? af_json_get(tpl, "hit_frames") : NULL;
    af_json *hits = hit ? af_json_clone(hit) : af_json_arr();
    if (!hits) bad = 1;
    if (!bad) bad = put(e, "row", af_json_int(row));
    if (!bad) bad = put(e, "frames", af_json_int(frames));
    if (!bad) bad = put(e, "fps", af_json_clone(fps));
    if (!bad) bad = put(e, "loop", af_json_clone(loop));
    if (!bad) {
        bad = put(e, "durations", durs); /* consumed either way */
        durs = NULL;
    }
    if (!bad) {
        bad = put(e, "hit_frames", hits);
        hits = NULL;
    }
    af_json_free(durs);
    af_json_free(hits);
    if (bad) {
        af_json_free(e);
        return NULL;
    }
    return e;
}

/* The oracle's per-document body of cmd_render (arcforge_ref.py:2771):
 * render every frame, write base.png, <name>_<i>.png, spritesheet.png
 * (when there are animation rows), atlas.json and preview.png under
 * Path(out)/aid, then record stats[aid] and add the frame count to
 * *total. Returns 0, or -1 for anything the oracle raises as an
 * exception -- the caller exits 1 with an empty stdout. */
static int render_one(af_json *ir, const char *aid, const char *out,
                      int64_t scale, af_json *stats, int64_t *total) {
    af_renders *R = NULL;
    if (af_render_all(ir, &R)) return -1;

    int rc = -1;
    size_t *firstidx = NULL, *gcnt = NULL;
    size_t ng = 0;
    char *dir = NULL;
    unsigned char *sheet = NULL, *prev = NULL;
    af_json *atlas = NULL;
    char *text = NULL;
    int64_t W = R->W, H = R->H;

    const af_json *anchors = af_json_get(ir, "anchors");
    const af_json *anms = af_json_get(ir, "animations");
    const af_json *hbs = af_json_get(ir, "hitboxes");
    if (!anchors || anchors->type != AF_JSON_OBJECT ||
        !anms || anms->type != AF_JSON_OBJECT || !hbs)
        goto done; /* the oracle's KeyError on ir[...] */

    /* the oracle groups renders by name in first-seen order: "base"
     * first, then each animation in document order (render_all builds
     * them contiguously in exactly that order) */
    firstidx = (size_t *)malloc((R->nframes + 1) * sizeof *firstidx);
    if (!firstidx) goto done;
    for (size_t k = 0; k < R->nframes; k++) {
        int seen = 0;
        for (size_t g = 0; g < ng && !seen; g++)
            if (!strcmp(R->frames[firstidx[g]].name, R->frames[k].name))
                seen = 1;
        if (!seen) firstidx[ng++] = k;
    }
    gcnt = (size_t *)calloc(ng ? ng : 1, sizeof *gcnt);
    if (!gcnt) goto done;
    for (size_t k = 0; k < R->nframes; k++)
        for (size_t g = 0; g < ng; g++)
            if (!strcmp(R->frames[firstidx[g]].name, R->frames[k].name)) {
                gcnt[g]++;
                break;
            }
    if (!ng || strcmp(R->frames[0].name, "base"))
        goto done; /* renders["base"] KeyError */

    dir = path_join(out, aid);
    if (!dir || mkdir_p(dir)) goto done;

    /* base.png -- renders["base"][0] */
    char *bp = cat2(dir, "/base.png");
    if (!bp || af_png_write(bp, W, H, R->frames[0].rgba, 1, NULL)) {
        free(bp);
        goto done;
    }
    free(bp);

    /* the atlas skeleton, in the oracle's dict-literal order */
    atlas = af_json_obj();
    if (!atlas) goto done;
    af_json *cell = iarr(W, H);
    if (!cell || put(atlas, "cell", cell)) goto done;
    if (put(atlas, "facing", af_json_str("right"))) goto done;
    const af_json *origin = af_json_get(anchors, "origin");
    const af_json *at =
        origin && origin->type == AF_JSON_OBJECT ? af_json_get(origin, "at")
                                                 : NULL;
    af_json *pivot = (at && at->type == AF_JSON_ARRAY) ? af_json_clone(at)
                                                       : iarr(0, 0);
    if (!pivot || put(atlas, "pivot", pivot)) goto done;
    af_json *anims = af_json_obj();
    if (!anims || put(atlas, "animations", anims)) goto done;

    /* cols = max frame count over the rows (1 when there are none) */
    int64_t cols = 1;
    for (size_t g = 1; g < ng; g++)
        if ((int64_t)gcnt[g] > cols) cols = (int64_t)gcnt[g];
    size_t nrows = ng - 1;

    if (nrows) {
        int64_t ssz = W * cols * H * (int64_t)nrows * 4;
        sheet = (unsigned char *)calloc((size_t)ssz, 1);
        if (!sheet) goto done;
    }

    for (size_t g = 1; g < ng; g++) {
        const char *nm = R->frames[firstidx[g]].name;
        af_json *entry =
            anim_entry((int64_t)(g - 1), (int64_t)gcnt[g], af_json_get(anms, nm));
        if (!entry || put(anims, nm, entry)) goto done;
        size_t idx = 0;
        for (size_t k = 0; k < R->nframes && idx < gcnt[g]; k++) {
            const af_frame *f = &R->frames[k];
            if (strcmp(f->name, nm)) continue;
            char *suf = (char *)malloc(strlen(nm) + 32);
            if (!suf) goto done;
            snprintf(suf, strlen(nm) + 32, "/%s_%zu.png", nm, idx);
            char *fp = cat2(dir, suf);
            free(suf);
            if (!fp || af_png_write(fp, W, H, f->rgba, 1, NULL)) {
                free(fp);
                goto done;
            }
            free(fp);
            if (sheet)
                for (int64_t y = 0; y < H; y++) {
                    int64_t dst =
                        ((((int64_t)(g - 1)) * H + y) * W * cols +
                         (int64_t)idx * W) * 4;
                    memcpy(sheet + (size_t)dst,
                           f->rgba + (size_t)(y * W * 4), (size_t)(W * 4));
                }
            idx++;
        }
    }

    if (nrows) {
        char *sp = cat2(dir, "/spritesheet.png");
        if (!sp || af_png_write(sp, W * cols, H * (int64_t)nrows, sheet, 1,
                                NULL)) {
            free(sp);
            goto done;
        }
        free(sp);
    }

    if (put(atlas, "hitboxes", af_json_clone(hbs))) goto done;
    if (put(atlas, "anchors", af_json_clone(anchors))) goto done;

    text = af_json_write(atlas, 2); /* write_text: no trailing newline */
    if (!text) goto done;
    char *ap = cat2(dir, "/atlas.json");
    if (!ap) goto done;
    if (!af_write_allowed(ap)) { free(ap); goto done; } /* M5.2b */
    FILE *af = fopen(ap, "wb");
    free(ap);
    if (!af) goto done;
    size_t tn = strlen(text);
    int wok = fwrite(text, 1, tn, af) == tn;
    if (fclose(af) != 0) wok = 0;
    if (!wok) goto done;

    /* preview: the base frame + every animation row, scaled, on the
     * oracle's dark backdrop (52, 56, 72). Row 0 is the base frame and
     * each animation group `g` (1..ng-1) belongs at row `g` -- the
     * oracle's allrows = [("base", ...)] + rows. Indexing from g-1 made
     * the first animation overwrite the base row and left the last row
     * empty; M4.3 found it by decoding preview.png and comparing pixels. */
    int64_t pw = W * cols;
    int64_t nrows_all = (int64_t)nrows + 1;
    prev = (unsigned char *)calloc((size_t)(pw * H * nrows_all * 4), 1);
    if (!prev) goto done;
    for (int64_t y = 0; y < H; y++)
        memcpy(prev + (size_t)(y * pw * 4),
               R->frames[0].rgba + (size_t)(y * W * 4), (size_t)(W * 4));
    for (size_t g = 1; g < ng; g++) {
        const char *nm = R->frames[firstidx[g]].name;
        size_t idx = 0;
        for (size_t k = 0; k < R->nframes && idx < gcnt[g]; k++) {
            const af_frame *f = &R->frames[k];
            if (strcmp(f->name, nm)) continue;
            for (int64_t y = 0; y < H; y++) {
                int64_t dst =
                    ((((int64_t)g) * H + y) * pw + (int64_t)idx * W) * 4;
                memcpy(prev + (size_t)dst, f->rgba + (size_t)(y * W * 4),
                       (size_t)(W * 4));
            }
            idx++;
        }
    }
    unsigned char bg[3] = {52, 56, 72};
    char *pp = cat2(dir, "/preview.png");
    if (!pp || af_png_write(pp, pw, H * nrows_all, prev, scale, bg)) {
        free(pp);
        goto done;
    }
    free(pp);

    if (put(stats, aid, af_json_str(dir))) goto done;
    *total += (int64_t)R->nframes;
    rc = 0;
done:
    free(firstidx);
    free(gcnt);
    free(dir);
    free(sheet);
    free(prev);
    free(text);
    af_json_free(atlas);
    af_renders_free(R);
    return rc;
}

/* cmd_render: compile every document, render them all, and report
 * {"status", "asset", "stage": "render", "diagnostics": [], "stats"}.
 * stats is {"out": <path>, "frames": n} for one document and {"out":
 * {id: path, ...}, "frames": n, "ids": [...]} for several. Anything the
 * oracle raises is an exit 1 with an EMPTY stdout (all printing happens
 * at the very end). */
int af_cmd_render(const char *asset, const char *out, int64_t scale,
                  const char *argv0) {
    af_asset_run run;
    if (af_asset_docs_run(asset, argv0, &run)) {
        const char *w = af_validate_why();
        fprintf(stderr, "arcforge: render: %s\n", w && w[0] ? w : "error");
        return 1;
    }
    if (run.xdiags) {
        af_json *rep = af_report("validate", run.orig_id, run.xdiags, NULL);
        run.orig_id = NULL;
        run.xdiags = NULL;
        int rc = emit_fail(rep);
        af_asset_run_free(&run);
        return rc;
    }
    if (!run.ids || !run.ids->n) { /* the oracle's ids[0] IndexError */
        af_asset_run_free(&run);
        return 1;
    }

    /* A compile failure anywhere reports EVERY document's diagnostics:
     * the oracle accumulates `fail += prefixed(diags, pfx)` for all docs
     * first and only then checks len(compiled) != len(docs). */
    int anyfail = 0;
    for (size_t i = 0; i < run.nd; i++)
        if (!run.irs[i]) anyfail = 1;
    if (anyfail) {
        af_json *diags = af_json_arr();
        int oom = !diags;
        for (size_t i = 0; i < run.nd && !oom; i++)
            if (run.doc_diags[i] && move_all(diags, run.doc_diags[i])) oom = 1;
        if (oom) {
            af_json_free(diags);
            af_asset_run_free(&run);
            fprintf(stderr, "arcforge: out of memory\n");
            return 1;
        }
        af_json *rep = af_report("validate", run.orig_id, diags, NULL);
        run.orig_id = NULL;
        int rc = emit_fail(rep);
        af_asset_run_free(&run);
        return rc;
    }

    af_json *stats = af_json_obj();
    if (!stats) {
        af_asset_run_free(&run);
        fprintf(stderr, "arcforge: out of memory\n");
        return 1;
    }
    int64_t total = 0;
    int bad = 0;
    for (size_t i = 0; i < run.nd && !bad; i++) {
        const af_json *idn = run.ids->items[i];
        if (!idn || idn->type != AF_JSON_STRING) {
            bad = 1;
            break;
        }
        if (render_one(run.irs[i], idn->s, out, scale, stats, &total)) bad = 1;
    }
    if (bad) {
        af_json_free(stats);
        af_asset_run_free(&run);
        return 1; /* empty stdout: the oracle's exception */
    }

    af_json *ids = run.ids;
    run.ids = NULL;
    af_json *aid0 = (ids && ids->n && ids->items[0]->type == AF_JSON_STRING)
                        ? af_json_clone(ids->items[0])
                        : NULL;
    af_json *st = af_json_obj();
    int fail = !st || !aid0;
    if (!fail && run.nd > 1) {
        fail = put(st, "out", stats); /* consumed */
        stats = NULL;
    } else if (!fail) {
        const af_json *v = af_json_get(stats, aid0->s);
        fail = !v || put(st, "out", af_json_clone(v));
        af_json_free(stats);
        stats = NULL;
    }
    if (!fail) fail = put(st, "frames", af_json_int(total));
    if (!fail && run.nd > 1) {
        fail = put(st, "ids", ids); /* consumed */
        ids = NULL;
    }
    if (run.nd <= 1) { /* a single doc never reports `ids`: free ours */
        af_json_free(ids);
        ids = NULL;
    }
    if (fail) {
        af_json_free(stats);
        af_json_free(st);
        af_json_free(aid0);
        af_json_free(ids);
        af_asset_run_free(&run);
        fprintf(stderr, "arcforge: out of memory\n");
        return 1;
    }
    af_json *rep = af_report("render", aid0, NULL, st);
    int rc = emit_status(rep);
    af_asset_run_free(&run);
    return rc;
}

/* ---- lint -------------------------------------------------------------- */

/* cmd_lint (arcforge_ref.py:2899): check every file of the three
 * registry globs, compile and test every recipe example, run the size
 * sweep (spec-next 01 §9) over every size-parametric archetype, and
 * print {"status", "asset": "registry", "stage": "lint", "diagnostics",
 * "stats": {archetypes, recipes, styles, sweep}}.
 *
 * Every cross-check runs through validate.c's own statics
 * (af_schema_named / af_check_recipe_doc / af_check_style_pack /
 * af_compile_doc): one implementation, no drift. */

typedef struct {
    int64_t r, c, w, h;
    unsigned char *rgba;   /* owned: w*h*4 bytes */
} sw_cell;

typedef struct {
    char *label;           /* owned */
    af_json *params;       /* owned */
} sw_var;

typedef struct {
    const char *recipe;    /* borrowed: a registry key */
    sw_var *vars;          /* owned */
    size_t nvars;
    int64_t col[3];        /* default / all_min / all_max column, -1 = none */
} sw_rec;

static const char *const SWEEP_ANIMS[] = {"idle", "walk", "attack",
                                          "hurt", "death"};
#define SWEEP_NANIM (sizeof SWEEP_ANIMS / sizeof SWEEP_ANIMS[0])

/* put() through a local: the slot is cleared the moment the node is
 * handed over, so the failure path can never free it twice. */
#define TAKE(o, k, slot)                                                       \
    do {                                                                       \
        af_json *_n = (slot);                                                  \
        (slot) = NULL;                                                         \
        if (put((o), (k), _n)) goto fail;                                      \
    } while (0)

static int cmp_strp(const void *a, const void *b) {
    const char *const *x = (const char *const *)a;
    const char *const *y = (const char *const *)b;
    return strcmp(*x, *y);
}

static int cmp_i64(const void *a, const void *b) {
    int64_t x = *(const int64_t *)a, y = *(const int64_t *)b;
    return x < y ? -1 : x > y ? 1 : 0;
}

static int cmp_cell(const void *a, const void *b) {
    const sw_cell *x = (const sw_cell *)a, *y = (const sw_cell *)b;
    if (x->r != y->r) return x->r < y->r ? -1 : 1;
    if (x->c != y->c) return x->c < y->c ? -1 : 1;
    return 0;
}

/* The object's keys in Python's sorted() order: UTF-8 byte order IS
 * code-point order, so strcmp sorts exactly like Python's str order.
 * Returns a heap array of BORROWED key pointers (NULL only on OOM). */
static const char **sorted_keys(const af_json *obj, size_t *n) {
    *n = 0;
    if (!obj || obj->type != AF_JSON_OBJECT) return NULL;
    size_t m = obj->n / 2;
    const char **ks = (const char **)malloc((m ? m : 1) * sizeof *ks);
    if (!ks) return NULL;
    for (size_t i = 0; i < m; i++) ks[i] = obj->items[2 * i]->s;
    qsort(ks, m, sizeof *ks, cmp_strp);
    *n = m;
    return ks;
}

/* sorted(keys(obj))[0] -- NULL when the object is empty (the oracle's
 * IndexError, a traceback). */
static const char *first_key(const af_json *obj) {
    const char *best = NULL;
    if (!obj || obj->type != AF_JSON_OBJECT) return NULL;
    for (size_t i = 0; i + 1 < obj->n; i += 2) {
        const af_json *k = obj->items[i];
        if (k->type == AF_JSON_STRING && (!best || strcmp(k->s, best) < 0))
            best = k->s;
    }
    return best;
}

/* a heap copy of `s` */
static char *dup_str(const char *s) {
    size_t n = strlen(s);
    char *d = (char *)malloc(n + 1);
    if (d) memcpy(d, s, n + 1);
    return d;
}

/* "a" + "b" as a JSON string node */
static af_json *jstr2(const char *a, const char *b) {
    char *s = cat2(a, b);
    if (!s) return NULL;
    af_json *v = af_json_str(s);
    free(s);
    return v;
}

/* str(v) for a sweep label: strings as themselves, ints in decimal,
 * bools True/False, null None -- the value shapes a registry parameter
 * can hold (anything else is a document the oracle formats with
 * repr(), which this does not reproduce: a traceback). */
static int py_str(const af_json *v, char *buf, size_t sz) {
    switch (v->type) {
    case AF_JSON_STRING:
        snprintf(buf, sz, "%s", v->s);
        return 0;
    case AF_JSON_INT:
        snprintf(buf, sz, "%lld", (long long)v->i);
        return 0;
    case AF_JSON_BOOL:
        snprintf(buf, sz, "%s", v->b ? "True" : "False");
        return 0;
    case AF_JSON_NULL:
        snprintf(buf, sz, "None");
        return 0;
    default:
        return -1;
    }
}

/* sorted({d["code"] for d in a} ++ {d["code"] for d in b}) -- the codes
 * array every sweep row carries. */
static af_json *codes_of2(const af_json *a, const af_json *b) {
    size_t na = a ? a->n : 0, nb = b ? b->n : 0, cap = na + nb;
    const char **cs = (const char **)malloc((cap ? cap : 1) * sizeof *cs);
    if (!cs) return NULL;
    size_t m = 0;
    for (size_t pass = 0; pass < 2; pass++) {
        const af_json *d = pass ? b : a;
        size_t n = pass ? nb : na;
        for (size_t i = 0; i < n; i++) {
            const af_json *c = af_json_get(d->items[i], "code");
            if (c && c->type == AF_JSON_STRING) cs[m++] = c->s;
        }
    }
    qsort(cs, m, sizeof *cs, cmp_strp);
    af_json *out = af_json_arr();
    for (size_t i = 0; out && i < m; i++) {
        if (i && !strcmp(cs[i], cs[i - 1])) continue; /* set semantics */
        af_json *s = af_json_str(cs[i]);
        if (!s || af_json_arr_push(out, s)) {
            af_json_free(s);
            af_json_free(out);
            out = NULL;
        }
    }
    free(cs);
    return out;
}

static af_json *codes_of(const af_json *d) { return codes_of2(d, NULL); }

/* p_at(): <base_path>/sweep/<size>/<feature>/<label><p> -- the sweep's
 * diagnostic pointer (arcforge_ref.py:2347). */
static char *p_at(const char *base, int64_t sv, const char *feature,
                  const char *label, const char *p) {
    size_t n = strlen(base) + strlen(feature) + strlen(label) + strlen(p) + 64;
    char *s = (char *)malloc(n);
    if (!s) return NULL;
    snprintf(s, n, "%s/sweep/%lld/%s/%s%s", base, (long long)sv, feature,
             label, p);
    return s;
}

/* an int field of an object (the oracle's ir["W"], KeyError -> -1) */
static int jint(const af_json *o, const char *k, int64_t *out) {
    const af_json *v = o ? af_json_get(o, k) : NULL;
    if (!v || v->type != AF_JSON_INT) return -1;
    *out = v->i;
    return 0;
}

/* ---- sweep: the spec-next 01 §9 helpers ------------------------------- */

/* sweep_sizes(arch) (arcforge_ref.py:2240): size.min, size.max and every
 * class boundary on both sides (max, max+1), kept inside [min, max],
 * sorted, deduplicated. NULL when the oracle would raise. */
static af_json *sweep_sizes(const af_json *arch) {
    const af_json *spec = af_json_get(arch, "size");
    if (!spec || spec->type != AF_JSON_OBJECT || !spec->n) return NULL;
    const char *primary = spec->items[0]->s;
    const af_json *ps = af_json_get(spec, primary);
    const af_json *lo_n = ps ? af_json_get(ps, "min") : NULL;
    const af_json *hi_n = ps ? af_json_get(ps, "max") : NULL;
    if (!lo_n || !hi_n || lo_n->type != AF_JSON_INT ||
        hi_n->type != AF_JSON_INT)
        return NULL;
    int64_t lo = lo_n->i, hi = hi_n->i;
    size_t cap = 8, n = 0;
    int64_t *vals = (int64_t *)malloc(cap * sizeof *vals);
    if (!vals) return NULL;
    int bad = 0;
    /* one candidate, filtered to [lo, hi] */
#define PUSH_SIZE(v)                                                           \
    do {                                                                       \
        int64_t _v = (v);                                                      \
        if (_v >= lo && _v <= hi) {                                            \
            if (n == cap) {                                                    \
                size_t _c = cap * 2;                                           \
                int64_t *_nv = (int64_t *)realloc(vals, _c * sizeof *vals);    \
                if (!_nv) { bad = 1; break; }                                  \
                vals = _nv;                                                    \
                cap = _c;                                                      \
            }                                                                  \
            vals[n++] = _v;                                                    \
        }                                                                      \
    } while (0)
    PUSH_SIZE(lo);
    PUSH_SIZE(hi);
    const af_json *classes = af_json_get(arch, "classes");
    if (classes && classes->type == AF_JSON_ARRAY && !bad) {
        for (size_t i = 0; i < classes->n && !bad; i++) {
            const af_json *c = classes->items[i];
            const af_json *mx =
                c && c->type == AF_JSON_OBJECT ? af_json_get(c, "max") : NULL;
            if (!mx || mx->type != AF_JSON_INT) { /* c["max"] KeyError */
                bad = 1;
                break;
            }
            PUSH_SIZE(mx->i);
            PUSH_SIZE(mx->i + 1);
        }
    } else if (classes && classes->type != AF_JSON_NULL) {
        bad = 1; /* for c in None / c["max"] on a key: a traceback */
    }
#undef PUSH_SIZE
    if (bad) {
        free(vals);
        return NULL;
    }
    qsort(vals, n, sizeof *vals, cmp_i64);
    af_json *out = af_json_arr();
    for (size_t i = 0; out && i < n; i++) {
        if (i && vals[i] == vals[i - 1]) continue; /* set semantics */
        af_json *v = af_json_int(vals[i]);
        if (!v || af_json_arr_push(out, v)) {
            af_json_free(v);
            af_json_free(out);
            out = NULL;
        }
    }
    free(vals);
    return out;
}

/* [key, label, value] -- one entry of the sweep's `singles` list. Takes
 * ownership of `v`. */
static af_json *triple(const char *k, const char *label, af_json *v) {
    af_json *a = af_json_arr();
    af_json *ks = af_json_str(k);
    af_json *ls = af_json_str(label);
    if (!a || !ks || !ls) {
        af_json_free(a);
        af_json_free(ks);
        af_json_free(ls);
        af_json_free(v);
        return NULL;
    }
    if (af_json_arr_push(a, ks)) {
        af_json_free(ks);
        goto fail;
    }
    if (af_json_arr_push(a, ls)) {
        af_json_free(ls);
        goto fail;
    }
    if (af_json_arr_push(a, v)) {
        af_json_free(v);
        goto fail;
    }
    return a;
fail:
    af_json_free(a);
    return NULL;
}

/* sweep_extremes(specs, avail, style) (arcforge_ref.py:2252): the
 * derived extreme parameter sets: mins/maxs are objects, singles an
 * array of [key, label, value] triples. Returns 0, or -1 when the
 * oracle would raise (a missing bound, a wrong type). */
static int sweep_extremes(const af_json *specs, const af_json *avail,
                          const af_json *style, af_json **mins_out,
                          af_json **maxs_out, af_json **singles_out) {
    *mins_out = *maxs_out = *singles_out = NULL;
    af_json *mins = af_json_obj(), *maxs = af_json_obj();
    af_json *singles = af_json_arr();
    if (!mins || !maxs || !singles) goto fail;
    size_t nk = 0;
    const char **ks = sorted_keys(specs, &nk);
    if (!ks) goto fail;
    const af_json *ramps = af_json_get(style, "ramps");
    const af_json *outline = af_json_get(style, "outline");
    const af_json *olramp = outline ? af_json_get(outline, "ramp") : NULL;
    int rc = 0;
    for (size_t i = 0; i < nk && !rc; i++) {
        const char *k = ks[i];
        const af_json *s = af_json_get(specs, k);
        const af_json *tn =
            s && s->type == AF_JSON_OBJECT ? af_json_get(s, "type") : NULL;
        if (!tn || tn->type != AF_JSON_STRING) { /* s["type"] KeyError */
            rc = -1;
            break;
        }
        const char *t = tn->s;
        if (!strcmp(t, "percent")) {
            const af_json *of = af_json_get(s, "of");
            if (!of || of->type == AF_JSON_NULL) continue; /* None not in */
            if (of->type != AF_JSON_STRING) { rc = -1; break; } /* unhashable */
            if (!af_json_get(avail, of->s)) continue;
            const af_json *lo = af_json_get(s, "min");
            const af_json *hi = af_json_get(s, "max");
            af_json *lv = lo ? af_json_clone(lo) : af_json_int(0);
            af_json *hv = hi ? af_json_clone(hi) : af_json_int(100);
            if (!lv || !hv) {
                af_json_free(lv);
                af_json_free(hv);
                rc = -1;
                break;
            }
            if (put(mins, k, lv)) { /* put() consumed lv */
                af_json_free(hv);
                rc = -1;
                break;
            }
            if (put(maxs, k, hv)) {
                af_json_free(hv);
                rc = -1;
                break;
            }
        } else if (!strcmp(t, "int")) {
            const af_json *lo = af_json_get(s, "min");
            const af_json *hi = af_json_get(s, "max");
            if (!lo || !hi) { rc = -1; break; }
            if (put(mins, k, af_json_clone(lo)) ||
                put(maxs, k, af_json_clone(hi))) {
                rc = -1;
                break;
            }
        } else if (!strcmp(t, "bool")) {
            if (put(mins, k, af_json_bool(0)) ||
                put(maxs, k, af_json_bool(1))) {
                rc = -1;
                break;
            }
            af_json *t1 = triple(k, "false", af_json_bool(0));
            af_json *t2 = triple(k, "true", af_json_bool(1));
            if (!t1 || !t2 || af_json_arr_push(singles, t1)) {
                af_json_free(t1);
                af_json_free(t2);
                rc = -1;
                break;
            }
            if (af_json_arr_push(singles, t2)) {
                af_json_free(t2);
                rc = -1;
                break;
            }
        } else {
            /* enum | ramp (arcforge_ref.py:2269): an enum keeps every
             * declared value, a ramp keeps only ramps the style has. */
            af_json *vals = af_json_arr();
            if (!vals) { rc = -1; break; }
            if (!strcmp(t, "enum")) {
                const af_json *vs = af_json_get(s, "values");
                if (!vs || vs->type != AF_JSON_ARRAY) {
                    af_json_free(vals);
                    rc = -1;
                    break;
                }
                for (size_t j = 0; j < vs->n && !rc; j++) {
                    af_json *c = af_json_clone(vs->items[j]);
                    if (!c || af_json_arr_push(vals, c)) {
                        af_json_free(c);
                        rc = -1;
                    }
                }
            } else {
                const af_json *allow = af_json_get(s, "allow");
                int used = 0;
                if (allow && allow->type == AF_JSON_ARRAY && allow->n) {
                    for (size_t j = 0; j < allow->n && !rc; j++) {
                        af_json *c = af_json_clone(allow->items[j]);
                        if (!c || af_json_arr_push(vals, c)) {
                            af_json_free(c);
                            rc = -1;
                        }
                    }
                    used = 1;
                }
                if (!used && !rc) {
                    /* sorted(style["ramps"]) minus the outline's ramp */
                    if (!ramps || ramps->type != AF_JSON_OBJECT ||
                        !olramp || olramp->type != AF_JSON_STRING) {
                        af_json_free(vals);
                        rc = -1;
                        break;
                    }
                    size_t nr = 0;
                    const char **rk = sorted_keys(ramps, &nr);
                    if (!rk) {
                        af_json_free(vals);
                        rc = -1;
                        break;
                    }
                    for (size_t j = 0; j < nr && !rc; j++)
                        if (strcmp(rk[j], olramp->s)) {
                            af_json *c = af_json_str(rk[j]);
                            if (!c || af_json_arr_push(vals, c)) {
                                af_json_free(c);
                                rc = -1;
                            }
                        }
                    free(rk);
                }
                if (!rc) { /* keep only ramps the style actually has */
                    if (!ramps || ramps->type != AF_JSON_OBJECT) {
                        af_json_free(vals);
                        rc = -1;
                        break;
                    }
                    size_t keep = 0;
                    for (size_t j = 0; j < vals->n; j++) {
                        const af_json *v = vals->items[j];
                        if (v->type == AF_JSON_STRING &&
                            af_json_get(ramps, v->s))
                            vals->items[keep++] = vals->items[j];
                        else
                            af_json_free(vals->items[j]);
                    }
                    vals->n = keep;
                }
            }
            if (rc) {
                af_json_free(vals);
                break;
            }
            if (!vals->n) { /* if not vals: continue */
                af_json_free(vals);
                continue;
            }
            af_json *first = af_json_clone(vals->items[0]);
            af_json *last = af_json_clone(vals->items[vals->n - 1]);
            if (!first || !last) {
                af_json_free(first);
                af_json_free(last);
                af_json_free(vals);
                rc = -1;
                break;
            }
            if (put(mins, k, first)) { /* consumed */
                af_json_free(last);
                af_json_free(vals);
                rc = -1;
                break;
            }
            if (put(maxs, k, last)) {
                af_json_free(last);
                af_json_free(vals);
                rc = -1;
                break;
            }
            for (size_t j = 0; j < vals->n && !rc; j++) {
                char lv[128];
                if (py_str(vals->items[j], lv, sizeof lv)) rc = -1;
                else {
                    af_json *tp = triple(k, lv, af_json_clone(vals->items[j]));
                    if (!tp || af_json_arr_push(singles, tp)) {
                        af_json_free(tp);
                        rc = -1;
                    }
                }
            }
            af_json_free(vals);
        }
    }
    free(ks);
    if (rc) goto fail;
    *mins_out = mins;
    *maxs_out = maxs;
    *singles_out = singles;
    return 0;
fail:
    af_json_free(mins);
    af_json_free(maxs);
    af_json_free(singles);
    return -1;
}

/* One variant of a recipe's sweep set, deduplicated by parameter VALUE
 * (the oracle's json.dumps(params, sort_keys=True) keeps the first;
 * af_json_equal compares objects by key, so key order cannot split two
 * equal parameter sets). Takes ownership of `params`. */
static int add_var(sw_var **vars, size_t *n, size_t *cap, const char *label,
                   af_json *params) {
    if (!params) return -1;
    for (size_t i = 0; i < *n; i++)
        if (af_json_equal((*vars)[i].params, params)) {
            af_json_free(params); /* keep the first occurrence */
            return 0;
        }
    if (*n == *cap) {
        size_t nc = *cap ? *cap * 2 : 8;
        sw_var *nv = (sw_var *)realloc(*vars, nc * sizeof *nv);
        if (!nv) {
            af_json_free(params);
            return -1;
        }
        *vars = nv;
        *cap = nc;
    }
    char *l = dup_str(label);
    if (!l) {
        af_json_free(params);
        return -1;
    }
    (*vars)[*n].label = l;
    (*vars)[*n].params = params;
    (*n)++;
    return 0;
}

static void free_vars(sw_var *vars, size_t n) {
    for (size_t i = 0; i < n; i++) {
        free(vars[i].label);
        af_json_free(vars[i].params);
    }
    free(vars);
}

/* The oracle's sweep doc(size, cell, features) (arcforge_ref.py:2336):
 * a 2.1 asset at one size, one canvas and one recipe feature. Takes
 * ownership of `features`; NULL when the oracle would raise. */
static af_json *sweep_doc(const char *name, const char *style_name,
                          const char *primary, int64_t size_val,
                          const af_json *cell, af_json *features,
                          const af_json *arch) {
    af_json *a = af_json_obj(), *asset = af_json_obj();
    af_json *target = af_json_obj(), *an = af_json_obj();
    af_json *sz = af_json_obj();
    af_json *dcell = cell ? af_json_clone(cell) : NULL;
    af_json *anims = NULL;
    if (!a || !asset || !target || !an || !sz || !dcell) goto fail;

    if (put(a, "arcforge", af_json_str("2.1"))) goto fail;
    if (put(asset, "id", jstr2("sweep.", name))) goto fail;
    if (put(asset, "type", af_json_str("character"))) goto fail;
    if (put(asset, "version", af_json_str("1.0.0"))) goto fail;
    if (put(target, "profile", af_json_str("arcade1-draft"))) goto fail;
    TAKE(target, "canvas", dcell);
    if (put(target, "clip_policy", af_json_str("error"))) goto fail;
    if (put(an, "name", af_json_str(name))) goto fail;
    if (put(sz, primary, af_json_int(size_val))) goto fail;
    TAKE(an, "size", sz);

    /* animations: the archetype's own, in SWEEP_ANIM_NAMES order */
    const af_json *aan = af_json_get(arch, "animations");
    if (aan && aan->type != AF_JSON_OBJECT && aan->type != AF_JSON_ARRAY)
        goto fail; /* n in None: a TypeError */
    if (aan)
        for (size_t i = 0; i < SWEEP_NANIM; i++) {
            const char *n = SWEEP_ANIMS[i];
            int hit = 0;
            if (aan->type == AF_JSON_OBJECT)
                hit = af_json_get(aan, n) != NULL;
            else
                for (size_t j = 0; j < aan->n && !hit; j++)
                    hit = aan->items[j]->type == AF_JSON_STRING &&
                          !strcmp(aan->items[j]->s, n);
            if (!hit) continue;
            af_json *t = af_json_obj();
            if (!t) goto fail;
            if (put(t, "template", af_json_str(n))) {
                af_json_free(t);
                goto fail;
            }
            if (!anims) {
                anims = af_json_obj();
                if (!anims) {
                    af_json_free(t);
                    goto fail;
                }
            }
            if (put(anims, n, t)) goto fail; /* put() consumed t */
        }

    TAKE(a, "asset", asset);
    TAKE(a, "target", target);
    if (put(a, "style_pack", af_json_str(style_name))) goto fail;
    TAKE(a, "archetype", an);
    TAKE(a, "features", features);
    if (anims) TAKE(a, "animations", anims);
    return a;
fail:
    af_json_free(a);
    af_json_free(asset);
    af_json_free(target);
    af_json_free(an);
    af_json_free(sz);
    af_json_free(dcell);
    af_json_free(anims);
    af_json_free(features);
    return NULL;
}

/* failed(): the sweep's compile-failure path -- re-path the selected
 * diagnostics of `src` under <base>/sweep/<size>/body/default, move them
 * into `diags`, and append {"size", "error"} to `rows`. `src` keeps only
 * the diagnostics that were not selected (the oracle reuses the same
 * dicts, then drops the source list). */
static int sweep_failed(af_json *diags, af_json *rows, af_json *src,
                        int skip_cell_diag, const char *base_path, int64_t sv,
                        const char *why) {
    size_t w = 0;
    for (size_t i = 0; i < src->n; i++) {
        af_json *d = src->items[i];
        const af_json *c = af_json_get(d, "code");
        if (skip_cell_diag && c && c->type == AF_JSON_STRING &&
            !strcmp(c->s, "E_CELL_TOO_SMALL")) {
            src->items[w++] = d; /* kept in the source list */
            continue;
        }
        const af_json *p = af_json_get(d, "path");
        char *np = p_at(base_path, sv, "body", "default",
                        p && p->type == AF_JSON_STRING ? p->s : "");
        if (!np) return -1;
        af_json *nv = af_json_str(np);
        free(np);
        if (!nv) return -1;
        if (af_json_obj_set(d, "path", nv)) { /* only an OOM can fail here */
            af_json_free(nv);
            return -1;
        }
        src->items[i] = NULL;
        if (af_json_arr_push(diags, d)) {
            af_json_free(d);
            return -1;
        }
    }
    src->n = w;
    af_json *row = af_json_obj();
    if (!row) return -1;
    if (put(row, "size", af_json_int(sv))) {
        af_json_free(row);
        return -1;
    }
    if (put(row, "error", af_json_str(why))) {
        af_json_free(row);
        return -1;
    }
    if (af_json_arr_push(rows, row)) {
        af_json_free(row);
        return -1;
    }
    return 0;
}

/* one sheet cell: a copy of the frame's RGBA */
static int add_cell(sw_cell **cells, size_t *n, size_t *cap, int64_t r,
                    int64_t c, int64_t w, int64_t h,
                    const unsigned char *rgba) {
    if (w < 0 || h < 0 || (h && w > INT64_MAX / (4 * h))) return -1;
    size_t need = (size_t)(w * h * 4);
    unsigned char *cp = (unsigned char *)malloc(need ? need : 1);
    if (!cp) return -1;
    memcpy(cp, rgba, need);
    if (*n == *cap) {
        size_t nc = *cap ? *cap * 2 : 8;
        sw_cell *na = (sw_cell *)realloc(*cells, nc * sizeof *na);
        if (!na) {
            free(cp);
            return -1;
        }
        *cells = na;
        *cap = nc;
    }
    (*cells)[*n].r = r;
    (*cells)[*n].c = c;
    (*cells)[*n].w = w;
    (*cells)[*n].h = h;
    (*cells)[*n].rgba = cp;
    (*n)++;
    return 0;
}

/* write_contact_sheet(path, cells, nrows, ncols) (arcforge_ref.py:2282):
 * one row per size, columns = body + per-recipe variants, cells centred
 * horizontally and bottom-aligned in their row band, written as a 4x
 * PNG on the dark backdrop. */
static int write_contact_sheet(const char *path, const sw_cell *cells,
                               size_t ncells, int64_t nrows, int64_t ncols) {
    if (nrows <= 0 || ncols <= 0) return -1;
    const int64_t pad = 2;
    int64_t *colw = (int64_t *)malloc((size_t)ncols * sizeof *colw);
    int64_t *rowh = (int64_t *)malloc((size_t)nrows * sizeof *rowh);
    if (!colw || !rowh) {
        free(colw);
        free(rowh);
        return -1;
    }
    for (int64_t i = 0; i < ncols; i++) colw[i] = 8;
    for (int64_t i = 0; i < nrows; i++) rowh[i] = 8;
    for (size_t i = 0; i < ncells; i++) {
        if (cells[i].c < 0 || cells[i].c >= ncols || cells[i].r < 0 ||
            cells[i].r >= nrows) {
            free(colw);
            free(rowh);
            return -1;
        }
        if (cells[i].w > colw[cells[i].c]) colw[cells[i].c] = cells[i].w;
        if (cells[i].h > rowh[cells[i].r]) rowh[cells[i].r] = cells[i].h;
    }
    int64_t W = pad * (ncols + 1), H = pad * (nrows + 1);
    for (int64_t i = 0; i < ncols; i++) W += colw[i];
    for (int64_t i = 0; i < nrows; i++) H += rowh[i];
    unsigned char *buf = (unsigned char *)calloc((size_t)(W * H * 4), 1);
    int rc = -1;
    if (buf) {
        sw_cell *sorted_c = (sw_cell *)malloc((ncells ? ncells : 1) *
                                              sizeof *sorted_c);
        if (sorted_c) {
            if (ncells) memcpy(sorted_c, cells, ncells * sizeof *sorted_c);
            qsort(sorted_c, ncells, sizeof *sorted_c, cmp_cell);
            rc = 0;
            for (size_t i = 0; i < ncells && !rc; i++) {
                const sw_cell *s = &sorted_c[i];
                int64_t x0 = pad, y0 = pad;
                for (int64_t c = 0; c < s->c; c++) x0 += colw[c];
                for (int64_t r = 0; r < s->r; r++) y0 += rowh[r];
                x0 += (colw[s->c] - s->w) / 2;
                y0 += rowh[s->r] - s->h;
                if (x0 < 0 || y0 < 0 || x0 + s->w > W || y0 + s->h > H) {
                    rc = -1;
                    break;
                }
                for (int64_t y = 0; y < s->h; y++)
                    memcpy(buf + (size_t)(((y0 + y) * W + x0) * 4),
                           s->rgba + (size_t)(y * s->w * 4),
                           (size_t)(s->w * 4));
            }
            free(sorted_c);
        }
        if (!rc) {
            static const unsigned char bg[3] = {52, 56, 72};
            rc = af_png_write(path, W, H, buf, 4, bg);
        }
        free(buf);
    }
    free(colw);
    free(rowh);
    return rc;
}

/* sweep_archetype(arch, reg, base_path, out_dir, root)
 * (arcforge_ref.py:2303): the size sweep of one archetype. Returns the
 * diagnostics array (owned), or NULL when the oracle would raise (a
 * traceback: exit 1, empty stdout). *summary_out gets the stats entry,
 * or NULL for a size-less archetype (the oracle's ([], None)). */
/* mirror asymmetry of one rendered frame (defined below) */
static int64_t body_asymmetry(const af_gmap *g, int64_t axis);

static af_json *sweep_archetype(const af_json *arch, const af_json *reg,
                                const char *base_path, const char *out_dir,
                                const char *root, af_json **summary_out) {
    af_json *diags = NULL, *sizes = NULL, *avail = NULL, *rows = NULL;
    af_json *summary = NULL, *table = NULL, *columns = NULL, *ssizes = NULL;
    sw_cell *cells = NULL;
    size_t ncells = 0, ccap = 0;
    sw_rec *recs = NULL;
    const char **sel = NULL;
    char **cols = NULL;
    char *sheet = NULL, *tpath = NULL, *rs_buf = NULL, *rt_buf = NULL;
    size_t nsel = 0, ncols = 0;
    int rc = -1;

    *summary_out = NULL;
    diags = af_json_arr();
    if (!diags) return NULL;

    const af_json *specs = af_json_get(arch, "size");
    if (!specs || !af_truthy(specs)) { /* not size_specs: ([], None) */
        *summary_out = NULL;
        return diags;
    }
    if (specs->type != AF_JSON_OBJECT) goto fail; /* next(iter(list)) ... */

    const af_json *namen = af_json_get(arch, "archetype");
    if (!namen || namen->type != AF_JSON_STRING) goto fail;
    const char *name = namen->s;
    const char *primary = specs->items[0]->s; /* document order */

    if (mkdir_p(out_dir)) goto fail;

    const af_json *styles = af_json_get(reg, "styles");
    const char *style_name = styles ? first_key(styles) : NULL;
    const af_json *style = style_name ? af_json_get(styles, style_name) : NULL;
    if (!style) goto fail; /* sorted(reg["styles"])[0] IndexError */

    const af_json *canvas = af_json_get(arch, "canvas");
    const af_json *dcell = canvas ? af_json_get(canvas, "default") : NULL;
    if (!dcell) goto fail;

    sizes = sweep_sizes(arch);
    if (!sizes) goto fail;

    /* avail = size params | archetype params | metric names */
    avail = af_json_obj();
    if (!avail) goto fail;
    for (size_t i = 0; i + 1 < specs->n; i += 2)
        if (put(avail, specs->items[i]->s, af_json_int(1))) goto fail;
    const af_json *pspec = af_json_get(arch, "params");
    if (!pspec) { /* absent -> {} */
    } else if (pspec->type == AF_JSON_OBJECT) {
        for (size_t i = 0; i + 1 < pspec->n; i += 2)
            if (put(avail, pspec->items[i]->s, af_json_int(1))) goto fail;
    } else {
        goto fail; /* set(None) / set("string"): a traceback */
    }
    const af_json *metrics = af_json_get(arch, "metrics");
    if (metrics && metrics->type == AF_JSON_ARRAY) {
        for (size_t i = 0; i < metrics->n; i++) {
            const af_json *m = metrics->items[i];
            if (!m || m->type != AF_JSON_ARRAY || !m->n) goto fail;
            if (m->items[0]->type == AF_JSON_STRING &&
                put(avail, m->items[0]->s, af_json_int(1)))
                goto fail;
        }
    } else if (metrics && metrics->type != AF_JSON_NULL) {
        goto fail; /* for m in None: a traceback */
    }

    /* the recipes that apply to this archetype, sorted by name */
    const af_json *recipes = af_json_get(reg, "recipes");
    if (!recipes || recipes->type != AF_JSON_OBJECT) goto fail;
    size_t nnames = 0;
    const char **allr = sorted_keys(recipes, &nnames);
    if (!allr) goto fail;
    sel = (const char **)malloc((nnames ? nnames : 1) * sizeof *sel);
    if (!sel) {
        free(allr);
        goto fail;
    }
    for (size_t i = 0; i < nnames; i++) {
        const af_json *rec = af_json_get(recipes, allr[i]);
        const af_json *ap = rec ? af_json_get(rec, "applies_to") : NULL;
        if (!ap || ap->type != AF_JSON_ARRAY) {
            free(allr);
            goto fail;
        }
        for (size_t j = 0; j < ap->n; j++)
            if (ap->items[j]->type == AF_JSON_STRING &&
                !strcmp(ap->items[j]->s, name)) {
                sel[nsel++] = allr[i];
                break;
            }
    }
    free(allr);

    /* per recipe: the extreme parameter sets, deduplicated */
    recs = (sw_rec *)calloc(nsel ? nsel : 1, sizeof *recs);
    if (!recs) goto fail;
    for (size_t j = 0; j < nsel; j++) {
        recs[j].col[0] = recs[j].col[1] = recs[j].col[2] = -1;
        const char *rname = sel[j];
        const af_json *rec = af_json_get(recipes, rname);
        const af_json *psp = rec ? af_json_get(rec, "parameters") : NULL;
        if (!psp || psp->type != AF_JSON_OBJECT) goto fail;
        af_json *mins = NULL, *maxs = NULL, *singles = NULL;
        if (sweep_extremes(psp, avail, style, &mins, &maxs, &singles))
            goto fail;
        sw_var *vars = NULL;
        size_t nv = 0, vcap = 0;
        if (add_var(&vars, &nv, &vcap, "default", af_json_obj())) goto fail;
        const af_json *exs = af_json_get(rec, "examples");
        if (!exs || exs->type != AF_JSON_ARRAY) {
            free_vars(vars, nv);
            goto fail;
        }
        for (size_t e = 0; e < exs->n; e++) {
            char lab[48];
            snprintf(lab, sizeof lab, "example#%zu", e + 1);
            if (exs->items[e]->type != AF_JSON_OBJECT ||
                add_var(&vars, &nv, &vcap, lab,
                        af_json_clone(exs->items[e]))) {
                free_vars(vars, nv);
                goto fail;
            }
        }
        af_json *m = mins;
        mins = NULL;
        if (add_var(&vars, &nv, &vcap, "all_min", m)) {
            free_vars(vars, nv);
            goto fail;
        }
        af_json *x = maxs;
        maxs = NULL;
        if (add_var(&vars, &nv, &vcap, "all_max", x)) {
            free_vars(vars, nv);
            goto fail;
        }
        for (size_t s = 0; s < singles->n; s++) {
            const af_json *t = singles->items[s];
            char lab[320];
            if (!t || t->type != AF_JSON_ARRAY || t->n != 3 ||
                t->items[0]->type != AF_JSON_STRING ||
                t->items[1]->type != AF_JSON_STRING) {
                free_vars(vars, nv);
                goto fail;
            }
            snprintf(lab, sizeof lab, "%s=%s", t->items[0]->s,
                     t->items[1]->s);
            {   /* params are {k: v}, not the bare value */
                af_json *one = af_json_obj();
                af_json *vv = af_json_clone(t->items[2]);
                if (!one || !vv || put(one, t->items[0]->s, vv)) {
                    af_json_free(one);
                    af_json_free(vv);
                    free_vars(vars, nv);
                    goto fail;
                }
                if (add_var(&vars, &nv, &vcap, lab, one)) {
                    af_json_free(one);
                    free_vars(vars, nv);
                    goto fail;
                }
            }
        }
        af_json_free(singles);
        recs[j].recipe = rname;
        recs[j].vars = vars;
        recs[j].nvars = nv;
    }

    /* columns = ["body"] + each recipe's default/all_min/all_max */
    cols = (char **)malloc((1 + (nsel ? nsel : 1) * 3) * sizeof *cols);
    if (!cols) goto fail;
    cols[ncols] = dup_str("body");
    if (!cols[ncols]) goto fail;
    ncols++;
    for (size_t j = 0; j < nsel; j++)
        for (size_t v = 0; v < recs[j].nvars; v++) {
            const char *lb = recs[j].vars[v].label;
            int idx = !strcmp(lb, "default")   ? 0
                      : !strcmp(lb, "all_min") ? 1
                      : !strcmp(lb, "all_max") ? 2
                                               : -1;
            if (idx < 0 || recs[j].col[idx] >= 0) continue;
            recs[j].col[idx] = (int64_t)ncols;
            size_t n = strlen(recs[j].recipe) + strlen(lb) + 2;
            cols[ncols] = (char *)malloc(n);
            if (!cols[ncols]) goto fail;
            snprintf(cols[ncols], n, "%s:%s", recs[j].recipe, lb);
            ncols++;
        }

    rows = af_json_arr();
    if (!rows) goto fail;

    /* ---- every size -------------------------------------------------- */
    for (size_t ri = 0; ri < sizes->n; ri++) {
        int64_t sv = 0;
        const af_json *svn = sizes->items[ri];
        if (!svn || svn->type != AF_JSON_INT) goto fail;
        sv = svn->i;
        af_json *cell = NULL, *ir0 = NULL, *d0 = NULL;

        /* cell probe: canvas.default, else the min_cell the diagnostic
         * reports (arcforge_ref.py:2374) */
        af_json *dc =
            sweep_doc(name, style_name, primary, sv, dcell, af_json_arr(), arch);
        if (!dc) goto size_fail;
        d0 = af_compile_doc(dc, reg, root, &ir0);
        af_json_free(dc);
        if (!d0) goto size_fail; /* traceback */
        if (!ir0) {
            size_t nsmall = 0, nother = 0;
            const af_json *first_small = NULL;
            for (size_t i = 0; i < d0->n; i++) {
                const af_json *c = af_json_get(d0->items[i], "code");
                if (c && c->type == AF_JSON_STRING &&
                    !strcmp(c->s, "E_CELL_TOO_SMALL")) {
                    if (!first_small) first_small = d0->items[i];
                    nsmall++;
                } else {
                    nother++;
                }
            }
            if (!(nsmall && !nother)) {
                if (sweep_failed(diags, rows, d0, nother > 0, base_path, sv,
                                 "compile failed at canvas.default"))
                    goto size_fail;
                af_json_free(d0);
                d0 = NULL;
                goto size_next;
            }
            const af_json *expc =
                first_small ? af_json_get(first_small, "expected") : NULL;
            if (!expc || expc->type != AF_JSON_ARRAY) goto size_fail;
            cell = af_json_clone(expc);
            if (!cell) goto size_fail;
            af_json_free(d0);
            d0 = NULL;
            dc = sweep_doc(name, style_name, primary, sv, cell,
                           af_json_arr(), arch);
            if (!dc) goto size_fail;
            d0 = af_compile_doc(dc, reg, root, &ir0);
            af_json_free(dc);
            if (!d0) goto size_fail;
            if (!ir0) {
                if (sweep_failed(diags, rows, d0, 0, base_path, sv,
                                 "compile failed at min_cell"))
                    goto size_fail;
                af_json_free(d0);
                d0 = NULL;
                goto size_next;
            }
        } else {
            /* cell = ir0.min_cell or canvas.default */
            const af_json *mc = af_json_get(ir0, "min_cell");
            cell = (mc && af_truthy(mc)) ? af_json_clone(mc)
                                         : af_json_clone(dcell);
            if (!cell) goto size_fail;
            if (!af_json_equal(cell, dcell)) {
                af_json_free(d0);
                d0 = NULL;
                /* the canvas.default probe's IR is superseded by the
                 * min_cell compile below: af_compile_doc overwrites
                 * *ir_out, so free it first or it leaks (M5.2 finding:
                 * sweep of a sized archetype, ~915 KB under lint) */
                af_json_free(ir0);
                ir0 = NULL;
                dc = sweep_doc(name, style_name, primary, sv, cell,
                               af_json_arr(), arch);
                if (!dc) goto size_fail;
                d0 = af_compile_doc(dc, reg, root, &ir0);
                af_json_free(dc);
                if (!d0) goto size_fail;
                if (!ir0) {
                    if (sweep_failed(diags, rows, d0, 0, base_path, sv,
                                     "compile failed at min_cell"))
                        goto size_fail;
                    af_json_free(d0);
                    d0 = NULL;
                    goto size_next;
                }
            }
        }

        /* ---- body: palette/clipping + mirror symmetry ---------------- */
        af_renders *R = NULL;
        if (af_render_all(ir0, &R)) goto size_fail;
        af_json *res = NULL, *bdiags = NULL;
        if (af_run_tests(ir0, R, &res, &bdiags)) {
            af_renders_free(R);
            goto size_fail;
        }
        af_json_free(res);
        af_json_free(d0); /* a successful probe's diags are dropped */
        d0 = NULL;
        af_json *bcodes = codes_of(bdiags);
        if (!bcodes) {
            af_renders_free(R);
            af_json_free(bdiags);
            goto size_fail;
        }
        int64_t asym = 0;
        const af_json *sym = af_json_get(arch, "symmetric");
        if (sym && af_truthy(sym)) {
            int64_t W0 = 0;
            if (jint(ir0, "W", &W0)) {
                af_json_free(bcodes);
                af_renders_free(R);
                goto size_fail;
            }
            const af_json *env = af_json_get(ir0, "env");
            const af_json *cx = env ? af_json_get(env, "cx") : NULL;
            int64_t axis = cx && cx->type == AF_JSON_INT ? cx->i : W0 / 2;
            asym = body_asymmetry(&R->frames[0].grid, axis);
            if (asym) {
                char *p = p_at(base_path, sv, "body", "default", "/symmetry");
                char msg[320];
                snprintf(msg, sizeof msg,
                         "body is not mirror-symmetric about x=%lld at %s=%lld",
                         (long long)axis, primary, (long long)sv);
                af_json *d =
                    p ? af_diag("E_BODY_ASYMMETRY", p, msg, af_json_int(asym),
                                af_json_int(0), NULL, NULL)
                      : NULL;
                free(p);
                if (!d || af_json_arr_push(diags, d)) {
                    af_json_free(d);
                    af_json_free(bcodes);
                    af_renders_free(R);
                    goto size_fail;
                }
            }
        }
        char *pfx = p_at(base_path, sv, "body", "default", "");
        if (!pfx) {
            af_json_free(bcodes);
            af_renders_free(R);
            goto size_fail;
        }
        af_prefixed_push(diags, bdiags, pfx); /* frees bdiags */
        free(pfx);

        int64_t W0 = 0, H0 = 0;
        if (jint(ir0, "W", &W0) || jint(ir0, "H", &H0)) {
            af_json_free(bcodes);
            af_renders_free(R);
            goto size_fail;
        }
        if (add_cell(&cells, &ncells, &ccap, (int64_t)ri, 0, W0, H0,
                     R->frames[0].rgba)) {
            af_json_free(bcodes);
            af_renders_free(R);
            goto size_fail;
        }

        /* row = {size, cell, body, recipes} */
        af_json *row = af_json_obj(), *body = af_json_obj();
        af_json *rrecs = af_json_obj(), *cw = iarr(W0, H0);
        if (!row || !body || !rrecs || !cw) {
            af_json_free(row);
            af_json_free(body);
            af_json_free(rrecs);
            af_json_free(cw);
            af_json_free(bcodes);
            af_renders_free(R);
            goto size_fail;
        }
        if (put(body, "asymmetric_px", af_json_int(asym))) goto body_fail;
        TAKE(body, "codes", bcodes);
        if (put(row, "size", af_json_int(sv))) goto body_fail;
        TAKE(row, "cell", cw);
        TAKE(row, "body", body);
        /* "recipes" joins `row` only after the loop below has filled
         * `rrecs` -- TAKE clears the source slot, so transferring it here
         * would leave the loop with nowhere to write. Key order is
         * preserved either way (size, cell, body, recipes). */

        /* ---- every applicable recipe alone, at its extremes ---------- */
        for (size_t j = 0; j < nsel && row; j++) {
            const char *rname = recs[j].recipe;
            const af_json *rec = af_json_get(recipes, rname);
            const af_json *span = rec ? af_json_get(rec, "sizes") : NULL;
            int64_t slo = 0, shi = 0;
            int inside = 1;
            if (span) {
                const af_json *lo = af_json_get(span, "min");
                const af_json *hi = af_json_get(span, "max");
                if (span->type != AF_JSON_OBJECT || !lo || !hi ||
                    lo->type != AF_JSON_INT || hi->type != AF_JSON_INT)
                    goto body_fail;
                slo = lo->i;
                shi = hi->i;
                inside = slo <= sv && sv <= shi;
            }
            af_json *rrow = af_json_obj();
            if (!rrow) goto body_fail;
            for (size_t v = 0; v < recs[j].nvars && rrow; v++) {
                const char *label = recs[j].vars[v].label;
                if (!inside) {
                    /* {"skipped": "outside sizes <min>..<max>"} */
                    char msg[128];
                    af_json *o = af_json_obj();
                    snprintf(msg, sizeof msg, "outside sizes %lld..%lld",
                             (long long)slo, (long long)shi);
                    if (!o || put(o, "skipped", af_json_str(msg)) ||
                        put(rrow, label, o)) {
                        af_json_free(o);
                        goto body_fail;
                    }
                    continue;
                }
                af_json *feat = af_json_obj();
                af_json *pc = af_json_clone(recs[j].vars[v].params);
                af_json *feats = af_json_arr();
                if (!feat || !pc || !feats) {
                    af_json_free(feat);
                    af_json_free(pc);
                    af_json_free(feats);
                    goto body_fail;
                }
                if (put(feat, "recipe", af_json_str(rname))) {
                    af_json_free(feat);
                    af_json_free(pc);
                    af_json_free(feats);
                    goto body_fail;
                }
                TAKE(feat, "params", pc);
                if (af_json_arr_push(feats, feat)) {
                    af_json_free(feat);
                    af_json_free(pc);
                    af_json_free(feats);
                    goto body_fail;
                }
                feat = NULL; /* feats owns it now */

                af_json *dv = NULL, *irv = NULL;
                af_json *dc2 = sweep_doc(name, style_name, primary, sv, cell,
                                         feats, arch);
                feats = NULL; /* sweep_doc took it */
                if (!dc2) goto body_fail;
                dv = af_compile_doc(dc2, reg, root, &irv);
                af_json_free(dc2);
                if (!dv) goto body_fail; /* traceback */
                if (!irv) {
                    af_json *codes = codes_of(dv);
                    char *pf = p_at(base_path, sv, rname, label, "");
                    af_json *o = af_json_obj();
                    if (!codes || !pf || !o || put(o, "codes", codes) ||
                        put(rrow, label, o)) {
                        af_json_free(codes);
                        free(pf);
                        af_json_free(o);
                        goto body_fail;
                    }
                    af_prefixed_push(diags, dv, pf); /* frees dv */
                    free(pf);
                    continue;
                }
                af_renders *R2 = NULL;
                if (af_render_all(irv, &R2)) {
                    af_json_free(dv);
                    af_json_free(irv);
                    goto body_fail;
                }
                af_json *res2 = NULL, *v2 = NULL;
                if (af_run_tests(irv, R2, &res2, &v2)) {
                    af_renders_free(R2);
                    af_json_free(dv);
                    af_json_free(irv);
                    goto body_fail;
                }
                af_json_free(res2);
                af_json *codes = codes_of2(dv, v2);
                int idx = !strcmp(label, "default")   ? 0
                          : !strcmp(label, "all_min") ? 1
                          : !strcmp(label, "all_max") ? 2
                                                      : -1;
                if (idx >= 0 && recs[j].col[idx] >= 0) {
                    int64_t W2 = 0, H2 = 0;
                    if (jint(irv, "W", &W2) || jint(irv, "H", &H2) ||
                        add_cell(&cells, &ncells, &ccap, (int64_t)ri,
                                 recs[j].col[idx], W2, H2,
                                 R2->frames[0].rgba)) {
                        af_json_free(codes);
                        af_renders_free(R2);
                        af_json_free(dv);
                        af_json_free(v2);
                        af_json_free(irv);
                        goto body_fail;
                    }
                }
                char *pf = p_at(base_path, sv, rname, label, "");
                af_json *o = af_json_obj();
                if (!codes || !pf || !o || put(o, "codes", codes) ||
                    put(rrow, label, o)) {
                    af_json_free(codes);
                    free(pf);
                    af_json_free(o);
                    af_renders_free(R2);
                    af_json_free(dv);
                    af_json_free(v2);
                    af_json_free(irv);
                    goto body_fail;
                }
                af_prefixed_push(diags, dv, pf);  /* frees dv */
                af_prefixed_push(diags, v2, pf);  /* frees v2 */
                free(pf);
                af_renders_free(R2);
                af_json_free(irv);
            }
            if (!rrow) goto body_fail;
            af_json *slot = rrow;
            rrow = NULL;
            if (put(rrecs, rname, slot)) {
                af_json_free(slot);
                goto body_fail;
            }
        }
        if (!rrecs || !row) goto body_fail;
        TAKE(row, "recipes", rrecs);
        af_json *rs = row;
        row = NULL;
        if (af_json_arr_push(rows, rs)) {
            af_json_free(rs);
            goto body_fail;
        }
        af_renders_free(R);
        bcodes = NULL; /* consumed by TAKE above */
        rrecs = NULL;
        body = NULL;
        cw = NULL;
        goto size_next;

    body_fail:
        af_json_free(bcodes);
        af_json_free(cw);
        af_json_free(body);
        af_json_free(rrecs);
        af_json_free(row);
        af_renders_free(R);
        goto size_fail;

    size_fail:
            af_json_free(cell);
        af_json_free(ir0);
        af_json_free(d0);
        goto fail;

    size_next:
        af_json_free(cell);
        af_json_free(ir0);
        af_json_free(d0);
    }

    /* ---- contact sheet + table (arcforge_ref.py:2444) ---------------- */
    {
        char *a = cat2(out_dir, "/");
        char *b = a ? cat2(a, name) : NULL;
        sheet = b ? cat2(b, ".contact_sheet.png") : NULL;
        free(a);
        free(b);
        char *c = cat2(out_dir, "/");
        char *d = c ? cat2(c, name) : NULL;
        tpath = d ? cat2(d, ".table.json") : NULL;
        free(c);
        free(d);
    }
    if (!sheet || !tpath) goto fail;
    if (write_contact_sheet(sheet, cells, ncells, (int64_t)sizes->n,
                            (int64_t)ncols))
        goto fail;

    columns = af_json_obj();
    if (!columns) goto fail;
    if (put(columns, "archetype", af_json_str(name))) goto fail;
    if (put(columns, "primary_size", af_json_str(primary))) goto fail;
    ssizes = af_json_clone(sizes); /* TAKE below clears `sizes` */
    if (!ssizes) goto fail;
    TAKE(columns, "sizes", sizes);
    af_json *colarr = af_json_arr();
    if (!colarr) goto fail;
    for (size_t i = 0; i < ncols; i++) {
        af_json *s = af_json_str(cols[i]);
        if (!s || af_json_arr_push(colarr, s)) {
            af_json_free(s);
            goto fail;
        }
    }
    TAKE(columns, "columns", colarr);
    TAKE(columns, "rows", rows);
    table = columns;
    columns = NULL;
    {
        char *text = af_json_write(table, 2);
        if (!text) goto fail;
        size_t tn = strlen(text);
        if (!af_write_allowed(tpath)) { free(text); goto fail; } /* M5.2b */
        FILE *f = fopen(tpath, "wb");
        int wok = f && fwrite(text, 1, tn, f) == tn;
        if (f && fputc('\n', f) == EOF) wok = 0;
        if (f && fclose(f) != 0) wok = 0;
        free(text);
        if (!wok) goto fail;
    }

    /* rel(): ROOT-relative when the file sits under the root */
    size_t rl = strlen(root);
    const char *rs = sheet, *rt = tpath;
    if (!strncmp(sheet, root, rl) && sheet[rl] == '/') {
        rs_buf = dup_str(sheet + rl + 1);
        if (!rs_buf) goto fail;
        rs = rs_buf;
    }
    if (!strncmp(tpath, root, rl) && tpath[rl] == '/') {
        rt_buf = dup_str(tpath + rl + 1);
        if (!rt_buf) goto fail;
        rt = rt_buf;
    }
    if (!rs_buf && !(rs_buf = dup_str(rs))) goto fail;
    if (!rt_buf && !(rt_buf = dup_str(rt))) goto fail;

    summary = af_json_obj();
    if (!summary) goto fail;
    {
        int sf_bad = put(summary, "sizes", ssizes); /* consumed either way */
        ssizes = NULL;
        if (sf_bad) goto fail;
    }
    {
        af_json *rn = af_json_arr();
        if (!rn) goto fail;
        for (size_t j = 0; j < nsel; j++) {
            af_json *s = af_json_str(sel[j]);
            if (!s || af_json_arr_push(rn, s)) {
                af_json_free(s);
                goto fail;
            }
        }
        if (put(summary, "recipes", rn)) {
            af_json_free(rn);
            goto fail;
        }
    }
    if (put(summary, "cells", af_json_int((int64_t)ncells))) goto fail;
    if (put(summary, "sheet", af_json_str(rs))) goto fail;
    if (put(summary, "table", af_json_str(rt))) goto fail;
    rc = 0;
    goto cleanup;

fail:
    rc = -1;
cleanup:
    free(rs_buf);
    free(rt_buf);
    free(sheet);
    free(tpath);
    af_json_free(ssizes);
    af_json_free(sizes);
    af_json_free(avail);
    af_json_free(rows);
    af_json_free(columns);
    af_json_free(table);
    if (cells)
        for (size_t i = 0; i < ncells; i++) free(cells[i].rgba);
    free(cells);
    if (recs)
        for (size_t j = 0; j < nsel; j++) free_vars(recs[j].vars, recs[j].nvars);
    free(recs);
    free(sel);
    if (cols)
        for (size_t i = 0; i < ncols; i++) free(cols[i]);
    free(cols);
    if (rc == 0) { /* `diags` and `summary` are the caller's now */
        *summary_out = summary;
        return diags;
    }
    af_json_free(diags);
    af_json_free(summary);
    return NULL;
}

/* body_asymmetry(grid, axis) (arcforge_ref.py:2229): pixels whose mirror
 * twin is missing or carries a different (ramp, tone) -- colour only.
 * A count, so the walk's slot order cannot matter. */
typedef struct {
    const af_gmap *g;
    int64_t axis;
    int64_t bad;
} asym_ctx;

static void asym_cb(void *ctx, int64_t x, int64_t y, const af_pix *v) {
    asym_ctx *c = (asym_ctx *)ctx;
    af_pix m;
    if (!af_grid_lookup(c->g, 2 * c->axis - x, y, &m)) {
        c->bad++;
        return;
    }
    const char *r1 = v->ramp, *r2 = m.ramp, *t1 = v->tone, *t2 = m.tone;
    int same_r = r1 == r2 || (r1 && r2 && !strcmp(r1, r2));
    int same_t = t1 == t2 || (t1 && t2 && !strcmp(t1, t2));
    if (!same_r || !same_t) c->bad++;
}

static int64_t body_asymmetry(const af_gmap *g, int64_t axis) {
    asym_ctx c = {g, axis, 0};
    af_grid_walk(g, asym_cb, &c);
    return c.bad;
}

/* The oracle's lint example document (arcforge_ref.py:2919): a 2.0 asset
 * at the archetype's default canvas with clip_policy "warn", one recipe
 * feature holding the example's parameters. NULL when the oracle would
 * raise. */
static af_json *lint_example_doc(const char *rname, const char *style_name,
                                 const af_json *canvas, const char *aname,
                                 const af_json *ex) {
    af_json *a = af_json_obj(), *asset = af_json_obj();
    af_json *target = af_json_obj(), *arch = af_json_obj();
    af_json *feats = af_json_arr(), *feat = af_json_obj();
    af_json *dcell = canvas ? af_json_clone(canvas) : NULL;
    af_json *params = ex ? af_json_clone(ex) : NULL;
    if (!a || !asset || !target || !arch || !feats || !feat || !dcell ||
        !params)
        goto fail;
    if (put(a, "arcforge", af_json_str("2.0"))) goto fail;
    if (put(asset, "id", jstr2("lint.", rname))) goto fail;
    if (put(asset, "type", af_json_str("character"))) goto fail;
    if (put(asset, "version", af_json_str("1.0.0"))) goto fail;
    if (put(target, "profile", af_json_str("arcade1-draft"))) goto fail;
    TAKE(target, "canvas", dcell);
    if (put(target, "clip_policy", af_json_str("warn"))) goto fail;
    if (put(arch, "name", af_json_str(aname))) goto fail;
    if (put(feat, "recipe", af_json_str(rname))) goto fail;
    TAKE(feat, "params", params);
    if (af_json_arr_push(feats, feat)) {
        af_json_free(feat);
        goto fail;
    }
    feat = NULL;
    TAKE(a, "asset", asset);
    TAKE(a, "target", target);
    if (put(a, "style_pack", af_json_str(style_name))) goto fail;
    TAKE(a, "archetype", arch);
    TAKE(a, "features", feats);
    return a;
fail:
    af_json_free(a);
    af_json_free(asset);
    af_json_free(target);
    af_json_free(arch);
    af_json_free(feats);
    af_json_free(feat);
    af_json_free(dcell);
    af_json_free(params);
    return NULL;
}

/* cmd_lint: the whole registry walk. Returns the oracle's exit code; a
 * traceback is an exit 1 with an EMPTY stdout (only a stderr note). */
int af_cmd_lint(const char *argv0) {
    af_find_root(argv0);
    char regdir[1200], err[512];
    snprintf(regdir, sizeof regdir, "%s/registry", af_root());
    af_registry *reg = af_registry_load(regdir, err, sizeof err);
    if (!reg) {
        fprintf(stderr, "arcforge: lint: %s\n", err);
        return 1;
    }
    af_json *view = af_registry_json(reg, err, sizeof err);
    if (!view) {
        af_registry_free(reg);
        fprintf(stderr, "arcforge: lint: %s\n", err);
        return 1;
    }

    af_json *diags = af_json_arr();
    af_json *sweep_stats = af_json_obj();
    if (!diags || !sweep_stats) {
        af_json_free(diags);
        af_json_free(sweep_stats);
        af_json_free(view);
        af_registry_free(reg);
        fprintf(stderr, "arcforge: out of memory\n");
        return 1;
    }

    /* ---- the three globs, in file order (arcforge_ref.py:2902) ------- */
    for (size_t i = 0; i < reg->n_archetypes; i++) {
        af_json *d = af_schema_named(reg->archetypes[i].doc,
                                     "archetype.schema.json",
                                     reg->archetypes[i].rel);
        if (!d) goto traceback;
        move_all(diags, d);
        af_json_free(d);
    }
    for (size_t i = 0; i < reg->n_recipes; i++) {
        af_json *d = af_check_recipe_doc(reg->recipes[i].doc,
                                         reg->recipes[i].rel);
        if (!d) goto traceback;
        move_all(diags, d);
        af_json_free(d);
    }
    for (size_t i = 0; i < reg->n_styles; i++) {
        char *pfx = cat2(reg->styles[i].rel, ":");
        if (!pfx) goto traceback;
        af_json *d = af_check_style_pack(reg->styles[i].doc, view, pfx);
        free(pfx);
        if (!d) goto traceback;
        move_all(diags, d);
        af_json_free(d);
    }
    af_registry_free(reg);
    reg = NULL;

    const af_json *recipes = af_json_get(view, "recipes");
    const af_json *arches = af_json_get(view, "archetypes");
    const af_json *styles = af_json_get(view, "styles");
    if (!recipes || !arches || !styles) goto traceback;
    const char *style_name = first_key(styles); /* sorted(styles)[0] */
    if (!style_name) goto traceback;

    /* ---- every recipe example (arcforge_ref.py:2917) ----------------- */
    for (size_t i = 0; i + 1 < recipes->n; i += 2) {
        const char *rname = recipes->items[i]->s;
        const af_json *rec = recipes->items[i + 1];
        const af_json *exs = af_json_get(rec, "examples");
        const af_json *applies = af_json_get(rec, "applies_to");
        if (!exs || exs->type != AF_JSON_ARRAY || !applies ||
            applies->type != AF_JSON_ARRAY || !applies->n ||
            applies->items[0]->type != AF_JSON_STRING)
            goto traceback;
        const af_json *arch0 = af_json_get(arches, applies->items[0]->s);
        const af_json *canvas = arch0 ? af_json_get(arch0, "canvas") : NULL;
        const af_json *dcell = canvas ? af_json_get(canvas, "default") : NULL;
        if (!dcell) goto traceback;
        for (size_t e = 0; e < exs->n; e++) {
            char pfx[512];
            snprintf(pfx, sizeof pfx, "recipe:%s:example#%zu", rname, e);
            af_json *doc = lint_example_doc(rname, style_name, dcell,
                                            applies->items[0]->s,
                                            exs->items[e]);
            if (!doc) goto traceback;
            af_json *ir = NULL;
            af_json *d = af_compile_doc(doc, view, af_root(), &ir);
            af_json_free(doc);
            if (!d) goto traceback;
            af_prefixed_push(diags, d, pfx); /* frees d */
            if (ir) {
                af_renders *R = NULL;
                if (af_render_all(ir, &R)) {
                    af_json_free(ir);
                    goto traceback;
                }
                af_json *res = NULL, *td = NULL;
                if (af_run_tests(ir, R, &res, &td)) {
                    af_renders_free(R);
                    af_json_free(ir);
                    goto traceback;
                }
                af_json_free(res);
                af_renders_free(R);
                af_prefixed_push(diags, td, pfx); /* frees td */
            }
            af_json_free(ir);
        }
    }

    /* ---- the size sweep over every sized archetype (arcforge_ref.py:2937) */
    size_t na = 0;
    const char **anames = sorted_keys(arches, &na);
    if (!anames) goto traceback;
    char outdir[1400];
    snprintf(outdir, sizeof outdir, "%s/out/sweep", af_root());
    for (size_t i = 0; i < na; i++) {
        const af_json *arch = af_json_get(arches, anames[i]);
        if (!arch || !af_json_get(arch, "size")) continue;
        char *bp = cat2("archetype:", anames[i]);
        if (!bp) {
            free(anames);
            goto traceback;
        }
        af_json *summary = NULL;
        af_json *d = sweep_archetype(arch, view, bp, outdir, af_root(),
                                     &summary);
        free(bp);
        if (!d) {
            free(anames);
            goto traceback;
        }
        move_all(diags, d);
        af_json_free(d);
        if (summary && put(sweep_stats, anames[i], summary)) {
            af_json_free(summary);
            free(anames);
            goto traceback;
        }
    }
    free(anames);

    /* ---- the report (arcforge_ref.py:2947) --------------------------- */
    {
        af_json *stats = af_json_obj();
        int bad = !stats;
        if (!bad) bad = put(stats, "archetypes",
                            af_json_int((int64_t)(arches->n / 2)));
        if (!bad) bad = put(stats, "recipes",
                            af_json_int((int64_t)(recipes->n / 2)));
        if (!bad) bad = put(stats, "styles",
                            af_json_int((int64_t)(styles->n / 2)));
        if (!bad) bad = put(stats, "sweep", sweep_stats);
        sweep_stats = NULL; /* put() consumed it either way */
        if (bad) {
            af_json_free(stats);
            af_json_free(sweep_stats);
            af_json_free(diags);
            af_json_free(view);
            fprintf(stderr, "arcforge: out of memory\n");
            return 1;
        }
        af_json *rep = af_report("lint", af_json_str("registry"), diags,
                                 stats);
        int rc = emit_status(rep);
        af_json_free(view);
        return rc;
    }

traceback:
    fprintf(stderr, "arcforge: lint: registry failure\n");
    af_json_free(diags);
    af_json_free(sweep_stats);
    af_json_free(view);
    af_registry_free(reg);
    return 1;
}

/* ---- sweep ------------------------------------------------------------- */

/* cmd_sweep (arcforge_ref.py:2953): the size sweep of ONE archetype
 * document, `arcforge sweep ARCHETYPE.json`.
 *
 * The document is read from the path exactly as given (cwd-relative --
 * the oracle's load_asset() does not join ROOT), the report's `asset` is
 * the raw `archetype` field (a string for a real archetype; `arch.get`'s
 * "?" default when the key is absent), and the contact sheet + table land
 * under <root>/out/sweep (the oracle's ROOT / "out" / "sweep", which is
 * root-relative even from a foreign cwd).
 *
 * Three exit paths, exactly the oracle's:
 *   schema diagnostics  -> report("sweep", <raw field>, diags), no stats,
 *                         exit 1 (the report's own status decides);
 *   a sweep that ran    -> report("sweep", <name>, diags, stats=summary
 *                         or {}), exit 0 on PASS, 1 on FAIL;
 *   anything the oracle
 *   would raise on      -> exit 1 with an EMPTY stdout. */
int af_cmd_sweep(const char *path, const char *argv0) {
    af_find_root(argv0);

    af_json *doc = read_json(path);
    if (!doc || doc->type != AF_JSON_OBJECT) {
        af_json_free(doc);
        fprintf(stderr, "arcforge: sweep: cannot read %s\n", path);
        return 1;
    }

    char regdir[1200], err[512];
    snprintf(regdir, sizeof regdir, "%s/registry", af_root());
    af_registry *reg = af_registry_load(regdir, err, sizeof err);
    if (!reg) {
        af_json_free(doc);
        fprintf(stderr, "arcforge: sweep: %s\n", err);
        return 1;
    }
    af_json *view = af_registry_json(reg, err, sizeof err);
    if (!view) {
        af_registry_free(reg);
        af_json_free(doc);
        fprintf(stderr, "arcforge: sweep: %s\n", err);
        return 1;
    }

    /* report() takes `asset` by value: the raw field, else "?" */
    const af_json *name_n = af_json_get(doc, "archetype");
    af_json *asset = name_n ? af_json_clone(name_n) : af_json_str("?");
    if (!asset) goto traceback;

    af_json *diags = af_schema_named(doc, "archetype.schema.json", "");
    if (!diags) goto traceback;
    if (diags->n) { /* the early return: no stats key at all */
        af_json *rep = af_report("sweep", asset, diags, NULL);
        asset = NULL;
        int rc = emit_status(rep);
        af_json_free(view);
        af_registry_free(reg);
        af_json_free(doc);
        return rc;
    }
    af_json_free(diags);
    diags = NULL;

    if (!name_n || name_n->type != AF_JSON_STRING) goto traceback;
    char *bp = cat2("archetype:", name_n->s);
    if (!bp) goto traceback;
    char outdir[1400];
    snprintf(outdir, sizeof outdir, "%s/out/sweep", af_root());

    af_json *summary = NULL;
    af_json *sd = sweep_archetype(doc, view, bp, outdir, af_root(), &summary);
    free(bp);
    if (!sd) goto traceback;

    /* stats = summary or {} -- an empty object, never "no key" */
    af_json *stats = summary;
    summary = NULL;
    if (!stats) stats = af_json_obj();
    if (!stats) {
        af_json_free(sd);
        goto traceback;
    }
    af_json *rep = af_report("sweep", asset, sd, stats); /* consumes all */
    int rc = emit_status(rep);
    af_json_free(view);
    af_registry_free(reg);
    af_json_free(doc);
    return rc;

traceback:
    fprintf(stderr, "arcforge: sweep: %s: not a sweepable archetype\n", path);
    af_json_free(asset);
    af_json_free(summary);
    af_json_free(view);
    af_registry_free(reg);
    af_json_free(doc);
    return 1;
}

/* ---- patch (M5.1: RFC 6902 JSON Patch) ------------------------------- *
 *
 * arcforge patch ASSET PATCHFILE: apply every op of an RFC 6902 document
 * to ASSET and print the result -- the oracle's cmd_patch. The first
 * failing op prints a stage-"patch" report and exits 1; nothing is ever
 * written back (v1 has no --in-place). The diagnostic `path` points INTO
 * THE PATCH DOCUMENT (the op index and the field at fault), not into the
 * asset: an asset may be any JSON, and the failing op is what an agent
 * needs. An unreadable file is the oracle's traceback (exit 1, empty
 * stdout, a stderr note); a patch file that exists but is not valid JSON
 * is a structured E_PATCH_PARSE instead, because that is what an agent
 * can act on. */

/* The six ops in RFC 6902 section order (the oracle's PATCH_OPS). */
static const char *const PATCH_OPS[6] =
    {"add", "remove", "replace", "move", "copy", "test"};
enum { OP_ADD, OP_REMOVE, OP_REPLACE, OP_MOVE, OP_COPY, OP_TEST };

/* type(x).__name__ the way the oracle's _typename() spells it. */
static const char *p_typename(const af_json *v) {
    if (!v) return "null";
    switch (v->type) {
    case AF_JSON_NULL: return "null";
    case AF_JSON_BOOL: return "boolean";
    case AF_JSON_INT: return "integer";
    case AF_JSON_FLOAT: return "number";
    case AF_JSON_STRING: return "string";
    case AF_JSON_ARRAY: return "array";
    case AF_JSON_OBJECT: return "object";
    }
    return "null";
}

/* observed/expected carry scalars only (the oracle's _p_scalar): NULL
 * drops the field the way D() drops a JSON null. */
static af_json *p_scalar(const af_json *v) {
    if (!v) return NULL;
    switch (v->type) {
    case AF_JSON_BOOL: return af_json_bool(v->b);
    case AF_JSON_INT: return af_json_int(v->i);
    case AF_JSON_FLOAT: return af_json_float(v->d);
    case AF_JSON_STRING: return af_json_str(v->s);
    default: return NULL;
    }
}

/* _lit(): the compact JSON encoding of a string (dump_json(v, None) --
 * af_json_write(v, -1)). Caller frees. */
static char *p_lit(const char *s) {
    af_json *n = af_json_str(s);
    if (!n) return NULL;
    char *t = af_json_write(n, -1);
    af_json_free(n);
    return t;
}

/* snprintf(msg, n, fmt, _lit(s)) -- the oracle's f"...{_p_lit(x)}...".
 * fmt's ONLY conversion is %s (the encoded form). */
static void p_fmt(char *msg, size_t n, const char *fmt, const char *s) {
    char *lit = p_lit(s);
    snprintf(msg, n, fmt, lit ? lit : "null");
    free(lit);
}

/* E_PATCH_PARSE: expected {shape}, got {typename}. */
static af_json *pp_type(const char *path, const af_json *v, const char *shape) {
    char msg[256];
    snprintf(msg, sizeof msg, "expected %s, got %s", shape, p_typename(v));
    return af_diag("E_PATCH_PARSE", path, msg, p_scalar(v),
                   af_json_str(shape), NULL, NULL);
}

/* E_PATCH_PARSE: '{k}' is a required property. */
static af_json *pp_required(const char *path, const char *k) {
    char msg[256];
    snprintf(msg, sizeof msg, "'%s' is a required property", k);
    return af_diag("E_PATCH_PARSE", path, msg, NULL, af_json_str(k), NULL, NULL);
}

/* E_PATCH_PARSE: invalid JSON pointer {lit}. */
static af_json *pp_ptr(const char *path, const char *p) {
    char msg[512];
    p_fmt(msg, sizeof msg, "invalid JSON pointer %s", p);
    return af_diag("E_PATCH_PARSE", path, msg, af_json_str(p), NULL, NULL, NULL);
}

/* E_PATCH_OP: expected one of [RFC order], got {lit}. The ops array is
 * written first (af_diag takes ownership of it as `expected`). */
static af_json *pp_op(const char *path, const char *op) {
    af_json *ops = af_json_arr();
    for (int k = 0; k < 6 && ops; k++)
        if (af_json_arr_push(ops, af_json_str(PATCH_OPS[k]))) {
            af_json_free(ops);
            ops = NULL;
        }
    if (!ops) return NULL;
    char *lexp = af_json_write(ops, -1);
    char *lgot = p_lit(op);
    char msg[512];
    snprintf(msg, sizeof msg, "expected one of %s, got %s",
             lexp ? lexp : "null", lgot ? lgot : "null");
    free(lexp);
    free(lgot);
    return af_diag("E_PATCH_OP", path, msg, af_json_str(op), ops, NULL, NULL);
}

/* E_PATCH_TARGET: observed = the pointer string. */
static af_json *pp_target(const char *path, const char *p, const char *msg) {
    return af_diag("E_PATCH_TARGET", path, msg, af_json_str(p), NULL, NULL, NULL);
}

/* RFC 6901 -> token list. Returns 0 with heap tokens (*toks, *ntok,
 * free with p_toks_free), or -1 for bad syntax (a ~ that is not ~0/~1,
 * no leading '/'; OOM is conflated with a syntax error the way
 * af_json_parse conflates it). "" is the root: zero tokens. */
static int p_ptr_tokens(const char *p, char ***toks, size_t *ntok) {
    *toks = NULL;
    *ntok = 0;
    if (!*p) return 0;
    if (*p != '/') return -1;
    size_t n = 0, cap = 0, cn = 0, cc = 0;
    char **out = NULL;
    char *cur = NULL;
    int bad = 0;
    for (size_t i = 1; ; i++) {
        char c = p[i];
        if (c == '\0' || c == '/') {          /* flush the token */
            if (cn + 1 > cc) {
                size_t nc = cc ? cc * 2 : 64;
                char *nb = (char *)realloc(cur, nc);
                if (!nb) { bad = 1; break; }
                cur = nb;
                cc = nc;
            }
            cur[cn] = '\0';
            char *t = (char *)malloc(cn + 1);
            if (!t) { bad = 1; break; }
            memcpy(t, cur, cn + 1);
            if (n == cap) {
                size_t nc = cap ? cap * 2 : 4;
                char **no = (char **)realloc(out, nc * sizeof *no);
                if (!no) { free(t); bad = 1; break; }
                out = no;
                cap = nc;
            }
            out[n++] = t;
            cn = 0;
            if (c == '\0') break;
            continue;
        }
        if (c == '~') {                      /* ~0 -> ~, ~1 -> / */
            char d = p[i + 1];
            if (d == '0') c = '~';
            else if (d == '1') c = '/';
            else { bad = 1; break; }
            i++;
        }
        if (cn + 1 > cc) {
            size_t nc = cc ? cc * 2 : 64;
            char *nb = (char *)realloc(cur, nc);
            if (!nb) { bad = 1; break; }
            cur = nb;
            cc = nc;
        }
        cur[cn++] = c;
    }
    free(cur);
    if (bad) {
        for (size_t k = 0; k < n; k++) free(out[k]);
        free(out);
        return -1;
    }
    *toks = out;
    *ntok = n;
    return 0;
}

static void p_toks_free(char **toks, size_t n) {
    if (!toks) return;
    for (size_t k = 0; k < n; k++) free(toks[k]);
    free(toks);
}

/* RFC 6902 array index: "0" or [1-9][0-9]* (ASCII only -- unicode Nd
 * digits are rejected exactly like the oracle's `tok[0] in "123456789"`),
 * or "-" for append. Returns 0 with *append / *idx set (an overlong
 * digit string saturates to INT64_MAX, which is out of range either
 * way, and the message quotes the TOKEN, not the number), or -1 when
 * the token is not an index. */
static int p_idx_token(const char *t, int *append, int64_t *idx) {
    *append = 0;
    *idx = 0;
    if (!strcmp(t, "-")) { *append = 1; return 0; }
    if (t[0] == '0' && t[1] == '\0') return 0;
    if (t[0] >= '1' && t[0] <= '9') {
        for (const char *q = t; *q; q++)
            if (*q < '0' || *q > '9') return -1;
        errno = 0;
        long long v = strtoll(t, NULL, 10);
        *idx = (errno == ERANGE || v < 0) ? INT64_MAX : (int64_t)v;
        return 0;
    }
    return -1;
}

/* Where a pointer landed: the container + slot to mutate (parent NULL
 * only for the root) and the node it names (NULL = absent/created). */
typedef struct {
    af_json *parent;
    int is_arr;
    int append;        /* the slot was "-" */
    size_t idx;        /* array slot */
    const char *key;   /* object member (lives in the token list) */
    af_json *node;     /* the named value */
} ploc;

/* The oracle's _resolve(): walk toks from d under this op's rules.
 * Returns 0 with *out set, or -1 with *err = an E_PATCH_TARGET (NULL
 * only if af_diag itself ran out of memory). */
static int p_resolve(af_json *d, char **toks, size_t ntok, const char *p,
                     int create, int append_ok, const char *dpath,
                     ploc *out, af_json **err) {
    af_json *cur = d;
    for (size_t k = 0; k < ntok; k++) {
        int last = k + 1 == ntok;
        char *tok = toks[k];
        if (cur->type == AF_JSON_OBJECT) {
            const af_json *v = af_json_get(cur, tok);
            if (v) {
                if (last) {
                    out->parent = cur;
                    out->is_arr = 0;
                    out->append = 0;
                    out->key = tok;
                    out->node = (af_json *)v;
                    return 0;
                }
                cur = (af_json *)v;
            } else if (last && create) {
                out->parent = cur;
                out->is_arr = 0;
                out->append = 0;
                out->key = tok;
                out->node = NULL;
                return 0;
            } else {
                char msg[512];
                p_fmt(msg, sizeof msg, "pointer %s does not resolve", p);
                *err = pp_target(dpath, p, msg);
                return -1;
            }
        } else if (cur->type == AF_JSON_ARRAY) {
            int append;
            int64_t idx;
            if (p_idx_token(tok, &append, &idx) ||
                (append && !(last && append_ok))) {
                char msg[512];
                p_fmt(msg, sizeof msg, "invalid array index %s", tok);
                *err = pp_target(dpath, p, msg);
                return -1;
            }
            if (append) {
                out->parent = cur;
                out->is_arr = 1;
                out->append = 1;
                out->key = NULL;
                out->node = NULL;
                return 0;
            }
            int over = (last && create) ? (idx > (int64_t)cur->n)
                                        : (idx >= (int64_t)cur->n);
            if (over) {
                char msg[512];
                char *lit = p_lit(tok);
                snprintf(msg, sizeof msg,
                         "array index %s is out of range (length %zu)",
                         lit ? lit : "null", cur->n);
                free(lit);
                *err = pp_target(dpath, p, msg);
                return -1;
            }
            if (last) {
                out->parent = cur;
                out->is_arr = 1;
                out->append = 0;
                out->idx = (size_t)idx;
                out->key = NULL;
                out->node = create ? NULL : cur->items[idx];
                return 0;
            }
            cur = cur->items[idx];
        } else {
            char msg[512];
            p_fmt(msg, sizeof msg, "pointer %s does not resolve", p);
            *err = pp_target(dpath, p, msg);
            return -1;
        }
    }
    out->parent = NULL;                     /* the root */
    out->is_arr = 0;
    out->append = 0;
    out->key = NULL;
    out->node = d;
    return 0;
}

/* RFC 6902 test equality (the oracle's _j_eq): numbers compare by
 * mathematical value across int/float (1 == 1.0), booleans never equal
 * numbers, containers compare deeply with object key order ignored,
 * everything else is type-strict. */
static int p_eq(const af_json *a, const af_json *b) {
    if (!a || !b) return a == b;
    if (a->type == AF_JSON_BOOL || b->type == AF_JSON_BOOL)
        return a->type == AF_JSON_BOOL && b->type == AF_JSON_BOOL &&
               a->b == b->b;
    if ((a->type == AF_JSON_INT || a->type == AF_JSON_FLOAT) &&
        (b->type == AF_JSON_INT || b->type == AF_JSON_FLOAT)) {
        if (a->type == AF_JSON_INT && b->type == AF_JSON_INT)
            return a->i == b->i;
        if (a->type == AF_JSON_FLOAT && b->type == AF_JSON_FLOAT)
            return a->d == b->d;
        int64_t i = a->type == AF_JSON_INT ? a->i : b->i;
        double d = a->type == AF_JSON_INT ? b->d : a->d;
        if (d < -9223372036854775808.0 || d >= 9223372036854775808.0)
            return 0;                       /* no int64 equals it */
        int64_t t = (int64_t)d;
        return (double)t == d && t == i;    /* integral, then exact */
    }
    if (a->type != b->type) return 0;
    switch (a->type) {
    case AF_JSON_NULL:
        return 1;
    case AF_JSON_STRING:
        return a->slen == b->slen && !memcmp(a->s, b->s, a->slen);
    case AF_JSON_ARRAY:
        if (a->n != b->n) return 0;
        for (size_t k = 0; k < a->n; k++)
            if (!p_eq(a->items[k], b->items[k])) return 0;
        return 1;
    case AF_JSON_OBJECT: {
        if (a->n != b->n) return 0;
        for (size_t k = 0; k < a->n; k += 2) {
            const af_json *bv = af_json_get(b, a->items[k]->s);
            if (!bv || !p_eq(a->items[k + 1], bv)) return 0;
        }
        return 1;
    }
    default:
        return 0;
    }
}

/* _p_drop: remove the slot `loc` names. */
static int p_drop(const ploc *loc) {
    if (!loc->parent || loc->append) return -1;
    if (!loc->is_arr) return af_json_obj_del(loc->parent, loc->key);
    return af_json_arr_del(loc->parent, loc->idx);
}

/* _p_insert: add shifts the tail (RFC 6902), replace overwrites. */
static int p_insert(const ploc *loc, af_json *value, int replace) {
    if (!loc->parent) return -1;
    if (!loc->is_arr) return af_json_obj_set(loc->parent, loc->key, value);
    if (loc->append) return af_json_arr_push(loc->parent, value);
    if (replace) return af_json_arr_set(loc->parent, loc->idx, value);
    return af_json_arr_insert(loc->parent, loc->idx, value);
}

/* One op (the oracle's _patch_apply body): mutates *dio in place, or
 * swaps it for a root-target op. Returns 0, or -1 with *err_out = the
 * first diagnostic (NULL = OOM). */
static int p_one(af_json **dio, const af_json *raw, const char *ip,
                 af_json **err_out) {
    af_json *d = *dio;
    af_json *err = NULL;
    af_json *value = NULL;                 /* an owned clone, or NULL */
    int owned = 0;
    char **ptoks = NULL, **ftoks = NULL;
    size_t npt = 0, nft = 0;
    char fop[64], fpath[64], ffrom[64];
    snprintf(fop, sizeof fop, "%s/op", ip);
    snprintf(fpath, sizeof fpath, "%s/path", ip);
    snprintf(ffrom, sizeof ffrom, "%s/from", ip);

    const af_json *opn = af_json_get(raw, "op");
    if (!opn) { err = pp_required(ip, "op"); goto fail; }
    if (opn->type != AF_JSON_STRING) { err = pp_type(fop, opn, "string"); goto fail; }
    int opi = -1;
    for (int k = 0; k < 6; k++)
        if (!strcmp(opn->s, PATCH_OPS[k])) { opi = k; break; }
    if (opi < 0) { err = pp_op(fop, opn->s); goto fail; }
    const af_json *pn = af_json_get(raw, "path");
    if (!pn) { err = pp_required(ip, "path"); goto fail; }
    if (pn->type != AF_JSON_STRING) { err = pp_type(fpath, pn, "string"); goto fail; }
    const af_json *fn = NULL;
    if (opi == OP_MOVE || opi == OP_COPY) {
        fn = af_json_get(raw, "from");
        if (!fn) { err = pp_required(ip, "from"); goto fail; }
        if (fn->type != AF_JSON_STRING) { err = pp_type(ffrom, fn, "string"); goto fail; }
    }
    const af_json *vn = NULL;
    if (opi == OP_ADD || opi == OP_REPLACE || opi == OP_TEST) {
        vn = af_json_get(raw, "value");
        if (!vn) { err = pp_required(ip, "value"); goto fail; }
    }
    if (p_ptr_tokens(pn->s, &ptoks, &npt)) { err = pp_ptr(fpath, pn->s); goto fail; }
    if ((opi == OP_MOVE || opi == OP_COPY) &&
        p_ptr_tokens(fn->s, &ftoks, &nft)) {
        err = pp_ptr(ffrom, fn->s);
        goto fail;
    }

    ploc loc;
    if (opi == OP_TEST) {
        if (p_resolve(d, ptoks, npt, pn->s, 0, 0, fpath, &loc, &err)) goto fail;
        if (!p_eq(loc.node, vn)) {
            char msg[512];
            p_fmt(msg, sizeof msg, "value at %s does not match", pn->s);
            err = af_diag("E_PATCH_TEST", ip, msg, p_scalar(loc.node),
                          p_scalar(vn), NULL, NULL);
            goto fail;
        }
        goto ok;
    }

    if (opi == OP_COPY || opi == OP_MOVE) {
        ploc floc;
        if (opi == OP_MOVE && nft == 0) {
            err = pp_target(ffrom, fn->s, "cannot move the root document");
            goto fail;
        }
        if (p_resolve(d, ftoks, nft, fn->s, 0, 0, ffrom, &floc, &err))
            goto fail;
        value = af_json_clone(floc.node);
        if (!value) goto oom;
        owned = 1;
        if (opi == OP_MOVE && p_drop(&floc)) goto oom;
    } else if (opi != OP_REMOVE) {
        value = af_json_clone(vn);         /* add/replace: doc never shares */
        if (!value) goto oom;
        owned = 1;
    }

    if (opi == OP_REMOVE) {
        if (npt == 0) {
            err = pp_target(fpath, pn->s, "cannot remove the root document");
            goto fail;
        }
        if (p_resolve(d, ptoks, npt, pn->s, 0, 0, fpath, &loc, &err))
            goto fail;
        if (p_drop(&loc)) goto oom;
        goto ok;
    }
    if (npt == 0) {                        /* to the root: replace it (RFC) */
        af_json_free(d);
        d = value;
        value = NULL;
        owned = 0;
        goto ok;
    }
    {
        int create = opi != OP_REPLACE;    /* add/copy/move create */
        if (p_resolve(d, ptoks, npt, pn->s, create, opi == OP_ADD,
                      fpath, &loc, &err))
            goto fail;
        if (p_insert(&loc, value, opi == OP_REPLACE)) goto oom;
        value = NULL;
        owned = 0;
    }
ok:
    if (owned) af_json_free(value);
    p_toks_free(ptoks, npt);
    p_toks_free(ftoks, nft);
    *dio = d;
    return 0;
fail:
    if (owned) af_json_free(value);
    p_toks_free(ptoks, npt);
    p_toks_free(ftoks, nft);
    *dio = d;
    *err_out = err;
    return -1;
oom:
    err = NULL;
    goto fail;
}

/* Apply every op in order; the FIRST failure wins (the oracle stops
 * there too). Returns 0, 1 (*err_out set), or 2 (OOM, *err_out NULL). */
static int p_apply(af_json **dio, const af_json *pdoc, af_json **err_out) {
    *err_out = NULL;
    for (size_t i = 0; i < pdoc->n; i++) {
        char ip[32];
        snprintf(ip, sizeof ip, "/%zu", i);
        af_json *raw = pdoc->items[i];
        if (raw->type != AF_JSON_OBJECT) {
            *err_out = pp_type(ip, raw, "object");
            return *err_out ? 1 : 2;
        }
        if (p_one(dio, raw, ip, err_out)) return *err_out ? 1 : 2;
    }
    return 0;
}

/* Read + parse the PATCH file: 0 ok, 1 present but not valid JSON (the
 * structured E_PATCH_PARSE), -1 unreadable (the oracle's traceback:
 * missing, a directory, a permission error). An empty file is 1 --
 * json.loads("") raises JSONDecodeError, it does not traceback. */
static int p_read(const char *path, af_json **out) {
    *out = NULL;
    struct stat st;
    if (stat(path, &st) != 0 || S_ISDIR(st.st_mode)) return -1;
    FILE *f = fopen(path, "rb");
    if (!f) return -1;
    char *buf = NULL;
    size_t n = 0, cap = 0, c;
    while ((c = (size_t)fgetc(f)) != (size_t)EOF) {
        if (n + 1 > cap) {
            size_t nc = cap ? cap * 2 : 4096;
            char *p = (char *)realloc(buf, nc);
            if (!p) { free(buf); fclose(f); return -1; }
            buf = p;
            cap = nc;
        }
        buf[n++] = (char)c;
    }
    int ioerr = ferror(f);
    fclose(f);
    if (ioerr) { free(buf); return -1; }
    if (!buf) return 1;                    /* empty: not valid JSON */
    char err[256];
    int rc = af_json_parse(buf, n, out, err, sizeof err);
    free(buf);
    return rc ? 1 : 0;
}

/* arcforge patch ASSET PATCHFILE -- the patched document on stdout
 * (dump_json, indent=2), exit 0; the first failure as a stage-"patch"
 * report, exit 1. */
int af_cmd_patch(const char *asset, const char *patchfile, const char *argv0) {
    (void)argv0;
    af_json *doc = read_json(asset);
    if (!doc) {
        fprintf(stderr, "arcforge: patch: cannot read %s\n", asset);
        return 1;
    }
    af_json *pdoc = NULL;
    int prc = p_read(patchfile, &pdoc);
    if (prc < 0) {
        af_json_free(doc);
        fprintf(stderr, "arcforge: patch: cannot read %s\n", patchfile);
        return 1;
    }
    af_json *err = NULL;
    int arc;
    if (prc > 0) {
        err = af_diag("E_PATCH_PARSE", "", "patch file is not valid JSON",
                      NULL, NULL, NULL, NULL);
        arc = err ? 1 : 2;
    } else if (pdoc->type != AF_JSON_ARRAY) {
        err = pp_type("", pdoc, "array");
        arc = err ? 1 : 2;
    } else {
        arc = p_apply(&doc, pdoc, &err);
    }
    af_json_free(pdoc);
    if (arc == 2) {
        af_json_free(doc);
        fprintf(stderr, "arcforge: out of memory\n");
        return 1;
    }
    if (arc == 1) {
        af_json *diags = af_json_arr();
        if (!diags || af_json_arr_push(diags, err)) {
            af_json_free(err);
            af_json_free(diags);
            af_json_free(doc);
            fprintf(stderr, "arcforge: out of memory\n");
            return 1;
        }
        af_json *rep = af_report("patch", af_asset_id(doc), diags, NULL);
        af_json_free(doc);
        return emit_status(rep);
    }
    int rc = print_doc(doc);
    af_json_free(doc);
    return rc;
}

/* ---- gen (M5.5): the shipped asset generator --------------------------
 * The oracle is tools/gen_assets.py (AGENTS rule 8: both tools land in
 * one commit, tests/test_m55_gen.py is the differential). Everything
 * observable is the spec:
 *
 *   - draws come ONLY from c/gen/prng.h (the formula of
 *     tools/gen_prng.py; never libm, never entropy) and in the
 *     oracle's order: choice(names) -> make_doc (choice(styles) ->
 *     optional size randint -> sample(sorted params) -> shuffle ->
 *     per-candidate roll60 + sample(recipe params));
 *   - the document's key order is the oracle's dict-literal order, so
 *     af_json_write(doc, 2) + "\n" is byte-identical to
 *     json.dumps(doc, indent=2) + "\n";
 *   - rejection counters are counted per code and printed in the
 *     spec'd order: count descending, ties by code ASCII ascending;
 *   - crash paths (the oracle's uncaught KeyError/IndexError/IOError)
 *     exit 1 with EMPTY stdout and a note on stderr; stdout -- the
 *     `kept K / N` line and the counters -- is printed only after
 *     every kept file and the contact sheet are on disk. */

typedef struct {
    char *code; /* owned */
    int64_t n;
} gen_rej;

static int gen_rej_add(gen_rej **a, size_t *n, size_t *cap,
                       const char *code) {
    for (size_t i = 0; i < *n; i++)
        if (!strcmp((*a)[i].code, code)) {
            (*a)[i].n++;
            return 0;
        }
    if (*n == *cap) {
        size_t nc = *cap ? *cap * 2 : 8;
        gen_rej *na = (gen_rej *)realloc(*a, nc * sizeof *na);
        if (!na) return -1;
        *a = na;
        *cap = nc;
    }
    char *c = dup_str(code);
    if (!c) return -1;
    (*a)[*n].code = c;
    (*a)[*n].n = 1;
    (*n)++;
    return 0;
}

/* Every code of a diagnostics array, counted (the oracle's
 * rejected.update(d["code"] ...)); errors_only mirrors compile_asset's
 * `if d["severity"] == "error"` filter at the compile stage. Returns -1
 * when a diagnostic lacks code/severity -- a KeyError, rc 1. */
static int gen_rej_count(gen_rej **a, size_t *n, size_t *cap,
                         const af_json *diags, int errors_only) {
    for (size_t i = 0; i < diags->n; i++) {
        const af_json *d = diags->items[i];
        if (!d || d->type != AF_JSON_OBJECT) return -1;
        const af_json *sev = af_json_get(d, "severity");
        if (!sev || sev->type != AF_JSON_STRING) return -1;
        if (errors_only && strcmp(sev->s, "error")) continue;
        const af_json *code = af_json_get(d, "code");
        if (!code || code->type != AF_JSON_STRING) return -1;
        if (gen_rej_add(a, n, cap, code->s)) return -1;
    }
    return 0;
}

/* The spec'd counter order (M5.5): count descending, ties by code
 * ascending (strcmp byte order). Codes are unique per row, so this is
 * a total order -- qsort stays deterministic (rule 11). */
static int gen_rej_cmp(const void *a, const void *b) {
    const gen_rej *x = (const gen_rej *)a, *y = (const gen_rej *)b;
    if (x->n != y->n) return x->n < y->n ? 1 : -1;
    return strcmp(x->code, y->code);
}

/* put() + handoff: put frees the value on failure, so the local must
 * be cleared either way -- it is no longer ours. */
static int put_hand(af_json *o, const char *k, af_json **v) {
    int rc = put(o, k, *v);
    *v = NULL;
    return rc;
}

/* styles_for(reg, arch) (tools/gen_assets.py): the sorted style names
 * that define every ramp the archetype's ramp parameters may pick,
 * else every sorted style name. The strings are borrowed from the
 * view; the caller frees the array. n == 0 is the oracle's choice()
 * IndexError. NULL is a KeyError / OOM -- the caller exits 1. */
static const char **gen_styles_for(const af_json *view, const af_json *arch,
                                   size_t *nout) {
    *nout = 0;
    const af_json *styles = af_json_get(view, "styles");
    const af_json *params = af_json_get(arch, "params");
    if (params && params->type != AF_JSON_OBJECT) return NULL;
    size_t ns = 0;
    const char **all = sorted_keys(styles, &ns);
    if (!all) return NULL;
    const char **ok = (const char **)malloc((ns ? ns : 1) * sizeof *ok);
    if (!ok) {
        free(all);
        return NULL;
    }
    size_t nok = 0;
    for (size_t i = 0; i < ns && nok != (size_t)-1; i++) {
        const af_json *st = af_json_get(styles, all[i]);
        const af_json *ramps = st ? af_json_get(st, "ramps") : NULL;
        if (!st || !ramps || ramps->type != AF_JSON_OBJECT) {
            nok = (size_t)-1;
            break;
        }
        int good = 1;
        if (params) {
            for (size_t k = 0; k + 1 < params->n && good; k += 2) {
                const af_json *s = params->items[k + 1];
                const af_json *ty = s ? af_json_get(s, "type") : NULL;
                if (!ty || ty->type != AF_JSON_STRING) {
                    good = -1;
                    break;
                }
                if (strcmp(ty->s, "ramp")) continue;
                const af_json *al = af_json_get(s, "allow");
                if (!al || al->type == AF_JSON_NULL) continue;
                if (al->type != AF_JSON_ARRAY) {
                    good = -1;
                    break;
                }
                if (!al->n) continue; /* [] is falsy in the oracle */
                for (size_t x = 0; x < al->n && good; x++) {
                    const af_json *rv = al->items[x];
                    good = rv && rv->type == AF_JSON_STRING &&
                           af_json_get(ramps, rv->s) != NULL;
                }
            }
        }
        if (good == -1) {
            nok = (size_t)-1;
            break;
        }
        if (good) ok[nok++] = all[i];
    }
    if (nok == (size_t)-1) {
        free(all);
        free(ok);
        return NULL;
    }
    if (nok) {
        free(all);
        *nout = nok;
        return ok;
    }
    free(ok); /* `ok or sorted(reg["styles"])` */
    *nout = ns;
    return all;
}

/* The ramp choice of sample(): allowed = spec.allow when it holds
 * anything, else every sorted style ramp except the outline's, then
 * filtered to the ramps the style actually defines. NULL when the
 * list comes out empty -- the oracle's choice() IndexError. */
static af_json *gen_ramp_pick(const af_json *spec, const af_json *style,
                              af_prng *rng) {
    const af_json *ramps = af_json_get(style, "ramps");
    if (!ramps || ramps->type != AF_JSON_OBJECT) return NULL;
    const af_json *al = af_json_get(spec, "allow");
    if (al && al->type == AF_JSON_NULL) al = NULL;
    if (al && al->type != AF_JSON_ARRAY) return NULL;
    const char **cand = NULL;
    size_t n = 0;
    int own = 0;
    if (al && al->n) {
        n = al->n; /* the items stay borrowed */
    } else {
        const af_json *ol = af_json_get(style, "outline");
        const af_json *olr = ol ? af_json_get(ol, "ramp") : NULL;
        if (!olr || olr->type != AF_JSON_STRING) return NULL;
        size_t nr = 0;
        const char **rk = sorted_keys(ramps, &nr);
        if (!rk) return NULL;
        cand = (const char **)malloc((nr ? nr : 1) * sizeof *cand);
        if (!cand) {
            free(rk);
            return NULL;
        }
        for (size_t i = 0; i < nr; i++)
            if (strcmp(rk[i], olr->s)) cand[n++] = rk[i];
        free(rk);
        own = 1;
    }
    const char **f = (const char **)malloc((n ? n : 1) * sizeof *f);
    if (!f) {
        if (own) free(cand);
        return NULL;
    }
    size_t nf = 0;
    for (size_t i = 0; i < n; i++) {
        const char *r;
        if (own) {
            r = cand[i];
        } else {
            const af_json *x = al->items[i];
            if (!x || x->type != AF_JSON_STRING) {
                free(f);
                if (own) free(cand);
                return NULL;
            }
            r = x->s;
        }
        if (af_json_get(ramps, r)) f[nf++] = r;
    }
    if (own) free(cand);
    if (!nf) {
        free(f);
        return NULL;
    }
    af_json *v = af_json_str(f[(size_t)af_prng_below(rng, (uint64_t)nf)]);
    free(f);
    return v;
}

/* sample(specs, style, rng) (tools/gen_assets.py): the keys go in
 * sorted order; int/bool/enum/ramp draw, every other type (percent)
 * is skipped WITHOUT a draw -- the oracle's missing elif is part of
 * the draw order. NULL = KeyError / ValueError / IndexError. */
static af_json *gen_sample(const af_json *specs, const af_json *style,
                           af_prng *rng) {
    if (!specs || specs->type != AF_JSON_OBJECT) return NULL;
    af_json *out = af_json_obj();
    if (!out) return NULL;
    size_t nk = 0;
    const char **ks = sorted_keys(specs, &nk);
    if (!ks) {
        af_json_free(out);
        return NULL;
    }
    for (size_t i = 0; i < nk; i++) {
        const af_json *s = af_json_get(specs, ks[i]);
        const af_json *ty =
            (s && s->type == AF_JSON_OBJECT) ? af_json_get(s, "type") : NULL;
        if (!ty || ty->type != AF_JSON_STRING) goto crash;
        af_json *v = NULL;
        if (!strcmp(ty->s, "int")) {
            const af_json *lo = af_json_get(s, "min");
            const af_json *hi = af_json_get(s, "max");
            if (!lo || lo->type != AF_JSON_INT || !hi ||
                hi->type != AF_JSON_INT || hi->i < lo->i)
                goto crash;
            v = af_json_int(af_prng_randint(rng, lo->i, hi->i));
        } else if (!strcmp(ty->s, "bool")) {
            v = af_json_bool(af_prng_flip(rng));
        } else if (!strcmp(ty->s, "enum")) {
            const af_json *vs = af_json_get(s, "values");
            if (!vs || vs->type != AF_JSON_ARRAY || !vs->n) goto crash;
            const af_json *x =
                vs->items[(size_t)af_prng_below(rng, (uint64_t)vs->n)];
            if (!x || x->type != AF_JSON_STRING) goto crash;
            v = af_json_str(x->s);
        } else if (!strcmp(ty->s, "ramp")) {
            v = gen_ramp_pick(s, style, rng);
            if (!v) goto crash;
        } else {
            continue; /* percent & co.: no key, no draw */
        }
        if (!v) goto crash;
        if (put(out, ks[i], v)) goto crash; /* put frees v */
    }
    free(ks);
    return out;
crash:
    free(ks);
    af_json_free(out);
    return NULL;
}

/* pick_anims(arch): the archetype's animation keys must be the short
 * names (idle/walk/attack/hurt/death); the template (idle_breathe)
 * goes under "template". Keys appear in the archetype's document
 * order -- the oracle's dict iteration. */
static af_json *gen_pick_anims(const af_json *arch) {
    static const char *const ANIMS[5] = {"idle", "walk", "attack",
                                         "hurt", "death"};
    af_json *out = af_json_obj();
    if (!out) return NULL;
    const af_json *an = af_json_get(arch, "animations");
    if (!an) return out; /* arch.get("animations", {}) */
    if (an->type != AF_JSON_OBJECT) {
        af_json_free(out);
        return NULL;
    }
    for (size_t i = 0; i + 1 < an->n; i += 2) {
        const af_json *tk = an->items[i];
        if (!tk || tk->type != AF_JSON_STRING) {
            af_json_free(out);
            return NULL;
        }
        const char *t = tk->s;
        const char *k = NULL;
        for (int a = 0; a < 5 && !k; a++) {
            size_t la = strlen(ANIMS[a]);
            if (!strcmp(t, ANIMS[a]) ||
                (strlen(t) > la && !strncmp(t, ANIMS[a], la) && t[la] == '_'))
                k = ANIMS[a];
        }
        if (!k || af_json_get(out, k)) continue;
        af_json *tv = af_json_obj();
        af_json *sv = af_json_str(t);
        if (!tv || !sv) {
            af_json_free(tv);
            af_json_free(sv);
            af_json_free(out);
            return NULL;
        }
        /* put() frees its value on failure: tv owns sv from here. */
        if (put(tv, "template", sv)) {
            af_json_free(tv);
            af_json_free(out);
            return NULL;
        }
        if (put(out, k, tv)) { /* frees tv on failure */
            af_json_free(out);
            return NULL;
        }
    }
    return out;
}

/* make_doc(reg, rng, aname, i, seed) (tools/gen_assets.py): the whole
 * candidate document in the oracle's key order and draw order. NULL
 * when the oracle would raise (KeyError / IndexError / ValueError) --
 * the caller exits 1 with empty stdout. */
static af_json *gen_make_doc(const af_json *view, af_prng *rng,
                             const char *aname, int64_t i, int64_t seed) {
    af_json *doc = NULL, *asset = NULL, *tgt = NULL, *ajo = NULL;
    af_json *canvas = NULL, *params = NULL, *feats = NULL;
    af_json *anims = NULL, *tests = NULL, *sz = NULL, *fp = NULL;
    const char **styles = NULL;
    const char **used = NULL;
    const af_json **cands = NULL;
    size_t ns = 0, nused = 0, ncands = 0;
    int has_size = 0;
    int64_t size_val = 0;
    const char *style_name = NULL;
    const af_json *style = NULL;
    const char *version = NULL;
    const char *primary = NULL;

    const af_json *arch = af_json_get(af_json_get(view, "archetypes"),
                                      aname);
    if (!arch || arch->type != AF_JSON_OBJECT) goto fail;

    styles = gen_styles_for(view, arch, &ns);
    if (!styles || !ns) goto fail; /* choice([]) */
    style_name = styles[(size_t)af_prng_below(rng, (uint64_t)ns)];
    free(styles);
    styles = NULL;
    style = af_json_get(af_json_get(view, "styles"), style_name);
    if (!style || style->type != AF_JSON_OBJECT) goto fail;

    /* size: the primary parameter is the size object's FIRST key in
     * document order (next(iter(size_specs))), not the sorted one. */
    const af_json *size_specs = af_json_get(arch, "size");
    if (size_specs && af_truthy(size_specs)) {
        if (size_specs->type != AF_JSON_OBJECT || !size_specs->n)
            goto fail;
        const af_json *pk = size_specs->items[0];
        const af_json *ps = size_specs->items[1];
        if (!pk || pk->type != AF_JSON_STRING || !ps ||
            ps->type != AF_JSON_OBJECT)
            goto fail;
        const af_json *lo = af_json_get(ps, "min");
        const af_json *hi = af_json_get(ps, "max");
        if (!lo || lo->type != AF_JSON_INT || !hi || hi->type != AF_JSON_INT)
            goto fail;
        if (hi->i < lo->i) goto fail; /* randint's ValueError */
        primary = pk->s;
        has_size = 1;
        size_val = af_prng_randint(rng, lo->i, hi->i);
    }

    if (has_size) {
        canvas = af_json_obj();
        if (!canvas || put(canvas, "mode", af_json_str("auto")) ||
            put(canvas, "margin", af_json_int(1)) ||
            put(canvas, "multiple_of", af_json_int(1)) ||
            put(canvas, "align", af_json_str("pivot_bottom_center")))
            goto fail;
        version = "2.1";
    } else {
        const af_json *cv =
            af_json_get(af_json_get(arch, "canvas"), "default");
        if (!cv) goto fail;
        canvas = af_json_clone(cv);
        if (!canvas) goto fail;
        version = "2.0";
    }

    params = gen_sample(af_json_get(arch, "params"), style, rng);
    if (!params) goto fail;

    ajo = af_json_obj();
    if (!ajo || put(ajo, "name", af_json_str(aname))) goto fail;
    if (has_size) {
        sz = af_json_obj();
        if (!sz || put(sz, primary, af_json_int(size_val)) ||
            put_hand(ajo, "size", &sz))
            goto fail;
    }
    if (put_hand(ajo, "params", &params)) goto fail;

    /* cands: the sorted recipe names that apply to this archetype and
     * have every anchor it declares, then rng.shuffle (draws even for
     * n < 2: none -- Fisher-Yates stops at i = 1). */
    const af_json *recipes = af_json_get(view, "recipes");
    size_t nr = 0;
    const char **rk = sorted_keys(recipes, &nr);
    if (!rk) goto fail;
    cands = (const af_json **)malloc((nr ? nr : 1) * sizeof *cands);
    if (!cands) {
        free(rk);
        goto fail;
    }
    for (size_t ri = 0; ri < nr; ri++) {
        const af_json *r = af_json_get(recipes, rk[ri]);
        if (!r || r->type != AF_JSON_OBJECT) {
            free(rk);
            goto fail;
        }
        const af_json *ap = af_json_get(r, "applies_to");
        if (!ap || ap->type != AF_JSON_ARRAY) {
            free(rk);
            goto fail;
        }
        int hit = 0;
        for (size_t x = 0; x < ap->n && !hit; x++)
            hit = ap->items[x]->type == AF_JSON_STRING &&
                  !strcmp(ap->items[x]->s, aname);
        if (!hit) continue;
        const af_json *ra = af_json_get(r, "requires_anchors");
        const af_json *anch = af_json_get(arch, "anchors");
        if (!ra || ra->type != AF_JSON_ARRAY || !anch ||
            anch->type != AF_JSON_OBJECT) {
            free(rk);
            goto fail;
        }
        int all = 1;
        for (size_t x = 0; x < ra->n && all; x++)
            all = ra->items[x]->type == AF_JSON_STRING &&
                  af_json_get(anch, ra->items[x]->s) != NULL;
        if (all) cands[ncands++] = r;
    }
    free(rk);
    af_prng_shuffle(rng, cands, ncands, sizeof *cands);

    used = (const char **)malloc((ncands ? ncands : 1) * sizeof *used);
    feats = af_json_arr();
    if (!used || !feats) goto fail;
    for (size_t ci = 0; ci < ncands; ci++) {
        const af_json *r = cands[ci];
        const af_json *slot = af_json_get(r, "slot");
        if (!slot || slot->type != AF_JSON_STRING) goto fail;
        int slot_used = 0;
        for (size_t x = 0; x < nused && !slot_used; x++)
            slot_used = !strcmp(used[x], slot->s);
        const af_json *stack = af_json_get(r, "stackable");
        if (slot_used && !(stack && af_truthy(stack))) continue;
        const af_json *sp = af_json_get(r, "sizes");
        if (sp && af_truthy(sp) && has_size) {
            if (sp->type != AF_JSON_OBJECT) goto fail;
            const af_json *lo = af_json_get(sp, "min");
            const af_json *hi = af_json_get(sp, "max");
            if (!lo || lo->type != AF_JSON_INT || !hi ||
                hi->type != AF_JSON_INT)
                goto fail;
            if (size_val < lo->i || size_val > hi->i) continue;
        }
        const af_json *geo = af_json_get(r, "geometry");
        if (!geo) goto fail; /* r["geometry"] KeyError */
        if (geo->type == AF_JSON_OBJECT && !af_json_get(geo, aname))
            continue;
        if (!af_prng_roll60(rng)) continue;
        char *sdup = dup_str(slot->s);
        if (!sdup) goto fail;
        used[nused++] = sdup;
        fp = gen_sample(af_json_get(r, "parameters"), style, rng);
        if (!fp) goto fail;
        af_json *f = af_json_obj();
        const af_json *rn = af_json_get(r, "recipe");
        if (!f || !rn || rn->type != AF_JSON_STRING ||
            put(f, "recipe", af_json_str(rn->s)) ||
            put_hand(f, "params", &fp)) {
            af_json_free(f);
            goto fail;
        }
        if (af_json_arr_push(feats, f)) {
            af_json_free(f);
            goto fail;
        }
    }

    anims = gen_pick_anims(arch);
    if (!anims) goto fail;
    tests = af_json_arr();
    if (!tests) goto fail;
    for (size_t x = 0; x < feats->n; x++) {
        const af_json *fr = af_json_get(feats->items[x], "recipe");
        if (!fr || fr->type != AF_JSON_STRING) goto fail;
        af_json *t = af_json_obj();
        if (!t || put(t, "assert", af_json_str("feature_present")) ||
            put(t, "recipe", af_json_str(fr->s)) ||
            af_json_arr_push(tests, t)) {
            af_json_free(t);
            goto fail;
        }
    }

    char idbuf[512];
    snprintf(idbuf, sizeof idbuf, "gen.%s.s%lldn%lld", aname,
             (long long)seed, (long long)i);
    doc = af_json_obj();
    asset = af_json_obj();
    if (!doc || !asset) goto fail;
    if (put(doc, "arcforge", af_json_str(version)) ||
        put(asset, "id", af_json_str(idbuf)) ||
        put(asset, "type", af_json_str("character")) ||
        put(asset, "version", af_json_str("1.0.0")) ||
        put_hand(doc, "asset", &asset))
        goto fail;
    tgt = af_json_obj();
    if (!tgt || put(tgt, "profile", af_json_str("arcade1-draft")) ||
        put_hand(tgt, "canvas", &canvas) ||
        put(tgt, "clip_policy", af_json_str("error")) ||
        put_hand(doc, "target", &tgt))
        goto fail;
    if (put(doc, "style_pack", af_json_str(style_name)) ||
        put_hand(doc, "archetype", &ajo) ||
        put_hand(doc, "features", &feats) ||
        put_hand(doc, "animations", &anims) ||
        put_hand(doc, "tests", &tests))
        goto fail;

    for (size_t x = 0; x < nused; x++) free((void *)used[x]);
    free(used);
    free(cands);
    return doc;

fail:
    for (size_t x = 0; x < nused; x++) free((void *)used[x]);
    free(used);
    free(cands);
    free(styles);
    af_json_free(doc);
    af_json_free(asset);
    af_json_free(tgt);
    af_json_free(ajo);
    af_json_free(canvas);
    af_json_free(params);
    af_json_free(feats);
    af_json_free(anims);
    af_json_free(tests);
    af_json_free(sz);
    af_json_free(fp);
    return NULL;
}

int af_cmd_gen(int64_t n, int64_t seed, const char *archetype,
               const char *out, const char *argv0) {
    af_find_root(argv0);
    af_json *view = registry_view(argv0);
    if (!view) return 1;
    af_prng rng;
    af_prng_seed(&rng, seed);

    /* names = [archetype] else sorted(archetypes) */
    size_t nnames = 0;
    const char **names = NULL;
    if (archetype) {
        names = (const char **)malloc(sizeof *names);
        if (!names) {
            af_json_free(view);
            fprintf(stderr, "arcforge: gen: out of memory\n");
            return 1;
        }
        names[0] = archetype;
        nnames = 1;
    } else {
        names = sorted_keys(af_json_get(view, "archetypes"), &nnames);
        if (!names) {
            af_json_free(view);
            fprintf(stderr, "arcforge: gen: no archetypes\n");
            return 1;
        }
    }

    int rc = 1;
    gen_rej *rej = NULL;
    size_t nrej = 0, caprej = 0;
    sw_cell *cells = NULL;
    size_t ncells = 0, ccap = 0;
    af_json **seen = NULL;
    size_t nseen = 0, seencap = 0;
    int64_t nkept = 0;

    if (mkdir_p(out)) {
        fprintf(stderr, "arcforge: gen: cannot create %s\n", out);
        goto out;
    }

    for (int64_t i = 0; i < n; i++) {
        if (!nnames) { /* rng.choice([]): the oracle's IndexError */
            fprintf(stderr, "arcforge: gen: choice from an empty list\n");
            goto out;
        }
        const char *aname =
            names[(size_t)af_prng_below(&rng, (uint64_t)nnames)];
        af_json *doc = gen_make_doc(view, &rng, aname, i, seed);
        if (!doc) {
            fprintf(stderr, "arcforge: gen: cannot build %s\n", aname);
            goto out;
        }
        af_json *ir = NULL;
        af_json *d = af_compile_doc(doc, view, af_root(), &ir);
        if (!d) { /* the oracle's traceback */
            fprintf(stderr, "arcforge: gen: compile error\n");
            af_json_free(doc);
            goto out;
        }
        if (!ir) {
            int bad = gen_rej_count(&rej, &nrej, &caprej, d, 1);
            af_json_free(d);
            af_json_free(doc);
            if (bad) {
                fprintf(stderr, "arcforge: gen: out of memory\n");
                goto out;
            }
            continue;
        }
        af_json_free(d);

        af_renders *R = NULL;
        if (af_render_all(ir, &R)) {
            const char *w = af_render_why();
            fprintf(stderr, "arcforge: gen: %s\n",
                    w && w[0] ? w : "render failed");
            af_json_free(ir);
            af_json_free(doc);
            goto out;
        }
        af_json *r2 = NULL, *d4 = NULL;
        if (af_run_tests(ir, R, &r2, &d4)) {
            fprintf(stderr, "arcforge: gen: test setup failed\n");
            af_json_free(r2);
            af_json_free(d4);
            af_renders_free(R);
            af_json_free(ir);
            af_json_free(doc);
            goto out;
        }
        if (d4 && d4->n) { /* every diag counts, warnings included */
            int bad = gen_rej_count(&rej, &nrej, &caprej, d4, 0);
            af_json_free(d4);
            af_json_free(r2);
            af_renders_free(R);
            af_json_free(ir);
            af_json_free(doc);
            if (bad) {
                fprintf(stderr, "arcforge: gen: out of memory\n");
                goto out;
            }
            continue;
        }
        af_json_free(d4);
        af_json_free(r2);

        /* the silhouette window [0.15, 0.7] over the base frame */
        if (!R->nframes) {
            fprintf(stderr, "arcforge: gen: no base frame\n");
            af_renders_free(R);
            af_json_free(ir);
            af_json_free(doc);
            goto out;
        }
        double sil = (double)af_grid_n(&R->frames[0].grid) /
                     ((double)R->W * (double)R->H);
        if (!(0.15 <= sil && sil <= 0.7)) {
            int bad = gen_rej_add(&rej, &nrej, &caprej, "SILHOUETTE");
            af_renders_free(R);
            af_json_free(ir);
            af_json_free(doc);
            if (bad) {
                fprintf(stderr, "arcforge: gen: out of memory\n");
                goto out;
            }
            continue;
        }
        af_json *hashes = frame_hashes(R);
        if (!hashes) {
            fprintf(stderr, "arcforge: gen: out of memory\n");
            af_renders_free(R);
            af_json_free(ir);
            af_json_free(doc);
            goto out;
        }
        int dup = 0;
        for (size_t g = 0; g < nseen && !dup; g++)
            dup = af_json_equal(seen[g], hashes);
        if (dup) {
            int bad = gen_rej_add(&rej, &nrej, &caprej, "DUPLICATE");
            af_json_free(hashes);
            af_renders_free(R);
            af_json_free(ir);
            af_json_free(doc);
            if (bad) {
                fprintf(stderr, "arcforge: gen: out of memory\n");
                goto out;
            }
            continue;
        }

        /* keep: write the document FIRST, then the cell, then the
         * hashes (the oracle's order: write_text, kept.append). */
        char idbuf[512], sbuf[600];
        snprintf(idbuf, sizeof idbuf, "gen.%s.s%lldn%lld", aname,
                 (long long)seed, (long long)i);
        snprintf(sbuf, sizeof sbuf, "%s.json", idbuf);
        char *p1 = cat2(out, "/");
        char *p2 = p1 ? cat2(p1, sbuf) : NULL;
        free(p1);
        char *text = p2 ? af_json_write(doc, 2) : NULL;
        int wfail = !p2 || !text;
        if (!wfail && !af_write_allowed(p2)) wfail = 1; /* M5.2b */
        if (!wfail) {
            FILE *f = fopen(p2, "wb");
            if (!f) {
                wfail = 1;
            } else {
                wfail = fputs(text, f) == EOF || fputc('\n', f) == EOF;
                if (fclose(f) != 0) wfail = 1;
            }
        }
        free(text);
        free(p2);
        if (wfail) {
            fprintf(stderr, "arcforge: gen: cannot write %s\n", out);
            af_json_free(hashes);
            af_renders_free(R);
            af_json_free(ir);
            af_json_free(doc);
            goto out;
        }
        if (add_cell(&cells, &ncells, &ccap, nkept / 12, nkept % 12,
                     R->W, R->H, R->frames[0].rgba)) {
            fprintf(stderr, "arcforge: gen: out of memory\n");
            af_json_free(hashes);
            af_renders_free(R);
            af_json_free(ir);
            af_json_free(doc);
            goto out;
        }
        if (nseen == seencap) {
            size_t nc = seencap ? seencap * 2 : 8;
            af_json **na = (af_json **)realloc(seen, nc * sizeof *na);
            if (!na) {
                fprintf(stderr, "arcforge: gen: out of memory\n");
                af_json_free(hashes);
                af_renders_free(R);
                af_json_free(ir);
                af_json_free(doc);
                goto out;
            }
            seen = na;
            seencap = nc;
        }
        seen[nseen++] = hashes; /* take */
        nkept++;
        af_renders_free(R);
        af_json_free(ir);
        af_json_free(doc);
    }

    if (nkept) {
        char *sheet = cat2(out, "/sheet.png");
        if (!sheet) {
            fprintf(stderr, "arcforge: gen: out of memory\n");
            goto out;
        }
        int64_t nrows = (nkept + 11) / 12;
        int64_t ncols = nkept < 12 ? nkept : 12;
        int sfail = write_contact_sheet(sheet, cells, ncells, nrows, ncols);
        free(sheet);
        if (sfail) {
            fprintf(stderr, "arcforge: gen: cannot write %s/sheet.png\n",
                    out);
            goto out;
        }
    }

    printf("kept %lld / %lld\n", (long long)nkept, (long long)n);
    if (nrej) qsort(rej, nrej, sizeof *rej, gen_rej_cmp);
    for (size_t r = 0; r < nrej; r++)
        printf("  rejected %4lld  %s\n", (long long)rej[r].n, rej[r].code);
    rc = 0;

out:
    for (size_t r = 0; r < nrej; r++) free(rej[r].code);
    free(rej);
    for (size_t g = 0; g < nseen; g++) af_json_free(seen[g]);
    free(seen);
    for (size_t c = 0; c < ncells; c++) free(cells[c].rgba);
    free(cells);
    free(names);
    af_json_free(view);
    return rc;
}
