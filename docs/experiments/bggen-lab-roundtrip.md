# bggen: `srgb_to_lab` used the wrong `a*` term, so blend could not round-trip

| | |
|---|---|
| Date | 2026-12-24 |
| Found by | card M2c part F — `test_m2c_strength_zero_writes_outputs_and_blend_reads_base` |
| Where | `spritegen/bggen/blend.py`, `srgb_to_lab` |
| Status | **Fixed** in this card; every stage's `full.png` / `final.png` changes. |

## The formula that was wrong

CIELAB defines

```
L* = 116 f(Y/Yn) - 16
a* = 500 ( fx - fy )      <-- standard
b* = 200 ( fy - fz )
```

`blend.py` computed `a*` as `500 * (fx - fz)` — the `fx - fz` difference is
not part of the definition. `lab_to_srgb` inverts the *standard* form
(`fx = fy + a*/500`), so the forward and inverse transforms were not
inverses of each other.

## Why it mattered

`blend_tiles` runs every SD tile (and the base itself at `strength 0`)
through `srgb_to_lab` → mean/std match → `lab_to_srgb`. With a forward
transform that the inverse does not undo, each tile came back
colour-shifted instead of matched: the main defence against colour drift
between tiles was itself drifting. The per-channel mean/std assertions in
the M5 tests still passed, because the match forces those statistics in
the *wrong* colour space — they were never a round-trip check.

## The fix

One line in `srgb_to_lab`:

```python
lab[..., 1] = 500.0 * (f[..., 0] - f[..., 1])   # was: f[..., 0] - f[..., 2]
```

## Measured round-trip error, before and after

`srgb_to_lab` then `lab_to_srgb` on the same image:

| input | before | after |
|---|---|---|
| 128x128 random RGB (`default_rng(20261224)`) | mean **54.88**, max **255** | mean **0.4626**, max **1** |
| flat `(160, 176, 192)` | `(93, 188, 191)` | `(160, 176, 192)` |
| black / white / primaries / saturated pairs | not exact | max per-channel error **1** |

Strength-0 blend (tiles identical to the base), 64x540 loop layer:

| | before | after |
|---|---|---|
| mean abs diff `full` vs `base` | **32.02** | **0.3948** |
| max abs diff | > 100 | **1** |

The residual 1 level is float32 rounding in the LAB conversion, so the
tests allow ±1 per channel rather than bit-for-bit equality.

## Coverage added

- `test_m2c_lab_round_trip_is_identity` — random colours plus explicit
  black, white, greys and the saturated primaries/secondaries; max
  per-channel error ≤ 1.
- `test_m2c_strength_zero_writes_outputs_and_blend_reads_base` — blend
  reproduces the base within ±1, and raises `FileNotFoundError` when
  `base.png` is missing.
- `test_m2c_blend_flat_tile_stays_flat` — a flat tile must come back
  flat, which the old transform did not do.

## Not done here

- The std-ratio clamp that would stop SD detail being flattened is a
  separate behaviour change and deliberately not bundled with this fix.
- `bggen/finish.py` had a second, unrelated latent crash found by the
  same test: an RGBA32 layer with no `alpha:` key and no mask set
  `alpha = 255` (a scalar) and `np.dstack` raised. It now defaults to a
  full-height plane. No shipped stage hit it — all five set `alpha:`.
