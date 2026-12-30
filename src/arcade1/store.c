#include "store.h"

#include <string.h>

#define HDR   ARCADE1_STORE_HEADER_SIZE
#define ENT   ARCADE1_STORE_ENTRY_SIZE
#define SLOT  ARCADE1_STORE_SLOT_SIZE
static const uint8_t MAGIC[4] = { 'A', '1', 'P', 'S' };

static uint32_t rd32(const uint8_t *p)
{
    return (uint32_t)p[0] | (uint32_t)p[1] << 8 |
           (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;
}
static uint16_t rd16(const uint8_t *p) { return (uint16_t)(p[0] | p[1] << 8); }
static void wr16(uint8_t *p, uint16_t v)
{
    p[0] = (uint8_t)v; p[1] = (uint8_t)(v >> 8);
}
static void wr32(uint8_t *p, uint32_t v)
{
    wr16(p, (uint16_t)v); wr16(p + 2, (uint16_t)(v >> 16));
}
static uint32_t crc32_of(const uint8_t *p, size_t n)
{
    uint32_t c = 0xFFFFFFFFu;
    while (n--) {
        c ^= *p++;
        for (int i = 0; i < 8; i++)
            c = (c >> 1) ^ (0xEDB88320u & (0u - (c & 1u)));
    }
    return ~c;
}
static uint32_t align4(uint32_t n) { return (n + 3u) & ~3u; }

/* Never committed: the magic is zero/erased (also a half-done erase), or the
 * commit write stopped part way, leaving a prefix of it before erased bytes.
 * Anything else, such as a flipped bit, counts as damaged committed data. */
static int blank_magic(const uint8_t *p)
{
    int i = 0;
    while (i < 4 && (p[i] == 0x00 || p[i] == 0xFF))
        i++;
    if (i == 4)
        return 1;
    for (i = 0; i < 4 && p[i] == MAGIC[i]; i++)
        ;
    if (i == 4)
        return 0;
    while (i < 4 && p[i] == 0xFF)
        i++;
    return i == 4;
}

static void clear_records(arcade1_store_t *s)
{
    s->count = s->arena_used = 0;
    s->next_id = 1;
}

/* Validate one slot image of `len` bytes; load it into `s` if s != NULL. */
static arcade1_store_err_t decode(const uint8_t *p, size_t len,
                                  arcade1_store_t *s, uint32_t *sequence)
{
    if (len < HDR || memcmp(p, MAGIC, 4) != 0 || rd32(p + 36) != crc32_of(p, 36))
        return ARCADE1_STORE_CORRUPT;
    if (rd16(p + 4) != ARCADE1_STORE_VERSION)
        return ARCADE1_STORE_UNSUPPORTED;

    const uint32_t count = rd32(p + 16), next_id = rd32(p + 20);
    const uint32_t data_size = rd32(p + 24);
    if (rd16(p + 6) != HDR || rd32(p + 12) != SLOT || rd32(p + 32) != 0 ||
        count > ARCADE1_STORE_MAX_RECORDS || next_id == 0 ||
        data_size > SLOT || data_size > len || data_size < HDR + count * ENT ||
        rd32(p + 28) != crc32_of(p + HDR, data_size - HDR))
        return ARCADE1_STORE_CORRUPT;

    uint32_t off = HDR + count * ENT, prev_id = 0;
    for (uint32_t i = 0; i < count; i++) {
        const uint8_t *e = p + HDR + i * ENT;
        const uint32_t id = rd32(e), size = rd32(e + 12);
        const char *name = (const char *)(e + 24);
        if (id <= prev_id || id >= next_id || rd32(e + 8) != off ||
            size > ARCADE1_STORE_MAX_RECORD || align4(size) > data_size - off ||
            rd32(e + 16) != crc32_of(p + off, size) || rd32(e + 20) != 0 ||
            !name[0] || !memchr(name, 0, ARCADE1_STORE_NAME_SIZE))
            return ARCADE1_STORE_CORRUPT;
        for (uint32_t j = 0; j < i; j++)          /* names are unique */
            if (strncmp((const char *)(p + HDR + j * ENT + 24), name,
                        ARCADE1_STORE_NAME_SIZE) == 0)
                return ARCADE1_STORE_CORRUPT;
        prev_id = id;
        off += align4(size);
    }
    if (off != data_size)
        return ARCADE1_STORE_CORRUPT;

    if (sequence)
        *sequence = rd32(p + 8);
    if (s) {
        s->count = count;
        s->next_id = next_id;
        s->arena_used = data_size - HDR - count * ENT;
        memcpy(s->arena, p + HDR + count * ENT, s->arena_used);
        for (uint32_t i = 0; i < count; i++) {
            const uint8_t *e = p + HDR + i * ENT;
            arcade1_store_record_t *r = &s->rec[i];
            r->id = rd32(e);
            r->type = rd16(e + 4);
            r->version = rd16(e + 6);
            r->size = rd32(e + 12);
            memset(r->name, 0, sizeof r->name);
            strncpy(r->name, (const char *)(e + 24), sizeof r->name - 1);
        }
    }
    return ARCADE1_STORE_OK;
}

static void open_store(arcade1_store_t *s)
{
    int best = -1, committed = 0, newer = 0;
    uint32_t best_seq = 0;

    s->opened = 1;
    s->dirty = s->recovered = 0;
    s->active = -1;
    s->sequence = 0;
    clear_records(s);

    for (int i = 0; i < 2; i++) {
        uint32_t seq = 0;
        if (s->dev.read(s->dev.ctx, (uint32_t)i * SLOT, s->scratch, SLOT)) {
            committed++;            /* unreadable is not the same as empty */
            continue;
        }
        if (blank_magic(s->scratch))
            continue;
        committed++;
        const arcade1_store_err_t e = decode(s->scratch, SLOT, NULL, &seq);
        if (e == ARCADE1_STORE_UNSUPPORTED)
            newer = 1;
        else if (e == ARCADE1_STORE_OK && (best < 0 || seq > best_seq)) {
            best = i;
            best_seq = seq;
        }
    }

    if (newer) {
        s->state = ARCADE1_STORE_NEWER;
    } else if (best >= 0 &&
               !s->dev.read(s->dev.ctx, (uint32_t)best * SLOT, s->scratch,
                            SLOT) &&
               decode(s->scratch, SLOT, s, &s->sequence) == ARCADE1_STORE_OK) {
        s->state = ARCADE1_STORE_VALID;
        s->active = best;
        /* a committed slot that does not validate means real damage */
        if (committed == 2) {
            uint8_t *other = s->scratch;
            if (s->dev.read(s->dev.ctx, (uint32_t)(1 - best) * SLOT, other,
                            SLOT) ||
                decode(other, SLOT, NULL, NULL) != ARCADE1_STORE_OK)
                s->recovered = 1;
        }
    } else if (committed) {
        s->state = ARCADE1_STORE_BAD;
    } else {
        s->state = ARCADE1_STORE_EMPTY;
        if (s->seed_size) {
            const arcade1_store_err_t e =
                decode(s->seed, s->seed_size, s, NULL);
            s->state = e == ARCADE1_STORE_OK ? ARCADE1_STORE_VALID
                     : e == ARCADE1_STORE_UNSUPPORTED ? ARCADE1_STORE_NEWER
                     : ARCADE1_STORE_BAD;
        }
    }
}

void arcade1_store_attach(arcade1_store_t *s, arcade1_store_dev_t dev,
                          const void *seed, size_t seed_size)
{
    memset(s, 0, sizeof *s);
    s->dev = dev;
    if (seed && seed_size) {
        /* an oversized seed is kept as 1 bad byte, so it reads as corrupt */
        s->seed_size = seed_size <= SLOT ? (uint32_t)seed_size : 1u;
        memcpy(s->seed, seed, s->seed_size);
    }
}

arcade1_store_state_t arcade1_store_state(arcade1_store_t *s)
{
    if (!s)
        return ARCADE1_STORE_NONE;
    if (!s->opened)
        open_store(s);
    return s->state;
}

void arcade1_store_reload(arcade1_store_t *s) { if (s) s->opened = 0; }

static arcade1_store_err_t usable(arcade1_store_t *s)
{
    switch (arcade1_store_state(s)) {
    case ARCADE1_STORE_NONE:  return ARCADE1_STORE_UNAVAILABLE;
    case ARCADE1_STORE_BAD:   return ARCADE1_STORE_CORRUPT;
    case ARCADE1_STORE_NEWER: return ARCADE1_STORE_UNSUPPORTED;
    default:                  return ARCADE1_STORE_OK;
    }
}

uint32_t arcade1_store_count(arcade1_store_t *s)
{
    return usable(s) == ARCADE1_STORE_OK ? s->count : 0;
}

const arcade1_store_record_t *arcade1_store_at(arcade1_store_t *s, uint32_t i)
{
    return i < arcade1_store_count(s) ? &s->rec[i] : NULL;
}

/* index of id (or -1) and its payload offset in the arena */
static int locate(const arcade1_store_t *s, uint32_t id, uint32_t *off)
{
    uint32_t o = 0;
    for (uint32_t i = 0; i < s->count; i++) {
        if (s->rec[i].id == id) {
            *off = o;
            return (int)i;
        }
        o += align4(s->rec[i].size);
    }
    return -1;
}

const arcade1_store_record_t *arcade1_store_find(arcade1_store_t *s, uint32_t id,
                                                 const uint8_t **data)
{
    uint32_t off;
    if (usable(s) != ARCADE1_STORE_OK)
        return NULL;
    const int i = locate(s, id, &off);
    if (i < 0)
        return NULL;
    if (data)
        *data = s->arena + off;
    return &s->rec[i];
}

static int name_ok(const char *n)
{
    return n && n[0] && memchr(n, 0, ARCADE1_STORE_NAME_SIZE);
}

uint32_t arcade1_store_find_name(arcade1_store_t *s, const char *name)
{
    for (uint32_t i = 0; i < arcade1_store_count(s); i++)
        if (strncmp(s->rec[i].name, name, ARCADE1_STORE_NAME_SIZE) == 0)
            return s->rec[i].id;
    return 0;
}

static void set_name(arcade1_store_record_t *r, const char *name)
{
    char tmp[ARCADE1_STORE_NAME_SIZE] = { 0 };
    memcpy(tmp, name, strlen(name));     /* name may alias r->name */
    memcpy(r->name, tmp, sizeof tmp);
}

static uint32_t used_bytes(const arcade1_store_t *s)
{
    return HDR + s->count * ENT + s->arena_used;
}

/* Replace record i's payload (old length from rec[i].size). */
static void splice(arcade1_store_t *s, int i, uint32_t off,
                   const void *data, uint32_t size)
{
    const uint32_t old = align4(s->rec[i].size), now = align4(size);
    memmove(s->arena + off + now, s->arena + off + old,
            s->arena_used - off - old);
    memset(s->arena + off, 0, now);
    if (size)
        memcpy(s->arena + off, data, size);
    s->arena_used = s->arena_used - old + now;
    s->rec[i].size = size;
}

arcade1_store_err_t arcade1_store_create(arcade1_store_t *s, const char *name,
        uint16_t type, uint16_t version, const void *data, uint32_t size,
        uint32_t *id)
{
    const arcade1_store_err_t e = usable(s);
    if (e) return e;
    if (!name_ok(name)) return ARCADE1_STORE_BAD_NAME;
    if (arcade1_store_find_name(s, name)) return ARCADE1_STORE_EXISTS;
    if (size > ARCADE1_STORE_MAX_RECORD) return ARCADE1_STORE_TOO_LARGE;
    if (s->count >= ARCADE1_STORE_MAX_RECORDS || s->next_id == UINT32_MAX)
        return ARCADE1_STORE_TOO_MANY;
    if (ENT + align4(size) > SLOT - used_bytes(s))
        return ARCADE1_STORE_NO_SPACE;

    arcade1_store_record_t *r = &s->rec[s->count];
    memset(r, 0, sizeof *r);
    r->id = s->next_id++;
    r->type = type;
    r->version = version;
    set_name(r, name);
    splice(s, (int)s->count++, s->arena_used, data, size);
    s->state = ARCADE1_STORE_VALID;
    s->dirty = 1;
    if (id) *id = r->id;
    return ARCADE1_STORE_OK;
}

arcade1_store_err_t arcade1_store_write(arcade1_store_t *s, uint32_t id,
        const char *name, uint16_t type, uint16_t version,
        const void *data, uint32_t size)
{
    uint32_t off;
    const arcade1_store_err_t e = usable(s);
    if (e) return e;
    const int i = locate(s, id, &off);
    if (i < 0) return ARCADE1_STORE_NOT_FOUND;
    if (name && !name_ok(name)) return ARCADE1_STORE_BAD_NAME;
    if (name && arcade1_store_find_name(s, name) &&
        arcade1_store_find_name(s, name) != id)
        return ARCADE1_STORE_EXISTS;
    if (size > ARCADE1_STORE_MAX_RECORD) return ARCADE1_STORE_TOO_LARGE;
    if (align4(size) > SLOT - used_bytes(s) + align4(s->rec[i].size))
        return ARCADE1_STORE_NO_SPACE;

    splice(s, i, off, data, size);
    s->rec[i].type = type;
    s->rec[i].version = version;
    if (name) set_name(&s->rec[i], name);
    s->dirty = 1;
    return ARCADE1_STORE_OK;
}

arcade1_store_err_t arcade1_store_rename(arcade1_store_t *s, uint32_t id,
                                         const char *name)
{
    uint32_t off;
    const arcade1_store_err_t e = usable(s);
    if (e) return e;
    const int i = locate(s, id, &off);
    if (i < 0) return ARCADE1_STORE_NOT_FOUND;
    if (!name_ok(name)) return ARCADE1_STORE_BAD_NAME;
    const uint32_t other = arcade1_store_find_name(s, name);
    if (other && other != id) return ARCADE1_STORE_EXISTS;
    set_name(&s->rec[i], name);
    s->dirty = 1;
    return ARCADE1_STORE_OK;
}

arcade1_store_err_t arcade1_store_delete(arcade1_store_t *s, uint32_t id)
{
    uint32_t off;
    const arcade1_store_err_t e = usable(s);
    if (e) return e;
    const int i = locate(s, id, &off);
    if (i < 0) return ARCADE1_STORE_NOT_FOUND;
    splice(s, i, off, NULL, 0);
    memmove(&s->rec[i], &s->rec[i + 1],
            (s->count - (uint32_t)i - 1) * sizeof s->rec[0]);
    s->count--;
    s->dirty = 1;           /* next_id is untouched: ids are never reused */
    return ARCADE1_STORE_OK;
}

static uint32_t encode(const arcade1_store_t *s, uint8_t *p, uint32_t sequence)
{
    const uint32_t size = used_bytes(s);
    uint32_t off = HDR + s->count * ENT;

    memset(p, 0, size);
    memcpy(p + off, s->arena, s->arena_used);
    for (uint32_t i = 0; i < s->count; i++) {
        const arcade1_store_record_t *r = &s->rec[i];
        uint8_t *e = p + HDR + i * ENT;
        wr32(e, r->id);
        wr16(e + 4, r->type);
        wr16(e + 6, r->version);
        wr32(e + 8, off);
        wr32(e + 12, r->size);
        wr32(e + 16, crc32_of(p + off, r->size));
        memcpy(e + 24, r->name, ARCADE1_STORE_NAME_SIZE);
        off += align4(r->size);
    }
    memcpy(p, MAGIC, 4);
    wr16(p + 4, ARCADE1_STORE_VERSION);
    wr16(p + 6, HDR);
    wr32(p + 8, sequence);
    wr32(p + 12, SLOT);
    wr32(p + 16, s->count);
    wr32(p + 20, s->next_id);
    wr32(p + 24, size);
    wr32(p + 28, crc32_of(p + HDR, size - HDR));
    wr32(p + 36, crc32_of(p, 36));
    return size;
}

uint32_t arcade1_store_export(arcade1_store_t *s, uint8_t out[SLOT])
{
    return usable(s) == ARCADE1_STORE_OK ? encode(s, out, 1) : 0;
}

/* Write the inactive slot; the magic goes last and is the commit point. */
arcade1_store_err_t arcade1_store_commit(arcade1_store_t *s)
{
    const arcade1_store_err_t e = usable(s);
    if (e) return e;
    if (!s->dirty) return ARCADE1_STORE_OK;

    const int target = s->active == 0 ? 1 : 0;
    const uint32_t base = (uint32_t)target * SLOT;
    const uint32_t size = encode(s, s->scratch, s->sequence + 1);
    const arcade1_store_dev_t *d = &s->dev;

    if (d->erase(d->ctx, base, SLOT) ||
        d->write(d->ctx, base + 4, s->scratch + 4, size - 4) ||
        d->sync(d->ctx) ||
        d->write(d->ctx, base, s->scratch, 4) ||
        d->sync(d->ctx))
        return ARCADE1_STORE_IO;

    s->active = target;
    s->sequence++;
    s->dirty = 0;
    return ARCADE1_STORE_OK;
}

static int mem_read(void *c, uint32_t off, void *buf, uint32_t len)
{
    memcpy(buf, (uint8_t *)c + off, len);
    return 0;
}
static int mem_erase(void *c, uint32_t off, uint32_t len)
{
    memset((uint8_t *)c + off, 0xFF, len);
    return 0;
}
static int mem_write(void *c, uint32_t off, const void *buf, uint32_t len)
{
    memcpy((uint8_t *)c + off, buf, len);
    return 0;
}
static int mem_sync(void *c) { (void)c; return 0; }

arcade1_store_dev_t arcade1_store_mem_dev(uint8_t *mem)
{
    return (arcade1_store_dev_t){ mem, mem_read, mem_erase, mem_write,
                                  mem_sync };
}
