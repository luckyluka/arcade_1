# FLYOVER Level Format (`.lvl` v1.1) & Data Libraries

Canonical plain-text stage format and YAML library contract for the FLYOVER level editor (`docs/flyover-level-editor.md` §5, cards E0 + E0b).

---

## 1. File Syntax & Sections

A `.lvl` file is UTF-8 plain text. Blank lines and `#` comments (full-line or trailing after whitespace) are ignored. Sections begin with `[section_name]` on their own line:

1. `[header]` (required, once)
2. `[profile]` (optional, at most once; defaults to a flat profile at the header biome)
3. `[legend]` (required, once)
4. `[layer <name>]` (one per layer: `gen_ground`, `edit_ground`, `decor`, `tall`, `overlay`)
5. `[objects]` (required, once — may be empty)

---

## 2. `[header]`

Key-value pairs (`key = value`):

| Key | Type | Required | Description |
|---|---|---|---|
| `stage` | `string` | yes | Stage identifier (e.g. `stage_01`) |
| `biome` | `enum` | yes | `sky`, `farmland`, `forest`, `stratosphere`, `jungle` |
| `cols` | `int` | yes | Grid width in tiles (must be `30` for 960 px at 32 px/tile) |
| `rows` | `int` | yes | Stage length in tile rows (`>= 1`) |
| `tile_size` | `int` | yes | Tile size in px (must be `32`) |
| `tileset` | `string` | yes | Tileset registry id/version (e.g. `jungle_v1`) |
| `sprites` | `string` | yes | Sprite registry id/version (e.g. `stage1_v1`) |
| `scroll_default` | `int` | yes | Default scroll speed in px/frame (`1..4`) |
| `lead_rows` | `int` | no | Trigger lead offset in rows (default `2`, i.e. `64` ground px) |
| `ramp` | `spec` | no | Per-stage wave/boss scaling: `wscale_step:<int>,wscale_cap:<int>,boss_base:<int>,boss_per_wave:<int>`. Current game defaults: `wscale_step:4,wscale_cap:2,boss_base:20,boss_per_wave:4` (`wscale() = min(wave / 4, 2)` at `flyover.c:500-504`; `FOE_BOSS` `hp = 20 + 4 * wave` at `flyover.c:1123`). |

---

## 3. `[profile]` (Altitude, Scroll Speed, Biome & Row Regions)

Defines the stage's vertical altitude profile and optional per-row-range biome/tileset overrides. A stage with a flat profile (one keyframe, or two keyframes with equal `alt`) is valid.

- `keyframe row=<int> alt=<int>`: sorted non-decreasing by `row` (`0 <= row < rows`, `alt` in `0..1000`); the first keyframe must be at `row=0` and the last keyframe holds.
- `region row_start=<int> row_end=<int> biome=<enum> tileset=<str>`: optional biome and tileset override for `row_start..row_end` (`0 <= row_start <= row_end < rows`).

### Altitude-Derived Rules & Compiler Thresholds

When `[profile]` keyframes `(row, alt)` are present, `stagec` converts them to a `dist`-keyed `profile[]` using `dist_of_row(row)` and **inserts extra keyframes wherever linear interpolation crosses `alt = 650` and `alt = 350`** so `scroll_v(alt)` and `ALT_GROUND` transitions align accurately in `dist` space:
- **Scroll speed `scroll_v(alt)`:** `1` px/f (`alt >= 650`), `2` px/f (`350 <= alt < 650`), `3` px/f (`alt < 350`), unless overridden by a `scroll` event.
- **Ground-hit gate (`ALT_GROUND = 350`):** `altitude = 1` (shots/bombs hit ground targets, turrets fire) when `alt < 350`, else `0`.
- **Biome band (unless overridden by `region`):** `stratosphere` (`alt >= 750`), `sky` (`450 <= alt < 750`), `farmland` (`200 <= alt < 450`), `forest` (`alt < 200`).

---

## 4. `[legend]` & `[layer <name>]`

- `[legend]` maps 2-character codes (`CODE = tile_name`) from the tileset registry. `..` is reserved for empty/no-tile.
- Allowed layer names: `gen_ground`, `edit_ground`, `decor`, `tall`, `overlay`.
- Each layer contains `rows` lines × `cols` (`30`) space-separated 2-char codes.

---

### Row Direction (Layers, Objects, and Editor)

