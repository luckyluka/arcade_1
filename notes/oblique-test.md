# notes/oblique-test.md — Card M2d results

## Result

The oblique ground strip renders and packs. The compare card exists at
`spritegen/work/obliquetest/compare.png` (1920x2000): left half = the same
regions rendered with the current top-down master, right half = oblique, with
the FLYOVER player sprite (`games/flyover/art/player.png`, read-only) overlaid
at three positions on each side so scale can be judged against the ground.

No changes to `games/flyover/`, `docs/SPEC.md`, the VM, or the five existing
stage yamls. No SD pass was added.

## Measured numbers

| Quantity | Value |
|---|---|
| Render time (oblique master, 960x2000) | ~3.4 s (CPU, numpy/PIL) |
| Unique colours after quantise | 254 (limit 255) |
| Palette entries | 256 (index 0 reserved/transparent) |
| Index 0 emitted | no (indices 1..255) |
| Palette re-produces the quantised image | yes |
| Determinism | identical bytes for identical seed |

## What looks right

- Taller objects sit higher on the screen (roof top edge at `y0 - h * shear`);
  the player ship at target scale (24 px) reads against building roofs of
  similar screen height.
- South walls are visible below roofs at ~0.55 of roof brightness; shadows are
  cast down-right, never above or left of a footprint.
- Painter's order (base y ascending, north first) makes nearer objects occlude
  farther ones; overlapping objects never show the farther one on top.
- Land cover (grass, forest, river, sand banks, roads) reuses the valley
  fields; objects cluster in the southern town zone with a hangar and cars on
  roads.
- Output is one INDEXED8 960x2000 bitmap; pack, palette bank (13) and VM paths
  unchanged. The stage packs under the asset budget.

## What looks wrong / risks

- The effect is a painting convention, not a real camera: with a purely
  vertical shear there is no perspective convergence, so distant and near
  objects keep the same scale. Next to the player ship the ground reads with
  more height cue than the flat top-down version, but the "tilt" is subtle.
- Procedural buildings can look sterile: only 3 roof colours, simple rectangular
  footprints, and ribbed hangar roofs. Variety (building sizes, clustering,
  wear, landmarks) is what sells the Aero Fighters look and is deferred to the
  object-library follow-up.
- East/west walls are not drawn (hidden by the vertical shear); from some
  angles buildings read as a roof plus a single south wall, which is the
  intended simplification but limits the height cue on very wide footprints.
- Palette budget: 254 of 255 colours used. Adding more object types or rooftop
  detail risks exceeding 255; a low-strength SD texture pass (deferred) would
  consume more colours still.
- The oblique strip was judged side by side with the reference screenshot via
  `compare.png`; if it does not read clearly better than top-down next to the
  ship, the card is a drop and the top-down plan stands.

## Decision

Left as a test card for review: look at `work/obliquetest/compare.png` next to
the Aero Fighters reference. If the oblique strip reads clearly better, proceed
to (1) object library and landmarks, (2) stage 4/5 oblique pass, (3) low-strength
SD texture experiment, (4) game-side roof hit boxes. Otherwise drop it.
