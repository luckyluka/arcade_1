#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "store.h"
#include "project.h"

static arcade1_store_t s;
static uint8_t mem[ARCADE1_STORE_SIZE], keep[ARCADE1_STORE_SIZE];

static void reopen(void)
{
    arcade1_store_attach(&s, arcade1_store_mem_dev(mem), NULL, 0);
}

/* Device that loses power after `budget` bytes of erase/write. */
static long budget;
static int cut_read(void *c, uint32_t o, void *b, uint32_t n)
{
    (void)c; memcpy(b, mem + o, n); return 0;
}
static int cut_apply(uint32_t o, const uint8_t *b, uint32_t n)
{
    for (uint32_t i = 0; i < n; i++) {
        if (budget-- <= 0) return 1;
        mem[o + i] = b ? b[i] : 0xFF;
    }
    return 0;
}
static int cut_erase(void *c, uint32_t o, uint32_t n)
{
    (void)c; return cut_apply(o, NULL, n);
}
static int cut_write(void *c, uint32_t o, const void *b, uint32_t n)
{
    (void)c; return cut_apply(o, b, n);
}
static int cut_sync(void *c) { (void)c; return budget < 0; }
static const arcade1_store_dev_t cut = { 0, cut_read, cut_erase, cut_write,
                                         cut_sync };

static uint32_t crc(const uint8_t *p, size_t n)
{
    uint32_t c = ~0u;
    while (n--) {
        c ^= *p++;
        for (int i = 0; i < 8; i++) c = c >> 1 ^ (0xEDB88320u & (0u - (c & 1u)));
    }
    return ~c;
}

static void basics(void)
{
    uint32_t a, b, c, d;
    const uint8_t *p;
    static uint8_t blob[420], big[ARCADE1_STORE_MAX_RECORD + 1];
    for (int i = 0; i < 420; i++) blob[i] = (uint8_t)(i * 7);
    memset(mem, 0, sizeof mem);

    reopen();
    assert(arcade1_store_state(&s) == ARCADE1_STORE_EMPTY);
    assert(arcade1_store_count(&s) == 0);
    assert(!arcade1_store_create(&s, "Castle", 1, 1, blob, 420, &a) && a == 1);
    assert(!arcade1_store_create(&s, "Dungeon", 1, 1, blob, 3, &b) && b == 2);
    assert(!arcade1_store_create(&s, "Test", 1, 1, NULL, 0, &c) && c == 3);
    assert(!arcade1_store_commit(&s));

    reopen();
    assert(arcade1_store_state(&s) == ARCADE1_STORE_VALID);
    assert(!strcmp(arcade1_store_find(&s, a, &p)->name, "Castle"));
    assert(!memcmp(p, blob, 420));
    assert(arcade1_store_create(&s, "Castle", 1, 1, blob, 1, &d) ==
           ARCADE1_STORE_EXISTS);
    assert(arcade1_store_rename(&s, a, "Test") == ARCADE1_STORE_EXISTS);
    assert(arcade1_store_write(&s, a, "Test", 1, 1, blob, 1) ==
           ARCADE1_STORE_EXISTS);
    assert(!arcade1_store_rename(&s, a, "Castle"));
    assert(arcade1_store_find_name(&s, "Castle") == a);
    assert(!arcade1_store_find_name(&s, "castle"));
    assert(!arcade1_store_rename(&s, a, "Keep"));
    assert(!arcade1_store_delete(&s, b));
    assert(!arcade1_store_delete(&s, c));
    assert(!arcade1_store_commit(&s));

    reopen();                               /* next_id survives a restart */
    assert(!arcade1_store_find(&s, b, NULL));
    assert(!strcmp(arcade1_store_find(&s, a, NULL)->name, "Keep"));
    assert(!arcade1_store_create(&s, "New", 1, 1, blob, 10, &d) && d == 4);
    /* grow and shrink a record that has a neighbour */
    assert(!arcade1_store_write(&s, a, NULL, 1, 2, big, 5000));
    arcade1_store_find(&s, d, &p);
    assert(!memcmp(p, blob, 10));
    assert(!arcade1_store_write(&s, a, NULL, 1, 2, blob, 1));
    arcade1_store_find(&s, d, &p);
    assert(!memcmp(p, blob, 10));

    assert(arcade1_store_write(&s, a, NULL, 1, 1, big, sizeof big) ==
           ARCADE1_STORE_TOO_LARGE);
    assert(arcade1_store_create(&s, "", 1, 1, blob, 1, &d) ==
           ARCADE1_STORE_BAD_NAME);
    assert(arcade1_store_rename(&s, a, "0123456789012345678901234567890X") ==
           ARCADE1_STORE_BAD_NAME);
    assert(!arcade1_store_create(&s, "big", 1, 1, big,
                                 ARCADE1_STORE_MAX_RECORD, &d));
    assert(arcade1_store_create(&s, "big2", 1, 1, big,
                                ARCADE1_STORE_MAX_RECORD, &d) ==
           ARCADE1_STORE_NO_SPACE);
    while (arcade1_store_count(&s) < ARCADE1_STORE_MAX_RECORDS) {
        char nm[16];
        snprintf(nm, sizeof nm, "x%u", (unsigned)arcade1_store_count(&s));
        assert(!arcade1_store_create(&s, nm, 0, 0, NULL, 0, &d));
    }
    assert(arcade1_store_create(&s, "x", 0, 0, NULL, 0, &d) ==
           ARCADE1_STORE_TOO_MANY);
}

