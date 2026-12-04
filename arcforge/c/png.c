/* png.c -- the bundled PNG writer (M4.3).
 *
 * Hand-rolled: signature + IHDR + IDAT + IEND, CRC-32 (the IEEE table)
 * for the chunks, Adler-32 for the zlib stream, and stored DEFLATE
 * blocks (BTYPE=00, at most 65535 bytes each) for the payload. No
 * library, no floats, no clock, no locale: every byte is a pure
 * function of the pixels passed in, so two runs write identical files.
 *
 * The oracle's png_bytes() is tools/arcforge_ref.py:1923; its
 * `zlib.compress(raw, 9)` is not reproduced byte-for-byte on purpose
 * (ROADMAP M4 contract: "PNG bytes are not compared").
 */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "png.h"
#include "validate.h" /* M5.2b: af_write_allowed() -- the PNG chokepoint */

/* ---- CRC-32 (IEEE 802.3, as in PNG) ---------------------------------- */

static uint32_t crc_tab[256];
static int crc_ready = 0;

static void crc_init(void) {
    for (uint32_t i = 0; i < 256; i++) {
        uint32_t c = i;
        for (int k = 0; k < 8; k++)
            c = (c & 1) ? 0xEDB88320u ^ (c >> 1) : c >> 1;
        crc_tab[i] = c;
    }
    crc_ready = 1;
}

/* Running CRC-32: start from 0xFFFFFFFF, fold in the bytes, xor the
 * result with 0xFFFFFFFF when the stream is complete. */
static uint32_t crc_run(uint32_t crc, const unsigned char *p, size_t n) {
    if (!crc_ready) crc_init();
    for (size_t i = 0; i < n; i++)
        crc = crc_tab[(crc ^ p[i]) & 0xFF] ^ (crc >> 8);
    return crc;
}

/* ---- Adler-32 (RFC 1950) --------------------------------------------- */

static uint32_t adler32(const unsigned char *p, size_t n) {
    uint32_t a = 1, b = 0;
    size_t i = 0;
    while (i < n) {
        /* 5552 bytes is the largest run that cannot overflow b */
        size_t stop = i + 5552;
        if (stop > n) stop = n;
        for (; i < stop; i++) {
            a += p[i];
            b += a;
        }
        a %= 65521;
        b %= 65521;
    }
    return (b << 16) | a;
}

static void be32(unsigned char *p, uint32_t v) {
    p[0] = (unsigned char)(v >> 24);
    p[1] = (unsigned char)(v >> 16);
    p[2] = (unsigned char)(v >> 8);
    p[3] = (unsigned char)v;
}

/* ---- the zlib stream: stored blocks ---------------------------------- */

/* 0x78 0x01 (CM=8, CINFO=7, FLEVEL=0) + one stored block per 65535
 * bytes (one empty final block for empty input) + the big-endian
 * Adler-32 of the raw data. Returns a heap buffer, or NULL. */
static unsigned char *zlib_store(const unsigned char *raw, size_t rawn,
                                 size_t *outn) {
    size_t nblocks = rawn ? (rawn + 65534) / 65535 : 1;
    if (nblocks > (SIZE_MAX - 6 - 4) / 5) return NULL;
    size_t total = 2 + nblocks * 5 + rawn + 4;
    unsigned char *z = (unsigned char *)malloc(total ? total : 1);
    if (!z) return NULL;
    size_t off = 0, pos = 0;
    z[off++] = 0x78;
    z[off++] = 0x01;
    for (size_t b = 0; b < nblocks; b++) {
        size_t take = rawn - pos;
        if (take > 65535) take = 65535;
        z[off++] = (unsigned char)(b + 1 == nblocks); /* BFINAL, BTYPE=00 */
        z[off++] = (unsigned char)(take & 0xFF);      /* LEN (LE) */
        z[off++] = (unsigned char)((take >> 8) & 0xFF);
        unsigned nlen = (unsigned)~(unsigned)(uint16_t)take;
        z[off++] = (unsigned char)(nlen & 0xFF);      /* ~LEN (LE) */
        z[off++] = (unsigned char)((nlen >> 8) & 0xFF);
        if (take) {
            memcpy(z + off, raw + pos, take);
            off += take;
            pos += take;
        }
    }
    be32(z + off, adler32(raw, rawn));
    off += 4;
    *outn = off;
    return z;
}

