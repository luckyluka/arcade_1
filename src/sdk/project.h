/* Guest SDK: persistent project records. See docs/PROJECT_STORE.md.
 * Records are opaque bytes; type and version values belong to your game.
 *
 * create/update are saved by the machine at the end of the frame, with no
 * commit call. Each frame that changes something is a storage write, and may
 * wear flash: call them on an explicit save, never every frame.
 * A1P_OK means accepted by the machine, not yet known to be on disk. */
#ifndef ARCADE1_SDK_PROJECT_H
#define ARCADE1_SDK_PROJECT_H

#include <stdint.h>

#define A1P_REG(off) (*(volatile uint32_t *)(uintptr_t)(0x40000000u + (off)))

enum {
    A1P_OK, A1P_UNAVAILABLE, A1P_BAD_COMMAND, A1P_BAD_ADDRESS, A1P_BAD_NAME,
    A1P_NOT_FOUND, A1P_TOO_LARGE, A1P_NO_SPACE, A1P_TOO_MANY,
    A1P_BUFFER_TOO_SMALL, A1P_CORRUPT, A1P_UNSUPPORTED, A1P_IO, A1P_EXISTS
};
#define ARCADE1_PROJECT_ABI        1u      /* what this SDK was built for  */
#define ARCADE1_PROJECT_MAX_RECORD 0x8000u
enum { A1P_STATE_NONE, A1P_STATE_EMPTY, A1P_STATE_VALID, A1P_STATE_CORRUPT,
       A1P_STATE_NEWER };

typedef struct {
    uint16_t type, version;
    uint32_t size;
} arcade1_project_info_t;

static inline uint32_t a1p_run(uint32_t cmd)
{
    __asm__ volatile("" ::: "memory");      /* buffers are read by the host */
    A1P_REG(0x404) = cmd;
    __asm__ volatile("" ::: "memory");      /* ...and written by it */
    return A1P_REG(0x408);
}
static inline void a1p_buf(const void *data, uint32_t len)
{
    A1P_REG(0x410) = (uint32_t)(uintptr_t)data;
    A1P_REG(0x414) = len;
}
static inline void a1p_meta(const char *name, uint16_t type, uint16_t version)
{
    A1P_REG(0x418) = (uint32_t)(uintptr_t)name;
    A1P_REG(0x41C) = (uint32_t)type | (uint32_t)version << 16;
}

/* ABI offered by the host; 0 = a machine without project storage. */
static inline uint32_t arcade1_project_version(void) { return A1P_REG(0x400); }
static inline uint32_t arcade1_project_state(void)   { return A1P_REG(0x424); }

/* *id is written only on A1P_OK. */
static inline uint32_t arcade1_project_find(const char *name, uint32_t *id)
{
    A1P_REG(0x418) = (uint32_t)(uintptr_t)name;
    const uint32_t r = a1p_run(1);
    if (r == A1P_OK)
        *id = A1P_REG(0x40C);
    return r;
}
/* info is filled on A1P_OK and A1P_BUFFER_TOO_SMALL. */
static inline uint32_t arcade1_project_read(uint32_t id, void *data,
        uint32_t capacity, arcade1_project_info_t *info)
{
    A1P_REG(0x40C) = id;
    a1p_buf(data, capacity);
    const uint32_t r = a1p_run(2);
    if (r == A1P_OK || r == A1P_BUFFER_TOO_SMALL) {
        const uint32_t tv = A1P_REG(0x41C);
        info->type = (uint16_t)tv;
        info->version = (uint16_t)(tv >> 16);
        info->size = A1P_REG(0x420);
    }
    return r;
}
static inline uint32_t arcade1_project_create(const char *name, uint16_t type,
        uint16_t version, const void *data, uint32_t size, uint32_t *id)
{
    a1p_meta(name, type, version);
    a1p_buf(data, size);
    const uint32_t r = a1p_run(3);
    if (r == A1P_OK)
        *id = A1P_REG(0x40C);
    return r;
}
static inline uint32_t arcade1_project_update(uint32_t id, uint16_t type,
        uint16_t version, const void *data, uint32_t size)
{
    A1P_REG(0x40C) = id;
    A1P_REG(0x41C) = (uint32_t)type | (uint32_t)version << 16;
    a1p_buf(data, size);
    return a1p_run(4);
}

#endif
