#!/usr/bin/env python3
"""CARD ART-T task 3: reference picture -> ``.px`` fragment (Tier 1 import).

This is the importer that ``docs/PX_FORMAT.md`` §"Source of fragments"
describes as planned M2 -- "image -> quantize to style pack -> ``.px``" --
implemented as a host-side tool.  It is NOT part of the compiler: nothing
in ``c/`` or ``tools/arcforge_ref.py`` changes, no schema or recipe
changes, and the generated assets live under ``library_src/`` like the
Tier 2 inputs.

Pipeline (deterministic end to end -- no clock, no randomness, no dict
iteration order):

1. **Silhouette** -- each cell of the WxH target grid takes the reference
   block the fidelity metric defines (``sprite_fidelity.cell_block``) and
   becomes foreground when strictly more than half of that block is
   foreground.  Using the metric's own rule is deliberate: the import then
   reproduces the metric's reference mask exactly, so its IoU is 1.000 by
   construction and any deviation reported later is a pipeline artefact,
   not a sampling difference.
2. **Colour** -- every foreground pixel of a block is mapped to its
   nearest style-pack tone (squared RGB distance, ties broken by the
   sorted role name), and the block takes the majority tone.  Roles, not
   RGB, are what reach the ``.px`` legend, which is what makes the
   fragment restylable.
3. **Symmetry (optional)** -- with ``--symmetry mirror`` the pair of cells
   ``(x, W-1-x)`` is merged: foreground when the union of the two blocks
   is more than half full, and one shared majority tone taken from both
   blocks.  Both cells of a pair then always agree, so the result is
   mirror-symmetric in cell space.
4. **Palette swap (optional)** -- ``--swap red=blue`` rewrites legend
   roles before emission, demonstrating that a ``.px`` is palette-role
   based and can be restyled without touching a single pixel character.
5. **Emit** -- a ``px 1`` fragment plus an asset document that hosts it
   through ``custom`` on the ``pixel_sprite`` archetype.

Usage::

    python3 tools/ref_import.py --config library_src/ship/import/symmetric_red.config.json
    python3 tools/ref_import.py --ref ... --transform ... --size 48 66 \\
        --id ship.foo --out-dir somewhere --symmetry mirror --swap red=blue

The report printed on stdout carries ``wall_ms``; it is the only
non-deterministic field and is never written to a committed file (rule 11:
generators are byte-deterministic).  Re-run with ``--report PATH`` to save
the report under ``out/``.
"""
import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import arcforge_ref as A            # noqa: E402
import sprite_fidelity as F        # noqa: E402

STYLE_DIR = ROOT / "registry" / "styles"
BIN = ROOT / "build" / "arcforge"

# Pixel characters for the legend.  '.' is transparent and '#' starts a
# comment, so neither may be a pixel; everything else is free.
CHARS = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"


def load_style(name):
    """{role name: (r, g, b)} from a style pack, roles sorted."""
    doc = json.loads((STYLE_DIR / (name + ".style.json")).read_text())
    palette = {}
    for ramp in sorted(doc.get("ramps", {})):
        for tone in sorted(doc["ramps"][ramp]):
            rgb = doc["ramps"][ramp][tone]
            if isinstance(rgb, list) and len(rgb) == 3:
                palette["%s.%s" % (ramp, tone)] = tuple(rgb)
    return palette


def nearest_tone(rgb, palette):
    """Nearest style-pack role; ties go to the sorted-first role name."""
    best_key, best_dist = None, None
    for role in sorted(palette):
        c = palette[role]
        d = ((rgb[0] - c[0]) ** 2 + (rgb[1] - c[1]) ** 2
             + (rgb[2] - c[2]) ** 2)
        if best_dist is None or d < best_dist:
            best_key, best_dist = role, d
    return best_key


