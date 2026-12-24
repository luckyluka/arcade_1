# FLYOVER visual density cards

Companion to the FLYOVER Visual Density & Arcade Presentation plan.
Hand these to a coding agent one card at a time.

## Rules for the agent

- Do one card at a time. Stop when its acceptance tests pass. Commit with the card id, e.g. `F2: break stamped formations`.
- Do not start the next card unless asked.
- All work is in `games/flyover/` (C game) plus its asset pipeline under `spritegen/` where a card explicitly says so.
- Everything must remain deterministic: no `rand()`, no wall-clock, no unseeded randomness. Derive variation from `dist`, `scroll`, biome, or `hash32(...)` of existing deterministic state.
- Do not redesign the ARCADE-1 compositor unless a card's diagnosis proves it is genuinely blocking the goal. Compositor changes are a separate proposal.
- Do not change level gameplay behaviour unless a card explicitly requires it for visual composition.
- Numbers in the plan (enemy sizes, spacing, layer speeds) are starting points. Do not treat them as verified.
- Before each commit, the guest build passes with zero warnings under `-Wall -Wextra -Wpedantic` (see AGENTS.md "Verifying — per game").

Suggested order: F0, F1, F2, F3, F4, F5, F7, F8, F9, F10, F11, F12, then F6 only if still needed.
(F1 establishes target scale without shrinking gameplay sprites yet; F3 is the centerpiece;
F6 sprite detail is deferred until after F7/F8.)

---

## F0: baseline and diagnosis

Repo: arcade_1 (game). Depends on: none.

Goal: capture the current visual state and identify causes before changing code.

Do:
- Read `games/flyover/flyover.c`, `level.h`, `assets.h`, `prep_art.py`, and the asset-generation scripts.
- Audit terrain/background rendering, ground structures, enemy spawning, projectile rendering, explosion/effect rendering, compositor/sprite APIs.
- Build the game, run regression tests, `level_lint.py`, and attract/demo mode.
- Capture representative frames: game start, first enemy formation, first projectile-heavy section, ground structure section, boss section, biome transition.
- Write `games/flyover/notes/visual_diagnosis.md` listing which problems come from asset scale, scene composition, background rendering, lack of environmental detail, palette, enemy formation layout, or insufficient simultaneous activity.
- Do not modify architecture or gameplay.

Accept:
- Build exits 0 with zero warnings; regression tests and level_lint pass; attract/demo runs.
- `games/flyover/notes/visual_diagnosis.md` exists with the six captured frames referenced and a cause-by-cause problem list.
- No source files other than the diagnosis note changed.

---

## F1: establish target visual scale (do not shrink gameplay sprites yet)

Repo: arcade_1 (game). Depends on: F0.

Goal: establish a target visual scale and demonstrate it in one representative composition, including terrain/background context. Do NOT shrink gameplay sprites yet.

Do:
- Audit current enemy sizes and effective on-screen dimensions; document tiers (PLAYER medium, SMALL FOE small, MEDIUM FOE medium, HEAVY FOE large, STRUCTURE large, BOSS very large, BULLET tiny, EFFECT variable).
- Define target effective on-screen sizes for each tier, but do not apply them to gameplay sprites in this card.
- Build one representative composition (terrain + a formation) at the target scale to prove the scale reads correctly in context.
- Keep gameplay hitboxes and all sprite dimensions unchanged.

Accept:
- A target scale table is documented (in the diagnosis or a new note) with effective on-screen sizes per tier.
- One representative composition demonstrates the target scale over real terrain/background context.
- Gameplay sprites are unchanged; build exits 0 with zero warnings; regression tests, level_lint, attract/demo pass; determinism preserved.

---

## F2: break the "stamped sprite" formations

Repo: arcade_1 (game). Depends on: F1.

Goal: formations read as authored compositions, not identical rows.

