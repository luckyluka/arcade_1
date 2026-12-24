# bggen: the loop-layer sky ramp did not wrap, so every loop had a seam

| | |
|---|---|
| Date | 2026-12-24 |
| Found by | card M2c — `test_loop_master_rows_zero_and_last_are_continuous` went red when card D brightened the stage1 sky |
| Where | `spritegen/bggen/master.py`, `_sky_gradient` |
| Status | **Fixed** in this card; all five stages re-rendered and re-packed |

## The defect

`render_region` passes `periodic_y = (layer.kind == "loop")` to the fbm
field, so the *cloud noise* wraps. The **sky gradient did not**: it was
`linspace(0, 1)` over the layer height, top to bottom, regardless of kind.
A loop layer scrolls and wraps `row_last -> row0`, so the dark top row
landed next to the bright bottom row and produced a horizontal line once
per lap.

It was not introduced by M2c — at HEAD the same seam measured
**20.73** mean abs against an interior row-to-row mean of **5.69**. The
test's fixed `<= 25` limit had simply been tuned under it. Card D's
brighter sky pair (`[1, 2]` instead of `[0, 1]`, a 64-level ramp instead
of 48) took it to **29.77** and the test failed.

## The fix

`_sky_gradient(height, width, periodic=False)`:

```python
if periodic:
    # seamless, and only a small swing so scrolling never drags a bright
    # band across the view
    field = 0.5 - 0.10 * np.cos(2.0 * np.pi * yy)
else:
    field = 0.35 + 0.65 * yy
```

Called as `_sky_gradient(height, width, periodic=periodic_y)` from the
clouds branch of `render_region` — one shared path, so it applies to every
loop layer (stage1 and stage2 have three each, stage3-5 have the `mid`
loop, `sdtest` has `wisps`). Scroll layers are untouched: their gradient
never had to wrap.

## Measured, before and after

Stage1 `far` (the layer the failing test renders), rows 0 vs last:

| | edge jump | interior row-to-row |
|---|---|---|
| before (monotonic ramp) | **29.77** | mean 4.38, max 9.84 |
| at HEAD with the old palette | 20.73 | mean 5.69, max 11.52 |
| after (periodic, +/-0.10) | **5.35** | mean 4.91, max 9.86 |

Every loop layer after the fix (edge jump vs the layer's own largest
row-to-row step):

| layer | RGB edge | interior max | mask edge | interior max |
|---|---|---|---|---|
| stage1/far | 5.35 | 9.86 | — (no coverage alpha) | |
| stage1/mid | 2.54 | 11.25 | 5.54 | 24.67 |
| stage1/front | 1.68 | 8.62 | 3.65 | 21.49 |
| stage2/far | 2.23 | 13.05 | | |
| stage2/mid | 1.98 | 14.60 | 2.99 | 24.40 |
| stage2/front | 1.64 | 14.58 | 2.84 | 26.30 |
| stage3/mid | 0.14 | 1.47 | 4.27 | 15.46 |
| stage4/mid | 0.10 | 1.28 | 3.04 | 22.97 |
| stage5/mid | 0.30 | 2.66 | 2.50 | 16.56 |

## Band check

A wrap fix must not replace the seam with a visible bright band that
scrolls past. The +/-0.10 amplitude keeps the sky inside a narrow range:
`wisps/base.png` row-mean luminance runs **163.1 .. 176.4** (13.3 levels
peak to peak over 540 rows) and rows 0 and last are both 163.1. The clouds
themselves vary far more than that.

**Open item for M3d:** confirm by eye while the demo ROM scrolls, not just
on a contact sheet. If a band shows up there, make the far sky vertically
uniform and let only the clouds vary.

## Tests

- `test_loop_master_rows_zero_and_last_are_continuous` keeps its `<= 25`
  limit and now also requires `edge <= 1.5 * max(interior)`, so a palette
  change cannot hide a regression behind a fixed number.
- New `test_loop_master_mask_png_is_continuous_across_the_wrap`: the
  `coverage_alpha` masks of `mid` and `front` are read from the written
  `mask.png` and held to both limits, because a seam in alpha flickers
  even when the RGB looks fine.
