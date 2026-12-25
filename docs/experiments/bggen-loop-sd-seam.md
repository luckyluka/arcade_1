# bggen loop layers: master periodic fixes and the post-SD seam crossfade

| | |
|---|---|
| Date | 2026-12-24 |
| Found by | generating the four FLYOVER biome backgrounds (`spritegen/stages/flyover_bg.yaml`) |
| Where | `spritegen/bggen/master.py`, `spritegen/bggen/blend.py` |
| Status | **Fixed**; flyover backgrounds regenerated and used by `games/flyover` |

## Two separate seam sources

The earlier sky-ramp fix (`docs/experiments/bggen-loop-sky-seam.md`) made
the master's sky gradient wrap, but it did not make every master feature
periodic, and the SD tiling/blending pipeline added a second seam after
the master.

### 1. Master (`master.py`)

For `kind: loop` (`periodic_y = True`) the remaining non-periodic paths
were:

- `_light()` used `np.gradient`, whose one-sided edge stencil lights row 0
  and row `H-1` from different neighbours. Now `periodic_y` wraps the y
  gradient (same formula on the interior, wrapped neighbours at the edges).
- `_block_axis()` covered `[0, length]` with sizes that did not close the
  ring. It now sizes an integer block count from the same fbm field and
  scales the sizes so the last boundary lands exactly on `length`.
- The field grid was rotated by `0.06` rad and clipped at the canvas edge;
  a rotated grid cannot close on a vertical cylinder. Loop fields are now
  axis-aligned (still warped by the periodic fbm jitter) with `mod`-wrapped
  coordinates.
- The river meander was `sin(y / (H/5) * pi)` — half a wave, so it met the
  wrap at the same x with the opposite slope. Loop rivers now use two whole
  cycles (`sin(y * 2*pi*2 / H)`).

### 2. Post-SD blend (`blend.py`)

The upscaler pads a loop layer by `loop_offset` (128 px) at top and bottom
and tiles the padded 960x(540+256) canvas. `blend_tiles()` crops rows
`offset .. offset+height`, so crop row 0 comes from the top tile and crop
row `H-1` from the bottom tile. Even with a perfectly periodic master the
two independently SD-upscaled tiles differ slightly, leaving a visible
wrap step. `blend_tiles()` now crossfades the top `offset` rows of the crop
from the padded canvas's bottom continuation (`offset+height ..
offset+height+offset`) into the main crop over those rows.

## Measured, `final.png` wrap seam vs interior row step

Mean absolute RGB difference between row 0 and row 539 (`seam`), and
mean absolute difference between adjacent interior rows (`interior`):

| layer | before crossfade: seam / interior / ratio | after: seam / interior / ratio |
|---|---|---|
| sky | 12.816 / 2.400 / 5.34 | 2.465 / 2.322 / 1.06 |
| farm | 6.133 / 1.821 / 3.37 | 1.706 / 1.724 / 0.99 |
| forest | 8.067 / 1.705 / 4.73 | 2.047 / 1.674 / 1.22 |
| strat | (built after the fixes) | 1.700 / 1.401 / 1.21 |

At the time of this experiment the four layers were drawn in-game as
full-screen `loop_y` bitmap layers (960x540, palette bank 6) via
`games/flyover/gen_bg.py`; none showed a horizontal step when the layer
wrapped at the screen edge. FLYOVER has since moved to 32-bit RGBA tile
backgrounds; see `docs/experiments/flyover-rgba-tile-bg.md`.
