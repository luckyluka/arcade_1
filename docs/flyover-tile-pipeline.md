# FLYOVER: stage 1 sprite set (spec + card A1)

Status: proposal. Placeholder-grade art (see "process before polish" in `flyover-tile-pipeline.md`): clearly better than today's ships, readable and consistent, not final art.
Real art can replace any sprite later by dropping a file with the same name into `art/sprites/`.

## 1. Goal
One complete, coherent set of ships and gameplay sprites for **stage 1 (jungle river and town)**, generated deterministically, at the final gameplay scale (W = 48 px, the player ship width),
with names, ids, frames and hard points the game and the stage tools can rely on. Not wired into the game in this card.

## 2. Style rules (apply to every sprite)
- Top-down view, light from the top-left. Aircraft: player nose up, enemies nose down (flying toward the player), unless stated.
- 1 px outline in a dark tone of the sprite's own ramp (not pure black). 1 px light rim on top and left edges.
- Shading with 3 to 4 tones per material; at most about 24 colours per sprite. Panel lines, canopy glint, engine glow where relevant.
- Mirror symmetry for aircraft (exact), asymmetry only for deliberate details.
- Colour language: player is cool (blue, white, cyan, orange engine glow); enemy aircraft are warm (red, orange, dark grey, olive) so they pop against green jungle; ground targets are khaki and
  grey with red markings and a stronger outline (they sit on green); bosses are rust red and steel. Player bullets cyan/white; enemy bullets orange/yellow/pink with a dark rim.
- Ground is calmer than sprites: sprites must always be the most contrasting thing on screen.
- Original designs only; the look is "arcade vertical shmup" (jets, helicopters, gunboats, walkers), not copies of any existing game's art.
- Aircraft get a separate **shadow sprite** (the silhouette at about 45% alpha); the game draws it offset about (+8, +12) px.

## 3. Roster for stage 1 (sizes derived from W = 48; width x height in px)

| name | role | size | frames |
|---|---|---|---|
| `ship_player` | player jet | 48 x 60 | bank left / centre / right, each with 2 engine-flame frames (6); shadow (1); palette-swap recolour for player 2 |
| `shot_p1` `shot_p2` `shot_p3` | player shots, power levels 1-3 | 6x16, 10x20, 16x28 | 2-frame pulse each |
| `missile_p` | player homing missile | 8 x 20 | 16 angles |
| `fx_muzzle` | muzzle flash | 12 x 12 | 3 |
| `fx_bomb_blast` | player bomb | 160 x 160 | 8 (expanding ring and glow) |
| `e_scout` | small fast fighter | 30 x 34 | 1 (+ shadow) |
| `e_interceptor` | mid fighter | 40 x 46 | bank left / centre / right (3) (+ shadow) |
| `e_heli` | gunship helicopter | 56 x 56 | rotor 4 frames (+ shadow) |
| `e_carrier` | large bomber that drops pickups | 112 x 84 | 1 + damaged (2) (+ shadow) |
| `e_drone` | small spinning drone | 20 x 20 | spin 4 |
| `g_turret_base` `g_turret_barrel` | ground gun turret | 36x36 base, barrel 16x28 | barrel 16 angles |
| `g_aa_battery` | anti-air battery | 64 x 48 | idle, firing (2) |
| `g_tank` | ground tank | 40 x 30 | 8 angles |
| `g_gunboat` | river gunboat | 40 x 80 | 2 (wake animation) |
| `g_radar` | radar dish | 40 x 40 | rotate 4 |
| `g_truck` | road truck (2 colours) | 22 x 40 | 1 each |
| `m_gunship` | mid-boss heavy helicopter | 96 x 88 | rotor 4, damage states 3 (+ shadow) |
| `b_bridge_walker` | boss (a bridge crane that becomes a walker) | assembled about 168 x 192 | parts below |
| `eb_orb_s` `eb_orb_m` | enemy round bullets | 10x10, 16x16 | 2-frame pulse |
| `eb_needle` | aimed needle bullet | 6 x 18 | 16 angles |
| `eb_ring` | ring bullet | 24 x 24 | 2 |
| `eb_beam` | laser segment | 8 x 32 | 2 |
| `fx_expl_s` `fx_expl_m` `fx_expl_l` | explosions | 32, 64, 128 square | 6, 8, 10 |
| `fx_smoke` `fx_debris` `fx_hit` `fx_splash` | smoke, debris, hit spark, water splash | 24, 12, 16, 32 square | 6, 4, 3, 6 |
| `pk_power` `pk_bomb` `pk_medal` `pk_1up` | pickups | 24 x 24 | spin 4 each |

