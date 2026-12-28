# Video batch lifetime: when does `SPRITE_RGBA_BATCH` read its table?

**Answer:** not at command time. It reads the 16-byte instance table (and the
sprite pixel data it points to) when the command executes during the FIFO
drain performed by `PRESENT` — that is, at composite/present time, before
`arcade1_video_composite()` copies the back buffer to the front buffer.

There are two distinct kinds of snapshotting in the compositor:

1. **Registers are snapshotted at command issue.** The guest helper
   `gfx_sprite_rgba_batch()` (`archive/programs/gfx.h:330-339`) writes
   `ADDR = table`, `X = count`, `Y = stride`, then issues command `0xD`.
   In compositor mode a write to `CMD` is not executed inline: it is pushed
   by `video_fifo_push()` (`src/arcade1/video.c:1298-1323`), which copies the
   command and the live parameter registers (`x`, `y`, `w`, `h`, `addr`,
   `flags`, `cam_x`, `cam_y`, etc.) into the FIFO entry. The entry layout and
   comment are in `src/arcade1/video.h:108-121`. Later register writes do not
   change an already-queued command's table pointer, count, stride or camera.
2. **Referenced guest memory is read at execution time.** `PRESENT` calls
   `video_present()` (`src/arcade1/video.c:232-247`), whose compositor branch
   runs `arcade1_video_drain_fifo()` and then
   `arcade1_video_composite()`. In the drain (`video.c:1340-1426`), command
   `0xD` calls:
   ```c
   video_blit_rgba_batch(v, v->addr, v->x, v->y, flags...);
   ```
   (`video.c:1416-1419`). Only then does `video_blit_rgba_batch()`
   (`video.c:1250-1294`) loop over the instances and read each 16-byte entry
   straight out of `v->ram`:
   ```c
   uint64_t ea = table_addr + (uint64_t)i * (uint64_t)stride;
   ...
   for (int k = 0; k < 16; k++)
       b[k] = v->ram[ea - ARCADE1_RAM_BASE + (uint64_t)k];
   ```
   (`video.c:1263-1271`). The per-instance pixel bytes are likewise fetched
   inside `video_blit_rgba_32()` via `video_fetch_byte()` during that same
   drain (`video.c:1205-1245`). The FIFO drain only copies the register
   values, not the guest table or image bytes.

The same late-read rule applies to the other batch commands and to image /
tilemap / bitmap data referenced by queued commands. `arcade1_video_composite()`
runs after the drain; the table read has already happened by then.

## What this means for guests

A batch table and its pixel data must remain live and unchanged until the next
`PRESENT`. If a guest fills a batch table, issues command `0xD`, then reuses
or overwrites the same table for another command in the same frame, both FIFO
entries point at the same address and both draw the **last** contents written
before `PRESENT`.

`flyover.c` keeps separate persistent tables per concurrently queued batch:

- normal background uses `bg_base_inst` and a separate `bg_cloud_inst`
  (`games/flyover/flyover.c:303-317`, filled and issued in `draw_ground()`
  around lines 3080-3120);
- the W0 debug stage originally reused `bg_base_inst` for all five terrain
  layers, so lower layers were overwritten before the single `PRESENT` drain
  and rendered wrong/black. It now gives each layer its own persistent
  `w0_layer_inst[W0_LAYER_COUNT][W0_MAP_W * BG_VIS_ROWS]` table
  (`games/flyover/flyover.c:1810-1812`) and issues each layer's batch from its
  own slice (`games/flyover/flyover.c:2038-2039`).

## Contract

`docs/SPEC.md` §5.5 (Command FIFO) now states this explicitly: a FIFO entry
snapshots command registers when queued, not the contents of guest memory
referenced by those addresses; instance tables and image data must remain
unchanged until `PRESENT` drains the FIFO, and mutating a batch table before
`PRESENT` changes what an earlier queued command draws. No machine behaviour
changed for this clarification.
