# CARD LIB -- Mega Library

This document is the L0 taxonomy and audit for the reusable building-block
library. It proposes structure and release targets. It adds no registry
entries and changes no language semantics.

The taxonomy has been revised toward a large, coherent component catalog:
canonical humanoid front/side plans, reusable part families, defer-first
planning for low-demand creature plans, and three visual families plus
palette/test variants. This remains an audit and proposal; no L1 entry is
approved by this document.

## 1. Current inventory

### Registry counts

| kind | files | lines | bytes |
|---|---:|---:|---:|
| archetypes | 14 | 9,005 | 173,494 |
| recipes | 24 | 1,278 | 45,745 |
| style packs | 8 | 733 | 12,211 |
| rig templates | 2 | 87 | 4,749 |

The C tool reports 14 archetypes, 24 recipes, and 8 style packs.
`build/arcforge lint` exits successfully (rc 0) and reports 16 warnings:
`energy_sword` example 1 clips 34 pixels (`W_CLIPPED`, the only
recipe-level warning) and 15 `W_OCCLUDED` cells from the L1
`humanoid_front_pilot` size sweeps. No `E_*` diagnostic is reported.
(Counts re-measured 2026-12-05, REVIEW-1: the L0 snapshot predated the
CARD-L1 pilot archetype and the `pixel_sprite` archetype from `ed82031`.)

The three staged rigs build in 1.08-1.12 seconds each through
`tools/rig_build.py`, including reference-Python validation and rendering:

| rig | rig lines | rig bytes | build seconds | frames |
|---|---:|---:|---:|---:|
| ranger | 50 | 2,881 | 1.08 | 28 |
| warrior | 48 | 2,875 | 1.12 | 28 |
| wizard | 52 | 3,006 | 1.09 | 28 |

The generated staging archetypes are 1,674-1,845 lines and 29,999-32,644
bytes. The corresponding files in `registry/archetypes/` are byte-identical
SHA-256 matches. They should not be copied or deleted as part of L0.

### Archetypes

| archetype | view | canvas | size / proportions | anchors | animations | status |
|---|---|---|---|---|---|---|
| `bat_flyer` | front | 24x16 | fixed | `origin`, `mouth`, `wing_l`, `wing_r` | `idle` | registry; lint clean |
| `beetle_walker` | front | 24x16 | fixed | `origin`, `top` | `walk` | registry; lint clean |
| `humanoid_front_pilot` | front | 56x56 | body height 16-48 px (default 32); chibi/heroic/stocky presets | `origin`, `head`, `head_top`, `head_center`, `neck`, `headgear`, `shoulder_l`, `shoulder_r`, `hand_l`, `hand_r`, `hip`, `foot_l`, `foot_r`, `back` | idle_breathe, walk_cycle, attack_slash | registry; CARD-L1 pilot, lint clean |
| `humanoid_front_scalable` | front | 48x46 | 12-64 px; 3 classes; 3 proportions | `origin`, `head_center`, `hand_r`, `foot_l`, `foot_r` | idle, walk, attack, hurt, death | registry; lint clean |
| `humanoid_hero` | front | 32x32 | fixed | `origin`, `head_top`, `head_center`, `neck`, `hip`, `shoulder_l`, `shoulder_r`, `hand_l`, `hand_r`, `foot_l`, `foot_r`, `back` | idle, walk, attack, hurt, death | registry; lint clean |
| `humanoid_side` | side/right | 44x40 | 12-64 px; 4 classes; 4 proportions | `origin`, `head`, `hat`, `hand_f`, `hand_b`, `foot_f`, `foot_b`, `back` | idle, walk, attack, hurt, death | registry; lint clean |
| `knight_front` | front | 96x96 | fixed; shaded 15 look | `origin`, `head_top`, `hand_r` | idle, walk, attack | registry; lint clean |
| `mage_front` | front | 96x96 | fixed | `origin`, `head_top`, `hand_r` | idle, walk, attack, hurt, death | registry; lint clean |
| `pixel_sprite` | top | 32x32 | 6-128 px width/height | `origin` | none | registry; Cloudfall sprite host added by `ed82031` |
| `ranger` | front | 96x96 | fixed | `origin`, `head_top`, `hand_r` | idle, walk, attack, hurt, death | registry and byte-identical staging copy |
| `slime_walker` | front | 20x16 | fixed | `origin`, `top`, `back`, `eye_l`, `eye_r` | idle, walk | registry; lint clean |
| `warrior` | front | 96x96 | fixed | `origin`, `head_top`, `hand_l`, `hand_r` | idle, walk, attack, hurt, death | registry and byte-identical staging copy |
| `wizard` | front | 96x96 | fixed | `origin`, `head_top`, `hand_l`, `hand_r` | idle, walk, attack, hurt, death | registry and byte-identical staging copy |
| `x1_showcase` | front | 26x28 | 20-40 px | `origin`, `badge0`, `badge` | idle, walk, attack | inventory/test archetype, not a normal game character |
| `humanoid_front_pilot` | front | 56x56 | body height 16-48 px (default 32); chibi/heroic/stocky presets | `origin`, `head`, `head_top`, `head_center`, `neck`, `headgear`, `shoulder_l`, `shoulder_r`, `hand_l`, `hand_r`, `hip`, `foot_l`, `foot_r`, `back` | idle_breathe, walk_cycle, attack_slash | registry; CARD-L1 pilot, lint clean |
| `pixel_sprite` | top | 32x32 | 6-128 px width/height | `origin` | none | registry; Cloudfall sprite host added by `ed82031` |

