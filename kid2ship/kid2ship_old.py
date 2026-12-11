#!/usr/bin/env python3
"""kid2ship -- turn a drawing (PNG/JPG/SVG) of a top-down ship into an ArcForge ship.

  python3 kid2ship.py red_kid.svg --name red_kid --root /path/to/arcforge --install

What it does (deterministic; same input + options -> same bytes):
  1. rasterise (SVG needs `pip install cairosvg`), find the paper colour, cut out the drawing
  2. clean the cut-out (close gaps, fill holes, drop scribbles/stray marks)
  3. find the symmetry axis and symmetrise (average of both halves)
  4. redraw on a small pixel grid: exact left/right mirror, even width, 1px margin
  5. colour: dominant hue -> body ramp, the rest -> trim (steel); shading by rule
  6. estimate the sockets (anchors): nose, cockpit, wing_l/r, tip_l/r, engine_l/r, tail, origin
  7. write an ArcForge archetype + an example asset + preview + report;
     with --root/--install also validate/test/render through build/arcforge.

Needs numpy + Pillow (prototype). The repo port should be stdlib-only.
"""
import argparse, colorsys, glob, json, math, os, shutil, subprocess, sys, tempfile
from collections import deque
import numpy as np
from PIL import Image

# ---------------------------------------------------------------- helpers
def load_image(path, size=1024):
    if path.lower().endswith(".svg"):
        try:
            import cairosvg
        except ImportError:
            sys.exit("SVG input needs: pip install cairosvg  (or rasterise it yourself and pass a PNG)")
        tmp = tempfile.mktemp(suffix=".png")
        cairosvg.svg2png(url=path, write_to=tmp, output_width=size, output_height=size)
        im = Image.open(tmp); im.load(); os.remove(tmp)
    else:
        im = Image.open(path); im.load()
    if im.mode in ("RGBA", "LA"):
        bg = Image.new("RGBA", im.size, (255, 255, 255, 255)); bg.alpha_composite(im.convert("RGBA")); im = bg
    return im.convert("RGB")

def shift(m, dy, dx, fill=False):
    out = np.full_like(m, fill); h, w = m.shape
    ys, yd = (slice(dy, h), slice(0, h - dy)) if dy >= 0 else (slice(0, h + dy), slice(-dy, h))
    xs, xd = (slice(dx, w), slice(0, w - dx)) if dx >= 0 else (slice(0, w + dx), slice(-dx, w))
    out[ys, xs] = m[yd, xd]; return out

def dilate(m, r):
    out = m.copy()
    for dy in range(-r, r + 1):
        for dx in range(-r, r + 1):
            out |= shift(m, dy, dx)
    return out

def erode(m, r): return ~dilate(~m, r)

def components(m, conn=4):
    h, w = m.shape; lab = np.zeros((h, w), np.int32); n = 0; sizes = [0]
    nb = [(1, 0), (-1, 0), (0, 1), (0, -1)] + ([(1, 1), (1, -1), (-1, 1), (-1, -1)] if conn == 8 else [])
    for y in range(h):
        for x in range(w):
            if m[y, x] and not lab[y, x]:
                n += 1; q = deque([(y, x)]); lab[y, x] = n; c = 0
                while q:
                    cy, cx = q.popleft(); c += 1
                    for dy, dx in nb:
                        ny, nx = cy + dy, cx + dx
                        if 0 <= ny < h and 0 <= nx < w and m[ny, nx] and not lab[ny, nx]:
                            lab[ny, nx] = n; q.append((ny, nx))
                sizes.append(c)
    return lab, sizes

def largest(m):
    lab, sizes = components(m, 8)
    if len(sizes) < 2: return m
    return lab == (1 + int(np.argmax(sizes[1:])))

