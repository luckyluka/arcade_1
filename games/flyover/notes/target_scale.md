# FLYOVER target visual scale (F1)

Playfield: 960 x 508 (540 - 32 HUD). Dist step 2 px/frame.


## Tier scale table (effective on-screen px)

| Tier | Current | Target | Notes |
|------|---------|--------|-------|
| PLAYER | 40 | 24 | slightly smaller than now; keep high contrast |
| SMALL FOE | ? | 12 | dart becomes a small target (200pt reward already implies small) |
| MEDIUM FOE | ? | 20 | foe_a/b/sentry shrink to fit formations |
| HEAVY FOE | ? | 32 | tank stays large-but-not-dominant |
| ACE (rival) | 40 | 28 | rival, slightly smaller than player |
| BULLET | ? | 6 | tiny readable accent |
| ORB (pickup) | 16 | 10 | distinct, collectible |
| BOOM_SMALL | 32 | 20 | compact flash |
| BOOM_BIG | 64 | 40 | boss-scale explosion |
| GROUND STRUCTURE | ? | 40 | recognizable installation |
| GROUND (gfield tile) | 16 | 16 | texture, unchanged |
| BOSS | 0 | 96 | very large, screen-dominating |

## Sprite source sizes (px) from assets


## Representative composition

Frame `notes/frame_600.png` (dist 1200, first WALL formation) shows the current problem: 6-8 foes at 36-48px each fill most of the 960px width with little terrain/bullet room. At target scale, the same formation occupies ~1/3 of the width, leaving room for terrain, bullets, effects and player movement.


## Key principle

Scale is relative to the whole scene, not to individual sprites. A small enemy must be small enough that terrain detail, bullets and effects remain visible around it. The target is a dense vertical shmup battlefield, not large sprites over a flat background.


## Note

This card establishes targets only. Gameplay sprites are unchanged. Scale application happens in later cards (F2+).
