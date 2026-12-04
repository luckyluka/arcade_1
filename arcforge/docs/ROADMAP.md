# Roadmap

Vertical slice first, breadth later. No wave starts before the previous gate is met.

## M0 Spec + executable spike  (DONE)
Strict schema, language spec, registry (1 archetype, 5 recipes, 1 style pack), `.px` format, reference compiler, diagnostics with fixes, golden + negative tests, rendered example.

## M1 Make one hero look good (25–40 h)
- Inner-outline option (per-part edge lines) so arms/torso/cape separate.
- Arm/shoulder silhouette rework; cape that reads as a cape; claw readability.
- 8–10 recipes total (add: helmet_open, shield, armor_scratched, heavy_armor_chest, antenna/visor variants).
- **Gate G1** (6 variants by JSON only, blind review).

## M2 Breadth (60–100 h)
- Second archetype (side-view humanoid or creature/enemy), recipe families `creature/*`, `effects/*`.
- Second style pack (different palette/outline rules).
- `import_px`: PNG → quantize to style pack → `.px`.
- Recipe compatibility matrix + z-order tests. **Gate G2.**

## M3 Animation depth (30–50 h)
Per-recipe animation hooks (lagging cape), frame variants (swap-in parts), hurt/death templates, easing-free but authored timing, hit-frame metadata consumed by hitboxes.

## X0 Variable-size core (20–30 h) — from `spec-next/07_MILESTONES.md`, before M4
Metrics, expression anchors, `odd/even/half`, `percent`, size classes + proportions, auto canvas, `min_cell`, size sweep lint. **Exit:** the prototype becomes the real compiler path; the sweep passes on `humanoid_front_scalable`.

## X1 Language extensions (25–40 h) — from `spec-next/07_MILESTONES.md`, before M4
`mirror`, `line`, `repeat` (+ `%`), `px` shape, `locals`, `variants`/`extends`/`palette_swap`, `px 2`, parameter tracks, swap frames, new assertions. **Exit:** every example in `spec-next/examples` compiles; negative fixtures per new `E_*` code.

## X2 Hero archetypes — from `spec-next/07_MILESTONES.md`, before Gate G1x
`humanoid_side` (side view, `height` 12–64, four classes, `min_cell` contract, the five bindable animation templates), the `platformer_24` style pack, six hero recipes (`cap_round`, `overalls`, `gloves`, `boots_round`, `moustache_block`, `belt_buckle`) and the one-file hero `examples/hero.knight.json` whose `small`/`big`/`fire` ids derive through `variants` (fire costs only a `palette_swap`). **Exit:** the sweep passes on `humanoid_side` at every size and parameter extreme; hero assertions and the three new goldens are green. **Status:** exit criteria green. Gate G1x's blind rubric was scored: big passes, small fails — see below.

## Gate G1x — the v2.1 freeze gate (before M4)
Hero small + big compile from one file with `variants`, the sweep passes across its declared range, blind rubric ≥ 3.5, and `fire` costs only a `palette_swap`. **If it fails:** stop and fall back to hand-drawn `.px` for the hero; keep ArcForge for tiles, atlas, palette, level preview and quality tooling. Only after G1x passes is v2.1 frozen and M4.1 allowed to start.

**Status (2026-11-15): FAILED on the rubric.** Mechanical criteria all green; the blind rubric passed big (height 32) and failed small (height 16) — `art/reviews/001-g1x.md` records the verdict and the sheets. The fallback is in force: the hero goes to hand-drawn `.px`, ArcForge keeps tiles/atlas/palette/level preview/quality tooling, v2.1 stays unfrozen and M4.1 stays blocked.

**Fallback delivered (2026-11-16):** `examples/hero.drawn.json` — five hand-drawn `.px` pieces per scale over the `humanoid_side` skeleton, three ids from one file (`small` base, `big` via `variants` override, `fire` via `from` + `palette_swap`), 51 frames, `make check`/`make spec-check` ALL GREEN, three new goldens. Swap-pose stride frames expose one pixel of mannequin leg per side; aligning `armor_ramp` with the fragment art makes the slivers read as leg shading. The finding and the leak-check harness are in `../../docs/experiments/hero-drawn-fallback.md`. Gate status itself is unchanged: G1x FAILED, v2.1 unfrozen, M4.1 blocked.

## M4 The C compiler (whole tool in C) (90–130 h incl. P0) — start only after Gate G3 (a game consumes assets)

Go is dropped in the same change in: ROADMAP.md M4, FEASIBILITY.md (G3 line + effort table), ARCHITECTURE.md (implementation plan), AGENTS.md rule 8, and the oracle docstring in `tools/arcforge_ref.py`.

### Premise

A standalone C CLI (`arcforge` binary) that replaces the Python reference as the shipped tool: one dependency-free binary, embeddable in the parent arcade1 toolchain. Measured per-asset latency (~0.28 s, ~80 % startup + validation) is **not** the motivation; embedding and batch scale are. The compiler is a host tool: only exported assets run on the console, so no FPGA/RISC-V claim is made for the compiler itself.

### Sequencing (read first)

1. **Do not start M4.1 before v2.1 is frozen.** The variable-size work (`spec-next`: X0 metrics/expression anchors/`percent` params, X1 `variants`/`mirror`/`repeat`) changes the language. Porting first means porting twice.
2. Order: X0 → X1 (only what level 1 needs) → X2 (hero archetypes) → Gate G1x → **P0 (below)** → M4.1 → M4.2 → M4.3.
3. G3 (a game consumes assets) stays. The owner may waive it explicitly in the card commit message; it is not waived by default.

