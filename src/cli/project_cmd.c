#include "project_cmd.h"
#include "store_file.h"
#include "sha256.h"

#include <stdlib.h>
#include <string.h>
#include <inttypes.h>

static void le32(uint8_t *p, uint32_t v)
{
    for (int i = 0; i < 4; i++)
        p[i] = (uint8_t)(v >> (8 * i));
}

void arcade1_cartridge_id(const void *rom, uint32_t rom_size,
                          const void *aset, uint32_t aset_size, char out[65])
{
    uint8_t m[8 + 4 + 32 + 4 + 32] = "A1CART1";
    le32(m + 8, rom_size);
    af_sha256(rom, rom_size, m + 12);
    le32(m + 44, aset_size);
    af_sha256(aset_size ? aset : "", aset_size, m + 48);
    af_sha256_hex(m, sizeof m, out);
}

void arcade1_project_id(arcade1_store_t *s, char out[65])
{
    static uint8_t img[ARCADE1_STORE_SLOT_SIZE + 4];
    const arcade1_store_state_t st = arcade1_store_state(s);
    /* the export is canonical and uses a fixed sequence number */
    const uint32_t n = arcade1_store_export(s, img + 4);
    le32(img, (uint32_t)st);
    af_sha256_hex(img, n + 4u, out);
}

int arcade1_replay_check(const char *script, const char *cart,
                         const char *project)
{
    FILE *f = fopen(script, "r");
    char line[512], hex[65];
    int found = 0;
    if (!f)
        return 0;                       /* the loader reports this */
    while (fgets(line, sizeof line, f)) {
        const char *want = NULL;
        if (sscanf(line, "# cartridge %64s", hex) == 1)
            want = cart;
        else if (sscanf(line, "# project %64s", hex) == 1)
            want = project;
        if (!want)
            continue;
        found = 1;
        if (strcmp(hex, want) != 0) {
            fclose(f);
            return -1;
        }
    }
    fclose(f);
    return found;
}

static uint8_t *slurp(const char *path, size_t *size)
{
    FILE *f = fopen(path, "rb");
    long n;
    uint8_t *p = NULL;
    if (f && !fseek(f, 0, SEEK_END) && (n = ftell(f)) > 0 &&
        !fseek(f, 0, SEEK_SET) && (p = malloc((size_t)n)) &&
        fread(p, 1, (size_t)n, f) == (size_t)n)
        *size = (size_t)n;
    else {
        free(p);
        p = NULL;
    }
    if (f)
        fclose(f);
    return p;
}

static uint32_t get32(const uint8_t *p)
{
    return (uint32_t)p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 |
           (uint32_t)p[3] << 24;
}

/* Rebuild a cartridge as a v2 image with `proj` as its PROJ section. All
 * other sections are copied byte for byte. */
static uint8_t *repack(const uint8_t *in, const uint8_t *proj,
                       uint32_t proj_size, size_t *out_size)
{
    const uint8_t *entry[8], *data[8];
    uint32_t n = 0;
    uint8_t v1[ARCADE1_IMAGE_SECTION_HEADER_SIZE] = "ROM ";

    if (in[4] == ARCADE1_IMAGE_VERSION) {
        le32(v1 + 8, get32(in + 8));
        le32(v1 + 12, get32(in + 8));
        le32(v1 + 16, get32(in + 12));
        entry[0] = v1;
        data[0] = in + ARCADE1_IMAGE_HEADER_SIZE;
        n = 1;
    } else {
        const uint32_t count = in[6] | (uint32_t)in[7] << 8;
        const uint8_t *d = in + 16 + count * 20;
        for (uint32_t i = 0; i < count; i++) {
            const uint8_t *e = in + 16 + i * 20;
            if (memcmp(e, "PROJ", 4) != 0) {
                entry[n] = e;
                data[n++] = d;
            }
            d += get32(e + 8);
        }
    }
    if (n >= 8)
        return NULL;

    size_t size = 16 + (n + 1) * 20 + proj_size;
    for (uint32_t i = 0; i < n; i++)
        size += get32(entry[i] + 8);
    uint8_t *out = calloc(1, size);
    if (!out)
        return NULL;
    memcpy(out, "ARC1", 4);
    out[4] = ARCADE1_IMAGE_V2_VERSION;
    out[6] = (uint8_t)(n + 1);
    uint8_t *d = out + 16 + (n + 1) * 20;
    for (uint32_t i = 0; i < n; i++) {
        memcpy(out + 16 + i * 20, entry[i], 20);
        memcpy(d, data[i], get32(entry[i] + 8));
        d += get32(entry[i] + 8);
    }
    uint8_t *e = out + 16 + n * 20;
    memcpy(e, "PROJ", 4);
    le32(e + 8, proj_size);
    le32(e + 12, proj_size);
    le32(e + 16, arcade1_crc32(proj, proj_size));
    memcpy(d, proj, proj_size);
    le32(out + 8, arcade1_crc32(out + 16, (n + 1) * 20));
    *out_size = size;
    return out;
}

