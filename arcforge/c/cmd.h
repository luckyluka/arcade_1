/* cmd.h -- the rest of the `arcforge` CLI (M4.3), the M5.2 command
 * table, and the MCP server.
 *
 * Every af_cmd_* entry point mirrors one oracle subcommand of
 * tools/arcforge_ref.py, returns that command's exit code, and prints
 * exactly what `print(dump_json(...))` prints (indent=2, one trailing
 * newline). A traceback in the oracle is an exit 1 with an EMPTY stdout:
 * the function returns 1 having printed only a stderr note.
 *
 * Usage errors are exit 2.
 */
#ifndef ARCFORGE_CMD_H
#define ARCFORGE_CMD_H

#include <stddef.h>
#include <stdint.h>

/* arcforge list [archetypes|recipes|styles] */
int af_cmd_list(const char *kind, const char *argv0);

/* arcforge describe recipe|archetype|style NAME */
int af_cmd_describe(const char *kind, const char *name, const char *argv0);

/* arcforge golden ASSET.json [--update] */
int af_cmd_golden(const char *asset, int update, const char *argv0);

/* arcforge patch ASSET.json PATCHFILE -- M5.1: apply an RFC 6902 JSON
 * Patch document; the patched document on stdout, exit 0, the first
 * failing op as a stage-"patch" report, exit 1. */
int af_cmd_patch(const char *asset, const char *patchfile, const char *argv0);

/* arcforge test ASSET.json */
int af_cmd_test(const char *asset, const char *argv0);

/* arcforge render ASSET.json [--out DIR] [--scale N] */
int af_cmd_render(const char *asset, const char *out, int64_t scale,
                  const char *argv0);

/* arcforge lint */
int af_cmd_lint(const char *argv0);

/* arcforge sweep ARCHETYPE.json */
int af_cmd_sweep(const char *path, const char *argv0);

/* arcforge gen (M5.5): n candidates from seed, one archetype (NULL =
 * every sorted archetype name), written under out; the kept count and
 * the spec'd rejection counters on stdout. Oracle: tools/gen_assets.py. */
int af_cmd_gen(int64_t n, int64_t seed, const char *archetype,
               const char *out, const char *argv0);

/* ---- M5.2: the ONE command table --------------------------------------
 * Every subcommand is one row of af_cmd_table(). The same row drives
 * all three views of the surface, so they cannot drift apart:
 *
 *   usage()        (cli.c) -- name, positionals (meta or the choice
 *                    list), then options, in the row's order;
 *   parse_args()   (cli.c) -- positional bounds, choices, argparse-style
 *                    option prefixes; the CLI dispatch parses with it;
 *   tools/list and (mcp.c) -- name/description/inputSchema from the
 *   tools/call argv          same keys, and the argv a payload is run
 *                            with (positionals in table order, then
 *                            options in table order, a flag only when
 *                            true).
 *
 * A row with pos_max == 0 and no options takes NO tokens at all after
 * its name (not even `--`): lint and --registry-list. A 0-positional
 * row WITH options (mcp) accepts its options and rejects any
 * positional -- argparse's "unrecognized arguments", exit 2.
 *
 * M5.2b: every path-typed argument is marked in the table (one place)
 * with an af_path_kind, so the MCP server's containment check cannot be
 * forgotten for a new tool and tools/list can say which arguments are
 * paths. */

#define AF_MAX_POS 3
#define AF_MAX_OPTS 4

/* How an argument is used as a filesystem path (M5.2b). AF_PATH_NO:
 * not a path. AF_PATH_IN: a file the command READS -- the MCP server
 * requires it inside the MCP root and caps its size. AF_PATH_OUT: a
 * file or directory the command WRITES -- required inside the MCP root
 * and gated at every write chokepoint. Both kinds are resolved with the
 * same containment logic as `extends` (symlinks followed, existing
 * prefix realpath'd, nonexistent tail normalised lexically). */
typedef enum { AF_PATH_NO = 0, AF_PATH_IN, AF_PATH_OUT } af_path_kind;

/* An option's parsed value, addressed by the option's index in its row.
 * parse_args() pre-fills every slot with the row's default. */
typedef union {
    const char *s; /* AF_OPT_STR  */
    int64_t i;     /* AF_OPT_INT  */
    int b;         /* AF_OPT_FLAG */
} af_arg_val;

typedef struct {
    const char *pos[AF_MAX_POS]; /* positional values; NULL = absent   */
    af_arg_val opt[AF_MAX_OPTS]; /* option values, defaults pre-filled */
} af_args;

typedef enum { AF_OPT_STR, AF_OPT_INT, AF_OPT_FLAG } af_opt_type;

typedef struct {
    const char *name;   /* long option without the dashes: "out"       */
    af_opt_type type;
    const char *meta;   /* usage metavar ("DIR", "N"); NULL for flags  */
    const char *desc;   /* inputSchema description                     */
    const char *sdef;   /* AF_OPT_STR default (NULL when there is none)*/
    int64_t idef;       /* AF_OPT_INT default                          */
    af_path_kind path;  /* M5.2b: filesystem-path kind (AF_PATH_NO)     */
} af_opt_spec;

typedef struct {
    const char *key;    /* tools/call arguments key                    */
    const char *meta;   /* usage metavar; the choice list overrides it */
    const char *desc;   /* inputSchema description, or NULL            */
    const char *const *choices; /* NULL-terminated allowed values, or NULL */
    af_path_kind path;  /* M5.2b: filesystem-path kind (AF_PATH_NO)     */
} af_pos_spec;

typedef int (*af_cmd_fn)(const af_args *a, const char *argv0);

typedef struct {
    const char *name;   /* dispatch name; the MCP tool name for tools  */
    const char *desc;   /* tools/list description (NULL: not a tool)   */
    int is_tool;        /* 1 = in tools/list and callable via tools/call */
    int pos_min, pos_max; /* positional bounds (0,0: no tokens at all) */
    af_pos_spec pos[AF_MAX_POS];
    const af_opt_spec *opts; /* NULL when the row has no options       */
    int nopts;
    af_cmd_fn fn;
} af_cmd_spec;

/* The table, in usage order; *n = the row count. */
const af_cmd_spec *af_cmd_table(size_t *n);

/* Run one CLI invocation: argv[0] is the binary path (find_root uses
 * it), argv[1] the command. Returns the command's exit code; an unknown
 * command or any usage error prints usage on stderr and returns 2.
 * main() calls it with the process arguments; the MCP server calls it
 * with the argv it built for a tools/call. */
int af_cli_run(int argc, char **argv);

/* M5.2: the MCP server -- JSON-RPC 2.0 over stdio, one message per
 * line, serving initialize / tools/list / tools/call until EOF (then
 * exit 0). argv0 is the binary path handed to every command it runs.
 * M5.2b: root is the containment root (realpath'd once at startup;
 * NULL means "the directory the server was started in"; see
 * validate.c's af_set_confine). */
int af_mcp_server(const char *argv0, const char *root);

#endif /* ARCFORGE_CMD_H */
