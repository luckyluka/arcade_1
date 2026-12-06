#!/usr/bin/env python3
"""CARD ART-T task 1: the silhouette fidelity metric.

Three things are pinned here:
  1. the metric's arithmetic on synthetic masks (identical -> 1.0,
     disjoint -> 0.0, empty vs empty -> 1.0);
  2. the card's hand-measured baseline for fighter_top red at 48x66 --
     render 1297 and reference 1135 cells reproduce EXACTLY; the IoU
     does not (see below);
  3. that the deviation from the card's IoU 0.871 is written down in
     docs/experiments/art-t-fidelity-baseline.md (rule 8: findings are
     deliverables).

On the IoU: the card states IoU = 0.871 with ref 1135 / render 1297.
The render count and the reference count both reproduce exactly, but
the overlap does not: this procedure gives intersection 1117 / union
1315 = 0.84943, i.e. 0.0206 below the card's number.  A sweep over the
block conventions the card leaves open (7 edge rules x 4 anchor styles x
2 majority rules x grid origins +-6 cells, on the committed 512x512
picture and on a 2x upscale of it) never produces ref=1135 together
with IoU >= 0.866; ref=1135 tops out at IoU 0.8593 and IoU 0.871 only
occurs at grid origins ~6 cells away from the natural anchor, always
with ref in {1141, 1154, 1210}.  The card's own premise (a 1024x1024
reference; the committed file is 512x512, PNG IHDR) is the explanation
the card allows for.  The numbers below are pinned as measured.
"""
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import arcforge_ref as A          # noqa: E402
import sprite_fidelity as F       # noqa: E402

REF = ROOT / "library_src" / "ship" / "fighter_red_ref.png"
XFORM = ROOT / "library_src" / "ship" / "fighter_red_ref.transform.json"
ASSET = ROOT / "library_src" / "ship" / "example_ship.json"
STYLE = ROOT / "registry" / "styles" / "arcade_16.style.json"
FINDING = ROOT / "docs" / "experiments" / "art-t-fidelity-baseline.md"
OUT = ROOT / "out" / "art_t"
BIN = ROOT / "build" / "arcforge"

# The card's hand-measured baseline for fighter_top red at 48x66.
BASE_RENDER_CELLS = 1297
BASE_REF_CELLS = 1135
BASE_INTERSECTION = 1117
BASE_UNION = 1315
BASE_IOU = 1117 / 1315          # 0.8494296577946768, as measured
CARD_IOU = 0.871                # the card's number, NOT reproduced

EXPECTED_TONES = [
    "gold.base", "gold.light", "outline.base",
    "red.base", "red.light", "red.shadow",
    "steel.base", "steel.light", "steel.shadow",
]

fails = 0


def check(name, ok, detail=""):
    global fails
    print(("PASS  " if ok else "FAIL  ") + name + (("  " + detail) if detail else ""))
    fails += 0 if ok else 1


def render_base_oracle(asset_path, out_dir):
    """Render asset_path with the Python oracle and return (asset id, base.png)."""
    reg = A.load_registry()
    docs, xdiags, base = A.load_asset_docs(asset_path)
    if xdiags or not docs:
        raise RuntimeError("load failed: %s" % [d["code"] for d in xdiags])
    aid, doc, pfx = docs[0]
    diags, ir = A.compile_asset(doc, reg, base)
    if ir is None:
        raise RuntimeError("compile failed: %s"
                           % [d["code"] for d in diags if d["severity"] == "error"])
    renders = A.render_all(ir)
    out_dir.mkdir(parents=True, exist_ok=True)
    base_png = out_dir / "base.png"
    base_png.write_bytes(A.png_bytes(ir["W"], ir["H"], renders["base"][0]["rgba"]))
    return aid, base_png


