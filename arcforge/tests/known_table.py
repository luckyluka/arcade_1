"""The ONE machine-readable KNOWN-divergence table (CLEANUP-1).

known_divergences.json records every spec'd C-vs-Python divergence as
{id, area, reason}, mined from the M4.1c (45ec76e), M4.2 (d150287) and
M4.3 (662a01b) card commits plus the int64-overflow and PNG-bytes
records. A test may only skip (count a case as KNOWN) when the case's
id is in this table; an id that is not in the table is a real mismatch.

The table size is pinned by an assertion so entries cannot be added or
removed without deliberately updating PINNED_SIZE here.
"""
import json
from pathlib import Path

TABLE_PATH = Path(__file__).resolve().parent / "known_divergences.json"
PINNED_SIZE = 25

TABLE = json.loads(TABLE_PATH.read_text(encoding="utf-8"))
assert len(TABLE) == PINNED_SIZE, (
    f"known_divergences.json has {len(TABLE)} entries, "
    f"PINNED_SIZE is {PINNED_SIZE} -- update both deliberately")
BY_ID = {e["id"]: e for e in TABLE}
assert len(BY_ID) == len(TABLE), "duplicate ids in known_divergences.json"
for e in TABLE:
    assert e["id"] and e["area"] and e["reason"], f"incomplete entry {e!r}"


def has(entry_id):
    """True when the table records this divergence id -- the only way a
    test may count a case as KNOWN."""
    return entry_id in BY_ID
