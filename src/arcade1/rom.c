/* ARCADE-1 game image format — `.arc1` (milestone 17) implementation.
 *
 * See rom.h for the pinned layout. Byte-wise little-endian accessors keep
 * the format host-endianness-independent; CRC-32 is a straight bitwise
 * implementation (images are <= 4 KiB, speed is irrelevant, clarity is not).
 */

#include "rom.h"
#include "store.h"

#include <string.h>
#include <stdlib.h>
#include <zlib.h>

/* --- Little-endian scalars (byte-wise, host-endian-independent) ---------- */

static uint32_t rd32(const uint8_t *p)
{
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) |
           ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

static void wr32(uint8_t *p, uint32_t v)
{
    p[0] = (uint8_t)(v & 0xFFu);
    p[1] = (uint8_t)((v >> 8) & 0xFFu);
    p[2] = (uint8_t)((v >> 16) & 0xFFu);
    p[3] = (uint8_t)((v >> 24) & 0xFFu);
}

/* --- CRC-32 (IEEE 802.3, reflected) -------------------------------------- */

uint32_t arcade1_crc32(const void *data, size_t size)
{
    const uint8_t *p = (const uint8_t *)data;
    uint32_t crc = 0xFFFFFFFFu;

    for (size_t i = 0; i < size; i++) {
        crc ^= p[i];
        for (int bit = 0; bit < 8; bit++)
            crc = (crc & 1u) ? (crc >> 1) ^ 0xEDB88320u : (crc >> 1);
    }
    return crc ^ 0xFFFFFFFFu;
}

/* --- Header --------------------------------------------------------------- */

void arcade1_image_header(uint8_t out[ARCADE1_IMAGE_HEADER_SIZE],
                          uint32_t payload_size, uint32_t payload_crc32)
{
    memcpy(out, ARCADE1_IMAGE_MAGIC, ARCADE1_IMAGE_MAGIC_SIZE);
    out[4] = (uint8_t)ARCADE1_IMAGE_VERSION;
    out[5] = 0;                     /* reserved */
    out[6] = 0;                     /* reserved */
    out[7] = 0;                     /* reserved */
    wr32(out + 8, payload_size);
    wr32(out + 12, payload_crc32);
}

/* --- Parsing -------------------------------------------------------------- */

int arcade1_image_recognized(const void *data, size_t size)
{
    return data && size >= ARCADE1_IMAGE_MAGIC_SIZE &&
           memcmp(data, ARCADE1_IMAGE_MAGIC, ARCADE1_IMAGE_MAGIC_SIZE) == 0;
}