def cell_contents(ref_path, transform, w, h, palette):
    """Per-cell (fg_count, area, {role: votes}) over the reference grid."""
    W, H, ch, px = F.read_png(ref_path)
    if transform["image_size"] and tuple(transform["image_size"]) != (W, H):
        raise SystemExit("ref_import: image_size %s but the file is %dx%d"
                         % (list(transform["image_size"]), W, H))
    bx, by = transform["background_sample"]
    if not (0 <= bx < W and 0 <= by < H):
        raise SystemExit("ref_import: background_sample outside the image")
    bg = F._rgb(px, ch, W, bx, by)
    threshold = transform["foreground_threshold"]

    cells = []
    for yy in range(h):
        row = []
        for xx in range(w):
            x0, x1, y0, y1 = F.cell_block(transform, w, h, xx, yy)
            cx0, cy0 = max(0, x0), max(0, y0)
            cx1, cy1 = min(W, x1), min(H, y1)
            fg, area, votes = 0, 0, {}
            if cx1 > cx0 and cy1 > cy0:
                for y in range(cy0, cy1):
                    base = y * W * ch
                    for x in range(cx0, cx1):
                        i = base + x * ch
                        area += 1
                        if (abs(px[i] - bg[0]) + abs(px[i + 1] - bg[1])
                                + abs(px[i + 2] - bg[2])) > threshold:
                            fg += 1
                            role = nearest_tone(
                                (px[i], px[i + 1], px[i + 2]), palette)
                            votes[role] = votes.get(role, 0) + 1
            row.append((fg, area, votes))
        cells.append(row)
    return cells


def majority_tone(*vote_dicts):
    """Merged majority role; ties go to the sorted-first role name."""
    total = {}
    for d in vote_dicts:
        for k, v in d.items():
            total[k] = total.get(k, 0) + v
    if not total:
        return None
    best, best_n = None, -1
    for k in sorted(total):
        if total[k] > best_n:
            best, best_n = k, total[k]
    return best


def apply_symmetry(cells, w):
    """Merge (x, w-1-x) so both cells of a pair agree exactly."""
    out = [[None] * w for _ in cells]
    for yy, row in enumerate(cells):
        for xx in range(w):
            if out[yy][xx] is not None:
                continue
            mx = w - 1 - xx
            a = row[xx]
            b = row[mx]
            fg = a[0] + b[0]
            area = a[1] + b[1]
            on = bool(area) and 2 * fg > area
            tone = majority_tone(a[2], b[2]) if on else None
            out[yy][xx] = (on, tone)
            out[yy][mx] = (on, tone)
    return out


def apply_swap(cells, swap):
    """Rewrite role names (``red`` -> ``blue``) in the chosen cells."""
    if not swap:
        return cells
    out = []
    for row in cells:
        new_row = []
        for on, tone in row:
            if tone is None:
                new_row.append((False, None))
                continue
            ramp, _, rest = tone.partition(".")
            new_row.append((on, "%s.%s" % (swap.get(ramp, ramp), rest)))
        out.append(new_row)
    return out


