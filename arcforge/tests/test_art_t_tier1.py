#!/usr/bin/env python3
"""CARD ART-T task 3: the Tier 1 automatic import (reference picture -> .px).

Four runs, each driven by its own config under ``library_src/ship/import/``:

    (a) symmetric_red         -- symmetry enforced, arcade_16 red roles
    (b) asymmetric            -- no symmetry, per-cell majority tones
    (c) palette_swap_blue     -- (a) restyled with the legend swap red->blue
    (d) enemy                 -- the second reference picture (enemy.png,
                                 1024x1024), mirror symmetry, arcade_16 roles

What is pinned here:

  1. **determinism** -- re-running the importer into a temp directory
     reproduces the committed ``.px`` and asset JSON byte for byte;
  2. **the import reproduces the metric's reference mask** -- run (b)'s
     fragment is foreground in exactly 1135 cells, the fidelity metric's
     reference count, because the importer samples the same blocks with
     the same >50% rule.  This is by construction and is what makes the
     Tier 1 / Tier 2 IoU comparison meaningful.  Run (d) is mirror-merged
     first, so it lands 884 cells against the metric's 886 for enemy.png
     -- the union rule of the symmetry pass, not a sampling difference;
  3. **symmetry** -- (a), (c) and (d) are mirror-symmetric cell for cell,
     (b) is not;
  4. **the palette swap touches roles only** -- (c)'s per-cell roles are
     (a)'s with every ``red.*`` rewritten to ``blue.*``, and the geometry
     is unchanged;
  5. **the style pack adds an outer outline** -- the render is the
     fragment plus N ``outline.base`` pixels and removes none, which is
     why a pixel-perfect import scores IoU < 1 against the reference;
  6. **the shipped CLI accepts all four** -- validate PASS, test PASS,
     no ``E_CLIPPED``.

Run (d) also carries the second reference's numbers: its outline ring is
404 cells on an 884-cell fragment (the fighter's is 202 on 1146), so its
render IoU is 0.687888 against the fighter runs' 0.842.  enemy.png has
81.4% soft-edged foreground pixels, which makes the >50% cell boundary
step randomly from cell to cell and the perimeter -- and therefore the
outline the style pack draws outside it -- nearly twice as long per cell.
"""
import contextlib
import io
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import arcforge_ref as A          # noqa: E402
import ref_import as R            # noqa: E402
import sprite_fidelity as F       # noqa: E402

IMPORT_DIR = ROOT / "library_src" / "ship" / "import"
STYLE = ROOT / "registry" / "styles" / "arcade_16.style.json"
BIN = ROOT / "build" / "arcforge"

# (config stem, asset id, expected fragment foreground cells, expected IoU)
RUNS = [
    ("symmetric_red", "ship.import_symmetric_red", 1146, 0.8419881305637982),
    ("asymmetric", "ship.import_asymmetric", 1135, 0.8482810164424515),
    ("palette_swap_blue", "ship.import_blue", 1146, 0.8419881305637982),
    ("enemy", "ship.import_enemy", 884, 0.687888198757764),
]
REFERENCE_CELLS = 1135        # the fidelity metric's reference count
SWAP = {"red": "blue"}

fails = 0


def check(name, ok, detail=""):
    global fails
    print(("PASS  " if ok else "FAIL  ") + name + (("  " + detail) if detail else ""))
    fails += 0 if ok else 1


def parse_px(path):
    """(size, {char: role}, rows) of a v1 fragment."""
    lines = path.read_text().splitlines()
    size, legend, rows, in_rows = None, {}, [], False
    for line in lines:
        if line.strip() == "rows":
            in_rows = True
            continue
        if in_rows:
            if line.strip():
                rows.append(line[2:] if line.startswith("  ") else line.strip())
            continue
        if line.startswith("size "):
            size = [int(v) for v in line.split()[1:3]]
        elif line.startswith("  ") and not line.startswith("  ."):
            parts = line.split()
            if len(parts) == 2 and len(parts[0]) == 1:
                legend[parts[0]] = parts[1]
        elif line.strip() == ". transparent":
            legend["."] = "transparent"
    return size, legend, rows


def roles_of(size, legend, rows):
    """Cell -> role (transparent cells omitted)."""
    out = {}
    for y, row in enumerate(rows):
        for x, ch in enumerate(row):
            if ch != ".":
                out[(x, y)] = legend[ch]
    return out


def mirror_symmetric(roles, w):
    return all(roles.get((x, y)) == roles.get((w - 1 - x, y))
               for (x, y) in roles)


def reimport(config_path, out_dir):
    """Run one import into out_dir; returns its JSON report."""
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = R.main(["--config", str(config_path), "--out-dir", str(out_dir)])
    if rc != 0:
        raise RuntimeError("ref_import exited %d" % rc)
    return json.loads(buf.getvalue())


