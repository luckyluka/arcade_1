# ARCADE-1 — Roadmap (current)

The binding working rules are in [AGENTS.md](../AGENTS.md) (§The rules).
This file is the forward plan: what is next, in order. The completed waves
and the per-card commit table live in the archive —
[ROADMAP_V4.md](archive/ROADMAP_V4.md) §9.

**Status: Waves 7a, 7 and 8 are done** (cards 4.1–4.9, 7.1–7.8, 8.1–8.3;
the owner's decisions of 2026-10-21 are in ROADMAP_V4 §7, and card 8.3
ends at the owner's Audio-v2 decision). The X1 milestone (ArcForge
variable-size core + language extensions) is merged to main. **Wave 11
(the flyover completion) is in progress — cards 11.0–11.4 and 11.6–11.9
are landed, 11.5 is next; waves 9 and 10 have not started.**
This file was last brought level with the tree at the end of that run
(docs catch-up, after `aef4113`), plus card 11.4 (`feba76d`).

## Wave 11 — FLYOVER: from prototype to publishable game — IN PROGRESS

The owner's call: *"make the flyover game actually be good and complete —
many more ships and game mechanics — publishable. No sound."* It started
as a competent prototype: 2 enemy kinds, twin bolts, 3 lives, a wave
counter, and a demo that dies at wave 7 (score 1200, 3600 frames). Cards
11.1–11.3 and 11.6–11.9 delivered the variety and the decisions (six
enemies, three ships, weapons, pickups, four sections, a boss, an
authored level script, chain scoring) and 11.4 the shell — attract,
pause, game-over summary, hi-score. What is left is **the finish** —
the HUD/README/budget audit (11.5).

**Wave 11 status**

| card | what | status | commit |
|---|---|---|---|
| 11.0 | machine: 4 MiB ROM / 512 KiB RAM (SPEC v0.3) | done | `f3574d8` |
| 11.1 | fleet: six enemy kinds + difficulty curve | done | `4f3a90a` |
| 11.2 | charged B shot, bomb, P/S/B pickups | done | `da9d310` |
| 11.3 | four sections on `wave % 5`, wave-10 boss | done | `f6b8d2f` |
| 11.6 | authored `level.h` script, 10 set pieces, `level_lint.py` | done | `c475fd3` |
| 11.7 | continuous descent, `scroll_v`, ground fade, ALT HUD | done | `5948660` |
| 11.8 | choosable ships, select state, RNG reset | done | `e3c09ca` |
| 11.9 | chain scoring, `score_add`, decay bar | done | `18902b1` |
| 11.4 | the shell: attract, pause, summary, hi-score | done | `feba76d` |
| **11.5** | **the finish: HUD, budget audit, publishable README** | **NEXT** | — |

The card text below is the plan as originally written. Where a done
card mentions **clouds** or **"the 16 banks"**, reality has moved on:
the clouds were removed (`4fb3af4`) and the banks are shared with one
free — see the constraints above and `games/flyover/README.md`.

Unnumbered work that landed inside the wave (all recorded in its own
commit message): `645808e` hull HP + difficulty block + altitude ground
layer; `be37b6c` deterministic combat, authored ground structures
(GST), flak zones; `d35e1ae` GST bug fix, `gst_*` observables and
`struct_smoke.py`; `76cd777`/`fa3d2bf`/`a11cb34`/`aef4113` the SD art
pack and the asset archive; `88178a7` ground-field textures, `0fdde19`
cloud sprites, `4fb3af4` clouds removed again (they looked bad); the
machine's v0.4 compositor (`7125573`) and 32-bit palette (`aee63e3`).

**Standing constraints for every card in this wave**