The two parametric humanoids already demonstrate proportion presets, but
their head/hand/foot/neck anchors do not share one consistent vocabulary.
The fixed-size heroes are large, bespoke archetype documents.

### Recipes

| family / category | recipe count | existing recipes | applies mainly to |
|---|---:|---|---|
| enemy/mouth | 1 | `bat_fangs` | `bat_flyer` |
| enemy/head | 1 | `slime_crown` | `slime_walker` |
| enemy/back | 1 | `slime_spikes` | `slime_walker` |
| humanoid/headgear | 5 | `cap_round`, `hair_short`, `hat_wizard`, `helmet_closed`, `helmet_open` | hero / side / front-scalable |
| humanoid/weapons | 3 | `axe_simple`, `energy_sword`, `sword_plain` | hero / front-scalable |
| humanoid/defense | 3 | `shield_round`, `shoulder_armor_heavy`, `shoulder_armor_light` | hero |
| humanoid/back | 3 | `backpack_small`, `cape_short`, `cape_torn` | hero |
| humanoid/feet | 3 | `boots_heavy`, `boots_light`, `boots_round` | hero / side / front-scalable |
| humanoid/body/waist/hands/face | 4 | `belt_buckle`, `gloves`, `moustache_block`, `overalls` | side |

These counts overlap because one row can contain several related families;
the source of truth remains the 24 recipe files, not this summary.

Existing recipe geometry anchors:

| anchor class | recipes |
|---|---|
| `head` / `head_center` / `hat` / `head_top` | `helmet_closed`, `helmet_open`, `hair_short`, `hat_wizard`, `cap_round` |
| `hand_l` / `hand_r` / `hand_f` / `hand_b` | `shield_round`, weapons, `gloves` |
| `foot_l` / `foot_r` / `foot_f` / `foot_b` | `boots_heavy`, `boots_light`, `boots_round` |
| `back` / `hip` / `origin` | capes, backpack, belt, overalls |
| `shoulder_l` / `shoulder_r` | shoulder armor |
| creature-specific `mouth`, `top`, `back`, `head`, `wing_l`, `wing_r` | bat and slime recipes |

Every recipe declares `requires_anchors`: the field is required by
`schema/recipe.schema.json`, all 24 recipes carry it, and validation
fails with `E_MISSING_ANCHOR` when a recipe's required anchor is absent
from the archetype (C `validate`, oracle parity). Anchor compatibility is
therefore encoded by recipe `applies_to` + `requires_anchors` plus its
geometry anchor strings. What is still missing is L1/L2 *catalog*
metadata (family, tags, size_range … below), not a language/schema change
in this card.

