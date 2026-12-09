# The smallest first-class vocabulary demonstrated by two ships

Design only. No compiler, schema, registry, Composer or renderer was
modified; every number below was measured from files that already
exist. Follows `arcforge/docs/experiments/enemy-vocabulary-yield.md`
(the `enemy.png` analysis) and answers its open question.

## The question

> What visual concepts should exist independently of an archetype so
> that multiple ships can reuse them?

Deliberately **not** the question "how would we re-express
`fighter_top` and `enemy_top` more elegantly". The two references are
evidence, not a refactoring target.

## Method

Four sources, all reproducible:

* `registry/archetypes/fighter_top.archetype.json` and
  `enemy_top.archetype.json` — anchors, parts, every shape.
* `docs/LANGUAGE.md` §anchors/§recipes and `schema/recipe.schema.json`
  — what the attachment model already permits.
* `docs/RECIPES.md` — the authoring contract.
* Footprint rasterization of each part's shapes (rects, ellipses,
  polygons; `mirror: "x"` applied about `x = 24`).

Ships are exactly these two archetypes: all five assets under
`library_src/ship/` name `fighter_top` (4 of them) or `enemy_top` (1).
(The only other `view: "top"` archetype, `pixel_sprite`, is not a ship.)
**Zero recipes apply to either today** — the ship vocabulary is empty.

## 1. The measurement

Each candidate concept was rasterized to a pixel footprint and the two
footprints translated so that their **owning socket coincided**, then
compared by IoU. This asks the right question: *does the same concept
occupy the same place relative to its socket on both ships?*

| concept | socket | fighter px | enemy px | shared | **socket-aligned IoU** |
|---|---|---|---|---|---|
| nose taper (bow) | `nose` — **(24,2) on both** | 54 | 48 | 42 | **0.700** |
| canopy | `cockpit` | 76 | 52 | 52 | **0.684** |
| wings | `wing_l` | 352 | 234 | 161 | 0.379 |
| fuselage | `nose` (as host) | 418 | 92 | 86 | 0.203 |
| engines | `engine_l` | 180 | 54 | 16 | **0.073** |

> **Read the `bow` row with §3.5 in mind.** Its 48 px on enemy is the
> *whole* `nose` part, including the `fill=outline` cell that §3.2
> leaves behind as linework. Over the geometry `ships/bow` actually
> carries, the row becomes 54 / 32 / 26 = **0.433**, below the separator
> below. The finding is written up in §3.5; the row above is left as
> originally measured.

`engines` also measures **0.000 with no alignment** — not one pixel of
fighter's engine mass coincides with enemy's.

A wider window around each socket (which also captures the host body)
gives 0.896 for `cockpit` and 0.844 for `nose`; those numbers are
dominated by both ships simply being solid there, so they are **not**
used as the criterion. The footprint comparison above is.

**The separator is ~0.5.** Two concepts clear it, three do not. That is
the whole empirical basis for the design below.

## 2. Per-concept verdicts

Categories: **recipe** (first-class unit) · **archetype-specific
geometry** · **not extracted** · **part**.

### fuselage / hull — archetype-specific geometry

Not reusable, and it should not be. Fighter's spans `y1..53` — it *is*
the spine, nose to stern. Enemy's spans `y13..43` — a mid-section with
a separate nose above and nacelles beside it. IoU 0.203; 0 shared
shapes.

It is also the **chassis**: `nose`, `cockpit`, `origin`, `wing_l/r`,
`engine_l/r` all hang off parts that are, or attach to, the fuselage.
A hull you could swap is a hull that invalidates every socket on it.

*Reusable?* No. *Socket:* it defines them. *Frame:* it owns the canvas
frame (48×66, centreline `x = 24`). *Params:* ramps only.
*Representation:* archetype-specific geometry.

### nose — **recipe** (`ships/bow`). The strongest candidate.

