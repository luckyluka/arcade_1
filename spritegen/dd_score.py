#!/usr/bin/env python3
"""ddp_score.py - machine checks for the ship loop (no vision needed).

  python ddp_score.py raw  out/ddp_r1/cands [--sheet]     # score + rank raw SD candidates
  python ddp_score.py pack out/ddp_pack/ship_005          # validate a packed sprite kit

Exit code 0 always for `raw` (the agent reads the table); `pack` exits 1 on any failed check.
NOTE: the score is a FILTER, not a judge of beauty. FAIL rows are reliably bad; among passing rows the
order is approximate, so a human picks from the top few (see ranked_sheet.png).
"""
import argparse, json, re, sys
from collections import deque
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ddp_ship import key_corners          # same keying the packer uses

# ------------------------------------------------------------------ raw candidates
def components(mask, n=128):
    """8-connected component sizes of a boolean mask, on an n x n downsample."""
    small = np.array(Image.fromarray((mask * 255).astype("uint8")).resize((n, n), Image.BOX)) > 127
    seen = np.zeros_like(small); sizes = []
    for y, x in zip(*np.where(small)):
        if seen[y, x]: continue
        q = deque([(y, x)]); seen[y, x] = True; c = 0
        while q:
            cy, cx = q.popleft(); c += 1
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    ny, nx = cy + dy, cx + dx
                    if 0 <= ny < n and 0 <= nx < n and small[ny, nx] and not seen[ny, nx]:
                        seen[ny, nx] = True; q.append((ny, nx))
        sizes.append(c)
    return sorted(sizes, reverse=True)

def analyse(path):
    im = Image.open(path).convert("RGBA")
    m = {"fails": []}
    try:
        keyed = key_corners(im)
    except SystemExit:
        m["fails"].append("no_background"); m["score"] = 0.0; return m
    arr = np.array(keyed); alpha = arr[..., 3] > 127; rgb = arr[..., :3].astype(int)
    H, W = alpha.shape; area = int(alpha.sum())
    if area < 5000:
        m["fails"].append("tiny"); m["score"] = 0.0; return m
    ys, xs = np.where(alpha); y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
    bw, bh = x1 - x0, y1 - y0

    # shape
    comp = components(alpha)
    floating = 1 - comp[0] / sum(comp)
    crop = alpha[y0:y1, x0:x1]
    sym = (crop & crop[:, ::-1]).sum() / max((crop | crop[:, ::-1]).sum(), 1)
    aspect = bw / bh; fill = area / (bw * bh)
    cropped = x0 < 3 or y0 < 3 or x1 > W - 3 or y1 > H - 3

    # colour
    px = rgb[alpha]; lum = px @ np.array([.299, .587, .114])
    dark = float((lum < 60).mean())
    white = float((px.min(axis=1) > 185).mean())
    blue = float(((px[:, 2] > px[:, 0] + 50) & (px[:, 2] >= px[:, 1])).mean())
    red = float(((px[:, 0] > px[:, 1] + 70) & (px[:, 0] > px[:, 2] + 70)).mean())

    # detail: mean luminance gradient inside the ship
    L = (rgb @ np.array([.299, .587, .114]))
    gx = np.abs(np.diff(L, axis=1))[:-1, :]; gy = np.abs(np.diff(L, axis=0))[:, :-1]
    inner = alpha[:-1, :-1] & alpha[1:, 1:]
    detail = float(((gx + gy)[inner]).mean() / 255)

    if cropped: m["fails"].append("cropped")
    if floating > .04: m["fails"].append("floating_parts")
    if dark > .22: m["fails"].append("dark_drift")
    if blue < .05 or white < .05: m["fails"].append("colour_missing")
    if not (.55 <= aspect <= 1.3): m["fails"].append("bad_aspect")

    s_sym = 25 * np.clip((sym - .75) / .2, 0, 1)
    s_shape = 15 * (1.0 if .35 <= fill <= .75 else .4)
    s_col = 10 * min(blue / .15, 1) + 10 * min(white / .15, 1) + 5 * (red > .004)
    s_det = 20 * np.clip(detail / .04, 0, 1)
    s_clean = 15 * np.clip(1 - floating * 15, 0, 1)
    score = float(s_sym + s_shape + s_col + s_det + s_clean)
    if m["fails"]: score = min(score, 39.0)
    m.update(score=round(score, 1), sym=round(float(sym), 3), aspect=round(float(aspect), 2),
             fill=round(float(fill), 2), floating=round(float(floating), 3), dark=round(dark, 3),
             white=round(white, 3), blue=round(blue, 3), red=round(red, 4), detail=round(detail, 4))
    return m