### Style packs

| style pack | outline | ramps | shading | role |
|---|---|---|---|---|
| `arcade_16` | outer; 1px; inner on humanoid front parts | 3-tone steel/red/blue/gold/skin | flat volume-like tones | baseline chunky arcade |
| `arcade_16_dusk` | same baseline rules | dusk variants | none | palette variant |
| `arcade_16_ember` | same baseline rules | ember variants | none | palette variant |
| `arcade_16_mint` | same baseline rules | mint variants | none | palette variant |
| `arcade_16_ocean` | same baseline rules | ocean variants | none | palette variant |
| `arcade_16_min3` | baseline + 3px minimum feature | same as arcade 16 | none | negative-quality fixture |
| `platformer_24` | outer; inner on side parts | 3-tone six ramps | none | level-1 side/terrain cast |
| `shaded_15` | outer; inner on many detailed parts | 5-tone steel/team; 4-tone skin | upper-left light `[-606,-660,496]`, Bayer 2x2 | detailed 96px shaded look |

The 5 palette variants currently share mechanics and differ mainly in
colours. They are variants of one arcade visual family, not independent
measures of visual coherence. `shaded_15` is materially different and
should remain a separate quality tier.

### Staging and acceptance state

`staging/` contains three rigs and three generated archetypes:

| name | rig | staged archetype | registry copy |
|---|---|---|---|
| ranger | present | present | byte-identical |
| warrior | present | present | byte-identical |
| wizard | present | present | byte-identical |

No staging-only asset appears in [arcforge/output/accepted.txt](/home/luka/Documents/arcade1/arcforge/output/accepted.txt);
it lists `warrior`, `ranger`, and `wizard`. L0 proposes no merge or deletion.
The staged ranger/warrior/wizard work may still be owner-controlled output,
so it remains untouched.

Existing goldens comprise 14 JSON golden files with 259 lines and 16,329
bytes under `tests/golden/`. No golden for a new library block exists under
a separate `tests/golden_lib/` directory; L0 creates none.

## 2. Proposed body-plan taxonomy

A body plan is a skeleton plus a stable anchor contract. New creatures
should reuse a body plan and attach recipes; they should not introduce a
new 1,000-line archetype without an explicit body-plan extension.

This taxonomy is the approved L0 operating model:

- Maintain two humanoid plans: front and side. They are separate view
  contracts, not one interchangeable humanoid archetype.
- Normalize only the canonical anchors shared by all plans. Preserve
  view-specific aliases explicitly.
- Add one body plan at a time. Pilot humanoids first; then quadruped,
  flyer, blob, and insect/crawler in that owner-reviewable order.
- Defer serpent, plant, vehicle/mech, and tile plans until a real game
  asset or owner card requires them. Do not expand archetypes for
  hypothetical coverage.
- Scale the library through recipes and part families. Palette and
  proportion variants use parameters or variants, not new skeleton files.

### Shared anchor vocabulary

Where anatomically meaningful, all plans use these names:

| anchor | meaning |
|---|---|
| `origin` | feet/ground pivot or drawable centre pivot |
| `head` | primary head attachment point |
| `headgear` | headgear attach point; `hat` is a legacy alias |
| `neck` | neck/torso boundary |
| `shoulder_l`, `shoulder_r` | screen-relative left/right shoulders |
| `hand_l`, `hand_r` | screen-relative humanoid hand points |
| `foot_l`, `foot_r` | screen-relative foot points |
| `back` | rear mounting point |
| `hip` | belt/waist and lower-back mount |
| `mouth` | facial/mouth detail |

Plan-specific paired names are allowed but must be explicit:
`wing_l`/`wing_r`, `leg_l`/`leg_r`, `tail_base`/`tail_tip`,
`antenna_l`/`antenna_r`, `mount_l`/`mount_r`, and `wheel_l`/`wheel_r`.

For side-view humanoids, `hand_f`/`hand_b` and `foot_f`/`foot_b` are explicit
near/back aliases. They map to `hand_l/r` or `hand_r/l` only through a
view-compatibility table; they are not silently renamed or treated as the
same geometry. Existing `head_center`, `head_top`, and `hat` names remain
legacy aliases and should migrate only in a future documented compatibility
card.

