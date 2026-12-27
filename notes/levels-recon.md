# FLYOVER: Levels, Waves, Enemies, Bullets, and Bosses — Recon (Step 0)

Verified against `games/flyover/flyover.c` (3425 lines) and `games/flyover/level.h` (145 lines).
Screen is `960x540` with `HUD_H = 32` (`games/flyover/flyover.c:124-126`).

---

## 1. Spawn timing: distance vs. frames

- **Primary authored script (`level_step`, `flyover.c:1747-1785`):** Keyed to **distance (`dist`)**. Each flying frame advances `dist += DIST_STEP` (`DIST_STEP = 2` px/frame, `flyover.c:164, 2846`). While `ev_i < LEVEL_N && level[ev_i].at <= dist`, events execute in order.
- **Hold / wait:** `EV_BOSS` (`flyover.c:1765-1770`) and `EV_WAIT_CLEAR` (`flyover.c:1771-1776`) set `wait_clear = 1`, halting `ev_i` until `enemies == 0`.
- **Legacy timer director (`filler_on`, `flyover.c:1185, 2930-2936`):** Gated off by default (`filler_on[4] = { 0, 0, 0, 0 }`). When enabled, `spawn_timer` counts down in **frames**: `FIRST_WAVE_T = 180`, `SPAWN_START = 260`, `SPAWN_STEP = 12` per wave, floor `SPAWN_MIN = 100` (`flyover.c:145-148`), calling `spawn_wave()` (`flyover.c:1996-2035`).

---

## 2. Scroll speed and altitude (`profile[]` and `scroll_v`)

- **Altitude curve (`profile[]`, `flyover.c:395-419`):** Seven `(dist, alt)` keyframes from `(0, 1000)` (stratosphere) to `(31200, 0)` (treetops), linearly interpolated in integer math (`alt_at(dist)`).
- **Biome mapping (`alt_biome_tab[]`, `flyover.c:422-436`):** `alt >= 750` -> `3` (stratosphere), `>= 450` -> `0` (sky), `>= 200` -> `1` (farmland), `< 200` -> `2` (forest).
- **Ground-hit gate (`ALT_GROUND = 350`, `flyover.c:163`):** `altitude = (alt < 350) ? 1 : 0` (`flyover.c:2853`).
- **Scroll speed (`scroll_tab[]` / `scroll_v(alt)`, `flyover.c:442-454`):**
  - `alt >= 650`: `1` px/frame
  - `350 <= alt < 650`: `2` px/frame
  - `alt < 350`: `3` px/frame
- `scroll` advances by `step = scroll_v(alt)` (`flyover.c:2860`), while `dist` stays constant at `DIST_STEP = 2` px/frame so script timing does not drift with scroll speed. Diving foes (`f->vy > 0`) add `scroll_v(alt)` to `f->y` (`flyover.c:2195-2196`).

---

## 3. Stamped formations (`level.h` + `flyover.c`)

Events in `level[]` (`level.h:51-141`) use `struct ev { unsigned short at; unsigned char op; unsigned short a; short x; short b; }` (`level.h:43-49`). Ops (`level.h:15-22`): `EV_PIECE (0)`, `EV_GROUND (1)`, `EV_BOSS (2)`, `EV_WAIT_CLEAR (3)`, `EV_BEAT (4)`, `EV_BANNER (5)`, `EV_STRUCT (6)`, `EV_FLAK (7)`.

All 11 set pieces (`PIECE_*`, `level.h:24-35`) are **imperative C functions** (`flyover.c:1594-1745`), dispatched by `run_piece()` (`flyover.c:1729-1745`):

| Piece | ID | Implementation (`flyover.c`) | Spawns / Geometry |
|---|---|---|---|
| `WALL` | 0 | `piece_wall(gap_x, gap_w)` `1594-1609` | Divers across `x=40..SCREEN_W-108` step `96`, skipping `[gap_x, gap_x+gap_w]`, 3 staggered `y` rows (`HUD_H - 72 - (row%3)*14`) |
| `RAIN` | 1 | `piece_rain(start_x, end_x)` `1611-1622` | 6 divers along smoothstep curve `start_x -> end_x`, `y` staggered by `48` px |
| `PINCER` | 2 | `piece_pincer(y_off, pairs)` `1624-1634` | `pairs` (default 2) weavers from left (`x=8`, `PATH_SWEEP_R`) and right (`SCREEN_W-88`, `PATH_SWEEP_L`) |
| `SWEEP` | 3 | `piece_sweep(dir, y_band)` `1636-1645` | 5 darts crossing at `y = HUD_H + 60 + y_band` on `PATH_CROSS_L` or `PATH_CROSS_R` |
| `NEST` | 4 | `piece_nest(cx, divers)` `1647-1655` | 2 sentries (`cx - 144`, `cx + 100`) + `divers` divers down the middle |
| `CURTAIN` | 5 | `piece_curtain(cx, tanks)` `1657-1668` | `tanks` tanks spaced `168` px around `cx` |
| `MIRROR` | 6 | `piece_mirror(cx, count)` `1670-1677` | `count` aces spaced `96` px from `cx` |
| `COLUMN_G` | 7 | `piece_column_g(col_x, count)` `1679-1687` | `count` alternating `GO_TURRET`/`GO_BUILDING` + 1 tank |
| `SILENCE` | 8 | `piece_silence(pickup_x, count)` `1689-1697` | `count` pickups (`P/S/B`) centered at `pickup_x` (no enemies) |
| `SWARM` | 9 | `piece_swarm(cx, count)` `1699-1711` | `count` divers in a V formation (`dx = 56`, `dy = 36`) |
| `AMBUSH` | 10 | `piece_ambush(cx, count)` `1713-1723` | `count` weavers from bottom (`y = SCREEN_H + 16 + i*48`) on `PATH_AMBUSH` |

