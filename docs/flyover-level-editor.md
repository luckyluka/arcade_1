# FLYOVER: level editor (design + cards)

Status: proposal. Nothing implemented. I have not read the current wave, formation, enemy or boss code (the F0 diagnosis said formations are stamped, so they probably live in code),
so card E0 starts with a recon. Revised after the user described the intended editor: a grid-based editor inside the game ROM.

## 1. Decision

The level editor is **a mode of the game ROM**: one ROM with a title menu (Play, Edit stage). The editor draws with the game's own renderer and tests with the game's own logic, so what you
test is exactly what ships.

How it feels (as the user described it):
- A **palette bar** at the top (or bottom) shows tools and items in **categories** (tiles, structures, props, enemies, turrets, events, pickups, tools).
- The centre of the screen is a **grid**. A rectangle cursor moves over the cells.
- One button selects an item from the palette; another button **draws** it at the cursor cell. Erase, fill, copy and test are tools or buttons.
- Everything on the stage is placed this way: terrain, buildings, trees, ground targets, enemy waves, flight paths, events.

Tiled is no longer the main editor. It stays an optional viewer or bulk-edit tool through a converter (card E10), not the source of truth.

## 2. What can be placed (palette categories)

All placement snaps to the 32 px tile grid (30 columns). Props can switch to an 8 px sub-grid. Row = scroll distance, so an object's row is its trigger position.

| category | items | behaviour |
|---|---|---|
| Terrain | material brushes: water, sand, grass, jungle, road, sidewalk, concrete | painting a cell sets a material; **transition tiles are chosen automatically** (corner Wang tables from the tileset), so you never pick edge tiles by hand |
| Structures | road pieces, buildings (roof types, wall styles), bridge, runway, parking | multi-cell stamps placed with one press |
| Props | trees, cars, rooftop details, rocks | sprites, optional 8 px sub-grid, depth sorted |
| Ground targets | turret, AA battery, tank, gunboat, radar, truck | type, angle, hp override, drop in the inspector |
| Waves | enemy spawner cells | column = entry position, row = trigger distance; inspector: recipe, enemy, count, interval, path, drop, difficulty range |
| Paths | waypoint chain | place waypoints in order; each path has a name used by waves and bosses |
| Events | scroll speed change, music cue, mid-boss, boss, checkpoint, stage end, banner | one cell each, with a value |
| Pickups | power, bomb, medal, 1UP | placed or attached to waves and targets as drops |
| Zones | no-spawn, water, set-piece | rectangles marked by two cells |
| Tools | erase, eyedropper, fill, rectangle, select and move, copy and paste, undo, minimap, **test from cursor** | |

## 3. Controls

The machine pad has 8 buttons today: up, down, left, right, A, B, Start, Select. A workable scheme with only those:
- D-pad: move the cursor (hold for repeat, hold A or B to paint or erase along the move).
- **SELECT: toggle focus between grid and palette bar.** In the palette: up/down change category, left/right change item, A picks and returns to the grid.
- A: draw (or open the inspector if the cell holds an object); B: erase; hold B and press A: eyedropper.
- START: menu (test from cursor, save, load, settings).
This works but is slow. **Recommended spec amendment (E5a): add four buttons X, Y, L, R** (the host RetroPad already has them, so it is a small input-register change):
L/R cycle palette category, X fill or rectangle tool, Y undo, plus faster scrolling with L+up/down. With a pointer or mouse later (optional) it becomes faster again, but the pad is the baseline.

## 4. Screen layout (960 x 540)
Top bar about 64 px (category tabs and the item strip with sprites), grid area about 13 rows of 32 px, bottom line about 32 px for position, selected item, inspector summary and mode.
The map scrolls vertically with the cursor; a **minimap overview** (one coloured rectangle per cell from a generated colour table) shows the whole stage with the camera position and event markers.

## 5. Data: one canonical text format (`stageN.lvl`)
A plain-text file is the single source of truth: diff-friendly, easy for generators and coding agents to read and write.
- Header: stage name, biome, size, tileset and sprite registry version, scroll defaults.
- Legend: short codes to tile names (tile names come from the registry; two-character codes where needed).
- Layers (`gen_ground`, `edit_ground`, `decor`, `tall`, `overlay`) as one text line per row, 30 codes per line. The generator (T6) writes `gen_*`, the editor writes `edit_*`; the runtime applies edit over gen.
- Object lists: props, targets, waves, paths, events, zones, one per line with named properties.
- YAML libraries beside it (`data/enemies.yaml`, `recipes.yaml`, `patterns.yaml`, `bosses.yaml`, `difficulty.yaml`), validated by schemas. The editor's palette and inspector menus are generated from them.
`stagec` compiles `.lvl` plus libraries into the generated runtime data (header or blob). The editor loads and saves the same compiled structures through the save region, and a tool converts
save blob to and from `.lvl`. Tiled, if used, goes through a converter (E10).

