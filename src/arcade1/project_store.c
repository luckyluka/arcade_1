#include "project_store.h"
#include "rom.h"

#include <string.h>

#define STORE_MAGIC       0x31545350u /* "PST1" */
#define STORE_VERSION     1u
#define STORE_HEADER_SIZE 32u
#define STORE_RECORD_SIZE 52u

#define INVALID_ID        0u

/*
 * Bank:
 *
 *   0x00  magic
 *   0x04  version
 *   0x06  header_size
 *   0x08  sequence
 *   0x0c  record_count
 *   0x10  next_id
 *   0x14  used_bytes
 *   0x18  payload_crc32
 *   0x1c  header_crc32
 *
 * Records follow immediately after the header.
 *
 * Record:
 *
 *   0x00  id
 *   0x04  type
 *   0x06  version
 *   0x08  size
 *   0x0c  crc32
 *   0x10  name[32]
 *   0x30  data_offset
 *   0x34  reserved
 *
 * Data follows the record table.
 */

static uint16_t rd16(const uint8_t *p)
{
    return (uint16_t)p[0] |
           ((uint16_t)p[1] << 8);
}

static uint32_t rd32(const uint8_t *p)
{
    return ((uint32_t)p[0]) |
           ((uint32_t)p[1] << 8) |
           ((uint32_t)p[2] << 16) |
           ((uint32_t)p[3] << 24);
}

static void wr16(uint8_t *p, uint16_t v)
{
    p[0] = (uint8_t)(v);
    p[1] = (uint8_t)(v >> 8);
}

static void wr32(uint8_t *p, uint32_t v)
{
    p[0] = (uint8_t)(v);
    p[1] = (uint8_t)(v >> 8);
    p[2] = (uint8_t)(v >> 16);
    p[3] = (uint8_t)(v >> 24);
}

static uint8_t *bank_ptr(arcade1_project_store_t *store, unsigned bank)
{
    return store->data + ((size_t)bank * ARCADE1_PROJECT_BANK_SIZE);
}

static uint32_t header_crc(const uint8_t *bank)
{
    return arcade1_crc32(bank, 28);
}

static int header_valid(const uint8_t *bank)
{
    if (rd32(bank + 0) != STORE_MAGIC)
        return 0;

    if (rd16(bank + 4) != STORE_VERSION)
        return 0;

    if (rd16(bank + 6) != STORE_HEADER_SIZE)
        return 0;

    if (rd32(bank + 0x1c) != header_crc(bank))
        return 0;

    if (rd32(bank + 0x0c) > ARCADE1_PROJECT_MAX_RECORDS)
        return 0;

    if (rd32(bank + 0x10) == INVALID_ID)
        return 0;

    if (rd32(bank + 0x14) > ARCADE1_PROJECT_BANK_SIZE)
        return 0;

    return 1;
}

static int bank_valid(const uint8_t *bank)
{
    uint32_t record_count;
    uint32_t used_bytes;
    uint32_t payload_crc;

    if (!header_valid(bank))
        return 0;

    record_count = rd32(bank + 0x0c);
    used_bytes = rd32(bank + 0x14);
    payload_crc = rd32(bank + 0x18);

    if (used_bytes < STORE_HEADER_SIZE)
        return 0;

    if (used_bytes > ARCADE1_PROJECT_BANK_SIZE)
        return 0;

    if (record_count > 0) {
        size_t table_end =
            STORE_HEADER_SIZE +
            ((size_t)record_count * STORE_RECORD_SIZE);

        if (table_end > used_bytes)
            return 0;
    }

    if (arcade1_crc32(bank + STORE_HEADER_SIZE,
                      used_bytes - STORE_HEADER_SIZE) != payload_crc)
        return 0;

    return 1;
}