---

## 4. Enemies, paths, and ground targets

### Air enemies (`FOE_*`, `flyover.c:181-194`, `467-478`, `1108-1180`, `2079-2204`)
Pool caps: `FOE_MAX = 16` (`flyover.c:168`), script non-boss cap `enemies >= 12` (`flyover.c:1191`, overflow increments `ev_dropped`).

| ID | Name | HP | Pts | Fall % | Base `vx`, `vy` | Fire / Behaviour |
|---|---|---|---|---|---|---|
| 0 | `DIVER` | 1 | 100 | 70% | `0`, `2+wscale` | Straight dive, no gun |
| 1 | `WEAVER` | 2 | 250 | 70% | `1`, `1+wscale` | Wall bounce, `fire_needle` (`90 + (idx*17)%60` f) |
| 2 | `SENTRY` | 3 | 300 | 80% | `±1`, `1` | Descend to `hold`, hover until `t=300`, `fire_sniper` (flanks) or `fire_aimed` (`75 + (idx*11)%45`), then dive |
| 3 | `DART` | 1 | 200 | 50% | `±1`, `4+wscale` | Flips `vx` every `24` f, no gun |
| 4 | `TANK` | 5 | 400 | 100% | `0`, `1` (`2` if `wave>=8`) | `fire_spray` (`90 + (idx*7)%40`) |
| 5 | `ACE` | 4 | 500 | 80% | tracks `px`, `2` | `vx = clamp((px-x)/16, -2, 2)`, `fire_twin` (`70 + (idx*5)%30`) |
| 6 | `SHARK` | 3 | 350 | 90% | `±1`, `3+wscale` | Flips `vx` every `36` f, no gun |
| 7 | `SLIME` | 2 | 300 | 60% | `±1`, `1` | Flips `vx` every `60` f, no gun |
| 8 | `JACK` | 1 | 450 | 85% | `±1`, `2+wscale` | Flips `vx` every `24` f, no gun |

### Waypoint paths (`path_tab[]`, `flyover.c:2040-2077`)
8 entries (`PATH_NONE..PATH_WEAVE`), up to 4 `(dur, vx, vy)` segments:
- `SWEEP_R` / `SWEEP_L`: `(60, ±2, 1)` -> `(999, 0, 2)`, fires `fire_needle`
- `CROSS_R` / `CROSS_L`: `(90, ±4, 0)` -> `(999, ±4, 2)`
- `LOOP`: `(45, 2, 2)` -> `(45, -2, -2)` -> `(999, 0, 2)`
- `AMBUSH`: `(55, 0, -3)` -> `(35, 1, 0)` -> `(999, 0, -3)`, fires `fire_mine` every `48` f
- `WEAVE`: `(36, 2, 1)` -> `(36, -2, 1)` -> `(36, 2, 1)` -> `(999, -2, 2)`, fires `fire_needle`

### Ground targets & multi-part structures (`flyover.c:340-390`)
- Legacy `gobjs[10]`: `GO_TURRET` (`hp=3, 150 pts, 44x44`, 2-round `fire_ground`) and `GO_BUILDING` (`hp=4, 100 pts, 60x52`, no gun).
- Multi-part `gstructs[4]` (`GPART_MAX = 12`): `GST_AIRSTRIP` (400 pts, parked fighters take off), `GST_BRIDGE` (800 pts, core death chains to flanks), `GST_RADAR_BNK` (600 pts, radar speeds turrets), `GST_CONVOY` (500 pts, moving cars).

---

## 5. Bullets (`shs[32]`, `flyover.c:169, 820-975`)

Shared pool `SH_MAX = 32` (`team 0` player, `team 1` enemy), `NEEDLE_VY = 3`, `ACE_BOLT_VY = 5`:
- `fire_needle` (`820`): 1 needle (`vx=0, vy=3`)
- `fire_aimed` (`840`): 1 needle (`vx = clamp(3*dx/dy, -3, 3), vy=3`)
- `fire_spray` (`868`): 3 needles (`vx = -1, 0, 1`, `vy=3`)
- `fire_twin` (`890`): 2 bolts from wingtips (`vx=0, vy=5`)
- `fire_arc` (`914`): 5 needles (`vx = -2..2`, `vy=3`)
- `fire_ground` (`935`): 2 aimed needles stacked `10` px vertically (`vy=3`)
- `fire_sniper` (`960`): 3 vertical needles stacked `10` px (`vx=0, vy=6`)
- `fire_mine` (`980`): 1 slow mine (`vx=0, vy=1`)

---

## 6. Boss structure (`FOE_BOSS = 9`)

- **Spawn (`flyover.c:1122-1130, 1765-1770`):** Single `struct foe` slot (`kind = FOE_BOSS`), `hp = 20 + 4 * wave`, `boss_max = f->hp`, `hold = HUD_H + 40` (`72`), `vx = 1, vy = 2`, `fire = 60`. `EV_BOSS` sets `wait_clear = 1` until `enemies == 0`.
- **Update (`flyover.c:2102-2113`):** Descends at `vy = 2` until `y >= hold`, then hovers (`vy = 0`) and patrols wall-to-wall (`vx = ±1`), firing `fire_arc` (5-needle fan) every `80 + (unit_idx*13)%40` frames.
- **Collision & Death (`flyover.c:2285-2329, 2561`):** Ramming costs `3` HP instead of instant foe death. On death (`hp <= 0`), `boss_shockwave()` clears all enemy shots (`team == 1`), deals `99` dmg to all live foes, extends `spawn_timer >= 150` and `invuln >= 60`, and drops a `PICK_POWER` (or `PICK_BOMB` at max power).
