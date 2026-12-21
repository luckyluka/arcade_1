# ARCADE-1 — Progress

What is done and how to verify it. The full historical log — every
milestone in detail, every measurement, every `make check` wall-time row —
is [archive/PROGRESS_LOG.md](archive/PROGRESS_LOG.md). This file is the
condensed current view.

## Status summary

| phase | what | status |
|---|---|---|
| M01–M14 | the machine: Libretro skeleton, video, input, audio, memory, RV32IM, MMIO, timer, devices, gfx API | COMPLETE |
| M15–M22 | Breakout, RV32M, `.arc1` format, Tetris, sprite/tilemap/scroll engines, Platformer | COMPLETE |
| M23–M24 | architecture review → **SPEC.md v0.1** (the machine contract) | COMPLETE |
| M25–M27 | machine v0.2: 480×270 screen, memory map (256 KiB ROM / 64 KiB RAM), colour (palette + SPRITE4/TILEMAP4) | COMPLETE |
| M28 | AI SDK v0.1 — headless `arcade1 run`, scripted input, per-frame hashes, `build/test/golden/inspect/info`, record/replay, named variables | COMPLETE |
| M29 | the fresh-agent SDK round ("Breakout-lite") and its doc-gap findings — `docs/m29/` | landed (record) |
| Wave 7a/7/8 | fixes + hygiene, the AI art pipeline, audio observability (cards 4.1–4.9, 7.1–7.8, 8.1–8.3) | COMPLETE — see [ROADMAP.md](ROADMAP.md) |
| ArcForge | M0 (spec + reference implementation), X0 (variable-size core), X1 (language extensions), X2 (hero wave: `humanoid_side`, `platformer_24`, six recipes, one-file hero `small`/`big`/`fire`) | X2 landed — exit criteria green; Gate G1x (blind rubric) is the owner's call — see [../arcforge/docs/ROADMAP.md](../arcforge/docs/ROADMAP.md) |
| ArcForge S1 | shaded look: 5-tone ramps, `ramp.*` shaded fills, `capsule`, joint `rotate`; `shaded_15` + `knight_front` | landed — language extension outside the X roadmap, see [../arcforge/docs/LANGUAGE.md](../arcforge/docs/LANGUAGE.md) |
| Wave 9 | freeze-readiness dossier | NOT STARTED |
| Wave 10 | ARCADE-1 on FPGA (RTL + board) | NOT STARTED |

## Shipped games

Active development is in `games/` (currently `games/flyover/`). The
earlier **17 committed ROMs** (`tests/roms/*.arc1`) and **18 golden
session files** (`tests/golden/*.txt`) — Breakout, Tetris, Platformer,
Asteroid Run, Flappy, Petal Blade, TEMPEST, Brickstorm, Sky Descent, Neon
Tap, m29game, and demo sessions — were retired into `archive/` when the
repo moved to the `games/`-only workflow ([../AGENTS.md](../AGENTS.md)).

## Verification

```
make                  # build arcade1_libretro.so (desktop, x86-64 Linux)
make android          # cross-build the same core for Android (NDK)
make cli              # build build/arcade1
make verify G=flyover # lint + rv32im warnings + 600-frame smoke + determinism + GST smoke
```

All builds use `-Wall -Wextra` (`-Wpedantic` for guest code) and must
stay warning-free.

### Historical `make check` wall time (retired suite)

**Budget: 500 s** (owner's decision 2026-10-26; raised from 300 s, before
that 120 s). If a new test would push the total over, **report it before
adding the test**. Recent measurements (full table in the archive log):

| date | what | `make clean && make check` |
|---|---|---|
| 2026-12-02 | ArcForge CLEANUP-1 (arcforge tests only + root slow-lane split: neontap/skydescent → `make check-slow`) | 331.8 s — **inside the 500 s budget**, rc=0, zero warnings; the pre-split gate measured 513.8 s/507.2 s on the loaded desktop (load ~2.7) with neontap (132 s) + skydescent (53 s) at 85 % of `test-golden`, so those two moved to the slow lane: `make check-slow` 186.6 s, both match; `golden-update` still covers all 17 |
| 2026-11-30 | ArcForge M5.1 (`patch`; root suite unchanged — arcforge is a separate gate) | 454 s — idle desktop, **inside the 500 s budget**, rc=0, zero warnings |
| 2026-11-30 | M5 roadmap draft (docs only; no test added) | 759.97 s — loaded desktop (load avg 3.5); the suite is line-identical to the 434 s idle run of the same tests (M4.3), so this is the starved-box pattern again; rc=0, zero warnings |
| 2026-11-14 | the repository cleanup (146 file moves + path fixes; no code, no test changes) | 456.61 s — **inside the 500 s budget**, rc=0, zero warnings |
| 2026-11-13 | X1 commit 1 (arcforge schemas/oracle/fixtures; no root test, no root code) | 599.87 s — over the line on the loaded evening desktop (load avg 2.8), same starved-box pattern; rc=0, zero warnings |
| 2026-11-09 | Wave 10 roadmap card (docs only) | 479 s — inside the budget |
| 2026-11-07 | Audio-v2 decision brief (docs only) | 509 s — loaded desktop (load avg 2.2–2.5) |
| 2026-11-06 | WAV dump (card 8.1; new test ~4 s) | 443 s — 57 s of headroom |

The suite itself is stable; the over-500 s rows are machine load, not
suite growth (the A/B rows in the archive log carry the evidence: the same
HEAD measured 631 s loaded against a 443 s idle baseline).

## Known limitations

Display is 480×270 @ 60 fps (guests still draw in the top-left 320×240
region), 48 kHz audio; the M extension is interpreter-only; FENCE/ECALL/
EBREAK execute as NOP; no save states. The full list, with the reasoning,
is in [archive/PROGRESS_LOG.md](archive/PROGRESS_LOG.md) §Known
limitations.

## Notes for whoever picks this up

The working rules live in [../AGENTS.md](../AGENTS.md); the forward plan
is [ROADMAP.md](ROADMAP.md); uncommitted ideas are in
[FUTURE_IDEAS.md](FUTURE_IDEAS.md). Every milestone was verified by a
deterministic test harness plus a live RetroArch load — re-run
`make test-*` after any change.