def fill_holes(m):
    h, w = m.shape; seen = np.zeros_like(m); q = deque()
    for y in range(h):
        for x in (0, w - 1):
            if not m[y, x] and not seen[y, x]: seen[y, x] = True; q.append((y, x))
    for x in range(w):
        for y in (0, h - 1):
            if not m[y, x] and not seen[y, x]: seen[y, x] = True; q.append((y, x))
    while q:
        y, x = q.popleft()
        for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            ny, nx = y + dy, x + dx
            if 0 <= ny < h and 0 <= nx < w and not m[ny, nx] and not seen[ny, nx]:
                seen[ny, nx] = True; q.append((ny, nx))
    return ~seen

def rgb2hsv(a):
    r, g, b = a[..., 0] / 255., a[..., 1] / 255., a[..., 2] / 255.
    mx = np.maximum(np.maximum(r, g), b); mn = np.minimum(np.minimum(r, g), b); d = mx - mn
    h = np.zeros_like(mx)
    k = d > 1e-9
    rc = k & (mx == r); gc = k & (mx == g) & ~rc; bc = k & ~rc & ~gc
    h[rc] = ((g - b)[rc] / d[rc]) % 6; h[gc] = (b - r)[gc] / d[gc] + 2; h[bc] = (r - g)[bc] / d[bc] + 4
    return h * 60., np.where(mx > 0, d / np.maximum(mx, 1e-9), 0), mx

# ---------------------------------------------------------------- pipeline
def cut_out(img, work=256, thr=40.0, despur=2):
    w0, h0 = img.size; sc = work / max(w0, h0)
    im = img.resize((max(1, round(w0 * sc)), max(1, round(h0 * sc))), Image.BOX)
    a = np.asarray(im).astype(np.float64); h, w, _ = a.shape
    r = max(2, int(0.03 * min(h, w)))
    ring = np.concatenate([a[:r].reshape(-1, 3), a[-r:].reshape(-1, 3), a[:, :r].reshape(-1, 3), a[:, -r:].reshape(-1, 3)])
    bg = np.median(ring, axis=0)
    m = np.sqrt(((a - bg) ** 2).sum(axis=2)) > thr
    m = erode(dilate(m, 2), 2)                    # close gaps
    m = fill_holes(m)
    m = largest(m)
    if despur: m = largest(dilate(erode(m, despur), despur))   # drop thin scribbles/spurs
    return a, m, bg

def find_axis(m):
    ys, xs = np.nonzero(m); c = xs.mean(); h, w = m.shape; best = (-1, c)
    for a2 in range(int(2 * (c - 0.15 * w)), int(2 * (c + 0.15 * w)) + 1):
        a = a2 / 2.0
        idx = np.rint(2 * a - np.arange(w)).astype(int); ok = (idx >= 0) & (idx < w)
        f = np.zeros_like(m); f[:, ok] = m[:, idx[ok]]
        u = (m | f).sum()
        s = (m & f).sum() / u if u else 0
        if s > best[0]: best = (s, a)
    return best[1], best[0]

def sample_cells(arr, mask, axis, y0, s, W, H, m, mode, ss=5):
    """coverage and mean colour of every output cell, symmetric about the cell grid centre."""
    A = axis + 0.5
    cx = (np.arange(W)[:, None] + (np.arange(ss)[None, :] + 0.5) / ss)          # (W, ss)
    cy = (np.arange(H)[:, None] + (np.arange(ss)[None, :] + 0.5) / ss)
    X = A + (cx - W / 2.0) / s; Y = y0 + (cy - m) / s
    Xi = np.clip(np.floor(X).astype(int), 0, mask.shape[1] - 1); Yi = np.clip(np.floor(Y).astype(int), 0, mask.shape[0] - 1)
    inb = (X >= 0) & (X < mask.shape[1]); inbY = (Y >= 0) & (Y < mask.shape[0])
    cov = np.zeros((H, W)); col = np.zeros((H, W, 3)); wsum = np.zeros((H, W))
    for iy in range(ss):
        for ix in range(ss):
            yy = Yi[:, iy][:, None]; xx = Xi[:, ix][None, :]
            ok = inbY[:, iy][:, None] & inb[:, ix][None, :]
            mv = mask[yy, xx] & ok
            cov += mv; col += arr[yy, xx] * mv[..., None]; wsum += mv
    cov /= ss * ss
    col = np.where(wsum[..., None] > 0, col / np.maximum(wsum[..., None], 1), 0)
    cf, cc = cov[:, ::-1], col[:, ::-1]
    if mode == "avg": c = (cov + cf) / 2
    elif mode == "union": c = np.maximum(cov, cf)
    else: c = np.minimum(cov, cf)
    wt = cov[..., None] + cf[..., None]
    colS = np.where(wt > 0, (col * cov[..., None] + cc * cf[..., None]) / np.maximum(wt, 1e-9), 0)
    return cov, c, colS

