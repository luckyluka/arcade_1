# ARCADE-1

A fictional 16-bit console and everything around it: the machine, its
Libretro emulator core, the guest SDK, and the tools that build and test
games on it. Everything is deterministic — same inputs, same hashes.

## What is the machine?

A RISC-V (RV32IM) console: 480×270 @ 60 fps video, 48 kHz audio, 4 MiB
ROM / 512 KiB RAM / 4 KiB MMIO. The contract — memory map, devices, frame
protocol, determinism — is [docs/SPEC.md](docs/SPEC.md); why it is designed
that way is [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md). When a document
and the CLI disagree, `arcade1 info` is right.

## What is ArcForge?

A bounded visual language an AI can program, plus a deterministic compiler
that turns strict semantic JSON into pixel-art assets for ARCADE-1 —
archetypes, recipes, styles, `.px` fragments, golden-tested pixels. It is
a first-class subsystem under [arcforge/](arcforge/README.md), with its own
[docs](arcforge/docs/) and [roadmap](arcforge/docs/ROADMAP.md).

## Build, run, test

```sh
make                 # build arcade1_libretro.so (desktop x86-64 Linux)
make android         # cross-build the same core for Android (NDK)
make cli             # build build/arcade1 (run/build/test/capture/inspect/info)

make game G=flyover     # build games/flyover/flyover.arc1
make live G=flyover     # play in an SDL3 window
make verify G=flyover   # lint + -Wall/-Wextra/-Wpedantic + smoke + determinism
```

See [AGENTS.md](AGENTS.md) for the active game and SDK workflow. Run
`make test-project` for the project-store host and guest round-trip tests.

## Build a game

Start at [docs/GAME_DEV_GUIDE.md](docs/GAME_DEV_GUIDE.md): write a
freestanding C guest under `games/<name>/` (`#include "arcade1.h"`,
`main()` + frame loop), `build/arcade1 build game.c game.arc1`, then
script a session and lock it with `make verify G=<name>`. The guest API
is [docs/CHEATSHEET.md](docs/CHEATSHEET.md); the CLI is
[docs/SDK.md](docs/SDK.md). Art assets go through `spritegen/` (and
`arcforge/` for the bounded vocabulary).

## Where things live

| path | what |
|---|---|
| `games/` | the games — currently `games/flyover/` |
| `spritegen/` | the art pipeline (`out/`, `silhouettes/`, prep scripts) |
| `src/` | machine (`arcade1/`), guest SDK (`sdk/`), CLI (`cli/`), Libretro adapter (`libretro/`) |
| `tools/` | active asset compiler and host utilities |
| `arcforge/` | ArcForge: spec, reference compiler, registry, its own docs |
| `docs/` | current documentation (below) |

## Documentation map

Canonical, in authority order — read the [AGENTS.md](AGENTS.md) rules
before changing anything:

1. [docs/SPEC.md](docs/SPEC.md) — the machine contract
2. [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — why the machine is this way
3. [docs/SDK.md](docs/SDK.md) — the developer CLI
4. [docs/GAME_DEV_GUIDE.md](docs/GAME_DEV_GUIDE.md) — how to create games
5. [docs/CHEATSHEET.md](docs/CHEATSHEET.md) — quick guest API reference
6. [docs/AMBIENT_WORLD.md](docs/AMBIENT_WORLD.md) — deterministic ambient-world generation
7. `arcforge/docs/` — how assets are authored (ArcForge)
8. [docs/ROADMAP.md](docs/ROADMAP.md) — what comes next
9. [docs/PROGRESS.md](docs/PROGRESS.md) — where the project is now
10. [docs/experiments/](docs/experiments/) — what was explored and learned
11. [docs/archive/](docs/archive/) — historical material (never supersedes
    the docs above)

## What is experimental?

[docs/experiments/](docs/experiments/) holds findings: measurements,
retractions, round reports. Ideas that are not yet planned work live in
[docs/FUTURE_IDEAS.md](docs/FUTURE_IDEAS.md).
