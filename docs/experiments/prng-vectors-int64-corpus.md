# tests/*.json is a corpus: a uint64 vectors file breaks M4.1a and M4.1b

*Finding from arcforge M5.5 (`gen`, the asset generator in C).
2026-12-03.*

## What happened

M5.5 adds `arcforge/tests/prng_vectors.json`, the recorded vectors of
the spec'd PRNG (`tools/gen_prng.py`). It initially stored every output
as a JSON number — including the 16 raw `next` outputs per seed, which
are uint64 and about half of them exceed 2^63−1 (48 of 96 values did).

Both M4 parity tests collect `tests/*.json`:

- `tests/test_c_json.py` (M4.1a) rglobs `("examples", "registry",
  "schema", "tests", "spec-next")` as the corpus and asserts "the C
  parser accepts exactly the files Python's strict loader accepts ...
  the corpus stays within int64";
- `tests/test_schema_parity.py` (M4.1b) feeds the same tree to
  `arcforge --schema-check`.

So the new file failed `parse acceptance parity` and
`sanitized rewrite of the whole corpus` (Python accepts, C rejects —
the pinned `int64-overflow` divergence) and `--schema-check` job 107
(`integer out of int64 range`): 2 top-level FAILs in `make check`,
422.8 s.

## Why not exclude the file from the corpus globs

The invariant "every checked-in JSON file parses identically in the
shipped C tool and the Python oracle" is worth keeping: it means no
tool that walks the repo's JSON can trip over a file the product
cannot read. Excluding would weaken two M4 contracts (and their
docstrings) to accommodate an M5.5 test artifact, and would leave a
checked-in JSON that `arcforge` itself rejects.

## What changed (M5.5)

JSON has no unsigned 64-bit integer, so the raw `next` outputs are
recorded as decimal **strings**:

1. `tools/gen_prng.py` `walk()` — `next` appends `str(u64)` (every
   other op's output is small and stays a number); the rationale sits
   in the docstring.
2. `tests/prng_harness.c` — case 0 prints `"%llu"` quoted, matching.
3. `tests/prng_vectors.json` regenerated (`python3 tools/gen_prng.py`
   → `--check` fresh; the header `c/gen/prng.h` unchanged).

The three-way match (header == vectors == Python walk == C harness,
plain + sanitized) is unaffected: the values are pinned exactly, only
their JSON type changed. Verified after the fix: 0 integers beyond
int64 in the file; `test_c_json.py` and `test_schema_parity.py` both
ALL GREEN.

## Rule for later cards

Any new checked-in JSON under `examples/`, `registry/`, `schema/`,
`tests/` or `spec-next/` must stay within int64 (and hold no duplicate
keys) — or it is not corpus material and belongs elsewhere.
