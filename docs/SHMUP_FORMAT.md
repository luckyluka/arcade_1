# Shmup Maker Format

Status: format specification and minimal v1 engine contract. `games/shmup`
implements the v1 runtime described below. DRAGON is the first asset pack;
FLYOVER remains the behavior reference.

The behavior inventory below describes the normal FLYOVER build from
`games/flyover/flyover.c` and `games/flyover/level.h`. Code paths behind
`FLYOVER_W0_STAGE` are called out separately; they are debug-stage behavior,
not the normal ROM route.

## FLYOVER Behavior Inventory

### Actors and Movement

`spawn_foe()`, `path_step()`, and `foes_update()` define the fleet. Values in
the last column are base hit points and points before the score multiplier.

| Kind | Movement and firing behavior | HP / points |
|---|---|---:|
| Diver | Straight dive; no gun. Base vertical speed is `2 + wscale()`. | 1 / 100 |
| Weaver | Horizontal wall-bounce while descending; fires a needle that leans toward the player. | 2 / 250 |
| Sentry | Descends to a per-unit hover line, holds until age 300, then dives out. Uses a lead shot in the middle lanes and a fast vertical sniper burst near the sides. | 3 / 300 |
| Dart | Fast descent; reverses horizontal direction every 24 frames. No gun. | 1 / 200 |
| Tank | Slow descent; stationary horizontally; fires a three-needle spread. Vertical speed becomes 2 from wave 8. | 5 / 400 |
| Ace | Adjusts horizontal velocity toward the player's column, clamped to 2 px/frame; fires twin bolts. | 4 / 500 |
| Shark | Fast dive; reverses horizontal direction every 36 frames. No gun. | 3 / 350 |
| Slime | Slow descent and sway; reverses horizontal direction every 60 frames. No gun. | 2 / 300 |
| Jack | Zigzags, reversing every 24 frames. No gun. | 1 / 450 |
| Boss | Descends to a fixed hover line, then wall-bounces horizontally and fires a five-needle fan. | `20 + 4*wave` / 2000 |

All foes bounce at the horizontal bounds except CROSS paths. Vertical speed is
scaled by `foe_speed_pct[kind]`; waves 1 and 2 apply another 60 percent. The
fractional fall remainder is carried in `foe.ay`, and falling foes also move
with the ground scroll. Sideways speed is not scaled. `wscale()` adds 0, 1, or
2 to the base speeds as `wave` rises.

The path table in `path_tab` provides NONE, SWEEP_R/L, CROSS_R/L, LOOP, AMBUSH,
and WEAVE. Each path is a bounded list of frame-duration/velocity segments.
PINCER, SWEEP, and AMBUSH formations use these paths in the normal level.
LOOP and WEAVE exist in the path table but are not selected by the current
normal `level.h` event list.

### Fire Patterns

| Pattern | Runtime behavior | Owning functions |
|---|---|---|
| Leaning needle | One downward needle; horizontal velocity is -1 or +1 toward the player's current side. | `fire_needle()` |
| Lead/aimed needle | Computes horizontal velocity with integer division from player/target separation, clamps to the vertical speed. Sentry and ground turret variants share the rule. | `fire_aimed()`, `fire_ground()` |
| Tank spray | Three downward needles with horizontal velocities -1, 0, +1. | `fire_spray()` |
| Ace twin | Two straight, fast downward bolts from the wing tips. | `fire_twin()` |
| Boss fan | Five downward needles, horizontal velocities -2 through +2. | `fire_arc()` |
| Sniper burst | Three fast vertical needles, separated by 10 pixels. | `fire_sniper()` |
| Lane mine | One slow, straight downward projectile. | `fire_mine()` |
| Ground AA flak | Three upward needles from the player's column, center and two side shots. | `flak_update()` |

Foe fire has an initial delay set by `spawn_foe()` and a kind/path-specific
reload in `foes_update()` or `path_step()`. Gun foes show a short red pre-fire
tell. Projectiles are integer-positioned, team-tagged entries in the shared
shot pool and are stepped by `shots_update()`.

### Player, Weapons, and Pickups

Player motion, input edges, firing cadence, charging, and bomb taps are in
`flight()`. Position is 4.4 fixed point (`px_fp`, `py_fp`); movement is clamped
to the playfield. A held A fires repeated normal volleys at the ship's
`fire_delay`.

| Ship | Hull | Normal fire delay | Charge frames | Heavy damage | Bomb damage |
|---|---:|---:|---:|---:|---:|
| Delta | 3 | 9 | 30 | 2 | 3 |
| Needle | 2 | 7 | 24 | 2 | 2 |
| Bulwark | 5 | 12 | 36 | 3 | 5 |

All three currently have `speed_fp = 255` and normal bolt damage 1. The
`vol_dx`/`vol_vx` tables define the ship-specific volley geometry at power
levels 0..3: each level emits 2, 3, 4, then 5 bolts. `fire_bolt()` sets their
vertical velocity to -7. Holding B charges; release at the ship's charge limit
fires one heavy bolt through `fire_heavy()`. Two B taps within 24 frames use
`use_bomb()`: it clears enemy shots and damages every foe. At low altitude it
also deals 4 damage to simple ground objects, not to multi-part structures.

`spawn_drop()` chooses drops deterministically: aces and bosses give power, or
a bomb at full power; tanks give bombs; sentries give a shield when the player
does not already have one; every fifth kill gives power or a bomb. The drop
pool can also contain authored pickups. `drops_update()` moves pickups down
and steers them toward the player's column. `collide()` collects them: power
increments to a cap of 3, shield absorbs one hit, and bomb increments the bomb
count. Every 3000 raw (unmultiplied) points also grants a bomb in `flight()`.

`collide()` also defines the damage contract: enemy shots hit the player's
box, a shield consumes one hit and grants 45 frames of invulnerability, and a
normal hit drains hull. A nonfatal hit grants 60 frames of invulnerability;
at zero hull a life is lost, the ship respawns with full hull, and it gets 150
frames of grace. Ramming kills an ordinary foe and costs 2 hull; ramming the
boss deals 3 boss damage instead of killing it. Low-altitude player bolts can
hit simple ground objects; pickups are collected on contact even during
invulnerability.

### Bosses, Spawning, and Ground Objects

The normal route is the distance-keyed event table in `level.h`, consumed in
file order by `level_step()`. It supports PIECE, GROUND, STRUCT, FLAK, BOSS,
WAIT_CLEAR, BEAT, and BANNER. `EV_BOSS` creates a boss and holds the event
cursor until no enemies remain. The authored route has boss events at
distances 42000, 50400, and 60000. Boss HP is based on the current `wave`, not
on the `EV_BOSS` argument.

The 11 current formation recipes are implemented by `run_piece()` and the
`piece_*()` functions:

| Recipe | Parameters and result |
|---|---|
| WALL | Gap X and width; staggered rows of divers leave a fly-through opening. |
| RAIN | Start/end X; six divers with integer-curved horizontal spacing. |
| PINCER | Y offset and pair count; mirrored weavers enter from both sides. |
| SWEEP | Direction and Y band; five cross-screen darts. |
| NEST | Center and diver count; two sentries plus divers. |
| CURTAIN | Center and tank count; clamped horizontal tank line. |
| MIRROR | Center and count; staggered aces. |
| COLUMN_G | X and count; alternating simple ground objects plus a tank. |
| SILENCE | X and count; authored power/shield/bomb pickups. |
| SWARM | Center and count; diver cluster with deterministic offsets. |
| AMBUSH | Center and count; weavers enter from below and use the AMBUSH path. |