/* ---- chunk framing ---------------------------------------------------- */

static int put_chunk(FILE *f, const char *type, const unsigned char *data,
                     size_t n) {
    if (n > 0xFFFFFFFFu) return -1; /* PNG chunk lengths are u32 */
    unsigned char hdr[8], tail[4];
    be32(hdr, (uint32_t)n);
    memcpy(hdr + 4, type, 4);
    uint32_t crc = crc_run(0xFFFFFFFFu, hdr + 4, 4);
    crc = crc_run(crc, data, n);
    be32(tail, crc ^ 0xFFFFFFFFu);
    if (fwrite(hdr, 1, 8, f) != 8) return -1;
    if (n && fwrite(data, 1, n, f) != n) return -1;
    if (fwrite(tail, 1, 4, f) != 4) return -1;
    return 0;
}

/* ---- af_png_write ------------------------------------------------------ */

int af_png_write(const char *path, int64_t w, int64_t h,
                 const unsigned char *rgba, int64_t scale,
                 const unsigned char bg[3]) {
    if (!af_write_allowed(path)) return -1; /* M5.2b: every PNG written */
    if (w < 0 || h < 0 || scale < 0) return -1;
    if (scale && (w > INT64_MAX / scale || h > INT64_MAX / scale)) return -1;
    int64_t sw = w * scale, sh = h * scale;
    /* the IHDR fields are u32: the oracle's struct.error on w*scale
     * >= 2**32, so the same input must fail here too */
    if (sw > 0xFFFFFFFFLL || sh > 0xFFFFFFFFLL) return -1;

    int64_t rowb = 1 + sw * 4; /* one filter byte + the scanline */
    if (sh && rowb > INT64_MAX / sh) return -1;
    int64_t rawn64 = sh * rowb;
    size_t rawn = (size_t)rawn64;
    if ((int64_t)rawn != rawn64) return -1; /* size_t too small */

    unsigned char *raw = (unsigned char *)malloc(rawn ? rawn : 1);
    if (!raw) return -1;

    /* scanlines: `scale` copies of each source row, each pixel `scale`
     * times, filter byte 0 -- exactly png_bytes()'s row construction */
    size_t off = 0;
    for (int64_t y = 0; y < h; y++) {
        for (int64_t k = 0; k < scale; k++) {
            raw[off++] = 0;
            for (int64_t x = 0; x < w; x++) {
                const unsigned char *px = rgba + (size_t)((y * w + x) * 4);
                unsigned char c[4];
                if (bg && px[3] == 0) {
                    c[0] = bg[0];
                    c[1] = bg[1];
                    c[2] = bg[2];
                    c[3] = 0xFF;
                } else {
                    memcpy(c, px, 4);
                }
                for (int64_t s = 0; s < scale; s++) {
                    memcpy(raw + off, c, 4);
                    off += 4;
                }
            }
        }
    }

    size_t zn = 0;
    unsigned char *z = zlib_store(raw, rawn, &zn);
    free(raw);
    if (!z) return -1;

    static const unsigned char sig[8] = {0x89, 'P', 'N', 'G',
                                         0x0D, 0x0A, 0x1A, 0x0A};
    unsigned char ihdr[13];
    be32(ihdr, (uint32_t)sw);
    be32(ihdr + 4, (uint32_t)sh);
    ihdr[8] = 8;  /* bit depth */
    ihdr[9] = 6;  /* colour type: truecolour with alpha */
    ihdr[10] = 0; /* compression method */
    ihdr[11] = 0; /* filter method */
    ihdr[12] = 0; /* interlace method: all 13 bytes must be written --
                   * an uninitialized byte here is a nondeterministic
                   * PNG (and a leak of stack contents) */

    FILE *f = fopen(path, "wb");
    int rc = -1;
    if (f) {
        rc = 0;
        if (fwrite(sig, 1, 8, f) != 8) rc = -1;
        if (!rc && put_chunk(f, "IHDR", ihdr, sizeof ihdr)) rc = -1;
        if (!rc && put_chunk(f, "IDAT", z, zn)) rc = -1;
        if (!rc && put_chunk(f, "IEND", NULL, 0)) rc = -1;
        if (fclose(f) != 0) rc = -1;
    }
    free(z);
    return rc;
}