Both ships draw the same *silhouette rule*: an even-width centreline
taper from a 2-wide tip, widening by 2 per stage.

| | stage schedule | construction |
|---|---|---|
| fighter | `w2` y1-4 · `w4` y5-8 · `w6` y9-14 · `w8` y15-22 · `w10` y23-45 | full-width stage rects, base core + 1px shadow flanks |
| enemy | `w2` y2 · `w4` y3-7 · `w6` y8-10 | persistent 2-wide core + flank strips added, all shadow + one outline block |

Both satisfy `x_left = socket_x − w/2` for even `w`. Because `nose` sits
at `(24,2)` on **both**, that is exactly `x = −w/2` in anchor-relative
coordinates — **so the bow needs no `mirror` at all**, which sidesteps
the unexpressible 23.5 axis documented in `enemy-vocabulary-yield.md`
§3. This is the one place where the two ships' geometry is *the same
rule*, not merely the same name.

**Caveat (third reference, `third-ship-reference.md`).** The `+2 per
stage` step and the symmetry are real; the *even* parity is a sub-cell
phase artefact. A third reference rasterised with its symmetry axis on
a cell centre yields widths `3, 5, 7, 9, …` and satisfies the same rule
— it is the socket's placement *within* a cell, not the ship, that
decides parity. Its taper is also about twice as gradual (`w2,4,4,6,6,6,8…`
still widening at row 23 vs fighter's `w2,4,6` done by row 14), which
is why a cumulative footprint IoU against it is unstable.

*Reusable?* Yes, as a rule — but note what is **not** shared: the stage
schedule (4,4,6,8 vs 1,5,3 rows) and the fill decomposition (base+shadow
vs all-shadow+outline). *Socket:* `nose`, identical coordinates on both.
*Frame:* anchor-relative, `x` from the socket column, `y` from its row;
requires the socket to sit on the centreline and stage widths to be
even (parity is a phase choice, see the caveat above). *Params:* `stages`, `w0`, `step`, `h` are the natural set, but
**neither ship's schedule is uniform**, so parameters alone reproduce
neither exactly — the variant lives in the archetype key.
*Representation:* **recipe with keyed geometry.**

### canopy — **recipe** (`ships/cockpit`), keyed geometry

Aligning on `cockpit`, enemy's 52 px footprint is a **strict subset** of
fighter's 76 px (IoU 0.684). Same socket-relative box — fighter
`x[-3..+2] y[-8..+7]`, enemy `x[-2..+1] y[-7..+6]` — same layer
(`foreground`), same fill vocabulary. `cockpit` is owned by the `canopy`
part on **both** ships.

What differs is the silhouette: fighter is an ellipse capsule
(6×16 + 4×12); enemy is a pinched two-lobe rect stack with a 2-wide
waist at `y19-20`. One array cannot be both.

*Reusable?* Yes as a **unit** (same attachment, same parameters, same
enable guard, same motion-following); no as a drawing.
*Socket:* `cockpit` — but at (24,17) vs (24,20), three rows apart, so
the geometry must be socket-relative, never canvas-relative.
*Frame:* anchor-relative, centred on the socket.
*Params:* `w`, `h` (or a `percent` binding); the drawing variant is the
archetype key. *Representation:* **recipe, keyed geometry.**

### wings — archetype-specific geometry

0 shared shapes; IoU 0.379; different layer (`body` on fighter, `back`
on enemy); 5 shapes (polygon + `mirror`) vs 52 traced rects; sockets at
(11,41) vs (9,46). The planform is the ship's signature — extracting
"the wing" from two ships that disagree about everything except being a
wing is inventing a universal component.

*Reusable?* No. The **sockets** `wing_l/r` and `tip_l/r` are, and they
are already first-class. *Representation:* archetype-specific geometry.

### wingtip rails — archetype-specific geometry (enemy), socket shared

Enemy `rails` = two 1×22 bars at `x3`/`x44`, `y41..62`, layer `back`,
fill `$trim_ramp.shadow`; anchor-relative to `tip_l (3,50)` that is
`x=0, y=−9, h=22`.

Fighter has **no rails part**. Its `tip_l (5,47)` is the delta wing's
outer corner. Attaching the same unit there would add a new needle to
fighter — invented art, not reuse.

Worth recording: `tip_l`/`tip_r` **existed before `enemy_top` did**
(`enemy-vocabulary-yield.md` §1) and were then used for something else.
That is the strongest evidence that sockets outlive their first use —
and the reason the socket is the vocabulary, not the rail.

*Reusable?* Not yet — one ship uses it. *Representation:* not extracted;
revisit when a third reference draws something at `tip`.

### engines — archetype-specific geometry. **Do not extract.**

Same name, different concept: **IoU 0.073 aligned, 0.000 raw.**

| | fighter | enemy |
|---|---|---|
| topology | 2 side nacelles running `y36..53` | 3-part exhaust cluster `y42..59` (vent, spine, three aft mouths) |
| shapes | 5, using `mirror: "x"` | 15, no mirror |
| sockets | `engine_l/r` at (19,51)/(29,51) | `engine_l/r` at (17,58)/(30,58) **+ `engine_c`** |

Two vs three, flank vs stern, seven rows apart, and fighter has no
centre-engine socket. This is precisely the case where an `engines`
recipe keyed by archetype would be a filing cabinet rather than a
concept: nothing structural is shared except the word.

*Reusable?* **No — do not force it.** *Representation:* archetype-specific
geometry.

### nacelles — archetype-specific geometry (enemy only)

24 shapes, `x16..31 y27..54`, layer `body`. Fighter has no nacelles,
no nacelle socket, and no concept of one. *Reusable?* No — a concept
needs two ships. *Representation:* archetype-specific geometry.

### interior / detail linework — **not extracted at all**

| | fighter | enemy |
|---|---|---|
| `fill: "outline"` cells | **0** | **79** (wings 36, fuselage 19, nacelles 14, engines 6, canopy 3, nose 1) |
| how detail is expressed | bright trim lines (`$trim_ramp.shadow`, `$body_ramp.light`) | dark cells drawn by hand |

79 cells, 450 px, 53% of the sprite's outline — and load-bearing
(`enemy-vocabulary-yield.md` §4). But there is **no common socket**
(it decorates surfaces, not anchors), **no common tone** (dark on enemy,
bright on fighter), and the positions are determined by the drawing
rather than by any attachment point. It is a property of a *surface*,
and neither reference demonstrates a surface vocabulary.

*Reusable?* No. *Representation:* not extracted. Forcing it would mean
designing a region/panel abstraction first and then looking for a use.

### The socket set itself — already first-class

Not a new candidate, but the finding everything else rests on: **9 of 11
anchor names are shared**, `nose` and `origin` sit at *identical*
coordinates `(24,2)` and `(24,57)`, and `tip_l/r` outlived their first
use. Recipes already reference anchors by name. This is the vocabulary's
interface layer and needs no mechanism.

One wrinkle to record: **socket ownership varies.** `nose` belongs to
`fuselage` on fighter and to `nose` on enemy; `tip_l` belongs to `wings`
on fighter and `rails` on enemy. Geometry attached to a socket moves
with its owning part (`LANGUAGE.md:69,138`). Today only `flame` has
animation offsets, so the rule is inert on both ships — but ownership is
part of the contract and should be stated, not assumed.

## 3. What this proposes

### 3.1 The first reusable concepts

**Two.** Everything else fails the test.

1. **`ships/bow`** — the centreline taper at `nose`. The one concept
   where both ships follow the *same construction rule*.
2. **`ships/cockpit`** — the canopy capsule at `cockpit`. Same extent,
   same layer, same parameters; different silhouette, so keyed.

Both are **recipes**, not parts. That is not a preference: `load_registry()`
globs archetypes, recipes and styles only, and an asset document may set
`archetype: {name, params, size}` and nothing else. **A part cannot be
named from outside its archetype**, so "part" is not an available
category for a first-class unit — the four categories reduce to
*recipe* (2), *archetype-specific geometry* (5), *not extracted* (1).

### 3.2 Which existing geometry becomes an example

| concept | fighter geometry | enemy geometry |
|---|---|---|
| `bow` | `fuselage` shapes `[0][1][2][6][7][8][9][10][11]` (rows `y1..14`); optionally `[3][12][13]` (`y15..22`) | `nose` shapes `[1][2][3][4][5]` (`y2..10`) — enemy's outline cell `[0]` stays behind as linework |
| `cockpit` | `canopy` shapes `[0][1][2]` | `canopy` shapes `[0]`–`[8]` |

These are *examples*, not a refactoring instruction. Whether extraction
is worth doing is a separate decision from whether the concept is real.

### 3.3 The minimal attachment/socket model required

**No new mechanism.** The existing model already carries both concepts:

* **socket** = an anchor `{part, at}` declared in the archetype,
  referenced by name via `requires_anchors` and each shape's `anchor`.
* **frame** = anchor-relative in recipes, absolute in archetypes
  (`LANGUAGE.md:118`).
* **motion** = recipe geometry follows its anchor's owning part
  (`LANGUAGE.md:69,138`).
* **applicability** = `applies_to` + `requires_anchors`, with geometry
  optionally keyed per archetype. Coverage is enforced: a key missing
  from `geometry` while listed in `applies_to` is `E_RECIPE_GEOMETRY` at
  both lint and render (measured).
* **params** = `int | bool | enum | ramp | percent`, guarded by `when`.
* **exclusivity** = `slot` / `stackable` / `conflicts_with`.

Three **conventions** (not mechanisms) the vocabulary needs:

1. **The shared socket set is the contract.** A concept may attach only
   at `nose`, `cockpit`, `origin`, `wing_l/r`, `tip_l/r`, `engine_l/r`.
   A concept needing a new socket must first justify that socket on a
   second ship.
2. **Socket-relative only** — no canvas coordinates (already the
   authoring rule, `RECIPES.md:56`).
3. **No `mirror` in shared concepts.** Zero recipes in the library use
   it, and the required axis `23.5` is inexpressible
   (`enemy-vocabulary-yield.md` §3). The bow shows the way out: draw
   full-width even stages and you get symmetry for free.

Known gap, recorded not fixed: **parts are not a vocabulary unit.**
That is why nothing above is filed as a part.

### 3.4 What remains archetype-specific

`fuselage`, `wings`, `engines`, `nacelles`, `rails` — all of them, plus
the two things *inside* the proposed recipes that the evidence says are
per-ship: the bow's stage schedule and fill decomposition, and the
canopy's silhouette (carried by the archetype key). In short: the
**rule** is shared, the **schedule** is not.

### 3.5 One composition that proves the model works

**Implemented.** `registry/recipes/ships/bow.recipe.json` —
`applies_to: ["fighter_top", "enemy_top"]`, `requires_anchors: ["nose"]`,
`slot: "bow"`, `layer: "body"`, geometry keyed, parameters
`enabled:bool` and `stages:int(1..3)`.

`fill_mode:enum`, which the earlier sketch of this section carried, was
**deliberately dropped**: the per-ship fill difference is already carried
by the keyed geometry (fighter draws a `base` core with `shadow` flanks,
enemy draws `shadow` only), so a `fill_mode` parameter would have had no
observable effect on either ship. A parameter nothing reads is fake
semantics (arcforge AGENTS.md rule 1), not a feature.

Seven files changed, nothing else: the recipe; both archetypes
(`fighter_top` `fuselage` 20 → 11 shapes, `enemy_top` `nose` 6 → 1
shape); and all five `library_src/ship/example_ship*.json`, which gained
`features: [{"recipe": "bow"}]` plus a `feature_present` assertion.

Three assertions, none of which requires an artistic judgement:

1. **Extraction is lossless — PASS.** Move the bow shapes out of both
   archetypes into the recipe; both renders must be **byte-identical to
   their current baselines**. All five ship assets re-rendered: the
   `out/` trees (PNG bytes *and* atlas) are byte-identical to the
   pre-change baseline, the only stdout difference being the `--out`
   path passed on the command line. Frame hashes match
   `tests/golden_lib/ship.*.json` for all five (`ship.fighter_red`
   5 frames, `ship.fighter_blue` 5, `ship.fighter_gold` 5,
   `ship.fighter_steel` 5, `ship.enemy` 1). No golden changed.

   Why this was safe, measured rather than assumed: the painter sorts by
   `(li, seq)` so layer dominates and only same-layer order can matter —
   and there is **zero same-layer bbox overlap** between the extracted
   shapes and every shape left behind, on either archetype. Recipe shapes
   take `at` and `part` from their anchor, and `nose` maps to part
   `fuselage` (fighter) and `nose` (enemy): exactly the parts the shapes
   came from, so per-part offsets and rotations (`arcforge_ref.py:1819`)
   are unchanged too.

2. **The unit is load-bearing on both — PASS, but the predicted counts
   were wrong.** With `enabled: false`:

   | | changed | disappear | appear | recoloured | y range | px at `y ≥ 14` |
   |---|---|---|---|---|---|---|
   | fighter (5 frames) | 300 (60/frame) | 250 | **0** | 50 | 0..12 | **0** |
   | enemy (1 frame) | 52 | 44 | **0** | 8 | 1..10 | **0** |

   Nothing is added anywhere, and **no pixel outside the band changes** —
   every changed pixel sits at `y ≤ 12` on fighter and `y ≤ 10` on enemy,
   comfortably inside the predicted `y ≤ 13`. Every changed pixel *outside
   the recipe's own rectangles* is within 1 px of one of them and is the
   style pack's outline colour `(24, 20, 28)`: that is the outline pass
   regenerating around the new silhouette, not a stray shape.

   The recipe's own rectangle union is **60 px on fighter (54 of them
   within `y ≤ 13`) and 32 px on enemy — not 48.**