`spawn_foe_at()` caps the scripted fleet at 12 live enemies (16 storage slots);
overflow tail units are counted in `ev_dropped`. Simple ground objects are
explicitly placed by `spawn_gobj_at()` and have a 10-object pool. In the
normal table, buildings and turrets have 4 and 3 HP, and award 100 and 150
base points. Only a low-altitude turret fires: `gobjs_update()` starts its
two-shot aimed burst through `fire_ground()`.

`spawn_struct()` and `gstruct_init()` create four multipart ground structures:

- AIRSTRIP: runway plus three parked fighters; `gstructs_update()` takes them
  off on a timer or when they scroll into view, spawning divers.
- BRIDGE: runway sections, two destructible flank parts, and a core. Destroying
  the core awards 2000 points and a three-step chain contribution, clears the
  remaining parts, and makes the structure die.
- RADAR_BNK: radar, bunker, and two flank parts.
- CONVOY: three destructible cars moving horizontally and bouncing at bounds.

Part hits and special structure deaths are handled by `collide_structs()` and
`damage_gpart()`. All structures scroll with the world except the horizontally
moving convoy. Their pools cap at four structures and twelve parts per
structure.

`flak_update()` starts an upward three-shot burst in an active X zone and
stops after the zone end. The authored table provides the initial timer; after
the first burst, the current implementation repeats every 20 frames.

There are two additional, currently inactive code paths. The old timed fleet
director `spawn_wave()` uses `fleet_tab`, introduces kinds by wave, adds up to
four divers later, and spawns a boss every tenth wave. Its `filler_on` table is
all zero, so the normal route does not call it. Likewise `spawn_gobj()` and
`go_chance`/`go_pick` describe hash-scattered ground objects but have no normal
call site; the active level uses explicit GROUND events. The W0 path
(`w0_level_step()`, `w0_spawn_wave()`) is compiled only with
`FLYOVER_W0_STAGE` and runs a finite debug stage.

### Scrolling and Scoring

`flight()` advances `dist` by 2 pixels per frame regardless of altitude.
`alt_at()` linearly interpolates the integer keyframes `(dist, altitude)`:
`(0,1000)`, `(4000,740)`, `(15000,560)`, `(21600,440)`, `(23000,340)`,
`(26400,190)`, `(31200,0)`; the final value holds. `biome_of()` selects the
biome at altitude thresholds 750, 450, and 200. `scroll_v()` selects ground
scroll speed 1, 2, or 3 px/frame at altitude thresholds 650 and 350. Ground
objects and structures use that scroll step; clouds use one additional pixel
per frame of parallax. Altitude gates ground-shot collisions. `draw_ground()`
selects the generated biome tilemap.

All score changes pass through `score_add()` and `chain_mult()`:

- Foe base values are in `foe_pts[]` (listed above); each kill adds 1 chain.
- Simple ground-object kills add 2 chain. Ordinary structure parts award 100
  points and 1 chain; parked-fighter, radar, and convoy-car destruction add
  200, 300, and 100 bonus points. Bridge-core destruction awards 2000 and 3
  chain.
- The multiplier is 1..8 at chain thresholds 0, 2, 5, 9, 14, 20, 27, and 35.
  The current multiplier applies to an award before that kill extends the
  chain. The chain expires after 120 frames; a nonfatal player hit halves it,
  while losing a life clears it.
- Bombs and boss shockwaves cap their combined chain additions at three via
  `CLEAR_CHAIN_CAP`. `hi_score` is session-local and survives a restart.

`damage_foe()`, `damage_gobj()`, `damage_gpart()`, `player_hit()`, and
`boss_shockwave()` own these award and damage transitions. `update()` owns the
attract, ship-select, pause, flight, and game-over state transitions.

### Source Caveats

These are executable-source observations to preserve or review when defining
parity, not fixes to FLYOVER:

- `level.h` says events are sorted, but the STRUCT at 47000 precedes a PIECE
  with trigger 46000. Since `level_step()` consumes one ordered cursor, that
  PIECE runs at 47000, not 46000.
- The FLAK comment calls `b` a burst interval. In the implementation it is
  the initial delay; subsequent bursts use a fixed 20-frame interval.
- The RADAR_BNK/GP_RADAR and BRIDGE/GP_FLANK comments describe speeding or
  firing turrets. `gstructs_update()` has no radar aura or flank firing; the
  only ground turret firing path is the simple GO_TURRET in `gobjs_update()`.
- `spawn_drop()` checks whether the player already has a shield for sentry
  drops; it does not check whether that sentry was unhurt.
- The level table labels later sections as farmland/forest stubs, but the
  altitude profile reaches 0 at 31200 and holds there. `biome_of()` therefore
  continues to select forest after that point; banners do not change biome.

## Building Blocks

V1 deliberately uses a small fixed vocabulary. Every reference below is a
stable ID, never a directory position.

- One player ship profile and a primary/optional secondary weapon pair are
  selected by the level header.
- Four movement types: LINEAR, BOUNCE_X, TRACK_PLAYER_X, and SCROLL_LOCKED.
  The one v1 boss has a fixed enter-to-hover phase in its BossProfile, then
  uses BOUNCE_X. No arbitrary path segments are in v1.
- Four fire patterns: STRAIGHT, AIMED, TRIPLE, and FAN. A missing fire behavior
  means no fire. There are no independent timers, random aim, or projectile
  scripts in v1.
- At most one BossProfile is supported per pack and a level may spawn that
  boss at most once. It uses BOUNCE_X plus one of the four fire patterns; no
  phase graph is serialized.
- A score profile and scroll profile are selected from ASET by the level.
- Animation has named IDLE, ATTACK, HIT, and DEATH clips. It may add the four
  fixed code effects BOB, FLASH, SQUASH, and FADE.
- The only level opcodes are SPAWN and WAIT_CLEAR. SPAWN can place one actor
  or a straight row/column using count and spacing; there is no formation
  bytecode.

### Level-Local Overrides

The level manifest has at most one override row per actor asset ID. It can
replace HP, the complete motion block, and/or the complete fire block for every
spawn of that actor in the level. The embedded motion and fire byte layouts are
identical to behavior kinds 2 and 3 in ASET. This lets the editor change
velocity/speed, movement type, pattern, projectile, tell, and cooldown without
rebuilding the ROM. FirePattern also carries projectile damage and hitbox
dimensions. It does not change sprite frames, actor hitboxes, weapon stats,
score rules, or animation clips.

Resolve values in this order: engine defaults; ASET actor profile and its
referenced blocks; complete override blocks for set mask bits; then event
position/count/spacing. An unset mask bit inherits the whole ASET value, never
selected fields of a block. For a fire override, pattern 0 with all other
bytes zero means no fire; patterns 1..4 use the complete ASET FirePattern
layout. Duplicate overrides for one asset ID, unknown IDs/mask bits, or
out-of-range block values reject the level. There are no per-instance
overrides in v1.

### Animation

Each animated asset may name four clips: `idle`, `attack`, `hit`, and `death`.
Each clip stores 1..32 frame ordinals into that asset's own immutable image
payload, ticks per frame, a loop mode, and effect parameters. IDLE is required
and defaults to loop. ATTACK, HIT, and DEATH default to one-shot when present.
If the requested clip is absent, use IDLE; a missing IDLE clip makes the
asset invalid. Clip frame ordinals address frames inside the already-resolved
asset; they are not asset IDs or directory indices.

Effects are deterministic code behavior, not image payloads. BOB is a
triangle-wave Y offset of 0..amplitude pixels over the clip cycle. FLASH
renders white for the configured ticks after the clip starts. SQUASH scales Y
by `(256 - percent*256/100)/256` for the clip and X by the reciprocal rounded
to Q8.8. FADE scales alpha linearly from 255 to 0 over its configured ticks.
An absent effect bit requires its parameter to be zero.

### Later

