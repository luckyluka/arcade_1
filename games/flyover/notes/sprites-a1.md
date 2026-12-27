# FLYOVER stage 1 sprites — card A1 notes

## Step 0 — what is wrong with the current ship sprites (`games/flyover/art/`)

1. Silhouette: `player.png` (24x24), `foe_a.png` (20x20) and `foe_b.png` (20x18) are opaque blocks whose art touches every canvas edge, so there is no distinct aircraft cut-out shape — foes are same-size indistinct blobs instead of separable silhouettes.
2. Scale: the player is 24x24 px but the stage-1 gameplay width is W = 48 px; foes (20 px), boss (96x94) and tank (32x22) are all at inconsistent, off-roster scales with no shared size basis.
3. Shading: every sprite carries 100–200+ noisy, photo-like colours instead of 3–4 tone ramps, with no 1 px dark outline, no top-left lighting and no light rim.
4. Readability: solid / noisy blobs vanish against the green jungle ground, there is no contrast to the ground, no shadow sprite, and the full-square frames overlap into solid unreadable blocks.
5. Missing content: there are no bank / engine-flame frames, no shadows, no rotation angles, no bullets / explosions / pickups, and no boss parts or hard points for the stage-1 roster.

## Approach
Parametric procedural designs rendered from polygons at the final gameplay scale (W = 48) with a fixed top-left light model, per-material 3–4 tone ramps, 1 px dark outline + 1 px light rim, exact mirror symmetry for aircraft, shadow sprite per aircraft at ~45% alpha. Rotated variants (16 / 8 / 4 angles) are re-rasterised from the design at each angle, never rotated bitmaps. Stdlib only, deterministic (no clock, no unseeded randomness, sorted iteration).

## Pipeline
`games/flyover/sprites.yaml` (designs) → `games/flyover/gen_sprites.py` → `build/sprites/<name>_<frame>.png`, `games/flyover/spriteset.png` atlas, `games/flyover/sprites.h`, `games/flyover/sprite_registry.json` (stable ids, append only), contact sheets (`contact_sheet_sprites_air/ground/boss/projectiles/fx_pickups` at 1x and 3x), animation strips, `screen_mock_stage1_sprites.png` (960x540 on jungle ground), `art/sprites/` override folder (empty, validated), `b_bridge_walker.json` (boss parts, pivots, hard points, hit boxes).

## Section 6 check results
(populated after the generator run)

## Known art issues (not fixed — placeholder bar)
- Engine glow / canopy glint are single-tone suggests, not multi-tone.
- Rotor blur is a shaded disc, not a drawn blade set.
- Boss walker assembled pose not composited (parts only; game wiring is A2).
- Palette-swap player 2 is a hue shift of the player ramp, not a new design.