def emit_px(path, name, w, h, cells):
    """Write a deterministic ``px 1`` fragment; returns the roles used."""
    roles = sorted({tone for row in cells for on, tone in row if on and tone})
    if len(roles) > len(CHARS):
        raise SystemExit("ref_import: %d roles but only %d characters"
                         % (len(roles), len(CHARS)))
    char_of = {role: CHARS[i] for i, role in enumerate(roles)}
    lines = ["px 1", "name %s" % name, "size %d %d" % (w, h),
             "anchor attach %d %d" % (w // 2, h // 2), "legend",
             "  . transparent"]
    for role in roles:
        lines.append("  %s %s" % (char_of[role], role))
    lines.append("rows")
    for row in cells:
        lines.append("  " + "".join(
            char_of[tone] if on and tone else "." for on, tone in row))
    path.write_text("\n".join(lines) + "\n")
    return roles


def emit_asset(path, asset_id, name, w, h, description):
    doc = {
        "arcforge": "2.1",
        "asset": {"id": asset_id, "type": "character", "version": "1.0.0",
                  "description": description},
        "target": {"profile": "arcade1-draft", "canvas": [w, h]},
        "style_pack": "arcade_16",
        "archetype": {"name": "pixel_sprite", "size": {"width": w, "height": h}},
        "features": [],
        "custom": [{"id": "art", "type": "px_fragment", "file": name + ".px",
                    "anchor": "origin", "layer": "sprite"}],
        "animations": {},
        "tests": [
            {"assert": "dimensions", "expected": [w, h]},
            {"assert": "palette_size", "max": 16},
            {"assert": "anchor_inside_canvas", "anchor": "origin"},
            {"assert": "bbox_margin", "min": 0},
        ],
    }
    path.write_text(json.dumps(doc, indent=1, sort_keys=False) + "\n")
    return doc


def render_base(asset_path, out_dir):
    """Render the asset with the Python oracle; returns the base.png path."""
    reg = A.load_registry()
    docs, xdiags, base = A.load_asset_docs(asset_path)
    if xdiags or not docs:
        raise SystemExit("ref_import: load failed: %s"
                         % [d["code"] for d in xdiags])
    aid, doc, pfx = docs[0]
    diags, ir = A.compile_asset(doc, reg, base)
    if ir is None:
        raise SystemExit("ref_import: compile failed: %s"
                         % [d["code"] for d in diags if d["severity"] == "error"])
    renders = A.render_all(ir)
    out_dir.mkdir(parents=True, exist_ok=True)
    png = out_dir / (aid + ".base.png")
    png.write_bytes(A.png_bytes(ir["W"], ir["H"], renders["base"][0]["rgba"]))
    return aid, png, ir


def check_with_c_tool(asset_path):
    """(validate status, test status, diagnostics) from the shipped C CLI."""
    if not BIN.exists():
        return None, None, []
    out = {}
    for cmd in ("validate", "test"):
        p = subprocess.run([str(BIN), cmd, str(asset_path)],
                           capture_output=True, text=True)
        try:
            out[cmd] = json.loads(p.stdout)
        except Exception:
            out[cmd] = {"status": "ERROR", "diagnostics": []}
    diags = out["test"].get("diagnostics") or out["validate"].get("diagnostics") or []
    return out["validate"].get("status"), out["test"].get("status"), diags


def run(args):
    t0 = time.perf_counter()
    ref = Path(args.ref)
    transform = F.load_transform(args.transform)
    palette = load_style(args.style_pack)
    w, h = args.size

    raw = cell_contents(ref, transform, w, h, palette)
    if args.symmetry == "mirror":
        cells = apply_symmetry(raw, w)
    else:
        # same >50% rule the fidelity metric uses, one cell at a time
        cells = []
        for row in raw:
            new_row = []
            for fg, area, votes in row:
                on = bool(area) and 2 * fg > area
                new_row.append((on, majority_tone(votes) if on else None))
            cells.append(new_row)
    cells = apply_swap(cells, args.swap)

    roles = emit_px(Path(args.px), args.name, w, h, cells)
    emit_asset(Path(args.asset), args.id, args.name, w, h, args.description)

    foreground = sum(1 for row in cells for on, _ in row if on)

    report = {
        "asset": args.id,
        "size": [w, h],
        "symmetry": args.symmetry,
        "swap": dict(sorted(args.swap.items())),
        "fragment": str(args.px),
        "asset_document": str(args.asset),
        "foreground_cells": foreground,
        "roles_used": roles,
        "roles_used_count": len(roles),
        "palette_budget": 16,
    }

    render_dir = Path(args.render_dir) if args.render_dir else Path(args.px).parent / "_render"
    aid, png, ir = render_base(Path(args.asset), render_dir)
    m = F.measure(ref, args.transform, png, ROOT / "registry" / "styles"
                  / (args.style_pack + ".style.json"))
    report["render_size"] = [ir["W"], ir["H"]]
    report["render_foreground_cells"] = m["masks"]["render_cells"]
    report["render_distinct_colours"] = m["render"]["distinct_opaque_colours"]
    report["ramp_tones_used"] = m["render"]["ramp_tones_used"]
    report["colours_outside_style_pack"] = m["render"]["colours_outside_style_pack"]
    report["reference_cells"] = m["masks"]["reference_cells"]
    report["intersection"] = m["masks"]["intersection"]
    report["union"] = m["masks"]["union"]
    report["silhouette_iou"] = m["silhouette_iou"]

    v_status, t_status, diags = check_with_c_tool(args.asset)
    report["validate_status"] = v_status
    report["test_status"] = t_status
    report["diagnostics"] = [
        {"code": d.get("code"), "path": d.get("path"),
         "observed": d.get("observed"), "expected": d.get("expected"),
         "severity": d.get("severity")}
        for d in diags
    ]
    report["clipping"] = [d for d in report["diagnostics"]
                          if d["code"] in ("E_CLIPPED", "W_CLIPPED")]

    # What the style pack changed relative to the emitted fragment.  The
    # arcade_16 outline rule is `outer`, so the renderer is expected to
    # ADD outline pixels around the fragment -- and nothing else.
    report.update(style_pack_delta(png, cells, args.style_pack))
    report["wall_ms"] = round((time.perf_counter() - t0) * 1000.0, 3)
    return report


def style_pack_delta(render_png, cells, style_name):
    """{added: {role: n}, removed: n, recoloured: n} render vs fragment.

    Render pixels are exact style-pack colours, so this is an exact
    lookup -- a colour outside the pack would be reported as ``"?"`` and
    show up as a recolour rather than pass silently.
    """
    palette = load_style(style_name)
    role_of = {rgb: role for role, rgb in palette.items()}
    w, h, ch, px = F.read_png(render_png)
    added, removed, recoloured = {}, 0, 0
    for y in range(h):
        for x in range(w):
            i = (y * w + x) * ch
            opaque = (ch != 4) or px[i + 3] > 0
            rend = role_of.get((px[i], px[i + 1], px[i + 2]), "?") if opaque else None
            on, tone = cells[y][x]
            frag = tone if on else None
            if rend and not frag:
                added[rend] = added.get(rend, 0) + 1
            elif frag and not rend:
                removed += 1
            elif frag and rend and frag != rend:
                recoloured += 1
    return {"style_pack_added_cells": dict(sorted(added.items())),
            "style_pack_removed_cells": removed,
            "style_pack_recoloured_cells": recoloured}


def parse_swap(values):
    swap = {}
    for v in values or []:
        if "=" not in v:
            raise SystemExit("ref_import: --swap wants ramp=role, got %r" % v)
        a, _, b = v.partition("=")
        swap[a.strip()] = b.strip()
    return swap


def from_config(path):
    doc = json.loads(Path(path).read_text())
    base = Path(path).resolve().parent
    def resolve(key, default=None):
        v = doc.get(key, default)
        if v is None:
            return None
        p = Path(v)
        return p if p.is_absolute() else (base / p)
    name = Path(path).stem
    if name.endswith(".config"):
        name = name[:-len(".config")]
    size = tuple(int(v) for v in doc["size"])
    return argparse.Namespace(
        ref=str(resolve("ref")), transform=str(resolve("transform")),
        style_pack=doc.get("style_pack", "arcade_16"),
        size=size, id=doc["id"], name=name,
        symmetry=doc.get("symmetry", "none"),
        swap={k: v for k, v in sorted((doc.get("swap") or {}).items())},
        description=doc.get("description", ""),
        px=str(base / (name + ".px")), asset=str(base / (name + ".json")),
        # renders are evidence, not inputs: they go to the gitignored out/
        render_dir=str(ROOT / "out" / "art_t" / "import" / name),
        report=None,
    )


def main(argv=None):
    ap = argparse.ArgumentParser(description="reference picture -> .px import")
    ap.add_argument("--config", help="JSON config describing one import run")
    ap.add_argument("--ref"), ap.add_argument("--transform")
    ap.add_argument("--style-pack", default="arcade_16")
    ap.add_argument("--size", type=int, nargs=2, metavar=("W", "H"))
    ap.add_argument("--id"), ap.add_argument("--name")
    ap.add_argument("--symmetry", choices=("none", "mirror"), default="none")
    ap.add_argument("--swap", action="append", metavar="RAMP=ROLE")
    ap.add_argument("--description", default="")
    ap.add_argument("--out-dir", default=None)
    ap.add_argument("--report", default=None, help="also write the report here")
    args = ap.parse_args(argv)

    if args.config:
        cfg = from_config(args.config)
        for k in ("ref", "transform", "size", "id"):
            if getattr(cfg, k) is None:
                raise SystemExit("ref_import: config %s lacks %r" % (args.config, k))
        cfg.report = args.report      # --report is a CLI concern, not a config one
        if args.out_dir:
            # redirect the outputs (the test re-runs an import into a temp
            # dir and diffs it against the committed files)
            out_dir = Path(args.out_dir)
            out_dir.mkdir(parents=True, exist_ok=True)
            cfg.px = str(out_dir / (cfg.name + ".px"))
            cfg.asset = str(out_dir / (cfg.name + ".json"))
            cfg.render_dir = str(ROOT / "out" / "art_t" / "import" / cfg.name)
        args = cfg
    else:
        missing = [k for k in ("ref", "transform", "size", "id")
                   if getattr(args, k) is None]
        if missing:
            raise SystemExit("ref_import: missing %s" % ", ".join("--" + m for m in missing))
        out_dir = Path(args.out_dir) if args.out_dir else Path.cwd()
        out_dir.mkdir(parents=True, exist_ok=True)
        name = args.name or args.id.replace(".", "_")
        args.name = name
        args.px = str(out_dir / (name + ".px"))
        args.asset = str(out_dir / (name + ".json"))
        args.render_dir = str(ROOT / "out" / "art_t" / "import" / name)
        args.swap = parse_swap(args.swap)

    report = run(args)
    text = json.dumps(report, indent=2, sort_keys=True)
    print(text)
    if args.report:
        Path(args.report).parent.mkdir(parents=True, exist_ok=True)
        Path(args.report).write_text(text + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