static void write_header(uint8_t *bank,
                         uint32_t sequence,
                         uint32_t record_count,
                         uint32_t next_id,
                         uint32_t used_bytes)
{
    memset(bank, 0, STORE_HEADER_SIZE);

    wr32(bank + 0x00, STORE_MAGIC);
    wr16(bank + 0x04, STORE_VERSION);
    wr16(bank + 0x06, STORE_HEADER_SIZE);
    wr32(bank + 0x08, sequence);
    wr32(bank + 0x0c, record_count);
    wr32(bank + 0x10, next_id);
    wr32(bank + 0x14, used_bytes);

    wr32(bank + 0x18,
         arcade1_crc32(bank + STORE_HEADER_SIZE,
                       used_bytes - STORE_HEADER_SIZE));

    wr32(bank + 0x1c, header_crc(bank));
}

static int name_valid(const char *name)
{
    if (!name || !name[0])
        return 0;

    if (strlen(name) >= ARCADE1_PROJECT_NAME_MAX)
        return 0;

    return 1;
}

static uint8_t *record_ptr(uint8_t *bank, uint32_t index)
{
    return bank +
           STORE_HEADER_SIZE +
           ((size_t)index * STORE_RECORD_SIZE);
}

static const uint8_t *record_ptr_const(const uint8_t *bank,
                                        uint32_t index)
{
    return bank +
           STORE_HEADER_SIZE +
           ((size_t)index * STORE_RECORD_SIZE);
}

static uint32_t record_id(const uint8_t *record)
{
    return rd32(record + 0x00);
}

static uint16_t record_type(const uint8_t *record)
{
    return rd16(record + 0x04);
}

static uint16_t record_version(const uint8_t *record)
{
    return rd16(record + 0x06);
}

static uint32_t record_size(const uint8_t *record)
{
    return rd32(record + 0x08);
}

static uint32_t record_crc(const uint8_t *record)
{
    return rd32(record + 0x0c);
}

static uint32_t record_data_offset(const uint8_t *record)
{
    return rd32(record + 0x30);
}

static int find_record_index(const arcade1_project_store_t *store,
                             uint32_t id,
                             uint32_t *index)
{
    const uint8_t *bank;
    uint32_t count;
    uint32_t i;

    if (!store || !index || id == INVALID_ID)
        return ARCADE1_PROJECT_ERR_ARGUMENT;

    bank = bank_ptr((arcade1_project_store_t *)store, store->bank);
    count = rd32(bank + 0x0c);

    for (i = 0; i < count; ++i) {
        const uint8_t *rec = record_ptr_const(bank, i);

        if (record_id(rec) == id) {
            *index = i;
            return ARCADE1_PROJECT_OK;
        }
    }

    return ARCADE1_PROJECT_ERR_NOT_FOUND;
}

static int find_name(const arcade1_project_store_t *store,
                     const char *name,
                     uint32_t ignore_id)
{
    const uint8_t *bank;
    uint32_t count;
    uint32_t i;

    if (!name)
        return 0;

    bank = bank_ptr((arcade1_project_store_t *)store, store->bank);
    count = rd32(bank + 0x0c);

    for (i = 0; i < count; ++i) {
        const uint8_t *rec = record_ptr_const(bank, i);

        if (record_id(rec) == ignore_id)
            continue;

        if (strncmp((const char *)(rec + 0x10),
                    name,
                    ARCADE1_PROJECT_NAME_MAX) == 0)
            return 1;
    }

    return 0;
}

void arcade1_project_store_init(arcade1_project_store_t *store,
                                void *data,
                                size_t size)
{
    uint8_t *p;
    int valid0;
    int valid1;
    uint32_t seq0 = 0;
    uint32_t seq1 = 0;

    memset(store, 0, sizeof(*store));

    store->data = (uint8_t *)data;
    store->size = size;

    if (!data || size != ARCADE1_PROJECT_STORE_SIZE)
        return;

    p = store->data;

    valid0 = bank_valid(p);
    valid1 = bank_valid(p + ARCADE1_PROJECT_BANK_SIZE);

    if (valid0)
        seq0 = rd32(p + 0x08);

    if (valid1)
        seq1 = rd32(p + ARCADE1_PROJECT_BANK_SIZE + 0x08);

    if (!valid0 && !valid1)
        return;

    if (valid1 && (!valid0 || seq1 > seq0))
        store->bank = 1;
    else
        store->bank = 0;

    p = bank_ptr(store, store->bank);

    store->sequence = rd32(p + 0x08);
    store->record_count = rd32(p + 0x0c);
    store->next_id = rd32(p + 0x10);
}

