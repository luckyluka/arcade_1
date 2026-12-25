# notes/oblique-test4.md — Card M2h results

## Result

The oblique ground strip renders with the projection visible wherever there is
a height cue. `spritegen/work/obliquetest/compare.png` (v5, 1896x348) and
`work/obliquetest/screen_mock.png` (960x540) were REGENERATED FROM THE FINAL
CODE after the road-reservation fix (buildings no longer sit in streets, so
the layout changed; earlier crops are out of date and were not judged). The
compare image shows three 1:1 crop panels — town, forest edge, river + bridge —
each presenting flat (shear=0, left) versus oblique (shear=CARD_SHEAR=0.70,
right) at pixel scale from the same scene, with the FLYOVER player sprite at
real size in every half. The mock is a one-screen 960x540 image with river +
bridge, forest, a town block, the player, 2-3 enemies, bullets and a HUD bar.

`spritegen/ref/aero_fighters_level4.png` does not exist in the repository
(only `aero_fighters_level4.pn.jpg`), so per the M2h rule `mock_vs_ref.png` is
NOT created.

No changes to `games/flyover/`, `docs/SPEC.md`, the VM, or the stage yamls.
No SD pass. Module `SHEAR` stays 0.50 (existing tests unaffected); the M2h card
/ layer render uses `CARD_SHEAR = 0.70`.

## Evidence numbers (crop diff fractions: flat vs oblique)

| crop | x0 | y0 | size | diff fraction |
|---|---:|---:|---:|---:|
| town | 192 | 1440 | 300 | 0.201 |
| forest edge | 192 | 200 | 300 | 0.004 |
| river + bridge | 358 | 1098 | 300 | 0.062 |

## Evidence rule applied

A "clearly better" / "slightly better" / "not better" verdict is never written
without the crop's diff fraction and a one-line reason.

## Item-by-item (crop coords + diff fraction + verdict + reason)

0. **Roads.** Two-tone asphalt, edge lines 1-2 px light grey, dashed centre
   line 2 px wide with 8 px dashes / 8 px gaps running along the road axis
   (never a bar across the road), no markings inside intersection boxes,
   optional stop lines at intersection edges, no yellow pixel farther than 1 px
   from the centre line. Irregular avenue + street layout, not a perfect grid.
   Bridges where roads cross the river. Cars are clear 0.3 W rectangles on the
   road.
   - town (192, 1440, 300, 0.201): not better for the roads themselves
     (markings are identical in both projections); the 0.201 diff is the
     town's lifted buildings, not the road markings.
   - forest edge (192, 200, 300, 0.004): not better (no roads in this crop).
   - river + bridge (358, 1098, 300, 0.062): slightly better — the bridge
     deck is lighter and carries railings; centre line identical both sides.

1. **Bridges.** Deck slightly lighter than the road; railings as thin dark
   lines on both edges extending 1 W beyond each bank; shadow cast down-right
   on the water; deck lift represented by a shadow offset of
   BRIDGE_LIFT * W * shear (0.3 W * shear).
   - river + bridge (358, 1098, 300, 0.062): slightly better — the down-right
     bridge shadow on the water is the height cue; deck/railings identical
     both sides.
   - town (192, 1440, 300, 0.201): not better (no bridge in this crop).
   - forest edge (192, 200, 300, 0.004): not better (no bridge).

2. **Forest shading (both projections; it is lighting, not shear).** Each crown
   has a light highlight top-left, mid tone, dark rim bottom-right, tone jitter
   per crown, and a crown shadow cast down-right onto lower crowns and ground.
   A second palm-like (star-frond) species is ~15% of trees. Trunks kept for
   edge / sparse trees.
   - forest edge (192, 200, 300, 0.004): not better — forest is ground-cover
     lighting, identical in both projections; the tiny 0.004 diff is the few
     sparse tree objects whose canopies lift.
   - town (192, 1440, 300, 0.201): not better (sparse trees only).
   - river + bridge (358, 1098, 300, 0.062): not better.

