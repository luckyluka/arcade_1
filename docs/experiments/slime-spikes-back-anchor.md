# slime_spikes: the teeth render, they just never leave the silhouette

Finding opened by **CARD M5.2b §6a** (MCP hardening): the card's premise
said *"`slime_walker` + `slime_spikes` (count 3) shows no spikes in the
base frame"* — investigate: recipe bug vs oracle divergence vs
frame-specific. Verdict up front: **none of the three.** The spikes are
rendered, by both tools, in every frame; they are invisible because the
recipe's polygons land *inside* the body at `slime_walker`'s `back`
anchor, filled with the body's own highlight colour. This is a
recipe/archetype geometry mismatch — an OPEN item for a human (rule 5,
recipe design), not a tool bug, and not fixable in this card (rule 10).

## Recreation

```json
{
  "arcforge": "2.0",
  "asset": { "id": "tt.slime_spikes", "type": "character", "version": "2.0.0" },
  "target": { "profile": "arcade1-draft", "canvas": [20, 16] },
  "style_pack": "arcade_16",
  "archetype": { "name": "slime_walker", "params": { "body_ramp": "gold" } },
  "features": [ { "recipe": "slime_spikes", "params": { "count": 3 } } ]
}
```

Canvas must be `[20, 16]` — `[32, 32]` fails validate with
`E_CANVAS_UNSUPPORTED` (slime_walker supports exactly one canvas). With
`[20, 16]` both `validate` and `render` PASS.

## Measurements

**1. Not a C/rule-8 bug.** The C tool and the Python oracle render the
same asset; the *decoded pixels* of both `base.png` are byte-identical
(sha256 of the decoded RGBA buffer `5b03726532d47518`, 20×16×4). The
file bytes differ (zlib framing), pixels do not. Rule 8 holds.

**2. The spikes are in the base frame — and in every frame.** Against a
baseline that is byte-identical except `features: []`:

| frame | changed pixels |
|---|---|
| `base.png` | **10** |
| `idle_0.png` (with `animations: {idle: {template: "idle"}}`) | **10** |
| `idle_1.png` | **10** |

Colour histogram of `base.png` (baseline → with-spikes):

| colour | baseline | with spikes |
|---|---|---|
| transparent | 144 | 143 |
| `#e6aa28` (body) | 106 | 98 |
| `#ffe682` (highlight) | 6 | **15** |
| `#18141c` / `#8c6014` | 40 / 24 | 40 / 24 |

So the teeth *are* drawn: `count: 3` → three teeth, nine of the ten
changed pixels turn body pixels into `#ffe682`, and exactly **one**
pixel (`x=2, y=6`) pokes outside the silhouette (transparent → outline
colour). Changed pixels: `y=6 → x {2,3,11,12}`, `y=7 → x
{3,4,7,8,11,12}`.

**3. Why they don't read as spikes.** The baseline silhouette spans
`x 1..18, y 2..14` of the 20×16 canvas. The teeth sit at `y 6..7`,
`x 2..12` — 9 of 10 pixels are **inside** the body, painted with
`$body_ramp.light` = `#ffe682`, the *same* fill as the archetype's
highlight rects (the 6-pixel highlight at `x 6..8, y 5..6`). Three of
the tooth pixels (`(3,6) (11,6) (12,6)`) land next to that highlight in
the identical colour. A viewer sees the body's highlight, not a spike.

Geometry, in anchor coordinates: `slime_walker.anchors.back` is
`[10, 9]` — the **centre** of the 20×16 body. The recipe's four
polygons span `x -7..7, y -5..-1`, i.e. canvas `x 3..17, y 4..8`, all
within the silhouette. Compare the other `requires_anchors: ["back"]`
recipes, whose polygons reach outside their body:

| recipe | points (anchor-relative) |
|---|---|
| `slime_spikes` | x −7..7, y −5..**−1** (upward, from body centre) |
| `cape_short` | x −12..12, y −1..**3** (hangs below the shoulder anchor) |
| `cape_torn` | x −13..13, y −1..**3** |

`slime_spikes` is the outlier: it assumes a `back` anchor on the
silhouette edge (where a humanoid's shoulder anchor sits), but
`slime_walker` puts `back` at the body's centre, so the "back gear"
draws over the body itself.

**4. Frames were never the issue.** With animations bound, `base`,
`idle_0` and `idle_1` each differ from their no-feature baseline by
exactly 10 pixels — the spikes move with the body and stay inside it in
every frame. The spritesheet differs by 20 pixels (2 frames × 10).

## Verdict

* **Not a C bug** — C and Python produce identical pixels (rule 8
  green).
* **Not frame-scoped** — present in the base frame and in every
  animation frame, 10 pixels each.
* **Not an oracle divergence** — both tools draw the same thing.
* **It is a recipe/archetype geometry mismatch**: `slime_spikes` draws
  inside the silhouette at `slime_walker`'s centre-body `back` anchor,
  in the body's highlight colour. Related note already filed by M5.3's
  by-hand run (`docs/experiments/m53-vision-loop.md`): *"slime_spikes
  fills `$body_ramp.light`, the same fill as the archetype's highlight
  rects"* — this write-up adds the other half: the polygons never leave
  the body either.

## OPEN item (out of M5.2b scope)

Three candidate fixes, all **data, not tool code** — none is the
"few lines in both tools" the card allows, and all three change rendered
pixels (arcforge AGENTS rule 3 + rule 5: recipe design, human review):

1. move `slime_walker.anchors.back` onto the silhouette edge (e.g.
   `[10, 4]`-ish top-of-body), or
2. redraw `slime_spikes` geometry to reach outside the body (follow the
   `cape_*` extent), or
3. change the fill off `$body_ramp.light` so the teeth read against the
   body.

Checked before filing: **no example, test, golden or ROM references
`slime_spikes`** (`grep -r slime_spikes examples/ tests/ docs/` → only
`LIBRARY.md`/`ROADMAP.md` registry listings), so a fix would move no
golden hash today — but it would change `describe recipe slime_spikes`
bytes and any future asset that uses the recipe. That is a registry
card, not an MCP-hardening card; recorded here so the next registry pass
picks it up.