static arcade1_store_t g_store;
static uint8_t g_mem[ARCADE1_STORE_SIZE];

int cmd_pack(int argc, char **argv)
{
    static uint8_t proj[ARCADE1_STORE_SLOT_SIZE];
    size_t in_size = 0, out_size = 0;
    arcade1_image_t img;

    if (argc != 4 || strcmp(argv[2], "-o") != 0) {
        fprintf(stderr,
                "usage: arcade1 pack <game.arc1> <game.sav> -o <out.arc1>\n");
        return 2;
    }
    uint8_t *in = slurp(argv[0], &in_size);
    if (!in || arcade1_image_parse(in, in_size, &img) != ARCADE1_IMAGE_OK) {
        fprintf(stderr, "arcade1 pack: '%s' is not a valid .arc1\n", argv[0]);
        free(in);
        return 1;
    }
    FILE *probe = fopen(argv[1], "rb");     /* a typo must not pack nothing */
    if (probe)
        fclose(probe);
    if (!probe || arcade1_store_file_load(argv[1], g_mem)) {
        fprintf(stderr, "arcade1 pack: '%s' is missing or not a %u-byte save\n",
                argv[1], ARCADE1_STORE_SIZE);
        goto fail;
    }
    arcade1_store_attach(&g_store, arcade1_store_mem_dev(g_mem),
                         img.proj, img.proj_size);
    const uint32_t n = arcade1_store_export(&g_store, proj);
    if (!n) {
        fprintf(stderr, "arcade1 pack: project data is corrupt or newer\n");
        goto fail;
    }
    if (g_store.recovered)
        fprintf(stderr, "arcade1 pack: warning: one slot is damaged; "
                        "packing the older valid one\n");
    uint8_t *out = repack(in, proj, n, &out_size);
    /* "x": never overwrite, so the source cartridge cannot be clobbered */
    FILE *f = out ? fopen(argv[3], "wbx") : NULL;
    const int ok = f && fwrite(out, 1, out_size, f) == out_size;
    if (f && fclose(f))
        goto fail_out;
    if (!ok)
        goto fail_out;
    printf("packed %" PRIu32 " records -> %s\n",
           arcade1_store_count(&g_store), argv[3]);
    free(out);
    arcade1_image_free(&img);
    free(in);
    return 0;
fail_out:
    fprintf(stderr, "arcade1 pack: cannot write '%s' (it must not exist)\n",
            argv[3]);
    free(out);
fail:
    arcade1_image_free(&img);
    free(in);
    return 1;
}

int cmd_project(int argc, char **argv)
{
    static const char *state[] = { "none", "empty", "valid", "corrupt",
                                   "newer" };
    char id[65];
    if (argc != 1) {
        fprintf(stderr, "usage: arcade1 project <game.sav>\n");
        return 2;
    }
    FILE *probe = fopen(argv[0], "rb");
    if (probe)
        fclose(probe);
    if (!probe || arcade1_store_file_load(argv[0], g_mem)) {
        fprintf(stderr, "arcade1 project: '%s' is missing or not a save\n",
                argv[0]);
        return 1;
    }
    arcade1_store_attach(&g_store, arcade1_store_mem_dev(g_mem), NULL, 0);
    const arcade1_store_state_t st = arcade1_store_state(&g_store);
    printf("state %s%s\n", state[st],
           g_store.recovered ? " (recovered: one slot damaged)" : "");
    for (uint32_t i = 0; i < arcade1_store_count(&g_store); i++) {
        const arcade1_store_record_t *r = arcade1_store_at(&g_store, i);
        printf("record id=%" PRIu32 " type=%u version=%u size=%" PRIu32
               " name=%s\n", r->id, r->type, r->version, r->size, r->name);
    }
    arcade1_project_id(&g_store, id);
    printf("project %s\n", id);
    return st == ARCADE1_STORE_BAD || st == ARCADE1_STORE_NEWER;
}
