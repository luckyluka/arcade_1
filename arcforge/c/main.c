/* main.c -- the `arcforge` C CLI (M4.1b + M4.1c).
 *
 * Three entry points, all byte-compatible with the Python oracle
 * (arcforge AGENTS rule 8: Python stays the oracle until M4.3 flips the
 * gate; tests/test_schema_parity.py + test_validate_parity.py prove the
 * parity):
 *
 *   arcforge validate ASSET.json
 *       The oracle's cmd_validate: the full non-raster validate pipeline
 *       (extends/variants, compile_asset, recipe/style docs) printed as
 *       dump_json(report, indent=2) plus a newline; exit 0 on PASS, 1 on
 *       FAIL. An oracle traceback is an exit 1 with EMPTY stdout: only a
 *       stderr note is added.
 *   arcforge --schema-check JOBS.json
 *       JOBS is an array of {schema, base, file} or {schema, base, doc}
 *       jobs. `schema` names a file under schema/, `base` is the pointer
 *       prefix the document sits at (the oracle's `prefix` argument), and
 *       `file` reads the document from disk while `doc` embeds it. The
 *       output is an array with one diagnostics array per job, written
 *       with indent=2 plus one trailing newline (OUTPUT_FORMAT.md).
 *   arcforge --registry-list
 *       The load_registry() view -- {"archetypes": {...}, ...} -- written
 *       the same way.
 *
 * Diagnostics are data, not failures: a job whose document violates its
 * schema still exits 0. Exit 2 with a message on stderr means the tool
 * itself could not run (unreadable/unparsable file, bad job shape, OOM);
 * for `validate`, usage errors are exit 2 as well.
 *
 * --schema-check/--registry-list paths are relative to the current
 * directory; `validate` locates the arcforge root from its own binary
 * (find_root) like the oracle does from its script path.
 */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "cmd.h"
#include "json.h"
#include "schema.h"
#include "validate.h"

/* argparse's usage error: a message on stderr, exit 2. */
static int usage(void) {
    fprintf(stderr,
            "usage: arcforge validate ASSET.json\n"
            "       arcforge render ASSET.json [--out DIR] [--scale N]\n"
            "       arcforge test ASSET.json\n"
            "       arcforge golden ASSET.json [--update]\n"
            "       arcforge patch ASSET.json PATCHFILE\n"
            "       arcforge lint\n"
            "       arcforge sweep ARCHETYPE.json\n"
            "       arcforge list [archetypes|recipes|styles]\n"
            "       arcforge describe recipe|archetype|style NAME\n"
            "       arcforge --schema-check JOBS.json\n"
            "       arcforge --registry-list\n");
    return 2;
}

/* Read a whole file. Returns 0 with a heap buffer + length, or -1 with
 * err[] filled. */
static int slurp(const char *path, char **out, size_t *len, char *err,
                 size_t errsz) {
    *out = NULL;
    *len = 0;
    FILE *f = fopen(path, "rb");
    if (!f) {
        snprintf(err, errsz, "cannot open %s", path);
        return -1;
    }
    if (fseek(f, 0, SEEK_END) != 0) {
        fclose(f);
        snprintf(err, errsz, "cannot read %s", path);
        return -1;
    }
    long n = ftell(f);
    if (n < 0 || fseek(f, 0, SEEK_SET) != 0) {
        fclose(f);
        snprintf(err, errsz, "cannot read %s", path);
        return -1;
    }
    char *buf = (char *)malloc((size_t)n + 1);
    if (!buf) {
        fclose(f);
        snprintf(err, errsz, "out of memory");
        return -1;
    }
    size_t got = fread(buf, 1, (size_t)n, f);
    fclose(f);
    buf[got] = '\0';
    *out = buf;
    *len = got;
    return 0;
}

/* Parse a file into a tree (heap). Returns 0 or -1 with err[] filled. */
static int load_file(const char *path, af_json **out, char *err,
                     size_t errsz) {
    *out = NULL;
    char *text;
    size_t len;
    if (slurp(path, &text, &len, err, errsz)) return -1;
    int rc = af_json_parse(text, len, out, err, errsz);
    free(text);
    return rc;
}

/* Write the report: indent=2, one trailing newline, nothing else. */
static int print_report(const af_json *report) {
    char *text = af_json_write(report, 2);
    if (!text) {
        fprintf(stderr, "arcforge: out of memory\n");
        return 2;
    }
    fputs(text, stdout);
    fputc('\n', stdout);
    free(text);
    return 0;
}