int arcade1_project_store_format(arcade1_project_store_t *store)
{
    uint8_t *bank0;
    uint8_t *bank1;

    if (!store || !store->data ||
        store->size != ARCADE1_PROJECT_STORE_SIZE)
        return ARCADE1_PROJECT_ERR_ARGUMENT;

    bank0 = bank_ptr(store, 0);
    bank1 = bank_ptr(store, 1);

    memset(bank0, 0, ARCADE1_PROJECT_BANK_SIZE);
    memset(bank1, 0, ARCADE1_PROJECT_BANK_SIZE);

    /*
     * IDs start at 1. Zero is reserved as invalid.
     */
    write_header(bank0, 1, 0, 1, STORE_HEADER_SIZE);

    store->bank = 0;
    store->sequence = 1;
    store->record_count = 0;
    store->next_id = 1;

    /*
     * Bank 1 remains invalid until the first mutation.
     */
    return ARCADE1_PROJECT_OK;
}

int arcade1_project_store_create(arcade1_project_store_t *store,
                                 const char *name,
                                 uint16_t type,
                                 uint16_t version,
                                 const void *data,
                                 uint32_t size,
                                 uint32_t *id)
{
    arcade1_project_record_t records[ARCADE1_PROJECT_MAX_RECORDS];
    uint32_t count;
    uint32_t next_id;
    uint32_t i;
    uint32_t new_id;
    int rc;

    if (!store || !name || !data || !id)
        return ARCADE1_PROJECT_ERR_ARGUMENT;

    if (!name_valid(name))
        return ARCADE1_PROJECT_ERR_ARGUMENT;

    if (size > ARCADE1_PROJECT_BANK_SIZE)
        return ARCADE1_PROJECT_ERR_TOO_LARGE;

    if (store->record_count >= ARCADE1_PROJECT_MAX_RECORDS)
        return ARCADE1_PROJECT_ERR_FULL;

    if (find_name(store, name, INVALID_ID))
        return ARCADE1_PROJECT_ERR_EXISTS;

    memset(records, 0, sizeof(records));

    count = store->record_count;
    next_id = store->next_id;

    if (next_id == INVALID_ID)
        next_id = 1;

    new_id = next_id++;

    for (i = 0; i < count; ++i) {
        const uint8_t *old =
            record_ptr_const(bank_ptr(store, store->bank), i);

        records[i].id = record_id(old);
        records[i].type = record_type(old);
        records[i].version = record_version(old);
        records[i].size = record_size(old);
        records[i].crc32 = record_crc(old);

        memcpy(records[i].name,
               old + 0x10,
               ARCADE1_PROJECT_NAME_MAX);
    }

    records[count].id = new_id;
    records[count].type = type;
    records[count].version = version;
    records[count].size = size;
    records[count].crc32 = arcade1_crc32(data, size);

    memset(records[count].name, 0, ARCADE1_PROJECT_NAME_MAX);
    memcpy(records[count].name, name, strlen(name));

    /*
     * rebuild() needs data pointers. We temporarily use the local
     * reserved field through a small internal copy mechanism below.
     *
     * Because the public record intentionally contains no pointer, do the
     * rebuild manually here.
     */
    {
        uint8_t *new_bank;
        uint8_t *old_bank;
        unsigned new_bank_index;
        uint32_t used;
        uint32_t sequence;

        old_bank = bank_ptr(store, store->bank);
        new_bank_index = store->bank ^ 1u;
        new_bank = bank_ptr(store, new_bank_index);

        sequence = store->sequence + 1u;
        if (sequence == 0)
            sequence = 1;

        memset(new_bank, 0, ARCADE1_PROJECT_BANK_SIZE);

        used = STORE_HEADER_SIZE +
               (count + 1u) * STORE_RECORD_SIZE;

        for (i = 0; i < count; ++i) {
            uint8_t *dst = record_ptr(new_bank, i);
            const uint8_t *src = record_ptr_const(old_bank, i);
            uint32_t old_size = record_size(src);

            if ((uint64_t)used + old_size >
                ARCADE1_PROJECT_BANK_SIZE)
                return ARCADE1_PROJECT_ERR_FULL;

            memcpy(dst, src, STORE_RECORD_SIZE);
            wr32(dst + 0x30, used);

            if (old_size > 0) {
                uint32_t old_offset = record_data_offset(src);

                memcpy(new_bank + used,
                       old_bank + old_offset,
                       old_size);

                used += old_size;
            }
        }

        {
            uint8_t *dst = record_ptr(new_bank, count);

            memset(dst, 0, STORE_RECORD_SIZE);

            if ((uint64_t)used + size >
                ARCADE1_PROJECT_BANK_SIZE)
                return ARCADE1_PROJECT_ERR_FULL;

            wr32(dst + 0x00, new_id);
            wr16(dst + 0x04, type);
            wr16(dst + 0x06, version);
            wr32(dst + 0x08, size);
            wr32(dst + 0x0c, records[count].crc32);

            memcpy(dst + 0x10, name, strlen(name));
            wr32(dst + 0x30, used);

            if (size > 0) {
                memcpy(new_bank + used, data, size);
                used += size;
            }
        }

        write_header(new_bank,
                     sequence,
                     count + 1u,
                     next_id,
                     used);

        store->bank = new_bank_index;
        store->sequence = sequence;
        store->record_count = count + 1u;
        store->next_id = next_id;
    }

    *id = new_id;

    rc = ARCADE1_PROJECT_OK;
    return rc;
}

