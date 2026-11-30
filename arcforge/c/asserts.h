/* asserts.h -- the oracle's run_tests (M4.3): the asset assertions a
 * document declares under `asset.tests`, plus the four implicit checks
 * that are always on (palette budget, clipping, minimum feature size and
 * feature occlusion). */
#ifndef ARCFORGE_ASSERTS_H
#define ARCFORGE_ASSERTS_H

#include "json.h"
#include "raster.h"

/* run_tests(ir, renders) -> (results, diags).
 *
 * `results` is the report's `tests` array: one {assert, status, observed,
 * expected} row per assertion that names a known assert kind (an unknown
 * kind is skipped silently, like the oracle's elif chain). `diags` holds
 * E_TEST_FAILED for every failed row and the implicit checks
 * (E_PALETTE_BUDGET, E_CLIPPED / W_CLIPPED, W_FEATURE_TOO_SMALL,
 * W_OCCLUDED). Both arrays are owned by the caller.
 *
 * Returns 0, or -1 when the oracle would raise: a required test field
 * that is missing (KeyError), a value of the wrong shape, an empty
 * px/pts list, a zero canvas. The caller must then exit 1 with an EMPTY
 * stdout -- a traceback. */
int af_run_tests(const af_json *ir, const af_renders *r,
                 af_json **results_out, af_json **diags_out);

#endif /* ARCFORGE_ASSERTS_H */