def tidy(fg):
    n = sum(shift(fg.astype(int), dy, dx) for dy in (-1, 0, 1) for dx in (-1, 0, 1) if (dy, dx) != (0, 0))
    fg = fg & ~(n <= 1)
    n = sum(shift(fg.astype(int), dy, dx) for dy in (-1, 0, 1) for dx in (-1, 0, 1) if (dy, dx) != (0, 0))
    fg = fg | (~fg & (n >= 7))
    return fg

STYLES_FALLBACK = {"arcade_16": {"steel": [112, 120, 140], "red": [230, 48, 54], "blue": [48, 110, 230], "gold": [230, 170, 40]}}

def load_styles(root):
    out = {}
    if root:
        for f in sorted(glob.glob(os.path.join(root, "registry", "styles", "arcade_16*.style.json"))):
            d = json.load(open(f)); n = d["style_pack"]
            if n.endswith("min3"): continue
            out[n] = {r: d["ramps"][r]["base"] for r in ("steel", "red", "blue", "gold") if r in d["ramps"]}
    return out or STYLES_FALLBACK

def pick_style(mean_rgb, hue0, styles, forced):
    """Choose (style, ramp) by hue family (crayon texture washes the mean colour out)."""
    cands = []
    for sn, rs in styles.items():
        if forced and sn != forced: continue
        for rn, c in rs.items():
            h, sa, va = rgb2hsv(np.array([[c]], dtype=float))
            cands.append((sn, rn, float(h[0, 0]), c))
    if hue0 is None:
        for sn, rn, h, c in cands:
            if rn == "steel": return sn, rn
    def key(t):
        sn, rn, h, c = t
        if rn == "steel": return (99, 1, 0)
        dh = abs((h - hue0 + 180) % 360 - 180)
        return (round(dh / 15), 0 if sn == "arcade_16" else 1, sum((a - b) ** 2 for a, b in zip(mean_rgb, c)))
    best = min(cands, key=key)
    return best[0], best[1]