3. **The same knob moves both ships — PASS.**

   | | `stages: 1` | `stages: 2` |
   |---|---|---|
   | fighter | changes confined to `y 5..12` | changes confined to `y 9..12` |
   | enemy | changes confined to `y 3..10` | changes confined to `y 8..10` |

   Those are exactly where each ship's stage 2 and stage 3 begin
   (fighter 5 and 9, enemy 3 and 8), so both tapers cut at the same
   stage boundary on the same parameter while drawing different pixels.

#### Finding: the "48 px on enemy" was the wrong set

The predicted 48 came from §1's table and is **not** what the recipe
carries. §1 measured the enemy's *whole* `nose` part — 48 px — which
includes `nose[0]`, the 4×4 `fill=outline` cell at `y9..12`. §3.2 says
that cell "stays behind as linework", and it does: it is still in the
archetype and `enabled: false` leaves it untouched. The like-for-like
count for the extracted bow is **32 px**. The fighter's 54 was correct,
because §1's fighter figure was already computed over the extracted
shapes.

**This propagates to §1's headline number.** The 0.700 is
`42 / (54 + 48 − 42)`, and all 16 shared pixels come from `nose[0]`.
Measured over the geometry the recipe actually carries it is
`26 / (54 + 32 − 26)` = **0.433**, below this document's own ~0.5
separator. Whether `bow` passes the key test therefore depends on
whether enemy's outline cell counts as part of the concept — a
classification question, not a measurement one, so it is stated here
rather than resolved. The *composition* result below is unaffected: the
recipe exists, attaches to both ships through one socket, is parameterized
once and renders both ships byte-identically.

