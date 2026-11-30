/* cmd.h -- the rest of the `arcforge` CLI (M4.3).
 *
 * Every entry point mirrors one oracle subcommand of
 * tools/arcforge_ref.py, returns that command's exit code, and prints
 * exactly what `print(dump_json(...))` prints (indent=2, one trailing
 * newline). A traceback in the oracle is an exit 1 with an EMPTY stdout:
 * the function returns 1 having printed only a stderr note.
 *
 * Usage errors are exit 2.
 */
#ifndef ARCFORGE_CMD_H
#define ARCFORGE_CMD_H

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

#endif /* ARCFORGE_CMD_H */