int arcade1_project_store_read(arcade1_project_store_t *store,
                               uint32_t id,
                               void *data,
                               uint32_t capacity,
                               uint32_t *size)
{
    uint32_t index;
    const uint8_t *bank;
    const uint8_t *rec;
    uint32_t rec_size;
    uint32_t offset;

    if (!store || !data || !size)
        return ARCADE1_PROJECT_ERR_ARGUMENT;

    if (find_record_index(store, id, &index) !=
        ARCADE1_PROJECT_OK)
        return ARCADE1_PROJECT_ERR_NOT_FOUND;

    bank = bank_ptr(store, store->bank);
    rec = record_ptr_const(bank, index);

    rec_size = record_size(rec);
    offset = record_data_offset(rec);

    if (rec_size > capacity)
        return ARCADE1_PROJECT_ERR_TOO_LARGE;

    if ((uint64_t)offset + rec_size >
        ARCADE1_PROJECT_BANK_SIZE)
        return ARCADE1_PROJECT_ERR_CORRUPT;

    if (arcade1_crc32(bank + offset, rec_size) !=
        record_crc(rec))
        return ARCADE1_PROJECT_ERR_CORRUPT;

    memcpy(data, bank + offset, rec_size);
    *size = rec_size;

    return ARCADE1_PROJECT_OK;
}