Assertions 2 and 3 were run as explicit renders of **both** assets, as
required: `arcforge_ref.py:2931` renders a recipe's examples only against
`applies_to[0]`, and `:2946` skips the size sweep for archetypes with no
`size` — so **lint PASS proves only `fighter_top`.** (Measured during the
earlier probe: a deliberately planted bad anchor in the second ship's key
gave `lint PASS`, `render FAIL`.)

**Gates.** `make lint`: PASS with 16 diagnostics, byte-identical to the
pre-change baseline (`W_CLIPPED: 1` is the pre-existing `energy_sword`
example, `W_OCCLUDED: 15` unchanged), recipes 24 → 25 and **zero**
diagnostics naming `bow`. `make check`: ALL GREEN, 0 warnings. One
content pin moved with it: `tests/test_m43_parity.py` lint stats
`(16, 24, 8)` → `(16, 25, 8)`, re-pinned with a comment — that gate
exists to force a registry change to be *seen*, and its own comment
records REVIEW-1 doing the same. The C/Python lint parity passed before
and after; the C tool loads the registry at runtime, so a data-only
recipe needs no C change.

What this composition does **not** prove: drawing-level reuse. Keyed
geometry is required because the schedules and fills differ. The claim
being tested is *unit* reuse — same socket, same parameters, same guard,
same motion-following, same file attached on both — which is materially
stronger than sharing a name and materially weaker than sharing pixels.

