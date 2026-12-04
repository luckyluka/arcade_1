/* cli.c -- the `arcforge` command line (M4.1b + M4.1c dispatch; M5.2
 * made the whole surface one table).
 *
 * The entry point is af_cli_run(argc, argv): main() calls it with the
 * process arguments, the MCP server (mcp.c) calls it with the argv it
 * built for a `tools/call`. Three entry points, all byte-compatible
 * with the Python oracle (arcforge AGENTS rule 8: Python stays the
 * oracle until M4.3 flips the gate; tests/test_schema_parity.py +
 * test_validate_parity.py prove the parity):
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
 *
 * M5.2: COMMANDS[] is the one table behind usage(), the argument parser
 * and mcp.c's tools/list + arguments->argv mapping (cmd.h has the row
 * contract). parse_args() reproduces argparse's grammar exactly as the
 * old per-command code did -- `--` switches to positionals, a long
 * option matches by unique prefix of at least 3 characters, STR/INT
 * accept `--opt=VALUE` and flags do not, optionish tokens are
 * unrecognized options -- and usage() prints the rows in table order,
 * the `arcforge mcp` row appended after the M4 set.
 */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "cmd.h"
#include "json.h"
#include "schema.h"
#include "validate.h"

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

/* ---- argparse parity (arcforge_ref.py:2999) ----------------------------
 *
 * argparse decides "option or value/positional" with _parse_optional:
 * a token that starts with '-', is longer than one character, is not a
 * negative number (re.compile(r'^-\d+$|^-\d*\.\d+$')), and carries no
 * space is an option; everything else is a value or a positional. The
 * same test decides whether the token after an option may be consumed
 * as that option's value. */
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

/* ---- the table-driven parser ------------------------------------------
 *
 * One grammar for every row, reproducing what the old per-command code
 * did (parse_pos for the positional subcommands, the render loop for
 * render -- the two agreed token by token):
 *
 *   - a 0/0 row with no options (lint, --registry-list) takes no
 *     tokens at all after its name, not even `--`; a 0-positional row
 *     WITH options (mcp) parses its options and rejects every
 *     positional (and `--`, which would only produce positionals);
 *   - `--` (once) switches to "everything after this is positional";
 *   - a long option matches its row's option by unique prefix of at
 *     least 3 characters (`--up` -> `--update`), STR/INT accept
 *     `--opt=VALUE` and flags reject it, the value must not be
 *     optionish, INT values go through parse_int64;
 *   - any other optionish token is an unrecognized option;
 *   - the positional count must land in [pos_min, pos_max] and a
 *     positional with a choice list must be one of the choices.
 *
 * Returns 0 with *a filled (defaults applied), or -1 for any usage
 * error -- every failure is the same observable: usage on stderr, exit
 * 2, empty stdout. */
static int parse_args(const af_cmd_spec *c, int argc, char **argv, int i0,
                      af_args *a) {
    memset(a, 0, sizeof *a);
    for (int k = 0; k < c->nopts; k++) {
        if (c->opts[k].type == AF_OPT_STR) a->opt[k].s = c->opts[k].sdef;
        else if (c->opts[k].type == AF_OPT_INT) a->opt[k].i = c->opts[k].idef;
    }
    /* 0 positionals and no options: no tokens at all after the name.
     * 0 positionals WITH options (mcp --root): fall through -- the
     * positional branch below rejects every positional (npos >= 0). */
    if (c->pos_max == 0 && c->nopts == 0) return i0 < argc ? -1 : 0;
    int dd = 0, npos = 0;
    for (int i = i0; i < argc; i++) {
        const char *t = argv[i];
        if (dd) goto positional;
        if (!strcmp(t, "--")) {
            if (c->pos_max == 0) return -1; /* positionals impossible */
            dd = 1;
            continue;
        }
        if (optionish(t)) {
            if (t[1] != '-') return -1; /* -x, -o: no such option */
            const char *eq = strchr(t, '=');
            size_t nl = eq ? (size_t)(eq - t) : strlen(t);
            int k = -1;
            if (nl >= 3)
                for (int j = 0; j < c->nopts && k < 0; j++) {
                    char full[64];
                    snprintf(full, sizeof full, "--%s", c->opts[j].name);
                    if (strncmp(full, t, nl) == 0) k = j;
                }
            if (k < 0) return -1; /* --help* lands here (KNOWN divergence) */
            const af_opt_spec *o = &c->opts[k];
            if (o->type == AF_OPT_FLAG) {
                if (eq) return -1; /* flags take no =value */
                a->opt[k].b = 1;
                continue;
            }
            const char *v;
            if (eq)
                v = eq + 1;
            else if (i + 1 < argc && !optionish(argv[i + 1]))
                v = argv[++i];
            else
                return -1;
            if (o->type == AF_OPT_INT && parse_int64(v, &a->opt[k].i))
                return -1;
            if (o->type == AF_OPT_STR) a->opt[k].s = v;
            continue;
        }
    positional:
        if (npos >= c->pos_max) return -1;
        a->pos[npos++] = t;
    }
    if (npos < c->pos_min) return -1;
    for (int k = 0; k < AF_MAX_POS; k++) {
        const char *const *ch = c->pos[k].choices;
        if (!ch || !a->pos[k]) continue;
        int ok = 0;
        for (int j = 0; ch[j] && !ok; j++)
            if (!strcmp(ch[j], a->pos[k])) ok = 1;
        if (!ok) return -1;
    }
    return 0;
}

