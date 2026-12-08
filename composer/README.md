# ArcForge Composer

A local visual editor for ArcForge asset documents. Pick an archetype,
attach recipes (the building blocks), change ramps / sizes / parameters,
and watch the real render — then save the JSON.

```sh
python3 composer/composer.py            # from the repo root
python3 composer/composer.py --port 8800 --root /path/to/arcforge
```

It finds `build/arcforge` on its own (`../arcforge`, `./arcforge`, the
cwd); pass `--root` if yours lives elsewhere. If `build/arcforge` is
missing, build it first: `make -C arcforge/c`.

Then open <http://127.0.0.1:8765>.

**Requirements:** Python 3 standard library only, and a built
`arcforge/build/arcforge`. Nothing else is installed, and no network
access is made.

## The asset JSON is the state

Every control edits one object; the preview, the diagnostics and the
JSON pane all derive from it. `Copy`, `Download` and `Save` hand back
exactly that object. There is no hidden second representation.

Rendering is **not** reimplemented here: each preview is a real
`arcforge render` of the document, so what you see is what the shipped
tool produces, including its outline post-pass, palette budget and
clipping rules. Diagnostics arrive with their `observed` / `expected` /
`suggestions`, and with a JSON Patch `fix` when the compiler supplies
one (the button only appears when `fix` is present).

## Security model

This is a localhost-only server that runs a subprocess, so the surface
is deliberately small:

| control | how |
|---|---|
| bind address | `127.0.0.1` only, never `0.0.0.0` |
| DNS rebinding | the `Host` header must be `127.0.0.1` or `localhost`, else 403 |
| cross-origin pages | a POST carrying an `Origin` that is not this server is refused (403), so a tab you have open cannot drive `/api/render` or `/api/save`. Requests with no `Origin` (curl, scripts) are allowed — they are not subject to a same-origin policy to bypass |
| file reads (`Open`, `Browse`) | every path is `realpath`'d and must resolve **inside** the arcforge root or `./composer_out/`; `/etc/passwd` and `../..`-style escapes are refused |
| file writes (`Save`) | `composer_out/<name>.json`, `name` restricted to `[A-Za-z0-9_.-]{1,64}` — no separators, no traversal |
| request size | bodies over 1 MiB are 413'd |
| the repo | read-only. Renders go to a temp directory deleted in a `finally`; nothing under `arcforge/registry`, `arcforge/tests` or `arcade1` is ever written |

Output lands in `./composer_out/` next to where you start it (gitignored).

## What it deliberately does not do

- **No second semantics.** It contains no rasterizer, no validator and
  no palette logic — only the shipped `build/arcforge`. If the CLI
  changes, this page changes with it rather than drifting from it.
- **It does not edit the library.** Saving always creates a file in
  `composer_out/`; installing an asset into `library_src/`, updating a
  golden, or touching the registry is a repo change and stays a repo
  change (arcforge `AGENTS.md` rules 3 and 4).
- **It does not invent schema fields.** Anything the page emits is
  validated by the compiler on every keystroke, so a field the compiler
  does not implement shows up as a diagnostic instead of silently
  existing.
- **`custom`, `extends` and `variants` are kept but not previewed.**
  They can name files outside what a preview may resolve, so they are
  stripped for rendering only and preserved verbatim in the JSON. The
  status line says when that happened.

## Known limits

- **Archetypes with no recipes** show *"No recipes for this archetype
  yet."* That is registry content, not a UI bug: `fighter_top` and
  `enemy_top` currently have zero recipes wired to them, so ships can be
  recoloured but not re-equipped here either.
- **Fix availability varies by diagnostic.** The compiler supplies a
  JSON Patch `fix` for 22 codes — `E_PARAM_RANGE`, `E_SIZE_RANGE`,
  `E_UNKNOWN_RAMP`, `E_SLOT_CONFLICT`, `E_EXTENDS_*`, `E_DUPLICATE_ID`
  and friends — usually "remove the offending key" or "replace it with
  the single close match". Others have none, so the button simply does
  not appear: `E_PARAM_ENUM` and `E_ARCHETYPE_EXPR` are two you will
  hit while editing, and both come back `fix: null`. (`E_PARAM_ENUM`
  still lists `suggestions` — a close ramp name — but the page will not
  apply a guess the compiler did not send.) The page never invents a
  fix.
- **`⟳ Reload library`** clears the cached registry listing — use it
  after editing `registry/` while the server is running.
- Preview frames come from a temp render at scale 1; `arcforge render`
  output on disk is unaffected.
