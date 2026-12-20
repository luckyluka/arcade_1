# ARCADE-1 — Roadmap (current)

The binding working rules are in [AGENTS.md](../AGENTS.md) (§The rules).
This file is the forward plan: what is next, in order. The completed waves
and the per-card commit table live in the archive —
[ROADMAP_V4.md](archive/ROADMAP_V4.md) §9.

**Status: Waves 7a, 7 and 8 are done** (cards 4.1–4.9, 7.1–7.8, 8.1–8.3;
the owner's decisions of 2026-10-21 are in ROADMAP_V4 §7, and card 8.3
ends at the owner's Audio-v2 decision). The X1 milestone (ArcForge
variable-size core + language extensions) is merged to main. **Wave 11
(the flyover completion) is in progress; waves 9 and 10 have not started.**

## Wave 11 — FLYOVER: from prototype to publishable game — IN PROGRESS

The owner's call: *"make the flyover game actually be good and complete —
many more ships and game mechanics — publishable. No sound."* Today
flyover is a competent prototype: 2 enemy kinds, twin bolts, 3 lives, a
wave counter, and a demo that dies at wave 7 (score 1200, 3600 frames).
What it lacks is variety, decisions, a payoff, and a shell.

**Standing constraints for every card in this wave**

- **No sound.** Existing `sfx()` calls stay untouched; no new ones.
  Audio-v2 remains the owner's separate decision (card 8.3).
- **No `src/` changes.** The machine is frozen; this wave is games-only
  (AGENTS.md rule 1). If a card appears to need a machine change, stop
  and report instead.
- **Every card ends green on `make verify G=flyover`** — zero warnings
  (`-Wall -Wextra -Wpedantic`), smoke exit 0, and a byte-identical double
  run. One commit per card.
- **All state observable and deterministic** (AGENTS.md rule 5): file-scope
  globals readable by `--vars`, `arcade1_rand` LCG only, no wall-clock.
  The demo must still run to completion.
- **Art** only via `prep_art.py` + `archive/tools/arc1_assetc.py` into the
  generated `assets.h` (never hand-edit `assets.h`). Every new sprite
  costs ROM and palette: the 16 banks are 0–6 in use at the wave's
  start (0–10 after card 11.1).
