/* Host CLI: replay identity, `arcade1 pack`, `arcade1 project`. */
#ifndef ARCADE1_PROJECT_CMD_H
#define ARCADE1_PROJECT_CMD_H
#include "rom.h"
#include "store.h"

/* SHA-256 hex of the immutable cartridge content (ROM + ASET, never PROJ). */
void arcade1_cartridge_id(const void *rom, uint32_t rom_size,
                          const void *aset, uint32_t aset_size, char out[65]);
/* SHA-256 hex of the logical project: state, next_id, records. */
void arcade1_project_id(arcade1_store_t *s, char out[65]);
/* 0 if `script` has no identity lines or they match; 1 if it has matching
 * lines (a recording); -1 on mismatch. */
int  arcade1_replay_check(const char *script, const char *cart,
                          const char *project);
int  cmd_pack(int argc, char **argv);
int  cmd_project(int argc, char **argv);
#endif