V1 excludes all other FLYOVER features: extra ships/loadouts, power levels,
charge shots and bombs, pickups and loot rules, FLYOVER-specific chain bonuses
and damage reactions, multiple boss types/phases, ground structures and flak,
altitude/biome switching, hash-based spawns, the eleven named FLYOVER piece
recipes, arbitrary paths, banners, audio, branches/loops, and scripted death
cascades. These need later block or opcode versions; do not smuggle them into
v1 reserved fields.

## Binary Formats

All integers are little-endian. Stable asset IDs and behavior IDs are u32,
nonzero, pack-wide keys; they are never reused. `0` means absent only in
fields explicitly marked optional. A directory can be reordered without
changing any ID. Tile cells store a stable u8 tile asset ID (`tile_id`), not a
directory index; `tile_id=0` means transparent/empty and nonzero IDs are never
reused. Every lookup is by ID equality.

### ASET and `SMAP` v1

The immutable asset pack is the raw payload of the ARC1 v2 `ASET` section,
not bytes linked into the guest ROM. Source confirms the limits and mapping:
`ARCADE1_ASSET_SIZE` in `src/arcade1/memory.h` is 128 MiB;
`src/arcade1/rom.c` accepts at most one ASET section with at most that many
raw bytes; `src/arcade1/memory.c` loads it at `ARCADE1_ASSET_BASE` (`0x60000000`).
The guest reads it through the read-only ASSET window. The separate ROM section
remains limited to 4 MiB. The existing host packer accepts
`packarc1 rom.bin aset.bin output.arc1 [--zlib]`; ARC1 v2 records stored size,
raw size, and CRC for each section, and the optional `--zlib` compresses the
sections independently. The 128 MiB limit applies to raw ASET bytes.

The ASET payload begins with a fixed 48-byte `SMAP` header:

| Offset | Type | Field / valid value |
|---:|---|---|
| 0 | bytes[4] | ASCII `SMAP` |
| 4 | u16 | version = 1 |
| 6 | u16 | header_bytes = 48 |
| 8 | u32 | total_bytes = exact raw ASET payload size |
| 12 | u32 | IEEE CRC-32 of bytes `[48,total_bytes)` |
| 16 | u64 | stable pack_id, nonzero |
| 24 | u32 | asset_dir_offset, 4-byte aligned |
| 28 | u16 | asset_count, 1..4096 |
| 30 | u16 | asset_entry_bytes = 32 |
| 32 | u32 | behavior_dir_offset, 4-byte aligned |
| 36 | u16 | behavior_count, 1..4096 |
| 38 | u16 | behavior_entry_bytes = 12 |
| 40 | u32 | string_table_offset, 4-byte aligned |
| 44 | u32 | string_table_bytes, at least 1 |

Asset directory entries are exactly 32 bytes:

| Entry offset | Type | Field / valid value |
|---:|---|---|
| 0 | u32 | stable asset_id, unique and nonzero |
| 4 | u8 | kind: 1 player, 2 enemy, 3 projectile, 4 tile, 5 effect |
| 5 | u8 | pixel_format: 1 = RGBA8888 |
| 6 | u8 | stable tile_id: 1..255 for kind 4; zero otherwise |
| 7 | u8 | frame_count: 1..32 |
| 8 | u32 | default_actor_profile_id; required for kind 2, zero otherwise |
| 12 | u32 | animation_set_id; zero means static/no animation |
| 16 | u32 | pixel_data_offset, 4-byte aligned |
| 20 | u32 | pixel_data_bytes, exactly `frame_count*width*height*4` |
| 24 | u16 | frame width, 1..1024 pixels |
| 26 | u16 | frame height, 1..1024 pixels |
| 28 | u32 | name_offset from string_table_offset |

Pixels are sequential frames, each row-major RGBA bytes in R,G,B,A order; no
per-frame padding. Names are NUL-terminated UTF-8 strings wholly inside the
string table. Tile IDs are unique in the pack. An asset ID and tile ID remain
unchanged when an asset is moved or another asset is added.

Behavior directory entries are exactly 12 bytes:

| Entry offset | Type | Field / valid value |
|---:|---|---|
| 0 | u32 | stable behavior_id, unique and nonzero |
| 4 | u8 | kind: 1 actor, 2 motion, 3 fire, 4 boss, 5 ship, 6 weapon, 7 score, 8 scroll, 9 animation set |
| 5 | u8 | schema version = 1 |
| 6 | u16 | parameter_bytes, exactly the size below (scroll/animation variable) |
| 8 | u32 | parameter_offset, 4-byte aligned |

All offsets point inside `total_bytes`; directories, strings, parameter
blocks, and pixels must not overlap. Directory rows sort by ID for canonical
output, but sorting is not identity. Reject duplicates, dangling references,
unknown required kinds, bad lengths, and CRC mismatch.

### V1 Behavior Blocks

The parameter data is little-endian and begins at the behavior entry's
`parameter_offset`. The kind field chooses exactly one layout. Zero reserved
bits/bytes are required. No block has an implicit reference to the previous
directory row.

**Actor profile, kind 1, 20 bytes**

| Offset | Type | Field / default |
|---:|---|---|
| 0 | u8 | hp, 1..255; default 1 |
| 1 | u8 | flags, bit0 boss; all other bits zero; default 0 |
| 2 | u16 | score, 0..65535; default 0 |
| 4 | u32 | motion_behavior_id; required |
| 8 | u32 | fire_behavior_id; 0 = no fire; default 0 |
| 12 | u32 | boss_behavior_id; required iff boss flag set, else 0 |
| 16 | u16 | centered hitbox width, 0..1024; zero uses asset frame width |
| 18 | u16 | centered hitbox height, 0..1024; zero uses asset frame height |

Animation is selected by the asset entry, not duplicated in the actor profile.
The level override is applied after this profile.

**Motion, kind 2, 16 bytes**

| Offset | Type | Field / valid value |
|---:|---|---|
| 0 | u8 | motion kind: 0 LINEAR, 1 BOUNCE_X, 2 TRACK_PLAYER_X, 3 SCROLL_LOCKED |
| 1 | u8 | flags = 0 |
| 2 | u16 | reserved = 0 |
| 4 | s16 | vx_q8.8 pixels/tick, -32768..32767; default 0 |
| 6 | s16 | vy_q8.8 pixels/tick, -32768..32767; default 0 |
| 8 | s16 | min_x pixels, 0..958 when used; otherwise 0 |
| 10 | s16 | max_x pixels, `min_x+1`..959 when used; otherwise 0 |
| 12 | s16 | target_y pixels, 0..539 for boss; otherwise 0 |
| 14 | u16 | hover_ticks, 0..65535 for boss; otherwise 0 |

Q8.8 velocities range -128..127.996 px/tick. LINEAR applies vx/vy directly;
unused bounds/target/ticks must be zero. BOUNCE_X requires nonzero vx, flips
its sign at min_x/max_x, and uses vy. TRACK_PLAYER_X moves horizontally
toward the player's center by at most `abs(vx)` per tick and vertically by
vy; bounds apply. SCROLL_LOCKED
adds the selected scroll profile's step to screen Y each tick, applies vx to
X, and bounces X at min_x/max_x; vy and target_y must be zero. A fixed ground
turret uses SCROLL_LOCKED with vx=0. A boss must use BOUNCE_X: its BossProfile
holds it descending by vy until hover_y, then the engine sets vy=0 and leaves
its horizontal bounce/fire behavior active. `hover_ticks=0` means hold
indefinitely; otherwise the boss exits downward when that duration elapses.

**Fire pattern, kind 3, 24 bytes**

