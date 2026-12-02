/* mcp.c -- M5.2: the MCP server.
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
 * Errors follow JSON-RPC: -32700 parse error (id null), -32600 invalid
 * request (id null), -32601 unknown method, -32602 unknown tool or
 * unknown / mistyped argument, -32603 internal error (never observed:
 * only allocation failures). A request without `id` is a notification:
 * no response, and nothing runs. Blank lines are ignored; EOF exits 0.
 *
 * Messages are written with the compact writer (OUTPUT_FORMAT rule 7:
 * ", " between items, ": " between key and value), one per line, flushed
 * per message. tests/test_m52_mcp.py pins the handshake bytes, the
 * error contract and every payload -- plain and under the sanitizers.
 */
#define _XOPEN_SOURCE 700 /* dup(), dup2(), fileno() under -std=c11 */

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#include "cmd.h"
#include "json.h"

#define AF_MCP_PROTOCOL "2025-06-18" /* pinned in the handshake */
#define AF_MCP_VERSION "2.0"         /* serverInfo version; pinned too */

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

/* Run the CLI with stdout redirected into a temp file; hand back its
 * bytes and exit code. stdout is restored before returning, so the
 * server's own responses keep flowing to the real stdout. stderr is
 * never redirected: usage and diagnostics stay on the server's stderr,
 * and stderr is not part of payload parity. */
static int capture(char **argv, int argc, int *rc, char **out, size_t *len) {
    *out = NULL;
    *len = 0;
    fflush(stdout);
    int saved = dup(STDOUT_FILENO);
    if (saved < 0) return -1;
    FILE *tmp = tmpfile();
    if (!tmp) {
        close(saved);
        return -1;
    }
    if (dup2(fileno(tmp), STDOUT_FILENO) < 0) {
        fclose(tmp);
        close(saved);
        return -1;
    }
    *rc = af_cli_run(argc, argv);
    fflush(stdout);
    dup2(saved, STDOUT_FILENO);
    close(saved);
    if (fseek(tmp, 0, SEEK_END) != 0) {
        fclose(tmp);
        return -1;
    }
    long n = ftell(tmp);
    if (n < 0 || fseek(tmp, 0, SEEK_SET) != 0) {
        fclose(tmp);
        return -1;
    }
    char *buf = (char *)malloc((size_t)n + 1);
    if (!buf) {
        fclose(tmp);
        return -1;
    }
    size_t got = fread(buf, 1, (size_t)n, tmp);
    buf[got] = '\0';
    fclose(tmp);
    *out = buf;
    *len = got;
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
    int rc = 0;
    char *text = NULL;
    size_t tlen = 0;
    if (capture(margv, margc, &rc, &text, &tlen)) {
        emit(error_msg(id, -32603, "internal error"));
        return;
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
    put(item, "text", af_json_strn(text ? text : "", tlen));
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

int af_mcp_server(const char *argv0) {
    char *line = NULL;
    size_t cap = 0;
    ssize_t got;
    while ((got = getline(&line, &cap, stdin)) != -1) {
        size_t len = (size_t)got;
        while (len && (line[len - 1] == '\n' || line[len - 1] == '\r' ||
                       line[len - 1] == ' ' || line[len - 1] == '\t'))
            len--;
        size_t s = 0;
        while (s < len && (line[s] == ' ' || line[s] == '\t')) s++;
        if (s == len) continue; /* blank line: ignored */
        handle_line(line + s, len - s, argv0);
    }
    free(line);
    return 0; /* EOF */
}
