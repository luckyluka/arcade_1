# ArcForge skill

One self-contained reference for an agent working on ArcForge assets
(M5.4; owner call 3: agent-agnostic markdown, this file). Everything
you need for the common paths is here; depth lives in
`docs/LANGUAGE.md` (document shape), `docs/LOOP.md` (the full loop)
and `docs/AI_INTERFACE.md` (the diagnostic contract).

## The tool surface

`arcforge` ships as the C binary (`build/arcforge`); the Python
`tools/arcforge_ref.py` is its byte-identical oracle. Both print the
same stdout for the same arguments.

| command | what | key arguments |
|---|---|---|
| `arcforge list` | discover recipes / archetypes / styles | `[archetypes\|recipes\|styles]` |
| `arcforge describe` | one entry's parameters, ranges, anchors, slots | `recipe\|archetype\|style NAME` |
| `arcforge validate` | schema + registry check, no rendering; PASS/FAIL report | `ASSET.json` |
| `arcforge test` | validate + render + the asset's `tests` assertions | `ASSET.json` |
| `arcforge render` | frames, spritesheet, atlas, preview PNG | `ASSET.json --out D [--scale N]` |
| `arcforge golden` | compare frame hashes with `tests/golden` | `ASSET.json [--update]` |
| `arcforge patch` | apply an RFC 6902 JSON Patch (a diagnostic's `fix`) | `ASSET.json FIXFILE` |
| `arcforge lint` | whole-registry lint (clipping, examples, sweeps) | — |
| `arcforge sweep` | sweep an archetype's parameter space | `ARCHETYPE.json` |
| `arcforge gen` | sample valid assets from the registry (+ `sheet.png`) | `[--n N] [--seed S] [--archetype NAME] [--out DIR]` |
| `arcforge mcp` | the nine tool rows above over JSON-RPC 2.0 stdio (C binary only; `gen` is CLI-only) | — |

**Exit codes:** `0` PASS · `1` FAIL report or a traceback (traceback =
empty stdout, note on stderr) · `2` usage error (usage on stderr, empty
stdout). **stdout is the report** (JSON, indent 2, one trailing
newline); stderr carries notes only. Warnings never fail a run.

## The loop

From idea to a regression-safe asset (full version: `docs/LOOP.md`):

0. **Discover** — `arcforge list recipes`, `arcforge describe
   archetype|recipe|style NAME`. Only what `describe` shows may appear
   in the asset: never invent a field, parameter or value.
1. **Write** the asset (`docs/LANGUAGE.md` for the document shape).
2. **Validate → fix** — `arcforge validate ASSET` until PASS; every
   FAIL is a report: apply its `fix` (see below), re-validate.
3. **Test** — `arcforge test ASSET`. Read the `observed` values even
   on PASS: an assertion can be too weak to fail (`frame_count {max}`
   passes at 0). PASS is necessary, not sufficient.
4. **Render and LOOK** — `arcforge render ASSET --out D`, open
   `D/<asset_id>/preview.png`, and check in order: **silhouette** →
   **palette** → **anchors** → **frame count**. Structure is
   guaranteed; you are checking intent. Unsure whether a feature
   drew? Render a variant without it and compare.
5. **Adjust → back to 2** — the failure ladder: `validate → apply fix
   → test → render → look → adjust`. Every adjust is nameable ("the
   crown is invisible at 16 px → raise its contrast").
6. **Stop** when validate PASS + test PASS + all four visual checks
   pass.

**When to look: after `render`, before `golden --update`** — never the
other way round.

## Golden rules (rule 3)

A golden (`tests/golden/<id>.json`) is the per-frame regression hash;
it moves only when you mean it to:

1. `arcforge render ASSET --out D` and **look** — a golden diff is a
   visual change; treat it like a screenshot review.
2. Name the change and why it is right.
3. `arcforge golden ASSET --update`, then run the whole regression
   (`make check`), not just this asset.

Never `golden --update` to silence a failure you do not understand —
find out what moved first. `arcforge golden ASSET` with no golden file
reports `E_GOLDEN_MISMATCH` with `expected: "missing"`: that is the
tool saying the golden does not exist, not a failure to silence.
Scratch/new assets get no golden until they are committed with one.

## Applying a fix

Every diagnostic carries a JSON Pointer `path`, `observed`/`expected`,
`suggestions` where a close match exists, and a JSON Patch `fix` when
the fix is unambiguous:

```json
{ "code": "E_UNKNOWN_RECIPE", "path": "/features/2/recipe",
  "message": "NO RECIPE EXISTS named 'energy_swrd'",
  "suggestions": ["energy_sword"],
  "fix": [ { "op": "replace", "path": "/features/2/recipe", "value": "energy_sword" } ] }
```

Write the `fix` array to a file and apply it (v1 never edits in place —
`patch` writes the patched document to stdout):

```sh
arcforge validate ASSET                 # read the report's "fix"
arcforge patch ASSET FIXFILE > t.json && mv t.json ASSET
arcforge validate ASSET                 # re-run; repeat until PASS
```

## Common failures and their fixes

| code | meaning | fix |
|---|---|---|
| `E_SCHEMA` / `E_UNKNOWN_FIELD` | structure wrong / field not executable | apply the `fix` (remove/replace); otherwise check the field's real name in `docs/LANGUAGE.md` — never invent one |
| `E_UNKNOWN_RECIPE` | recipe missing or not for this archetype | `arcforge list recipes` + `arcforge describe recipe NAME`; apply the replace-`fix` (suggestions are the closest matches) |
| `E_PARAM_TYPE` / `E_PARAM_RANGE` / `E_PARAM_ENUM` | parameter value wrong | `arcforge describe recipe NAME` for type/range/allow; set a value inside the range (the report carries `observed`/`expected`) |
| `E_RECIPE_NOT_APPLICABLE` / `E_MISSING_ANCHOR` | recipe cannot sit here (wrong archetype, missing anchor) | check `applies_to` and `requires_anchors` in the describe output; pick a recipe that fits |
| `E_SLOT_CONFLICT` | two recipes claim one slot | keep one — the describe output names each recipe's slot |
| `E_CLIPPED` (error) / `W_CLIPPED` (warning) | geometry outside the canvas | shrink the offending parameter toward its range; `W_CLIPPED` never fails a run but `arcforge lint` flags it (rule 5) |
| `E_TEST_FAILED` | an asset assertion failed | read the failed assert's `observed`/`expected`; change the asset, or the assertion only when the *intent* changed — never to go green |
| `E_GOLDEN_MISMATCH` | frame hash differs from the golden (or `expected: "missing"`) | render and **look**; intentional → the golden rules above; unintentional → find what moved first |
| `E_PX_NOT_FOUND` | a `custom` px_fragment file is missing | fix `custom[].file` (paths are relative to the asset document) |
| `E_INT_RANGE` | an integer literal outside `-2147483648..2147483647` | clamp the literal |
| `E_DUPLICATE_ID` | two documents in one asset share an id | rename one |
| `E_PATCH_PARSE` / `E_PATCH_OP` / `E_PATCH_TARGET` / `E_PATCH_TEST` | `patch` itself failed | fix the **patch document**, not the asset (its `path` points into the patch: `/0/op`, `/0/path`, `/0/from`) |

Codes are stable; the full vocabulary is in `docs/AI_INTERFACE.md`.

## MCP

`arcforge mcp` (C binary) speaks newline-delimited JSON-RPC 2.0 over
stdio: `initialize` (pinned protocol `2025-06-18`), `tools/list`,
`tools/call`. A `tools/call` payload is the CLI's stdout **verbatim**
with `isError` = exit code — the transport frames, it never reformats,
so everything above applies unchanged over MCP.

## Never

* invent a field, parameter, recipe or value (rule 1) — `describe` is
  the vocabulary;
* `golden --update` without a rendered-and-looked, named change
  (rule 3);
* weaken an assertion or golden to go green;
* add a dependency, network call or wall-clock input — every tool is
  deterministic (rule 4).