### Contract

- `arcforge/c/` → `build/arcforge`, host `cc` (C11), **no external libraries**: bundled JSON parser (preserves key order, rejects duplicates and out-of-range ints), bundled SHA-256, integer-only raster, trig table from the generated header, bundled PNG writer (zlib "stored" blocks are acceptable; PNG bytes are not compared).
- Full CLI parity: `validate / render / test / golden / lint / list / describe`, including schema validation, `.px` parsing and full diagnostics parity (`E_*`, `path`, `observed`/`expected`, `suggestions` via the spec'd algorithm, JSON-Patch `fix`).
- Python stays the oracle with a **differential harness** in `make check`.
- No pixel behaviour changes; existing goldens untouched.

### Phases

| phase | scope | hours |
|---|---|---|
| M4.1 | JSON parser/writer, schema validation (hand-coded), registry load, validation + diagnostics parity incl. similarity | 35–50 |
| M4.2 | expression evaluator, shape build, rasterizer, outline post-pass, RGBA + SHA-256 frame hashes, `.px` | 30–40 |
| M4.3 | `render/test/golden/lint/list/describe` parity, differential harness, gate flip | 15–25 |

**M4.1 sub-cards:**

- [x] **M4.1a — bundled JSON layer** (`c/json.{c,h}`, no external libraries): parser preserving key order, rejecting duplicate keys / out-of-int64 integers / `NaN`-`Infinity` tokens / invalid UTF-8 / trailing garbage (depth cap 512), and the writer implementing `docs/OUTPUT_FORMAT.md` byte-for-byte in both forms (indent=2 reports, compact message fragments). `c/json_test.c` carries the grammar/escaping/number vectors and runs plain **and** under `-fsanitize=undefined,address` (acceptance 5); `tests/test_c_json.py` is the differential: acceptance parity and pretty/compact byte parity plus ASCII and run-to-run determinism over **every** checked-in JSON file (127 at time of writing) against the Python oracle.
- [x] **M4.1b — hand-coded table-driven schema validator + registry load** (one validator shared by asset/recipe/archetype/style schemas; `schema/*.json` remains the documentation of record). `c/schema.{c,h}` ports the **keyword subset `schema/` actually uses** (schema/ type/properties/required/additionalProperties/items/prefixItems/enum/const/minimum/maximum/minItems/maxItems/oneOf/allOf/if/then/else/propertyNames/$ref/$defs, plus the P0.2 vocabulary walk and the P0.3 int32 walk) with jsonschema 4.10.3's exact error-set semantics; keywords the schemas never use (`anyOf`, `not`, `pattern`, `contains`, `multipleOf`, `minLength`/`maxLength`, `dependent*`, `unevaluated*`, `patternProperties`) have no dispatch row **on purpose**, and `format` has no handler because the vocabulary is walked by hand. `c/main.c` adds `--schema-check`/`--registry-list`; `tests/test_schema_parity.py` is the differential: 186 deterministic jobs (registry ×3 globs, examples, invalid fixtures, golden/vector/PROPOSED documents, 25 schema-against-schema stress jobs, 38 mutations of five base docs, hand-written oneOf jobs) byte-identical plain + ASan/UBSan + twice + ASCII, plus registry-view parity and coverage assertions.
- [x] **M4.1c — `validate` diagnostics parity**: `E_*` codes, `path`, `observed`/`expected`, `suggestions` (P0.6 algorithm) and JSON-Patch `fix` byte-identical to Python, including the negative-fixture corpus.

**M4.2 sub-cards:** (the expression evaluator, the shape build and `.px` parsing landed with M4.1b/M4.1c — `c/expr.c`, `c/px.c`, `c/sim.c`, the `compile_asset` shape pipeline in `c/validate.c`)

- [x] **M4.2 — raster half: drawables → RGBA frames + frame SHA-256** (`c/raster.{c,h}`, `c/sha256.{c,h}`, the IR assembly behind the new `af_compile_asset` in `c/validate.{c,h}`). Integer/fixed-point only, no libm, trig solely from `c/gen/trig_table.h`: painter-order drawable sort, px/ellipse/capsule/poly rasterization with per-part offset + rotation, volume shading (`shade_pick`: isqrt normals, floor-division dot product, 2×2 Bayer dither), the outer and inner(`part`) outline post-pass, `to_rgba`, and the auto-cell resolve (union bbox → margin → `multiple_of` → `min_cell` → `align`, clamped, then a pure grid/anchor/hitbox shift with `W`/`H` rewritten) — plus the bundled FIPS 180-4 SHA-256 the goldens' frame hashes are read through. `tests/render_harness.c` is the differential driver: one line per frame (`DOC`/`CELL`/`FRAME <name>/<i> <sha64> clipped=<n>`), **all output buffered**, so any failure is rc 1 with empty stdout — the oracle's uncaught-exception shape. `tests/test_render_parity.py` compares every example, every negative fixture, a style pack and a recipe document (no asset IR → rc 1, empty stdout) and the input failures byte-identical **plain + `-fsanitize=undefined,address` + twice + 7-bit ASCII**, cross-checks all 14 goldens / 189 frames against C's own output, and asserts coverage: 7 auto-cell documents, the `shaded_15` style, `inner.mode == "part"`, and the `rotate` / `params` / `swap` frame tracks. Grid iteration order is never load-bearing (every outline pass writes a value derived only from the pixel examined, or one constant), so determinism holds by construction rather than by sorting.

**M4.3 sub-card:** (the last M4 card — full CLI parity, the differential harness, the gate flip)

- [x] **M4.3 — `render / test / golden / lint / sweep / list / describe` parity + differential harness + gate flip** (`c/cmd.c`/`c/cmd.h` with `af_cmd_*` for every subcommand, `c/png.{c,h}` and `c/asserts.{c,h}` bundled, `c/main.c` gaining an argparse-shaped `parse_pos`: `--` separator once, option-ish tokens and third positionals → exit 2, long options matched by unique prefix, so `validate --update`/`-x` is exit 2 and `validate -- f.json` is exit 1 exactly like argparse). `sweep` was added beyond the roadmap's command list because `docs/LANGUAGE.md` and `docs/OUTPUT_FORMAT.md` document it (the oracle has `cmd_sweep`), and the C side already had `sweep_archetype`. The harness is `tests/test_m43_parity.py` (hooked into `tests/run_tests.py`), 141 s standalone, 12 sections: registry `lint` byte-identical (1550 B) plain + `-fsanitize=undefined,address` + twice, with its `out/sweep` artifacts compared as file sets, `*.table.json` bytes and **decoded PNG pixels**; `sweep` 9/9 (three sized archetypes, recipe/asset/style documents, missing file, directory); `list` 14 + `describe` 15 argv cases; `golden` read-only 49/49; `test` 49/49 plain + 10/10 under sanitizers; `render` 49/49 with full `out/` trees (JSON bytes + PNG pixels) and **189/189 golden frame hashes re-derived from the decoded PNGs** at `--scale 1`; 181 argv contracts (92 single-positional + 60 render, in a sandbox/scratch cwd so no case can write a golden or scatter directories) with 0 unexpected; two-run determinism for 6 commands with `out/` byte-identical **including PNG bytes**; differential fuzz over the fixed seed list `1, 7, 29, 101, 4093, 65537` (6 generated assets × `validate`/`test`/`golden`/`render` + render trees = 30/30 identical); `golden --update` on a private sandbox tree (the real `tests/golden` is never written); coverage assertions (W_CLIPPED, stats 12/24/8, 3 sweeps, 27 distinct `E_*` codes, 20 counted `KNOWN` divergences). **Known divergences, recorded not hidden:** `-h`/`--help`/`--h` (argparse prints help and exits 0, the C tool prints its usage and exits 2) and non-ASCII/exotic-whitespace `--scale` digits (argparse's `int()` accepts them, the C parser exits 2).

