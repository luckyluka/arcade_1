# M5.3 acceptance: the packaged loop, driven by hand

Date: 2026-12-02. Card: arcforge M5.3 (vision review loop). Performer:
one real agent, following **only** `arcforge/docs/LOOP.md` (the
packaged loop) plus the CLI and the MCP server. Task: author
`enemy.ember_slime` — a new slime enemy with a crown and back spikes in
the ember palette — from an empty file to validated, tested, rendered
and **visually reviewed**. The asset is scratch work in
`/tmp/opencode/m53/` and is deliberately not committed (no golden, no
example, no recipe).

## The run

**0. Discover.** `arcforge describe archetype slime_walker` (CLI) and
`describe recipe slime_crown` / `slime_spikes` / `describe style
arcade_16_ember` (MCP `tools/call`, byte-identical output). Facts
pinned before writing: canvas `[20,16]` is the archetype's *only*
supported size; `body_ramp ∈ {blue,red,gold}`, `eye_ramp ∈
{red,blue,gold}`; the crown needs anchor `top`, the spikes anchor
`back` and `count ∈ 1..4`.

**1. Write.** First draft written from those facts only (rule 1: no
field, parameter or value that `describe` did not show).

**2. Validate.** `arcforge validate` → **PASS on the first draft**, no
diagnostics, no `patch` round needed. Discovery-first did its job.

**3. Test.** PASS — but read the `observed` values (the loop says so):
`frame_count: observed 0`. The archetype advertises "idle and walk
motion" and ships both templates; the asset bound none, and
`frame_count {max: 8}` happily passes at 0.

**4. Render and look.** `arcforge render --out out --scale 20` →
`out/enemy.ember_slime/preview.png`, one frame. Looked: a crowned red
blob; the back spikes not visibly distinct; no animation (as the test
already said). Two verifications instead of guessing:

* *A/B render*: same asset minus `slime_spikes`, pixel-diffed the two
  previews — 40 differing rows, tiles x2–12 / y6–7: **the spikes do
  draw**; they fill `$body_ramp.light`, the same colour as the
  archetype's mirrored highlight rects, so they merge into them at a
  glance.
* *Registry source*: `$eye_ramp` appears **zero times** in
  `slime_walker.archetype.json` (and in no recipe) — the archetype
  declares a parameter nothing consumes, so eyes cannot render at all.
  Rule 1: not invented; recorded below for a human.

**5. Adjust (named).** "The asset binds no animation while the
archetype ships `idle`/`walk`" → bind both templates. Ladder rerun:
validate PASS, `test` PASS with `frame_count: 6`, render → **7 frames**
(`base` + 2 idle + 4 walk, `spritesheet.png` appears).

**6. Second look — the four checks, on the frame sheet.**

| check | verdict |
|---|---|
| silhouette | every frame reads as the crowned blob; the walk sway shifts the body and the crown rides it (recipes follow their anchor's part) |
| palette | ember red body, gold crown, 6 of 16 colours; consistent across frames |
| anchors | crown on `top`, spikes in the `back` band, inside the canvas |
| frame count | 2 idle + 4 walk = intent (the archetype's own motion) |

Stop condition met: validate PASS + test PASS + four checks pass.

**Golden decision.** `arcforge golden enemy.ember_slime.json` →
`E_GOLDEN_MISMATCH … expected: "missing"` per frame, rc 1 — the tool
saying the golden does not exist. Decision: scratch work gets **no**
golden, `--update` is not run; a golden would be created only with the
asset's first intentional commit, after a rendered-and-looked review
(rule 3).

**MCP legs.** `initialize` + `tools/call` for `describe`, `validate`,
`test` — payloads byte-identical to the CLI's stdout, `isError`
mirroring rc (M5.2 contract held under a real workflow, not just the
pinned vectors).

## What worked

* **Discover-first**: `describe` pinned canvas, parameter ranges and
  anchor requirements, so the first draft validated clean — the loop's
  rule-1 step prevented every schema/param error class in one pass.
* **Reading `observed` on a green test** caught the real defect
  (`frame_count 0`) that the assertion itself could not fail on.
* **Verifying before adjusting** (A/B render diff, registry grep)
  turned "I think the spikes are missing" into a measured fact and
  kept two non-fixes (eyes, spike contrast) out of the asset.
* The MCP legs were indistinguishable from the CLI — the loop needs no
  transport-specific wording.

## What the loop missed → folded into `LOOP.md` (same commit)

1. Step 3 did not say to read `observed` **on PASS** — a too-weak
   assertion (`frame_count {max}`) passes at 0. Added: "PASS is
   necessary, not sufficient."
2. No technique for "did this feature actually draw?" — the A/B render
   diff was improvised. Added to step 4: render a variant without it
   and compare; never guess from memory.
3. The golden section said the tool "tells you what is missing" but
   did not name the shape. Added: `E_GOLDEN_MISMATCH` with
   `expected: "missing"`.

## Findings for a human (registry-level, untouched here)

* **`slime_walker.eye_ramp` is dead** — declared with an allow-list,
  referenced by no shape and no recipe. Either a recipe should consume
  it or the parameter should go; an agent cannot decide (rule 1).
* **`slime_spikes` fills `$body_ramp.light`**, the same fill as the
  archetype's highlight rects, so at 20×16 the teeth merge into the
  highlights and the silhouette does not read "spiky". Changing that is
  recipe design (rule 5, human review), not an asset edit.
* `walk/0`, `walk/2` and `base` share a frame hash — the walk
  template's neutral offsets, correct as designed; noted so a future
  reviewer does not read it as a duplicate-frame bug.

## Verdict

The packaged loop took a blank file to a reviewed asset with every
machine step green and every judgement step recorded; its three misses
are fixed in the same commit. No golden, no registry, no schema and no
example changed — `git diff --stat -- tests/golden tests/roms` stays
empty. Not in `make check` by design: the judgement is the deliverable.