def cmd_raw(a):
    files = sorted(Path(a.dir).glob("raw_*.png"))
    if not files: sys.exit(f"no raw_*.png in {a.dir}")
    rows = [(f, analyse(f)) for f in files]
    rows.sort(key=lambda r: -r[1]["score"])
    out = []
    for i, (f, m) in enumerate(rows, 1):
        d = {k: v for k, v in m.items() if k not in ("fails", "score")}
        tag = ("FAIL:" + ",".join(m["fails"])) if m["fails"] else "ok"
        print(f"{i:>2}  {m['score']:>5.1f}  {f.name}  {tag}  {json.dumps(d)}")
        out.append({"rank": i, "file": f.name, **m})
    (Path(a.dir) / "scores.json").write_text(json.dumps(out, indent=1))
    if a.sheet:
        t = 192
        sheet = Image.new("RGB", (4 * t, ((len(rows) + 3) // 4) * (t + 14)), (30, 30, 40))
        dr = ImageDraw.Draw(sheet)
        for i, (f, m) in enumerate(rows):
            x, y = (i % 4) * t, (i // 4) * (t + 14)
            sheet.paste(Image.open(f).convert("RGB").resize((t, t), Image.LANCZOS), (x, y + 14))
            dr.text((x + 3, y + 1), f"#{i+1} {f.stem} {m['score']}", fill=(255, 255, 255))
        sheet.save(Path(a.dir) / "ranked_sheet.png"); print("wrote", Path(a.dir) / "ranked_sheet.png")

# ------------------------------------------------------------------ packed kit
def unpack8(data, w, h):
    b = np.frombuffer(data, dtype="uint8")
    return b.reshape(h, w).astype(int)

def cmd_pack(a):
    d = Path(a.dir); hdr = next(iter(d.glob("*_assets.h")), None)
    fails = []; notes = []
    def chk(ok, msg):
        (notes if ok else fails).append(msg)
    chk(hdr is not None, "assets header exists")
    if hdr is None: report(fails, notes)
    text = hdr.read_text(); name = hdr.name[:-len("_assets.h")]; U = name.upper()
    W = int(re.search(rf"#define {U}_W (\d+)", text).group(1)); H = int(re.search(rf"#define {U}_H (\d+)", text).group(1))
    FW = int(re.search(rf"#define {U}_FLAME_W (\d+)", text).group(1)); FH = int(re.search(rf"#define {U}_FLAME_H (\d+)", text).group(1))
    chk(W % 2 == 0 and FW % 2 == 0, f"widths even (ship {W}, flame {FW})")
    chk(H <= 128 and W <= 128, f"ship size sane ({W}x{H})")
    frames = {}
    for f in ("c", "l1", "l2"):
        p = d / f"{name}_{f}.bin"
        ok = p.exists() and p.stat().st_size == W * H
        chk(ok, f"{p.name} size == W*H")
        if ok: frames[f] = unpack8(p.read_bytes(), W, H)
    for i in range(4):
        p = d / f"{name}_flame{i}.bin"
        chk(p.exists() and p.stat().st_size == FW * FH, f"{p.name} size == W*H")
    for f, idx in frames.items():
        corners = [idx[0, 0], idx[0, -1], idx[-1, 0], idx[-1, -1]]
        chk(all(c == 0 for c in corners), f"frame {f}: corners transparent")
        chk(int((idx > 0).sum()) > W * H * .15, f"frame {f}: ship covers > 15% of canvas")
        chk(len(set(idx.flatten()) - {0}) <= 255, f"frame {f}: <= 255 colours")
    if len(frames) == 3:
        wid = {f: int(((frames[f] > 0).any(axis=0)).sum()) for f in frames}
        chk(wid["c"] > wid["l1"] > wid["l2"], f"banking narrows: widths c={wid['c']} l1={wid['l1']} l2={wid['l2']}")
        pal_used = [set(frames[f].flatten()) - {0} for f in frames]
        chk(max(max(s) for s in pal_used) <= 255, "all indices fit one 256-entry bank")
    for bank in ("main", "player2", "flash", "shadow", "flame"):
        m = re.search(rf"{name}_pal_{bank}\[256\] = \{{([^}}]*)\}}", text)
        chk(bool(m) and len(m.group(1).split(",")) == 256, f"palette bank '{bank}' has 256 entries")
    report(fails, notes)

def report(fails, notes):
    for n in notes: print("PASS ", n)
    for f in fails: print("FAIL ", f)
    print("RESULT:", "FAIL" if fails else "PASS")
    sys.exit(1 if fails else 0)

if __name__ == "__main__":
    p = argparse.ArgumentParser()
    sp = p.add_subparsers(dest="cmd", required=True)
    r = sp.add_parser("raw"); r.add_argument("dir"); r.add_argument("--sheet", action="store_true")
    k = sp.add_parser("pack"); k.add_argument("dir")
    a = p.parse_args()
    {"raw": cmd_raw, "pack": cmd_pack}[a.cmd](a)