**Finding shipped with M4.3** — `docs/experiments/arcforge-preview-row-offset.md`

**Descope option** (if over budget): ship C `validate`, `render`, `golden` first; keep `lint`, `list`, `describe` on Python until a later card. The gate then flips per command, recorded in AGENTS.md. **Not taken** — all seven subcommands landed together in M4.3, so AGENTS.md rule 8 flips in one step.

### Acceptance (byte-identical)

1. Every `tests/invalid/*` report byte-identical to Python.
2. Frame RGBA bytes identical (PNG files not compared; goldens are frame hashes).
3. `tests/golden/*.json` byte-for-byte (knight + seraph).
4. All commands identical; `make check` ALL GREEN including the differential harness.
5. Two C runs byte-identical: no timestamps, locale, or unordered iteration; signed-integer behaviour defined by P0.3; builds clean with `-std=c11 -Wall -Wextra -Werror -fsanitize=undefined,address` in CI.
6. Differential **fuzz**: N generated assets (random valid/invalid parameter mutations of the examples, fixed seed list in the repo) produce identical reports and frame hashes in both tools.

Only then does AGENTS.md rule 8 flip: C is the shipped tool; Python remains the cross-check until a cleanup card.

**Status (2026-11-30): M4.3 accepted, rule 8 flipped.** All six acceptance
criteria green — invalid reports, frame RGBA, goldens, all commands +
`make check`, two-run determinism + clean sanitizer build, and the
fixed-seed differential fuzz — with the known `-h/--help` and non-ASCII
`--scale` divergences recorded in the card. The gate is the differential
itself: `tests/test_m43_parity.py` (hooked into `tests/run_tests.py`)
re-runs the whole CLI against Python on every `make check`, so a
behaviour change that lands in only one tool fails the build.

### Risks

- Hand-coded schema validation grows with the language (v2.1 adds many keys). Mitigation: one table-driven validator shared by asset/recipe/archetype/style schemas.
- Spec drift between P0 docs and Python behaviour. Mitigation: conformance tests are the spec.
- Export (`arcade1_asset`) is unchanged and stays after the C gate; it also needs the console asset format.

## P0 — Make Python portable (10–15 h, Python only, before any C)

Byte-identical parity is only achievable if the oracle's output is fully specified. Each item is a Python change plus a doc paragraph; goldens must not change.

