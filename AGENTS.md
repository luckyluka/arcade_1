# AGENTS.md — how to work in this repository

ARCADE-1 is a fictional 16-bit console: a RISC-V (RV32IM) machine, its
emulator, the guest SDK, and the games built for it.
This file is the map: what to read, what to trust, and the rules.

**Active scope:** games live in `games/`, the guest SDK in `src/sdk/`,
host tools in `tools/`, and active project-store tests in `tests/project/`.
There is no root `archive/` tree and no `make check` target.

## Reading order

1. **[GAME_DEV_GUIDE.md](docs/GAME_DEV_GUIDE.md)** — workflow: build, run, test. Start here.
2. **[CHEATSHEET.md](docs/CHEATSHEET.md)** — guest API: commands, formats, coordinate spaces, the traps.
3. **[SDK.md](docs/SDK.md)** — the `arcade1` CLI: run, build, test, inspect, info; input-script formats.
4. **[SPEC.md](docs/SPEC.md)** — machine contract: memory map, devices, determinism, frame protocol.
5. **[PROGRESS.md](docs/PROGRESS.md)** — what is done; **[ROADMAP.md](docs/ROADMAP.md)** — next (§0 binds).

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
| `src/sdk/` | guest runtime, linker script, and public guest headers |
| `spritegen/` | the art pipeline: the scripts, their `out/` and `silhouettes/` |
| `src/arcade1/`, `src/libretro/` | the machine and its Libretro adapter |
| `src/cli/` | developer CLI; its embedded SDK is generated from `src/sdk/` |
| `tools/` | active host-side asset and development tools |
| `tests/project/` | active host and guest project-store integration tests |
| `arcforge/` | the asset language: spec, reference compiler, registry, docs |
| `docs/` | current docs; `docs/experiments/` findings; `docs/archive/` history |
| `build/arcade1` | generated developer CLI (gitignored; source is `src/cli/arcade1.c`) |

## The rules

1. **Keep changes in the owning active subsystem:** games in `games/`, guest
   API/runtime files in `src/sdk/`, machine code in `src/arcade1/`, and host
   tools/tests in their active directories.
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
   -fsyntax-only -Isrc/sdk -I$G $G/flyover.c               # expect: no output

#  3. smoke run: exit 0, 600 frames
build/arcade1 test $G/flyover.arc1

#  4. determinism: run twice, the two files must be identical
build/arcade1 run $G/flyover.arc1 --input $G/demo_input.txt \
    --vars state,score,lives,kills,wave,px,py > /tmp/a.txt   # then diff

# 5. play it: SDL3 window — arrows/WASD d-pad, Z = A, X = B,
#    Enter = START, R/Esc = quit
build/arcade1 run $G/flyover.arc1 --live
```

`build/arcade1` is generated and gitignored; if it is missing, run `make cli`.