| Offset | Type | Field / valid value |
|---:|---|---|
| 0 | u8 | pattern: 1 STRAIGHT, 2 AIMED, 3 TRIPLE, 4 FAN |
| 1 | u8 | flags = 0 |
| 2 | u16 | cooldown_ticks, 1..3600; default 60 |
| 4 | u16 | first_delay_ticks, 0..3600; default 0 |
| 6 | u16 | tell_ticks, 0..600; default 0 |
| 8 | u32 | projectile_asset_id, required stable ID |
| 12 | s16 | speed_y_q8.8, -32768..32767; default +3 px/tick for foes |
| 14 | s16 | speed_x_or_max_q8.8, -32768..32767 for STRAIGHT, 0..32767 for AIMED, zero for TRIPLE/FAN; default 0 |
| 16 | u16 | spread_step_q8.8, 0..32767; default 0 |
| 18 | u8 | damage, 1..255; default 1 |
| 19 | u8 | projectile hitbox width, 0..255; zero uses frame width |
| 20 | u8 | projectile hitbox height, 0..255; zero uses frame height |
| 21 | u8 | reserved = 0 |
| 22 | u16 | reserved = 0 |

STRAIGHT emits one projectile at `(speed_x,speed_y)`. AIMED emits one projectile
with `vx=clamp(speed_y*dx/max(abs(dy),1),-speed_x,speed_x)`; speed_x is a
nonnegative horizontal clamp. TRIPLE emits three shots with horizontal
velocities `-spread_step,0,+spread_step`. FAN emits five with
`-2*spread_step,-spread_step,0,+spread_step,+2*spread_step`. TRIPLE/FAN require
speed_x=0 and spread_step>0. All counts and aim arithmetic are integer; full
pattern defaults are STRAIGHT, one shot, cooldown 60, no tell, zero horizontal
speed, and projectile speed +3.

**Boss, kind 4, 12 bytes**

| Offset | Type | Field / valid value |
|---:|---|---|
| 0 | u16 | hover_y pixels, 0..539; default 80 |
| 2 | u16 | death_clear_damage, 0..65535; default 0 (no clear) |
| 4 | u16 | spawn_relief_ticks, 0..3600; default 0 |
| 6 | u16 | relief_invulnerability_ticks, 0..3600; default 0 |
| 8 | u16 | contact_damage, 0..255; default 1 |
| 10 | u16 | reserved = 0 |

V1 has at most one BossProfile in a pack and the level may spawn that boss at
most once. Its actor profile must set the boss flag, use BOUNCE_X, and select
FAN or another v1 fire pattern. Death clear damage is applied once to each
remaining enemy; it is not a command list.

**Ship, kind 5, 12 bytes**

| Offset | Type | Field / valid value |
|---:|---|---|
| 0 | u32 | player_asset_id, required stable ID of kind player |
| 4 | u16 | hull, 1..255; default 3 |
| 6 | u16 | move_speed_q8.8, 1..2048 (0.0039..8 px/tick); default 768 (3 px/tick) |
| 8 | u16 | centered hitbox width, 1..1024; default 12 |
| 10 | u16 | centered hitbox height, 1..1024; default 12 |

**Weapon, kind 6, 8 bytes**

| Offset | Type | Field / valid value |
|---:|---|---|
| 0 | u32 | fire_behavior_id, required stable ID of kind fire |
| 4 | u16 | reserved = 0; all damage comes from FirePattern |
| 6 | u16 | flags, bit0 automatic repeat; others zero; default 1 |

V1 has exactly one player asset, one ship profile, and one primary weapon
profile in its ASET pack. Secondary weapons are not supported in v1; the
level's `secondary_weapon_id` field must be zero. Charge, bombs, and weapon
upgrades are later-version features.

**Score, kind 7, 20 bytes**

| Offset | Type | Field / valid value |
|---:|---|---|
| 0 | u16 | chain_window_ticks, 1..3600; default 120 |
| 2 | u8 | multiplier_max, 1..8; default 1 |
| 3 | u8 | threshold_count, 1..8; default 1 |
| 4 | u16[8] | chain thresholds; threshold[0]=0, strictly increasing; unused values zero |

V1 scoring adds the actor profile's score on each kill, applies the current
multiplier, then increments the chain by one. The multiplier is 1 plus the
number of nonzero thresholds crossed (`chain >= threshold[i]`, `i>0`), capped
at multiplier_max. A chain resets after chain_window_ticks. Default
thresholds are all zero except threshold[0]=0, which gives multiplier 1 with
no progression.

**Scroll, kind 8, `4 + 8*N` bytes**

| Offset | Type | Field / valid value |
|---:|---|---|
| 0 | u8 | key_count N, 2..16 |
| 1 | u8 | reserved = 0 |
| 2 | u16 | reserved = 0 |
| 4+8*i | u32 | world-distance key, strictly increasing |
| 8+8*i | s16 | altitude, 0..1000 |
| 10+8*i | u8 | ground scroll step, 1..3 pixels/tick |
| 11+8*i | u8 | biome, 0..3 |

Interpolate altitude with signed integer division between keys; hold the last
key after its distance. Scroll step and biome are piecewise constant from a
key until the next. Default profile is two keys `(0,1000,1,0)` and
`(65535,1000,1,0)`.

**Animation set, kind 9, `4 + 16*C + 2*sum(frame_count)` bytes**

The 4-byte header is `u8 clip_count` (1..4), `u8 reserved=0`, `u16 total_bytes`.
Each 16-byte clip descriptor is:

| Offset | Type | Field / valid value |
|---:|---|---|
| 0 | u8 | clip: 0 IDLE, 1 ATTACK, 2 HIT, 3 DEATH; unique |
| 1 | u8 | loop: 0 LOOP, 1 HOLD_LAST, 2 ONCE |
| 2 | u8 | frame_count, 1..32 |
| 3 | u8 | effect mask: bit0 BOB, bit1 FLASH, bit2 SQUASH, bit3 FADE |
| 4 | u16 | ticks_per_frame, 1..600 |
| 6 | u8 | bob amplitude pixels, 1..32 if BOB; otherwise zero |
| 7 | u8 | flash ticks, 1..255 if FLASH; otherwise zero |
| 8 | u8 | squash percent, 1..75 if SQUASH; otherwise zero |
| 9 | u8 | reserved = 0 |
| 10 | u16 | fade ticks, 1..600 if FADE; otherwise zero |
| 12 | u32 | frame-list offset from animation-set start, 2-byte aligned |

The frame list has `frame_count` u16 ordinals, each less than the asset's
frame_count. IDLE is mandatory and defaults to LOOP; other clips default to
ONCE. Missing requested clips use IDLE. Effect-mask-clear parameters must be
zero. BOB uses `phase = elapsed_ticks % (2*cycle_ticks)` and
`offset = amplitude - abs(phase-cycle_ticks)*amplitude/cycle_ticks`, where
`cycle_ticks=frame_count*ticks_per_frame`. FLASH is white for the first
flash_ticks. SQUASH computes
`y_q8.8=round((100-percent)*256/100)` and
`x_q8.8=round(100*256/(100-percent))`; round positive values by adding half the
denominator before integer division. FADE linearly reduces alpha from 255 to 0
over fade_ticks. Absent animation_set_id means a single static frame with no
effects.

### Level Manifest and Tile Chunks

The level data is one `SMLV` manifest Project Store record plus one `SMTC`
tile chunk record per 90-row band. Project record type is `0x534D` for SMLV
and `0x5443` for SMTC; both use Project Store record version 1. The manifest
name is `shmup.level`; tile records use names such as `shmup.tile.000`. Names
are unique and at most 31 UTF-8 bytes. The manifest stores each tile chunk's
Project Store u32 record ID; those are store-local record links, not asset
references. All asset references remain stable IDs.

`tools/shmup_levelc.py` compiles a readable JSON source into a two-slot
Project Store save. The included 90-row example can be built and packed with:

```sh
python3 tools/shmup_levelc.py games/shmup/long_level.json \
  --aset build/shmup.aset --out build/shmup-level.sav
build/arcade1 run build/shmup.arc1 --project build/shmup-level.sav
build/arcade1 pack build/shmup.arc1 build/shmup-level.sav \
  -o build/shmup-packed.arc1
build/arcade1 run build/shmup-packed.arc1
```

The packed cartridge embeds the save as its Project Store seed and can run
without a separate `.sav`. A cartridge without an attached save or embedded
seed uses its built-in level. The compiler validates row widths, tile symbols,
events, overrides, and asset references before writing the save.

The manifest has an 80-byte header:

| Offset | Type | Field / valid value |
|---:|---|---|
| 0 | bytes[4] | ASCII `SMLV` |
| 4 | u16 | payload version = 1 |
| 6 | u16 | header_bytes = 80 |
| 8 | u32 | total_bytes, exact payload length |
| 12 | u32 | IEEE CRC-32 of bytes `[80,total_bytes)` |
| 16 | u64 | required ASET pack_id |
| 24 | u32 | seed, default `0x00000001` |
| 28 | u32 | selected ship_profile_id, required kind 5 |
| 32 | u32 | selected primary_weapon_id, required kind 6 |
| 36 | u32 | secondary_weapon_id, must be zero in v1 |
| 40 | u32 | selected score_profile_id, required kind 7 |
| 44 | u32 | selected scroll_profile_id, required kind 8 |
| 48 | u16 | tile_rows, 1..600 |
| 50 | u16 | event_count, 0..512 |
| 52 | u16 | override_count, 0..128 |
| 54 | u16 | tile_chunk_count, exactly `ceil(tile_rows/90)` (1..7) |
| 56 | u8 | timeline clock: 1 frames, 2 world-distance pixels; default 2 |
| 57 | u8 | flags = 0 |
| 58 | u16 | tile_columns = 30 |
| 60 | u32 | events_offset, exactly 80 |
| 64 | u32 | overrides_offset = `80 + 24*event_count` |
| 68 | u32 | tile_chunk_ids_offset = `overrides_offset + 48*override_count` |
| 72 | u64 | reserved = 0 |

Then come `event_count` 24-byte events, `override_count` 48-byte overrides,
and `tile_chunk_count` u32 Project Store record IDs in that order. Their final
byte must equal total_bytes; no trailing data. The complete manifest must be
at most 32768 bytes.

An event is exactly 24 bytes:

| Offset | Type | Field / valid value |
|---:|---|---|
| 0 | u32 | trigger in selected timeline units; default 0 |
| 4 | u8 | opcode: 1 SPAWN, 2 WAIT_CLEAR |
| 5 | u8 | flags = 0 |
| 6 | u8 | count: SPAWN 1..16; WAIT_CLEAR 0 |
| 7 | u8 | reserved = 0 |
| 8 | u32 | SPAWN actor asset_id, nonzero; WAIT_CLEAR zero |
| 12 | s16 | x pixels, -2048..2047; WAIT_CLEAR zero |
| 14 | s16 | y pixels, -2048..2047; WAIT_CLEAR zero |
| 16 | s16 | spacing_x pixels, -2048..2047; WAIT_CLEAR zero |
| 18 | s16 | spacing_y pixels, -2048..2047; WAIT_CLEAR zero |
| 20 | u32 | reserved = 0 |

SPAWN creates `count` copies at `(x+i*spacing_x,y+i*spacing_y)`; defaults are
count 1 and zero spacing. A boss is an ordinary SPAWN of the one asset with a
boss profile and count 1. WAIT_CLEAR blocks later events until no live enemy
remains. Events are ordered by nondecreasing trigger; equal-trigger events
execute in stored order. Any unused WAIT_CLEAR field must be zero.

An override is exactly 48 bytes:

| Offset | Type | Field / valid value |
|---:|---|---|
| 0 | u32 | actor asset_id, nonzero and unique in table |
| 4 | u16 | mask: bit0 HP, bit1 motion, bit2 fire; all other bits zero |
| 6 | u16 | HP, 1..255 if bit0; otherwise zero |
| 8 | bytes[16] | complete Motion block if bit1; otherwise all zero |
| 24 | bytes[24] | complete FirePattern block if bit2; otherwise all zero |

The embedded Motion and FirePattern blocks use the exact layouts, enum values,
and ranges above. Thus speed edits replace vx/vy in the motion block, and
cooldown edits replace `cooldown_ticks` in the fire block. A fire override
with pattern 0 disables firing and requires every other FirePattern byte to be
zero. A boss motion override must remain BOUNCE_X so its fixed enter/hover
phase is defined. The actor asset ID and every referenced projectile asset ID
remain stable IDs.

Each `SMTC` chunk contains all three layers for one contiguous row band, with
at most 90 rows. The manifest's chunk-reference order is row-band order;
chunk `i` has `first_row=90*i` and `row_count=min(90,tile_rows-first_row)`.
Its fixed header is 64 bytes:

| Offset | Type | Field / valid value |
|---:|---|---|
| 0 | bytes[4] | ASCII `SMTC` |
| 4 | u16 | payload version = 1 |
| 6 | u16 | header_bytes = 64 |
| 8 | u16 | first_row, 0..599 |
| 10 | u16 | row_count, 1..90 |
| 12 | u8 | columns = 30 |
| 13 | u8 | layer_count = 3 |
| 14 | u16 | flags = 0 |

Three 16-byte layer descriptors follow at offsets 16, 32, and 48:

| Descriptor offset | Type | Field / valid value |
|---:|---|---|
| 0 | u8 | layer: 0 ground, 1 decor, 2 overlay; exactly once each |
| 1 | u8 | encoding = 1 (row-bounded RLE) |
| 2 | u16 | reserved = 0 |
| 4 | u32 | row_offsets_offset, 4-byte aligned |
| 8 | u32 | data_offset, 4-byte aligned |
| 12 | u32 | data_bytes |

Each row-offset table has `row_count+1` u16 entries, relative to its layer's
data_offset. First offset is zero, final offset equals data_bytes, and offsets
are nondecreasing. `data_bytes` is at most 5,400, so u16 offsets suffice.
Each row is an independent stream of two-byte tokens:
`u8 run_length` (1..30), `u8 tile_id` (0 empty, otherwise stable tile ID from
ASET). Runs must sum to exactly 30 cells per row and may not cross rows.
There are no defaults for omitted cells or layers: all three layers and every
row must be encoded. Tiles draw ground, then decor, then overlay; zero is
transparent. Offsets are relative to the start of the SMTC payload. All
padding bytes are zero. Within each layer, place the row-offset table, pad to
the next 4-byte boundary, place the token data, then pad to the next 4-byte
boundary before the next layer. Total chunk bytes must be 4-byte aligned.
Rows at or beyond `tile_rows` have no tile-layer draw and reveal the level's
plain background color.

### Load Validation and Limits

Validate the ARC1 image first, then ASET/SMAP, then SMLV and every SMTC record.
Check all versions, lengths, CRCs, record types, bounds, reserved fields,
IDs, and references before starting simulation. A mismatched pack_id, missing
chunk record, unknown v1 opcode/block, malformed RLE row, or capacity failure
rejects the level; never truncate, substitute a neighboring asset, or treat an
ID as an array index. The editor reports a visible load/save error.

### Save Frame and Chunk Reuse

Saving a level is one guest-frame batch: issue CREATE/UPDATE commands for all
changed tile chunks, then UPDATE the SMLV manifest last, and PRESENT once.
`arcade1_project` sets one `commit_pending` flag for successful mutations;
`arcade1_run_frame()` calls `arcade1_project_end_frame()` after the guest
PRESENT, and that calls `arcade1_store_commit()` once. Thus a successful save
becomes one complete Project Store slot snapshot, not one flash commit per
record or one record per frame. Check payload-size bounds and existing record
metadata, check every command status, and show success only after all commands
have been accepted. The guest ABI has no query for available slot capacity;
the host reports `NO_SPACE` or `TOO_MANY` if the batch does not fit. The
alternating-slot commit preserves the previously committed slot if the
physical commit fails.