## 6. Shared engine, test play, undo, persistence
- **One engine, two front-ends.** The stage runtime (scroll, rendering, waves, targets, bosses, difficulty) is a shared module. The game front-end adds menus, score, lives; the editor front-end adds the cursor,
  palette, inspector and timeline.
- **Test from cursor:** run the real game logic from the cursor's scroll position using the edited data; SELECT or START returns to the editor at the same place (state restored by snapshot or deterministic re-simulation).
- **Undo:** stroke-based, storing changed cells and objects (small), at least 64 steps.
- **Persistence:** ordinary RAM is cleared at every reset, so edits would be lost. A persistent **save-RAM region** (libretro save RAM, kept by the host in a file) keeps the stage being edited between sessions.
  It is a spec amendment (E6), and its initial content counts as determinism input. `savetool` exports to `.lvl` and imports from it; the `.lvl` file in the repo is the real source, the save region is
  only the editor's working storage.
- **Stage size:** stored raw (four layers of u16 ids) a row costs 240 B, so 64 KiB would hold only about 270 rows (about 73 s at 2 px/frame). So the stage is stored **compactly**: terrain as corner
  materials (transition tiles are derived, variants come from the coordinate hash), stamps and props as object lists, sparse overrides run-length coded; roughly 20-40 B per row plus a few KB of objects.
  The runtime decodes rows into a small ring buffer while scrolling (about 20 live rows), so stage length is limited by the compact storage, not by RAM. Region size is a build constant (proposal in E6).
- **Fast path first:** host hot reload (edit `.lvl`, the VM reloads and restarts the stage) gives "try instantly" with no editor UI, and ships with E4.

## 7. Tools around the editor
- **`stagec`:** compiler with lint (unknown names, objects outside the map, waves referencing missing paths, ground targets over water, props on roads, overlapping waves, missing stage end) and metrics
  (enemies per minute, peak enemies, peak bullets, wave spacing, ground targets per screen, stage length at each scroll speed).
- **Preview** (mapview): scrolls the stage with markers, paths and a density strip; PNG and video output.
- **Play from here:** `make play STAGE=1 AT=2400 [GOD=1] [DIFF=2]` for quick tests from the host.
- **Replay and bot** (later): recorded input replays and a simple bot for metrics.

## 8. Cards

Rules for all cards: one card at a time, commit `E<n>: <title>`, report and stop. Placeholder art is fine (process before polish). The four existing biomes and `games/flyover/golden/compare.py`
stay unchanged and passing unless a card says otherwise. No VM or SPEC changes except in cards that say so.

### E0: recon and level format
Step 0 recon (write `notes/levels-recon.md`, numbers and file:line): how waves, formations, enemies, bullets and bosses are defined today (data or code), spawn timing (frames or distance), how scroll speed
varies, what the stamped formations are, boss structure.
Deliver, with no game code: `docs/level-format.md` (the `.lvl` format of section 5 made precise: header, legend, layers, object lines and property names and types, row = trigger convention and lead offset),
`data/*.yaml` stubs matching the current game as far as the recon allows with JSON schemas, a validator script, and one example `stage_example.lvl` using every object type at least once.
In the doc, list what the current game cannot yet express.
Accept: the validator passes on the example and fails on injected errors; the doc lists the gaps.

### W0 (defined in `flyover-tile-pipeline.md`)
Walking skeleton: one small stage end to end using the `.lvl` format minimally (a few rows of terrain, one wave, one ground target, stage clear), a minimal compiler, and a debug stage in FLYOVER.
Do E0 first so W0 follows the format. The Tiled-based parts of W0 and T3 are replaced by `.lvl`.

### E1: `stagec` (compiler, lint, metrics)
Full compiler for all layers and libraries into the generated runtime data, lint rules, metrics report as JSON and text.
Accept: the example stage compiles; each lint rule has a failing and a passing test; deterministic output; fast tests under 30 s.

