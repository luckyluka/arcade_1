#!/usr/bin/env python3
"""Compare the SMLV manifest and referenced SMTC payloads in two .sav files."""

import struct
import sys
import zlib
from pathlib import Path

SLOT_SIZE = 0x10000
STORE_SIZE = 2 * SLOT_SIZE
LEVEL_TYPE = 0x534D
TILE_TYPE = 0x5443


def fail(message):
    raise SystemExit("shmup saved-level bytes: FAIL: " + message)


def read_active_records(path):
    data = Path(path).read_bytes()
    if len(data) != STORE_SIZE:
        fail("%s has size %d, expected %d" % (path, len(data), STORE_SIZE))

    slots = []
    for slot_index in range(2):
        base = slot_index * SLOT_SIZE
        slot = data[base:base + SLOT_SIZE]
        if slot[:4] != b"A1PS":
            continue
        count = struct.unpack_from("<I", slot, 16)[0]
        data_end = struct.unpack_from("<I", slot, 24)[0]
        sequence = struct.unpack_from("<I", slot, 8)[0]
        if (count > (SLOT_SIZE - 40) // 56 or
                data_end < 40 + count * 56 or data_end > SLOT_SIZE or
                zlib.crc32(slot[:36]) != struct.unpack_from("<I", slot, 36)[0] or
                zlib.crc32(slot[40:data_end]) !=
                struct.unpack_from("<I", slot, 28)[0]):
            continue

        records = {}
        valid = True
        for index in range(count):
            entry = 40 + index * 56
            record_id, record_type, version = struct.unpack_from(
                "<IHH", slot, entry)
            offset, size, checksum = struct.unpack_from("<III", slot,
                                                         entry + 8)
            name = slot[entry + 24:entry + 56].split(b"\0", 1)[0].decode(
                "ascii", "strict")
            if (not name or size == 0 or offset < 40 + count * 56 or
                    offset + size > SLOT_SIZE or
                    zlib.crc32(slot[offset:offset + size]) != checksum):
                valid = False
                break
            records[record_id] = (name, record_type, version,
                                  slot[offset:offset + size])
        if valid:
            slots.append((sequence, records))
    if not slots:
        fail("%s has no valid Project Store slot" % path)
    return max(slots, key=lambda item: item[0])[1]


def level_payloads(path):
    records = read_active_records(path)
    manifests = [record for record in records.values()
                 if record[0] == "shmup.level" and record[1] == LEVEL_TYPE]
    if len(manifests) != 1:
        fail("%s has %d SMLV manifests" % (path, len(manifests)))
    manifest = manifests[0][3]
    if (len(manifest) < 80 or manifest[:4] != b"SMLV" or
            struct.unpack_from("<H", manifest, 4)[0] != 1 or
            struct.unpack_from("<I", manifest, 8)[0] != len(manifest)):
        fail("%s has an invalid SMLV manifest" % path)

    count = struct.unpack_from("<H", manifest, 54)[0]
    offset = struct.unpack_from("<I", manifest, 68)[0]
    if count > 7 or offset + count * 4 > len(manifest):
        fail("%s has invalid SMLV chunk references" % path)

    payloads = {"shmup.level": manifest}
    for index in range(count):
        record_id = struct.unpack_from("<I", manifest,
                                       offset + index * 4)[0]
        record = records.get(record_id)
        if not record or record[1] != TILE_TYPE or record[2] != 1:
            fail("%s has a missing or invalid SMTC chunk" % path)
        name, _, _, payload = record
        if name in payloads:
            fail("%s has duplicate level record %s" % (path, name))
        payloads[name] = payload
    return payloads


def main(paths):
    if len(paths) != 2:
        fail("usage: compare_level_records.py FIRST.sav SECOND.sav")
    first = level_payloads(paths[0])
    second = level_payloads(paths[1])
    if first.keys() != second.keys():
        fail("level record sets differ: %s vs %s" %
             (sorted(first), sorted(second)))
    for name in sorted(first):
        if first[name] != second[name]:
            fail("%s payload differs between saves" % name)
    total = sum(len(payload) for payload in first.values())
    print("shmup saved-level bytes: OK (%d records, %d bytes)" %
          (len(first), total))


if __name__ == "__main__":
    main(sys.argv[1:])
