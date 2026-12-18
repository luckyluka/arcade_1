# spritegen: can a diffusion model make sprites for ArcForge? — findings

**Date:** 2026-12-18 · **HEAD:** `2acc117` · **Status:** delivered —
`spritegen/clean.py` rewritten, `clean_frames.py` palette fix, findings
committed; all generated art stays untracked (§6). · **Scope:** host-side
art tooling only. No machine behaviour, no registry install, no golden or
ROM touched.

The question this card answers: *before investing further, can spritegen
actually generate usable sprites?* Verdict: **yes, via the img2img path,
as "quantized-soft" art — not hand-crisp pixels.** Every number below is
measured; artifacts lived in `/tmp/opencode/k2s/` (ephemeral).

## 1. The catch: SD1.5 paints continuous tone, it does not place pixels

A 96² patch of a raw ship contains **3,702 distinct colours** (the
palette has 16); median horizontal colour-run length is **1 px**, with
**94 % of runs of length 1**. The raws are high-resolution soft
paintings *of* pixel art — the pixelart LoRA fakes the look at 512² but
never creates a grid. Any downscale therefore has no structure to
respect: BOX averaging mushes, NEAREST aliases.

## 2. Grid-snap + repaint does not work (recipe retracted)

The standard trick (downscale to 64 → NEAREST back to 512 → img2img at
low strength to repaint on-grid) was prototyped on the 4 a001 ship
raws. The input was perfectly blocky; the model destroyed it:

| stage | distinct colours @512 | median run | % runs = 1 px |
|---|---|---|---|
| blocky input (recipe steps 1–3) | ~1,000 | **8 px** | 0 % |
| model output, strength 0.40 | ~30,000 | **1 px** | 80–92 % |
| model output, strength 0.25 | 29,814 | **1 px** | 84 % |
| original raw (baseline) | 23,490 | 1 px | 97 % |

After downscale + quantize the recipe output was statistically and
visually interchangeable with the current pipeline (median runs 3–4 vs
4–5 — if anything worse). **SD1.5 + LCM + pixelart LoRA repaints
continuous tone at any strength**; crispness can only come from
post-processing (§4).

## 3. Keying: img2img-from-magenta is the only reliable background