Rows in `.lvl` are listed in **time order**: **`row 0` is first = stage start = drawn at the bottom of the screen**, and higher row numbers scroll downward into view from the top as `scroll` increases. This convention applies identically to:
- **`[layer <name>]` blocks:** line `0` is `row 0` (stage start), line `rows - 1` is the end of the stage.
- **`[objects]`:** `row`, `row1..row2`, and `path` waypoint `row` coordinates.
- **In-ROM editor:** scrolling forward in time moves toward higher `row` indices.

## 5. Row-to-`dist` Mapping (`dist_of_row(r)`) & Trigger Convention

In `flyover.c`, `dist` advances at a constant `DIST_STEP = 2` px/frame (`dist(t) = 2 * t`), while the ground scrolls by `eff_scroll_v(row, alt)` px/frame (`scroll_v(alt_at(dist))` or the active `scroll` event override from its `row` onward). Authors place all tiles and objects in **ground-scroll rows** (`scroll = r * tile_size` px).

- **Ground-scroll integral:**
  `S(dist) = sum_{t=0 .. dist/2 - 1} eff_scroll_v(S(2*t) / tile_size, alt_at(2 * t))`
- **Inverse mapping `dist_of_row(r)`:**
  `dist_of_row(r)` is the smallest `dist` (in steps of `DIST_STEP = 2`) such that `S(dist) >= r * tile_size`.
- **Compiler requirement:** `stagec` **must** compute `dist_of_row(r)` (including any `scroll` event overrides) and use it for every trigger. Overlapping/duplicate `scroll` overrides at the same `row` are lint errors.
- **Row = Trigger & Lead Offset:** An object at `row = r` triggers when `dist >= trigger_dist(r)`, where the lead offset (`lead_rows`, default `2` rows = `64` ground px) is applied in row space before inverting:
  `trigger_dist(r) = dist_of_row(max(0, r - lead_rows))`.

### Example `dist_of_row(r)` Table (Current `profile[]`, `tile_size = 32`)

| `row` | `scroll` (px) | `dist_of_row(row)` | `alt` | `scroll_v` | `biome` |
|---:|---:|---:|---:|---:|---|
| `0` | `0` | `0` | `1000` | `1` | `stratosphere` |
| `50` | `1600` | `3200` | `792` | `1` | `stratosphere` |
| `100` | `3200` | `6400` | `700` | `1` | `sky` |
| `200` | `6400` | `11152` | `622` | `2` | `sky` |
| `400` | `12800` | `17552` | `513` | `2` | `sky` |
| `600` | `19200` | `23588` | `314` | `3` | `farmland` |
| `700` | `22400` | `25722` | `219` | `3` | `farmland` |
| `800` | `25600` | `27856` | `132` | `3` | `forest` |
| `1000` | `32000` | `32122` | `0` | `3` | `forest` |

---

## 6. `[objects]`

One object per line: `<type> <key>=<value> ...` (no spaces around `=`).

### Object Types & Properties

1. **`prop`** — decorative sprite (supports 8 px sub-grid offset)
   - `col:int` (`0..29`), `row:int` (`0..rows-1`)
   - `sub_x:int` (`-16..16`, default `0`), `sub_y:int` (`-16..16`, default `0`)
   - `sprite:string`, `layer:enum` (`ground|tall|overlay`, default `tall`)

2. **`target`** — destructible ground target
   - `col:int` (`0..29`), `row:int` (`0..rows-1`)
   - `kind:string` (key in `data/enemies.yaml`)
   - `angle:int` (`0..359`, default `0`), `hp:int` (`>= 1`, optional)
   - `drop:enum` (`none|power|shield|bomb|medal|1up`, default `none`)

3. **`wave`** — enemy spawner cell
   - `col:int` (`0..29`), `row:int` (`0..rows-1`), `sub_x:int` (`-16..16`, default `0`)
   - `recipe:string` (key in `data/recipes.yaml`)
   - `enemy:string` (key in `data/enemies.yaml`)
   - `count:int` (`1..16`), `interval:int` (`>= 0`)
   - `path:string` (`none`, a `velocity` path id in `data/paths.yaml`, or a `waypoint` path name defined in this `.lvl`)
   - `drop:enum` (`none|power|shield|bomb|medal|1up`, default `none`)
   - `diff_min:int` (`0..3`, default `0`), `diff_max:int` (`0..3`, default `3`)
   - **Named recipe params:** any extra `key=value` on a `wave` line is validated against `params` declared for that `recipe` in `data/recipes.yaml` (e.g. `gap_x`, `gap_w`, `start_x`, `end_x`, `y_band`, `dir`, `pairs`, `cx`, `divers`, `tanks`, `pickup_x`).