/* argparse's usage error: a message on stderr, exit 2. Built from the
 * table (the M5.2 card: one table drives usage), which reproduces the
 * old hand-written lines byte for byte with `arcforge mcp` appended. */
static int usage(void) {
    size_t n;
    const af_cmd_spec *t = af_cmd_table(&n);
    fputs("usage: ", stderr);
    for (size_t i = 0; i < n; i++) {
        fprintf(stderr, "%sarcforge %s", i ? "       " : "", t[i].name);
        for (int k = 0; k < t[i].pos_max; k++) {
            const af_pos_spec *p = &t[i].pos[k];
            if (!p->choices && !p->meta) continue; /* gen's placeholder */
            int optional = k >= t[i].pos_min;
            fputc(' ', stderr);
            if (optional) fputc('[', stderr);
            if (p->choices) {
                for (int j = 0; p->choices[j]; j++) {
                    if (j) fputc('|', stderr);
                    fputs(p->choices[j], stderr);
                }
            } else {
                fputs(p->meta ? p->meta : "", stderr);
            }
            if (optional) fputc(']', stderr);
        }
        for (int k = 0; k < t[i].nopts; k++) {
            const af_opt_spec *o = &t[i].opts[k];
            if (o->type == AF_OPT_FLAG)
                fprintf(stderr, " [--%s]", o->name);
            else
                fprintf(stderr, " [--%s %s]", o->name, o->meta);
        }
        fputc('\n', stderr);
    }
    return 2;
}

/* ---- handlers: the table's rows call these ---------------------------- */

static int h_validate(const af_args *a, const char *argv0) {
    return cmd_validate(a->pos[0], argv0);
}
static int h_render(const af_args *a, const char *argv0) {
    return af_cmd_render(a->pos[0], a->opt[0].s, a->opt[1].i, argv0);
}
static int h_test(const af_args *a, const char *argv0) {
    return af_cmd_test(a->pos[0], argv0);
}
static int h_golden(const af_args *a, const char *argv0) {
    return af_cmd_golden(a->pos[0], a->opt[0].b, argv0);
}
static int h_patch(const af_args *a, const char *argv0) {
    return af_cmd_patch(a->pos[0], a->pos[1], argv0);
}
static int h_lint(const af_args *a, const char *argv0) {
    (void)a;
    return af_cmd_lint(argv0);
}
static int h_sweep(const af_args *a, const char *argv0) {
    return af_cmd_sweep(a->pos[0], argv0);
}
static int h_list(const af_args *a, const char *argv0) {
    return af_cmd_list(a->pos[0], argv0);
}
static int h_describe(const af_args *a, const char *argv0) {
    return af_cmd_describe(a->pos[0], a->pos[1], argv0);
}
static int h_schema_check(const af_args *a, const char *argv0) {
    (void)argv0;
    return cmd_schema_check(a->pos[0]);
}
static int h_registry_list(const af_args *a, const char *argv0) {
    (void)a;
    (void)argv0;
    return cmd_registry_list();
}
static int h_mcp(const af_args *a, const char *argv0) {
    return af_mcp_server(argv0, a->opt[0].s);
}
/* M5.5: a positional would be argparse's "unrecognized arguments" --
 * the row's placeholder slot exists only because pos_max == 0 rejects
 * EVERY token (options included), so reject it here, exit 2. */
static int h_gen(const af_args *a, const char *argv0) {
    if (a->pos[0]) return usage();
    return af_cmd_gen(a->opt[0].i, a->opt[1].i, a->opt[2].s, a->opt[3].s,
                      argv0);
}

/* ---- the table --------------------------------------------------------
 * Row order = usage order = the M4 hand-written usage lines, with the
 * M5.2 `arcforge mcp` row appended. Field order: name, desc, is_tool,
 * pos_min, pos_max, pos[], opts, nopts, fn. */

static const af_opt_spec RENDER_OPTS[] = {
    {"out",   AF_OPT_STR, "DIR", "output directory", "out", 0, AF_PATH_OUT},
    {"scale", AF_OPT_INT, "N",   "preview scale factor", NULL, 8, AF_PATH_NO},
};
static const af_opt_spec GOLDEN_OPTS[] = {
    {"update", AF_OPT_FLAG, NULL,
     "rewrite tests/golden/<id>.json with this asset's hashes", NULL, 0,
     AF_PATH_NO},
};
/* M5.5 `gen`: option order = handler index order (h_gen). */
static const af_opt_spec GEN_OPTS[] = {
    {"n",         AF_OPT_INT, "N",    "candidates to try", NULL, 100,
     AF_PATH_NO},
    {"seed",      AF_OPT_INT, "S",    "PRNG seed", NULL, 1, AF_PATH_NO},
    {"archetype", AF_OPT_STR, "NAME", "restrict to one archetype", NULL, 0,
     AF_PATH_NO},
    {"out",       AF_OPT_STR, "DIR",  "output directory", "out/gen", 0,
     AF_PATH_OUT},
};
/* M5.2b `mcp`: the containment root (h_mcp passes it to the server). */
static const af_opt_spec MCP_OPTS[] = {
    {"root", AF_OPT_STR, "DIR", "containment root for path arguments "
     "(default: the directory the server was started in)", NULL, 0,
     AF_PATH_NO},
};

