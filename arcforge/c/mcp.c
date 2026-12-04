/* mcp.c -- M5.2: the MCP server. M5.2b: hardened (path containment,
 * size limits, model-facing error text).
 *
 * JSON-RPC 2.0 over stdio, one message per line, three methods:
 * `initialize` (pinned protocol version), `tools/list`, `tools/call`.
 * The transport is a framing layer ONLY: a `tools/call` builds the argv
 * the command table prescribes, runs the real CLI (af_cli_run) with it,
 * and puts its stdout bytes verbatim into result.content[0].text -- so
 * every payload is byte-identical to the CLI's stdout for the same
 * arguments, and isError mirrors the exit code (arcforge AGENTS rule 8:
 * parity is anchored transitively to the oracle through the CLI
 * differentials; the MCP layer never reformats).
 *
 * M5.2b -- the three controls a model-facing server needs:
 *
 *   containment -- the server resolves ONE root at startup (realpath of
 *     `--root DIR`, else of the cwd) and hands it to validate.c
 *     (af_set_confine). Every path-typed argument marked in the
 *     COMMANDS[] table is checked against it BEFORE the command runs,
 *     derived write directories (tests/golden, out/sweep) too, and the
 *     write chokepoints in cmd.c/png.c re-check so an id or label that
 *     traverses out of the root cannot land a file outside it. The
 *     plain CLI never sets a root: every check is a no-op there and the
 *     CLI differential stays byte-identical.
 *   size limits -- the three named constants below bound a request
 *     line, an input file read through a tool, and the text returned in
 *     a result. Nothing is ever truncated silently: an oversize line is
 *     a -32600 whose rest is discarded, an oversize file or output is a
 *     tool error that says so.
 *   error text -- an isError:true result always carries a short human
 *     reason. When the CLI produced stdout the bytes are verbatim
 *     (rule 8); only when stdout is empty does the text fall back to
 *     the first line of stderr, which is where the CLI put the reason.
 *
 * Errors follow JSON-RPC: -32700 parse error (id null), -32600 invalid
 * request (id null), -32601 unknown method, -32602 unknown tool or
 * unknown / mistyped argument, -32603 internal error (never observed:
 * only allocation failures). A request without `id` is a notification:
 * no response, and nothing runs. Blank lines are ignored; EOF exits 0.
 *
 * Messages are written with the compact writer (OUTPUT_FORMAT rule 7:
 * ", " between items, ": " between key and value), one per line, flushed
 * per message. tests/test_m52_mcp.py pins the handshake bytes, the
 * error contract and every payload -- plain and under the sanitizers;
 * tests/test_m52b_mcp_safety.py pins the three controls above.
 */
#define _XOPEN_SOURCE 700 /* dup(), dup2(), fileno() under -std=c11 */

#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#include "cmd.h"
#include "json.h"
#include "validate.h"

#define AF_MCP_PROTOCOL "2025-06-18" /* pinned in the handshake */
#define AF_MCP_VERSION "2.0"         /* serverInfo version; pinned too */

/* ---- M5.2b: the three size limits (one place, documented) ---------------
 * AI_INTERFACE.md "Limits" and OUTPUT_FORMAT.md's MCP section name these
 * three and only these three; tests/test_m52b_mcp_safety.py pins each. */
#define AF_MCP_MAX_LINE (1u << 20) /* a request line: 1 MiB  -> -32600 */
#define AF_MCP_MAX_FILE (4u << 20) /* an asset/patch file read by a tool:
                                    * 4 MiB -> tool error */
#define AF_MCP_MAX_TEXT (4u << 20) /* result.content[0].text: 4 MiB ->
                                    * tool error, never truncated */

#define AF_OPTBUF 24   /* "--update" and friends                 */
#define AF_VALBUF 340  /* "%.4f" of any double: 309 digits + .0000 + sign */