3. **Taller structures.** Building lifts up to ~2 W, plus a water tower, a
   chimney and tall pylons. Shear 0.50 / 0.70 / 0.90: 0.50 modest, 0.70
   (default) strong vertical cues, 0.90 over-lifts.
   - town (192, 1440, 300, 0.201): clearly better — walls and lifted roofs
     dominate the diff; strong vertical cue next to the ship.
   - forest edge (192, 200, 300, 0.004): not better (no structures).
   - river + bridge (358, 1098, 300, 0.062): not better.

4. **Denser town.** 2–4 buildings per block, tight spacing, small yards;
   footprints non-overlapping.
   - town (192, 1440, 300, 0.201): clearly better — the town reads as a town
     with occluding buildings.
   - forest edge (192, 200, 300, 0.004): not better.
   - river + bridge (358, 1098, 300, 0.062): not better.

5. **Hangar and airbase.** Ribbed roof, tall wall with door, visible runway
   with markings.
   - town (192, 1440, 300, 0.201): clearly better — hangar wall + door read
     only in the oblique half.
   - forest edge (192, 200, 300, 0.004): not better.
   - river + bridge (358, 1098, 300, 0.062): not better.

6. **Bank relief.** Riverbank steps: a darker cliff edge on the south bank so
   the ground itself has a height cue.
   - river + bridge (358, 1098, 300, 0.062): slightly better — cliff edge
     adds a ground-height cue; the rest is shared with flat.
   - town (192, 1440, 300, 0.201): not better.
   - forest edge (192, 200, 300, 0.004): not better.

7. **compare.png at final scale.** Three 1:1 crops, each with the ship sprite
   at real size, flat vs oblique side by side.
   - town (192, 1440, 300, 0.201): clearly better — largest diff, driven by
     lifted buildings, walls and the hangar next to the ship.
   - forest edge (192, 200, 300, 0.004): not better — essentially identical;
     forest is lighting, not a height cue.
   - river + bridge (358, 1098, 300, 0.062): slightly better — bridge shadow
     and cliff edge are the only height cues.

## Decision

Left as a test card for review: look at `work/obliquetest/compare.png` and
`work/obliquetest/screen_mock.png`. The oblique side reads clearly better where
height cues exist (town, hangar, tall structures) and is not better where the
ground is flat cover (forest). If the oblique strip reads clearly better than
top-down next to the ship, proceed to the object-library / landmarks follow-up.
Otherwise the top-down plan stands.

## Test supersession record (m2f → m2h)

The old card `test_bggen_m2f.py::test_m2f_road_pixels_above_threshold` was
superseded and removed. It counted yellow centre-line pixels and required
`edge + center > 50000`; measured `(15861, 7493)` — FAIL. It was pinned to the
full-width centre-line bar defect that M2h removed (thin 2 px dashed centre line
along the axis, under 8% yellow coverage, covered by the m2h thin-line test).

Replaced by two tests in `test_bggen_m2f.py`:
- `test_roads_cover_scene_road_mask` — renders flat and requires at least 90%
  of the scene's `road_mask` area to be rendered as road (asphalt / edge /
  centre / deck / stop / railing). Derives the expected count from the scene,
  not a magic number. Verifies roads are visible by covering the road mask.
- `test_roads_switched_off_render_none` — negative case: an empty `road_mask`
  renders zero road pixels, so the suite can fail when road drawing breaks.
- `test_reserved_objects_do_not_intersect_roads` — pins the road reservation
  directly: no building/hangar/water-tower/chimney/pylon/tree footprint
  intersects a road strip (vehicles excluded — they drive on the road).

Before: 1 test, FAIL. After: 3 road tests, PASS (covered under the full
m2f/m2g/m2h run alongside m2d). The ≥90% coverage test and this reservation
test together: coverage catches indirect regressions, the reservation test
asserts the actual invariant (building-in-road was the original defect).