/* two commits: slot 0 = one record (older), slot 1 = two records */
static void two_commits(void)
{
    uint32_t id;
    memset(mem, 0, sizeof mem);
    reopen();
    assert(!arcade1_store_create(&s, "one", 1, 1, "aaaa", 4, &id));
    assert(!arcade1_store_commit(&s));
    assert(!arcade1_store_create(&s, "two", 1, 1, "bbbb", 4, &id));
    assert(!arcade1_store_commit(&s));
    memcpy(keep, mem, sizeof mem);
}

static void corruption(void)
{
    const uint32_t S = ARCADE1_STORE_SLOT_SIZE;
    /* header, metadata, payload, both CRCs */
    const uint32_t at[] = { 0, 9, 45, 70, 40 + 2 * 56, 28, 36 };
    two_commits();
    for (unsigned i = 0; i < sizeof at / sizeof at[0]; i++) {
        memcpy(mem, keep, sizeof mem);
        mem[S + at[i]] ^= 1;
        reopen();
        assert(arcade1_store_count(&s) == 1 && s.recovered);
        mem[at[i] < 40 + 56 ? at[i] : 40] ^= 1;
        reopen();
        assert(arcade1_store_state(&s) == ARCADE1_STORE_BAD);
        assert(arcade1_store_commit(&s) == ARCADE1_STORE_CORRUPT);
    }
    /* future version with a good header CRC: refuse, do not fall back */
    memcpy(mem, keep, sizeof mem);
    mem[S + 4] = 2;
    const uint32_t c = crc(mem + S, 36);
    for (int i = 0; i < 4; i++) mem[S + 36 + i] = (uint8_t)(c >> (8 * i));
    reopen();
    assert(arcade1_store_state(&s) == ARCADE1_STORE_NEWER);
    assert(arcade1_store_commit(&s) == ARCADE1_STORE_UNSUPPORTED);
    /* random damage must never crash or read out of bounds (ASan) */
    uint32_t r = 1;
    for (int n = 0; n < 3000; n++) {
        static uint8_t seed[300];
        memcpy(seed, keep + S, sizeof seed);
        for (int i = 0; i < 4; i++) {
            r = r * 1103515245u + 12345u;
            seed[(r >> 8) % sizeof seed] = (uint8_t)r;
        }
        uint32_t h = crc(seed, 36);
        for (int i = 0; i < 4; i++) seed[36 + i] = (uint8_t)(h >> (8 * i));
        memset(mem, 0, sizeof mem);
        arcade1_store_attach(&s, arcade1_store_mem_dev(mem), seed, sizeof seed);
        arcade1_store_state(&s);
    }
}

