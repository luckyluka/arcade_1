# ArcForge: the C `preview.png` had its rows shifted by one

**Date:** 2026-11-29 · **Milestone:** ArcForge M4.3 (CLI parity) · **Status:** fixed, differential added

## What happened

M4.2 parity compared *stdout* (the frame hashes) and left PNG **bytes**
explicitly out of scope — the bundled writer emits zlib `stored` blocks,
so its output is legitimately much larger than `zlib.compress(raw, 9)`.
Nobody had compared the *decoded pixels*, which is the thing a person
actually looks at (`make render`, then `out/<id>/preview.png`).

The M4.3 differential harness decodes every PNG both tools write
(signature → chunk CRCs → IHDR → IDAT → unfilter → RGBA) and compares
dimensions + pixels. That caught a real content bug:

```
render out/ [examples/hero.iron_knight.json] hero.iron_knight/preview.png:
  dims (1024, 1024) vs (1024, 1024), pixels equal=False
  346432 of 1048576 pixels differ
```

Cell-by-cell labelling (scale every frame to its preview cell and match
it against the cells of both images) gave the shape of it:

| row | oracle (`allrows`) | C before the fix |
|---|---|---|
| 0 | `base` | `idle` ← first animation |
| 1 | `idle` | `walk` |
| 2 | `walk` | `attack` |
| 3 | `attack` | empty backdrop |

The C preview was missing the base row: the first animation row had
overwritten it and the last row was left as backdrop.

## Root cause

`c/cmd.c`, the preview builder of `af_cmd_render`. Animation group `g`
runs `1 .. ng-1` (group 0 is the base frame), but the destination row
was computed as `g - 1`:

```c
dst = ((((int64_t)(g - 1)) * H + y) * pw + (int64_t)idx * W) * 4;
```

`g - 1` is correct for `spritesheet.png` (the sheet has **no** base row —
the oracle's `rows` excludes `base`), which is why the sheet and
`atlas.json` were right and only `preview.png` was wrong. The preview
*does* include the base row (the oracle's `allrows = [("base", ...)] +
rows`), so the correct row is `g`.

## Fix

```c
dst = ((((int64_t)g) * H + y) * pw + (int64_t)idx * W) * 4;
```

with the comment recording why the two loops differ.

## Verification

* `tests/test_m43_parity.py` now decodes every `out/` PNG for all 49
  corpus renders (plus the fuzz assets) and requires equal dimensions and
  **identical pixels** — file sets and `*.json` bytes are compared
  byte-for-byte, PNG bytes are not (they are allowed to differ).
* `render --scale 1` additionally decodes to 189/189 golden frame hashes.
* Two-run determinism now also requires `out/` byte-identical **including
  PNG bytes** (the C writer is deterministic).

## Lesson

"PNG bytes are not compared" must not turn into "PNG content is not
compared". Framing is exempt; pixels are not. Any future writer change
should be covered by a decode-and-compare, not by an eyeball on one file.