- **No new sound work** (the owner's call: *"No sound"*). Cards
  11.1–11.3 kept every `sfx()` call untouched. Two later, unnumbered
  commits crossed that line without asking: `645808e` and `be37b6c` add
  **six `sfx()` call sites** on existing tone-sweep recipes (hull hit
  `500,200,14`; structure/ground kills `700,160,14` ×2; an extra
  `1400,120,30` and `900,220,12`). No recipe is new and no card added a
  sound *feature*, but the constraint as written is violated — **the
  owner decides whether those six calls stay or come out.** Cards 11.4
  and 11.5 add no sound either way; Audio-v2 remains card 8.3.
- **Machine changes are recorded, not casual.** This wave began with
  "no `src/` changes"; that premise is now false. Card 11.0 (SPEC v0.3:
  4 MiB ROM / 512 KiB RAM) and the v0.4 compositor + 32-bit XRGB8888
  palette (`7125573`, `aee63e3`) changed `src/`, each with measured
  evidence in its commit message and a finding in
  `docs/experiments/machine-upgrade-compositor.md`. Any further `src/`
  change must name the SPEC version it moves to, re-measure every game's
  `state hash` / `fb hash`, and say so in the commit. **Cards 11.4 and
  11.5 are games-only.**
- **Every card ends green on `make verify G=flyover`** — zero warnings
  (`-Wall -Wextra -Wpedantic`), `level_lint.py`, `struct_smoke.py`,
  smoke exit 0, and a byte-identical double run. One commit per card.
- **All state observable and deterministic** (AGENTS.md rule 5): file-scope
  globals readable by `--vars` (`--var-every N` prints them per frame),
  no wall-clock, no unseeded randomness. The LCG is seeded but unused —
  the game calls `arcade1_rand()` nowhere. The demo must still run to
  completion.
- **Art** only via `prep_art.py` + `archive/tools/arc1_assetc.py` into the
  generated `assets.h` (never hand-edit `assets.h`). Banks are **shared**
  since `fa3d2bf`: 0 player, 1/2 foes, 3 bolt+needle, 4 the seven GST
  ground parts, 5/6 explosions, 7–10 sentry/dart/tank/ace, 11 the three
  pickups, 12 the eight ground-field textures, 14 boss, 15 tree.
  **Bank 13 is free** (the clouds came out in `4fb3af4`) — that one bank
  is all 11.4 and 11.5 have for new art.
- **Budgets are measured, not guessed.** Baseline at `aef4113` (before
  11.4), `arcade1 inspect` over a 600-frame inputless run (the card
  convention — title screen): `ROM_USED 70772/4194304`,
  `VIDEO_PIXELS_WRITTEN 159865`, `INSTRET_FRAME 5123`, `STRAY 0`,
  `VIDEO_OOB_DRAWS 0`, `VIDEO_COLOR_TRUNC 0`. With
  `--input demo_input.txt` the flight frames were cheaper on pixels
  (≤ 144 145 = 1.11 screens) and dearer on instructions (`INSTRET_FRAME`
  5 619 at f1800, 6 368 at f3600, 8 232 worst sampled at f600).
  **After 11.4 (`feba76d`; `inspect` reports the last frame):** the
  inputless 600-frame run is `ROM_USED 71780/4194304`, `164385` px,
  `INSTRET_FRAME 12024` — the title got heavier because it now simulates
  a full flight instead of idling — and the whole 6401-frame demo is
  `164458` px / `INSTRET_FRAME 9679`, with `--bench` giving
  `WORK_PX_MAX 201603` and `WORK_INST_MAX 12461` over the same run, and
  `STRAY` / `VIDEO_OOB_DRAWS` / `VIDEO_COLOR_TRUNC` all `0`. The binding
  pixel ceiling is still `docs/DEVICE_BUDGET.md`'s 336 960 px/frame (2.6
  screens, the measured worst a guest can paint): a card that crosses it
  must say so and justify it. Each card records its own `arcade1 inspect`
  line in the commit message.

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

### Card 11.4 — the shell: attract mode, pause, game-over summary, hi-score — **NEXT**

- **Files**: `games/flyover/flyover.c`, `games/flyover/README.md`,
  `games/flyover/demo_input.txt`, new `games/flyover/gen_attract.py`
  writing a generated `attract.h` (event table — generated, never
  hand-edited, same rule as `assets.h`).
- **Title → attract**: title screen plays back a scripted demo flight
  (the existing demo input, replayed from frame 0) behind the logo;
  START begins, any fire button skips in.
  **Note:** `demo_input.txt` presses START **eight times mid-flight**
  (f1601, f1605, f1811, f2151, f2201, f2251, f2301, f2351 — all
  measured `state 1`). Under this card those become pause toggles, so
  the script has to be re-cut as part of it. Two measured facts the
  re-cut must fix: (a) the demo **no longer reaches game over** —
  `arcade1 inspect --frames 4200 --input demo_input.txt` ends at
  `state 1, score 2800, lives 2, wave 3`, stalling once the input stops
  at f2400; (b) `make verify` only runs the CLI's default 600 frames,
  so everything the demo does after f600 is ungated — the card should
  add a full-length (2400-frame) determinism run to the gate.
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
- **Also in this card**: the stale comments in `flyover.c` — the header
  prose about clouds and "no dice beyond the LCG", `c_haze` in
  `init_world`'s comment, "every bank is full after card 11.3" — all
  say things the code no longer does, and `PLAYER_HP` is a `#define`
  nothing reads. Fix the comments, drop or use the define.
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
