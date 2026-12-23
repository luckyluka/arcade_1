# FLYOVER visual diagnosis (F0)

Baseline captured 2026-12-23. Build + level_lint + attract/demo all pass.

## Captured frames
- `notes/frame_1.png` — game start (stratosphere, no enemies, opening lull)
- `notes/frame_600.png` — first enemy formation (dist 1200, PIECE_WALL)
- `notes/frame_1200.png` — first projectile-heavy section (dist 2400, PIECE_RAIN)
- `notes/frame_6000.png` — peak 1 (dist 12000, sky biome, formations)
- `notes/frame_12000.png` — peak 2 (dist 24000, sky biome)
- `notes/frame_21600_ground.png` — ground structure section (dist 43200, farmland, airstrip)
- `notes/frame_42000_boss.png` — boss section (dist 84000, boss #1)

## Cause-by-cause problem list

### Asset scale
- Enemy sprites are nearly player-sized: player 40px, foe_a/foe_b/sentry 36px, tank 48px, ace 40px, dart 28px. A normal formation (e.g. PIECE_WALL ~8 divers) fills most of the playfield width with large sprites.
- Explosions: boom_small 32px, boom_big 64px — large relative to enemies.
- Projectiles (bolt/needle 20px, orbs 16px) are reasonably small.

### Scene composition
- Formations are authored (11 piece types) but many spawn as horizontal rows (WALL, RAIN, SWEEP) with identical spacing/timing, reading as "stamped" rows.
- Player sits among enemies of similar or larger size; little breathing room.

### Background rendering
- Four biomes (sky, farmland, forest, stratosphere) with ground band + field texture (gfield 8 shades). The ground is a horizontal band with a field pattern — low information density, large flat areas.
- No far/mid/near parallax beyond the ground band scroll; the whole scene reads as one flat plane.

### Lack of environmental detail
- Ground structures (airstrip, bridge, radar, convoy) are single sprites on terrain with no surrounding objects, shadows, or supporting detail.
- Biomes differ by palette/field pattern but not by recognizable medium/small objects (buildings, vehicles, vegetation, debris).

### Palette
- Blue dominates the sky biome (the default/longest section, dist 0–43200). Ground uses 8 shades of one hue family. Limited material separation between terrain, structures, enemies, player.

### Enemy formation layout
- Formations are deterministic and varied in type, but within a piece enemies often share spawn x timing and movement phase, producing uniform rows.
- No variation in enemy scale within a formation (all same kind).

### Insufficient simultaneous activity
- Enemy fire, player fire, explosions, pickups, structures, and effects exist but rarely overlap in a single frame; pieces are spaced with SILENCE gaps. A projectile-heavy frame (RAIN) has bullets but few other categories.
- Boom effects are large and can occlude; no small debris/smoke particles.

## Summary
The dominant problems are (1) enemy sprites too large relative to playfield, (2) backgrounds are low-information flat bands, and (3) formations stamp identical sprites in rows. Palette and effect density are secondary. The compositor appears to support scaling, transparency, and multi-layer scroll already; no compositor change is obviously required yet (deferred to F10).