- [x] **P0.1 — Own `E_SCHEMA` / `E_UNKNOWN_FIELD` messages.** Stop emitting the `jsonschema` library's message text. Fixed wording per failure kind (type, required, enum, pattern, min/max, additionalProperties, oneOf), stable ordering (path, then kind). *Why: the library's text cannot be reproduced in C.* Done: `schema_diags` composes every sentence from keyword + expected + instance (never `e.message`); unknown keys are computed structurally, not parsed out of prose; `oneOf` re-checks the branches to name the intended form; deduplicated, ordered (path, kind, message); vectors in `tests/test_schema_messages.py`; contract in `docs/AI_INTERFACE.md`.
- [x] **P0.2 — Replace regex patterns** in schemas with a tiny fixed pattern vocabulary (`identifier` — identifiers are at most 64 characters —, `dotted_identifier`, `semver`) implemented by hand in both tools; keep the schemas as documentation. *Why: no regex engine in a dependency-free C binary; the 64-character cap keeps every identifier below the 200-character threshold where `SequenceMatcher.autojunk` starts applying, so similarity behaves the same in both tools.* Done: all 38 `pattern` keywords replaced by `"format"` (`identifier`, `dotted_identifier`, `semver`, `category_path`, `parameter_name`, `diagnostic_code`); hand predicates + the schema walker (`_collect_formats`: properties, propertyNames, additionalProperties, prefixItems/items, `$ref`, oneOf/allOf, if/then/else, never `not`) in `tools/arcforge_ref.py`; vocabulary documented in `docs/LANGUAGE.md`; vectors in `tests/test_pattern_vocab.py`.
- [x] **P0.3 — Integer semantics doc.** Define floor division/modulo for negatives and the integer range (use 64-bit; reject values outside ±2^31 at parse time with a diagnostic). `rot_fixed` and raster arithmetic use floor division. *Why: Python `//` floors; C `/` truncates. Python ints never overflow; C ints do.* Done: `E_INT_RANGE` over a whole-document walk (every integer, `metadata` included; pointer, observed/expected, no fix — clamping is ambiguous) + parse-time expression-literal rejection (`ExprError` → `E_RECIPE_EXPR`/`E_ARCHETYPE_EXPR`, unary minus folded before the check); `docs/LANGUAGE.md` "Integer semantics (P0.3)"; vectors in `tests/test_int_range.py` (boundaries, skips, ordering, floor/`rot_fixed` pins, both integration codes, corpus scans) + negative fixture `tests/invalid/int_overflow.json`. Residual gap (exact Python vs 64-bit C on *results*; unchecked floats): `../../docs/experiments/arcforge-integer-overflow.md`.
- [x] **P0.4 — Generate the trig table** from Python into `c/gen/trig_table.h` (and a checked-in `tests/trig_table.json`); the C build never calls libm. Table = `int(round(cos|sin(deg)*1e6))`, round-half-even as Python does. *Why: libm and `round()` differences across platforms.* Done: `tools/gen_trig_table.py` (byte-deterministic, `--check` verifies without writing) emits both artifacts from the one formula; `tests/test_trig_table.py` pins header ↔ JSON ↔ oracle `COS`/`SIN` agreement for all 361 entries, staleness, the `--check` contract, reference angles, scale/guard invariants and the "no exact `.5` tie" fact; contract in `docs/ARCHITECTURE.md` (Determinism contract).
- [x] **P0.5 — JSON output spec** (`docs/OUTPUT_FORMAT.md`): insertion-ordered keys as emitted, `indent=2`, `ensure_ascii` behaviour, separators, string escaping, number formatting (floats only where Python emits them, e.g. `round(frac, 4)` → fixed decimal rule). Add a conformance test that re-serialises every report and compares. *Why: byte-identical reports need a defined writer.* Done: normative `docs/OUTPUT_FORMAT.md` (sinks + trailing-newline table, 8 writer rules, `_lit` compact fragments, determinism, full example); reference implementation `dump_json()`/`num4()` replaces every emission site (message strings now render floats as `0.2000..0.7000`, JSON number fields as `0.6904`); `load_json()` rejects `NaN`/`Infinity`/`-Infinity` at read time (same `JSONDecodeError` as malformed JSON — a report can never contain them); `tests/test_output_format.py` (74 vectors): independent writer from the document vs exact byte vectors, ref-vs-independent agreement, live corpus of every report shape round-tripped byte-for-byte + ASCII, golden/atlas/table sink round-trips, NaN rejection, source hygiene.
- [x] **P0.6 — Similarity spec.** Document the exact algorithm behind `close()` and the 0.85 fix threshold: `close(name, options)` is `difflib.get_close_matches(str(name), list(options), n=3, cutoff=0.6)` (every call site uses those defaults), which runs one reused `SequenceMatcher` with **seq1 = candidate, seq2 = word** (`set_seq2(word)`), Ratcliff/Obershelp ratio (longest match = leftmost in seq1, then leftmost in seq2; `real_quick_ratio`/`quick_ratio` are pre-filters only), keeps candidates with `ratio() >= 0.6`, and orders ties as `heapq.nlargest` on `(ratio, string)` (higher ratio first, then lexicographically **larger** string first). The 0.85 threshold is separate and lives only in the `E_UNKNOWN_RECIPE` fix: emit the replace-fix when there is exactly 1 suggestion, or `SequenceMatcher(None, name, suggestion).ratio() > 0.85` (strict `>`, argument order opposite to `get_close_matches`). Add unit vectors (`tests/similarity_vectors.json`). *Why: C must reproduce suggestions exactly.* Done: spec paragraph in `docs/AI_INTERFACE.md` (Diagnostic contract, incl. the other codes' fix rules and the autojunk precondition); `tests/similarity_vectors.json` + `tests/test_similarity.py`: pure `close()` vectors (cutoff-exact inclusion at 0.6, below-cutoff exclusion, tie order by larger string, `n=3` cap, options-order independence), pinned ratios incl. an asymmetric pair (order matters) and the exact 0.85 boundary, and four end-to-end cases driven through the real `compile_asset` on a real asset — `cape_shox` (2 suggestions, 0.8421 → no fix), `boots_heax` (2, 0.8571 → fix), `axe_simpx` (1, 0.8421 → fix), `energy_swrd` (the doc example); source hygiene (all 22 call sites use the defaults, `0.85` and the seq1 argument order single-sourced, registry names < 200 so autojunk never applies).
- [x] **P0.7 — Registry iteration order** pinned (sorted by path) and no dict/set order dependence anywhere in output. *Why: determinism contract.* Done: audit found all set→report paths already `sorted()` (or order-independent `close()`); spec paragraph in `docs/ARCHITECTURE.md` (Determinism contract); `tests/test_iteration_order.py`: load order == independent sorted-by-path walk for all three kinds, `list` report byte order pinned, every report command (`lint`, `list`, `describe`×3, `test`, `golden` read-only, `validate`, `render` + `atlas.json`, `sweep` + `table.json`) run under two different `PYTHONHASHSEED` values with byte-identical stdout and written files, a suggestions-bearing invalid fixture checked across seeds, `close(set) == close(sorted)`, and source pins on every audited `sorted()` call site.

Exit: `make check` ALL GREEN, goldens byte-identical to before P0, new conformance tests added.

## M5 AI tool interface (15–25 h; M5.5 adds 8–12 h)

M4 made the tool C and byte-identical; M5 makes it drivable by any coding
agent: diagnostics that apply themselves (`patch`), an MCP server over the
CLI contract, a packaged vision review loop, prompt/skill packaging — plus
M5.5, the asset generator rewritten in C so the shipped tool owns every
step of the loop. M5.5 moves the asset generator into the shipped tool
(`tools/gen_assets.py` stays the differential oracle) and is beyond the
FEASIBILITY 15–25 h line (its own row there).

**Status: M5.1–M5.5 done (plus the M5.2b hardening sub-card).** No gate is proposed for
M5: M4.3 is accepted, and M5 changes no schema, no language semantics
and no rendering behaviour, so v2.1's unfrozen state (G1x FAILED,
unchanged) does not block it — the owner confirms at card time.

