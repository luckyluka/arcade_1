#define _POSIX_C_SOURCE 200809L
#include "store_file.h"

#include <errno.h>
#include <string.h>
#include <unistd.h>

static int f_read(void *c, uint32_t off, void *buf, uint32_t len)
{
    return fseek(c, (long)off, SEEK_SET) || fread(buf, 1, len, c) != len;
}
static int f_write(void *c, uint32_t off, const void *buf, uint32_t len)
{
    return fseek(c, (long)off, SEEK_SET) || fwrite(buf, 1, len, c) != len;
}
static int f_erase(void *c, uint32_t off, uint32_t len)
{
    uint8_t ff[4096];
    memset(ff, 0xFF, sizeof ff);
    while (len) {
        const uint32_t n = len < sizeof ff ? len : (uint32_t)sizeof ff;
        if (f_write(c, off, ff, n))
            return 1;
        off += n;
        len -= n;
    }
    return 0;
}
static int f_sync(void *c) { return fflush(c) || fsync(fileno(c)); }

static int right_size(FILE *f)
{
    return !fseek(f, 0, SEEK_END) && ftell(f) == (long)ARCADE1_STORE_SIZE;
}

int arcade1_store_file_open(const char *path, FILE **out,
                            arcade1_store_dev_t *dev)
{
    FILE *f = fopen(path, "r+b");
    if (!f) {
        if (errno != ENOENT || !(f = fopen(path, "w+bx")))
            return -1;
        static const uint8_t zero[4096];
        for (uint32_t i = 0; i < ARCADE1_STORE_SIZE; i += sizeof zero)
            if (fwrite(zero, 1, sizeof zero, f) != sizeof zero) {
                fclose(f);
                return -1;
            }
        if (f_sync(f)) {
            fclose(f);
            return -1;
        }
    }
    if (!right_size(f)) {
        fclose(f);
        return -1;
    }
    *out = f;
    *dev = (arcade1_store_dev_t){ f, f_read, f_erase, f_write, f_sync };
    return 0;
}

int arcade1_store_file_load(const char *path, uint8_t mem[ARCADE1_STORE_SIZE])
{
    FILE *f = fopen(path, "rb");
    memset(mem, 0, ARCADE1_STORE_SIZE);
    if (!f)
        return errno == ENOENT ? 0 : -1;
    const int ok = right_size(f) && !f_read(f, 0, mem, ARCADE1_STORE_SIZE);
    fclose(f);
    return ok ? 0 : -1;
}