/* consume-always setters (cmd.c's convention): v is either owned by the
 * container or freed here -- never touch v afterwards. af_json_obj_put
 * and af_json_arr_push take v only on success, so both free it here on
 * failure and every failure path stays leak-free. */
static int put(af_json *o, const char *k, af_json *v) {
    if (!o || !v) {
        af_json_free(v);
        return -1;
    }
    if (af_json_obj_put(o, k, v)) {
        af_json_free(v);
        return -1;
    }
    return 0;
}

static int push(af_json *a, af_json *v) {
    if (!a || !v) {
        af_json_free(v);
        return -1;
    }
    if (af_json_arr_push(a, v)) {
        af_json_free(v);
        return -1;
    }
    return 0;
}

/* ---- envelopes --------------------------------------------------------- */

static af_json *result_msg(af_json *id, af_json *result) {
    af_json *o = af_json_obj();
    if (!o) {
        af_json_free(id);
        af_json_free(result);
        return NULL;
    }
    put(o, "jsonrpc", af_json_str("2.0"));
    put(o, "id", id);
    put(o, "result", result);
    return o;
}

static af_json *error_msg(af_json *id, int64_t code, const char *msg) {
    af_json *o = af_json_obj();
    if (!o) {
        af_json_free(id);
        return NULL;
    }
    af_json *e = af_json_obj();
    if (!e) {
        af_json_free(id);
        af_json_free(o);
        return NULL;
    }
    put(e, "code", af_json_int(code));
    put(e, "message", af_json_str(msg));
    put(o, "jsonrpc", af_json_str("2.0"));
    put(o, "id", id);
    put(o, "error", e);
    return o;
}

/* one message per line, flushed per message */
static void emit(af_json *msg) {
    if (!msg) return;
    char *s = af_json_write(msg, -1);
    af_json_free(msg);
    if (!s) return; /* OOM: drop rather than corrupt the stream */
    fputs(s, stdout);
    fputc('\n', stdout);
    fflush(stdout);
    free(s);
}

/* ---- tools/list, generated from the table ------------------------------ */

/* inputSchema for one row: string properties for the positionals (with
 * the choice list as `enum`), typed properties for the options, the
 * required positionals in `required`. Under OOM the schema comes back
 * partial rather than absent -- the server still answers. */
static af_json *tool_schema(const af_cmd_spec *c) {
    af_json *props = af_json_obj();
    af_json *req = af_json_arr();
    af_json *schema = af_json_obj();
    if (!props || !req || !schema) goto fail;

    for (int k = 0; k < c->pos_max; k++) {
        const af_pos_spec *p = &c->pos[k];
        af_json *pr = af_json_obj();
        if (!pr) goto fail;
        put(pr, "type", af_json_str("string"));
        /* M5.2b: the table's af_path_kind surfaces here, so a client
         * can see which arguments are filesystem paths (and the same
         * mark drives the server's containment check). */
        if (p->path != AF_PATH_NO) put(pr, "format", af_json_str("path"));
        if (p->choices) {
            af_json *en = af_json_arr();
            if (!en) {
                af_json_free(pr);
                goto fail;
            }
            for (int j = 0; p->choices[j]; j++)
                if (push(en, af_json_str(p->choices[j]))) {
                    af_json_free(pr);
                    af_json_free(en);
                    goto fail;
                }
            put(pr, "enum", en); /* consumed */
        }
        if (p->desc) put(pr, "description", af_json_str(p->desc));
        if (put(props, p->key, pr)) goto fail; /* consumed */
        if (k < c->pos_min) {
            af_json *pk = af_json_str(p->key);
            if (push(req, pk)) goto fail; /* consumed */
        }
    }
    for (int k = 0; k < c->nopts; k++) {
        const af_opt_spec *o = &c->opts[k];
        af_json *pr = af_json_obj();
        if (!pr) goto fail;
        put(pr, "type", af_json_str(o->type == AF_OPT_STR   ? "string"
                                     : o->type == AF_OPT_INT ? "integer"
                                                             : "boolean"));
        if (o->path != AF_PATH_NO) put(pr, "format", af_json_str("path"));
        if (o->desc) put(pr, "description", af_json_str(o->desc));
        if (o->type == AF_OPT_STR && o->sdef)
            put(pr, "default", af_json_str(o->sdef));
        if (o->type == AF_OPT_INT) put(pr, "default", af_json_int(o->idef));
        if (put(props, o->name, pr)) goto fail; /* consumed */
    }

    put(schema, "type", af_json_str("object"));
    if (props->n) {
        put(schema, "properties", props); /* consumed */
        props = NULL;
    }
    if (req->n) {
        put(schema, "required", req); /* consumed */
        req = NULL;
    }
    put(schema, "additionalProperties", af_json_bool(0));
    af_json_free(props); /* NULL when handed off; empty otherwise */
    af_json_free(req);
    return schema;

fail:
    af_json_free(props);
    af_json_free(req);
    af_json_free(schema);
    return NULL;
}

