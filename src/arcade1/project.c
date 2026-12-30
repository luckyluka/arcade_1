#include "project.h"

#include <stdio.h>
#include <string.h>

/* Host pointer for a guest range, or NULL. Writes need RAM. */
static uint8_t *guest(arcade1_bus_t *b, uint32_t addr, uint32_t len, int write)
{
    uint32_t o = addr - ARCADE1_RAM_BASE;
    if (o <= ARCADE1_RAM_SIZE && len <= ARCADE1_RAM_SIZE - o)
        return b->ram + o;
    if (write)
        return NULL;
    o = addr - ARCADE1_ROM_BASE;
    if (o <= ARCADE1_ROM_SIZE && len <= ARCADE1_ROM_SIZE - o)
        return b->rom + o;
    o = addr - ARCADE1_ASSET_BASE;
    if (b->asset && o <= b->asset_size && len <= b->asset_size - o)
        return b->asset + o;
    return NULL;
}

static int guest_name(arcade1_bus_t *b, uint32_t addr,
                      char out[ARCADE1_STORE_NAME_SIZE])
{
    for (uint32_t i = 0; i < ARCADE1_STORE_NAME_SIZE; i++) {
        const uint8_t *p = guest(b, addr + i, 1, 0);
        if (!p)
            return 0;
        out[i] = (char)*p;
        if (!*p)
            return 1;
    }
    return 0;
}

static arcade1_store_err_t command(arcade1_project_dev_t *d,
                                   arcade1_bus_t *b, uint32_t cmd)
{
    arcade1_store_t *s = d->store;
    const arcade1_store_state_t st = arcade1_store_state(s);
    char name[ARCADE1_STORE_NAME_SIZE];
    const uint8_t *in = NULL;
    arcade1_store_err_t e;

    if (cmd < ARCADE1_PROJECT_FIND || cmd > ARCADE1_PROJECT_UPDATE)
        return ARCADE1_STORE_BAD_COMMAND;
    if (st == ARCADE1_STORE_NONE)  return ARCADE1_STORE_UNAVAILABLE;
    if (st == ARCADE1_STORE_BAD)   return ARCADE1_STORE_CORRUPT;
    if (st == ARCADE1_STORE_NEWER) return ARCADE1_STORE_UNSUPPORTED;

    if (cmd == ARCADE1_PROJECT_CREATE || cmd == ARCADE1_PROJECT_UPDATE) {
        if (d->len > ARCADE1_STORE_MAX_RECORD)
            return ARCADE1_STORE_TOO_LARGE;
        if (d->len && !(in = guest(b, d->addr, d->len, 0)))
            return ARCADE1_STORE_BAD_ADDRESS;
    }

    if ((cmd == ARCADE1_PROJECT_FIND || cmd == ARCADE1_PROJECT_CREATE) &&
        (!guest_name(b, d->name, name) || !name[0]))
        return ARCADE1_STORE_BAD_NAME;

    const uint16_t type = (uint16_t)d->type;
    const uint16_t ver = (uint16_t)(d->type >> 16);

    switch (cmd) {
    case ARCADE1_PROJECT_FIND: {
        const uint32_t id = arcade1_store_find_name(s, name);
        if (!id)
            return ARCADE1_STORE_NOT_FOUND;
        d->id = id;
        return ARCADE1_STORE_OK;
    }

    case ARCADE1_PROJECT_READ: {
        const uint8_t *data;
        const arcade1_store_record_t *r =
            arcade1_store_find(s, d->id, &data);

        if (!r)
            return ARCADE1_STORE_NOT_FOUND;

        d->result = r->size;
        d->type = (uint32_t)r->type | (uint32_t)r->version << 16;

        if (d->len < r->size)
            return ARCADE1_STORE_BUFFER_TOO_SMALL;

        if (r->size) {
            uint8_t *out = guest(b, d->addr, r->size, 1);
            if (!out)
                return ARCADE1_STORE_BAD_ADDRESS;
            memcpy(out, data, r->size);
        }

        return ARCADE1_STORE_OK;
    }

    case ARCADE1_PROJECT_CREATE:
        e = arcade1_store_create(s, name, type, ver,
                                 in, d->len, &d->id);
        break;

    default: /* UPDATE: the name is kept */
        e = arcade1_store_write(s, d->id, NULL, type, ver,
                                in, d->len);
        break;
    }

    if (e == ARCADE1_STORE_OK) {
        d->commit_pending = 1;
    } else {
        fprintf(stderr,
                "project: command %u failed: %d\n",
                cmd, (int)e);
    }

    return e;
}

void arcade1_project_reset(arcade1_project_dev_t *d)
{
    arcade1_store_t *s = d->store;

    memset(d, 0, sizeof *d);

    d->store = s;

    arcade1_store_reload(s);
}

uint32_t arcade1_project_mmio_read(arcade1_project_dev_t *d,
                                   uint32_t offset)
{
    switch (offset) {
    case ARCADE1_PROJECT_REG_VERSION:
        return ARCADE1_PROJECT_ABI;

    case ARCADE1_PROJECT_REG_STATUS:
        return d->status;

    case ARCADE1_PROJECT_REG_ID:
        return d->id;

    case ARCADE1_PROJECT_REG_ADDR:
        return d->addr;

    case ARCADE1_PROJECT_REG_LEN:
        return d->len;

    case ARCADE1_PROJECT_REG_NAME:
        return d->name;

    case ARCADE1_PROJECT_REG_TYPE:
        return d->type;

    case ARCADE1_PROJECT_REG_RESULT:
        return d->result;

    case ARCADE1_PROJECT_REG_STATE:
        return (uint32_t)arcade1_store_state(d->store);

    default:
        return 0;
    }
}

void arcade1_project_mmio_write(arcade1_project_dev_t *d,
                                arcade1_bus_t *bus,
                                uint32_t offset,
                                uint32_t value)
{
    switch (offset) {
    case ARCADE1_PROJECT_REG_CMD:
        d->result = 0;
        d->status = (uint32_t)command(d, bus, value);
        break;

    case ARCADE1_PROJECT_REG_ID:
        d->id = value;
        break;

    case ARCADE1_PROJECT_REG_ADDR:
        d->addr = value;
        break;

    case ARCADE1_PROJECT_REG_LEN:
        d->len = value;
        break;

    case ARCADE1_PROJECT_REG_NAME:
        d->name = value;
        break;

    case ARCADE1_PROJECT_REG_TYPE:
        d->type = value;
        break;

    default:
        break;
    }
}

void arcade1_project_end_frame(arcade1_project_dev_t *d)
{
    if (!d->commit_pending)
        return;

    d->commit_pending = 0;

    const arcade1_store_err_t e =
        arcade1_store_commit(d->store);

    fprintf(stderr,
            "project: commit result=%d\n",
            (int)e);

    if (e != ARCADE1_STORE_OK)
        d->host_error = e;
}