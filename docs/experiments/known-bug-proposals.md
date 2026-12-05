# REVIEW-1 item 4: known-bug proposals (slime_spikes, energy_sword) + KNOWN/OPEN verification

**Card:** REVIEW-1 item 4 — proposals only, 2026-12-05.
**Nothing in the registry was edited for this note.** No recipe, golden,
test pin or archetype file changed; every "after" render below was
produced in a scratch copy of the registry under `/tmp` (the repository
was never written to). Pixel changes need owner approval before they
land (card rule), so this document is the approval request.

## 1. The KNOWN table: all 25 ids still true, 5 spot-verified this card

`arcforge/tests/known_divergences.json` holds 25 ids; `tests/known_table.py`
pins the size (`PINNED_SIZE = 25`) and allows a test to count a case as
KNOWN only while its id is in the table. Every differential that consults
the table ran green in this card's gate (arcforge `make check` rc=0,
127 PASS / 0 FAIL, 2026-12-05), so all 25 are live and consistent.
**Action for all 25: none** — recorded-not-hidden is the design (M4.1c).

Five ids were re-probed directly, C vs oracle, this card:

| id | area | observed C | observed oracle | still true? |
|---|---|---|---|---|
| 1 `dup-keys` | parser | `validate` on `{"a":1,"a":2}`: rc=1, `json error` (rejects at parse) | parses (keeps last `a`), reaches schema stage (fails there for unrelated reasons) | **yes** |
| 22 `help-argparse` | cli | `-h`, `--help`, `--h`: rc=2, **0-byte stdout**, 13-line usage on stderr | all three rc=0, usage+help on stdout, empty stderr | **yes** |
| 23 `scale-exotic-digits` | cli | `--scale ２` (fullwidth 2): rc=2, usage on stderr; ASCII `--scale 2`: rc=0 (sanity) | fullwidth accepted, render PASS rc=0 | **yes** |
| 24 `png-bytes` | png | stored-DEFLATE writer: hero.knight render tree 29,019,943 B | `zlib.compress(raw,9)`: same tree 106,066 B (273x) | **yes** — decoded scanlines verified byte-identical; bytes are not compared (rule 8) |
| 25 `locale-encoding` | harness | C never calls `setlocale` (`json.c`/`png.c`/`schema.c` comment-documented) | oracle `read_text()` without encoding → locale encoding; host locale `en_US.UTF-8` | **yes** — the assumption holds on this host |

The other 20 ids were not re-probed one by one; each is exercised by its
own differential every gate, and all gates are green.

## 2. OPEN items

| OPEN item | where recorded | status after this card |
|---|---|---|
| `slime_spikes` geometry — teeth render but never leave the silhouette | commit `353870e` + `slime-spikes-back-anchor.md` | **proposal A** (§3) |
| `energy_sword` example 1 clips 34 px (`W_CLIPPED`) | `arcforge/docs/LIBRARY.md` known issues, `lint` | **proposal B** (§4) |
| metadata/tag mechanism (searchable catalog, `--family`/`--tag`) | LIBRARY §10 open items | unchanged — schema/CLI behavior, owner approval |
| rig round history (per-block round metrics) | LIBRARY §10 open items | unchanged — no hook exists in the compiler |
| taste acceptance | LIBRARY §10, `library_review.json` | unchanged — owner evidence only (item 3 package) |
| geometry-once; registry index/lazy load | new LIBRARY §11 (item 3) | measured; index deferred by measurement, geometry-once blocked on anchor vocabulary + metric contract |

No OPEN language change has been identified — L0, L1 and this review all
agree on that.

## 3. Proposal A — `slime_spikes`: shift the teeth up 4 px

The recipe's four teeth are drawn at the `back` anchor inside
`slime_walker`'s body, filled with the body's own highlight colour, so
9 of 10 tooth pixels overwrite same-colour body pixels and 1 pokes
outside the silhouette (`slime-spikes-back-anchor.md`, commit `353870e`).

Three candidates were rendered from the M5.2b recreation asset
(`slime_walker` + `slime_spikes` count 3, gold ramp) in a scratch copy:

![before / fill / shift](img/slime_compare.png)