/* {"tools": [...]} -- the nine is_tool rows, in table order */
static af_json *tools_list_result(void) {
    size_t n;
    const af_cmd_spec *t = af_cmd_table(&n);
    af_json *arr = af_json_arr();
    if (!arr) return NULL;
    for (size_t i = 0; i < n; i++) {
        if (!t[i].is_tool) continue;
        af_json *tool = af_json_obj();
        af_json *schema = tool_schema(&t[i]);
        if (!tool || !schema) {
            af_json_free(tool);
            af_json_free(schema);
            af_json_free(arr);
            return NULL;
        }
        put(tool, "name", af_json_str(t[i].name));
        put(tool, "description", af_json_str(t[i].desc ? t[i].desc : ""));
        put(tool, "inputSchema", schema); /* consumed */
        if (push(arr, tool)) {            /* consumed */
            af_json_free(arr);
            return NULL;
        }
    }
    af_json *res = af_json_obj();
    if (!res) {
        af_json_free(arr);
        return NULL;
    }
    put(res, "tools", arr); /* consumed */
    return res;
}

/* ---- tools/call: arguments -> argv, by the table ---------------------- */

static const af_opt_spec *find_opt(const af_cmd_spec *c, const char *key) {
    for (int k = 0; k < c->nopts; k++)
        if (!strcmp(c->opts[k].name, key)) return &c->opts[k];
    return NULL;
}

static const af_pos_spec *find_pos(const af_cmd_spec *c, const char *key) {
    for (int k = 0; k < c->pos_max; k++)
        if (!strcmp(c->pos[k].key, key)) return &c->pos[k];
    return NULL;
}

/* MCP `arguments` -> the CLI's argv, by the table: positionals in table
 * order, then options in table order (a flag only when its value is
 * true). Unknown keys and mistyped values are -32602 with why[] saying
 * which; a MISSING required positional is deliberately not checked here
 * -- the CLI reports it (usage on stderr, empty stdout), which is
 * exactly what the payload must show. Strings must be strings, an INT
 * option takes a JSON integer (%lld) or float (the compact "%.4f" of
 * OUTPUT_FORMAT rule 6), a flag a boolean. Returns 0 with argv[0..*argc)
 * built (NULL terminated), or -1 with why[] filled. */