Do:
- Audit all major enemy formation/spawn patterns in `level.h` / spawn code.
- Replace identical-spacing rows (`A A A A A A`) with deterministic authored geometries (V, diamond, pincer, sweep, etc.) using enemy type, spawn x, spawn delay, velocity, movement phase, entry side.
- Derive all variation from deterministic state (dist, scroll, biome, `hash32(...)`); no `rand()`.
- Do not increase enemy count just to create density.

Accept:
- Representative formations are no longer uniform rows; at least three distinct authored geometries are visible in attract mode.
- Build exits 0 with zero warnings; regression tests, level_lint, attract/demo pass; determinism preserved.

---

## F3: build environmental density

Repo: arcade_1 (game). Depends on: F2.

Goal: layered, detailed environments instead of flat backgrounds.

Do:
- Audit the biome/background system: classify each as flat fill, large rectangle, low-detail pattern, procedural texture, or real structure.
- Add a hierarchy of environmental elements per biome: large layer (terrain boundaries, rivers, roads, fields, mountain/cloud bands), medium layer (buildings, bridges, radar, airfields, bunkers, vehicles, tree clusters, machinery), small layer (road markings, vegetation, shadows, small structures, debris, texture patches, tiny vehicles).
- Keep detail uneven across layers; the combination of scales creates depth.
- Do not make every element equally detailed.

Accept:
- Each biome shows at least one element from each of the three layers during attract mode.
- No single background reads as a flat fill or dominant large rectangle.
- **Gate:** a screenshot of the environment alone (all aircraft removed) looks interesting. If the scene is still just blue rectangles, F3 is not done.
- Build exits 0 with zero warnings; regression tests, level_lint, attract/demo pass; determinism preserved.

---

## F4: improve existing ground structures

Repo: arcade_1 (game). Depends on: F3.

Goal: existing structures (airstrip, bridge, radar, convoy, other GST types) participate in the environment.

Do:
- For each structure type, add surrounding terrain, shadows, supporting small objects, appropriate scale and clear visual identity using existing `dist`, `scroll`, biome and level-event state.
- Make structures read as part of the world, not isolated sprites.
- Keep structure spawning deterministic.

Accept:
- A ground-structure section in attract mode shows the structure embedded in terrain with shadows and small supporting objects.
- Build exits 0 with zero warnings; regression tests, level_lint, attract/demo pass; determinism preserved.

---

## F5: palette and material hierarchy

Repo: arcade_1 (game) + spritegen where asset palettes are generated. Depends on: F4.

Goal: clear material/color families instead of blue-dominated frames.

Do:
- Audit current palettes; define material families (sky, ground, structures, player, enemies, player projectiles, enemy projectiles, explosions, pickups) per the plan.
- Fix palette choices in source/generated asset pipeline where possible; preserve <=16-color bank assumptions and palette-bank constraints.
- Do not simply increase saturation; separate materials by hue/value.

Accept:
- A representative frame shows distinct material families with no single hue dominating.
- Palette banks remain within constraints; build exits 0 with zero warnings; regression tests, level_lint, attract/demo pass; determinism preserved.

---

## F6: increase sprite information density (optional / deferred)

Repo: arcade_1 (game) + spritegen. Depends on: F5 (and only run after F7/F8/F9/F10/F11/F12 if still needed).

Goal: representative sprites have enough internal detail without photorealism. Defer unless the existing ships still look lacking after F7/F8.

Do:
- Pick representative assets: player, one small enemy, one medium enemy, one heavy enemy, one projectile, one explosion, one ground structure.
- Evaluate and improve silhouette, panel lines, mechanical details, highlights, shadows, weapons, recesses, contrasting internal regions.
- Avoid photorealism, heavy anti-aliasing, smooth gradients, vector-like cleanliness.
- Do not replace all artwork; improve only the selected representatives. Only run this card if F7/F8 leave the ships visibly lacking.

Accept:
- The seven representative sprites show visibly richer internal detail while keeping arcade raster character.
- Build exits 0 with zero warnings; regression tests, level_lint, attract/demo pass; determinism preserved.

---

## F7: increase simultaneous visual activity

