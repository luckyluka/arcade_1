# REVIEW-1 item 8: cleanup inventory (proposals — nothing deleted)

**Card:** REVIEW-1 item 8 — inventory + proposals only, 2026-12-05.
No file was deleted, moved or rewritten for this note (the one doc-link
fix shipped with it is called out in §5).

## 1. PNG size: C writes stored DEFLATE blocks — 273× larger than needed

**Finding.** `arcforge/c/png.c` emits *stored* (uncompressed) DEFLATE
blocks by design (`zlib_store()`, one stored block per 65,535 B); the
oracle uses `zlib.compress(raw, 9)`. Decoded pixels are byte-identical
(verified this card on `hero.knight.big` `base.png` and
`spritesheet.png` — same raw scanlines, different file bytes), which is
all rule 8 and KNOWN 24 compare.

**Measured on one `render examples/hero.knight.json` tree:**

| artifact | C (stored) | oracle (zlib-9) | ratio |
|---|---:|---:|---:|
| whole tree | 29,019,943 B | 106,066 B | **273×** |
| `preview.png` (per variant) | 12,278,491 B | 34,408 B | 357× |
| `spritesheet.png` | 160,103 B | 1,902 B | 84× |
| frame PNGs (`attack_0` …) | 5,433 B | ~310 B | 17.5× |

**Proposal (owner call):** hand-roll a *fixed-Huffman* DEFLATE writer in
`c/png.c`. Constraints and safety:

- **No external libraries** (M4 contract: host cc, C11) — so no `zlib`
  link; a fixed-Huffman encoder is a small, well-bounded addition
  (~100-200 LOC: literal/length + distance Huffman tables with fixed
  codes, block flush at 65,535 B, existing Adler-32 stays).
- **No parity impact.** Nothing compares PNG *bytes* across
  implementations: rule 8, all render differentials and the 189 golden
  frame hashes use **decoded** pixels; m43's byte-identical checks are
  C-run-vs-C-run (a deterministic writer stays deterministic); KNOWN 24
  already records that bytes differ.
- **Benefit:** previews shrink 357× (12 MB → ~35 KB), the render tree
  273×; less disk in `out/`, faster copies. Incompressible pixel noise
  still dominates some frames — expect 5-20× not 300× on frame-sized
  files.
- This is a **machine-code change in `c/png.c`** → needs the full gate +
  golden discipline consideration (goldens don't cover PNG bytes, so no
  golden should move — verify at implementation time).

## 2. `staging/` vs `output/registry/` vs `registry/` — byte-identical triples

`ranger`, `warrior`, `wizard` archetypes exist as **three
byte-identical tracked copies** (`cmp` verified all three pairs this
card). **Not dead files:**

- `output/` is `tools/lib_add.py`'s *deliverable* copy by design (its
  docstring: "copied into registry/ … and into output/ (the
  deliverable)"), and `output/accepted.txt` is its acceptance ledger.
- `staging/` is the documented rig workflow (`HUMAN_GUIDE.md`,
  `RIG.md`: edit in `staging/`, `rig_build.py`, then `--accept`).
- `registry/` is what lint/render consume.

LIBRARY.md already records "L0 proposes no merge or deletion … owner-
controlled output". **No action proposed**; if the owner wants one copy
fewer, the candidate is `output/registry/` (the ledger `accepted.txt`
could carry a hash instead) — that is a tooling change to `lib_add.py`,
not a delete-this-file cleanup.

## 3. `arcforge/out/` leftovers

`arcforge/.gitignore:1` ignores `out/`. Observed across this card's gate
runs: **fluctuates between empty and ~152 KB** after `make check`
(`out/sweep/` contact sheets + tables, 4 files at last count) — the
exact end state depends on which test wrote last. A mid-run
content-fuzz measurement from CLEANUP-1 reached **~29 MB**. Never
tracked, never a gate input except as freshly-generated output. **No
action** beyond the optional `rm -rf arcforge/out` if disk matters.

## 4. Dead-file sweep

- **`arcforge/GUIDELINE.md` — the one genuine hit.** 950 lines,
  tracked since `d77580c` ("art stuff", 2026-11-14), **referenced by
  nothing**: no test, tool, doc, README or Makefile mention (case-
  insensitive search, self excluded). It is an early "Visual Vocabulary
  and Deterministic Rendering Direction" essay whose subject matter is
  now covered by `docs/LANGUAGE.md`, `docs/RECIPES.md`,
  `docs/HUMAN_GUIDE.md` and `docs/SKILL.md`. **Proposal: owner decides**
  — delete, or move to `docs/archive/` with a one-line pointer. Nothing
  reads it, so either is gate-safe; this card did neither (it is
  tracked content from an earlier card).
- All six `tools/*.py` are referenced (`gen_assets` 9 refs, `rig_build`
  5, `lib_add` 3, `gen_trig_table` 3, `preview_animation` 1,
  `gen_ramps` 1) — **no dead tools**.
- `docs/{ARCFORGE_ANALYSIS,DECISIONS,LIBRARY}.md` are all indexed by
  `README.md`; `known_table.py` is imported by five tests — **no other
  dead files**.
- `build/` (gate sandboxes `mcp_sb`, `*_sb`) is gitignored
  (`arcforge/.gitignore:2`) — disposable by construction.

## 5. Shipped with this note: one doc-link fix

`arcforge/docs/LIBRARY.md` ("Staging and acceptance state") linked
`[…](/home/luka/Documents/arcade1/arcforge/output/accepted.txt)` — an
absolute, machine-specific path, and the only such link in the whole
repository (grep-verified). Fixed to the relative
`../output/accepted.txt` in the same commit (target file exists,
tracked, 55 B, unchanged). A full relative-link sweep of all arcforge
docs afterwards (`docs/*.md`, `README.md`, `GUIDELINE.md`): **0 broken
links**. Everything else in this inventory is a proposal.

*Prepared as REVIEW-1 item 8. No golden, ROM, test or recipe changed.*