(left → right: **before**; **fill** = `fill: "outline"`; **shift** =
every polygon's points lifted 4 px)

| candidate | changed px vs before | lint diagnostics | verdict |
|---|---:|---|---|
| before (as shipped) | — | 1 `W_CLIPPED` + 15 `W_OCCLUDED`, byte-identical to the repo's `lint` output | teeth invisible |
| fill → `outline` | 11 | identical sequence | **rejected** — the dark teeth read as *eyes* on the body, not as spikes on the back |
| **shift up 4 px (recommended)** | 32 | **identical sequence** (no new diagnostic, no new clipped pixel) | teeth break the silhouette top edge and read as spikes |

**Recommendation: shift the four polygons up 4 px** (`points[i][1] -= 4`
for all four teeth). Evidence above: zero new lint diagnostics, no
example/test/golden references `slime_spikes` (grep confirmed — so no
golden moves), and the rendered pixels change, which is exactly why the
owner must approve it (rules 5/6). `slime_crown` is a distinct recipe on
the `top` anchor and is unaffected.

Regeneration: copy `build/arcforge` + `registry/` + `schema/` to a
scratch dir, apply the one-line point shift to the copy, `render` the
recreation asset — no repo file is involved at any step.

## 4. Proposal B — `energy_sword`: fix example 1's parameters

`recipe:energy_sword:example#1/` clips **34 px** — the registry's only
`W_CLIPPED` (and the only recipe-level warning of any kind; the other 15
warnings are L1 pilot-sweep `W_OCCLUDED` cells). It also violates the
project's own authoring rule: `docs/RECIPES.md` checklist item 2 says
*"Choose parameter ranges so every combination stays inside the canvas."*

Example 1 is `{length: 20, thickness: 5, color: blue, glow: none,
angle: 30}` — the "big blue blade" showcase. Candidate replacements were
measured against `lint` in a scratch registry:

| example#1 params | clipped px |
|---|---:|
| **as shipped** `{length:20, angle:30}` | **34** |
| `{length:16, angle:30}` | 15 |
| `{length:14, angle:30}` | 8 |
| `{length:12, angle:30}` | 3 |
| `{length:10, angle:30}` | 1 |
| `{length:20, angle:0}` | 10 |
| **`{length:16, angle:0}`** | **0 — clean** |
| **`{length:20, angle:-30}`** | **0 — clean** |
| `{length:20, angle:-45}` / `-60` | 0 — clean |

**Recommendation: change example 1 to `{length: 20, angle: -30}`** — it
keeps both declared extremes showcased (max length + a large angle) and
clips nothing; `{length:16, angle:0}` is the conservative alternative.

Findings behind the choice:

- **The clipping is angle-asymmetric.** Positive angles clip at *every*
  length tested (even `length:10` loses 1 px), while negative angles are
  clean at the extreme (`length:20, angle:-60`). The blade at `hand_r`
  swings out of the canvas clockwise but not counter-clockwise — worth a
  geometry look eventually, but that is the *geometry/range* fix in the
  next bullet.
- **Parameter fix = zero golden impact.** Six golden-tested assets
  reference `energy_sword` — `hero.iron_knight` (len 14, ang 0),
  `hero.seraph` (len 10, ang 0), `hero.scalable_auto`/`_big`/`_small`
  (percent `reach`/`blade_w` path), `x1_showcase` — and **none** uses
  example 1's params; no golden file contains `example#1`. Recipe
  examples are not golden inputs, so lint/render parity (C == oracle on
  both) is unaffected.
- **Geometry/range fix = 6 goldens move.** Shrinking the blade or
  tightening `length.max`/`angle` so *every* in-range combination fits
  would change rendered pixels for all six assets above. That needs
  golden discipline (rule 3) and is an owner call, not this card's.
- **Interaction (must ship with the fix):** removing the clip removes
  the registry's only `W_CLIPPED`, which trips the coverage pin at
  `arcforge/tests/test_m43_parity.py:744`
  (`check("lint report diagnostics", "W_CLIPPED" in codes, ...)`) — the
  pin exists to prove the clipping diagnostic is reachable, so whoever
  fixes the recipe must repin it deliberately (pick a new reachable
  `W_CLIPPED` source, or invert the assertion with a comment). The
  `arcforge/docs/LIBRARY.md` §1 warning sentence was corrected in the
  same commit as this note.

## 5. What was NOT done

- No registry file, golden, ROM or test pin changed for this item.
- No fix applied — both proposals await owner approval (pixel changes
  need approval first; the `W_CLIPPED` coverage pin needs a deliberate
  repin decision).
- The KNOWN table was not edited (25 ids, `PINNED_SIZE` untouched).
- Scratch renders lived under `/tmp/opencode/`; the four PNGs above are
  the only new binaries added to the repository.
- Doc-truth follow-up shipped in the same commit (item 2's mandate):
  `arcforge/docs/LIBRARY.md` §1 claimed "12 archetypes / 1,417 recipe
  lines / one registry warning" — all three were stale (CARD-L1 and
  `ed82031` added two archetypes; `6c54661` reformatted 15 recipe files
  −139 lines; L1 added 15 sweep `W_OCCLUDED` warnings). Counts and the
  warning sentence re-measured against `lint`, two missing archetype
  rows added, and one family-table count corrected (5 → 4).