arcade1_image_err_t arcade1_image_parse(const void *data, size_t size,
                                        arcade1_image_t *out)
{
    const uint8_t *p = (const uint8_t *)data;
    uint32_t declared, crc;

    if (out)
        memset(out, 0, sizeof(*out));
    if (!data || size < ARCADE1_IMAGE_HEADER_SIZE)
        return ARCADE1_IMAGE_ERR_SHORT;
    if (memcmp(p, ARCADE1_IMAGE_MAGIC, ARCADE1_IMAGE_MAGIC_SIZE) != 0)
        return ARCADE1_IMAGE_ERR_MAGIC;
    if (p[4] == (uint8_t)ARCADE1_IMAGE_VERSION) {
        declared = rd32(p + 8);
        if (declared == 0 || declared > ARCADE1_ROM_SIZE)
            return ARCADE1_IMAGE_ERR_SIZE;
        if ((uint64_t)size != (uint64_t)ARCADE1_IMAGE_HEADER_SIZE + declared)
            return ARCADE1_IMAGE_ERR_SIZE;

        crc = rd32(p + 12);
        if (arcade1_crc32(p + ARCADE1_IMAGE_HEADER_SIZE, declared) != crc)
            return ARCADE1_IMAGE_ERR_CRC;

        out->payload = p + ARCADE1_IMAGE_HEADER_SIZE;
        out->payload_size = declared;
        return ARCADE1_IMAGE_OK;
    }
    if (p[4] != (uint8_t)ARCADE1_IMAGE_V2_VERSION)
        return ARCADE1_IMAGE_ERR_VERSION;
    if (p[5] != 0)
        return ARCADE1_IMAGE_ERR_SECTION;
    if (rd32(p + 12) != 0)
        return ARCADE1_IMAGE_ERR_SECTION;

    uint16_t section_count = (uint16_t)p[6] | ((uint16_t)p[7] << 8);
    if (section_count < 1 || section_count > 8)
        return ARCADE1_IMAGE_ERR_SECTION;
    if ((uint64_t)ARCADE1_IMAGE_V2_HEADER_SIZE +
        (uint64_t)section_count * ARCADE1_IMAGE_SECTION_HEADER_SIZE > (uint64_t)size)
        return ARCADE1_IMAGE_ERR_SHORT;
    if (rd32(p + 8) != arcade1_crc32(
            p + ARCADE1_IMAGE_V2_HEADER_SIZE,
            (size_t)section_count * ARCADE1_IMAGE_SECTION_HEADER_SIZE))
        return ARCADE1_IMAGE_ERR_TABLE_CRC;

    size_t cursor = (size_t)ARCADE1_IMAGE_V2_HEADER_SIZE +
                    (size_t)section_count * ARCADE1_IMAGE_SECTION_HEADER_SIZE;
    int rom_count = 0;
    int aset_count = 0;
    int proj_count = 0;

    for (uint16_t i = 0; i < section_count; ++i) {
        const uint8_t *entry =
            p + ARCADE1_IMAGE_V2_HEADER_SIZE +
            (size_t)i * ARCADE1_IMAGE_SECTION_HEADER_SIZE;
        const uint32_t flags = rd32(entry + 4);
        const uint32_t stored_size = rd32(entry + 8);
        const uint32_t raw_size = rd32(entry + 12);
        const uint32_t raw_crc = rd32(entry + 16);

        if ((flags & ~1u) != 0)
            return ARCADE1_IMAGE_ERR_SECTION;
        if ((uint64_t)cursor + stored_size > (uint64_t)size)
            return ARCADE1_IMAGE_ERR_SIZE;

        uint8_t *raw = NULL;
        const uint8_t *raw_ptr = p + cursor;
        if ((flags & 1u) != 0) {
            if (raw_size == 0)
                return ARCADE1_IMAGE_ERR_SIZE;
            raw = (uint8_t *)malloc(raw_size);
            if (!raw)
                return ARCADE1_IMAGE_ERR_DECOMPRESS;
            uLongf dest_len = (uLongf)raw_size;
            int zerr = uncompress(raw, &dest_len,
                                  (const Bytef *)(p + cursor),
                                  (uLong)stored_size);
            if (zerr != Z_OK || dest_len != (uLong)raw_size) {
                free(raw);
                return ARCADE1_IMAGE_ERR_DECOMPRESS;
            }
            raw_ptr = raw;
        } else if (stored_size != raw_size) {
            return ARCADE1_IMAGE_ERR_SIZE;
        }

        if (arcade1_crc32(raw_ptr, raw_size) != raw_crc) {
            free(raw);
            return ARCADE1_IMAGE_ERR_CRC;
        }

        if (memcmp(entry, "ROM ", 4) == 0) {
            rom_count++;
            if (rom_count > 1 || raw_size < 1 || raw_size > ARCADE1_ROM_SIZE) {
                free(raw);
                return ARCADE1_IMAGE_ERR_SECTION;
            }
            out->payload = raw_ptr;
            out->payload_size = raw_size;
            out->owned_rom = raw;
        } else if (memcmp(entry, "ASET", 4) == 0) {
            aset_count++;
            if (aset_count > 1 || raw_size > ARCADE1_ASSET_SIZE) {
                free(raw);
                return ARCADE1_IMAGE_ERR_SECTION;
            }
            out->aset = raw_ptr;
            out->aset_size = raw_size;
            out->owned_aset = raw;
        } else if (memcmp(entry, "PROJ", 4) == 0) {
            proj_count++;
            if (proj_count > 1 || raw_size > ARCADE1_STORE_SLOT_SIZE) {
                free(raw);
                return ARCADE1_IMAGE_ERR_SECTION;
            }
            out->proj = raw_ptr;
            out->proj_size = raw_size;
            out->owned_proj = raw;
        } else {
            free(raw);
        }
        cursor += stored_size;
    }

    if (rom_count != 1)
        return ARCADE1_IMAGE_ERR_SECTION;
    if (cursor != size)
        return ARCADE1_IMAGE_ERR_SIZE;
    return ARCADE1_IMAGE_OK;
}

void arcade1_image_free(arcade1_image_t *image)
{
    if (!image)
        return;
    free(image->owned_rom);
    free(image->owned_aset);
    free(image->owned_proj);
    memset(image, 0, sizeof(*image));
}

const char *arcade1_image_strerror(arcade1_image_err_t err)
{
    switch (err) {
    case ARCADE1_IMAGE_OK:          return "ok";
    case ARCADE1_IMAGE_ERR_SHORT:   return "image too short for a header";
    case ARCADE1_IMAGE_ERR_MAGIC:   return "bad magic (not an ARC1 image)";
    case ARCADE1_IMAGE_ERR_VERSION: return "unsupported format version";
    case ARCADE1_IMAGE_ERR_SIZE:    return "payload size invalid or mismatched";
    case ARCADE1_IMAGE_ERR_CRC:     return "payload checksum mismatch";
    case ARCADE1_IMAGE_ERR_TABLE_CRC: return "section table checksum mismatch";
    case ARCADE1_IMAGE_ERR_SECTION: return "invalid or duplicate section";
    case ARCADE1_IMAGE_ERR_DECOMPRESS: return "zlib decompression failed";
    }
    return "unknown error";
}
