/* W0 walking-skeleton debug ROM.
 *
 * Builds the same FLYOVER game with the W0 debug stage compiled in.  The
 * normal games/flyover/flyover.c build does not define this macro, so the
 * legacy ROM (and its golden hashes) stays byte-identical.
 */
#define FLYOVER_W0_STAGE 1
#include "flyover.c"
