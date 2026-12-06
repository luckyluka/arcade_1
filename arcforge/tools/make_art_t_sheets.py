#!/usr/bin/env python3
"""CARD ART-T: contact sheets for the reference picture and its renders.

Everything lands in ``out/art_t/`` (gitignored) -- the card wants the
sheets as evidence for the review, not as committed artifacts.  The
generator is deterministic: nearest-neighbour scaling only, fixed panel
order, no randomness, no clock.

One display scale for every panel
---------------------------------
The reference picture and every render are shown at the SAME scale, so
their silhouettes can be compared by eye:

* the reference is shown 1:1 (the committed file is 512x512, see
  ``docs/experiments/art-t-fidelity-baseline.md``);
* a render is upscaled by ``k = round(block_ref_px)``, the number of
  reference pixels one cell pixel stands for (the transform's
  ``1 / scale_ref_per_cell`` = 7.2464 -> 7).  ``k`` is derived ONCE from
  the transform and used for every variant, so all four are drawn at one
  scale;
* the upscaled render is then translated so its foreground bounding box
  lands on the reference picture's foreground bounding box (both boxes
  are recorded in the manifest next to the sheet).

Usage::

    python3 tools/make_art_t_sheets.py
    python3 tools/make_art_t_sheets.py --out out/art_t
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import arcforge_ref as A            # noqa: E402
import sprite_fidelity as F        # noqa: E402

REF = ROOT / "library_src" / "ship" / "fighter_red_ref.png"
XFORM = ROOT / "library_src" / "ship" / "fighter_red_ref.transform.json"

# (panel label, asset source or None for the reference).  Column order.
TIER2 = [
    ("reference", None),
    ("ship.fighter_red", "example_ship.json"),
    ("ship.fighter_blue", "example_ship_blue.json"),
    ("ship.fighter_gold", "example_ship_gold.json"),
    ("ship.fighter_steel", "example_ship_steel.json"),
]

PAD = 4
BG = (52, 56, 72)


def as_rgba(px, ch, w, h):
    """RGB/RGBA pixel bytes -> RGBA (opaque when the source has no alpha)."""
    if ch == 4:
        return px
    out = bytearray(w * h * 4)
    for i in range(w * h):
        out[4 * i] = px[i * ch]
        out[4 * i + 1] = px[i * ch + 1]
        out[4 * i + 2] = px[i * ch + 2]
        out[4 * i + 3] = 255
    return bytes(out)


def reference_rgba():
    """(RGBA bytes, w, h) of the reference picture, opaque."""
    w, h, ch, px = F.read_png(REF)
    return as_rgba(px, ch, w, h), w, h


def foreground_bbox(w, h, ch, px):
    """Bounding box of the metric's foreground rule (bg at (5,5), sum > 60)."""
    doc = json.loads(XFORM.read_text())
    bx, by = doc.get("background_sample", [5, 5])
    threshold = int(doc.get("foreground_threshold", 60))
    bg = F._rgb(px, ch, w, bx, by)
    x0, y0, x1, y1 = w, h, -1, -1
    for y in range(h):
        base = y * w * ch
        for x in range(w):
            i = base + x * ch
            if (abs(px[i] - bg[0]) + abs(px[i + 1] - bg[1])
                    + abs(px[i + 2] - bg[2])) > threshold:
                if x < x0:
                    x0 = x
                if x > x1:
                    x1 = x
                if y < y0:
                    y0 = y
                if y > y1:
                    y1 = y
    return (x0, y0, x1, y1) if x1 >= 0 else None


def alpha_bbox(w, h, rgba):
    """Bounding box of the alpha>0 cells of a render."""
    x0, y0, x1, y1 = w, h, -1, -1
    for y in range(h):
        base = y * w * 4
        for x in range(w):
            if rgba[base + x * 4 + 3]:
                if x < x0:
                    x0 = x
                if x > x1:
                    x1 = x
                if y < y0:
                    y0 = y
                if y > y1:
                    y1 = y
    return (x0, y0, x1, y1) if x1 >= 0 else None