static int build_argv(const af_cmd_spec *c, const af_json *args,
                      const char *argv0, char **argv, int *argc_out,
                      char obuf[][AF_OPTBUF], char vbuf[][AF_VALBUF],
                      char *why, size_t whysz) {
    if (args) {
        for (size_t i = 0; i + 1 < args->n; i += 2) {
            const char *key = args->items[i]->s;
            const af_json *v = args->items[i + 1];
            const af_pos_spec *p = find_pos(c, key);
            const af_opt_spec *o = find_opt(c, key);
            if (!p && !o) {
                snprintf(why, whysz, "unknown argument: %s", key);
                return -1;
            }
            int ok;
            if (p || (o && o->type == AF_OPT_STR))
                ok = v->type == AF_JSON_STRING;
            else if (o->type == AF_OPT_INT)
                ok = v->type == AF_JSON_INT || v->type == AF_JSON_FLOAT;
            else
                ok = v->type == AF_JSON_BOOL;
            if (!ok) {
                snprintf(why, whysz, "invalid type for argument: %s", key);
                return -1;
            }
        }
    }
    int n = 0;
    argv[n++] = (char *)argv0;
    argv[n++] = (char *)c->name;
    for (int k = 0; k < c->pos_max; k++) {
        const af_json *v = args ? af_json_get(args, c->pos[k].key) : NULL;
        if (v) argv[n++] = v->s;
    }
    for (int k = 0; k < c->nopts; k++) {
        const af_opt_spec *o = &c->opts[k];
        const af_json *v = args ? af_json_get(args, o->name) : NULL;
        if (!v) continue;
        snprintf(obuf[k], AF_OPTBUF, "--%s", o->name);
        if (o->type == AF_OPT_FLAG) {
            if (v->b) argv[n++] = obuf[k];
            continue;
        }
        argv[n++] = obuf[k];
        if (o->type == AF_OPT_INT) {
            if (v->type == AF_JSON_INT)
                snprintf(vbuf[k], AF_VALBUF, "%lld", (long long)v->i);
            else
                snprintf(vbuf[k], AF_VALBUF, "%.4f", v->d);
            argv[n++] = vbuf[k];
        } else {
            argv[n++] = v->s;
        }
    }
    argv[n] = NULL;
    *argc_out = n;
    return 0;
}

/* Run the CLI with stdout AND stderr redirected into temp files; hand
 * back its stdout bytes, its exit code, and the first line of its
 * stderr (M5.2b: the reason a model gets to see when stdout is empty).
 * Both descriptors are restored before returning, and the command's
 * stderr bytes are replayed on the server's stderr, so the observable
 * stderr is exactly what a standalone run would have printed.
 *
 * Returns  0 with *out owned (never NULL: an empty stdout is a 1-byte
 *              buffer holding ""),
 *          1 with *out NULL and *len = the full stdout size, when that
 *              size exceeds AF_MCP_MAX_TEXT -- the caller reports a tool
 *              error instead of truncating a JSON report in half,
 *         -1 on an internal failure (the caller answers -32603). */