int arcade1_project_store_update(arcade1_project_store_t *store,
                                 uint32_t id,
                                 const void *data,
                                 uint32_t size)
{
    arcade1_project_record_t records[ARCADE1_PROJECT_MAX_RECORDS];
    const uint8_t *old_bank;
    uint32_t index;
    uint32_t count;
    uint32_t i;

    if (!store || !data)
        return ARCADE1_PROJECT_ERR_ARGUMENT;

    if (find_record_index(store, id, &index) !=
        ARCADE1_PROJECT_OK)
        return ARCADE1_PROJECT_ERR_NOT_FOUND;

    if (size > ARCADE1_PROJECT_BANK_SIZE)
        return ARCADE1_PROJECT_ERR_TOO_LARGE;

    memset(records, 0, sizeof(records));

    old_bank = bank_ptr(store, store->bank);
    count = store->record_count;

    for (i = 0; i < count; ++i) {
        const uint8_t *src = record_ptr_const(old_bank, i);

        records[i].id = record_id(src);
        records[i].type = record_type(src);
        records[i].version = record_version(src);
        records[i].size = record_size(src);
        records[i].crc32 = record_crc(src);

        memcpy(records[i].name,
               src + 0x10,
               ARCADE1_PROJECT_NAME_MAX);
    }

    /*
     * Rebuild manually because the generic public record has no data
     * pointer. The updated record is written from `data`; all others are
     * copied from the old bank.
     */
    {
        uint8_t *new_bank;
        unsigned new_bank_index;
        uint32_t used;
        uint32_t sequence;

        new_bank_index = store->bank ^ 1u;
        new_bank = bank_ptr(store, new_bank_index);

        sequence = store->sequence + 1u;
        if (sequence == 0)
            sequence = 1;

        memset(new_bank, 0, ARCADE1_PROJECT_BANK_SIZE);

        used = STORE_HEADER_SIZE +
               count * STORE_RECORD_SIZE;

        for (i = 0; i < count; ++i) {
            const uint8_t *src = record_ptr_const(old_bank, i);
            uint8_t *dst = record_ptr(new_bank, i);
            uint32_t src_size;

            memcpy(dst, src, STORE_RECORD_SIZE);

            src_size = (i == index) ? size : record_size(src);

            if ((uint64_t)used + src_size >
                ARCADE1_PROJECT_BANK_SIZE)
                return ARCADE1_PROJECT_ERR_FULL;

            wr32(dst + 0x08, src_size);
            wr32(dst + 0x30, used);

            if (i == index) {
                wr32(dst + 0x0c,
                     arcade1_crc32(data, size));

                if (size > 0) {
                    memcpy(new_bank + used, data, size);
                    used += size;
                }
            } else {
                uint32_t old_offset = record_data_offset(src);

                if (src_size > 0) {
                    memcpy(new_bank + used,
                           old_bank + old_offset,
                           src_size);
                    used += src_size;
                }
            }
        }

        write_header(new_bank,
                     sequence,
                     count,
                     store->next_id,
                     used);

        store->bank = new_bank_index;
        store->sequence = sequence;
    }

    return ARCADE1_PROJECT_OK;
}

int arcade1_project_store_delete(arcade1_project_store_t *store,
                                 uint32_t id)
{
    arcade1_project_record_t records[ARCADE1_PROJECT_MAX_RECORDS];
    const uint8_t *old_bank;
    uint32_t count;
    uint32_t index;
    uint32_t out = 0;
    uint32_t i;

    if (!store)
        return ARCADE1_PROJECT_ERR_ARGUMENT;

    if (find_record_index(store, id, &index) !=
        ARCADE1_PROJECT_OK)
        return ARCADE1_PROJECT_ERR_NOT_FOUND;

    memset(records, 0, sizeof(records));

    old_bank = bank_ptr(store, store->bank);
    count = store->record_count;

    for (i = 0; i < count; ++i) {
        const uint8_t *src;

        if (i == index)
            continue;

        src = record_ptr_const(old_bank, i);

        records[out].id = record_id(src);
        records[out].type = record_type(src);
        records[out].version = record_version(src);
        records[out].size = record_size(src);
        records[out].crc32 = record_crc(src);

        memcpy(records[out].name,
               src + 0x10,
               ARCADE1_PROJECT_NAME_MAX);

        ++out;
    }

    /*
     * Rebuild manually.
     */
    {
        uint8_t *new_bank;
        unsigned new_bank_index;
        uint32_t used;
        uint32_t sequence;

        new_bank_index = store->bank ^ 1u;
        new_bank = bank_ptr(store, new_bank_index);

        sequence = store->sequence + 1u;
        if (sequence == 0)
            sequence = 1;

        memset(new_bank, 0, ARCADE1_PROJECT_BANK_SIZE);

        used = STORE_HEADER_SIZE +
               out * STORE_RECORD_SIZE;

        for (i = 0; i < count; ++i) {
            const uint8_t *src;

            if (i == index)
                continue;

            src = record_ptr_const(old_bank, i);

            {
                uint8_t *dst = record_ptr(new_bank, i < index ? i : i - 1);
                uint32_t size = record_size(src);
                uint32_t offset = record_data_offset(src);

                memcpy(dst, src, STORE_RECORD_SIZE);

                if ((uint64_t)used + size >
                    ARCADE1_PROJECT_BANK_SIZE)
                    return ARCADE1_PROJECT_ERR_FULL;

                wr32(dst + 0x30, used);

                if (size > 0) {
                    memcpy(new_bank + used,
                           old_bank + offset,
                           size);
                    used += size;
                }
            }
        }

        write_header(new_bank,
                     sequence,
                     out,
                     store->next_id,
                     used);

        store->bank = new_bank_index;
        store->sequence = sequence;
        store->record_count = out;
    }

    return ARCADE1_PROJECT_OK;
}