def upscale_nearest(rgba, w, h, k):
    """Nearest-neighbour integer upscale: no interpolation, no rounding."""
    W, H = w * k, h * k
    out = bytearray(W * H * 4)
    for y in range(H):
        row = rgba[(y // k) * w * 4:((y // k) + 1) * w * 4]
        dst = y * W * 4
        for x in range(w):
            px = row[x * 4:x * 4 + 4]
            out[dst + x * k * 4:dst + (x + 1) * k * 4] = px * k
    return bytes(out), W, H


def blit(dst, dw, dh, src, sw, sh, ox, oy):
    """Copy src onto dst at (ox, oy), clipping to the destination bounds."""
    for y in range(sh):
        dy = oy + y
        if not (0 <= dy < dh):
            continue
        sx0 = max(0, -ox)
        sx1 = min(sw, dw - ox)
        if sx1 <= sx0:
            continue
        s = (y * sw + sx0) * 4
        d = (dy * dw + ox + sx0) * 4
        dst[d:d + (sx1 - sx0) * 4] = src[s:s + (sx1 - sx0) * 4]


def render_base(asset_path):
    """(asset id, path of a freshly rendered base.png) under out/art_t/."""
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
    out = ROOT / "out" / "art_t" / "renders"
    out.mkdir(parents=True, exist_ok=True)
    png = out / (aid + ".base.png")
    png.write_bytes(A.png_bytes(ir["W"], ir["H"], renders["base"][0]["rgba"]))
    return aid, png


def compare_sheets(out_dir):
    """TASK 4: the six-panel Tier 1 vs Tier 2 comparison sheet."""
    ref_rgba, RW, RH = reference_rgba()
    w, h, ch, px = F.read_png(REF)
    ref_bbox = foreground_bbox(w, h, ch, px)
    if ref_bbox is None:
        print("make_art_t_sheets: reference has no foreground", file=sys.stderr)
        return 2
    transform = F.load_transform(XFORM)
    k = max(1, int(round(float(transform["block"]))))

    # (row, col, label, path or None for the reference)
    panels = [
        (0, 0, "reference (1:1)", None),
        (0, 1, "TIER2 fighter_red", ROOT / "out" / "ship.fighter_red" / "base.png"),
        (0, 2, "TIER1 (a) symmetric_red",
         ROOT / "out" / "art_t" / "import" / "symmetric_red"
         / "ship.import_symmetric_red.base.png"),
        (1, 0, "TIER1 (b) asymmetric",
         ROOT / "out" / "art_t" / "import" / "asymmetric"
         / "ship.import_asymmetric.base.png"),
        (1, 1, "TIER2 fighter_blue", ROOT / "out" / "ship.fighter_blue" / "base.png"),
        (1, 2, "TIER1 (c) palette_swap_blue",
         ROOT / "out" / "art_t" / "import" / "palette_swap_blue"
         / "ship.import_blue.base.png"),
    ]

    cells = {}
    manifest = {
        "sheet": "art_t_comparison_sheet.png",
        "display_scale_k": k,
        "reference_size": [RW, RH],
        "reference_foreground_bbox": list(ref_bbox),
        "layout": "2 rows x 3 columns, left to right, top row first",
        "panels": [],
    }
    for row, col, label, path in panels:
        if path is None:
            cells[(row, col)] = (RW, RH, ref_rgba)
            manifest["panels"].append({
                "row": row, "column": col, "label": label, "scale": "1:1",
                "file": str(REF.relative_to(ROOT)),
            })
            continue
        if not path.exists():
            print("make_art_t_sheets: missing render %s" % path, file=sys.stderr)
            return 2
        w2, h2, ch2, px2 = F.read_png(path)
        up, UW, UH = upscale_nearest(as_rgba(px2, ch2, w2, h2), w2, h2, k)
        bbox = alpha_bbox(UW, UH, up)
        ox, oy = ref_bbox[0] - bbox[0], ref_bbox[1] - bbox[1]
        cell = bytearray(RW * RH * 4)
        blit(cell, RW, RH, up, UW, UH, ox, oy)
        cells[(row, col)] = (RW, RH, bytes(cell))
        manifest["panels"].append({
            "row": row, "column": col, "label": label, "scale": "%d:1" % k,
            "file": str(path.relative_to(ROOT)), "render_size": [w2, h2],
            "foreground_bbox_scaled": list(bbox), "placed_at": [ox, oy],
        })

    sheet = out_dir / manifest["sheet"]
    A.write_contact_sheet(sheet, cells, 2, 3, scale=1, pad=PAD, bg=BG)
    (out_dir / "art_t_comparison_sheet.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    print("wrote %s (6 panels, k=%d)" % (sheet, k))
    for p in manifest["panels"]:
        print("  (%d,%d)  %-26s %s" % (p["row"], p["column"], p["label"],
                                       p.get("file", "")))
    return 0


def main():
    ap = argparse.ArgumentParser(description="ART-T contact sheets")
    ap.add_argument("--out", default=str(ROOT / "out" / "art_t"))
    ap.add_argument("--compare", action="store_true",
                    help="write the TASK 4 six-panel comparison sheet")
    args = ap.parse_args()
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    if args.compare:
        return compare_sheets(out_dir)

    ref_rgba, RW, RH = reference_rgba()
    w, h, ch, px = F.read_png(REF)
    ref_bbox = foreground_bbox(w, h, ch, px)
    if ref_bbox is None:
        print("make_art_t_sheets: reference has no foreground", file=sys.stderr)
        return 2

    transform = F.load_transform(XFORM)
    k = max(1, int(round(float(transform["block"]))))

    cells = {}
    manifest = {
        "sheet": "art_t_tier2_contact_sheet.png",
        "scale_ref_per_cell": float(transform["scale"]),
        "block_ref_px": float(transform["block"]),
        "display_scale_k": k,
        "reference_size": [RW, RH],
        "reference_foreground_bbox": list(ref_bbox),
        "panels": [],
    }
    for col, (label, source) in enumerate(TIER2):
        if source is None:
            cells[(0, col)] = (RW, RH, ref_rgba)
            manifest["panels"].append({
                "column": col, "label": label, "scale": "1:1",
                "file": str(REF.relative_to(ROOT)),
            })
            continue
        aid, png = render_base(ROOT / "library_src" / "ship" / source)
        w2, h2, ch2, px2 = F.read_png(png)
        up, UW, UH = upscale_nearest(as_rgba(px2, ch2, w2, h2), w2, h2, k)
        bbox = alpha_bbox(UW, UH, up)
        ox, oy = ref_bbox[0] - bbox[0], ref_bbox[1] - bbox[1]
        cell = bytearray(RW * RH * 4)
        blit(cell, RW, RH, up, UW, UH, ox, oy)
        cells[(0, col)] = (RW, RH, bytes(cell))
        manifest["panels"].append({
            "column": col, "label": label, "asset": aid, "scale": "%d:1" % k,
            "file": str(png.relative_to(ROOT)), "render_size": [w2, h2],
            "foreground_bbox_scaled": list(bbox), "placed_at": [ox, oy],
        })

    sheet = out_dir / manifest["sheet"]
    A.write_contact_sheet(sheet, cells, 1, len(TIER2), scale=1, pad=PAD, bg=BG)
    (out_dir / "art_t_tier2_contact_sheet.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    print("wrote %s (%d panels, k=%d)" % (sheet, len(TIER2), k))
    for p in manifest["panels"]:
        print("  col %d  %-22s %s" % (p["column"], p["label"], p.get("file", "")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