- **Budgets are measured, not guessed.** Baseline at the end of the cloud
  fix, measured by `arcade1 inspect` (600 inputless frames — the title
  screen, not gameplay; `test`/`inspect` run without input):
  `ROM_USED 40524/262144`,
  `VIDEO_PIXELS_WRITTEN 292020` (≈2.25 screens/frame — the binding
  budget, `docs/DEVICE_BUDGET.md`), `INSTRET_MAX 5656` of the 1 000 000
  cap, `STRAY 0`, `VIDEO_OOB_DRAWS 0`, `VIDEO_COLOR_TRUNC 0`. Each card
  records its own `arcade1 inspect` line in the commit message; if a card
  pushes pixels past ~2.6 screens/frame (Petal Blade's measured worst),
  it must say so and justify it.

### Card 11.1 — fleet: four more ships, and a difficulty curve

- **Files**: `games/flyover/flyover.c`, `games/flyover/prep_art.py`
  (extend the source list), `games/flyover/assets.json` + generated
  `assets.h`, new art under `spritegen/out/ships/cutouts/`.
- **Content**: 6 enemy kinds total, all with distinct silhouettes from
  the 100 cutouts available: keep diver (hp1/100) and weaver (hp2/250);
  add **sentry** (hovers, fires aimed needles, hp3), **dart** (fast
  strafer, hp1, high score), **tank** (slow, hp5, sprays), and **ace**
  (mirrors the player's x, fires twin bolts, hp4 — the "rival" ship).
  Each kind gets its own spawn pattern, speed, score value, and a
  readable tell before it fires.
- **Difficulty**: wave N composes the fleet from a deterministic table
  (which kinds, how many, entry delay) rather than "more divers";
  spawn rate and enemy speed scale with `wave`, capped so wave 1 stays
  gentle and the demo's wave 7 stays survivable-but-tense. Cap enemies
  at the existing `FOE_MAX 16` — do not raise it.
- **Acceptance**: `make verify G=flyover` green; `--vars` shows a fleet
  mix changing by wave; `arcade1 inspect` STRAY 0 / OOB 0; ROM and pixel
  counts recorded in the commit; demo run still terminates in state 2.
- **Size**: M — 6 kinds × (struct fields + spawn + draw) + art entries.

### Card 11.2 — weapons and pickups: B, bomb, shield, power-ups

- **Files**: `games/flyover/flyover.c`, `prep_art.py`, `assets.*`.
- **B button = the second fire button** (`BTN_B 0x20` is currently
  unused): a **charged shot** — hold to charge (0.5 s), release a heavier
  bolt with a longer cooldown. Gives the pad a reason to exist.
- **Bomb**: one-screen clear of enemy shots + damage to every foe, earned
  every 3000 points (counter shown in the HUD). `BTN_SELECT` or a second
  B-tap — decide by what plays better, record the choice in the README.
- **Pickups**: foes drop, deterministic on death — **P** (power: bolt →
  twin-plus spread, 3 levels), **S** (shield: absorbs one hit, visual
  ring), **B** (bomb charge). Drift down with the world (1 px/frame
  faster than ground, same rule as the clouds), collected by touch.
  Art: the `orb_*_strip.png` projectiles already exist in 4 colours —
  reuse them, 4 banks or fewer.
- **Acceptance**: `make verify` green; every mechanic observable via
  `--vars` (add `power`, `shield`, `bombs` to the lock); demo input
  exercises A/B; STRAY 0; inspect budgets recorded.
- **Size**: L — charge state machine, pickup array, drop table, HUD.

### Card 11.3 — sections: sky, farms, forest, storm — and a boss

- **Files**: `games/flyover/flyover.c`, `prep_art.py`, `assets.*`.
- **Four biomes** the world scrolls through, one per 5 waves: sky
  (current), farmland (existing forest/terrain tiles), forest
  (`spritegen/out/terrain/forest_00..03`), stratosphere
  (`spritegen/out/bg/sky_stratosphere.png`). Each biome changes the
  ground strip, the cloud set, and the palette bank — all art already
  exists in `spritegen/out/`.
- **Boss every 10 waves**: a large multi-hit ship (hp scales with wave)
  that enters from the top, patterns a telegraphed shot arc, and
  rewards a big score. Reuse a big cutout (`spritegen/out/ships/cutouts/`)
  at 2× scale or the `boom_big` strip for its death.
- **Section transitions** are deterministic on `wave % 5` — no timers,
  no randomness beyond the LCG.
- **Acceptance**: `make verify` green; the demo crosses at least one
  biome boundary and (with a longer `--frames`) reaches the wave-10 boss;
  inspect budgets recorded; no pixel count above the 2.6-screen ceiling
  without a written justification.
- **Size**: L — biome table, boss state machine, one boss AI.

### Card 11.4 — the shell: attract mode, pause, game-over summary, hi-score

- **Files**: `games/flyover/flyover.c`, `games/flyover/README.md`,
  `games/flyover/demo_input.txt`.
- **Title → attract**: title screen plays back a scripted demo flight
  (the existing demo input, replayed from frame 0) behind the logo;
  START begins, any fire button skips in.
- **Pause**: START during flight freezes the world and shows a PAUSED
  banner; START resumes. State must be a file-scope global so `--vars`
  can prove it.
- **Game over**: a summary screen — score, waves reached, kills,
  accuracy (`shots` vs `hits_taken`), and **hi-score**. There is **no
  persistence API** (RAM is volatile, `src/arcade1/memory.c`), so the
  hi-score lives for the session only; say so plainly on screen
  ("BEST 1200 — this session") and in the README rather than implying a
  save.
- **Acceptance**: `make verify` green; `--vars` captures `state`,
  `hi_score`, and the pause state; the demo reaches game-over and the
  summary renders; determinism holds with the attract playback.
- **Size**: M — three screens, one input-mode state machine.

### Card 11.5 — the finish: HUD polish, budget audit, publishable README

- **Files**: `games/flyover/README.md`, `games/flyover/flyover.c`
  (HUD only), `docs/` if a finding lands.
- **HUD**: score, hi-score, lives, wave, bombs, power/shield icons —
  all in one band, no flicker, drawn after the world (existing order).
  Verify no HUD pixel is clipped at 480×270.
- **Budget audit**: one `arcade1 inspect` + `--bench` capture for the
  worst frame of a full demo run; publish the table (ROM, pixels/frame,
  INSTRET, STRAY, OOB, TRUNC) in the README. If anything is over the
  measured ceilings, fix it here, not later.
- **README**: the publishable page — what the game is, controls
  (arrows/WASD, Z=A, X=B, Enter=START), the six ships with their tells,
  the pickups, the biome/boss cadence, the no-save note, and the build /
  run / verify commands.
- **Acceptance**: `make verify G=flyover` green with the final hashes
  recorded; README matches the game (every ship, pickup and key
  documented is really there); `arcade1 inspect` table committed.
- **Size**: S — polish and documentation.

## Wave 9 — freeze-readiness dossier (no machine changes) — NOT STARTED

From [ROADMAP_V4.md](archive/ROADMAP_V4.md) §6:

- `docs/experiments/freeze-dossier.md`: one table of every machine-level
  question seen so far (cap contract, work budget with the 480x270 numbers
  from card 4.8, memory sizes, audio v2, resolution), with: evidence,
  decision needed, options, recommendation, who decides. The agent
  recommends; the owner decides.
- Games in evidence by then: Breakout, Tetris, Platformer, Asteroid Run,
  Flappy, Petal Blade (+ the clean-room art game). If fewer than three
  genres show a need, say so.

## Wave 10 — ARCADE-1 on FPGA — NOT STARTED (prerequisite: Wave 9)

From [ROADMAP_V4.md](archive/ROADMAP_V4.md) §10 (added 2026-11-09). The
RTL implements the *frozen* machine, so Wave 9's decisions (cap contract,
work budget, Audio v2) are inputs to this wave, not things to rediscover
in HDL.

Rules for every card here:

- **The C VM stays the reference.** `src/arcade1/` does not change; the
  RTL must match it, byte for byte, through the goldens.
- **RTL lives in `fpga/` — never in `src/`, never linked into the CLI.**
  FPGA targets are run **by hand**, never added to `make check`.
- **The HDL simulator (iverilog or verilator) is a new host dependency**,
  to be installed by the owner before card 10.1 — this box has no HDL
  tools today.
- Sizes come from `docs/experiments/hd-fpga-estimates.md` (estimated,
  never built): at 480x270 the framebuffer is **2.074 Mbit** (fits a
  4 Mbit BRAM, single-buffered); the worst measured frame writes
  336,078 px → **20.2 Mpx/s → 20.2 MHz at 1 px/clk**, a conservative
  design point with the whole video path in BRAM.

| card | what | acceptance (by hand, never in `make check`) | size |
|---|---|---|---|
| 10.1 | simulation harness + RV32IM core in `fpga/sim/` | 3 golden sessions × 60 frames run in the simulator with their state `hash=` lines matching the golden files; new `make test-fpga` | ~2 days (after the simulator install) |
| 10.2 | the video engine, pixel-exact + scan-out + audio | **all 17 game goldens** match in full (`hash=` and `fb=` lines), and a probe session's WAV is byte-identical to `arcade1 run --audio` | ~3 days |
| 10.3 | the board top (owner's hardware) | ≥600 frames of ≥3 goldens matched over UART, a visible 480x270@60 picture, the 440 Hz beep audible, write-up in `docs/experiments/fpga-port.md` | ~3–5 days + bring-up |

Owner prerequisites (blocking): for 10.1, the HDL simulator; for 10.3,
the exact board + FPGA part number, video path (VGA / HDMI / PMOD),
on-board memory (BRAM vs SDRAM), and the toolchain (vendor vs
yosys+nextpnr).

## ArcForge — its own roadmap

ArcForge is a first-class subsystem with its own plan:
[arcforge/docs/ROADMAP.md](../arcforge/docs/ROADMAP.md). Done and merged:
M0 (spec + executable reference implementation), X0/X1 (variable-size
core + language extensions), X2 (hero archetypes — Gate G1x scored
FAILED on the rubric, the `.px` fallback delivered, v2.1 stays unfrozen)
and M4 (the C compiler — `build/arcforge` is the shipped tool, AGENTS
rule 8 flipped at M4.3). Next per that file: M5 (AI tool interface —
`patch`, MCP server, vision loop, skill packaging, and the asset
generator in C). Its rule: no wave starts before the previous gate is
met.

## After this

New ideas that are not yet cards go to [FUTURE_IDEAS.md](FUTURE_IDEAS.md),
not to this file. Historical roadmaps (V3, V4, the creation flow) are in
[archive/](archive/); what has already shipped is in
[PROGRESS.md](PROGRESS.md).