def build(args):
    img = load_image(args.input)
    arr, m, bg = cut_out(img, args.work, args.thr, args.despur)
    axis, axis_score = find_axis(m)
    ys, xs = np.nonzero(m); y0, y1 = ys.min(), ys.max()
    hw = max(abs(xs.min() - axis), abs(xs.max() - axis)) + 1
    mg = args.margin; s = args.length / (y1 - y0 + 1.0)
    half = int(math.ceil(hw * s)); W = 2 * (half + mg); H = args.length + 2 * mg
    cov, c, colS = sample_cells(arr, m, axis, y0, s, W, H, mg, args.sym)
    fg = tidy(c >= 0.5)
    lab, sizes = components(fg, 8)
    for i in range(1, len(sizes)):
        if sizes[i] < max(4, int(0.02 * fg.sum())): fg &= lab != i
    fg = fg & fg[:, ::-1] if args.sym == "intersect" else fg
    raw = cov >= 0.5
    fid = (fg & raw).sum() / max(1, (fg | raw).sum())
    # ---- colour roles
    h, sat, v = rgb2hsv(colS)
    sel = fg & (sat > 0.25) & (v > 0.15)
    hue0 = None
    if sel.sum() >= 0.15 * fg.sum():
        hist = np.zeros(36)
        for hh, ww in zip(h[sel], (sat * v)[sel]): hist[int(hh // 10) % 36] += ww
        hist = hist + np.roll(hist, 1) + np.roll(hist, -1); hue0 = (np.argmax(hist) * 10 + 5)
    if hue0 is None: body = fg.copy()
    else:
        dh = np.abs((h - hue0 + 180) % 360 - 180); body = fg & (dh <= 40) & (sat > 0.18)
    trim = fg & ~body
    if trim.sum() < max(3, 0.03 * fg.sum()): body = fg.copy(); trim = np.zeros_like(fg)
    styles = load_styles(args.root)
    mean_body = colS[body].mean(axis=0) if body.any() else np.array([128, 128, 128])
    style, ramp = pick_style(mean_body, hue0, styles, None if args.style == "auto" else args.style)
    # ---- shading (symmetric rules)
    tone = np.full(fg.shape, "base", dtype=object)
    up = shift(fg, 1, 0); dn = shift(fg, -1, 0); lf = shift(fg, 0, 1); rt = shift(fg, 0, -1)
    if args.shade == "geometric":
        edge_low = fg & (~dn | ~lf | ~rt); edge_top = fg & ~up
        tone[edge_top] = "light"; tone[edge_low] = "shadow"
        cxs = np.arange(W)[None, :]
        spine = (np.abs(cxs - (W - 1) / 2.0) <= 0.51) & fg & ~edge_low
        tone[spine] = "light"
    else:
        vv = v.copy(); q1, q2 = np.quantile(vv[body], [0.33, 0.66]) if body.any() else (0, 0)
        tone[(vv <= q1)] = "shadow"; tone[(vv >= q2)] = "light"
    if trim.any():
        q1, q2 = np.quantile(v[trim], [0.33, 0.66]); tt = np.full(fg.shape, "base", dtype=object)
        tt[v <= q1] = "shadow"; tt[v >= q2] = "light"; tone[trim] = tt[trim]
    # ---- sockets
    cols = np.arange(W)
    ys2, xs2 = np.nonzero(fg); top, bot = ys2.min(), ys2.max(); L = bot - top + 1
    ext = np.array([ (np.abs(np.nonzero(fg[y])[0] + 0.5 - W / 2).max() if fg[y].any() else 0) for y in range(H)])
    fw = float(np.percentile(ext[ext > 0], 30)); emax = ext.max()
    tip_rows = np.nonzero(ext >= emax - 0.01)[0]; ytip = int(np.median(tip_rows))
    xl = int(np.nonzero(fg[ytip])[0].min())
    lead = np.nonzero(ext > fw * 1.5)[0]; yroot = int(lead.min()) if len(lead) else int(top + 0.4 * L)
    def snap(x, y):
        best = None
        for dy in range(-3, 4):
            for dx in range(-3, 4):
                yy, xx = y + dy, x + dx
                if 0 <= yy < H and 0 <= xx < W and fg[yy, xx]:
                    d = dy * dy + dx * dx
                    if best is None or d < best[0]: best = (d, xx, yy)
        return (best[1], best[2]) if best else (x, y)
    wl = snap(int(round(W / 2 - (fw + (emax - fw) * 0.5))), int(round(yroot + (ytip - yroot) * 0.5)))
    el = snap(int(round(W / 2 - 0.5 * fw)), int(bot - 2))
    mid = W // 2
    anchors = {
        "origin": ("root", [mid, int(top + round(0.86 * L))]),
        "nose": ("hull", [mid, int(top + 1)]),
        "cockpit": ("hull", [mid, int(top + round(0.30 * L))]),
        "wing_l": ("hull", [wl[0], wl[1]]), "wing_r": ("hull", [W - wl[0], wl[1]]),
        "tip_l": ("hull", [xl, ytip]), "tip_r": ("hull", [W - xl, ytip]),
        "engine_l": ("hull", [el[0], el[1]]), "engine_r": ("hull", [W - el[0], el[1]]),
        "tail": ("hull", [mid, int(bot - 1)]),
    }
    # ---- shapes: left half runs, merged vertically, mirrored
    shapes = []
    for role, mask, layer in (("body", body, "body"), ("trim", trim, "foreground")):
        for tn in ("shadow", "base", "light"):
            sel2 = mask & (tone == tn) & (np.arange(W)[None, :] < W // 2)
            runs = {}
            for y in range(H):
                x = 0
                while x < W // 2:
                    if sel2[y, x]:
                        x2 = x
                        while x2 + 1 < W // 2 and sel2[y, x2 + 1]: x2 += 1
                        runs[(y, x, x2 - x + 1)] = 1; x = x2 + 1
                    else: x += 1
            done = set()
            for (y, x, w) in sorted(runs):
                if (y, x, w) in done: continue
                hgt = 1
                while (y + hgt, x, w) in runs: done.add((y + hgt, x, w)); hgt += 1
                rn = "$body_ramp" if role == "body" else "$trim_ramp"
                shapes.append({"shape": "rect", "layer": layer, "x": int(x), "y": int(y), "w": int(w), "h": int(hgt),
                               "fill": "%s.%s" % (rn, tn), "mirror": "x"})
    name = args.name; an = "ship_" + name
    arch = {"archetype": an, "version": "1.0.0",
            "description": "Imported by kid2ship from %s: symmetrised, %d px long, nose up. Anchors are ESTIMATED -- check them in the Composer." % (os.path.basename(args.input), args.length),
            "view": "top", "canvas": {"default": [W, H], "supported": [[W, H]]},
            "params": {"body_ramp": {"type": "ramp", "default": ramp, "allow": ["red", "blue", "gold", "steel"]},
                       "trim_ramp": {"type": "ramp", "default": "steel", "allow": ["steel", "gold", "blue"]}},
            "layers": ["back", "body", "foreground", "fx"],
            "parts": {"root": {"shapes": []}, "hull": {"shapes": shapes}},
            "anchors": {k: {"part": p, "at": at} for k, (p, at) in anchors.items()},
            "animations": {"idle": {"fps": 8, "loop": True, "frames": [{"offsets": {}}]}},
            "collision": {"hurtbox": {"rect": [int(W / 2 - 0.8 * fw), int(top + 0.1 * L), int(1.6 * fw), int(0.8 * L)]}}}
    asset = {"arcforge": "2.0", "asset": {"id": "ship.%s" % name, "type": "character", "version": "1.0.0",
             "description": "kid2ship import of %s" % os.path.basename(args.input)},
             "target": {"profile": "arcade1-draft", "canvas": [W, H]}, "style_pack": style,
             "archetype": {"name": an, "params": {}}, "features": [], "animations": {"idle": {"template": "idle"}}}
    rep = {"input": os.path.basename(args.input), "cell": [W, H], "length": args.length, "sym_mode": args.sym,
           "axis_symmetry_iou_before": round(float(axis_score), 4), "fidelity_iou_vs_unsymmetrised_cells": round(float(fid), 4),
           "foreground_cells": int(fg.sum()), "body_cells": int(body.sum()), "trim_cells": int(trim.sum()),
           "dominant_hue_deg": None if hue0 is None else int(hue0), "style_pack": style, "body_ramp": ramp,
           "shapes": len(shapes), "shade": args.shade, "anchors_estimated": {k: v[1] for k, v in anchors.items()}}
    return arch, asset, rep, (img, m, fg, body, tone, anchors, W, H, (arr, axis, y0, s, mg))

# ---------------------------------------------------------------- output / checks
def run(bin_, root, *a):
    p = subprocess.run([bin_] + list(a), cwd=root, capture_output=True, text=True, timeout=120)
    try: return json.loads(p.stdout)
    except Exception: return {"status": "ERROR", "diagnostics": [{"code": "E_TOOL", "message": (p.stderr or p.stdout)[:200]}]}

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("input"); ap.add_argument("--name", required=True)
    ap.add_argument("--out", default="kid2ship_out"); ap.add_argument("--root", help="arcforge dir (for styles + checks)")
    ap.add_argument("--install", action="store_true", help="copy the archetype into root/registry/archetypes and run validate/test/render")
    ap.add_argument("--length", type=int, default=60, help="ship length in output pixels (default 60)")
    ap.add_argument("--margin", type=int, default=2); ap.add_argument("--work", type=int, default=256)
    ap.add_argument("--thr", type=float, default=40.0, help="colour distance from paper that counts as drawing")
    ap.add_argument("--despur", type=int, default=2, help="remove strokes thinner than 2*N+1 work-pixels (0=off)")
    ap.add_argument("--sym", choices=["avg", "union", "intersect"], default="avg")
    ap.add_argument("--shade", choices=["geometric", "colour"], default="geometric")
    ap.add_argument("--style", default="auto")
    args = ap.parse_args()
    arch, asset, rep, aux = build(args)
    d = os.path.join(args.out, args.name); os.makedirs(d, exist_ok=True)
    ap_ = os.path.join(d, "ship_%s.archetype.json" % args.name); as_ = os.path.join(d, "%s.asset.json" % args.name)
    json.dump(arch, open(ap_, "w"), indent=1); json.dump(asset, open(as_, "w"), indent=1)
    if args.root and args.install:
        bin_ = os.path.join(args.root, "build", "arcforge")
        shutil.copy(ap_, os.path.join(args.root, "registry", "archetypes", os.path.basename(ap_)))
        rep["checks"] = {c: (lambda r: {"status": r.get("status"), "diagnostics": [(x.get("code"), x.get("message", "")[:90]) for x in r.get("diagnostics", [])][:4]})(run(bin_, args.root, c, os.path.abspath(as_), *(["--out", os.path.join(d, "render"), "--scale", "1"] if c == "render" else [])))
                         for c in ("validate", "test", "render")}
    json.dump(rep, open(os.path.join(d, "report.json"), "w"), indent=1)
    # preview: original | cut-out | symmetrised sprite (x8) with anchors
    img, m, fg, body, tone, anchors, W, H, _ = aux
    S = 8; sp = Image.new("RGBA", (W * S, H * S), (216, 216, 216, 255)); px = sp.load()
    pal = {"body": {"shadow": (120, 20, 32), "base": (230, 48, 54), "light": (255, 140, 120)}, "trim": {"shadow": (58, 62, 74), "base": (112, 120, 140), "light": (190, 198, 214)}}
    for y in range(H):
        for x in range(W):
            if fg[y, x]:
                c = pal["body" if body[y, x] else "trim"][tone[y, x]]
                for dy in range(S):
                    for dx in range(S): px[x * S + dx, y * S + dy] = c + (255,)
    for k, (p, (ax_, ay_)) in anchors.items():
        for dy in range(2, S - 2):
            for dx in range(2, S - 2):
                if 0 <= ax_ < W and 0 <= ay_ < H: px[ax_ * S + dx, ay_ * S + dy] = (255, 255, 255, 255)
    orig = img.resize((H * S * img.width // img.height, H * S)); 
    sheet = Image.new("RGB", (orig.width + sp.width + 20, H * S), (60, 60, 70)); sheet.paste(orig, (0, 0)); sheet.paste(sp.convert("RGB"), (orig.width + 20, 0))
    sheet.save(os.path.join(d, "preview_internal.png"))
    print(json.dumps({k: rep[k] for k in rep if k != "anchors_estimated"}, indent=1))

if __name__ == "__main__":
    main()