static int capture(char **argv, int argc, int *rc, char **out, size_t *len,
                   char *why, size_t whysz) {
    *out = NULL;
    *len = 0;
    if (whysz) why[0] = 0;
    fflush(stdout);
    fflush(stderr);
    int saved_o = dup(STDOUT_FILENO);
    int saved_e = dup(STDERR_FILENO);
    if (saved_o < 0 || saved_e < 0) {
        if (saved_o >= 0) close(saved_o);
        if (saved_e >= 0) close(saved_e);
        return -1;
    }
    FILE *to = tmpfile();
    FILE *te = tmpfile();
    if (!to || !te) {
        if (to) fclose(to);
        if (te) fclose(te);
        close(saved_o);
        close(saved_e);
        return -1;
    }
    int ro = dup2(fileno(to), STDOUT_FILENO);
    int re = ro >= 0 ? dup2(fileno(te), STDERR_FILENO) : -1;
    if (ro < 0 || re < 0) {
        if (ro >= 0) dup2(saved_o, STDOUT_FILENO); /* never leave the
                                                    * server redirected */
        fclose(to);
        fclose(te);
        close(saved_o);
        close(saved_e);
        return -1;
    }
    *rc = af_cli_run(argc, argv);
    fflush(stdout);
    fflush(stderr);
    dup2(saved_o, STDOUT_FILENO);
    dup2(saved_e, STDERR_FILENO);
    close(saved_o);
    close(saved_e);

    /* stderr: replay the bytes verbatim, keep the first line for the
     * error text (M5.2b rule 3: reason lives on stderr when stdout is
     * empty) */
    if (fseek(te, 0, SEEK_END) == 0) {
        long ne = ftell(te);
        if (ne >= 0 && fseek(te, 0, SEEK_SET) == 0 && ne > 0) {
            char *eb = (char *)malloc((size_t)ne + 1);
            if (eb) {
                size_t ge = fread(eb, 1, (size_t)ne, te);
                eb[ge] = 0;
                if (ge) fwrite(eb, 1, ge, stderr);
                fflush(stderr);
                if (whysz) {
                    size_t k = 0;
                    while (k < ge && eb[k] != '\n') k++;
                    int cut = k >= whysz;
                    if (cut) k = whysz - 4;
                    memcpy(why, eb, k);
                    why[k] = 0;
                    if (cut) memcpy(why + k, "...", 4);
                    while (k && (why[k - 1] == '\r' || why[k - 1] == '\n'))
                        why[--k] = 0;
                }
                free(eb);
            }
        }
    }
    fclose(te);

    if (fseek(to, 0, SEEK_END) != 0) {
        fclose(to);
        return -1;
    }
    long n = ftell(to);
    if (n < 0 || fseek(to, 0, SEEK_SET) != 0) {
        fclose(to);
        return -1;
    }
    if ((unsigned long long)n > (unsigned long long)AF_MCP_MAX_TEXT) {
        fclose(to);
        *len = (size_t)n;
        return 1; /* oversize: no silent truncation */
    }
    char *buf = (char *)malloc((size_t)n + 1);
    if (!buf) {
        fclose(to);
        return -1;
    }
    size_t got = fread(buf, 1, (size_t)n, to);
    buf[got] = '\0';
    fclose(to);
    *out = buf;
    *len = got;
    return 0;
}

/* isError:true with a short human reason in the text (M5.2b rule 3):
 * what failed, which argument, what to do. */
static void tool_error(af_json *id, const char *text) {
    af_json *item = af_json_obj();
    af_json *content = af_json_arr();
    af_json *res = af_json_obj();
    if (!item || !content || !res) {
        af_json_free(item);
        af_json_free(content);
        af_json_free(res);
        emit(error_msg(id, -32603, "internal error"));
        return;
    }
    put(item, "type", af_json_str("text"));
    put(item, "text", af_json_str(text ? text : ""));
    push(content, item);          /* consumed */
    put(res, "content", content); /* consumed */
    put(res, "isError", af_json_bool(1));
    emit(result_msg(id, res));
}

/* ---- M5.2b: pre-run containment + size checks -------------------------- */

/* One path-typed argument: must resolve inside the root (checked BEFORE
 * the command runs), and an input file must fit AF_MCP_MAX_FILE.
 * Returns 0, or 1 with `msg` filled. */
static int path_arg_problem(const char *key, af_path_kind kind,
                            const char *val, char *msg, size_t msz) {
    if (!af_path_inside(val)) {
        snprintf(msg, msz,
                 "path argument '%s' resolves outside the MCP root: '%s' "
                 "(root: %s) -- pass a path inside the root",
                 key, val, af_confine());
        return 1;
    }
    if (kind == AF_PATH_IN) {
        struct stat st;
        if (stat(val, &st) == 0 && S_ISREG(st.st_mode) &&
            (unsigned long long)st.st_size >
                (unsigned long long)AF_MCP_MAX_FILE) {
            snprintf(msg, msz,
                     "file argument '%s' is too large: %s is %llu bytes "
                     "(limit 4 MiB)",
                     key, val, (unsigned long long)st.st_size);
            return 1;
        }
    }
    return 0;
}

/* Refuse a call before it runs when a path argument would leave the
 * containment root, an input file is over the limit, or a DERIVED write
 * directory (not an argument: golden's tests/golden, sweep's out/sweep)
 * sits outside it. The marks come from the COMMANDS[] table, so a new
 * tool's path argument is covered the moment its row marks it -- but a
 * new tool that writes to a directory derived from af_root() MUST add a
 * branch below (the write chokepoints in cmd.c/png.c still hold the
 * line if it is forgotten). Returns 0, or 1 with *msg filled. */
