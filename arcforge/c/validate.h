/* validate.h -- the `arcforge validate` command (M4.1c). */
#ifndef ARCFORGE_VALIDATE_H
#define ARCFORGE_VALIDATE_H

#include "json.h"

/* Validate an asset document. Returns the report node (owned by the
 * caller) to be printed with print_report(), or NULL when the oracle
 * would traceback: exit 1 with an empty stdout. */
af_json *af_validate(const char *asset_path, const char *argv0);

/* af_compile_asset(): validate plus the compiled IR (M4.2). *irs_out
 * receives one af_json IR per expanded document, in document order, or
 * NULL when any document could not produce one (invalid input, crash) --
 * the report itself is af_validate's, byte for byte. Pass irs_out = NULL
 * for plain validate. The caller owns both. */
af_json *af_compile_asset(const char *asset_path, const char *argv0,
                          af_json **irs_out);

/* Why af_validate() returned NULL (for a stderr note; never printed on
 * stdout). Valid until the next af_validate() call. */
const char *af_validate_why(void);

/* Clear the per-command crash latch (g_crash/g_why). The oracle is one
 * process per command, so the latch starts clear every run; af_cli_run()
 * calls this before dispatch so `arcforge mcp` (M5.2, one process, many
 * commands) behaves exactly like repeated standalone runs. A standalone
 * run is unaffected: its process already starts with the latch clear.
 * It does NOT touch the M5.2b containment root: that one is set once
 * when the MCP server starts and lives for the whole session. */
void af_state_reset(void);

/* ---- M5.2b: MCP containment (path confinement) --------------------------
 * The plain CLI never sets a root and every function below is a no-op
 * returning "allowed" -- CLI behaviour is byte-identical (rule 8).
 * `arcforge mcp` resolves its root once at startup (realpath of --root
 * or of the cwd) and passes it here; from then on every path argument
 * and every write target must resolve inside it. */

/* Set (or, with NULL/"" clear) the containment root. Returns 0, or -1
 * when `root` does not fit -- the caller must refuse to start (fail
 * closed: an unrepresentable root is not a permissive root). */
int af_set_confine(const char *root);

/* The containment root, or "" when unconfined. */
const char *af_confine(void);

/* 1 when `path` resolves inside the containment root (or when there is
 * no root). Resolution matches `extends`: realpath over the existing
 * part, lexical normalisation plus realpath(parent) for the rest, so
 * symlinks are followed before the check and a not-yet-existing target
 * is judged by where it would land. Paths that do not fit the internal
 * buffer are refused (fail closed). */
int af_path_inside(const char *path);

/* Like af_path_inside(), but for a WRITE: on refusal it prints
 * `arcforge: write outside the MCP root (<root>): <path>` to stderr and
 * returns 0, so a write chokepoint can refuse before opening anything.
 * Unconfined: always 1, no output. */
int af_write_allowed(const char *path);

/* ---- M4.3: the report-building pieces c/cmd.c shares with validate ----
 * The oracle builds every command's report from the same three
 * constructors (D, report, prefixed) and the same helpers, so these are
 * thin exports of the statics above -- one implementation, no drift. */

/* locate the arcforge root the way af_validate does (from the binary,
 * else an ancestor of the cwd, else the cwd); every command calls this
 * first so `g_root` is set for the registry and golden paths. */
void af_find_root(const char *argv0);
const char *af_root(void);

/* D(): code/severity/path/message[/observed/expected/suggestions/fix].
 * Takes ownership of the five value nodes (NULL skips them). */
af_json *af_diag(const char *code, const char *path, const char *message,
                 af_json *observed, af_json *expected,
                 af_json *suggestions, af_json *fix);

/* report(stage, asset, diags, stats): status/asset/stage/diagnostics
 * [/stats], FAIL iff an error severity is present. Takes ownership. */
af_json *af_report(const char *stage, af_json *asset, af_json *diags,
                   af_json *stats);

/* prefixed(): re-path every diagnostic of `diags` under `pfx` and move
 * the nodes into `out` (diags' shell is discarded). */
void af_prefixed_push(af_json *out, af_json *diags, const char *pfx);

/* sorted_strs() and close_arr(): the P0.6 suggestion list for a word
 * against an object's keys or an array's strings. */
af_json *af_sorted_strs(const af_json *v);
af_json *af_close_arr(const af_json *word, const af_json *options);

int af_has_error(const af_json *diags);

/* asset_id(doc): `doc.get("asset", {}).get("id", "?")`, "?" otherwise. */
af_json *af_asset_id(const af_json *doc);

/* num4(): a number as it appears in report *text* (OUTPUT_FORMAT.md) --
 * bools as true/false, floats with exactly four decimals, integers plain.
 * `buf` needs at least 32 bytes. */
void af_num4(const af_json *v, char *buf, size_t sz);

/* ---- M4.3: the four statics `lint` shares with validate ----------------
 * Thin exports of validate.c's statics: the registry-file walk and the
 * synthetic documents `lint` compiles go through exactly the same code
 * as the validate command. Each returns NULL when the oracle would
 * raise (traceback: exit 1, empty stdout). */

/* schema_diags(doc, <name>, base_path) with <name> a file under
 * <root>/schema/. */
af_json *af_schema_named(const af_json *doc, const char *name,
                         const char *base_path);

/* compile_asset(): diagnostics for an in-memory document; *ir_out then
 * holds the IR, or NULL when the document produced none. */
af_json *af_compile_doc(const af_json *doc, const af_json *reg,
                        const char *base_dir, af_json **ir_out);

/* check_recipe_doc() / check_style_pack(): the registry cross-checks. */
af_json *af_check_recipe_doc(const af_json *doc, const char *base_path);
af_json *af_check_style_pack(const af_json *doc, const af_json *reg,
                             const char *base_path);

/* ---- M4.3: the document driver behind render / test / golden -----------
 * Those three commands always treat their input as an ASSET document: the
 * oracle's cmd_render/cmd_test/cmd_golden call load_asset_docs() directly,
 * so a style pack or recipe document is schema-checked against
 * asset.schema.json (and reported with an asset id) instead of taking
 * `validate`'s style/recipe branch. This driver is that path.
 *
 * Fill `run` and return 0, or return -1 when the oracle would traceback:
 * the caller prints a stderr note and exits 1 with an EMPTY stdout. */
typedef struct {
    af_json *orig_id;       /* asset_id() of the raw document */
    af_json *xdiags;        /* expansion diagnostics, NULL when none */
    af_json *ids;           /* nd id nodes, document order */
    af_json **doc_diags;    /* nd arrays of compile diagnostics, already
                             * prefixed with pfxs[i] (the oracle's
                             * prefixed(d3, pfx)) */
    char **pfxs;            /* nd variant prefixes, "" or "/variants/<i>" */
    af_json **irs;          /* nd IRs, NULL where a document produced none */
    size_t nd;
} af_asset_run;

void af_asset_run_free(af_asset_run *run);
int af_asset_docs_run(const char *asset_path, const char *argv0,
                      af_asset_run *run);

#endif
