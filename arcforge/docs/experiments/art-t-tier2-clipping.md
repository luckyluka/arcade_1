# ART-T: fighter_top clips 2 pixels in idle frame 2 (the flame tip)

Card: **ART-T** task 2 ("no clipping at the 48x66 cell").  Root `AGENTS.md`
rule 7: the measurement contradicts the card's blanket premise, so it is
recorded rather than papered over.

## What the card says

> no clipping at the 48x66 cell (check that the outline is not cut at the
> cell edges; the assistant already shifted the art by 1 px for this)

## What the tools say

```
$ ./build/arcforge validate library_src/ship/example_ship.json   -> PASS
$ ./build/arcforge test    library_src/ship/example_ship.json   -> FAIL
  E_CLIPPED /animations/idle/2  "2 pixel(s) fall outside the canvas and
  clip_policy is 'error'"   observed 2, expected 0
```

`target.clip_policy` defaults to `error` (docs/LANGUAGE.md §asset), so any
clipped pixel is an error-level diagnostic.

### Which frame, which pixels

Rendering each idle frame on its own (archetype animation template,
one frame at a time, oracle `run_tests`):

| idle frame | flame offset | clipped px |
|---|---|---|
| 0 | `{}` | 0 |
| 1 | `flame [0, 1]` | 0 |
| **2** | **`flame [0, 2]`** | **2** |
| 3 | `flame [0, 1]` | 0 |

The `flame` part's outer polygon has its bottom vertex at `(24, 65)` --
exactly the last row of the 66-row canvas (rows 0..65).  Frame 2 shifts
the flame down by 2, so the tip lands on rows 66 and 67: **2 pixels
outside the canvas**, rasterised and then clipped.  Frames 1 and 3 shift
by 1; their tip lands on row 66 but the rasteriser's fill produces no
pixel there, so they report 0.

### The outline itself is NOT cut (the card's specific claim holds)

Every rendered pixel that touches the cell boundary, in `base` and in
`idle[0]`, is `outline.base` (24, 20, 28):

| edge | cells | colour |
|---|---|---|
| top (row 0), nose | (23,0), (24,0) | outline.base |
| right (col 47), wingtip | (47,44) .. (47,51) | outline.base |
| bottom (row 65), flame tip | (23,65), (24,65) | outline.base |

12 boundary pixels, 12 outline pixels.  The silhouette's outline reaches
every cell edge *complete* -- the art is flush with the canvas (nose at
row 0, wingtip at column 47, flame at row 65) but nothing of the static
outline is truncated.  That is what "the assistant already shifted the
art by 1 px" bought.

So the card is right about the outline and wrong about the blanket
"no clipping": the animated flame overshoots in 1 of 4 frames.

## Options for the owner (not decided here -- art is the owner's call)

1. move the flame's bottom vertex up 2 px (`[24, 65]` -> `[24, 63]`),
   keeping the `[0, 2]` flicker amplitude;
2. cap the flicker amplitude at `[0, 1]` (frames 1 and 3 already use it);
3. set `target.clip_policy` to `warn` on the four example assets, so the
   flame overshoot warns instead of erroring.

Option 1 changes the rendered flame (and therefore any golden hash taken
of it); option 2 changes the animation; option 3 changes no pixels at
all.  This card did **not** apply any of them: `library_src/` assets are
supplied inputs, the card forbids accept/reject decisions on art, and
goldens for these assets are new in this card, so nothing else in the
repo depends on the current pixels.

## Scope note

`make check` is unaffected: `tests/run_tests.py` globs `examples/*.json`,
not `library_src/`, so no gate runs `arcforge test` on these four assets.
The failure only appears when the block gate is run on them by hand --
which is exactly what task 2 asks for.
