/* Guest ABI for the Project Store: MMIO registers at 0x400.
 * Guest mirror: archive/programs/project.h. */
#ifndef ARCADE1_PROJECT_H
#define ARCADE1_PROJECT_H

#include "memory.h"
#include "store.h"

#define ARCADE1_PROJECT_REG_BASE    0x400u
#define ARCADE1_PROJECT_REG_VERSION 0x400u  /* R   : ABI version           */
#define ARCADE1_PROJECT_REG_CMD     0x404u  /* W   : run a command         */
#define ARCADE1_PROJECT_REG_STATUS  0x408u  /* R   : arcade1_store_err_t   */
#define ARCADE1_PROJECT_REG_ID      0x40Cu  /* R/W */
#define ARCADE1_PROJECT_REG_ADDR    0x410u  /* R/W : data buffer           */
#define ARCADE1_PROJECT_REG_LEN     0x414u  /* R/W : capacity or size      */
#define ARCADE1_PROJECT_REG_NAME    0x418u  /* R/W : NUL-terminated, or 0  */
#define ARCADE1_PROJECT_REG_TYPE    0x41Cu  /* R/W : type | version << 16  */
#define ARCADE1_PROJECT_REG_RESULT  0x420u  /* R   : size after READ       */
#define ARCADE1_PROJECT_REG_STATE   0x424u  /* R   : arcade1_store_state_t */

#define ARCADE1_PROJECT_ABI         1u

enum {
    ARCADE1_PROJECT_FIND = 1, ARCADE1_PROJECT_READ, ARCADE1_PROJECT_CREATE,
    ARCADE1_PROJECT_UPDATE
};

typedef struct {
    arcade1_store_t    *store;          /* NULL: no storage on this host */
    uint32_t            status, id, addr, len, name, type, result;
    int                 commit_pending; /* a guest mutation this frame */
    arcade1_store_err_t host_error;     /* last failed commit, host-only */
} arcade1_project_dev_t;

void     arcade1_project_reset(arcade1_project_dev_t *d);
uint32_t arcade1_project_mmio_read(arcade1_project_dev_t *d, uint32_t offset);
void     arcade1_project_mmio_write(arcade1_project_dev_t *d,
                                    arcade1_bus_t *bus,
                                    uint32_t offset, uint32_t value);
/* Called by the machine at the frame boundary: commits guest mutations. A
 * failed commit is retried after the next mutation, not every frame. */
void     arcade1_project_end_frame(arcade1_project_dev_t *d);
#endif
