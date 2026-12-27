# FLYOVER Level Format (`.lvl` v1) & Data Libraries

Canonical plain-text stage format and YAML library contract for the FLYOVER level editor (`docs/flyover-level-editor.md` §5, card E0).

---

## 1. File Syntax & Sections

A `.lvl` file is UTF-8 plain text. Blank lines and `#` comments (full-line or trailing after whitespace) are ignored. Sections begin with `[section_name]` on their own line:

1. `[header]` (required, once)
2. `[legend]` (required, once)
3. `[layer <name>]` (one per layer: `gen_ground`, `edit_ground`, `decor`, `tall`, `overlay`)
4. `[objects]` (required, once — may be empty)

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
| `lead_rows` | `int` | no | Trigger lead offset in rows (default `2`, i.e. `64` px) |

---

## 3. `[legend]`

Maps 2-character tile codes to tile names from the tileset registry (`CODE = tile_name`):
- `CODE` is exactly 2 non-whitespace ASCII characters (e.g. `..` for empty/transparent, `GR` for `grass_00`).
- `..` is reserved for empty/no-tile in `edit_ground`, `decor`, `tall`, and `overlay`.

---

## 4. `[layer <name>]`

Allowed layer names: `gen_ground`, `edit_ground`, `decor`, `tall`, `overlay`.
- Each layer contains exactly `rows` data lines.
- Each data line contains exactly `cols` (`30`) space-separated 2-char codes defined in `[legend]`.
- Runtime composition: `edit_ground` overrides `gen_ground` wherever its cell is not `..`.

### Row = Trigger Convention & Lead Offset

- Row `0` is the **start of the stage** (`dist = 0` px); row `r` sits at `dist = r * tile_size` px.
- A wave, target, prop, or event placed at `row` triggers when `dist >= max(0, row * tile_size - lead_rows * tile_size)`.
- With `tile_size = 32` and `lead_rows = 2`, `lead_offset = 64` px, so formations and targets spawn just above the top edge (`y < 0`) before scrolling into view.

---

## 5. `[objects]`

One object per line: `<type> <key>=<value> ...` (order of keys is free; no spaces around `=`).

### Object Types & Properties

1. **`prop`** — decorative sprite (supports 8 px sub-grid offset)
   - `col:int` (`0..29`), `row:int` (`0..rows-1`)
   - `sub_x:int` (`-16..16`, default `0`), `sub_y:int` (`-16..16`, default `0`)
   - `sprite:string` (sprite registry id)
   - `layer:enum` (`ground|tall|overlay`, default `tall`)

2. **`target`** — destructible ground target
   - `col:int` (`0..29`), `row:int` (`0..rows-1`)
   - `kind:string` (key in `data/enemies.yaml` ground targets or structures)
   - `angle:int` (`0..359`, default `0`)
   - `hp:int` (`>= 1`, optional override)
   - `drop:enum` (`none|power|shield|bomb|medal|1up`, default `none`)

3. **`wave`** — enemy spawner cell
   - `col:int` (`0..29`), `row:int` (`0..rows-1`)
   - `recipe:string` (key in `data/recipes.yaml`)
   - `enemy:string` (key in `data/enemies.yaml`)
   - `count:int` (`1..16`)
   - `interval:int` (`>= 0`, frames between spawns in recipe)
   - `path:string` (named `path` object in this `.lvl`, or `none`)
   - `drop:enum` (`none|power|shield|bomb|medal|1up`, default `none`)
   - `diff_min:int` (`0..3`, default `0`), `diff_max:int` (`0..3`, default `3`)

4. **`path`** — named waypoint chain (in grid coordinates, `col,row`)
   - `name:string` (unique within the stage)
   - `points:string` (semicolon-separated `col,row` pairs, >= 2 points, e.g. `15,4;10,8;20,12`)

5. **`event`** — stage timeline marker
   - `col:int` (`0..29`), `row:int` (`0..rows-1`)
   - `kind:enum` (`scroll|music|mid_boss|boss|checkpoint|stage_end|banner`)
   - `value:string` (speed int, boss id from `data/bosses.yaml`, banner id, or cue name)

6. **`zone`** — rectangular gameplay region
   - `col1:int`, `row1:int`, `col2:int`, `row2:int` (`0 <= col1 <= col2 < 30`, `0 <= row1 <= row2 < rows`)
   - `kind:enum` (`no_spawn|water|set_piece`)
   - `value:string` (optional tag, e.g. set-piece id)

---

## 6. YAML Libraries (`data/*.yaml`) & Schemas (`schemas/*.schema.json`)

- `data/enemies.yaml`: air and ground enemy definitions (`id`, `domain`, `hp`, `pts`, `speed_pct`, `vx`, `vy`, `pattern`, `fire_delay`).
- `data/recipes.yaml`: formation spawner recipes (`id`, `layout`, `default_count`, `spacing_x`, `spacing_y`, `default_path`).
- `data/patterns.yaml`: bullet emission patterns (`id`, `bullets`, `speed`, `spread_vx`, `stack_y`, `aimed`).
- `data/bosses.yaml`: boss encounters (`id`, `hp_base`, `hp_per_wave`, `hold_y`, `vx`, `phases`).
- `data/difficulty.yaml`: difficulty presets (`id`, `label`, `needle_vy`, `ace_bolt_vy`, `enemy_speed_pct`, `spawn_delay_pct`, `player_hp`).

---

## 7. Gaps: What the Current Game Cannot Yet Express

Based on the Step 0 recon (`notes/levels-recon.md`), `games/flyover/flyover.c` cannot yet express:

1. **5-layer tilemap & Wang transitions:** `draw_ground()` renders procedural colour bands/fields (the `FLYOVER_W0_STAGE` debug block only renders a minimal 2-layer Tiled map).
2. **Data-driven recipes and bullet patterns:** `piece_*` formations and `fire_*` bullet patterns are imperative C functions, not loaded from `recipes.yaml` / `patterns.yaml`.
3. **Multi-phase / multi-part bosses:** `FOE_BOSS` is a single `struct foe` slot with one `fire_arc` pattern and `hp = 20 + 4 * wave`, not a phase table from `bosses.yaml`.
4. **Difficulty presets & `diff_min`/`diff_max` filtering:** Difficulty is a single compile-time `#define` block (`flyover.c:142-165`), not selectable presets.
5. **Zones, props, and new event kinds:** `zone` (`no_spawn`, `water`, `set_piece`), `prop` sub-grid offsets, `checkpoint`, `stage_end`, `music` cues, and `event(scroll)` overrides do not exist yet (`scroll_v(alt)` is locked to altitude).
6. **Extended pickups (`medal`, `1up`):** Only `power`, `shield`, and `bomb` exist today (`PICK_POWER..PICK_BOMB`, `flyover.c:175-177`).