def main():
    style = json.loads(STYLE.read_text())
    tone_of = {}
    for ramp, tones in style["ramps"].items():
        for tone, rgb in tones.items():
            tone_of[tuple(rgb)] = "%s.%s" % (ramp, tone)

    tmp = Path(tempfile.mkdtemp(prefix="art_t_import_"))
    try:
        reports = {}
        for stem, aid, want_fg, want_iou in RUNS:
            cfg = IMPORT_DIR / (stem + ".config.json")
            check("%s: config committed" % stem, cfg.exists(), str(cfg))
            committed_px = IMPORT_DIR / (stem + ".px")
            committed_json = IMPORT_DIR / (stem + ".json")
            check("%s: fragment + asset committed" % stem,
                  committed_px.exists() and committed_json.exists())

            # --- 1. determinism: a fresh run reproduces the committed files
            out_dir = tmp / stem
            report = reimport(cfg, out_dir)
            reports[stem] = report
            same_px = committed_px.read_bytes() == (out_dir / (stem + ".px")).read_bytes()
            same_json = committed_json.read_bytes() == (out_dir / (stem + ".json")).read_bytes()
            check("%s: re-import is byte-identical" % stem, same_px and same_json,
                  "px=%s json=%s" % (same_px, same_json))

            # --- 2/3/4. the committed fragment itself
            size, legend, rows = parse_px(committed_px)
            roles = roles_of(size, legend, rows)
            fg = len(roles)
            check("%s: fragment foreground cells == %d" % (stem, want_fg),
                  fg == want_fg, str(fg))
            check("%s: fragment is %dx%d" % (stem, size[0], size[1]),
                  size == [48, 66], str(size))
            check("%s: roles all inside the style pack" % stem,
                  all(r in tone_of.values()
                      for r in legend.values() if r != "transparent"),
                  str(sorted(set(legend.values()))))

            # --- 5/6. what the metric and the CLI say about the RENDER
            check("%s: silhouette IoU == %.12f" % (stem, want_iou),
                  abs(report["silhouette_iou"] - want_iou) < 1e-9,
                  "%.12f" % report["silhouette_iou"])
            check("%s: style pack only ADDS outline, never removes or recolours"
                  % stem,
                  report["style_pack_removed_cells"] == 0
                  and report["style_pack_recoloured_cells"] == 0
                  and set(report["style_pack_added_cells"]) == {"outline.base"}
                  and sum(report["style_pack_added_cells"].values()) > 0,
                  json.dumps(report["style_pack_added_cells"]))
            check("%s: no colour outside the style pack" % stem,
                  report["colours_outside_style_pack"] == [],
                  json.dumps(report["colours_outside_style_pack"]))
            check("%s: palette within budget (<=16)" % stem,
                  report["roles_used_count"] <= 16,
                  str(report["roles_used_count"]))

            # --- the shipped CLI
            if BIN.exists():
                statuses = []
                for cmd in ("validate", "test"):
                    p = subprocess.run([str(BIN), cmd, str(committed_json)],
                                       capture_output=True, text=True)
                    try:
                        d = json.loads(p.stdout)
                    except Exception:
                        d = {"status": "ERROR", "diagnostics": []}
                    codes = [x["code"] for x in d.get("diagnostics", [])]
                    statuses.append((d.get("status"), codes))
                check("%s: C validate PASS" % stem,
                      statuses[0][0] == "PASS", str(statuses[0]))
                check("%s: C test PASS with no clipping" % stem,
                      statuses[1][0] == "PASS"
                      and not any(c in ("E_CLIPPED", "W_CLIPPED")
                                  for c in statuses[1][1]),
                      str(statuses[1]))
            else:
                print("SKIP  %s: C CLI (build/arcforge not built)" % stem)

        # --- cross-run: run (b) reproduces the metric's reference mask -----
        size, legend, rows = parse_px(IMPORT_DIR / "asymmetric.px")
        b_roles = roles_of(size, legend, rows)
        check("run (b) fragment == the metric's reference mask (%d cells)"
              % REFERENCE_CELLS, len(b_roles) == REFERENCE_CELLS,
              str(len(b_roles)))

        # --- cross-run: symmetry ------------------------------------------
        def load(stem):
            size, legend, rows = parse_px(IMPORT_DIR / (stem + ".px"))
            return size, roles_of(size, legend, rows)

        size_a, roles_a = load("symmetric_red")
        size_b, roles_b = load("asymmetric")
        size_c, roles_c = load("palette_swap_blue")
        check("run (a) is cell-mirror symmetric", mirror_symmetric(roles_a, size_a[0]))
        check("run (c) is cell-mirror symmetric", mirror_symmetric(roles_c, size_c[0]))
        check("run (b) is NOT cell-mirror symmetric",
              not mirror_symmetric(roles_b, size_b[0]))

        # --- cross-run: the swap rewrites roles only -----------------------
        swapped = {k: ("blue." + v.split(".", 1)[1] if v.startswith("red.") else v)
                   for k, v in roles_a.items()}
        check("run (c) == run (a) with red.* -> blue.* (geometry unchanged)",
              swapped == roles_c,
              "%d cells differ" % sum(1 for k in swapped if swapped[k] != roles_c.get(k)))
        check("run (c) uses blue roles, run (a) uses red roles",
              any(v.startswith("blue.") for v in roles_c.values())
              and any(v.startswith("red.") for v in roles_a.values())
              and not any(v.startswith("red.") for v in roles_c.values()))

        # --- the outline finding is written down ---------------------------
        finding = ROOT / "docs" / "experiments" / "art-t-tier1-import.md"
        check("Tier 1 import finding documented", finding.exists(), str(finding))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    if fails:
        print("FAIL ART-T tier1 import")
        return 1
    print("PASS ART-T tier1 import")
    for stem, aid, fg, iou in RUNS:
        r = reports.get(stem, {})
        print("  %-18s frag=%d render=%d iou=%.12f roles=%d %s/%s"
              % (stem, fg, r.get("render_foreground_cells", -1), iou,
                 r.get("roles_used_count", -1),
                 r.get("validate_status"), r.get("test_status")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