Repo: arcade_1 (game). Depends on: F6.

Goal: representative action frames contain several activity categories at once.

Do:
- Audit overlap of enemy fire, player fire, explosions, pickups, ground structures, smoke, debris, level-piece effects.
- Adjust timing/positioning (deterministically) so these systems overlap spatially in interesting but readable ways during attack sections.
- Do not solve this by spawning excessive enemies.

Accept:
- A projectile-heavy frame contains terrain, enemies, player, player bullets, enemy bullets, and at least one effect simultaneously.
- Build exits 0 with zero warnings; regression tests, level_lint, attract/demo pass; determinism preserved.

---

## F8: strengthen level-piece presentation

Repo: arcade_1 (game). Depends on: F7.

Goal: each level piece reads as a visual composition, not just spawn instructions.

Do:
- For each major piece (WALL, RAIN, PINCER, SWEEP, NEST, CURTAIN, MIRROR, COLUMN_G, SILENCE, SWARM, AMBUSH), ensure terrain, enemies, projectiles and effects combine into an intentional composition per the plan's per-piece notes.
- Do not change gameplay behaviour unless necessary for visual composition.

Accept:
- Attract mode shows distinct, recognisable compositions for at least five different piece types.
- Build exits 0 with zero warnings; regression tests, level_lint, attract/demo pass; determinism preserved.

---

## F9: add depth through layering

Repo: arcade_1 (game). Depends on: F8.

Goal: multiple scrolling layers stop the environment reading as one flat plane.

Do:
- Audit scrolling speeds; add simple fixed-speed deterministic layers (far background slow, terrain medium, structures medium, foreground detail faster, sprites/effects gameplay speed) where the architecture allows.
- No camera system; fixed layer speeds only.

Accept:
- A representative frame visibly separates far background, terrain and foreground detail by scroll speed.
- Build exits 0 with zero warnings; regression tests, level_lint, attract/demo pass; determinism preserved.

---

## F10: compositor review

Repo: arcade_1 (game). Depends on: F9.

Goal: determine whether the ARCADE-1 compositor is genuinely blocking the visual goals.

Do:
- Check sprite count, dimensions, palette capacity, transparency, layering, clipping, scrolling, animation frames, optional scaling against the needs from F1-F9.
- Document findings in `games/flyover/notes/compositor_review.md`.
- Do not add compositor features unless a visual implementation is proven blocked without them; treat any such change as a separate proposal.

Accept:
- `games/flyover/notes/compositor_review.md` exists with a per-capability assessment and a clear yes/no on whether compositor changes are needed.
- If no changes needed, no source modified. If changes needed, a separate proposal document, not code.

---

## F11: determinism and regression testing

Repo: arcade_1 (game). Depends on: F10.

Goal: lock in determinism and regression coverage for all visual changes.

Do:
- Verify deterministic gameplay and rendering, `--vars`, attract mode, level lint, structure regression tests, restart/reset correctness.
- Confirm no `rand()` or uncontrolled randomness introduced; document any new deterministic formula (e.g. `hash32(dist + kind * constant) % N`).
- Add tests for new deterministic variation formulas where applicable.

Accept:
- Two identical sessions produce byte-identical `--vars` output; level_lint and all regression tests pass; build exits 0 with zero warnings.

---

## F12: visual validation

Repo: arcade_1 (game). Depends on: F11.

Goal: final visual review against the success criteria.

Do:
- Inspect at least: opening formation, first attack piece, dense projectile section, ground structure encounter, forest section, high-altitude section, boss, attract mode.
- For each, assess density, scale, hierarchy, depth, composition, material, motion.
- Write `games/flyover/notes/visual_validation.md` with per-situation notes and any remaining gaps.

Accept:
- `games/flyover/notes/visual_validation.md` exists covering all eight situations.
- Final build exits 0 with zero warnings; all regression tests and level_lint pass.
- A screenshot of FLYOVER gives the immediate impression of a vertical arcade shmup rather than a custom engine displaying aircraft sprites.