### Proposed plans

| body plan | skeleton / minimum parts | precise anchors | existing closest match | proposed sizes/views |
|---|---|---|---|---|
| `humanoid_front` | neck, torso, 2 arms, 2 hands, 2 legs, 2 feet, head | `origin`, `neck`, `head`, `headgear`, `shoulder_l/r`, `hand_l/r`, `hip`, `back`, `foot_l/r` | `humanoid_front_scalable`, `humanoid_hero`, `knight_front`, 96px heroes | 16-64 small/medium/large; front |
| `humanoid_side` | near/back leg, torso, near/back arm, head | `origin`, `neck`, `head`, `headgear`, `shoulder_f/b`, `hand_f/b`, `hip`, `back`, `foot_f/b` | `humanoid_side` | 12-64; side/right |
| `quadruped` | torso, head, 4 legs, 4 feet, tail mount | `origin`, `head`, `mouth`, `neck`, `back`, `tail_base`, `leg_l/r_f/b`, `foot_l/r_f/b` | no exact current plan | 16-48; side/front |
| `flyer` | compact body, 2 wings, head/mouth, tail optional | `origin`, `body`, `head`, `mouth`, `wing_l/r`, `tail_base` | `bat_flyer` | 12-32; front and side |
| `blob` | single body, 0-2 face anchors | `origin`, `top`, `back`, `mouth`, `eye_l/r` | `slime_walker` | 12-32; front |
| `insect_crawler` | shell/body, 4-8 legs, head | `origin`, `head`, `mouth`, `back`, `shell`, `leg_l/r_1...n`, `antenna_l/r` | `beetle_walker` | 16-32; front/top-side |
| `serpent` | deferred: head, body segments, tail | `origin`, `head`, `mouth`, `back`, `tail_base`, `tail_tip`, `segment_1...n` | no exact current plan | add only on demand |
| `plant` | deferred: base, stem(s), crown | `origin`, `root`, `stem`, `head`, `leaf_l/r`, `back` | no exact current plan | add only on demand |
| `vehicle_mech` | deferred: hull, cockpit, 2 mounts | `origin`, `body`, `cockpit`, `head`, `mount_l/r`, `hand_l/r`, `back`, `wheel_l/r` | no exact current plan | add only on demand |
| `tile` | deferred full-cell drawable | `origin`, `center`, `edge_l/r/t/b` | `x1_showcase` | fixed cells; top/front |

The plan names are proposals. L0 does not add fields or archetypes. Future
implementation should remain on existing supported language constructs.

## 3. Proposed part families

The first-release catalog should aim for breadth in usable game categories,
not raw file count. Duplicate geometric variants should be consolidated by
parameters. A block is counted as a distinct first-release entry only when
it has its own silhouette, attachment behavior, or authored animation.

| family | required anchors | body plans | target first-release blocks |
|---|---|---|---|
| headgear | `head` or `headgear` / `head_top` / `hat` | humanoid | 6 |
| weapons | `hand_l/r`, `hand_f/b` | humanoid | 5 |
| armor and shields | shoulders, torso, hips, off-hand | humanoid | 5 |
| wings | `wing_l/r` or `back` | flyer, insect | 4 |
| tails | `tail_base`, optional `tail_tip` | quadruped, serpent, insect | 4 |
| horns and crests | `head` or `headgear` | humanoid, quadruped, insect | 4 |
| creature details | `mouth`, `eye_l/r`, `back`, `antenna_l/r` | flyer, blob, insect | 5 |
| accessories | `back`, `hip`, `head`, `hand_l/r` | humanoid | 5 |
| markings | palette-compatible surface anchors | humanoid, quadruped, blob | 6 |

The first release is proposed to contain 45-60 distinct blocks across these
families. Quality remains the gate, and count is not a substitute for
coherent reuse. The provisional breakdown is:

| release portion | target |
|---|---:|
| humanoid front pilot | 12-15 |
| humanoid side reuse and compatibility | 8-12 |
| quadruped family | 8-10 |
| flyer family | 6-8 |
| blob family | 4-6 |
| insect/crawler family | 6-8 |
| **first-release total** | **45-60** |

The total is modular: a later release may stop below it if acceptance,
clipping, or visual coherence fails. It must not compensate with
near-duplicate parts or archetypes.

| phase | proposed additions |
|---|---|
| L1 humanoid pilot | 12-15 reusable parts, 3 proportion presets |
| L2 quadruped | 1 body plan + 4-6 parts |
| L2 flyer | 1 body plan + 4-6 parts |
| L2 blob | 1 body plan + 3-4 parts |
| L2 insect/crawler | 1 body plan + 6-8 parts |
| optional later | serpent, plant, vehicle/mech, only where a real game asks for them |

Do not create a near-duplicate archetype for each palette or proportion.
Palette variants and proportion presets belong in parameters or variants;
the library should primarily vary recipes, parts, and body-plan poses.

## 4. Style strategy

Few style packs are needed. The proposed library tier is:

1. `arcade_16` -- baseline chunky library style.
2. `platformer_24` -- 24-colour side-view/level style.
3. `shaded_15` -- detailed 96px humanoid style, only when SPRITE4 budget
   and 15-colour constraints justify it.
4. Palette variants -- retain `dusk`, `ember`, `mint`, and `ocean` only
   as palette selections within the arcade family.
5. `arcade_16_min3` -- testing fixture, not a user-facing style pack.

This reduces the 8 current entries to 3 visual families plus test/palette
variants. The final decision waits until a real block proves which ramp
and light-direction combination composes repeatedly.

Style consistency means the block must use the style's outline mode, ramp
names/family, minimum feature size, and declared upper-left or fixed light
direction. Blocks must not introduce unregistered raw RGB ramps.

## 5. Library metadata and tags

Recipe files already carry structured, executable metadata: all 24
recipes declare `category`, `applies_to`, `slot` and `requires_anchors`,
each required by `schema/recipe.schema.json` and enforced by validation
(`E_MISSING_ANCHOR` for anchors). What is absent is *catalog* metadata —
none of the fields below exists in any archetype or recipe file today
(the example's `applies_to`/`requires_anchors` rows are the two
executable fields that already exist on every recipe). The future catalog
entry or sidecar index should carry the following minimum agent-facing
fields:

```text
size_range: [min_px, max_px]
views: [front, side, top]
animations: [idle, walk]
family: humanoid/headgear
applies_to: [humanoid_front, humanoid_side]
requires_anchors: [head, headgear]
palette_family: arcade_16
view_priority: [front, side]
tags: [enemy, hero, wearable, ranged, armoured]
```

The minimum release metadata is:

- `family`
- `applies_to`
- `requires_anchors`
- `size_range`
- `views`
- `animations`
- `tags`

Optional metadata may include `palette_family`, `view_priority`, source
archetype, and review state. It must not control rendering. Free text,
prompts, and visual adjectives remain metadata only, never executable fields.

The proposed search surface is `list`/`describe --family`, `--tag`,
`--size`, and `--view`; L3 implementation remains conditional on owner
approval. L0 does not change CLI output.

## 6. Block acceptance gate

Every future block, including a body-plan block or a recipe/part, must pass:

1. C `validate` passes.
2. C `lint` passes with no `E_*` diagnostic and no warning that indicates
   clipping or a style-contract violation.
3. It renders in every declared supported size and scale.
4. It has idle and walk, or the block entry explicitly documents and labels
   why no animation is possible or required.
5. It has a golden in `tests/golden_lib/`, never in `tests/golden/`.
6. The style test confirms outline mode, ramp family, minimum feature size,
   and light direction match the selected style pack.
7. Required metadata/tags are present and `applies_to`/anchor compatibility
   is complete.
8. It passes a deterministic C/Python two-run test and an
   `detect_leaks=1` ArcForge sanitizer run.

Combination samples must use a fixed seed and record `N`, body plans, parts,
palettes, and seed in the test. Every sample must validate and render with
no clipping and no `E_*` diagnostic. Tests must not judge taste.