### Premise

The tool surface is already JSON-complete: every command prints a report
an agent can parse, and every diagnostic carries an RFC 6902 `fix`. What
is missing is the four inches between "the tool emitted a fix" and "the
agent applied it", a transport agents speak natively (MCP), and a
written loop so a fresh agent does not rediscover rule 3.

### Contract

- **No behaviour change to anything that exists.** M5 adds subcommands
  and a transport; the output of `validate / render / test / golden /
  lint / sweep / list / describe`, the schemas and the goldens do not
  move. Rule 8 holds: every new *command* lands in **both** tools in the
  same commit with a differential in `make check` (M5.1, M5.5). The MCP
  transport is framing over commands the differential already covers —
  owner call 1.
- **No new host dependencies.** MCP is JSON-RPC 2.0 over stdio inside the
  C binary (no SDK, no network); its test client is python3 stdlib
  (rule 5). Nothing M5 adds may need `pip install`.
- **Determinism unchanged.** Everything in `make check` stays
  argv/seed-driven; the vision loop is by-hand and never enters
  `make check` (precedent: the FPGA cards).
- **Budget.** Root `make check` stays ≤ 500 s — M4.3 landed at 434 s
  (~66 s headroom); every new test is sized and reported before it is
  added.

### Phases

| phase | scope | hours |
|---|---|---|
| M5.1 | `patch` — RFC 6902 apply, both tools + differential | 3–4 |
| M5.2 | MCP server — JSON-RPC over stdio + protocol test | 7–10 |
| M5.2b | MCP hardening — path containment, size limits, error text | 4–6 |
| M5.3 | vision review loop — packaged, by-hand acceptance | 3–5 |
| M5.4 | prompt/skill packaging + doc-consistency test | 2–4 |
| M5.5 | `gen` — asset generator in C, replacing `tools/gen_assets.py` | 8–12 |

**M5.1 — `patch ASSET PATCHFILE`** (owner call 2: argv/output shape).
Proposed: read the asset and an RFC 6902 document, apply the ops in
order (`add / replace / remove / copy / move / test`) to the parsed
document — key order preserved — and write the patched document to
stdout with the `OUTPUT_FORMAT` writer (rc 0). A malformed patch, a
missing path or a failed `test` op → structured report + rc 1; v1 never
writes in place. New codes get the rule-6 treatment: stable `E_PATCH_*`,
a negative fixture in `tests/invalid/` with its code in
`expectations.json`, a row in `docs/AI_INTERFACE.md`. Differential: a
fixture set covering every op kind and every failure kind, byte-identical
plain + `-fsanitize=undefined,address` + twice.

