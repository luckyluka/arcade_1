# Output format (P0.5)

Normative. Every JSON document `tools/arcforge_ref.py` emits — stdout
reports, golden files, `atlas.json`, the sweep table — is written by the
reference implementation `dump_json()`. The C compiler (M4) must
reproduce every document **byte-for-byte**. The conformance vectors in
`tests/test_output_format.py` re-serialise real reports with an
independent writer written from *this* document and compare against the
tool's actual bytes, so spec, reference implementation and compiler all
meet in one place.

## Sinks

| sink | trailing newline |
|---|---|
| stdout reports (`validate`, `test`, `render`, `golden`, `lint`, `sweep`, `list`, `describe`) | exactly one (added by `print`) |
| MCP response messages (`arcforge mcp`, M5.2) | exactly one per message (written by the server) |
| `tests/golden/<id>.json` (written by `golden --update`) | exactly one, written into the file |
| `out/<id>/atlas.json` (written by `render`) | **none** |
| `out/sweep/<name>.table.json` (written by `sweep`) | exactly one, written into the file |

Not covered here: internal hash keys (frame-state dedup keys are
`json.dumps(..., sort_keys=True, separators=(",", ":"))` and never leave
the process) and the authoring scripts (`gen_assets.py`, `gen_ramps.py`,
`lib_add.py`), which are not the compiler.

## MCP transport (M5.2)

`arcforge mcp` serves JSON-RPC 2.0 over stdio: **one message per line**,
written with the compact writer (rule 7: `", "` between items, `": "`
between key and value), followed by exactly one `\n` and flushed per
message. Requests are read the same way (blank/whitespace-only lines are
ignored; EOF exits 0).

The transport frames, it never reformats:

* a `tools/call` result is
  `{"content":[{"type":"text","text":<the CLI's stdout bytes>}],"isError":<rc!=0>}`
  — `text` carries the command's stdout **verbatim** (the same bytes the
  CLI prints for the same arguments), so payload parity is the CLI's own
  parity, transitive to the oracle;
* error envelopes follow JSON-RPC (`-32700` parse, `-32600` invalid
  request, `-32601` method, `-32602` tool/arguments, `-32603` internal);
* the handshake is pinned: `protocolVersion "2025-06-18"`,
  `serverInfo {"name":"arcforge","version":"2.0"}`.

`tests/test_m52_mcp.py` pins the handshake bytes, the error matrix and
every payload against the CLI's stdout, plain and under the sanitizers.

### M5.2b: containment, limits, error text

Three additions, all pinned by `tests/test_m52b_mcp_safety.py`:

**`format: "path"` in `tools/list`.** A path-typed argument (the
`COMMANDS[]` table's `af_path_kind`, M5.2b) carries `"format": "path"`
immediately after its `"type"`:

```json
"asset": {"type": "string", "format": "path", "description": "path to the asset document"}
```

Marked: `validate.asset`, `render.asset`, `render.out`, `test.asset`,
`golden.asset`, `patch.asset`, `patch.patchfile`, `sweep.path`. Nothing
else carries the mark. The same flag is what drives the server's
containment check, so a new tool's path argument cannot be forgotten.

**`-32600 request line too long (limit 1 MiB)`.** A request line over
`AF_MCP_MAX_LINE` (1 MiB) is answered with `id: null` and that message;
the remainder of the line is discarded without being buffered and the
**next** line is served normally. A line with no trailing newline at
EOF behaves the same way. This is the only `-32600` message beyond
`invalid request`.

**The `text` of an `isError:true` result.** In order:

1. if the CLI produced stdout, those bytes verbatim (unchanged rule 8);
2. otherwise the **first line of the CLI's stderr** — where the CLI put
   the reason (`usage: arcforge validate ASSET.json`,
   `arcforge: golden: unreadable file`, …);
3. otherwise `command failed with exit code <rc>`.

Two server-generated refusals follow the same shape (they are the
`text` of an `isError:true` result, never an error envelope):

| when | text |
|---|---|
| a path argument resolves outside the MCP root | `path argument '<key>' resolves outside the MCP root: '<value>' (root: <root>) -- pass a path inside the root` |
| an input file is over the limit | `file argument '<key>' is too large: <path> is <n> bytes (limit 4 MiB)` |
| a derived write directory is outside the root | `cannot write <tool>'s output directory '<dir>': outside the MCP root (root: <root>)` |
| a tool's stdout is over the limit | `tool output too large: <n> bytes exceeds the 4 MiB limit -- narrow the request` |

Nothing is ever truncated: an over-limit file or output is refused, not
cut. The three limits are `AF_MCP_MAX_LINE` (1 MiB), `AF_MCP_MAX_FILE`
(4 MiB) and `AF_MCP_MAX_TEXT` (4 MiB), named together in `c/mcp.c` and
documented in [`AI_INTERFACE.md`](AI_INTERFACE.md).

## Writer rules

1. **Encoding.** Output is 7-bit ASCII. Every non-ASCII character is
   escaped (rule 4); no byte ≥ 0x80 is ever written.
2. **Key order.** Insertion order as emitted, by the code that built the
   object. Keys are never sorted.
3. **Layout.** Two spaces of indent per nesting level; `": "` between key
   and value; `,` followed by newline + indent between members and
   items; empty objects `{}` and empty arrays `[]` occupy a single line;
   no trailing comma; the root value starts at column 0.
4. **Strings** (Python's `ensure_ascii=True` escaping): `"` → `\"`,
   `\` → `\\`, backspace / tab / newline / formfeed / CR → `\b \t \n
   \f \r`, every other C0 control → `\u00xx`, every other non-ASCII
   character → `\uxxxx` — hex digits **lowercase**, astral characters as
   UTF-16 surrogate pairs (`😀` → `\ud83d\ude00`). `/` is not escaped.
   Object keys are escaped with the same rules.
5. **Integers, booleans, null.** Integers are decimal with an optional
   leading `-`, no leading zeros, no exponent, no `+`, no float suffix
   (arbitrary precision — Python ints never truncate). Booleans are
   `true` / `false` and null is `null`; they are recognised before the
   integer rule (`true` is not `1`).
6. **Floats: exactly four decimal digits, always.** Fixed-point
   notation (never an exponent), correctly rounded on the exact binary
   value with round-half-even — i.e. C's `printf("%.4f")`. Examples:
   `0.0` → `0.0000`, `0.5` → `0.5000`, `0.6904` → `0.6904`, `1.0` →
   `1.0000`, `-0.0` → `-0.0000`, `-1.23456` → `-1.2346`.
   The rule applies **everywhere a float reaches a report**: JSON number
   fields (assertion `observed` values, `E_TEST_FAILED` payloads) *and*
   numbers interpolated into message strings (`expected` bands such as
   `0.2000..0.7000`). The tool's `num4()` is the reference for text,
   `dump_json()` for numbers. Report floats are finite by construction
   (`round(x, 4)` of a bounded ratio, or document parameters); the
   non-finite tokens `NaN`, `Infinity`, `-Infinity` are **not JSON** and
   `load_json()` rejects them at read time with the same
   `JSONDecodeError` as malformed JSON — a report can therefore never
   contain them, and the C parser rejects them too. If one ever appears
   in a report, that is a bug, not a format decision.
7. **Message-embedded JSON fragments** (`_lit`, e.g. the
   `["int", "bool"]` inside `expected one of [...]`): the same rules
   with compact separators — `, ` between items, `": "` between key and
   value, no newlines (`dump_json(v, indent=None)`).
8. **Determinism.** The same object always produces the same bytes:
   no timestamps, no locale- or platform-dependent formatting, no
   dict-order dependence (objects are built with fixed insertion order).

## Example

A complete stdout report exactly as `validate` prints it (the last line
is followed by the single trailing newline from the sink rule):

```json
{
  "status": "FAIL",
  "asset": "hero.int_overflow",
  "stage": "validate",
  "diagnostics": [
    {
      "code": "E_INT_RANGE",
      "severity": "error",
      "path": "/metadata/spawn_count",
      "message": "integer 4294967296 is outside the valid range -2147483648..2147483647",
      "observed": 4294967296,
      "expected": "-2147483648..2147483647"
    }
  ]
}
```

## Conformance

`tests/test_output_format.py` (run by `make check`):

* an independent `writer()` derived from the rules above is checked
  against exact byte vectors — layout, empty containers, every escaping
  category, all integer/float rules, compact fragments;
* every real report the tool can emit — `validate` on every example and
  every negative fixture, `lint`, `list`, `describe` for each kind,
  `test`, `golden` — is captured, parsed, re-serialised with `writer()`
  and compared byte-for-byte (and must be pure ASCII);
* every checked-in golden file round-trips through `writer()`;
* the float-in-message rule is observed in a live `test` report
  (`"expected": "0.2000..0.7000"`);
* hygiene: every remaining `json.dumps` call in the tool is internal
  (`sort_keys=True`) or the writer's own string escaper, and the sink
  newline rules are pinned in the source.