4. **`path`** — two kinds:
   - **`velocity` path** (defined in `data/paths.yaml`): references one of the 8 `path_tab` programs (`none`, `sweep_r`, `sweep_l`, `cross_r`, `cross_l`, `loop`, `ambush`, `weave`). **Compile target:** ROM `path_tab[]` index (`PATH_*`).
   - **`waypoint` path** (authored in `.lvl`): `path name=<str> [kind=waypoint] points=<c1,r1;c2,r2;...>` (`>= 2` grid points). **Compile target:** compiled pixel-delta waypoint table in stage ROM.

5. **`event`** — stage timeline marker
   - `col:int` (`0..29`), `row:int` (`0..rows-1`)
   - `kind:enum`:
     - `scroll`: override scroll speed (`1..4`) from this `row` onward; `dist_of_row()` integrates with active overrides, and overlapping `scroll` overrides at the same `row` fail lint
     - `music`: audio cue id
     - `mid_boss` / `boss`: boss id from `data/bosses.yaml`
     - `checkpoint` / `stage_end` / `banner`: marker/banner id
     - `wait_clear`: holds script cursor until `enemies == 0` (`value=all` or `enemies`)
     - `beat`: increments `wave` by `1` (driving HUD `WAVE`, `wscale()`, and `FOE_BOSS` HP `20 + 4 * wave`; `flyover.c:1784`); takes `value=1`
     - `flak`: activates an AA flak zone firing 3-needle upward volleys (`vy = -6`) at `px` every `20` frames until `dist > dist_of_row(row1)` (`flyover.c:1526-1576, 1766-1770`); `value=<row0>,<row1>,<burst_delay>` (`0 <= row0 < row1 < rows`, `burst_delay >= 1`), converted to `dist` by the compiler via `dist_of_row`
     - `struct`: spawns a multi-part ground structure (`value` in `airstrip`, `bridge`, `radar_bank`, `convoy`) at `(col, row)`

6. **`zone`** — rectangular gameplay region
   - `col1:int`, `row1:int`, `col2:int`, `row2:int` (`0 <= col1 <= col2 < 30`, `0 <= row1 <= row2 < rows`)
   - `kind:enum` (`no_spawn|water|set_piece`), `value:string` (optional)

---

## 7. YAML Libraries (`data/*.yaml`) & Schemas (`schemas/*.schema.json`)

- `data/enemies.yaml` + `schemas/enemies.schema.json`
- `data/recipes.yaml` + `schemas/recipes.schema.json` (each recipe declares `enemy`, `default_path`, and `params`)
- `data/patterns.yaml` + `schemas/patterns.schema.json`
- `data/paths.yaml` + `schemas/paths.schema.json` (the 8 `path_tab` velocity programs and their `(dur, vx, vy)` segments)
- `data/bosses.yaml` + `schemas/bosses.schema.json`
- `data/difficulty.yaml` + `schemas/difficulty.schema.json`

---

## 8. Gaps: What the Current Game Cannot Yet Express

Based on `notes/levels-recon.md`, `games/flyover/flyover.c` cannot yet express:

1. **5-layer tilemap & Wang transitions:** `draw_ground()` renders procedural colour bands/fields (the `FLYOVER_W0_STAGE` debug block only renders a minimal 2-layer Tiled map).
2. **`[profile]` row-keyed keyframes & `region` overrides:** `profile[]` is hardcoded in `(dist, alt)` space (`flyover.c:395-403`), and `biome`/`tileset` cannot be overridden by row range.
3. **Data-driven recipes, named params, and `sub_x`:** `piece_*` formations are imperative C functions (`flyover.c:1594-1745`), not driven by `data/recipes.yaml` or per-wave `sub_x`/param overrides.
4. **Waypoint paths:** `foes_update()` executes `path_tab[]` velocity segments (`flyover.c:2040-2077`), not compiled `.lvl` waypoint chains.
5. **Per-stage `ramp` & difficulty presets:** `wscale()` (`wave / 4`, cap `2`), boss HP (`20 + 4 * wave`), and difficulty `#define`s are compile-time constants (`flyover.c:142-165, 500-504, 1123`), not per-stage `ramp` or `diff_min`/`diff_max` presets.
6. **Multi-phase / multi-part bosses:** `FOE_BOSS` is a single `struct foe` slot with one `fire_arc` pattern (`flyover.c:2102-2113`).
7. **Zones, props, new events, and extended pickups:** `zone`, `prop` sub-grid placement, `checkpoint`, `stage_end`, `music`, `event(scroll)` overrides, and `medal`/`1up` pickups do not exist yet.
