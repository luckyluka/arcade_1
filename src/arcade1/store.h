/* ARCADE-1 Persistent Project Store. Format and ABI: docs/PROJECT_STORE.md.
 *
 * Platform-neutral: storage is reached only through arcade1_store_dev_t
 * (erase/write/read/sync), so RAM, SAVE_RAM, a save file and raw flash all
 * work. No filesystem and no atomic rename are assumed. Records are opaque. */
#ifndef ARCADE1_STORE_H
#define ARCADE1_STORE_H

#include <stddef.h>
#include <stdint.h>

#define ARCADE1_STORE_SLOT_SIZE    0x10000u  /* 64 KiB: project capacity   */
#define ARCADE1_STORE_SIZE         (2u * ARCADE1_STORE_SLOT_SIZE)
#define ARCADE1_STORE_VERSION      1u
#define ARCADE1_STORE_HEADER_SIZE  40u
#define ARCADE1_STORE_ENTRY_SIZE   56u
#define ARCADE1_STORE_MAX_RECORDS  64u
#define ARCADE1_STORE_MAX_RECORD   0x8000u   /* 32 KiB                     */
#define ARCADE1_STORE_NAME_SIZE    32u       /* including the NUL          */

/* Result codes. The guest ABI returns these values: append only. */
typedef enum {
    ARCADE1_STORE_OK = 0,
    ARCADE1_STORE_UNAVAILABLE,
    ARCADE1_STORE_BAD_COMMAND,
    ARCADE1_STORE_BAD_ADDRESS,
    ARCADE1_STORE_BAD_NAME,
    ARCADE1_STORE_NOT_FOUND,
    ARCADE1_STORE_TOO_LARGE,
    ARCADE1_STORE_NO_SPACE,
    ARCADE1_STORE_TOO_MANY,
    ARCADE1_STORE_BUFFER_TOO_SMALL,
    ARCADE1_STORE_CORRUPT,
    ARCADE1_STORE_UNSUPPORTED,
    ARCADE1_STORE_IO,
    ARCADE1_STORE_EXISTS        /* names are unique */
} arcade1_store_err_t;

typedef enum {
    ARCADE1_STORE_NONE = 0,  /* no storage attached                        */
    ARCADE1_STORE_EMPTY,     /* never committed                            */
    ARCADE1_STORE_VALID,     /* committed or seeded (may hold 0 records)   */
    ARCADE1_STORE_BAD,       /* committed data exists, none of it valid    */
    ARCADE1_STORE_NEWER      /* written by a newer format                  */
} arcade1_store_state_t;

/* Offsets are relative to the whole 2-slot area. 0 = success. erase() sets
 * bytes to 0xFF; write() is only ever applied to erased bytes (NOR safe). */
typedef struct {
    void *ctx;
    int (*read) (void *ctx, uint32_t off, void *buf, uint32_t len);
    int (*erase)(void *ctx, uint32_t off, uint32_t len);
    int (*write)(void *ctx, uint32_t off, const void *buf, uint32_t len);
    int (*sync) (void *ctx);
} arcade1_store_dev_t;

typedef struct {
    uint32_t id;
    uint16_t type, version;
    uint32_t size;
    char     name[ARCADE1_STORE_NAME_SIZE];
} arcade1_store_record_t;

typedef struct {
    arcade1_store_dev_t    dev;
    int                    opened, dirty, active, recovered;
    arcade1_store_state_t  state;
    uint32_t               sequence, next_id, count, arena_used, seed_size;
    arcade1_store_record_t rec[ARCADE1_STORE_MAX_RECORDS];
    uint8_t                arena[ARCADE1_STORE_SLOT_SIZE];
    uint8_t                scratch[ARCADE1_STORE_SLOT_SIZE];
    uint8_t                seed[ARCADE1_STORE_SLOT_SIZE];
} arcade1_store_t;

/* attach() does no I/O: the device is read on first use, so a libretro
 * frontend can fill SAVE_RAM after content load. `seed` (may be NULL) is a
 * cartridge's PROJ section, used only while the device is EMPTY. */
void arcade1_store_attach(arcade1_store_t *s, arcade1_store_dev_t dev,
                          const void *seed, size_t seed_size);
arcade1_store_state_t arcade1_store_state(arcade1_store_t *s);
void arcade1_store_reload(arcade1_store_t *s);   /* drop uncommitted changes */

/* Records are ordered by ascending id; index 0..count-1. */
uint32_t arcade1_store_count(arcade1_store_t *s);
const arcade1_store_record_t *arcade1_store_at(arcade1_store_t *s, uint32_t i);
const arcade1_store_record_t *arcade1_store_find(arcade1_store_t *s, uint32_t id,
                                                 const uint8_t **data);

/* 0 if no record has this name. */
uint32_t arcade1_store_find_name(arcade1_store_t *s, const char *name);

arcade1_store_err_t arcade1_store_create(arcade1_store_t *s, const char *name,
        uint16_t type, uint16_t version, const void *data, uint32_t size,
        uint32_t *id);
/* name == NULL keeps the current name. */
arcade1_store_err_t arcade1_store_write(arcade1_store_t *s, uint32_t id,
        const char *name, uint16_t type, uint16_t version,
        const void *data, uint32_t size);
arcade1_store_err_t arcade1_store_rename(arcade1_store_t *s, uint32_t id,
                                         const char *name);
arcade1_store_err_t arcade1_store_delete(arcade1_store_t *s, uint32_t id);
arcade1_store_err_t arcade1_store_commit(arcade1_store_t *s);

/* Current contents as one slot image; returns its length. */
uint32_t arcade1_store_export(arcade1_store_t *s,
                              uint8_t out[ARCADE1_STORE_SLOT_SIZE]);

/* RAM-backed device over ARCADE1_STORE_SIZE bytes. */
arcade1_store_dev_t arcade1_store_mem_dev(uint8_t *mem);

#endif