static int precheck(const af_cmd_spec *c, const af_json *args, char *msg,
                    size_t msz) {
    for (int k = 0; k < c->pos_max; k++) {
        const af_pos_spec *p = &c->pos[k];
        const af_json *v = args ? af_json_get(args, p->key) : NULL;
        if (p->path == AF_PATH_NO || !v || v->type != AF_JSON_STRING)
            continue;
        if (path_arg_problem(p->key, p->path, v->s, msg, msz)) return 1;
    }
    for (int k = 0; k < c->nopts; k++) {
        const af_opt_spec *o = &c->opts[k];
        const af_json *v = args ? af_json_get(args, o->name) : NULL;
        if (o->path == AF_PATH_NO || !v || v->type != AF_JSON_STRING)
            continue;
        if (path_arg_problem(o->name, o->path, v->s, msg, msz)) return 1;
    }
    char dir[1400];
    const char *derived = NULL, *who = NULL;
    if (!strcmp(c->name, "sweep")) {
        snprintf(dir, sizeof dir, "%s/out/sweep", af_root());
        derived = dir;
        who = "sweep";
    } else if (!strcmp(c->name, "golden")) {
        const af_json *u = args ? af_json_get(args, "update") : NULL;
        if (u && u->type == AF_JSON_BOOL && u->b) { /* only --update writes */
            snprintf(dir, sizeof dir, "%s/tests/golden", af_root());
            derived = dir;
            who = "golden";
        }
    }
    if (derived && !af_path_inside(derived)) {
        snprintf(msg, msz,
                 "cannot write %s's output directory '%s': outside the MCP "
                 "root (root: %s)",
                 who, derived, af_confine());
        return 1;
    }
    return 0;
}

static void do_tools_call(const af_json *params, af_json *id,
                          const char *argv0) {
    const af_json *namev =
        params && params->type == AF_JSON_OBJECT ? af_json_get(params, "name")
                                                 : NULL;
    if (!namev || namev->type != AF_JSON_STRING) {
        emit(error_msg(id, -32602, "invalid params"));
        return;
    }
    size_t n;
    const af_cmd_spec *t = af_cmd_table(&n);
    const af_cmd_spec *c = NULL;
    for (size_t i = 0; i < n; i++)
        if (t[i].is_tool && !strcmp(namev->s, t[i].name)) {
            c = &t[i];
            break;
        }
    if (!c) { /* includes the mcp/--schema-check/--registry-list rows */
        char msg[256];
        snprintf(msg, sizeof msg, "unknown tool: %s", namev->s);
        emit(error_msg(id, -32602, msg));
        return;
    }
    const af_json *args = af_json_get(params, "arguments");
    if (args && args->type != AF_JSON_OBJECT) {
        emit(error_msg(id, -32602, "invalid params"));
        return;
    }
    char *margv[2 + AF_MAX_POS + 2 * AF_MAX_OPTS + 1];
    char obuf[AF_MAX_OPTS][AF_OPTBUF];
    char vbuf[AF_MAX_OPTS][AF_VALBUF];
    char why[256] = "";
    int margc = 0;
    if (build_argv(c, args, argv0, margv, &margc, obuf, vbuf, why,
                   sizeof why)) {
        emit(error_msg(id, -32602, why[0] ? why : "invalid params"));
        return;
    }
    /* M5.2b: containment and size BEFORE the command runs, so an escape
     * is refused with a reason and nothing is written, ever partially */
    char refuse[4096]; /* room for the longest path + root in a reason */
    if (precheck(c, args, refuse, sizeof refuse)) {
        tool_error(id, refuse);
        return;
    }
    int rc = 0;
    char *text = NULL;
    size_t tlen = 0;
    char first[1024];
    int crc = capture(margv, margc, &rc, &text, &tlen, first, sizeof first);
    if (crc < 0) {
        emit(error_msg(id, -32603, "internal error"));
        return;
    }
    if (crc > 0) { /* stdout over AF_MCP_MAX_TEXT: say so, never cut */
        char msg[256];
        snprintf(msg, sizeof msg,
                 "tool output too large: %llu bytes exceeds the 4 MiB limit "
                 "-- narrow the request",
                 (unsigned long long)tlen);
        tool_error(id, msg);
        return;
    }
    /* payload == CLI stdout whenever stdout is non-empty (rule 8); only
     * an EMPTY stdout falls back to the first stderr line, which is
     * where the CLI put the reason */
    char fallback[64];
    const char *payload = text;
    if (tlen == 0 && rc != 0) {
        if (first[0]) {
            payload = first;
        } else {
            snprintf(fallback, sizeof fallback,
                     "command failed with exit code %d", rc);
            payload = fallback;
        }
    }
    af_json *item = af_json_obj();
    af_json *content = af_json_arr();
    af_json *res = af_json_obj();
    if (!item || !content || !res) {
        af_json_free(item);
        af_json_free(content);
        af_json_free(res);
        free(text);
        emit(error_msg(id, -32603, "internal error"));
        return;
    }
    put(item, "type", af_json_str("text"));
    { /* the fallback strings are NUL-terminated; stdout bytes are not */
        size_t plen = payload == text ? tlen : strlen(payload);
        put(item, "text", af_json_strn(payload ? payload : "", plen));
    }
    push(content, item);          /* consumed */
    put(res, "content", content); /* consumed */
    put(res, "isError", af_json_bool(rc != 0));
    free(text);
    emit(result_msg(id, res));
}