### E2: runtime (waves, targets, events, bosses, difficulty)
Replace stamped formations with recipe-driven waves from the compiled tables, ground targets, events (scroll speed, music cue, mid-boss and boss start, checkpoint, stage end), difficulty multipliers, boss state
machines from `bosses.yaml`. Hit boxes from the sprite data. Keep a switch to the old behaviour until the new path is proven.
Accept: the example stage plays through with a mid-boss and boss placeholder; changing YAML or the `.lvl` changes the game with no C edit; old biomes and goldens unchanged.

### E3: preview and timeline
Extend mapview with marker and path overlays, trigger guide line, density strip, PNG and video output, metrics panel.
Accept: one command renders a review sheet of the whole stage; icons and paths are at the right positions (fixtures).

### E4: play-from-here, hot reload, replays
`make play` with `AT`, `GOD`, `DIFF`; a debug-start block emitted by `stagec`; host hot reload of stage data; input replay recording and playback.
Accept: starting at an arbitrary scroll position gives the same enemies as scrolling there from the start (spawn-list hash); replays are deterministic.

### E5: shared engine and mode switch
Extract the stage runtime into a module used by both front-ends; title menu (Play, Edit stage); Edit mode scrolls the stage with the cursor, renders with the real renderer, draws encounter markers from the RAM tables;
"test from cursor" and return.
Accept: Play mode unchanged (G0 passes); scrubbing works; test from cursor gives the same spawn list as scrolling there (hash test); the editor adds no gameplay logic.

### E5a: input amendment (small spec change)
Add X, Y, L, R to the pad register (new bits) and map them in the host; existing games keep working.
Accept: spec updated, VM and libretro mapping implemented, test ROM reads all 12 buttons, existing goldens unchanged.

### E6: persistent save RAM (spec amendment) and the `.lvl` round trip
A persistent region (proposal: 256 KiB at a fixed address, as 4 slots of 64 KiB, size a build constant) mapped to libretro save RAM, each slot holding one stage in the compact format of section 6 (E1 emits the same format); its initial content is part of the determinism input (tests supply it). `savetool`: save blob to and from `.lvl`.
Accept: spec section and VM implementation with tests; a save written by the ROM survives a VM restart; round trip yaml and `.lvl` to blob to `.lvl` is identical; existing goldens unchanged.

### E7: grid editor core
Edit mode: palette bar with categories generated from the registries, rectangle cursor, SELECT toggles palette focus, A draw, B erase, eyedropper, scrolling, minimap with camera, status line, undo (64 steps),
raw terrain tiles and props placement, save to the save region, test from cursor.
Accept: a small map can be built from scratch in the ROM, saved, exported to `.lvl`, compiled and played in the normal game; undo works; no editor code runs in Play mode.

### E8: terrain brushes and stamps
Material brushes with automatic Wang transitions (tables generated from the tileset), multi-cell stamps (roads, buildings, bridge, runway), fill, rectangle, select, copy and paste, sub-grid for props.
Accept: painting a river, a bank and a street grid takes a few strokes and produces correct transition tiles (tests against the Wang tables); stamps place and erase as units.

### E9: encounter tools
Wave spawner cells with the inspector (cycle values with buttons), paths by waypoints, ground targets, events, pickups, zones; metrics overlay; test from cursor with replay of the last test; difficulty toggle.
Accept: a full stage's encounters can be created and tuned entirely in the ROM, saved, exported, compiled and played in the normal game with an identical spawn list (hash).

### E10 (optional): Tiled bridge
Converter `.lvl` to and from Tiled (`.tmj`) for people who prefer it, with generated tilesets; read-only for objects if two-way merge proves messy.

## 9. Open decisions
1. Confirm the canonical text format `.lvl` and that Tiled becomes optional (E10).
2. Add the four pad buttons (E5a) before the editor UI, or live with 8 buttons first.
3. DECIDED (provisional; user: "go with it and see how it goes"): 256 KiB save region, 4 slots of 64 KiB, compact stage format. Revisit if a real stage does not fit. Original question: save-RAM region size and the longest stage you want to draw. Proposal: 256 KiB as 4 slots of 64 KiB with the compact format, which holds stages of well over 1,000 rows (about 3 minutes even at 3 px/frame).
   One save file per ROM (4 slots) rather than one per stage.
4. Number of difficulty levels; whether waves are removed or only scaled.
5. Whether to add a pointer and keyboard device later (not needed for the pad-based design).
