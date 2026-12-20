# AGENTS.md — how to work in this repository

ARCADE-1 is a fictional 16-bit console: a RISC-V (RV32IM) machine, its
emulator, the guest SDK, and the games built for it.
This file is the map: what to read, what to trust, and the rules.

**Scope: we make games in `games/`.** The old suite — `tests/`, `tools/`,
`programs/`, `art/` — is retired into `archive/` and is not run any more.
There is no `make check`.

## Reading order

1. **[GAME_DEV_GUIDE.md](docs/GAME_DEV_GUIDE.md)** — workflow: build, run, test. Start here.
2. **[CHEATSHEET.md](docs/CHEATSHEET.md)** — guest API: commands, formats, coordinate spaces, the traps.
3. **[SDK.md](docs/SDK.md)** — the `arcade1` CLI: run, build, test, inspect, info; input-script formats.
4. **[SPEC.md](docs/SPEC.md)** — machine contract: memory map, devices, determinism, frame protocol.
5. **[PROGRESS.md](docs/PROGRESS.md)** — what is done; **[ROADMAP.md](docs/ROADMAP.md)** — next (§0 binds).

Where those documents describe goldens, `make test-*`, `tests/` or
`tools/`, they are describing the retired suite in `archive/`. They remain
useful as reference; they are not instructions to run.

## The trust rule

> **If a brief, a tutorial, a README or a model disagrees with
> `arcade1 info`, `arcade1 info` is right.**

`arcade1 info` prints the machine's constants from the same macros the VM is
compiled with — screen size, memory map, instruction cap, tick rate, SDK
headers. Documents drift; the CLI does not.

## Where things live

| path | what |
|---|---|
| `games/` | **the games** — the only thing built and changed here |
| `spritegen/` | the art pipeline: the scripts, their `out/` and `silhouettes/` |
| `src/arcade1/`, `src/libretro/` | the machine and its Libretro adapter |
| `arcforge/` | the asset language: spec, reference compiler, registry, docs |
| `docs/` | current docs; `docs/experiments/` findings; `docs/archive/` history |
| `archive/` | the retired suite: `tests/`, `tools/`, `programs/`, `art/` — read, do not run |
| `build/arcade1` | the prebuilt CLI (gitignored; source is `archive/tools/arcade1.c`) |

## The rules

1. **Games in `games/`.** A change that is not about a game, the art
   pipeline or the machine does not belong in a commit here.
2. **One commit = one change.** The message says what and why.
3. **Run the acceptance commands and read the output.** "Looks right" is
   not done; paste the key output lines into the report.
4. **Before every commit the game builds with zero warnings** under
   `-Wall -Wextra -Wpedantic` (see Verifying — the guest build itself
   enables no warnings, so a silent build proves nothing).
5. **Determinism.** Two identical sessions produce byte-identical output.
   A game's observable state must be a **file-scope global** (the tools
   read it by name) and everything **deterministic** — no wall-clock, no
   unseeded randomness.
6. **Dependencies:** host `cc` and `python3` **stdlib only**.
7. **No machine behaviour changes** without saying so: `src/` changes the
   hashes of every game. If a change needs more, stop and report.
8. **A premise may be wrong.** If a measurement contradicts it, stop,
   write `docs/experiments/<topic>.md`, report.
9. **Findings are deliverables.** Surprises go to `docs/experiments/` in
   the same commit as the fix.
10. **Stop after each wave** and report: what was done, the acceptance
    output, surprises, what was not done.
11. **Scope guard.** New ideas go to `docs/FUTURE_IDEAS.md`, not the change.
12. **Byte-determinism** for every generator, converter and encoder: no
    wall-clock, no unseeded randomness, no dict-order dependence, sorted
    iteration.
13. **Push only when asked.**

## Verifying — per game (this replaces `make check`)

```sh
G=games/flyover            # or any game in games/

# 1. build: exit 0
build/arcade1 build $G/flyover.c $G/flyover.arc1

#  2. warning pass — the guest build enables no -W flags, so do this:
riscv64-unknown-elf-gcc -march=rv32im -mabi=ilp32 -Os -ffreestanding \
  -nostdlib -nostartfiles -msmall-data-limit=0 -Wall -Wextra -Wpedantic \
  -fsyntax-only -Iarchive/programs -I$G $G/flyover.c      # expect: no output

#  3. smoke run: exit 0, 600 frames
build/arcade1 test $G/flyover.arc1

#  4. determinism: run twice, the two files must be identical
build/arcade1 run $G/flyover.arc1 --input $G/demo_input.txt \
    --vars state,score,lives,kills,wave,px,py > /tmp/a.txt   # then diff

# 5. play it: SDL3 window — arrows/WASD d-pad, Z = A, X = B,
#    Enter = START, R/Esc = quit
build/arcade1 run $G/flyover.arc1 --live
```

`build/arcade1` is prebuilt and gitignored; if it is missing, rebuild it
from `archive/tools/arcade1.c` plus `src/arcade1/*.c` (the Makefile's
CLI rule still points at the retired `tools/` and `tests/` paths).