Not implemented, by instruction: first-class `parts`, new socket
mechanisms, new compiler features, `mirror` changes, cockpit recipes,
generic composition architecture.

## 4. The key test, answered

> Can the same vocabulary concept be materially used by both ships,
> rather than merely having the same name?

**Yes for 2 of 8.** `bow` and `cockpit` are attached at the same
sockets, drawn on the same layers, parameterized the same way,
disableable the same way, and would follow the same parts. Their
footprints occupy the same socket-relative region on both ships
(0.700, 0.684).

**No for 6.** `engines` shares only a word (0.073 — and 0.000
unaligned: two nacelles vs a triple exhaust). `rails` and `nacelles`
have no counterpart on the other ship. `linework` has no socket and no
common tone. `fuselage` and `wings` are the chassis and the signature —
0.203 and 0.379, and extracting them would be designing an abstraction
and then hunting for a reason to use it.

The distinguishing test is **structural, not lexical**: do the two
ships' versions occupy the same socket-relative region and play the same
role? For two concepts yes. For six, no. Where the answer is no, this
document does not force reuse.

## Limits

* **Two references.** The 0.5 separator is a reading of five data points,
  not a calibrated threshold. A third ship could move it in either
  direction. **Tested:** `third-ship-reference.md` measures a third
  reference and finds the separator is cut-dominated — the same ship
  scores 0.23–0.65 against these two baselines depending on how much of
  the taper is called the bow, crossing 0.5 in both directions. Read the
  data points per stage, not as a cumulative threshold.
* **Rasterization is approximate** for ellipses; the bow and canopy
  conclusions survive it (both were confirmed against the shape lists
  and the rendered sprites), the wings/fuselage/engine conclusions are
  far enough apart that it cannot change them.
* **IoU measures extent, not decomposition.** The bow's two ships build
  the same silhouette out of differently-filled shapes; that is stated
  rather than averaged away.
* **The proof is implemented, and it exposed a counting error.**
  §3.5 now records the measured results: extraction is lossless, both
  renders are byte-identical to their goldens, `enabled` removes only the
  bow band, and `stages` truncates both ships. The one prediction that
  did not hold is §1's "48 px on enemy" — the recipe carries 32, because
  §3.2 leaves `nose[0]` behind — which also means §1's 0.700 is 0.433
  over the extractable geometry. See the finding in §3.5.
* `enemy2.png` remains unused, by design.