Keep each existing Project Store record ID. Built-in levels use deterministic
chunk names `shmup.tile.000` through `shmup.tile.006`; FIND those names and
UPDATE existing records, creating only missing bands. The manifest's chunk-ID
list is rewritten to the same IDs plus any newly created bands. The guest
Project Store API has no delete command, so unused records are retained and
still count toward the 64-record and 64 KiB limits.

The current guest ABI coalesces successful writes into one frame commit but
does not roll back earlier in-memory mutations if a later record command in
that frame fails. A writer must preflight enough capacity that the batch is
expected to succeed; if any command fails, it must report failure and reload
the committed level before further edits. A future transactional batch API
would be needed to guarantee rollback after an unexpected mid-batch command
failure.

### In-ROM Editor

The title menu offers Play and Edit. In Edit, the D-pad moves the map cursor;
Select cycles the three tile layers and the enemy layer. A paints the selected
tile or places the selected enemy group, and B erases/removes. A plus a D-pad
direction resizes the tile selection without painting. On a tile layer,
Select plus left/right changes the tile ID. On the enemy layer, Select plus
up/down changes group count and Select plus left/right changes horizontal
spacing. D-pad actions occur once on press, wait 15 frames, then repeat every
4 frames. Select cycles layers on release unless it is combined with a
direction. A and B paint/place or erase/remove on release; using a direction
or Start while either is held cancels that action.

Releasing Start saves all edited tile chunks and the SMLV manifest in one
guest frame. B+Start reloads the Project Store level; if there are unsaved
changes, confirm with A or cancel with B. A+Start begins a test run at the
cursor's map row and horizontal position, even if the buttons are pressed in
either order; the row is converted through the loaded scroll profile to the
corresponding frame/world-distance trigger.
Start during test play returns to the editor at the same cursor position.
Saving copies the original manifest header and opaque override records, so
fields the editor cannot edit are preserved byte-for-byte.

The guest API has no rollback command or slot-capacity query. If a multi-record
save fails after earlier commands were accepted, the machine may commit those
earlier staged changes at frame end. The editor reports the error; reload the
stored level before continuing.

## Runtime Rules (FLYOVER Reference)

These are source values for the engine contract, not all features required by
minimal v1.

| Rule | Runtime value | FLYOVER source |
|---|---|---|
| Screen / HUD | 960x540 pixels; HUD is 32 pixels high. | `SCREEN_W`, `SCREEN_H`, `HUD_H` |
| Tile grid | 32x32 pixels; 30 columns fill 960 pixels. | `BG_TILE_TS`, `BG_TILE_COLS`, `draw_ground()` |
| World distance | +2 distance pixels per active flight tick; pause freezes it. | `DIST_STEP`, `flight()`, `update()` |
| Ground scroll | 1, 2, or 3 screen pixels per tick at altitude bands. | `scroll_v()`, `flight()` |
| Level row mapping | `x=column*32`; `y=540-32-32*row+scroll`. Row 0 starts at y=508; larger row numbers move toward the top, then increasing scroll moves rows down. | W0 debug map: `w0_row_y()`, `w0_draw_ground()` |

The row formula is the finite W0 stage's source mapping, guarded by
`FLYOVER_W0_STAGE`. The normal FLYOVER backdrop also uses 30x32-pixel tiles,
but it is a scrolling background strip rather than the finite authored level
map; `draw_ground()` computes that presentation.

### Hitboxes

`overlap()` is strict axis-aligned rectangle overlap. In the normal A2 build,
`player_box()` uses a 12x12 box at `(px+6,py+6)` inside the 24x24 player cell.
`foe_box()` returns centered boxes, separate from sprite dimensions:

| Foe | Hitbox |
|---|---:|
| Diver | 18x20 |
| Weaver | 22x22 |
| Sentry | 24x24 |
| Dart | 12x12 |
| Tank | 64x36 |
| Ace | 22x22 |
| Shark | 24x24 |
| Slime | 12x12 |
| Jack | 48x36 |
| Boss | 96x96 |

`shot_box()` uses 4x12 for a normal player bolt, 6x16 for a player shot whose
damage exceeds 1, and 4x10 for an enemy projectile. `drop_box()` is 24x24.
`collide()` consumes a player shot after its first target hit in pool order.

### Damage and Lives

| Source / target | Damage rule | FLYOVER source |
|---|---|---|
| Normal player bolt | 1 damage. | `ship_def.bolt_dmg`, `fire_bolt()`, `damage_foe()` |
| Charged player bolt | Delta 2, Needle 2, Bulwark 3. | `ships[]`, `fire_heavy()` |
| Enemy projectile | 1 damage per hit. | `fire_needle()`, `fire_aimed()`, `fire_spray()`, `fire_twin()`, `fire_arc()`, `fire_sniper()`, `fire_mine()`, `fire_ground()`, `flak_update()` |
| Bomb vs foes | Delta 3, Needle 2, Bulwark 5 to each live foe; enemy projectiles are cleared. | `ships[]`, `use_bomb()` |
| Low-altitude bomb vs simple ground object | 4 damage. | `use_bomb()`, `damage_gobj()` |
| Ram vs ordinary foe | Foe dies; player loses 2 hull. | `collide()`, `player_hit()` |
| Ram vs boss | Boss loses 3 HP; player still loses 2 hull unless shielded. | `collide()`, `damage_foe()`, `player_hit()` |

Simple ground objects have 3 HP (turret) or 4 HP (building). Multipart parts
use their initialized HP: parked fighter 2; bridge flank 3 and core 6; radar
and bunker 4; convoy car 4. Player bolts subtract their damage from the struck
object/part. `damage_gobj()` and `damage_gpart()` own those transitions.

`reset_flight()` starts with 3 lives, full ship hull, score 0, player top-left
`(468,500)`, and 90 frames of initial invulnerability. The selected FLYOVER
ship hulls are Delta 3, Needle 2, and Bulwark 5 (`ships[]`). A nonfatal hit
grants 60 invulnerable frames; a shield absorbs a hit and grants 45. On losing
a life, `player_hit()` restores full hull, recenters the player at `(468,500)`,
and grants 150 frames of invulnerability. These values are frame counts at 60
Hz.

### Despawn and End Conditions

| Object | Despawn condition | FLYOVER source |
|---|---|---|
| Foe | y > 540 except AMBUSH; y < -320; CROSS paths also despawn at x < -360 or x > 1320. | `foes_update()` |
| Projectile | y < -48 or y > 548 or x < -24 or x > 984. | `shots_update()` |
| Pickup | y > 540. | `drops_update()` |
| Simple ground object | y > 540. | `gobjs_update()` |
| Ground structure | anchor y > 600. | `gstructs_update()` |

The normal FLYOVER route has no level-win transition: `level_step()` consumes
its last authored event, but `update()` continues flight until the player
loses. `player_hit()` sets state 2 (GAME OVER) when lives reach zero. The W0
debug stage does have an explicit `W0_EV_STAGE_END`: `w0_level_step()` sets
`w0_stage_clear`, and `w0_draw_overlay()` displays STAGE CLEAR. Minimal v1
uses the corresponding rule: level win when the event cursor is exhausted and
the live enemy count is zero; level loss when lives reach zero. A final
WAIT_CLEAR makes the clear condition explicit and deterministic.

### Minimal V1 Engine Decisions

The engine applies these v1 rules even where the behavior reference differs:

- Start with 3 lives, the ShipProfile's full hull, player top-left `(468,500)`,
  and 90 initial invulnerable ticks. A nonfatal hit grants 60 invulnerable
  ticks; losing a life restores full hull, recenters at `(468,500)`, and grants
  150 invulnerable ticks.
- Enemy shots apply FirePattern.damage and use the FirePattern projectile
  hitbox (4x10 in the fixtures), separate from the projectile asset's frame
  dimensions (the enemy projectile renders as a 10x10 red/orange/cream shape).
  The player's collision box is the ShipProfile centered 12x12 hitbox inside
  the 24x24 ship cell.
- A nonfatal hit halves the score chain (rounding down); losing a life clears
  the chain and its timer. Invulnerable ticks protect against both enemy shots
  and ramming. Collision checks use the value at the start of the active PLAY
  tick; the counter decrements at the end of that tick when it was positive at
  the start. A hit therefore grants the full following 60 or 150 protected
  ticks.
- The player is rendered only when invulnerable ticks are zero or
  `((invuln / 4) & 1) == 0` (4 ticks visible, 4 ticks hidden).
- Player ramming a normal enemy kills it and costs the player 2 hull. It awards
  no score, does not increment `kills`, and does not extend the chain. A boss
  is not killed or damaged by ramming; its BossProfile `contact_damage` is
  applied to the player instead.
- Player movement uses sub-pixel Q8.8 `px_fp`/`py_fp` and adds or subtracts the
  ShipProfile `move_speed_q8_8` per input direction. Clamping X and Y
  separately, it stays within X 0..`960 - player_width` and Y 34..`540 -
  player_height`. Observable integer top-left `px`/`py` are derived from the
  fixed-point position (`px_fp >> 8`, `py_fp >> 8`); collision and drawing use
  those integer positions, not a rounded replacement for the fixed point.
- The world-distance clock advances exactly 2 pixels per active simulation
  tick; win/lose screens freeze simulation and do not advance distance.
- Rows beyond the finite tile map draw no map layers; the configured plain
  background remains visible.
- FirePattern.damage is the sole source of projectile damage. WeaponProfile's
  damage word is reserved and must be zero.
- There is one primary weapon and no secondary weapon; `secondary_weapon_id`
  must be zero.

### V1 Runtime State and End Screens

The game exposes these file-scope status values:

| `state` | Meaning |
|---:|---|
| 1 | PLAY: simulation, playfield and HUD are drawn. |
| 2 | WIN: event cursor exhausted and no enemy remains; STAGE CLEAR screen. |
| 3 | LOSE: lives reached zero; GAME OVER screen. |
| 4 | LOAD ERROR: ASET or level validation failed. |

The level wins when its event cursor is exhausted and `enemies_alive == 0`; a
final `WAIT_CLEAR` holds the cursor until the field is clear. Losing the last
life sets `state=3` and `lives=0`/`player_hull=0`. WIN and LOSE draw a full
screen with the title (`STAGE CLEAR` or `GAME OVER`), final score, and
`PRESS START`. Simulation is frozen while either screen is shown.