/* ---- one JSON-RPC line -------------------------------------------------- */

static void handle_line(const char *line, size_t len, const char *argv0) {
    af_json *req = NULL;
    char err[256];
    if (af_json_parse(line, len, &req, err, sizeof err)) {
        emit(error_msg(af_json_null(), -32700, "parse error"));
        return;
    }
    if (!req || req->type != AF_JSON_OBJECT) {
        af_json_free(req);
        emit(error_msg(af_json_null(), -32600, "invalid request"));
        return;
    }
    const af_json *ver = af_json_get(req, "jsonrpc");
    const af_json *meth = af_json_get(req, "method");
    if (!ver || ver->type != AF_JSON_STRING || strcmp(ver->s, "2.0") ||
        !meth || meth->type != AF_JSON_STRING) {
        af_json_free(req);
        emit(error_msg(af_json_null(), -32600, "invalid request"));
        return;
    }
    const af_json *idv = af_json_get(req, "id");
    if (!idv) {
        /* notification: no response, and nothing runs -- the server
         * never performs a side effect it cannot acknowledge */
        af_json_free(req);
        return;
    }
    af_json *id = af_json_clone(idv);
    const af_json *params = af_json_get(req, "params");
    if (!strcmp(meth->s, "initialize")) {
        af_json *res = af_json_obj();
        af_json *caps = af_json_obj();
        af_json *tcaps = af_json_obj();
        af_json *info = af_json_obj();
        if (!res || !caps || !tcaps || !info) {
            af_json_free(res);
            af_json_free(caps);
            af_json_free(tcaps);
            af_json_free(info);
            emit(error_msg(id, -32603, "internal error"));
            af_json_free(req);
            return;
        }
        put(res, "protocolVersion", af_json_str(AF_MCP_PROTOCOL));
        put(tcaps, "listChanged", af_json_bool(0));
        put(caps, "tools", tcaps); /* consumed */
        put(res, "capabilities", caps); /* consumed */
        put(info, "name", af_json_str("arcforge"));
        put(info, "version", af_json_str(AF_MCP_VERSION));
        put(res, "serverInfo", info); /* consumed */
        emit(result_msg(id, res));
    } else if (!strcmp(meth->s, "tools/list")) {
        emit(result_msg(id, tools_list_result()));
    } else if (!strcmp(meth->s, "tools/call")) {
        do_tools_call(params, id, argv0);
    } else {
        emit(error_msg(id, -32601, "method not found"));
    }
    af_json_free(req);
}

