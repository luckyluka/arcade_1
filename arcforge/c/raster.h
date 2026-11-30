/* raster.h -- M4.2: drawables -> RGBA frames (arcforge AGENTS rule 4).
 *
 * Integer / fixed-point only: every decision here is integer arithmetic,
 * the trig comes from the generated c/gen/trig_table.h table and this
 * file never calls libm. The oracle is tools/arcforge_ref.py
 * (render_frame / to_rgba / resolve_auto_cell / render_all / frame_hashes)
 * and tests/test_render_parity.py is the differential.
 *
 * The input is the compiled IR (the af_json object compile_asset builds,
 * same keys as the oracle's): drawables, style, arch.layers, anchors,
 * animations, states, auto, min_cell, hitboxes, W, H.
 */
#ifndef ARCFORGE_RASTER_H
#define ARCFORGE_RASTER_H

#include <stddef.h>
#include <stdint.h>

#include "json.h"

/* Rotate a 1/64-px vector by whole degrees (the oracle's rot_fixed):
 *   ((x*cos - y*sin) * 64 + 500000) // 1000000   (floor division)
 * deg must be in -180..180. */
void af_rot_fixed(int64_t x, int64_t y, int64_t deg, int64_t *ox, int64_t *oy);

/* ---- the pixel grid (M4.3: what `test`'s assertions read) --------------
 * (x, y) -> (li, seq, part, ramp, tone), the oracle's grid 5-tuple: seq
 * orders pixels within a layer, part feeds the inner-outline and the
 * occlusion checks, and outer-outline pixels carry part = NULL. The
 * strings are BORROWED from the IR and live exactly as long as it does.
 * Slot order inside the map is never observable -- every assertion reads
 * it as a set (counts, min/max, sums, membership). */
typedef struct {
    int64_t li, seq;
    const char *part;           /* borrowed; NULL for an outline pixel */
    const char *ramp, *tone;    /* borrowed from the style / the fill */
} af_pix;

typedef struct { int64_t x, y; af_pix v; int used; } af_gslot;
typedef struct { af_gslot *tab; size_t cap, n; } af_gmap;

/* One rendered frame: the animation name it belongs to ("base" for the
 * bind pose), the clip counter of pass 1 and the W*H*4 RGBA bytes. */
typedef struct {
    char *name;              /* heap, owned */
    int64_t clipped;
    unsigned char *rgba;     /* heap, owned; W*H*4 bytes */
    /* M4.3: borrowed from the IR (the frame's `offsets` object, NULL when
     * the frame declares none -- part_offset then reads it as {}) and the
     * raster's own pixel map, owned by this frame. */
    const af_json *offsets;
    af_gmap grid;
} af_frame;

/* grid helpers: occupancy, size, lookup and a full walk. Returns the
 * number of occupied pixels / whether the cell is set; `cb` sees every
 * pixel exactly once, in slot order (never load-bearing -- see the
 * header comment). af_grid_lookup copies the value into *out when set. */
size_t af_grid_n(const af_gmap *g);
int af_grid_has(const af_gmap *g, int64_t x, int64_t y);
int af_grid_lookup(const af_gmap *g, int64_t x, int64_t y, af_pix *out);
void af_grid_walk(const af_gmap *g,
                  void (*cb)(void *ctx, int64_t x, int64_t y,
                             const af_pix *v),
                  void *ctx);

/* part_offset: root offset + the part's own offset (both default 0) --
 * the oracle's part_offset(offsets, part). Returns 0, or -1 with
 * af_render_why() set when an offsets value is not a 2-element integer
 * array (the oracle's TypeError/ValueError: empty stdout, exit 1). */
int af_part_offset(const af_json *off, const char *part, int64_t *ox,
                   int64_t *oy);

/* shape_extent: the oracle's shape_extent(d) -- the filled extent of one
 * compiled shape in whole pixels, using exactly the rasterizer's pixel
 * test. Returns 0, or -1 when the oracle would raise (a missing field, an
 * empty px/pts list): the caller exits 1 with an empty stdout. */
int af_shape_extent(const af_json *d, int64_t *w, int64_t *h);

typedef struct {
    int64_t W, H;            /* after the auto-cell resolve, like the oracle */
    af_frame *frames;        /* "base" first, then each animation in
                              * document order, frames in order */
    size_t nframes;
} af_renders;

/* Render every frame of a compiled IR. The IR is mutated exactly like the
 * oracle's render_all (an auto cell rewrites W/H, anchors and hitboxes).
 * Returns 0, or -1 with af_render_why() set -- the oracle's uncaught
 * exception (empty stdout, exit 1), which the caller must mirror. */
int af_render_all(af_json *ir, af_renders **out);
const char *af_render_why(void);
void af_renders_free(af_renders *r);

#endif /* ARCFORGE_RASTER_H */
