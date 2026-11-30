/* png.h -- the bundled PNG writer (M4 contract: no external libraries).
 *
 * The oracle writes `zlib.compress(raw, 9)`; here the zlib stream is a
 * sequence of stored (BTYPE=00) blocks, which every PNG decoder accepts.
 * PNG BYTES ARE NOT COMPARED by the conformance tests (ROADMAP M4
 * acceptance 2) -- what is compared is the command's (exit code, stdout)
 * and the set of files written.
 */
#ifndef ARCFORGE_PNG_H
#define ARCFORGE_PNG_H

#include <stdint.h>

/* Write a W*H RGBA image as an 8-bit truecolour+alpha PNG (colour type
 * 6, filter 0 on every scanline).
 *
 *   scale  replicate each pixel `scale` times on both axes; 0 writes a
 *          0x0 image (the oracle's `png_bytes(..., scale=0)`); negative
 *          or geometrically impossible (>= 2^32) output fails.
 *   bg     when non-NULL, replaces pixels whose alpha is 0 before
 *          scaling (the oracle's `bg=(52,56,72)` backdrop).
 *
 * Returns 0, or -1 on bad geometry, allocation failure or an I/O error:
 * the caller exits 1 with an empty stdout (the oracle's uncaught
 * exception shape). */
int af_png_write(const char *path, int64_t w, int64_t h,
                 const unsigned char *rgba, int64_t scale,
                 const unsigned char bg[3]);

#endif /* ARCFORGE_PNG_H */
