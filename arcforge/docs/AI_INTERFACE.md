# AI interface

The AI drives ArcForge through a small tool surface (CLI and MCP server since M5.2: `arcforge mcp` speaks JSON-RPC 2.0 over stdio — `initialize`, `tools/list`, `tools/call` — and every payload is byte-identical to the CLI's stdout). Every tool returns JSON matching `schema/diagnostics.schema.json`. The self-contained skill — tool surface, loop, golden rules, common failures — is [`SKILL.md`](SKILL.md); the full loop is [`LOOP.md`](LOOP.md).

## Tools
| tool | CLI today | purpose |
|---|---|---|
| list | `list [archetypes\|recipes\|styles]` | discover what exists |
| describe | `describe recipe\|archetype\|style NAME` | parameters, ranges, anchors, slots |
| validate | `validate ASSET` | schema + registry checks, no rendering; also accepts a style-pack document (detected by `style_pack` + `ramps` without `arcforge`) to check `outline.inner.parts` against the registry |
| render | `render ASSET --out D` | frames, spritesheet, atlas, preview PNG for visual review |
| test | `test ASSET` | validate + render + assertions |
| golden | `golden ASSET [--update]` | regression hashes |
| patch | `patch ASSET PATCHFILE` | apply an RFC 6902 JSON Patch to the asset; the patched document on stdout (first failing op = stage-`patch` report, exit 1) — apply a `fix` from a diagnostic, or any edit an agent composes |
| lint | `lint` | whole-registry lint (clipping, examples, sweeps) |
| sweep | `sweep ARCHETYPE.json` | sweep an archetype's parameter space into `out/sweep/` |
| mcp (M5.2/M5.2b) | `arcforge mcp [--root DIR]` | the nine tools above over JSON-RPC 2.0 stdio (`tools/list` is pinned to those rows — `gen` is CLI-only): `initialize` (pinned protocol), `tools/list`, `tools/call`; every payload byte-identical to the CLI's stdout; `--root` fences path arguments and writes to one directory (see below) |
| gen (M5.5) | `build/arcforge gen [--n N] [--seed S] [--archetype NAME] [--out DIR]` | sample valid assets from the registry + a `sheet.png` contact sheet; spec'd PRNG, deterministic (`tools/gen_assets.py` remains the differential oracle). CLI-only — not in `tools/list` |
| import_px (M2, PROPOSED) | — (no CLI yet) | PNG → `.px` when implemented; planned in `docs/ROADMAP.md` M2, absent from both binaries today |

## MCP server: root, limits, error text (M5.2b)

**stdio, local only.** `arcforge mcp` speaks JSON-RPC 2.0 over its own
stdin/stdout. It has no network transport, no authentication and no
listeners: **it is not for exposure to the internet**. Run it as a
subprocess of your agent, on your machine, and nothing else.

**The root.** The server resolves **one** containment root at startup:

* default = the directory the server was started in, resolved with
  `realpath`;
* override = `arcforge mcp --root DIR` (also resolved with `realpath`,
  once; a missing path or a non-directory is a fatal `exit 2` with a
  message naming the problem).

Every path-typed argument — the ones `tools/list` marks
`"format": "path"` (`asset`, `out`, `patchfile`, `path`) — must resolve
**inside** the root, symlinks followed first, before the command runs.
The same holds for the directories a tool derives for itself
(`golden --update` → `tests/golden`, `sweep` → `out/sweep`), for
`extends` targets reached through an asset, and at every write
chokepoint, so a write never lands outside the root and never follows a
symlink out of it. Refusals are `isError:true` with the reason in
`text`; nothing is written, not even partially.

The plain CLI (`arcforge validate …`) has **no** root and behaves
exactly as it always has (arcforge AGENTS rule 8): containment is an
MCP-only control.

**Limits** — three named constants, one comment block in `c/mcp.c`:

| limit | value | what happens |
|---|---|---|
| `AF_MCP_MAX_LINE` | 1 MiB | JSON-RPC `-32600` `request line too long (limit 1 MiB)`, the rest of the line is discarded unbuffered, the next line is served |
| `AF_MCP_MAX_FILE` | 4 MiB | tool error: `file argument '<key>' is too large: …` (checked before the command runs) |
| `AF_MCP_MAX_TEXT` | 4 MiB | tool error: `tool output too large: <n> bytes exceeds the 4 MiB limit -- narrow the request` — output is never truncated |

**Error text.** Every `isError:true` result carries a short human reason
in `content[0].text`: what failed, which argument, what to do. When the
CLI produced stdout the bytes are verbatim (rule 8 — payload == CLI
stdout); only when stdout is **empty** does the text become the first
line of the CLI's stderr, which is where the CLI put the reason.

**Config.** Pass `--root` explicitly: a desktop launcher's working
directory is whatever the launcher decided. Point it at a scratch
directory you prepared for the agent — a copy of the repo's `schema/`,
`registry/`, `examples/` and `tests/` — and the agent can read and write
only there.

Claude Desktop (`claude_desktop_config.json`):

```json
{
  "mcpServers": {
    "arcforge": {
      "command": "/ABSOLUTE/PATH/TO/arcade1/arcforge/build/arcforge",
      "args": ["mcp", "--root", "/ABSOLUTE/PATH/TO/arcforge-scratch"]
    }
  }
}
```

Claude Code:

```sh
claude mcp add arcforge -- /ABSOLUTE/PATH/TO/arcade1/arcforge/build/arcforge mcp --root /ABSOLUTE/PATH/TO/arcforge-scratch
```

Omit `--root` only when you know the server's working directory is the
directory you want fenced off.

## Diagnostic contract
```json
{ "code": "E_UNKNOWN_RECIPE", "severity": "error", "path": "/features/2/recipe",
  "message": "NO RECIPE EXISTS named 'energy_swrd'",
  "expected": ["boots_heavy", "cape_torn", "energy_sword", "..."],
  "suggestions": ["energy_sword"],
  "fix": [ { "op": "replace", "path": "/features/2/recipe", "value": "energy_sword" } ] }
```
- `path` is an RFC 6901 JSON Pointer into the asset.
  Exception: diagnostics from `patch` point `path` into the **patch
  document** (`/0`, `/0/op`, `/0/path`, `/0/from`): the asset may be any
  JSON, and the failing op is what an agent needs to fix.
- `fix` is an RFC 6902 patch, present only when unambiguous. `patch`
  applies one: `arcforge patch ASSET PATCHFILE` writes the patched
  document to stdout (exit 0); the first failing op prints a
  stage-`patch` report (exit 1) and nothing is written back.
- `suggestions` come from one fixed algorithm, reproduced exactly by the C
  compiler (M4): `close(name, options)` is
  `difflib.get_close_matches(str(name), list(options), n=3, cutoff=0.6)` —
  every call site uses those defaults. It scores each candidate as **seq1**
  against the query as **seq2** with the Ratcliff/Obershelp ratio (longest
  match, leftmost in seq1 then leftmost in seq2; the quick ratios are
  pre-filters only), keeps candidates with `ratio >= 0.6`, returns at most
  3, and orders ties by the lexicographically **larger** string first — so
  the result never depends on the order of `options`. The 64-character
  identifier cap (P0.2) keeps every input under difflib's 200-character
  autojunk threshold, so Python and C see the same matcher.
- The `E_UNKNOWN_RECIPE` fix threshold is separate from the suggestion
  cutoff: the replace-fix is attached when there is **exactly 1**
  suggestion, or when
  `SequenceMatcher(None, name, suggestion).ratio() > 0.85` — strict `>`,
  and the argument order is the *opposite* of `get_close_matches` (the
  query is seq1 here; the ratio is not symmetric). Other codes attach a
  fix when there is exactly one suggestion (`E_UNKNOWN_SWAP_SET` falls
  back to a remove-fix), or on any suggestion (`E_RECIPE_GEOMETRY`
  add-fix, no fix when there is none; `E_UNKNOWN_PART` replace, falling
  back to remove; the stray-geometry-key remove-fix is unconditional).
  Vectors: `tests/similarity_vectors.json`, run by
  `tests/test_similarity.py`.
- Codes are stable. Warnings never fail a run.
- `E_SCHEMA` / `E_UNKNOWN_FIELD` wording is produced by the tool, never by a
  library: one fixed sentence per failure kind — `expected <type>, got <value>`,
  `'<key>' is a required property`, `'<value>' is not a valid <identifier |
  dotted identifier | semver | category path | parameter name | diagnostic
  code>` (the name vocabulary, checked by hand — see `docs/LANGUAGE.md`),
  `expected one of [...], got ...`, `expected >= <n>, got <v>`, `expected at
  most <n> entries, got <m>` — and `oneOf` failures name the intended form (the
  branch that only lacks keys, the deepest disagreement, or the merged shapes:
  `expected array or object, got string`). Diagnostics from one schema check
  are deduplicated and ordered by (path, kind, message), so the same document
  always yields the same report; the C compiler (M4) must reproduce it
  byte-for-byte. Vectors: `tests/test_schema_messages.py`,
  `tests/test_pattern_vocab.py`.

| code | meaning |
|---|---|
| E_SCHEMA / E_UNKNOWN_FIELD | structure wrong / field not executable |
| E_UNKNOWN_ARCHETYPE / STYLE_PACK / RECIPE / ANIMATION_TEMPLATE / LAYER | name not in the registry |
| E_UNKNOWN_PARAM / E_PARAM_TYPE / E_PARAM_RANGE / E_PARAM_ENUM | parameter problems |
| E_UNKNOWN_PART | style pack `outline.inner.parts` names a part no archetype defines |
| E_RECIPE_NOT_APPLICABLE / E_SLOT_CONFLICT / E_MISSING_ANCHOR / E_CANVAS_UNSUPPORTED | composition problems |
| E_PX_NOT_FOUND / E_PX_PARSE / E_PX_LEGEND | fragment problems |
| E_RECIPE_EXPR / E_ARCHETYPE_EXPR | registry content bug (fix the registry, not the asset) |
| E_INT_RANGE | integer written in the document or in an expression literal is outside `-2147483648..2147483647` (P0.3) |
| E_PALETTE_BUDGET / E_TEST_FAILED / E_GOLDEN_MISMATCH | output checks |
| E_PATCH_PARSE | `patch`: the patch document is malformed — not an array, an element that is not an object, a missing/wrongly-typed field, an invalid JSON pointer, a file that is not valid JSON |
| E_PATCH_OP | `patch`: unknown op — `expected one of ["add","remove","replace","move","copy","test"], got ...` |
| E_PATCH_TARGET | `patch`: the pointer does not resolve — missing member, invalid or out-of-range array index, remove/move of the root |
| E_PATCH_TEST | `patch`: a `test` op found a different value (numbers compare by mathematical value, `1 == 1.0`; booleans never equal numbers) |
| W_CLIPPED | pixels fell outside the canvas |

## Recommended agent loop
The loop is packaged in [`LOOP.md`](LOOP.md) (M5.3): discover → write → `validate` (apply each report's `fix` with `patch`) → `test` → `render` and **look at `preview.png`** (silhouette, palette, anchors, frame count) → adjust → re-look — and `golden --update` only after a rendered-and-looked intentional change (rule 3). Every step is also an MCP `tools/call` (M5.2).
