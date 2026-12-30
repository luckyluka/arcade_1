/* Save-file backend (Linux, desktop, Steam). Host-only: not in the core. */
#ifndef ARCADE1_STORE_FILE_H
#define ARCADE1_STORE_FILE_H
#include <stdio.h>
#include "store.h"

/* Open `path`, creating a zero-filled ARCADE1_STORE_SIZE file if absent.
 * Fails (-1) on an existing file of any other size: it is never touched. */
int arcade1_store_file_open(const char *path, FILE **f,
                            arcade1_store_dev_t *dev);
/* Read an existing save into memory without ever writing it (0 / -1). A
 * missing file reads as blank. */
int arcade1_store_file_load(const char *path, uint8_t mem[ARCADE1_STORE_SIZE]);
#endif