static int cmd_schema_check(const char *jobs_path) {
    char err[512];
    af_json *jobs = NULL;
    if (load_file(jobs_path, &jobs, err, sizeof err)) {
        fprintf(stderr, "arcforge: %s\n", err);
        return 2;
    }
    if (!jobs || jobs->type != AF_JSON_ARRAY) {
        fprintf(stderr, "arcforge: %s: jobs must be a JSON array\n", jobs_path);
        af_json_free(jobs);
        return 2;
    }

    af_json *report = af_json_arr();
    if (!report) {
        fprintf(stderr, "arcforge: out of memory\n");
        af_json_free(jobs);
        return 2;
    }

    for (size_t i = 0; i < jobs->n; i++) {
        const af_json *job = jobs->items[i];
        if (!job || job->type != AF_JSON_OBJECT) {
            fprintf(stderr, "arcforge: job %zu is not an object\n", i);
            goto fail;
        }
        const af_json *schema = af_json_get(job, "schema");
        const af_json *base = af_json_get(job, "base");
        if (!schema || schema->type != AF_JSON_STRING) {
            fprintf(stderr, "arcforge: job %zu has no string `schema`\n", i);
            goto fail;
        }
        const char *prefix =
            (base && base->type == AF_JSON_STRING) ? base->s : "";

        /* the schema document: schema/<name>, loaded per job (the oracle
         * does the same; the corpus is small enough that caching would
         * only complicate ownership) */
        char spath[1024];
        snprintf(spath, sizeof spath, "schema/%s", schema->s);
        af_json *root = NULL;
        if (load_file(spath, &root, err, sizeof err)) {
            fprintf(stderr, "arcforge: job %zu: %s\n", i, err);
            goto fail;
        }

        /* the instance document: embedded `doc` or a `file` to read */
        const af_json *file = af_json_get(job, "file");
        const af_json *doc = af_json_get(job, "doc");
        af_json *loaded = NULL;
        const af_json *inst;
        if (file && file->type == AF_JSON_STRING) {
            if (load_file(file->s, &loaded, err, sizeof err)) {
                fprintf(stderr, "arcforge: job %zu: %s\n", i, err);
                af_json_free(root);
                goto fail;
            }
            inst = loaded;
        } else if (doc) {
            inst = doc;
        } else {
            fprintf(stderr, "arcforge: job %zu needs `file` or `doc`\n", i);
            af_json_free(root);
            goto fail;
        }

        af_json *diags = af_schema_diags(inst, root, prefix, err, sizeof err);
        af_json_free(loaded);
        af_json_free(root);
        if (!diags) {
            fprintf(stderr, "arcforge: job %zu: %s\n", i, err);
            goto fail;
        }
        if (af_json_arr_push(report, diags)) {
            af_json_free(diags);
            fprintf(stderr, "arcforge: out of memory\n");
            goto fail;
        }
    }

    af_json_free(jobs);
    int rc = print_report(report);
    af_json_free(report);
    return rc;

fail:
    af_json_free(report);
    af_json_free(jobs);
    return 2;
}

static int cmd_registry_list(void) {
    char err[512];
    af_registry *reg = af_registry_load("registry", err, sizeof err);
    if (!reg) {
        fprintf(stderr, "arcforge: %s\n", err);
        return 2;
    }
    af_json *view = af_registry_json(reg, err, sizeof err);
    af_registry_free(reg);
    if (!view) {
        fprintf(stderr, "arcforge: %s\n", err);
        return 2;
    }
    int rc = print_report(view);
    af_json_free(view);
    return rc;
}

/* arcforge validate ASSET.json -- the oracle's cmd_validate (M4.1c).
 * The report goes to stdout exactly like print(dump_json(report, 2));
 * exit 0 on PASS, 1 on FAIL. A traceback in the oracle is an exit 1
 * with an EMPTY stdout: af_validate() returns NULL and we print only a
 * stderr note. OOM while writing the report is exit 1 too. */
static int cmd_validate(const char *asset, const char *argv0) {
    af_json *report = af_validate(asset, argv0);
    if (!report) {
        const char *why = af_validate_why();
        fprintf(stderr, "arcforge: validate: %s\n", why && why[0] ? why : "error");
        return 1;
    }
    const af_json *st = af_json_get(report, "status");
    int pass = st && st->type == AF_JSON_STRING && strcmp(st->s, "PASS") == 0;
    int pr = print_report(report);
    af_json_free(report);
    if (pr != 0) return 1;
    return pass ? 0 : 1;
}