The new-library fast subset belongs in `make check`; the rest belongs in
`make check-slow`. Neither gate rule is weakened.

## 7. Cost report

### Current source cost

- 14 archetypes: 9,005 lines / 173,494 bytes.
- 24 recipes: 1,278 lines / 45,745 bytes.
- 8 style packs: 733 lines / 12,211 bytes.
- The three large staged archetypes are 1,674-1,845 lines each, or roughly
  30-33 KB in formatted JSON.

The cost is not uniform: fixed 96x96 characters are one-off documents,
while 24 recipes are only 1,090-4,540 bytes and attach to existing plans.
The mega-library design is valid only if new content follows the small
recipe/part route instead of copying a large hero archetype.

### Rig and iteration cost

- Current rig templates: 87 lines / 4,749 bytes total.
- Three staged rigs: 48-52 lines / 2,875-3,006 bytes each.
- Three staged rigs expand to 1,674-1,845 lines / 29,999-32,644 bytes.
- Rig build plus reference validation/render: 1.08-1.12 seconds each.
- A build produces 28 frames in the measured staged characters.
- No round-history data is checked into the current work. L0 cannot report
  rounds per block. Future blocks must record build/render round counts.

A recipe only should cost substantially less than a new rig/archetype.
Future reports will include `rounds`, wall time, first-try pass, and
failure reason per block.

## 8. Load-time baseline

The C `arcforge list` baseline, 20 in-process process runs:

- median: 0.011930 seconds
- mean: 0.013158 seconds
- minimum: 0.011075 seconds
- maximum: 0.019842 seconds

No index or lazy loading is proposed at this size. At each later phase,
repeat the 20-run measurement. If the median exceeds `2 * 0.011930 =
0.023860 seconds`, report a proposal for an index or lazy loading; do not
implement it without owner approval.

## 9. L1 pilot status

The first humanoid pilot is `humanoid_front_pilot`: a 56x56 front-view body
plan with chibi, heroic, and stocky proportion presets and idle/walk/attack
motion. Fifteen existing humanoid recipe files attach to it; no new recipe
file was required.

Pilot evidence:

- C and Python pilot tests: PASS.
- C lint and native size sweep: PASS, with 15 pilot recipes and
  216 native sweep cells.
- Fixed seed: `4107`.
- 36 sampled combinations: PASS with no recorded E_* or clipping failures.
- Three proportion presets: chibi 24 px, heroic 36 px, stocky 48 px.
- Three new library goldens: `tests/golden_lib/library.humanoid.*.json`.
- Contact sheets (every sheet at 4x **and** 1x; regenerate with
  `python3 tests/test_l1_pilot.py`, how-to in `docs/LIBRARY_REVIEW.md`):
  `out/sweep/humanoid_front_pilot.contact_sheet.png`,
  `out/library/l1_parts_3x15{,_1x}.png`,
  `out/library/l1_prop_{chibi,heroic,stocky}{,_1x}.png`,
  `out/library/l1_combinations_seed4107{,_1x}.png`.
- Reuse rate: 15 reused recipe files / 15 pilot-relevant files / 0 new recipe
  files.
- Per-block wall time is printed by `tests/test_l1_pilot.py` as `timing`
  lines (REVIEW-1 item 3). Rounds and first-try pass rate remain **not
  machine-observable** — the compiler has no hook for them — and stay
  recorded as such in `docs/library_review.json`.
- Owner/designer accept/reject data remains pending in
  `docs/library_review.json` (now enumerating all 36 combinations with
  their seed-4107 parts); `docs/LIBRARY_REVIEW.md` documents how to
  review. Automated code does not judge taste.

The pilot does not change compiler, renderer, validator, or CLI behavior.

## 10. L0 findings

### Known issues

1. `energy_sword` registry example 1 clips 34 pixels under the C lint sweep.
   This is an existing library quality issue and is not fixed in L0.
2. Humanoid plans use inconsistent anchors. The side plan has `hand_f/b`,
   `foot_f/b`, and `hat`; the front plans use `hand_l/r`, `foot_l/r`,
   `head_center`, `head_top`, and `neck`. Future compatibility must be
   explicit.
