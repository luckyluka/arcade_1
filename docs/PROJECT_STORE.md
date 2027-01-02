# Persistent Project Store

Mutable game/editor data lives outside the cartridge. The `.arc1` is never
written by a running machine.

## Backends

| host | storage | file |
|---|---|---|
| CLI / desktop / Steam | `store_file.c` | `--project game.sav` |
| libretro | `SAVE_RAM`, 128 KiB | the frontend's `.srm`, same bytes as `.sav` |
| FPGA | implement `arcade1_store_dev_t` (erase/write/read/sync) | two 64 KiB blocks |

Steam needs no code of its own: pass a path in the save directory to the file
backend and list it in Steam Cloud. No Steam frontend exists yet.

## Limits

64 KiB capacity (header + directory + payloads), stored twice. 64 records,
32 KiB per record, 31-byte names, payloads 4-byte aligned. A level of 30x14
tiles is 420 bytes. Changing the capacity changes the format.

## Slot format (little-endian)

Header, 40 bytes: `"A1PS"`, u16 version=1, u16 header_size=40, u32 sequence,
u32 capacity, u32 record_count, u32 next_id, u32 data_size,
u32 crc32(bytes 40..data_size), u32 0, u32 crc32(bytes 0..35).

Then `record_count` entries of 56 bytes: u32 id, u16 type, u16 version,
u32 offset, u32 size, u32 crc32, u32 0, char name[32]. Then the payloads.
Ids ascend, are below `next_id`, and are never reused. Names are unique,
case-sensitive, 1-31 bytes; a slot with duplicates is invalid.

A future version must keep a CRC of bytes 0..35 at offset 36, so that this
build reports it as *newer* rather than corrupt.

## Commit

Erase the inactive slot, write everything except the magic, sync, write the
magic, sync. The valid slot with the highest sequence wins.

| on open | state |
|---|---|
| nothing ever committed | EMPTY (cartridge `PROJ` seed applies, if any) |
| a valid slot | VALID; `recovered` is set if the other one is damaged |
| committed data, none valid | CORRUPT: every command fails, nothing is overwritten |
| either slot has a newer version | NEWER: same, with UNSUPPORTED |

Limitation: a torn magic write is recognised at byte granularity. Flash that
leaves a partly programmed *bit* during the very first commit reads as
CORRUPT.

## Guest ABI (MMIO 0x400, ABI 1)

Host registers: `src/arcade1/project.h`. Guest API:
`src/sdk/project.h` (`arcade1_project_*`). Error codes are returned as `A1P_*`.

Commands: `FIND` (by name), `READ` (by id), `CREATE`, `UPDATE` (by id; data,
type and version; the name is kept). List, delete, rename and format are not
available to the guest. Nothing formats a corrupt store.

- Every command completes within the store instruction, on every host.
- A successful `CREATE` or `UPDATE` is committed by the machine at the end of
  that frame. There is no guest commit. Disk errors and latency are reported
  to the host only; a failed commit is retried after the next mutation.
- Machine reset reloads the store from storage.
- Buffers: inputs may be in ROM, RAM or ASSET; outputs must be in RAM.

### Flash wear

A frame with a mutation costs one 64 KiB slot erase and write. Games save on
an explicit action, not continuously. An FPGA/flash backend must rate-limit
or coalesce commits and account for erase endurance; none is implemented yet.

## Cartridge seed, pack, replay

`arcade1 pack game.arc1 game.sav -o shared.arc1` writes a v2 image with a
`PROJ` section (one slot image). v1 input is converted to v2. Older v2
runtimes skip the section; older v1-only runtimes cannot load v2 at all.

The seed is used only while the save is EMPTY. A player with an existing save
does **not** see new levels from an updated cartridge.

Loaded data is an input to execution. Two identities are kept apart:

- cartridge: SHA-256 over ROM and ASET content, never `PROJ`
- project: SHA-256 over state, `next_id` and all records (not the sequence)

`run --project X --record r.txt` stores both in the recording. Replaying with
`--input r.txt` checks them and does not write to the save. A verifier also
needs a copy of the starting `.sav`; the hashes alone cannot recreate it.