/* Cut power after every byte of a commit: old or new, never anything else. */
static void power_loss(int commits_before)
{
    uint32_t id, news = 0;
    memset(mem, 0, sizeof mem);
    reopen();
    for (int i = 0; i < commits_before; i++) {
        assert(!arcade1_store_create(&s, i ? "old2" : "old", 1, 1,
                                     "oooo", 4, &id));
        assert(!arcade1_store_commit(&s));
    }
    memcpy(keep, mem, sizeof mem);
    for (long n = 0; ; n++) {
        memcpy(mem, keep, sizeof mem);
        arcade1_store_attach(&s, cut, NULL, 0);
        budget = 1L << 30;
        assert(!arcade1_store_create(&s, "new", 1, 1, "nnnn", 4, &id));
        budget = n;
        const arcade1_store_err_t e = arcade1_store_commit(&s);
        reopen();
        const uint32_t got = arcade1_store_count(&s);
        assert(arcade1_store_state(&s) != ARCADE1_STORE_BAD);
        assert(got == (uint32_t)commits_before ||
               got == (uint32_t)commits_before + 1);
        if (e == ARCADE1_STORE_OK) { assert(got == id); news = 1; break; }
        assert(got == (uint32_t)commits_before);
    }
    assert(news);
}

/* Hostile guest registers must never reach host memory (ASan checks). */
static void abi(void)
{
    static arcade1_bus_t bus;
    arcade1_project_dev_t d = { .store = &s };
    const uint32_t bad[] = { 0, 1, 3, 420, 0x8000, 0x8001, 0x003FFFFF,
        0x2007FFFF, 0x20080000, 0x20000000, 0x5FFFFFFF, 0x67FFFFFF,
        0xFFFFFFFF, 0x40000000 };
    const unsigned n = sizeof bad / sizeof bad[0];
    uint32_t r = 7;

    memset(mem, 0, sizeof mem);
    reopen();
    for (int i = 0; i < 200000; i++) {
        for (uint32_t reg = 0x40C; reg <= 0x41C; reg += 4) {
            r = r * 1103515245u + 12345u;
            arcade1_project_mmio_write(&d, &bus, reg, bad[(r >> 16) % n]);
        }
        r = r * 1103515245u + 12345u;
        arcade1_project_mmio_write(&d, &bus, 0x404, (r >> 16) % 7);
        arcade1_project_end_frame(&d);
    }
    /* a mutation alone is enough to be saved at the frame boundary */
    memset(mem, 0, sizeof mem);
    reopen();
    memcpy(bus.ram, "main", 5);
    arcade1_project_mmio_write(&d, &bus, 0x418, ARCADE1_RAM_BASE);
    arcade1_project_mmio_write(&d, &bus, 0x410, ARCADE1_RAM_BASE);
    arcade1_project_mmio_write(&d, &bus, 0x414, 4);
    arcade1_project_mmio_write(&d, &bus, 0x404, ARCADE1_PROJECT_CREATE);
    assert(d.status == ARCADE1_STORE_OK);
    arcade1_project_mmio_write(&d, &bus, 0x404, ARCADE1_PROJECT_CREATE);
    assert(d.status == ARCADE1_STORE_EXISTS);
    arcade1_project_end_frame(&d);
    reopen();
    assert(arcade1_store_find_name(&s, "main") == 1);
    /* a frame without a mutation writes nothing */
    memcpy(keep, mem, sizeof mem);
    arcade1_project_mmio_write(&d, &bus, 0x404, ARCADE1_PROJECT_FIND);
    arcade1_project_end_frame(&d);
    assert(!memcmp(keep, mem, sizeof mem));

    d.store = NULL;
    arcade1_project_mmio_write(&d, &bus, 0x404, ARCADE1_PROJECT_FIND);
    assert(d.status == ARCADE1_STORE_UNAVAILABLE);
}

int main(void)
{
    abi();
    basics();
    corruption();
    power_loss(0);
    power_loss(1);
    power_loss(2);
    puts("test_store: OK");
    return 0;
}