/* ---- M5.2b: the containment root, resolved once at startup ------------- */

/* realpath(arg or cwd) into *out; returns 0, or -1 with a stderr note
 * (missing directory / not a directory are told apart, because a model
 * that mistyped --root deserves to be told which). */
static int resolve_root(const char *arg, char *out, size_t osz) {
    char buf[1024];
    if (arg && arg[0]) {
        if (strlen(arg) >= sizeof buf) {
            fprintf(stderr, "arcforge: mcp: the root path is too long\n");
            return -1;
        }
        snprintf(buf, sizeof buf, "%s", arg);
    } else if (!getcwd(buf, sizeof buf)) {
        fprintf(stderr, "arcforge: mcp: cannot read the working directory\n");
        return -1;
    }
    struct stat st;
    if (stat(buf, &st) != 0) {
        fprintf(stderr, "arcforge: mcp: --root '%s': %s\n", buf,
                strerror(errno));
        return -1;
    }
    if (!S_ISDIR(st.st_mode)) {
        fprintf(stderr, "arcforge: mcp: --root '%s': not a directory\n", buf);
        return -1;
    }
    char *rp = realpath(buf, NULL); /* symlinks resolved once, here */
    if (!rp) {
        fprintf(stderr, "arcforge: mcp: --root '%s': %s\n", buf,
                strerror(errno));
        return -1;
    }
    int too_long = strlen(rp) >= osz;
    if (!too_long) snprintf(out, osz, "%s", rp);
    free(rp);
    if (too_long) {
        fprintf(stderr, "arcforge: mcp: the root path is too long\n");
        return -1;
    }
    return 0;
}

/* M5.2b: read stdin one bounded line at a time. A line longer than
 * AF_MCP_MAX_LINE is answered with -32600 and the rest of it is
 * discarded byte by byte -- never buffered -- so one hostile request
 * cannot grow the server's heap and the NEXT line is served normally.
 * A final line without a trailing newline (EOF) is still handled, like
 * getline's did. */
int af_mcp_server(const char *argv0, const char *root) {
    char rbuf[1024];
    if (resolve_root(root, rbuf, sizeof rbuf)) return 2;
    if (af_set_confine(rbuf)) {
        fprintf(stderr, "arcforge: mcp: the root path is too long\n");
        return 2;
    }
    af_find_root(argv0); /* so af_root() answers the derived-dir checks */

    char *line = (char *)malloc(AF_MCP_MAX_LINE + 1);
    if (!line) {
        fprintf(stderr, "arcforge: mcp: out of memory\n");
        return 2;
    }
    for (;;) {
        size_t len = 0;
        int over = 0, eof = 0;
        for (;;) {
            int ch = fgetc(stdin);
            if (ch == EOF) {
                eof = 1;
                break;
            }
            if (ch == '\n') break;
            if (over) continue; /* discard the tail, never store it */
            if (len >= AF_MCP_MAX_LINE) {
                over = 1;
                continue;
            }
            line[len++] = (char)ch;
        }
        if (over) {
            emit(error_msg(af_json_null(), -32600,
                           "request line too long (limit 1 MiB)"));
            if (eof) break;
            continue; /* keep serving the next line */
        }
        if (eof && len == 0) break; /* clean EOF */
        while (len && (line[len - 1] == '\n' || line[len - 1] == '\r' ||
                       line[len - 1] == ' ' || line[len - 1] == '\t'))
            len--;
        size_t s = 0;
        while (s < len && (line[s] == ' ' || line[s] == '\t')) s++;
        if (s < len) handle_line(line + s, len - s, argv0); /* blank: skip */
        if (eof) break;
    }
    free(line);
    af_set_confine(NULL);
    return 0; /* EOF */
}