**Status (2026-11-30): done.** Both tools in one commit (rule 8):
`cmd_patch` in `tools/arcforge_ref.py` and `af_cmd_patch` in `c/cmd.c`
(plus `af_json_arr_insert/set/del` in the JSON layer). Semantics pinned
by the differential: the diagnostic `path` points into the **patch
document** (`/0/op`, `/0/path`, `/0/from`), the first failure stops and
nothing is written back, an unreadable file is the traceback shape
(rc 1, empty stdout) while a present-yet-malformed patch file is a
structured `E_PATCH_PARSE`, `test` compares numbers by mathematical
value (`1 == 1.0`, booleans never equal numbers), `"-"` appends only
for `add`, and the root may be replaced but not removed or moved. Rule-6
fixtures: 25 patch files under `tests/invalid/patch/` (22 with entries
in `expectations.json`) over the four codes `E_PATCH_PARSE`,
`E_PATCH_OP`, `E_PATCH_TARGET`, `E_PATCH_TEST`. Differential
`tests/test_m51_parity.py` (hooked into `run_tests.py`): oracle vs C
byte parity over every fixture, twice-run determinism, the sanitizer
build, the argv/usage/traceback contracts — ALL GREEN in 4.9 s, with
the `-h/--help/--h` text recorded as KNOWN (3 cases, m43's shape).

**M5.2 — `arcforge mcp`.** JSON-RPC 2.0 over stdio: `initialize` (pinned
protocol version), `tools/list`, `tools/call`. The tool table is one C
table that also drives usage and argument parsing (table-driven, like
`parse_pos`). **Contract: every `tools/call` payload is byte-identical to
the CLI's stdout for the same arguments** — the MCP layer frames, it
never reformats. Test: a stdlib Python client spawns the binary, pins
the handshake bytes, calls every tool over a fixed argv set, and compares
each payload against the CLI's own stdout, plain + sanitizers. Owner
call 1: proposed C-only — a Python `mcp` SDK is a pip dependency
(rule 5), and payload parity is exactly what the existing differential
already enforces.

*Evidence (done):* `c/cli.c` holds the one `COMMANDS[]` table (13 rows
since M5.5's `gen`; 12 and 9 `is_tool` at M5.2 — `gen` is not a tool)
that drives `usage()`, `parse_args()` and mcp.c's
tools/list + arguments→argv mapping; `c/mcp.c` is the server
(newline-delimited JSON-RPC 2.0, compact writer, pinned
`protocolVersion "2025-06-18"`, `serverInfo {arcforge, 2.0}`), and
`main.c` is `return af_cli_run(...)`. Owner call 1 taken: **C-only**.
G3 **waived** for this card (owner decision, recorded here in the card
commit message). `tests/test_m52_mcp.py` (hooked into `run_tests.py`)
is ALL GREEN in 32.2 s: pinned handshake + full error matrix (15
messages), 20 fixed argv vectors covering all 9 tools with C-vs-oracle
byte parity (lint's oracle leg skipped — m43 §2 pins it, the oracle run
costs ~17 s), a 35-message full session whose every payload is
byte-identical to the CLI's stdout, twice-run determinism, and the whole
session replayed under `arcforge_san` (`detect_leaks=1`) byte-identical
with zero warnings; a 54-case argv sweep against the oracle shows only
the two recorded `-h/--help` divergences. Finding + fix in the same
commit: the oracle's `g_crash` traceback latch outlived its command in
the multi-command server process (`docs/experiments/arcforge-mcp-crash-latch.md`);
`af_cli_run()` now clears it per invocation, bit-identical for the
standalone CLI.

**M5.2b — MCP hardening (security + polish).** The server is driven by
a model, so three controls became real: (1) **path containment** — one
root resolved at startup (`realpath(cwd)`, override `arcforge mcp
--root DIR`), every path-typed argument marked in the `COMMANDS[]`
table (`af_path_kind`, surfaced in `tools/list` as `format: "path"`),
every derived write directory (`golden --update` → `tests/golden`,
`sweep` → `out/sweep`), `extends` targets reached through an asset, and
every write chokepoint checked against it — symlinks followed first,
refused *before* the command runs, MCP-only (the plain CLI has no root,
rule 8); (2) **three size limits** in one comment block —
`AF_MCP_MAX_LINE` 1 MiB (JSON-RPC `-32600 request line too long`, rest
of the line discarded unbuffered, next line still served),
`AF_MCP_MAX_FILE` 4 MiB (refused before running), `AF_MCP_MAX_TEXT` 4
MiB (refused with the real byte count — never truncated); (3) **error
text** — every `isError:true` carries the reason: CLI stdout verbatim
whenever it is non-empty (rule 8), otherwise the first line of the
CLI's stderr, otherwise `command failed with exit code <rc>`.

*Evidence (done):* `tests/test_m52b_mcp_safety.py` (hooked into
`run_tests.py` after M5.5) is ALL GREEN in 13.5 s over 13 sections:
8 path arguments marked / 5 non-path clean / 9 tools; a 10-vector
escape matrix (absolute outside, `..`, symlinked dir, symlinked file,
output dir outside, not-yet-existing target with an outside parent,
patch/sweep/test/golden paths) all refused with a reason and **nothing
written** (outside dir stays empty, no stray `out/`); a positive
control of 10 inside-root vectors byte-identical to the CLI plain,
twice, and under `arcforge_san` (`detect_leaks=1`); oversize 5 MiB
asset/patch and a 4 332 100-byte stdout refused with the exact byte
count; a 1 MiB+1 line, a 50 MB line and a no-newline-at-EOF line each
answered `-32600` with the next line served; garbled/truncated/blank/
two-in-one-write input; 4 empty-stdout reason vectors; `--root`
missing/file/usage plus a scratch-root session (absolute-inside ==
CLI, relative refused, derived writes refused, render inside works);
the 50 MB line under `ulimit -v 256 MB` with no abort; hygiene (the
real `tests/golden` + `tests/roms` untouched). `test_m52_mcp.py`
re-pinned (41.1 s, still ALL GREEN) for the `format: path` markers and
rule-3 text. Docs: `AI_INTERFACE.md` (root, limits table, error rule,
Claude Desktop / `claude mcp add` config passing `--root`, and the
plain "stdio, local only — not for exposure to the internet" warning)
and `OUTPUT_FORMAT.md` (the refusal-string table and the three
constants). Finding filed, not fixed (rule 10): `slime_spikes`' teeth
render in every frame but stay inside `slime_walker`'s silhouette at
its centre-body `back` anchor — C and Python pixels identical, so it is
recipe/archetype geometry, an OPEN item for a registry card
(`docs/experiments/slime-spikes-back-anchor.md`). Gate finding, fixed
in the same commit with owner approval: arcforge `make check` failed
only at M4.3's stray-directory clause `not repo/out exists` — the HEAD
ambient-world card made `out/` a documented, gitignored directory that
root `make check` itself regenerates, so that one clause (and only that
one) was dropped from `tests/test_m43_parity.py`, every other stray
test intact (`docs/experiments/ambient-out-vs-m43-hygiene.md`).
`make check-slow` runs **nowhere automatically** — no CI config, no
non-sample git hook,
no cron; only by hand (`make check && make check-slow`, per the root
Makefile's comment), so neontap/skydescent goldens are ungated today.

**M5.3 — vision review loop.** Turn the informal "Recommended agent
loop" (`docs/AI_INTERFACE.md`) into a packaged loop: when to look (after
`render`, **before** `golden --update`), what to check (silhouette,
palette, anchors, frame count), the failure ladder (validate → apply fix
→ test → render → look → adjust), and the rule-3 golden discipline.
Acceptance is **by-hand**: one real agent performs one complete asset
task using only the packaged loop plus the CLI/MCP, and the write-up
(what worked, what the loop missed) goes to `docs/experiments/`. Never in
`make check` — a model's judgement is not deterministic.

*Evidence (done):* the packaged loop is `docs/LOOP.md` (the informal
five-liner in `AI_INTERFACE.md` now points at it, one source). By-hand
run: `docs/experiments/m53-vision-loop.md` — one agent authored
`enemy.ember_slime` from an empty file to validate PASS (first draft,
discover-first), test PASS, render → **looked** → one named adjust
(bound the archetype's `idle`/`walk`; `frame_count` was 0 behind a
green `frame_count {max}` assertion) → re-ladder → four-check review of
the 7-frame sheet → golden decision (`E_GOLDEN_MISMATCH … expected:
"missing"` → no golden for scratch work), with `describe`/`validate`/
`test` legs driven over MCP byte-identically. Three loop misses found
by the run were folded into `LOOP.md` in the same commit (read
`observed` on PASS; A/B-render to prove a feature drew; name the
missing-golden code). Registry-level findings recorded for a human:
`slime_walker.eye_ramp` has zero consumers, and `slime_spikes` shares
its fill with the archetype highlights. No golden, registry, schema or
example changed.

**M5.4 — prompt/skill packaging** (owner call 3: location/format;
proposed `arcforge/docs/SKILL.md`, agent-agnostic markdown). One
self-contained skill: the tool-surface table, the loop, the golden
rules, and the most common `E_*` failures with their fixes.
Machine-checked: a doc-consistency test parses every `arcforge <cmd>`
named in it and asserts the command exists in both tools' usage — cheap
and deterministic.

*Evidence (done):* owner call 3 taken as proposed —
`docs/SKILL.md`, one agent-agnostic markdown file carrying the four
required parts (tool surface with the exit-code/output contract, the
loop condensed from `LOOP.md`, the rule-3 golden rules, and a
common-`E_*`-with-fixes table including the `patch` redirect pattern
v1 needs since it never edits in place). `tests/test_m54_skill.py`
(hooked into `run_tests.py` after M5.2) is ALL GREEN in 0.1 s: parses
the skill's `arcforge <cmd>` mentions (10 tokens: the 9 shared
commands + `mcp`), requires the four sections and the core commands so
a broken parser cannot pass, and checks each token against both
usages — the C table's rows (13 since M5.5's `gen`; 12 at M5.4) and
the oracle's argparse `{...}` set —
with `mcp` pinned C-only (M5.2 owner call 1) *and asserted absent from
the oracle* so the exception cannot rot. README's docs index and the
`AI_INTERFACE.md` intro point at the skill.