def main():
    # --- 1. arithmetic on synthetic masks --------------------------------
    m = [1, 0, 1, 1, 0]
    v, i, u = F.silhouette_iou(m, list(m))
    check("identical masks -> IoU 1.0", v == 1.0 and i == 3 and u == 3,
          "iou=%r inter=%d union=%d" % (v, i, u))
    v, i, u = F.silhouette_iou([], [])
    check("empty masks -> IoU 1.0", v == 1.0 and i == 0 and u == 0,
          "iou=%r" % v)
    v, i, u = F.silhouette_iou([1, 1, 0, 0], [0, 0, 1, 1])
    check("disjoint masks -> IoU 0.0", v == 0.0 and i == 0 and u == 4,
          "iou=%r inter=%d union=%d" % (v, i, u))
    v, i, u = F.silhouette_iou([1, 1, 0, 0], [1, 0, 1, 0])
    check("partial overlap -> IoU 1/3", abs(v - 1 / 3) < 1e-12 and i == 1 and u == 3,
          "iou=%r" % v)

    # --- 2. the pinned baseline ------------------------------------------
    out_dir = OUT / "oracle"
    if out_dir.exists():
        shutil.rmtree(out_dir)
    aid, base_png = render_base_oracle(ASSET, out_dir)
    report = F.measure(REF, XFORM, base_png, STYLE)
    masks = report["masks"]
    check("baseline asset id", aid == "ship.fighter_red", aid)
    check("baseline render cells == %d" % BASE_RENDER_CELLS,
          masks["render_cells"] == BASE_RENDER_CELLS, str(masks["render_cells"]))
    check("baseline reference cells == %d" % BASE_REF_CELLS,
          masks["reference_cells"] == BASE_REF_CELLS, str(masks["reference_cells"]))
    check("baseline intersection/union == %d/%d" % (BASE_INTERSECTION, BASE_UNION),
          masks["intersection"] == BASE_INTERSECTION and masks["union"] == BASE_UNION,
          "%d/%d" % (masks["intersection"], masks["union"]))
    check("baseline IoU == %d/%d" % (BASE_INTERSECTION, BASE_UNION),
          abs(report["silhouette_iou"] - BASE_IOU) < 1e-12,
          "%.12f" % report["silhouette_iou"])
    check("baseline distinct opaque colours == 9",
          report["render"]["distinct_opaque_colours"] == 9,
          str(report["render"]["distinct_opaque_colours"]))
    check("baseline ramp tones used",
          report["render"]["ramp_tones_used"] == EXPECTED_TONES,
          json.dumps(report["render"]["ramp_tones_used"]))
    check("baseline colours all inside the style pack",
          report["render"]["colours_outside_style_pack"] == [],
          json.dumps(report["render"]["colours_outside_style_pack"]))
    check("reference foreground px == 59061",
          report["reference"]["foreground_px"] == 59061,
          str(report["reference"]["foreground_px"]))

    # The card's IoU is not reproduced; the deviation must be explained.
    delta = abs(report["silhouette_iou"] - CARD_IOU)
    check("deviation from card IoU %.3f exceeds +-0.005 and is documented"
          % CARD_IOU,
          delta > 0.005 and FINDING.exists(),
          "delta=%.4f finding=%s" % (delta, FINDING.exists()))

    # Determinism: the same inputs give byte-identical reports.
    again = F.measure(REF, XFORM, base_png, STYLE)
    check("metric is deterministic",
          json.dumps(again, sort_keys=True) == json.dumps(report, sort_keys=True))

    # --- 3. the C render is the same render (rule 8) ---------------------
    if BIN.exists():
        c_dir = OUT / "c"
        if c_dir.exists():
            shutil.rmtree(c_dir)
        c_dir.mkdir(parents=True, exist_ok=True)
        p = subprocess.run([str(BIN), "render", str(ASSET), "--out", str(c_dir)],
                           capture_output=True, text=True)
        c_png = c_dir / aid / "base.png"
        check("C render exit 0", p.returncode == 0, p.stderr[-200:])
        if p.returncode == 0 and c_png.exists():
            # Rule 8 parity is on the DECODED pixels: the C tool's PNG
            # encoding is the recorded fixed-Huffman size divergence.
            check("C render base.png decodes to the oracle's pixels",
                  F.read_png(c_png) == F.read_png(base_png))
            c_report = F.measure(REF, XFORM, c_png, STYLE)
            check("metric on the C render is identical",
                  c_report["masks"] == report["masks"]
                  and c_report["silhouette_iou"] == report["silhouette_iou"]
                  and c_report["render"]["ramp_tones_used"] == report["render"]["ramp_tones_used"]
                  and c_report["render"]["distinct_opaque_colours"]
                  == report["render"]["distinct_opaque_colours"]
                  and c_report["reference"]["foreground_px"]
                  == report["reference"]["foreground_px"],
                  json.dumps(c_report["masks"]))
    else:
        print("SKIP  C render parity (build/arcforge not built)")

    if fails:
        print("FAIL sprite fidelity")
        return 1
    print("PASS sprite fidelity")
    print("baseline render=%d ref=%d inter=%d union=%d iou=%.12f"
          % (BASE_RENDER_CELLS, BASE_REF_CELLS, BASE_INTERSECTION, BASE_UNION,
             BASE_IOU))
    return 0


if __name__ == "__main__":
    sys.exit(main())
