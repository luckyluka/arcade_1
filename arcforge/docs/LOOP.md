# The asset loop (M5.3)

The packaged version of the informal "Recommended agent loop"
(`docs/AI_INTERFACE.md`). One agent, one asset, from an idea to a
regression-safe result — without rediscovering rule 3.

**Principles.**

* `validate` and `test` guarantee **structure**; they cannot judge
  looks. Visual quality is reviewed, not asserted (`docs/TESTING.md`:
  "does it look good? → `preview.png`; not automatable").
* Every machine step is deterministic; only step 4 is judgement.
* Never edit blind: every change comes from a diagnostic's `fix` or
  from a looked-at render, and you can name why it is right.

## The loop

0. **Discover.** `arcforge list recipes`,
   `arcforge describe archetype|recipe|style NAME` — pick an
   archetype, the recipes that apply to it (parameters, ranges,
   anchors, slots) and a style pack. Only what `describe` shows may
   appear in the asset (rule 1: never invent semantics).
1. **Write** the asset (document shape: `docs/LANGUAGE.md`). If an
   idea has no recipe: a `custom` px_fragment (see
   `examples/hero.iron_knight.json`), or propose a new recipe — rule 5
   in `docs/RECIPES.md`, a human reviews it.
2. **Validate → fix.** `arcforge validate ASSET` until PASS. Every
   FAIL is a structured report: apply its `fix` verbatim with
   `arcforge patch ASSET FIXFILE`, re-validate, repeat. Never hand-edit
   what a fix already says.
3. **Test.** `arcforge test ASSET` = validate + render + the asset's
   own `tests` assertions. A FAIL names the assertion
   (`docs/TESTING.md`: `dimensions`, `palette_size`,
   `feature_present`, `silhouette_area`, `bbox_margin`,
   `anchor_inside_canvas`, `root_stable`, `frame_count`): change the
   asset, or the assertion only when the *intent* changed — never to go
   green (the same discipline as goldens, below). **Read the
   `observed` values even on PASS**: an assertion can be too weak to
   fail (`frame_count {max}` passes at 0 — nothing binds the
   animation). PASS is necessary, not sufficient.
4. **Render and LOOK.** `arcforge render ASSET --out D`, then open
   `D/<asset_id>/preview.png` — every frame on one sheet
   (`base.png`, `<name>_<i>.png`, `spritesheet.png` and `atlas.json`
   sit beside it). This is the only judgement step. Check, in order:
   * **silhouette** — does each frame read as the intended shape at a
     glance? (backed by `silhouette_area`, `bbox_margin`);
   * **palette** — the right style-pack feel, no muddy ramps, inside
     the budget (`palette_size`);
   * **anchors** — every feature sits where `describe` said it would
     (sword in hand, crown on head) and inside the canvas
     (`anchor_inside_canvas`);
   * **frame count** — the animation length matches the intent
     (`frame_count`, `atlas.json`).

   Structure is already guaranteed; you are looking for **intent**.
   **When to look: after `render`, before `golden --update`** — never
   the other way round. Unsure whether a feature actually drew? Render
   a variant without it and compare the two previews — never guess
   from memory.
5. **Adjust → back to 2.** The failure ladder:
   `validate → apply fix → test → render → look → adjust`. Every
   adjust is a deliberate, nameable change ("the crown is invisible at
   16 px → raise its contrast"), not a random nudge.
6. **Stop** when validate PASS, test PASS, and all four visual checks
   pass.

## Golden discipline (rule 3)

When an *intentional* visual change lands on an asset that has a
golden (`tests/golden/<id>.json`):

1. `arcforge render ASSET --out D` and **look** — a golden diff is a
   visual change; treat it like a screenshot review
   (`docs/TESTING.md`).
2. Name the change and why it is right.
3. `arcforge golden ASSET --update`, then run the whole regression
   (`make check`), not just this asset.

Never `golden --update` to silence a failure you do not understand —
find out what moved first. An asset with no golden file (new, or
scratch work) has none to update: `arcforge golden ASSET` reports
`E_GOLDEN_MISMATCH` with `expected: "missing"` — that is the tool
telling you the golden does not exist, not a failure to silence.
Goldens are committed with their asset.

## Over MCP

Every step is a tool: the same loop driven by `tools/call` — `list`,
`describe`, `validate`, `patch`, `test`, `render`, `golden` — with
payloads byte-identical to the CLI's stdout (M5.2). Only step 4 needs
the agent's eyes on the PNG the render produced.

## Out of scope here

* New recipes: the rule-5 checklist in `docs/RECIPES.md` (a human
  reviews them); the loop only *uses* recipes.
* Gate G1: a blind human review. This loop prepares for it; it does
  not replace it.