**M5.5 — `gen`, the asset generator in C.** Independent of M5.1–M5.4;
may start any time after M4.3. Replaces `tools/gen_assets.py` as the
shipped generator; the Python script stays as the differential oracle
under rule 8's "until a cleanup card retires it" clause, rewritten to
the same spec'd PRNG.

- Same surface as the script: `gen [--n N] [--seed S] [--archetype NAME]
  [--out DIR]` → kept assets as `gen.<arch>.s<seed>n<i>.json`, a
  `sheet.png` contact sheet, stdout `kept K / N` plus rejection
  counters; every kept asset must pass `validate` + `test`; the
  silhouette window and duplicate rejection behave as today.
- **PRNG is spec'd, not borrowed.** `random.Random` goes: one formula
  emitted as `c/gen/prng.h` plus JSON vectors and `--check` (the P0.4
  trig-table pattern), sampling over the registry in sorted order
  (P0.7), and the rejection-counter order fixed by the spec.
- **Differential, no stored corpus.** Fixed seed list → both tools'
  stdout and generated JSON byte-identical, `sheet.png` compared by
  decoded pixels (PNG bytes not compared, per the M4 contract), two-run
  determinism. Because nothing is pinned to disk, a new recipe changes
  both outputs together — recipe cards never touch a gen golden.
