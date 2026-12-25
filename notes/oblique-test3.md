# notes/oblique-test3.md — Card M2d/M2e/M2f results

## Result

The oblique ground strip renders and packs end to end. The Scene API
(`build_scene`/`render_scene`) is landed; the compare card exists at
`spritegen/work/obliquetest/compare.png` (v3, 1920x2064): W-scale bar banner,
left half shear=0 (flat master), right half shear>0 (oblique walls), player
overlaid at three positions per side so scale can be judged against the ground.

No changes to `games/flyover/`, `docs/SPEC.md`, the VM, or the five existing
stage yamls. No SD pass was added (`sd: false`).

## Measured numbers

| Quantity | Value |
|---|---|
| Unique colours after quantise | 53 (limit 255) |
| Palette entries | 256 (index 0 reserved/transparent) |
| Index 0 emitted | no (index 0 unused) |
| Palette re-produces the quantised image | yes |
| Determinism | identical bytes for identical seed |
| M2d tests | 7 passed |
| M2f tests | 6 passed |

## What looks right

- Taller objects sit higher on the screen (roof top edge at `y0 - h * shear`).
- South walls visible below roofs (~0.55 of roof brightness); shadows cast
  down-right, never above or left of a footprint, never over water.
- Painter's order (base y ascending, north first): nearer objects occlude
  farther ones.
- Land cover (grass/forest/sand/river), roads, buildings (no footprint overlap),
  hangar, parking lot, cars, trees, shadows down-right.
- Town zone fixed at southern 40% of the strip independent of region splits, so
  object positions stay stable across different region divisions.
- W-scaled geometry relative to `player_width()` (=24 px from
  `games/flyover/art/player.png`, read-only).
- Dual projection: shear=0 flat, shear>0 walls from one Scene object.

## What looks wrong / risks

- The effect is a painting convention, not a real camera: with a purely vertical
  shear there is no perspective convergence, so distant and near objects keep
  the same scale.
- Procedural buildings can look sterile: only 3 roof colours, simple rectangular
  footprints, ribbed hangar roofs. Variety deferred to object-library follow-up.
- East/west walls not drawn; from some angles buildings read as a roof plus a
  single south wall.
- Palette budget healthy at 53 colours; plenty of headroom for object detail.
- The oblique strip was judged side by side via `compare.png`; if it does not
  read clearly better than top-down next to the ship, the card is a drop and the
  top-down plan stands.

## Decision

Left as a test card for review: look at `work/obliquetest/compare.png` next to
the Aero Fighters reference. If the oblique strip reads clearly better, proceed
to (1) object library and landmarks, (2) stage 4/5 oblique pass, (3) low-strength
SD texture experiment, (4) game-side roof hit boxes. Otherwise drop it.
