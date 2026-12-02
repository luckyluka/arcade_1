# The crash latch that outlived its command (M5.2)

Found while building `arcforge mcp` (M5.2): one `tools/call` failure
poisoned every later call in the same server process.

## What happened

`tests/test_m52_mcp.py` pins every `tools/call` payload byte-for-byte
against the CLI's stdout. One vector failed and only that one:

```
golden __absent__.json   -> rc 1, empty stdout   (correct: "unreadable file")
patch base patch_ok_mixed -> 290 B, isError false (correct)
patch base patch_test_fail-> ""    , isError true (WRONG: want the 283 B report)
```

The session's stderr said why: after the correct
`arcforge: golden: unreadable file` note, the patch call printed

```
arcforge: out of memory
```

— from `emit_status(NULL)`, i.e. `af_report()` had returned NULL on a
machine with memory to spare.

## The mechanism, measured

`c/validate.c` keeps the oracle's traceback latch in two file-scope
statics:

```c
static int g_crash;        /* set => the oracle would traceback */
static char g_why[128];
```

`crash("unreadable file")` sets `g_crash = 1`. **Nothing clears it**
except two entry points that reset on arrival (`run_validate` for
`validate`, `af_asset_docs_run` for golden/test/sweep). Every other
helper only *tests* it — `if (g_crash) return NULL;` — and `af_report`
is one of them, so once set, report building fails for the rest of the
process.

In the standalone CLI this can never be observed: the oracle is one
process per command, and so is the C binary — the process exits with the
latch set. `arcforge mcp` is the first mode that runs many commands in
one process, so the latch became cross-command state.

Bisecting the session pinned the trigger exactly: any session containing
a command that ends in a traceback (`golden`/`validate`/`test` on a
missing file) fails the next report-producing call that does *not* reset
(`patch`); sessions without it pass. `schema.c`'s `s_oom` and
`raster.c`'s `g_why` were checked too — both reset at their top-level
entries, so `g_crash` was the only latch at large.

## The fix

`af_state_reset()` (validate.c) clears `g_crash`/`g_why`, and
`af_cli_run()` calls it before dispatch — one command = one fresh
latch, exactly the oracle's process model. Standalone behaviour is
bit-identical (a fresh process already starts with the latch clear), so
the oracle needs no counterpart; only the new multi-command mode
changes.

Verified: the failing vector now returns its 283 B report, the full
35-message session is byte-identical to the CLI's stdout, twice-run
deterministic, and byte-identical under `arcforge_san`
(`detect_leaks=1`).