In WIN or LOSE, a fresh press of BTN_START (`start` in an input script, with
the previous frame's pad released) calls the same reset path used at boot:
state PLAY, frame/world distance/scroll zero, ship recentered with full hull,
3 lives, 90 invulnerability ticks, cooldown zero, score/kills/shots/chains
zero, event cursor zero, and all shot/enemy pools cleared. The map and loaded
profiles stay resident; holding START does not continuously reset.

`games/shmup` has two builds from the same source. The default build embeds the
90-row test level: four visible tile IDs (ground `0x21`, water `0x22`, sand
`0x23`, stone `0x24`), 20 bat waves alternating single bats and rows of 3-5 at
distance triggers 0..7040, and a final `WAIT_CLEAR` at 7200 (frame 3600, 60 s).
The tiny test build defines `SHMUP_TINY_LEVEL` (`games/shmup/shmup_tiny.c`) and
embeds the annotated 1-row example below. `tools/validate_shmup_example.py`
generates both fixtures, the shared ASET (including the distinct 10x10 enemy
projectile), and `games/shmup/shmup_levels.h`.

`make test` validates/builds both fixtures, checks `-Wall -Wextra -Wpedantic`,
smoke-runs both, asserts scripted win/restart and loss states, and compares the
golden hash files `games/shmup/golden_win.txt` (tiny fixture, 400 frames:
win at 300, START restart at 350) and `games/shmup/golden_loss.txt` (test level,
2560 frames: loss at 2546). The input scripts are
`games/shmup/win_input.txt` and `games/shmup/loss_input.txt`.

## Determinism and Store Budget

Simulation runs at 60 Hz. Timelines, positions, collision, and score are
integer. Motion uses signed Q8.8 pixels/tick; multiply with a 64-bit
intermediate, divide signed values by truncation toward zero, and clamp only
at the documented movement bounds. No floating point is permitted.

The level seed initializes the v1 stream once at level start:
`state = state * 1664525 + 1013904223` modulo 2^32; each random value is
`state >> 16`. Consume random values only in simulation and in documented
event/actor order, never in drawing. V1's four motions and four fire patterns
need no random values. Pool allocation, event ordering, collision ordering,
fixed-point rounding, and PRNG consumption are replay-visible contracts.

The live Project Store limits from `src/arcade1/store.h` are 32,768 payload
bytes per record, 65,536 bytes per active slot, 64 records, and 4-byte payload
alignment. A slot uses a 40-byte header and a 56-byte directory entry per
record. For stored payload sizes `p[i]`, the slot usage is
`40 + 56*N + sum(align4(p[i]))`; it must not exceed 65,536. The second slot is
the crash-safe mirror, not extra capacity.

Each tile chunk has 30 columns and all 3 layers. A row with no adjacent
matching tile IDs uses 30 two-byte RLE tokens = 60 bytes per layer. For R rows,
the worst-case chunk payload is:

`64 + 3*(align4(2*(R+1)) + align4(60*R))` bytes

where each layer's row-offset table and token stream are independently padded
to 4-byte alignment, and 64 is the SMTC header/descriptors. For 90 rows this
is `64 + 3*(align4(182)+align4(5400)) = 16,816` bytes; for the final 60-row
band it is `64 + 3*(align4(122)+align4(3600)) = 11,236` bytes. Both fit the
32 KiB record limit.

| Map size | Tile records | Uncompressed RLE worst case | Project Store usage | Result |
|---|---:|---:|---:|---|
| 30x90, 3 layers | 1 | 16,816-byte chunk | 17,052 bytes including one 84-byte manifest, 2 directory entries, header, and alignment | Fits both limits |
| 30x600, 3 layers | 7 (six 90-row bands + one 60-row band) | 112,132-byte chunks total | 112,728 bytes including 108-byte manifest, 8 directory entries, header, and alignment | Each record fits; total slot does not |
| 30x600, 3 layers, average run length 2 | 7 | 58,132-byte chunks total | 58,728 bytes including manifest, directory, header, and alignment | Fits; leaves 6,808 bytes for events/overrides and other records |

The 600-row average-run example is a concrete compression target, not a
guarantee. Reject a map when actual encoded chunks, manifest, directory, and
other records exceed either limit; never truncate or silently drop rows. The
manifest additionally obeys
`80 + 24*event_count + 48*override_count + 4*tile_chunk_count <= 32768`.
It caps events at 512, overrides at 128, and tile rows at 600. The total
64-record limit includes the manifest and every chunk.

ASET bytes are not Project Store bytes and are not part of the 4 MiB ROM
section. The source-defined raw limits are 4 MiB for ROM and 128 MiB for ASET;
ARC1 v2 may zlib-compress either section independently. This is a cartridge
format bound, not a promise that a 128 MiB asset pack is practical.

## Worked Examples

The numeric IDs below are illustrative stable IDs, not shipped FLYOVER IDs.
They are keys, not indices.

### DRAGON Bat

Pack ID `0x445241474F4E0001` identifies the DRAGON pack family. Bat asset ID
`0x01000001` and enemy projectile asset ID `0x02000002` are stable u32 keys. The bat
asset points to actor profile `0x00001002` and animation set `0x00009001`.
Its profile sets HP 1, score 100, motion `0x00002002`, and fire `0x00003002`.
That motion is BOUNCE_X at +1 px/tick horizontally and +1 px/tick vertically,
bounded by X=32..928. Its STRAIGHT fire block emits projectile `0x02000002`
downward at 3 px/tick every 45 ticks. IDLE loops; ATTACK, HIT, and DEATH may
be present as one-shots. Reordering ASET directory rows does not alter either
asset ID or the level reference.

### FLYOVER Ground Turret

In pack `0x464C594F00000001`, turret asset ID `0x01000010` points to actor
profile `0x00001010`, motion `0x00002010`, and fire `0x00003010`. The profile
sets HP 3 and score 150. Motion is SCROLL_LOCKED with vx=0; the selected scroll
profile supplies its downward screen motion. The AIMED fire block uses
projectile ID `0x02000010`, speed 3 px/tick, maximum horizontal speed 3
px/tick, first delay 70, and cooldown 110. This is the minimal-v1 version of
FLYOVER's turret: it preserves aimed fire but intentionally omits the source's
two-shot burst and `x`-dependent timers, which need a later burst block.
SPAWN stores `asset_id=0x01000010`, never FLYOVER's enum value or an ASET row.

### FLYOVER First Fleet Wave

This is the first two-diver row computed by `spawn_wave()` in the dormant
timed fleet director, not a claim that the normal authored route calls it
(`filler_on` is zero). On its first call `wave` is 0, so `base=30`; then wave
increments to 1. The deterministic formula gives positions `(54,-32)` and
`(138,-84)`. V1 represents that row with one SPAWN event: trigger 360
world-distance pixels, diver asset ID `0x01000002`, count 2, x=54, y=-32,
spacing_x=84, spacing_y=-52. A following WAIT_CLEAR at trigger 360 waits for
both divers. This captures the first-wave spawn layout without importing
FLYOVER's disabled director or later wave-composition logic.

### Complete Tiny Level: Annotated Hex

This level uses the DRAGON pack ID above. It has one 30-column row, one
SPAWN, one WAIT_CLEAR, and a complete-block override that changes the bat to
HP 2, BOUNCE_X at 1 px/tick on both axes, and TRIPLE fire with a 30-tick
cooldown, damage 1, and a 4x10 projectile hitbox. The tile chunk's ground row
is all stable tile ID `0x21`; decor and overlay are empty. In an empty store,
write the tile chunk first as Project Store record ID 1, then the manifest as
record ID 2. The manifest refers to chunk record ID 1. Its payload is 180
bytes; its CRC field is CRC-32 over bytes 0x50..0xB3 (`0xCB24058E`).

SMLV manifest (offsets on the left are annotations, not stored bytes):

```text
0000: 53 4D 4C 56 01 00 50 00 B4 00 00 00 8E 05 24 CB
0010: 01 00 4E 4F 47 41 52 44 78 56 34 12 01 10 00 00
0020: 01 20 00 00 00 00 00 00 01 30 00 00 01 40 00 00
0030: 01 00 02 00 01 00 01 00 02 00 1E 00 50 00 00 00
0040: 80 00 00 00 B0 00 00 00 00 00 00 00 00 00 00 00
0050: 00 00 00 00 01 00 01 00 01 00 00 01 E0 01 78 00
0060: 00 00 00 00 00 00 00 00 58 02 00 00 02 00 00 00
0070: 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00
0080: 01 00 00 01 07 00 02 00 01 00 00 00 00 01 00 01
0090: 20 00 A0 03 00 00 00 00 03 00 1E 00 00 00 00 00
00A0: 02 00 00 02 00 03 00 00 00 01 01 04 0A 00 00 00
00B0: 01 00 00 00
```

Offsets 0x00..0x4F are the header: `SMLV`, v1, 80-byte header, 180 total
bytes, CRC `0xCB24058E`, pack ID, seed `0x12345678`, ship profile `0x1001`,
primary weapon `0x2001`, no secondary, score profile `0x3001`, scroll profile
`0x4001`, one tile row, two events, one override, one tile chunk, distance
clock, 30 columns, and offsets 0x50/0x80/0xB0. At 0x50, SPAWN uses stable bat
ID `0x01000001` at (480,120); at 0x68, WAIT_CLEAR triggers at distance 600.
The override at 0x80 has mask 0x0007, HP 2, a full 16-byte Motion block at
0x88, and a full 24-byte FirePattern block at 0x98. It sets BOUNCE_X velocities
to 1 px/tick and TRIPLE cooldown to 30, damage to 1, and projectile hitbox to
4x10. The final u32 at 0xB0 is tile-chunk
record ID 1.

SMTC chunk (88-byte record payload; its Project Store directory CRC is
`0x8BB4070B`):

```text
0000: 53 4D 54 43 01 00 40 00 00 00 01 00 1E 03 00 00
0010: 00 01 00 00 40 00 00 00 44 00 00 00 02 00 00 00
0020: 01 01 00 00 48 00 00 00 4C 00 00 00 02 00 00 00
0030: 02 01 00 00 50 00 00 00 54 00 00 00 02 00 00 00
0040: 00 00 02 00 1E 21 00 00 00 00 02 00 1E 00 00 00
0050: 00 00 02 00 1E 00 00 00
```

The three descriptors name ground/decor/overlay. Each row-offset pair is 0,2;
each RLE token covers 30 cells. `0x21` is a stable tile ID resolved by ASET,
not the tile's directory position. The SMLV and SMTC records together consume
420 bytes in an otherwise empty Project Store slot, including its 40-byte
header, two 56-byte directory entries, and 4-byte alignment.

The ASET also carries the player bolt `0x02000001` (yellow 4x12) and a
distinct enemy projectile `0x02000002` (red/orange/cream 10x10). The enemy
projectile's FirePattern hitbox is 4x10; its 10x10 asset frame is only its
rendered shape. The test level's tile IDs `0x21` through `0x24` are the same
four keys resolved by this ASET.

Run the standalone fixture builder/validator with
`python3 tools/validate_shmup_example.py` (add
`--write-header games/shmup/shmup_levels.h --write-aset build/shmup.aset`
to regenerate the embedded level header and ASET). It checks the ASET/ARC1
tables and CRCs, behavior references, override blocks, level events, tile-layer
RLE, Store limits, the tiny hex printed above, and the test-level header
against the generated bytes. Output:

```text
ARC1 v2: 20993 bytes; ROM 1 byte; ASET 20936 bytes; section CRCs OK
SMAP: 20936 bytes; 8 stable assets, 9 behavior blocks; CRC OK
SMLV tiny: 180 bytes; CRC32 0xCB24058E; 2 events, 1 complete override
SMTC tiny: 88 bytes; 30x1x3 RLE; Project Store CRC32 0x8BB4070B
SMLV test: 588 bytes; CRC32 0xF322769E; 21 events, 90 rows
SMTC test: 3292 bytes; 30x90x3 RLE; Project Store CRC32 0xD7EE0573
Project Store: tiny 420/65536, test 4032/65536 bytes; per-record limits OK
Tile budget: 90-row chunk 16816 bytes; 600-row average-run slot 58728/65536 bytes
Documented hex: matches generated SMLV and SMTC
Generated levels header: matches games/shmup/shmup_levels.h
PASS: tiny and test Shmup v1 fixtures
```