3. Fixed 96px archetypes (`ranger`, `warrior`, `wizard`, `mage_front`,
   `knight_front`) are materially larger than the 24-recipe library and
   contain repeated humanoid anatomy. They are migration candidates, not
   near-duplicate templates to copy.
4. Recipe metadata is structured (`category`, `applies_to`, `slot` on
   all 24); archetype metadata is mostly prose/`description`. Neither is
   searchable catalog metadata (no `family`, `tags`, `size_range`, and
   no `--family`/`--tag` filters — those stay proposed).
5. Staging and registry are duplicate for ranger, warrior, and wizard.
   No delete or merge is proposed in L0.
6. Root `make check` was red at L0 time: the pre-existing C MCP test
   failure reported a byte mismatch for payload id 102. It is green again
   as of REVIEW-1 (353870e, 2026-12-04: rc=0, 0 warnings). No compiler,
   CLI, MCP, or test file was changed by L0.

### Open items

- No OPEN language change has been identified. L0 makes no language proposal.
- A future metadata/tag mechanism is unimplemented and may require owner
  approval if it changes schema or CLI behavior.
- Rig round history is unavailable, so per-block round metrics are OPEN
  until future work records them.
- Taste acceptance remains owner/designer evidence-driven; no visual
  judgment is recorded in L0.

## 11. REVIEW-1 proposals (prepare-only — not implemented)

Both items below are measurements and design notes for an owner call
(REVIEW-1 item 3). Nothing here changes the compiler, the registry or
the CLI.

### 11.1 Geometry-once: one geometry per recipe, not per body plan

Today 15 of 24 recipe files carry per-plan geometry (`geometry` keyed by
archetype name): 42 (recipe × plan) blocks, 159 primitives, 679 geometry
LOC — 16.2 LOC per pair. The 9 single-shared-array recipes average
23.4 LOC/file and serve every member of `applies_to` from one array, so
the language already supports geometry-once within one vocabulary.

Two blockers keep the 15 on the per-plan form; both are language-level,
owner calls:

1. **Anchor vocabulary divergence** (known issue 2): the side plan says
   `hand_f/b`, `foot_f/b`, `hat`; the front plans say `hand_l/r`,
   `foot_l/r`, `head_center`, `head_top`, `neck`; the pilot says
   `headgear`. `helmet_closed`'s pilot block and hero block share
   neither anchor nor coordinates — they are two drawings, not one
   drawing with parameters.
2. **Metric contract**: pilot blocks are expressions over
   `$pilot_head_w`/`$head_h`; hero/scalable blocks are hand-pixelated
   constants tuned to each plan's fixed metrics. A single geometry needs
   every plan to declare the same metric names (or `percent`), which
   only the scalable path does today.

Cost of not doing it, at first-release scale (45–60 blocks, the L1+L2
plan set ≈ 10): ≈ 400 (recipe × plan) pairs × 11–16 LOC ≈
**4,400–6,500 LOC** of geometry under the per-plan form, against
≈ 40 × 23 ≈ **940 LOC** under geometry-once (today's list-form
average). Maintenance, not runtime, is the argument. Proposal: fix the
anchor vocabulary and declare the metric contract first (both are OPEN
language work); convert recipes only after.

### 11.2 Registry index / lazy load — deferred by measurement

`arcforge list` over the full registry with the shipped binary:
**median 11.10 ms** (n=20, 5 warm-ups, 2026-12-05; 14 archetypes /
24 recipes / 8 styles — 10.62 ms at REVIEW-1 start, before the
Cloudfall set added an archetype). CARD-L1 recorded a 16.73 ms L1 median
against a 23.86 ms threshold; load scales linearly in file count, so
first-release scale (~100–150 registry files) projects to ~25–40 ms.

Proposal: **do nothing until a measurement crosses the threshold.** A
prebuilt index or lazy per-kind load would add a build step, an
invalidation rule and a second source of truth to save 11 ms. Re-measure
when the registry reaches the 45–60-block first release; implement only
if the median approaches the threshold then.
