# REVIEW-1 item 5: fuzz-long, leak counts, locale/wall-clock audit

**Card:** REVIEW-1 item 5 — audit, 2026-12-05. No code, test or config
changed for this item; everything below is measurement.

## 1. `fuzz-long` — ALL GREEN, no OPEN additions

```sh
cd arcforge/c && make fuzz-long     # = python3 ../tests/test_content_fuzz.py --long
```

| metric | value |
|---|---|
| seeds | **202** fixed seeds (`LONG_SEEDS`: 1-200 + 4093 + 65537 — enumerated, no clock, no randomness) |
| comparisons | **2,424**, all identical (C vs oracle) |
| fuzz axes | **9/9**: expressions, extends-variants, frame-tracks, palette-swap, params, recipe-params, repeat, rotate, shape-numbers |
| result | **208 PASS / 0 FAIL, ALL GREEN, rc=0** |
| wall time | **5 m 49.8 s** (2026-12-05) |
| failures → OPEN list | **none** — zero failing seeds, so no OPEN item was added |

`make check` runs only the 6-seed slice (~12 s); the long run is the
widened, fixed-seed form the card asked for. A failing seed reproduces
alone with `--seed N` (documented in the test's docstring).

## 2. Leak counts — `detect_leaks=1`, zero leaks everywhere

Explicit sweep over the five commands plus an MCP replay, using the
sanitized binary (`build/arcforge_san`, `-fsanitize=undefined,address`)
with `ASAN_OPTIONS=detect_leaks=1`:

| scenario | rc | leak reports | ASan/UBSan errors | stderr bytes |
|---|---:|---:|---:|---:|
| `validate` (PASS asset) | 0 | **0** | 0 | 0 |
| `validate` (FAIL asset, error path) | 1 | **0** | 0 | 0 |
| `render` (full tree to /tmp) | 0 | **0** | 0 | 0 |
| `patch` (RFC-6902, ok) | 0 | **0** | 0 | 0 |
| `gen` (n=4, seeded) | 0 | **0** | 0 | 0 |
| `sweep` (sized archetype) | 0 | **0** | 0 | 0 |
| `mcp` replay (initialize + tools/list + validate + list) | 0 | **0** | 0 | 0 |

**Total: 0 leaks across 7 scenarios** (error path included — the
`validate` FAIL case exits 1 with empty stderr, no sanitizer output).

The suite also runs leak gates on every `make check`: **10 test files**
set `ASAN_OPTIONS=detect_leaks=1` for their SAN legs
(`content_fuzz`, `expr_parity`, `frame_battery`, `m43_parity`,
`m51_parity`, `m52_mcp`, `m52b_mcp_safety`, `m55_gen`,
`render_parity`, `validate_parity`). The card's final arcforge gate log
contains **0** `LeakSanitizer`/`AddressSanitizer`/`runtime error` lines.

## 3. Locale / wall-clock audit — clean

| surface | result |
|---|---|
| root `tools/` + `art/` | **0** hits for `time.time` / `datetime.now` / `monotonic` / `random` / `os.urandom` |
| `arcforge/tools/arcforge_ref.py` | **0** hits (the only `random` mention is `gen_assets.py`'s docstring saying it never uses `random.Random`) |
| generator scripts | deterministic by construction (rejection-counter LCG, fixed seeds — same family as the fuzz seeds) |
| test wall-clocks | **print-only**: `time.time()` appears in parity/fuzz tests only for section totals and the m43 A/B timing print; a grep for time inside any `check(`/`assert` found **none** — no wall time can affect a pass/fail |
| C sources | never call `setlocale` (documented in `json.c`, `png.c`, `schema.c`; grep confirms) — `strtod` runs in the C locale by construction |
| host locale | `en_US.UTF-8` |
| unseeded randomness | none anywhere (tests use fixed seeds / the `Lcg` class only) |

**Encoding caveat (unchanged, = KNOWN 25):** the oracle has **5**
`read_text()` calls without an explicit encoding and the tests make
**37** `text=True` subprocess calls — both assume a UTF-8 locale. True
and harmless on this host; recorded, not "fixed" (it is a KNOWN entry,
and changing it would touch the differential harness).

## What was NOT done

- No test, seed list, mutation range or assertion was modified — the
  shipped fixed-seed `LONG_SEEDS` set *is* the widened run.
- No OPEN item added (zero fuzz failures, zero leaks).
- No code change at all; this item is measurement only.

*Evidence: `/tmp/opencode/rv1_fuzz_long.log` (session log; results
reproduced here), `rv1_af_check6.log`, the 7 `leak_*.err` files (all
0 bytes of sanitizer output).*