/* ---- argparse parity for `render` (arcforge_ref.py:2999) ---------------
 *
 * argparse decides "option or value/positional" with _parse_optional:
 * a token that starts with '-', is longer than one character, is not a
 * negative number (re.compile(r'^-\d+$|^-\d*\.\d+$')), and carries no
 * space is an option; everything else is a value or a positional. The
 * same test decides whether the token after --out/--scale may be
 * consumed as that option's value. */
static int optionish(const char *t) {
    if (t[0] != '-' || t[1] == 0 || strchr(t, ' ')) return 0;
    const char *p = t + 1;
    while (*p >= '0' && *p <= '9') p++;
    if (*p == 0) return 0; /* ^-\d+$ */
    p = t + 1;
    while (*p >= '0' && *p <= '9') p++;
    if (*p == '.') {
        p++;
        int d = 0;
        while (*p >= '0' && *p <= '9') {
            d = 1;
            p++;
        }
        if (d && *p == 0) return 0; /* ^-\d*\.\d+$ */
    }
    return 1;
}

/* Python's int(s) for argparse's type=int: optional surrounding ASCII
 * whitespace, an optional sign, decimal digits with a single underscore
 * between digits. Returns 0 with *out set, or -1 when the oracle exits 2
 * ("invalid int value"). A value that does not fit int64 clamps to
 * INT64_MAX: the oracle's giant int parses fine and dies later, at
 * render time, with the same exit 1 and empty stdout. Non-ASCII digits
 * (Python's int() accepts every Unicode Nd digit) are a known
 * divergence: they exit 2 here, 0 there. */
static int parse_int64(const char *s, int64_t *out) {
    const char *p = s;
    while (*p == ' ' || *p == '\t' || *p == '\n' || *p == '\r' || *p == '\v' ||
           *p == '\f')
        p++;
    int neg = 0;
    if (*p == '+' || *p == '-') {
        neg = *p == '-';
        p++;
    }
    if (*p < '0' || *p > '9') return -1;
    uint64_t v = 0;
    int ovf = 0;
    for (;;) {
        if (*p < '0' || *p > '9') break;
        if (v > (UINT64_MAX - (uint64_t)(*p - '0')) / 10)
            ovf = 1;
        else
            v = v * 10 + (uint64_t)(*p - '0');
        p++;
        if (*p == '_') { /* one underscore between digits, never after */
            p++;
            if (*p < '0' || *p > '9') return -1;
        }
    }
    while (*p == ' ' || *p == '\t' || *p == '\n' || *p == '\r' || *p == '\v' ||
           *p == '\f')
        p++;
    if (*p) return -1;
    if (ovf || v > (uint64_t)INT64_MAX) v = (uint64_t)INT64_MAX;
    int64_t r = (int64_t)v;
    *out = neg ? -r : r;
    return 0;
}

/* One or two positional arguments, argparse style. `--` (once) switches
 * to "everything after this is positional"; an option-ish token before it
 * is an unrecognized option and a third positional is "unrecognized
 * arguments" -- both of which argparse reports with exit 2, so both come
 * back here as -1. `opt` (may be NULL) is the one long option the
 * subcommand accepts, matched by unique prefix exactly like argparse's
 * abbreviation, and *opt_seen says whether it was given. Returns 0 with
 * *a and *b set (b stays NULL for a one-positional subcommand, and stays
 * NULL when the subcommand was given no arguments at all). */
static int parse_pos(int argc, char **argv, int i0, const char *opt,
                     int *opt_seen, const char **a, const char **b) {
    const char *pos[3];
    int npos = 0, dd = 0;
    *a = NULL;
    if (b) *b = NULL;
    if (opt_seen) *opt_seen = 0;
    for (int i = i0; i < argc; i++) {
        const char *t = argv[i];
        if (!dd && !strcmp(t, "--")) { dd = 1; continue; }
        if (!dd && opt && t[0] == '-' && t[1] == '-' && !strchr(t, '=')) {
            size_t nl = strlen(t);
            if (nl >= 3 && strncmp(t, opt, nl) == 0) { /* --up -> --update */
                if (opt_seen) *opt_seen = 1;
                continue;
            }
        }
        if (!dd && optionish(t)) return -1;
        if (npos == 3) return -1;
        pos[npos++] = t;
    }
    if (npos == 0) return 0;
    *a = pos[0];
    if (b) {
        if (npos < 2) return -1;
        *b = pos[1];
        if (npos > 2) return -1;
    } else if (npos > 1) {
        return -1;
    }
    return 0;
}

