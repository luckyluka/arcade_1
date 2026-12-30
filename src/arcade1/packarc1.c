/* ARCADE-1 host tool: pack flat ROM or ROM+ASET into an ARC1 image. */

#include "rom.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <zlib.h>

static void wr32(uint8_t *p, uint32_t v)
{
    p[0] = (uint8_t)(v & 0xffu);
    p[1] = (uint8_t)((v >> 8) & 0xffu);
    p[2] = (uint8_t)((v >> 16) & 0xffu);
    p[3] = (uint8_t)((v >> 24) & 0xffu);
}

int main(int argc, char **argv)
{
    int zlib_compress = 0;
    for (int i = 2; i < argc; ++i) {
        if (strcmp(argv[i], "--zlib") == 0)
            zlib_compress = 1;
    }

    if (argc == 3 && !zlib_compress) {
        FILE *in = fopen(argv[1], "rb");
        if (!in) {
            fprintf(stderr, "packarc1: cannot read %s\n", argv[1]);
            return 1;
        }
        static uint8_t buf[ARCADE1_IMAGE_HEADER_SIZE + ARCADE1_ROM_SIZE + 1];
        size_t n = fread(buf + ARCADE1_IMAGE_HEADER_SIZE, 1,
                         ARCADE1_ROM_SIZE + 1, in);
        fclose(in);
        if (n == 0 || n > ARCADE1_ROM_SIZE) {
            fprintf(stderr, "packarc1: ROM must be 1..%u bytes\n",
                    (unsigned)ARCADE1_ROM_SIZE);
            return 1;
        }
        uint32_t crc = arcade1_crc32(buf + ARCADE1_IMAGE_HEADER_SIZE, n);
        arcade1_image_header(buf, (uint32_t)n, crc);
        FILE *out = fopen(argv[2], "wb");
        if (!out) {
            fprintf(stderr, "packarc1: cannot write %s\n", argv[2]);
            return 1;
        }
        if (fwrite(buf, 1, ARCADE1_IMAGE_HEADER_SIZE + n, out) !=
            ARCADE1_IMAGE_HEADER_SIZE + n) {
            fclose(out);
            return 1;
        }
        fclose(out);
        printf("packarc1: %s <- %s (%zu bytes payload, crc32 0x%08X)\n",
               argv[2], argv[1], n, crc);
        return 0;
    }

    if (argc == 4 && argv[3] && strcmp(argv[3], "--zlib") == 0) {
        /* rom.bin output.arc1 --zlib: v2 with one ROM section. */
        const char *rom_path = argv[1];
        const char *out_path = argv[2];
        FILE *rom_file = fopen(rom_path, "rb");
        if (!rom_file) {
            fprintf(stderr, "packarc1: cannot read %s\n", rom_path);
            return 1;
        }
        uint8_t *rom = (uint8_t *)malloc(ARCADE1_ROM_SIZE + 1);
        if (!rom) {
            fclose(rom_file);
            fprintf(stderr, "packarc1: out of memory\n");
            return 1;
        }
        size_t rom_size = fread(rom, 1, ARCADE1_ROM_SIZE + 1, rom_file);
        fclose(rom_file);
        if (rom_size == 0 || rom_size > ARCADE1_ROM_SIZE) {
            fprintf(stderr, "packarc1: ROM must be 1..%u bytes\n",
                    (unsigned)ARCADE1_ROM_SIZE);
            free(rom);
            return 1;
        }
        uLongf zsize = compressBound((uLong)rom_size);
        uint8_t *rom_stored = (uint8_t *)malloc((size_t)zsize);
        if (!rom_stored ||
            compress(rom_stored, &zsize, rom, (uLong)rom_size) != Z_OK) {
            free(rom_stored); free(rom);
            fprintf(stderr, "packarc1: zlib compression failed\n");
            return 1;
        }
        const size_t table_size =
            ARCADE1_IMAGE_V2_HEADER_SIZE + ARCADE1_IMAGE_SECTION_HEADER_SIZE;
        const size_t out_size = table_size + zsize;
        uint8_t *out_buf = (uint8_t *)calloc(out_size, 1);
        if (!out_buf) {
            free(rom_stored); free(rom);
            fprintf(stderr, "packarc1: out of memory\n");
            return 1;
        }
        memcpy(out_buf, "ARC1", 4);
        out_buf[4] = ARCADE1_IMAGE_V2_VERSION;
        out_buf[5] = 0;
        wr32(out_buf + 6, 1u);
        wr32(out_buf + 12, 0);
        uint8_t *entry = out_buf + ARCADE1_IMAGE_V2_HEADER_SIZE;
        memcpy(entry, "ROM ", 4);
        wr32(entry + 4, 1u);
        wr32(entry + 8, (uint32_t)zsize);
        wr32(entry + 12, (uint32_t)rom_size);
        wr32(entry + 16, arcade1_crc32(rom, rom_size));
        memcpy(out_buf + table_size, rom_stored, zsize);
        wr32(out_buf + 8, arcade1_crc32(entry, ARCADE1_IMAGE_SECTION_HEADER_SIZE));
        FILE *out = fopen(out_path, "wb");
        if (!out) {
            fprintf(stderr, "packarc1: cannot write %s\n", out_path);
            free(out_buf); free(rom_stored); free(rom);
            return 1;
        }
        if (fwrite(out_buf, 1, out_size, out) != out_size) {
            fclose(out);
            free(out_buf); free(rom_stored); free(rom);
            return 1;
        }
        fclose(out);
        printf("packarc1: %s <- ROM %zu bytes (v2, zlib=1)\n",
               out_path, rom_size);
        free(out_buf); free(rom_stored); free(rom);
        return 0;
    }

    if (argc < 4) {
        fprintf(stderr,
                "usage: packarc1 rom.bin output.arc1 [aset.bin] [--zlib]\n");
        return 1;
    }

    const char *rom_path = argv[1];
    const char *aset_path = argv[2];
    const char *out_path = argv[3];
    FILE *rom_file = fopen(rom_path, "rb");
    FILE *aset_file = fopen(aset_path, "rb");
    if (!rom_file) {
        fprintf(stderr, "packarc1: cannot read %s\n", rom_path);
        if (aset_file) fclose(aset_file);
        return 1;
    }
    if (!aset_file) {
        fprintf(stderr, "packarc1: cannot read %s\n", aset_path);
        fclose(rom_file);
        return 1;
    }

    uint8_t *rom = (uint8_t *)malloc(ARCADE1_ROM_SIZE + 1);
    uint8_t *aset = (uint8_t *)malloc(ARCADE1_ASSET_SIZE + 1);
    if (!rom || !aset) {
        free(rom); free(aset);
        fclose(rom_file); fclose(aset_file);
        fprintf(stderr, "packarc1: out of memory\n");
        return 1;
    }
    size_t rom_size = fread(rom, 1, ARCADE1_ROM_SIZE + 1, rom_file);
    size_t aset_size = fread(aset, 1, ARCADE1_ASSET_SIZE + 1, aset_file);
    fclose(rom_file);
    fclose(aset_file);
    if (rom_size == 0 || rom_size > ARCADE1_ROM_SIZE) {
        fprintf(stderr, "packarc1: ROM must be 1..%u bytes\n",
                (unsigned)ARCADE1_ROM_SIZE);
        free(rom); free(aset);
        return 1;
    }
    if (aset_size > ARCADE1_ASSET_SIZE) {
        fprintf(stderr, "packarc1: ASET exceeds %u bytes\n",
                (unsigned)ARCADE1_ASSET_SIZE);
        free(rom); free(aset);
        return 1;
    }

    uint8_t *rom_stored = rom;
    uint8_t *aset_stored = aset;
    size_t rom_stored_size = rom_size;
    size_t aset_stored_size = aset_size;
    if (zlib_compress) {
        rom_stored = (uint8_t *)malloc(compressBound((uLong)rom_size));
        aset_stored = aset_size
            ? (uint8_t *)malloc(compressBound((uLong)aset_size)) : NULL;
        uLongf zsize = compressBound((uLong)rom_size);
        if (!rom_stored || (aset_size && !aset_stored) ||
            compress(rom_stored, &zsize, rom, (uLong)rom_size) != Z_OK) {
            free(rom_stored); free(aset_stored); free(rom); free(aset);
            fprintf(stderr, "packarc1: zlib compression failed\n");
            return 1;
        }
        rom_stored_size = zsize;
        if (aset_size) {
            zsize = compressBound((uLong)aset_size);
            if (compress(aset_stored, &zsize, aset, (uLong)aset_size) != Z_OK) {
                free(rom_stored); free(aset_stored); free(rom); free(aset);
                fprintf(stderr, "packarc1: zlib compression failed\n");
                return 1;
            }
            aset_stored_size = zsize;
        }
    }

    const size_t section_count = aset_size ? 2u : 1u;
    const size_t table_size =
        ARCADE1_IMAGE_V2_HEADER_SIZE +
        section_count * ARCADE1_IMAGE_SECTION_HEADER_SIZE;
    size_t out_size = table_size + rom_stored_size + aset_stored_size;
    uint8_t *out_buf = (uint8_t *)calloc(out_size, 1);
    if (!out_buf) {
        free(rom_stored); free(aset_stored); free(rom); free(aset);
        fprintf(stderr, "packarc1: out of memory\n");
        return 1;
    }
    memcpy(out_buf, "ARC1", 4);
    out_buf[4] = ARCADE1_IMAGE_V2_VERSION;
    out_buf[5] = 0;
    wr32(out_buf + 6, (uint32_t)section_count);
    wr32(out_buf + 12, 0);

    size_t cursor = table_size;
    uint8_t *entry = out_buf + ARCADE1_IMAGE_V2_HEADER_SIZE;
    memcpy(entry, "ROM ", 4);
    wr32(entry + 4, zlib_compress ? 1u : 0u);
    wr32(entry + 8, (uint32_t)rom_stored_size);
    wr32(entry + 12, (uint32_t)rom_size);
    wr32(entry + 16, arcade1_crc32(rom, rom_size));
    memcpy(out_buf + cursor, rom_stored, rom_stored_size);
    cursor += rom_stored_size;

    if (aset_size) {
        entry += ARCADE1_IMAGE_SECTION_HEADER_SIZE;
        memcpy(entry, "ASET", 4);
        wr32(entry + 4, zlib_compress ? 1u : 0u);
        wr32(entry + 8, (uint32_t)aset_stored_size);
        wr32(entry + 12, (uint32_t)aset_size);
        wr32(entry + 16, arcade1_crc32(aset, aset_size));
        memcpy(out_buf + cursor, aset_stored, aset_stored_size);
        cursor += aset_stored_size;
    }

    wr32(out_buf + 8, arcade1_crc32(
        out_buf + ARCADE1_IMAGE_V2_HEADER_SIZE,
        section_count * ARCADE1_IMAGE_SECTION_HEADER_SIZE));

    FILE *out = fopen(out_path, "wb");
    if (!out) {
        fprintf(stderr, "packarc1: cannot write %s\n", out_path);
        free(out_buf); free(rom_stored); free(aset_stored); free(rom); free(aset);
        return 1;
    }
    if (fwrite(out_buf, 1, out_size, out) != out_size) {
        fclose(out);
        free(out_buf); free(rom_stored); free(aset_stored); free(rom); free(aset);
        return 1;
    }
    fclose(out);
    printf("packarc1: %s <- ROM %zu bytes + ASET %zu bytes (%zu bytes v2, zlib=%d)\n",
           out_path, rom_size, aset_size, out_size, zlib_compress);
    free(out_buf);
    if (rom_stored != rom) free(rom_stored);
    if (aset_stored && aset_stored != aset) free(aset_stored);
    free(rom); free(aset);
    return 0;
}
