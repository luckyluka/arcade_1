/* main.c -- the `arcforge` entry point.
 *
 * All dispatch lives in cli.c (af_cli_run + the M5.2 command table that
 * also drives usage, argument parsing and the MCP tool list); `arcforge
 * mcp` enters the JSON-RPC server in mcp.c through the same table. This
 * file exists so the shipped binary has exactly one main().
 */
#include "cmd.h"

int main(int argc, char **argv) {
    return af_cli_run(argc, argv);
}