int arcade1_project_store_rename(arcade1_project_store_t *store,
                                 uint32_t id,
                                 const char *name)
{
    uint8_t *bank;
    uint32_t index;
    uint8_t *rec;
    uint32_t used;
    uint32_t sequence;

    if (!store || !name)
        return ARCADE1_PROJECT_ERR_ARGUMENT;

    if (!name_valid(name))
        return ARCADE1_PROJECT_ERR_ARGUMENT;

    if (find_name(store, name, id))
        return ARCADE1_PROJECT_ERR_EXISTS;

    if (find_record_index(store, id, &index) !=
        ARCADE1_PROJECT_OK)
        return ARCADE1_PROJECT_ERR_NOT_FOUND;

    /*
     * Rename is the one operation we can safely perform without moving
     * payload data. Still use the inactive bank so the active bank remains
     * valid if power is lost.
     */
    {
        uint8_t *new_bank;
        unsigned new_bank_index;

        bank = bank_ptr(store, store->bank);
        new_bank_index = store->bank ^ 1u;
        new_bank = bank_ptr(store, new_bank_index);

        used = rd32(bank + 0x14);
        sequence = store->sequence + 1u;

        memcpy(new_bank, bank, used);

        rec = record_ptr(new_bank, index);

        memset(rec + 0x10, 0, ARCADE1_PROJECT_NAME_MAX);
        memcpy(rec + 0x10, name, strlen(name));

        write_header(new_bank,
                     sequence,
                     store->record_count,
                     store->next_id,
                     used);

        store->bank = new_bank_index;
        store->sequence = sequence;
    }

    return ARCADE1_PROJECT_OK;
}

int arcade1_project_store_list(arcade1_project_store_t *store,
                               arcade1_project_record_t *records,
                               uint32_t capacity)
{
    const uint8_t *bank;
    uint32_t count;
    uint32_t i;

    if (!store || !records)
        return ARCADE1_PROJECT_ERR_ARGUMENT;

    count = store->record_count;

    if (capacity < count)
        return ARCADE1_PROJECT_ERR_TOO_LARGE;

    bank = bank_ptr(store, store->bank);

    for (i = 0; i < count; ++i) {
        const uint8_t *src = record_ptr_const(bank, i);

        records[i].id = record_id(src);
        records[i].type = record_type(src);
        records[i].version = record_version(src);
        records[i].size = record_size(src);
        records[i].crc32 = record_crc(src);

        memcpy(records[i].name,
               src + 0x10,
               ARCADE1_PROJECT_NAME_MAX);
    }

    return (int)count;
}

int arcade1_project_store_find(arcade1_project_store_t *store,
                               const char *name,
                               uint32_t *id)
{
    const uint8_t *bank;
    uint32_t count;
    uint32_t i;

    if (!store || !name || !id)
        return ARCADE1_PROJECT_ERR_ARGUMENT;

    bank = bank_ptr(store, store->bank);
    count = store->record_count;

    for (i = 0; i < count; ++i) {
        const uint8_t *rec = record_ptr_const(bank, i);

        if (strncmp((const char *)(rec + 0x10),
                    name,
                    ARCADE1_PROJECT_NAME_MAX) == 0) {
            *id = record_id(rec);
            return ARCADE1_PROJECT_OK;
        }
    }

    return ARCADE1_PROJECT_ERR_NOT_FOUND;
}