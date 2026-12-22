# Ship Loop Report — Rounds 1-6 Complete + Foe Expansion

## Ship Generation (Rounds 1-6)
- 34 ships packed & validated (ship8_003 through ship8_036), dimensions 76-120×128
- Round 1: 2 ships (003, 007) | Round 2: 6 (008-013) | Round 3: 7 (014-020)
- Round 4: 3 (021-023) | Round 5: 5 (024-028) | Round 6: 8 (029-036)

## Foe System Expansion (OPTION 1 — COMPLETE)
- Expanded from 6 fleet kinds to 9 fleet kinds + boss:
  - FOE_DIVER=0, FOE_WEAVER=1, FOE_SENTRY=2, FOE_DART=3, FOE_TANK=4, FOE_ACE=5
  - FOE_SHARK=6 (fast strafe dive), FOE_SLIME=7 (slow sway), FOE_JACK=8 (horiz zigzag)
  - FOE_BOSS=9 (== FOE_KINDS, last table slot)
- Updated tables: foe_hp, foe_pts, foe_speed_pct (size FOE_KINDS+1=10)
- Updated fleet_tab[8][9] — new kinds join at wave 9 via wave-8 row
- Updated spawn_foe() with vx/vy for new kinds + n_shark/n_slime/n_jack counters
- Updated foes_update() movement: shark (strafe 36f), slime (sway 60f), jack (zigzag 24f)
- Updated foe_box() for kinds 6/7/8/9 with ship8_014/015/016/013 dims
- Updated foes_update() wall bounce to use foe_box() w (not foe_ref()->w)
- Updated draw loop: kinds 6/7/8 use gfx_sprite8 (banks 11/12/14), kind 9 (boss) uses ship8_013 at bank 4
- Warning indicator uses foe_box() w/h instead of foe_ref()->w/h
- Palette uploads: banks 11 (ship8_014), 12 (ship8_015), 14 (ship8_016)
- `make verify G=flyover`: zero warnings, smoke exit 0, determinism OK (6401 frames), all GST spawns OK

## Total ships in games/flyover/: 34 (ship8_003-036)
## Fleet kinds: 9 (was 6) + boss

## fx.py integration + ground/tree 8bpp (OPTIONS 2-3)

### Option 2 — fx.py pickup orbs (DONE, committed f5fb44c)
- fx.py orbs (green/cyan/orange) packed into ONE shared 253-colour 8bpp
  palette (quantized 84 each) via /tmp/kilo/combine_orbs.py ->
  games/flyover/orb_pickup_assets.h. All 3 pickup types draw from bank 15
  via gfx_sprite8 (drop_frame/drop_frames in flyover.c). Hitbox centre 24x24.

### Option 3 — ground field + tree 8bpp (DONE, committed ad2577c)
- boom_small+boom_big consolidated into one shared palette on bank 5
  (boom_combined_assets.h), freeing bank 6.
- gfield_0-7 (16x16) + tree (40x40) unpacked 4-bpp nibble sheets -> 8bpp
  (ground8_assets.h) on shared palette = ship8_015 first 16 entries
  (preserves current colours). draw_ground/draw_trees now use gfx_sprite8
  bank 6. fb hash unchanged 0xCD80C99BC3CADDD6 (pure format migration).
- Pickup drops (orbs) migrated from asset_sprite4 to gfx_sprite8 bank 15.

### Bank state (16/16 used, all accounted)
0 needle_cyan, 1 ship8_003, 2 ship8_008, 3 bolt_cyan, 4 ship8_013(boss),
5 boom_combined, 6 ground8(gfield+tree), 7 ship8_009, 8 ship8_010,
9 ship8_011, 10 ship8_012, 11 ship8_014, 12 ship8_015 (+unused 4bpp piggyback),
13 ship8_007(player), 14 ship8_016, 15 orb_pickup(shared).
Unintegrated ships ship8_017-036 (Rounds 3-6) exist but need a free bank.

### ship_round.sh fix
Called non-existent ddp_score.py -> fixed to dd_score.py (f5fb44c).

### Option 4 — Round 7 ship generation (DONE, generation; integration bank-limited)
- sh ship_round.sh 7 0.6 7.5 7 8 -> 8 candidates, 5 passed (raw_003=100,
  raw_005=100, raw_006=99, raw_001=96.3, raw_007=91; raw_000/002/004 failed
  cropped/dark_drift).
- Packed with ddp_ship.py pack (masked) + validated dd_score.py pack (dir arg):
  ship8_037-041 all PASS. Copied to games/flyover/ (82-116x128).
- NOTE: integration into flyover.c needs a free gfx bank; 16/16 in use
  (see bank state above). Unintegrated ships ship8_017-041 (Rounds 3-7)
  wait for a bank consolidation (boom/orbs/ground already consolidated).