* **text2img backgrounds are prompt-insensitive.** Batch 1 (8 seeds,
  plain prompt): 6/8 raws ≈ 0 % magenta (46 %, 39.6 %, then 0, 0, 0, 0,
  1.4 %, 14 %). A disciplined re-run (`sg_disc1`, 8 seeds, prompt
  explicitly demanding "solid flat magenta background, no scenery, no
  frame"): **again 6/8 ≈ 0 %** (72 %, 0×6, 13 %). Prompt engineering
  did not fix it.
* **img2img from a magenta canvas is reliable:** the a001/a070 init
  batches held **80–96 %** strict-key magenta across 8/8 outputs.
* **Subject drift at strength 0.55:** a001 → 4/4 recognisable ship
  variants; a070 → 0/4 (drifted to skull/mask glyphs). Mitigation:
  `--n 8` + human curation (`sheet.py`), lower strength, better init.
* **Frames/scene backgrounds cannot be post-hoc keyed** (the background
  does not reach the border): `tex_003` (scene), `tex_005` (frame),
  `dis_004` (red frame around a blue field — border median keys the
  frame, not the field). These are detectable: they clean to ≥95 %
  opaque, and `clean.py` now prints `WARN … background likely not
  keyed`. Discard or regenerate those raws.

## 4. `clean.py` rewrite — defects measured, fixes verified

Old pipeline defects (all measured, not adjectives):

1. **Strict global magenta key kept stray specks** → crop box spanned
   the whole canvas → the ship cleaned to **15 % opaque** (a tiny sprite
   lost in a full-frame box).
2. **BOX downscale** of continuous-tone raws → mush before quantize.
3. **`ModeFilter` ran after `convert("RGB")`** — PIL applies rank
   filters *per channel* on RGB, so it mixed channels and emitted
   colours **not in the palette**: outputs of a 16-colour quantize
   contained 21–25 distinct colours (e.g. `(255,119,83)` is in no
   palette). Fix: filter the quantized **P-mode** image (mode over
   palette indices), then convert. Verified: `tex_006` 23 → 8 colours,
   and isolated specks still removed (9 → 8).

New pipeline (deterministic: numpy/PIL only, stable tie-breaking; two
consecutive CLI runs are md5-identical):

* **key** = magenta-ish seeds (≤ 160) ∪ border pixels near the border
  median, grown through neighbours within a local step of 48 **or**
  within 160 of the border median (the global rule traverses *noisy*
  flat backgrounds — without it `dis_004`'s red field flooded only
  14 px deep), then main-component filter (largest + every component
  ≥ 5 % of it);
* **SEED_T = 160**, chosen by sweep: 120 left the magenta↔subject AA
  ring (blend distance ≈ 127) which quantized to red specks (ship0:
  5 → 2 red px at 160, no subject damage, pink knight unaffected at
  any T);
* **majority-colour downscale** (mode per target cell) instead of
  BOX: median flat run 4–5 → **6–7 px** at 64²;
* `--palette arcade16` quantizes to the `arcade_16.style.json` ramp
  tones; default remains `palette.png`;
* `WARN` when a sprite cleans to ≥ 95 % opaque (unkeyed background).

A/B over 20 raws (4 img2img ships + 8 batch-1 + 8 disciplined), old vs
new, at 64 px:

| | old | new |
|---|---|---|
| ship crop (a001) | 15 % opaque, 21–24 colours | **45–53 % opaque, 3–5 colours** |
| ship median run | 4–5 | **7–8** |
| `tex_004` (flat red bg) | 100 % opaque (unkeyed) | **35 %** |
| `tex_006` | 100 % opaque | **38 %** |
| `tex_002` (grey shadow puddle kept) | 100 % | **48 %** (puddle keyed) |
| palette overruns (>16 colours from a 16-colour palette) | 21–25 per sprite | **0 / 24** |
| unkeyed (scene/frame, now warned) | undetected | `tex_003`, `tex_005`, `dis_004` |

## 5. Palette decision

* **`arcade_16`** — ships map to 3–5 steel/blue/black tones and look
  native to the machine; recommended for anything entering the
  registry. Limitation: the pack has **no green and no purple**, so
  green subjects mangle (green knight → olive/brown, `tex_000`).
* **`palette.png` (PICO-8, 16 colours, verified by reading the
  palette)** — broader hue coverage for concept sheets, but off-brand
  for the machine.

Recommendation: `--palette arcade16` for registry-bound art,
`palette.png` for exploration. Both verified within-palette after the
ModeFilter fix.

## 6. Process gaps and repo decisions

* **`gen.py` is CUDA-nondeterministic** — same seed ≠ same pixels
  across runs/hardware. Never gate anything on generated output;
  `clean.py`/`sheet.py` are byte-deterministic (md5-verified).
* **LoRA provenance:** `spritegen/loras/pixelart.safetensors` origin is
  unrecorded — owner to confirm before any output derived from it is
  published. The LoRA itself is gitignored and not committed.
* **Gitignore decision:** all generated art stays out of the repo,
  consistent with the existing art-reference policy (`.gitignore`
  Firefly note): `spritegen/out/`, `spritegen/sprites/`,
  `spritegen/sheet.png` ignored; committed files are the five scripts,
  `constraints.txt`, `palette.png`, this note.
* Nothing here touches `make check`, the registry, goldens or ROMs.

## 7. The working recipe

```
prep.py <art.png>                    # RGBA render -> feet on magenta canvas, 512²
gen.py "<prompt>" --init <canvas> --strength 0.55 --n 8 --seed <s> --out <dir>
clean.py <dir> 64 --palette arcade16 # key + mode-downscale + quantize (WARNs on failures)
sheet.py <dir> 6                       # contact sheet for curation
```

Expect: reliable backgrounds, art that reads well at 64 px, palette-
native colour — and **"quantized soft" geometry**, not hand-placed
pixels (§1–§2: no post-processing trick tested here changes that).
Characters/enemies with no source art and img2img restyles of existing
ArcForge renders are the best fit; line-art → ship conversion remains
kid2ship's job.
