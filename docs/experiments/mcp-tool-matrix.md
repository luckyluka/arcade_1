# REVIEW-1 item 6: MCP coverage matrix — 9 tools × arguments × checks

**Card:** REVIEW-1 item 6 — report only, 2026-12-05. Nothing changed:
this is the read-only matrix the card asks for, built from the two MCP
test files, the C server's tool table, and the docs.

**Scope confirmation: stdio, local only.** `c/mcp.c` contains no
`socket`/`bind`/`listen`/`connect`/`getenv` call — only `dup`/`dup2`/
`fileno` plumbing over stdin/stdout. The only flag is `--root DIR`.
`docs/AI_INTERFACE.md` §"stdio, local only" matches the code.

## 1. The nine tools and their arguments

Pinned byte-for-byte by `test_m52_mcp.py` §3 (`tools/list` result) and
re-checked by `test_m52b_mcp_safety.py` §3 (`len(tools) == 9`). `gen`
and `mcp` are `is_tool = 0` in `c/mcp.c` — calling them is `-32602
unknown tool`.

| tool | arguments (path-typed marked `format: path`) | required |
|---|---|---|
| `validate` | `asset` *(path)* | asset |
| `render` | `asset` *(path)*, `out` *(path, default `out`)*, `scale` (integer, default 8) | asset |
| `test` | `asset` *(path)* | asset |
| `golden` | `asset` *(path)*, `update` (boolean) | asset |
| `patch` | `asset` *(path)*, `patchfile` *(path)* | asset, patchfile |
| `lint` | *(none)* | — |
| `sweep` | `path` *(path)* | path |
| `list` | `kind` (enum: archetypes/recipes/styles) | — |
| `describe` | `kind` (enum: recipe/archetype/style), `name` (string) | kind, name |

Every schema carries `additionalProperties: false`; every path argument
carries `format: "path"` immediately after its type — that mark is what
the containment check reads (m52b §3 asserts both directions: every path
argument marked, no non-path argument marked).

## 2. Tool × argument × check matrix

Cells: **V** = fixed success/failure vector in m52 §4 (payload == CLI
stdout, and C == oracle except lint, whose oracle leg is pinned by m43
§2); **E** = escape refused with the model-facing reason in m52b §4;
**S** = size-limit vector in m52b §6; **U** = usage/empty-stdout → first
stderr line in m52 §3/§4.

| tool | arg | vectors (m52 §4) | escape (m52b §4) | size (§6) | usage (§3/§4) |
|---|---|---|---|---|---|
| validate | `asset` | V: ok, fail | E: absolute `/etc/passwd`, `../`, symlink dir, symlink file, not-yet-existing target | S: 4 MiB file | U: `{}` → `usage: arcforge validate ASSET.json` |
| render | `asset` | V: render, render+scale | (via `out` row: asset in-root) | — | U: `{}` |
| render | `out` | V: `out/m52a`, `out/m52b` | E: `../m52b_outside/render_esc` (also m52b §10: `--root` sweep/golden derived dirs refused) | S: 4 MiB output (`bigout.json` → `tool output too large`) | — |
| render | `scale` | V: `scale: 2` | — (not path-typed) | — | type check: `scale: "2"` → `-32602 invalid type` (m52 §3) |
| test | `asset` | V: test | E: `../…/t.json` | — | — |
| golden | `asset` | V: ok, `--update`, absent file | E: `../…/g.json` (with `update: true`) | — | — |
| golden | `update` | V: true/false | — | — | — |
| patch | `asset` | V: ok, fail | (in-root positive control m52b §5) | — | U: missing patchfile |
| patch | `patchfile` | V: ok, fail | E: `../…/p.patch.json` | S: 4 MiB file (`big_patch.json`) | — |
| lint | — | V: lint (C-only leg; oracle parity pinned by m43 §2) | — | — | — |
| sweep | `path` | V: sized archetype | E: `../…/sw.archetype.json` | — | — |
| list | `kind` | V: default, `recipes`, `bogus` (enum refusal) | — | — | — |
| describe | `kind`,`name` | V: recipe energy_sword | — | — | U: missing `name` |

`S`-rows are exercised in one session (m52b §6) with a valid `list`
call afterwards proving the server still serves; the same session under
`ASAN_OPTIONS=detect_leaks=1` must be byte-identical.

## 3. Cross-cutting checks (both files)

| check | where | what is pinned |
|---|---|---|
| handshake | m52 §3 | `initialize` result bytes (`protocolVersion 2025-06-18`, `serverInfo arcforge/2.0`), `tools/list` bytes, null/string id echo |
| JSON-RPC error contract | m52 §3 | `-32700` parse, `-32600` invalid request (missing method, array), `-32601` unknown method, `-32602` unknown tool / not-a-tool (`mcp`) / unknown argument / mistyped argument / non-object params / no params |
| payload rule | m52 §4/§5 | payload == CLI stdout whenever stdout non-empty; empty stdout → first stderr line, `isError: rc != 0`; run twice byte-identical; SAN session byte-identical, no ASan/UBSan output |
| path containment | m52b §4/§5/§10 | 10 escape vectors refused, **nothing written outside the root** (stray scan), positive control inside root == CLI bytes; `--root` valid/missing/not-a-dir/usage; absolute-inside OK, relative refused |
| size limits | m52b §6/§7 | `AF_MCP_MAX_FILE` 4 MiB (asset, patchfile), `AF_MCP_MAX_TEXT` 4 MiB output, `AF_MCP_MAX_LINE` 1 MiB request line; 50 MB line answered; no-newline-at-EOF still answered |
| hostile input | m52b §8 | garbled, truncated, batched (two requests one write), blank/whitespace lines |
| error text | m52b §9 | every refusal is real model-facing text, not empty (the M5.2b rule-3 wording) |
| memory | m52b §11 | 50 MB line under `ulimit -v 256 MB`: no abort, still serving |
| hygiene | m52 §6, m52b §12 | real `tests/golden`+`tests/roms` untouched; sandbox golden count 37 (repinned by the interaction fix, `cloudfall-count-pins.md`); no stray files; scratch under `/tmp/opencode` |

## 4. Honest gaps (reported, not fixed)

- `lint` has no C-vs-oracle leg *in m52* (its oracle run costs ~17 s);
  parity is pinned in m43 §2 instead — the coverage exists, just
  elsewhere. The matrix's `V` for lint is payload-vs-CLI only.
- `scale` is type-checked but no vector pins a *range* refusal for it
  (MCP passes it straight to the CLI, where the CLI's own contract
  applies — covered by m43 argv cases, not by m52).
- `list`'s `kind` enum refusal and `describe`'s missing-`name` are
  covered; `describe` with an unknown *name* has no MCP-specific vector
  (CLI behavior is corpus-covered by m43).
- Coverage of `gen`/`mcp` as *non-tools* is negative-coverage only
  (`-32602 unknown tool`), which is the intended contract.

Evidence: `arcforge make check` ALL GREEN rc=0 (both MCP files among the
127 PASS), 2026-12-05; source reads of `tests/test_m52_mcp.py`,
`tests/test_m52b_mcp_safety.py`, `c/mcp.c`.