- `docs/RIG.md` step 6 and the `docs/AI_INTERFACE.md` tool table point at
  `build/arcforge gen` in the same commit; `tools/gen_assets.py` remains
  the oracle for the differential (docstring updated, like
  `arcforge_ref.py`) until the Python-retirement cleanup card.

*Evidence (done):* `build/arcforge gen [--n N] [--seed S] [--archetype
NAME] [--out DIR]` ships as `af_cmd_gen` (`c/cmd.c`) behind one
`COMMANDS[]` row — `is_tool=0`, `desc=NULL`, so tools/list stays the
nine pinned rows (M5.2 owner call 1) and `docs/SKILL.md` never names it
(m54's doc-consistency contract). The PRNG is spec'd, not borrowed:
`tools/gen_prng.py` is the single authority and emits `c/gen/prng.h`
plus `tests/prng_vectors.json` (`--check` fresh; a SplitMix64-family
integer formula — no libm, no `random.Random`, unbiased `below`), and
the rejection-counter order is part of the spec (count descending, ties
by code ASCII ascending) instead of `Counter.most_common()`.
`tools/gen_assets.py` was rewritten onto the same formula and stays the
oracle. Finding (rule 8): the raw `next` outputs are uint64, so the
vectors record them as decimal strings — `tests/*.json` is the M4.1
corpus and must stay int64-safe; `docs/experiments/prng-vectors-int64-corpus.md`.
`tests/test_m55_gen.py` (hooked into `run_tests.py` after M5.4) is ALL
GREEN in 13.3 s (49 checks): plain + SAN + both harnesses build with
zero warnings; the PRNG matches three ways (header == vectors == Python
walk == `tests/prng_harness.c`, plain and sanitized); the differential
over seeds {1, 5, 13, 29} × n=8 plus an `--archetype` run gives
byte-identical stdout and kept JSON on both sides with `sheet.png`
identical by decoded pixels (seed 5 exercises count-descending counters
15/10/2, seed 13 a tie at 1 broken ASCII-ascending, and every run's
stdout is re-checked against the spec'd order); two-run determinism
(the C run byte-identical including the PNG bytes); all 38 kept assets
pass `validate` + `test` (28 across the differential runs, 45 rejects);
the surface contract holds (`gen foo` and `gen --n` → 2 in both tools,
`--archetype bogus` → 1 in both with empty stdout, `gen -h` is the
recorded `help-argparse` divergence); `arcforge_san` runs `gen` clean
under the leak gate. No stored corpus — recipe cards never touch a gen
golden.

**Not in M5:** `tools/rig_build.py` and `tests/check_rigs.py` stay
Python — the rig authoring path, wired into `make check`. They belong to
the future Python-retirement cleanup card together with the oracle
itself.

### Owner calls

1. **MCP transport** — proposed: stdio JSON-RPC 2.0 in the C binary,
   C-only, payload = CLI stdout bytes. (Alternative rejected here: a
   Python wrapper on the `mcp` SDK, which would violate rule 5.)
2. **`patch` shape** — proposed: `patch ASSET PATCHFILE`, patched
   document on stdout, no `--in-place` in v1.
3. **Skill location/format** — proposed: `arcforge/docs/SKILL.md`,
   agent-agnostic markdown. **Taken** (M5.4): exactly that — one
   markdown file, no provider-specific format.

### Acceptance

1. `patch`: both tools byte-identical (rc + stdout) over the op/failure
   fixture set; every new `E_PATCH_*` has its negative fixture (rule 6).
2. MCP: handshake bytes pinned; every `tools/call` payload
   byte-identical to the CLI's stdout for the same argv; plain + SAN.
3. Vision loop: by-hand write-up in `docs/experiments/`, performed with
   the packaged loop; not in `make check`.
4. Skill: doc-consistency test green.
5. `gen`: fixed seed list → stdout + generated JSON byte-identical
   between tools, contact-sheet pixels identical, two-run determinism,
   every generated asset validates; no stored corpus.
6. Root `make check` ALL GREEN, zero warnings, ≤ 500 s;
   `git diff --stat -- tests/golden tests/roms` empty; no machine
   changes.

### Risks

- MCP protocol version churn — pin the protocol version in the
  handshake and in the test's expected bytes.
- New tests against the 500 s budget — M5.1/M5.2/M5.5 are small; report
  sizes before landing (~66 s headroom as of M4.3).
- The vision loop looks testable and is not — keep it by-hand or it
  poisons the determinism contract.

## Non-goals
General sprite editor, freehand AI drawing, runtime generation on the console, anything that cannot be tested deterministically.
