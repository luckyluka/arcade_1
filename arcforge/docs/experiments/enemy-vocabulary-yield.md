# What `enemy.png` taught the library: vocabulary yield of one reference

Recorded under root `AGENTS.md` rules 7/8 and arcforge rule 8. No
compiler, schema, registry or golden changed — this is a measurement
document.

## The question

The working goal for this repository is that **references grow the
vocabulary, and the vocabulary enables composition** — importing a
reference should eventually be the exception. That makes the natural
per-reference question:

> How many new shapes did this reference cost, and how much of that
> cost landed somewhere *reusable*?

This document answers it for `enemy.png`, the second ART-T reference,
whose archetype is `registry/archetypes/enemy_top.archetype.json` (route
B of `art-t-tier2-enemy-archetype.md`). The point is not to relitigate
that card's fidelity numbers — those measured whether the decomposition
was faithful. This measures what the decomposition **left behind** in
the library.

## The lens

Every number below comes from four sources, all reproducible:

* the two ship archetypes in `registry/archetypes/`,
* `tools/arcforge_ref.py` (the reflection formula and the mirror axis),
* a render of `library_src/ship/example_ship_enemy.json` at scale 1,
* a render of the same asset with the outline-filled shapes deleted.

Nothing was authored for this document.

## 1. Concept inventory — what the reference taught, and where it landed

| concept the reference showed | landed as | reusable? |
|---|---|---|
| swept delta wing planform | `wings` part — 52 shapes | no, welded into `enemy_top` |
| wingtip rails (long outboard pods) | `rails` part — 2 shapes; `tip_l`/`tip_r` anchors **already existed** | no |
| triple exhaust, centre engine | `engines` part — 15 shapes; **`engine_c` anchor** | **yes — the one new socket** |
| mid-body nacelles | `nacelles` part — 24 shapes; no `fighter_top` equivalent | no |
| narrow cockpit stripe | `canopy` part — 9 shapes | no |
| a distinct nose, separate from the fuselage | `nose` part — 6 shapes (`fighter_top` folds it into `fuselage`) | no |
| dark hull, outline-heavy rendering | 79 `fill: "outline"` cells; **no style-pack change** | no |

Seven concepts. **One** landed in a layer another asset could reach: the
`engine_c` anchor. `fighter_top` does not have it, so a future ship with
a centre engine inherits a socket it did not have to invent.

The other six are real — they are visible, they are correct, they are
*in the sprite* — but they are reachable only by choosing
`archetype.name = "enemy_top"`.

## 2. Shape accounting — the 133

| | `fighter_top` | `enemy_top` |
|---|---|---|
| parts | 7 | 8 |
| shapes | **38** | **133** |
| polygons / ellipses | 6 / 2 | **0 / 0** |
| shapes carrying `mirror: "x"` | 11 | **0** |
| `fill: "outline"` shapes | 0 | **79** |

`enemy_top` is 133 rectangles and nothing else. `fighter_top` is a
drawing — polygons, ellipses, eleven mirrored shapes. The difference is
not style, it is **method**: one was drawn, one was traced cell for cell.

Decomposing the 133:

| bucket | count | share |
|---|---|---|
| `fill: "outline"` — outline colour drawn by hand | 79 | 59% |
| right half of a symmetric pair — `mirror` could not generate it | 60 | 45% |
| both of the above | 37 | — |
| **either (process cost)** | **102** | **77%** |
| neither — semantic new geometry | **31** | **23%** |

Roughly a quarter of the reference's shape cost is geometry a vocabulary
would recognise as a shape. The rest is the *process* of tracing.

## 3. Finding 1 — there is no vocabulary for half-pixel symmetry

`enemy_top` uses `mirror: "x"` zero times, and `fighter_top` uses it
eleven times. The recorded reason was "sum-48 vs art's sum-47"; this
measurement says what that actually means.

`reflect_shape` (`tools/arcforge_ref.py:1005`) documents the rule:

> a rectangle `[x, x+w)` lands on `[2a−x−w+1, 2a−x+1)`

and the axis comes from `floor($W/2)` when the archetype declares no
`mirror_axis` (`:1399`). On a 48-wide canvas `a = 24`, so a 1px rect at
`x` lands at `48−x`. The canvas's natural horizontal flip is `47−x`.
**They differ by one column.**

Rendered ground truth — `enemy_top`, 1134 ink pixels:

| reflection | ink pixels that do not match |
|---|---|
| `x' = 47−x` (axis 23.5 — the sprite's real symmetry) | **0 of 1134 (0.00%)** |
| `x' = 48−x` (axis 24 — what `mirror: "x"` produces) | **476 of 1134 (41.98%)** |

Shape-level agreement: of `enemy_top`'s 133 rects, **120** have a partner
at `x' = 48−x−w` and **0** have one at `x' = 49−x−w`, which is the
formula `mirror` actually applies.

So the sprite's symmetry axis is `23.5`. No `mirror_axis` can express
it: `:1390` requires `isinstance(axis_val, int)`, and solving
`2a−x−w+1 = 48−x−w` gives `a = 23.5`. Both integer candidates are one
column out in opposite directions.

**Cost:** 60 of the 133 shapes — **45%** — are hand-authored duplicates
of a half that a working primitive would have generated.

`fighter_top` is not evidence against this: its render matches neither
axis (24.7% off at 23.5, 25.5% at 24), because it mixes mirrored
elements with hand-placed ones. It was *drawn* to the system's rule, not
traced from art that follows the canvas flip. The limitation bites
specifically on **traced even-width art**, which is exactly what the
import pipeline produces.

## 4. Finding 2 — outline linework is half hand-drawn, and has no home

`enemy_top` draws `outline` colour directly in **79 shapes (59%)**;
`fighter_top` does it **0** times. In this system outline is normally
produced by an automatic post-pass, a pure function of the resolved
grid.

Is that redundant? No — measured by deletion:

| render | ink pixels |
|---|---|
| as committed (133 shapes) | 1134 |
| 79 outline-filled shapes deleted (54 shapes left) | 684 |
| lost | **450** |
| gained | **0** |

All 450 lost pixels were outline colour `(24, 20, 28)`. Breaking the
sprite's ink down by colour:

| | pixels | share of ink |
|---|---|---|
| outline colour, total | 852 | **75%** |
| — supplied by the automatic pass | 402 | 47% |
| — supplied by hand-drawn cells | **450** | **53%** |

Three quarters of this sprite is outline. Slightly more than half of
that outline the automatic pass cannot infer — interior detail lines
(panel edges, the cockpit stripe, the delta wing's inner edge) are
*inside* the silhouette, so a boundary pass never sees them.

These 450 pixels are load-bearing, not waste. But they have **no
vocabulary unit**: there is no way to say "a panel line here" as a
reusable thing. You author raw cells welded into one archetype, which is
why the count is 79 and not something a parameter could move.

## 5. Finding 3 — cross-ship reuse is nominal, not material

| | |
|---|---|
| part **names** shared by both ships | 4 of 7 (`canopy`, `engines`, `fuselage`, `wings`) |
| part **shapes** shared by both ships | **0 of 171** |
| anchors shared | 9 of 10 (enemy-only `engine_c`, fighter-only `tail`) |
| `params` | byte-identical specs (`body_ramp`, `trim_ramp`) |
| recipes applicable to either ship | **0** |

`wings` exists on both ships: 5 shapes on one, 52 on the other, **zero**
in common. The shared vocabulary today is a shared *vocabulary of
names* — which is worth having, it is how `requires_anchors` and
`applies_to` can be written at all — but nothing material passes between
them.

## 6. Vocabulary yield

| layer | added by this reference |
|---|---|
| sockets (anchors) | **+1** — `engine_c` |
| plugs (recipes) | **0** |
| parameters | **0** (identical to `fighter_top`'s) |
| styles | **0** |
| archetypes | +1 (the whole thing is one archetype) |
| **shapes** | **+133** |

**Yield: one socket, 133 shapes.** Of those 133, 31 are semantic
geometry and 102 are process cost; of the 31, none reached a layer
another asset can use.

## 7. What this implies

The vision for this repository is *reference → decompose → vocabulary →
composition*. This reference completed the first two steps faithfully —
the fidelity numbers in `art-t-tier2-enemy-archetype.md` prove the
decomposition was honest — and then **deposited the result in the one
layer that cannot be composed.**

Three gaps, in the order the measurements put them:

1. **Parts are not a vocabulary unit.** Eight semantic parts were
   produced; none can be authored, named, discovered or reused on its
   own. `load_registry()` globs archetypes, recipes and styles only, and
   an asset document may set `archetype: {name, params, size}` and
   nothing else. The decomposition is real and immediately entombed.
2. **Symmetry about a canvas boundary is inexpressible.** Traced
   even-width art wants axis `23.5`; `mirror_axis` must be an integer.
   45% of this reference's shapes are the price.
3. **Detail linework has no unit.** 450 outline pixels that no
   automatic pass can infer, and no way to express them other than raw
   cells in one archetype.

Note that all three are about *where authored geometry is allowed to
live*, not about the rasterizer. The rendering is fine — 0.00%
asymmetry, PASS on every assertion, golden frame hash stable.

## 8. Limits of this measurement

* **One reference.** The mirror conclusion is derived from the formula
  and confirmed on one sprite; `fighter_top` was the only comparison
  available and it is drawn, not traced. "Bites traced even-width art"
  is a hypothesis with a mechanism, not yet a count across references.
* **"Process cost" is a category, not a verdict.** The 102 shapes in
  section 2 are shapes no vocabulary *would have needed*, but they are
  not wrong — 450 of their pixels are the only outline the sprite gets.
  The claim is that they are unreusable, not that they are unnecessary.
* **The counterfactual is not quantified.** This document does not claim
  how many of the 133 a parts library would have avoided; that needs the
  library to exist first. What it establishes is the baseline: 133 in,
  one socket out.
* **`enemy2.png` remains unused**, by design — measured, reported, not
  wired up (`art-t-tier2-enemy-archetype.md`).

## Reproduction

```sh
# shape accounting, pair counts, cross-ship overlap
python3 - <<'PY'
# counts per archetype: parts, shapes, mirror, fill=="outline"
# partner search at x'=48-x-w (art) vs x'=49-x-w (mirror, a=W//2)
PY

# sprite symmetry and the outline-deletion render
arcforge render library_src/ship/example_ship_enemy.json --out /tmp/v --scale 1
# then re-render with every fill=="outline" shape deleted and diff base.png
```

The reflection rule is `reflect_shape` at `tools/arcforge_ref.py:1005`;
the axis fallback is `:1385-1399`.
