#ifndef ARCADE1_PROJECT_STORE_H
#define ARCADE1_PROJECT_STORE_H

#include <stddef.h>
#include <stdint.h>

#define ARCADE1_PROJECT_STORE_SIZE      (64u * 1024u)
#define ARCADE1_PROJECT_BANK_SIZE       (32u * 1024u)

#define ARCADE1_PROJECT_MAX_RECORDS     128u
#define ARCADE1_PROJECT_NAME_MAX        32u

#define ARCADE1_PROJECT_TYPE_TILE       1u
#define ARCADE1_PROJECT_TYPE_LEVEL      2u
#define ARCADE1_PROJECT_TYPE_OBJECT      3u
#define ARCADE1_PROJECT_TYPE_SPAWN      4u

typedef enum {
    ARCADE1_PROJECT_OK = 0,
    ARCADE1_PROJECT_ERR_ARGUMENT = -1,
    ARCADE1_PROJECT_ERR_FORMAT = -2,
    ARCADE1_PROJECT_ERR_FULL = -3,
    ARCADE1_PROJECT_ERR_NOT_FOUND = -4,
    ARCADE1_PROJECT_ERR_EXISTS = -5,
    ARCADE1_PROJECT_ERR_TOO_LARGE = -6,
    ARCADE1_PROJECT_ERR_CORRUPT = -7
} arcade1_project_err_t;

typedef struct {
    uint32_t id;
    uint16_t type;
    uint16_t version;
    uint32_t size;
    uint32_t crc32;
    char name[ARCADE1_PROJECT_NAME_MAX];
} arcade1_project_record_t;

typedef struct {
    uint8_t *data;
    size_t size;

    /* Selected valid bank. */
    unsigned bank;

    /* Sequence number of selected bank. */
    uint32_t sequence;

    /* Number of live records. */
    uint32_t record_count;

    /* Next ID to allocate. Never decreases. */
    uint32_t next_id;
} arcade1_project_store_t;

void arcade1_project_store_init(arcade1_project_store_t *store,
                                void *data,
                                size_t size);

int arcade1_project_store_format(arcade1_project_store_t *store);

int arcade1_project_store_create(arcade1_project_store_t *store,
                                 const char *name,
                                 uint16_t type,
                                 uint16_t version,
                                 const void *data,
                                 uint32_t size,
                                 uint32_t *id);

int arcade1_project_store_read(arcade1_project_store_t *store,
                               uint32_t id,
                               void *data,
                               uint32_t capacity,
                               uint32_t *size);

int arcade1_project_store_update(arcade1_project_store_t *store,
                                 uint32_t id,
                                 const void *data,
                                 uint32_t size);

int arcade1_project_store_delete(arcade1_project_store_t *store,
                                 uint32_t id);

int arcade1_project_store_rename(arcade1_project_store_t *store,
                                 uint32_t id,
                                 const char *name);

int arcade1_project_store_list(arcade1_project_store_t *store,
                               arcade1_project_record_t *records,
                               uint32_t capacity);

int arcade1_project_store_find(arcade1_project_store_t *store,
                               const char *name,
                               uint32_t *id);

#endif