Boss parts for `b_bridge_walker` (each a separate sprite with a pivot and damage states normal / damaged / critical): `body` 96x96, `arm_l` and `arm_r` 56x96, `turret_l` and `turret_r`
36x36 (16 angles), `core` 32x32 (exposed weak point, 2 frames). A `b_bridge_walker.json` lists part positions in the assembled pose, pivots, hard points (gun muzzles, explosion points) and
a suggested hit box per part.

## 4. How to generate (decision for the card, document it)
Preferred default: **parametric procedural design with exact symmetry.** Each ship is a design recipe in `sprites.yaml` (fuselage, wings, tail, canopy, engines, panel lines) rendered from polygons
at the final size with a fixed light model, a ramp per material, outline and rim, so rotated variants (16 and 8 angles) are rendered from the design at each angle rather than rotated bitmaps.
Optional: the existing `spritegen` silhouette img2img (SD) path may add low-strength surface texture to bigger sprites, then quantise to the ramps. Report whether it helps; do not depend on it.

## 5. Pipeline and naming (mirror the tile pipeline)
- `games/flyover/sprites.yaml`: designs, sizes, frame lists, animation periods, ramps, hard points.
- `sprite_registry.json`: stable ids by name (append only). `art/sprites/<name>.png` overrides a generated frame (same size and alpha rules, validated).
- Outputs: `spriteset.png` (atlas), `sprites.h` (ids, sizes, frame counts, periods, angle counts, boss part table), per-sprite PNGs under `build/sprites/`, contact sheets.
- Naming of frames: `<name>_<frame>` or `<name>_a<angle>`; shadows `<name>_shadow`.
- Deterministic output; tile size and W stay parameters.

## 6. Automated checks (starting values; report them)
- Size and frame count of every sprite match the table; all outlines closed; no stray semi-transparent edge pixels except shadows, glows and explosions.
- Colours per sprite at most 24 (effects excluded).
- Mirror symmetry of aircraft within 1 px.
- Readability: place each sprite on each jungle ground material (use `contact_sheet_jungle_*` tiles) and require colour contrast between the sprite's outer ring and the ground above a threshold
  (ground targets: lower threshold). Report the failures.
- Enemy bullets contrast with every jungle ground tile above a threshold.
- Registry stability: regenerating gives the same ids and bytes.
- Overrides: a dropped file replaces its sprite; wrong size rejected.

## 7. Deliverables to review
1. `contact_sheet_sprites_air.png`, `_ground.png`, `_boss.png`, `_projectiles.png`, `_fx_pickups.png` at 1x and 3x.
2. Animation strips (one row per animated sprite).
3. `screen_mock_stage1_sprites.png`: 960x540 mock using the jungle tiles from the existing contact sheets, with the player ship, 6 to 8 enemies of mixed types, ground targets, bullets and pickups at game scale.
4. `notes/sprites-a1.md`: approach used, test results, and a short list of known art issues (not fixed).

## 8. Card A1
Do: steps in sections 3 to 7. Step 0: look at the current ship sprites in `games/flyover/art/` and write 5 lines on what is wrong with them (silhouette, scale, shading, readability) so the new set fixes those.
Rules: no gameplay code, VM, SPEC or tile changes; the new sprites are not wired in; existing biomes and `games/flyover/golden/compare.py` unchanged and passing; fast tests under 30 s;
`spritegen/ref/` stays gitignored. Placeholder bar: stop at the first version that meets sections 2 and 6, one correction pass after the contact sheets, then log what remains.
Commit as `A1: stage 1 sprite set`.
Accept: tests pass; all deliverables of section 7 exist; the mock shows player, enemies and bullets clearly readable on the jungle ground.

## 9. Next (not part of A1)
A2: wire the set into FLYOVER through a sprite table behind a build flag (golden hashes for sprites re-baselined deliberately, with a reason), update hit boxes (the player hit box is about 10-14 px at the
centre, independent of the 48 px sprite), then enemy behaviour and boss logic cards.