static const char *const LIST_KINDS[] = {"archetypes", "recipes", "styles",
                                         NULL};
static const char *const DESCRIBE_KINDS[] = {"recipe", "archetype", "style",
                                             NULL};

static const af_cmd_spec COMMANDS[] = {
    {"validate",
     "validate an asset against the schema and the registry; PASS/FAIL "
     "report on stdout, exit 0 or 1",
     1, 1, 1,
     {{"asset", "ASSET.json", "path to the asset document", NULL,
       AF_PATH_IN}},
     NULL, 0, h_validate},
    {"render",
     "render an asset to frames, a spritesheet, an atlas and a preview PNG",
     1, 1, 1,
     {{"asset", "ASSET.json", "path to the asset document", NULL,
       AF_PATH_IN}},
     RENDER_OPTS, 2, h_render},
    {"test",
     "validate, render and run the asset's assertions in one run",
     1, 1, 1,
     {{"asset", "ASSET.json", "path to the asset document", NULL,
       AF_PATH_IN}},
     NULL, 0, h_test},
    {"golden",
     "compare the asset's frame hashes with tests/golden; update=true "
     "rewrites them",
     1, 1, 1,
     {{"asset", "ASSET.json", "path to the asset document", NULL,
       AF_PATH_IN}},
     GOLDEN_OPTS, 1, h_golden},
    {"patch",
     "apply an RFC 6902 JSON Patch document to the asset; the patched "
     "document on stdout",
     1, 2, 2,
     {{"asset", "ASSET.json", "path to the asset document", NULL,
       AF_PATH_IN},
      {"patchfile", "PATCHFILE", "path to the RFC 6902 JSON Patch document",
       NULL, AF_PATH_IN}},
     NULL, 0, h_patch},
    {"lint",
     "lint the whole registry: archetypes, recipes, styles, clipping "
     "and sweeps",
     1, 0, 0, {{NULL, NULL, NULL, NULL, AF_PATH_NO}}, NULL, 0, h_lint},
    {"sweep",
     "sweep an archetype's parameter space into out/sweep/<name>.table.json",
     1, 1, 1,
     {{"path", "ARCHETYPE.json", "path to the archetype document", NULL,
       AF_PATH_IN}},
     NULL, 0, h_sweep},
    {"list",
     "list the archetypes, recipes or styles in the registry",
     1, 0, 1,
     {{"kind", NULL, NULL, LIST_KINDS, AF_PATH_NO}},
     NULL, 0, h_list},
    {"describe",
     "show one recipe's, archetype's or style's parameters, ranges, "
     "anchors and slots",
     1, 2, 2,
     {{"kind", NULL, NULL, DESCRIBE_KINDS, AF_PATH_NO},
      {"name", "NAME", "the registry name to describe", NULL, AF_PATH_NO}},
     NULL, 0, h_describe},
    /* M5.5: not a tool (owner call: tools/list stays nine rows), no
     * oracle subcommand name to mirror in usage. pos_max == 1 is the
     * placeholder slot h_gen rejects (a positional with no meta/choices
     * is never valid here); usage() skips a positional with no
     * meta/choices. */
    {"gen",
     NULL, 0, 0, 1,
     {{NULL, NULL, NULL, NULL, AF_PATH_NO}},
     GEN_OPTS, 4, h_gen},
    {"--schema-check", NULL, 0, 1, 1,
     {{"jobs", "JOBS.json", NULL, NULL, AF_PATH_IN}}, NULL, 0,
     h_schema_check},
    {"--registry-list", NULL, 0, 0, 0,
     {{NULL, NULL, NULL, NULL, AF_PATH_NO}}, NULL, 0, h_registry_list},
    /* M5.2b: mcp takes --root (the containment root) and no positional. */
    {"mcp", NULL, 0, 0, 0, {{NULL, NULL, NULL, NULL, AF_PATH_NO}}, MCP_OPTS,
     1, h_mcp},
};

const af_cmd_spec *af_cmd_table(size_t *n) {
    *n = sizeof COMMANDS / sizeof COMMANDS[0];
    return COMMANDS;
}

int af_cli_run(int argc, char **argv) {
    af_state_reset(); /* one command = one fresh latch (M5.2, see validate.c) */
    size_t n;
    const af_cmd_spec *t = af_cmd_table(&n);
    if (argc < 2) return usage();
    for (size_t i = 0; i < n; i++) {
        if (strcmp(argv[1], t[i].name) != 0) continue;
        af_args a;
        if (parse_args(&t[i], argc, argv, 2, &a)) return usage();
        return t[i].fn(&a, argc > 0 && argv[0] ? argv[0] : "arcforge");
    }
    return usage();
}
