# notes/oblique-test2.md — Card M2e results

## Result

Card M2e (oblique ground, second pass at reference scale) is complete. The
oblique strip renders and packs; `spritegen/work/obliquetest/compare.png`
(1920x2064) holds the comparison: top banner with a W scale bar, left half =
the same valley->town regions rendered with the current top-down master
(roofs and roads), right half = oblique, with the FLYOVER player sprite
(read-only from `games/flyover/art/player.png`) at 3 positions per side.

No changes to `games/flyover/`, `docs/SPEC.md`, the VM, or the five existing
stage yamls. No SD pass added.

## Scale (single parameter W)

W = FLYOVER player sprite width = 24 px, read once from
`games/flyover/art/player.png`. Every object size derives from W.

Measured (seed 2002, 960x2000):

| Element | Spec | Measured |
|---|---|---|
| Large building width | 3-4 W | up to 3.98 W |
| Medium building width | 2-3 W | 2.07 W min |
| Building wall height | 0.8-1.2 W (large), 0.5-0.8 W (medium) | 0.50-1.20 W |
| Building roof depth | 2-3 W | 1.5-3.0 W |
| Hangar width | 2-3 W | 3.6 W |
| Tree canopy diameter | 0.4-0.6 W | 0.40-0.58 W |
| Road width | 0.7-1.0 W | ~1 W ribbon |
| Car width | 0.3 W | 0.30 W |
| River width | 2.5-3.5 W | 3.0 W |

Object counts: 119 buildings, 1 ribbed hangar, 25 trees (dense clusters),
12 cars, plus a parking lot. Town is a block grid (~2.5 W cells, 40-70% fill)
in the southern 40% of the strip; object placement depends on the seed only,
so different region splits keep every object at the same position.

## Content

- Land cover: textured grass and forest patches, soft sand bank strips, soft
  river banks (meandering, 3.0 W). Banks are gradients, never dilated into a
  dark colour.
- Dense town: varied footprints, roof colour ramps (metal grey / terracotta /
  slate), rooftop boxes and vents, wall faces with dark window rows, a parking
  lot, a ribbed hangar, roads with white edge lines and a dashed yellow centre
  line.
- Fixed palette: everything drawn from named ramps (roof, wall, window,
  grass, forest, water, sand, road, parking, car, vent). The quantiser never
  guesses.
- No black fringe on the river: shadows are masked off water (dry-only
  multiply) and water pixels are restored after drawing, so shadows never
  darken the river.

## Measured numbers

| Quantity | Value |
|---|---|
| Render time (oblique master, 960x2000) | ~8.4 s (CPU, numpy/PIL) |
| Unique colours after quantise | 23 (target under 200) |
| Palette entries used | 23 (indices 1..23) |
| Index 0 emitted | no |
| Palette re-produces the quantised image | yes |
| Determinism | identical bytes for identical seed, across re-runs |

## Honest assessment: does this read as height?

Yes, but modestly. The vertical shear lifts taller roofs and reveals south
walls, so buildings clearly read as having height next to the flat top-down
version — the player ship at W=24 sits beside building roofs of comparable
screen height, and the south walls plus down-right shadows give a strong
oblique cue. The fixed top-down ground reads as flat by comparison.

What is still wrong / limits:
- It is still a painting convention, not a camera: no perspective
  convergence, so near and far objects keep the same scale. The effect is
  weaker than a real tilt (as in the Aero Fighters reference).
- 119 buildings is dense and can read as clutter; variety (landmarks, more
  roof shapes, wear) is what sells the look and is deferred.
- East/west walls are not drawn (hidden by the vertical shear), so very wide
  footprints read as roof + single south wall only.
- Palette is tight at 23 colours; adding rooftop detail or a low-strength SD
  texture pass consumes colours quickly.
- No Aero Fighters reference crop exists in the repository, so the compare
  sheet uses a W scale bar for scale instead of a real reference crop (noted
  on the sheet).

## Decision input

Look at `spritegen/work/obliquetest/compare.png` next to the Aero Fighters
reference. If the oblique strip reads clearly better than top-down next to the
ship, proceed to (1) object library and landmarks, (2) stage 4/5 oblique pass,
(3) low-strength SD texture experiment, (4) game-side roof hit boxes.
Otherwise drop it and keep the top-down plan. Nothing in the VM or game was
touched.