int main(int argc, char **argv) {
    if (argc == 3 && strcmp(argv[1], "--schema-check") == 0)
        return cmd_schema_check(argv[2]);
    if (argc == 2 && strcmp(argv[1], "--registry-list") == 0)
        return cmd_registry_list();
    if (argc >= 2 && strcmp(argv[1], "validate") == 0) {
        const char *asset = NULL;
        if (parse_pos(argc, argv, 2, NULL, NULL, &asset, NULL)) return usage();
        if (!asset) return usage();
        return cmd_validate(asset, argv[0]);
    }
    if (argc >= 2 && strcmp(argv[1], "lint") == 0)
        return argc == 2 ? af_cmd_lint(argv[0])
                         : usage(); /* argparse: lint takes no arguments */
    if (argc >= 2 && strcmp(argv[1], "sweep") == 0) {
        const char *asset = NULL;
        if (parse_pos(argc, argv, 2, NULL, NULL, &asset, NULL) || !asset)
            return usage();
        return af_cmd_sweep(asset, argv[0]);
    }
    if (argc >= 2 && strcmp(argv[1], "test") == 0) {
        const char *asset = NULL;
        if (parse_pos(argc, argv, 2, NULL, NULL, &asset, NULL) || !asset)
            return usage();
        return af_cmd_test(asset, argv[0]);
    }
    if (argc >= 3 && strcmp(argv[1], "render") == 0) {
        const char *asset = NULL;
        const char *out = "out"; /* argparse: default="out" */
        int64_t scale = 8;       /* argparse: default=8 */
        int after_dd = 0;
        for (int i = 2; i < argc; i++) {
            const char *t = argv[i];
            if (after_dd) { /* everything past `--` is positional */
                if (asset) return usage();
                asset = t;
                continue;
            }
            if (!strcmp(t, "--")) {
                after_dd = 1;
                continue;
            }
            if (optionish(t)) {
                if (t[1] != '-') return usage(); /* -x, -o: no such option */
                /* a long option: exact, --opt=value, or a unique prefix
                 * (argparse's abbreviation over --out/--scale; --help*
                 * is the recorded known divergence -- the oracle prints
                 * its own help and exits 0, we exit 2) */
                const char *eq = strchr(t, '=');
                size_t nl = eq ? (size_t)(eq - t) : strlen(t);
                if (nl >= 3 && strncmp("--out", t, nl) == 0) {
                    if (eq) out = eq + 1;
                    else if (i + 1 < argc && !optionish(argv[i + 1]))
                        out = argv[++i];
                    else return usage();
                } else if (nl >= 3 && strncmp("--scale", t, nl) == 0) {
                    const char *sv;
                    if (eq) sv = eq + 1;
                    else if (i + 1 < argc && !optionish(argv[i + 1]))
                        sv = argv[++i];
                    else return usage();
                    if (parse_int64(sv, &scale)) return usage();
                } else return usage();
                continue;
            }
            if (asset) return usage(); /* a second positional */
            asset = t;
        }
        if (!asset) return usage();
        return af_cmd_render(asset, out, scale, argv[0]);
    }
    if (argc >= 2 && strcmp(argv[1], "list") == 0) {
        const char *kind = NULL;
        if (parse_pos(argc, argv, 2, NULL, NULL, &kind, NULL)) return usage();
        if (kind && strcmp(kind, "archetypes") && strcmp(kind, "recipes") &&
            strcmp(kind, "styles"))
            return usage();
        return af_cmd_list(kind, argv[0]);
    }
    if (argc >= 2 && strcmp(argv[1], "describe") == 0) {
        const char *kind = NULL, *name = NULL;
        if (parse_pos(argc, argv, 2, NULL, NULL, &kind, &name)) return usage();
        if (!kind || !name) return usage();
        if (strcmp(kind, "recipe") && strcmp(kind, "archetype") &&
            strcmp(kind, "style"))
            return usage();
        return af_cmd_describe(kind, name, argv[0]);
    }
    if (argc >= 2 && strcmp(argv[1], "golden") == 0) {
        const char *asset = NULL;
        int update = 0;
        if (parse_pos(argc, argv, 2, "--update", &update, &asset, NULL) ||
            !asset)
            return usage();
        return af_cmd_golden(asset, update, argv[0]);
    }
    if (argc >= 2 && strcmp(argv[1], "patch") == 0) {
        const char *asset = NULL, *patchfile = NULL;
        if (parse_pos(argc, argv, 2, NULL, NULL, &asset, &patchfile) ||
            !asset || !patchfile)
            return usage();
        return af_cmd_patch(asset, patchfile, argv[0]);
    }
    return usage();
}
