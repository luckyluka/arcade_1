# Gate health: the second (bare) `make check` died in nm — make had deleted `probe_edge.elf`

Date: 2026-12-05. Found by the REVIEW-1 **push gate** — the first run of
the `make check && make check-slow` discipline added in REVIEW-1 item 1.
Post-report surprise, recorded here per AGENTS.md rule 8; the fix is the
companion Makefile change.

## Symptom

`make clean && make check` green (rc=0, 0 warnings), then a **bare**
`make check` on the same tree, 40 s later:

```
test-pad-trace: FAILED — nm failed on programs/build/probe_edge.elf
make[1]: *** [Makefile:509: test-pad-trace] Error 1
make: *** [Makefile:1250: check] Error 2
```

`programs/build/probe_edge.bin` existed (mtime = the green run);
`programs/build/probe_edge.elf` did not.

## Root cause: GNU make deletes intermediates at exit, and does not rebuild them

`probe_edge.elf` was reached only through the implicit chain
`test-pad-trace → probe_edge.bin → (implicit) probe_edge.elf`, so make
treated it as an **intermediate file** and deleted it when the green run
ended. The green gate's own log ends with exactly that:

```
rm programs/build/probe_cmds.bin programs/build/probe_trunc.elf \
   programs/build/probe_sprite4.elf programs/build/probe_tilemap1.elf \
   programs/build/probe_wav.elf programs/build/probe_edge.elf
```

On the next run `probe_edge.bin` is up to date, so make never needs the
chain — and a **missing intermediate prerequisite of an up-to-date target
is not rebuilt**. Toy repro (GNU Make 4.3, same rule shape):

```make
all: build/foo.bin
build/%.elf: src/%.c        # implicit chain, .elf never named
	...
build/%.bin: build/%.elf
	...
```

```
$ make all && rm build/foo.elf && make all
BUILDING ELF build/foo.elf
BUILDING BIN build/foo.bin
rm build/foo.elf            # make's own deletion, end of run
make: Nothing to be done for 'all.'
```

The test then nm's a file that is not there.

## Why every earlier gate passed

Every REVIEW-1 pre-commit gate was `make clean && make check` — a *first*
run: the .elf is built, the test nm's it successfully, make deletes it at
exit, and nobody looks again. The push discipline (`make check &&
make check-slow`) is the first *second* run of the same tree; it is what
exposed this. Coverage of a single green run was never wrong — the bug is
purely in run-to-run repeatability.

## The repo already knew this gotcha — probe_edge was the one miss

* `Makefile:97` — `.SECONDARY: $(GUEST_ELFS)` with the comment *"Keep the
  ELFs (make would otherwise delete them as intermediates); the test reads
  symbols (e.g. counter's address) from them."*
* `test-inspect-commands` lists `probe_cmds.elf` as a prerequisite — the
  comment above it says *"the .elf survives so the test can bound main's
  symbol range"*.

`probe_edge.elf` slipped through because `test-pad-trace` receives it as a
**script argument**, so no Makefile rule ever mentioned the file.

## Fix

`$(GUEST_BUILD)/probe_edge.elf` becomes a prerequisite of `test-pad-trace`
(the same pattern `test-inspect-commands` already uses). Naming a file in a
rule does two things, both verified on a toy Makefile (GNU Make 4.3):

1. it is no longer intermediate → make does **not** delete it at exit;
2. if it is already gone, the next run **rebuilds** it (a missing explicit
   prerequisite forces the remake).

Note: `.SECONDARY` alone would stop the deletion but would **not** repair
an already-missing file — the toy still says `Nothing to be done`. So the
prerequisite is the load-bearing half of the fix.

## What else that run deletes, and why nothing else cares

| deleted at exit | needed by check? |
|---|---|
| `probe_edge.elf` | **yes — the bug** (nm'd by `test-pad-trace`) |
| `probe_cmds.bin` | no — `test-inspect-commands` needs `probe_cmds.arc1` + `probe_cmds.elf`, both named in its rule, both survive |
| `probe_wav.elf` | no — `test-audio-wav` drives `probe_wav.bin` only |
| `probe_trunc.elf`, `probe_sprite4.elf`, `probe_tilemap1.elf` | no — those tests drive the `.bin`s |

Also checked:

* `text_probe.elf` is **not** in make's graph (the `text_probe.bin` recipe
  writes it as a side effect), so it is never deleted — `test-text`'s rand
  histogram keeps its coverage on every run.
* `flip_probe` (`test-art-flip`), `walkdemo`, `asset_demo` are not in
  `CHECK_TARGETS` at all; their missing `.elf`s are first-build state, not
  gate state.
* Every other `.elf` a check test nm's is a `GUEST_PROG`, protected by
  `.SECONDARY: $(GUEST_ELFS)`, or comes from a committed `<name>.syms`
  dump in `tests/roms/`.

## One transient failure on the way (not reproduced, no cause found)

The first attempt of the verification sequence died at 36 s with a
*different*, unrelated error:

```
/bin/sh: 3: build/test_scroll: Permission denied
make[1]: *** [Makefile:926: test-scroll] Error 126
```

`build/test_scroll` had been compiled by that same recipe seconds
earlier and was a valid 0755 x86-64 ELF immediately afterwards. No
concurrent `make` was running (checked `pgrep`, and only this session's
shell directory had recent activity), no test or tool touches that path,
and nothing in the tree does `chmod`. The full three-run sequence below
passed on the next attempt, including a clean run and a bare run of the
same target. Recorded per rule 8: if it recurs, capture the exec with
`strace -f -e trace=execve` on the failing run.

## Verification (2026-12-05, this fix)

- `make clean && make check` — rc=0, 2 m 24 s, 0 warnings
- bare `make check` immediately after (the scenario that failed) —
  rc=0, 2 m 14 s, `test-pad-trace: ok (4 checks, card 4.3)`
- `make check-slow` — rc=0, 2 m 43 s, `golden-slow: neontap ok
  (4000 frames)`, `golden-slow: skydescent ok (6400 frames)`
- `git diff --stat -- tests/golden tests/roms` — empty
