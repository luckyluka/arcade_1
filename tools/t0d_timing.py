#!/usr/bin/env python3
"""T0d recon harness: tile accounting and 600-frame host timing.

Builds an isolated copy of HEAD (never the dirty working tree), reports the
unique tile counts and exact bytes occupied by the tile data in the ROM, then
times 600 headless frames for:
  full      - HEAD draw_ground() (base + stratosphere cloud RGBA batches)
  baseonly  - cloud pass disabled
  clear     - draw_ground() call replaced by gfx_clear(0)

The temporary patches exist only in a temporary directory and are removed
when the script exits. Python standard library only.
"""
import argparse
import hashlib
import io
import re
import shutil
import statistics
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLI = ROOT / "build" / "arcade1"


def run(cmd, cwd=ROOT, check=True):
    return subprocess.run(cmd, cwd=cwd, check=check, text=True,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT)


def extract_head(dest):
    data = subprocess.run(
        ["git", "archive", "HEAD", "games/flyover"],
        cwd=ROOT, check=True, stdout=subprocess.PIPE).stdout
    with tarfile.open(fileobj=io.BytesIO(data)) as tf:
        tf.extractall(dest)


def parse_header(path):
    text = path.read_text(encoding="utf-8")
    tile_re = re.compile(
        r"static const unsigned int "
        r"(bg_tile_(sky|farm|forest|strat)_\d+|bg_cloud_strat_\d+)"
        r"\[BG_TILE_PIXELS\] = \{(.*?)\};", re.S)
    by_biome = {}
    all_hashes = set()
    for m in tile_re.finditer(text):
        name, biome, body = m.group(1), m.group(2), m.group(3)
        words = [int(x.rstrip("u"), 0)
                 for x in re.findall(r"0x[0-9A-Fa-f]+u?", body)]
        if len(words) != 1024:
            raise SystemExit(f"{name}: expected 1024 words, got {len(words)}")
        digest = hashlib.sha256(
            b"".join(w.to_bytes(4, "little") for w in words)).hexdigest()
        key = "strat_cloud" if name.startswith("bg_cloud_") else biome
        by_biome.setdefault(key, []).append(digest)
        all_hashes.add(digest)
    map_re = re.compile(
        r"static const unsigned char "
        r"(bg_map_\w+|bg_cloud_map_\w+)"
        r"\[BG_TILE_ROWS \* BG_TILE_COLS\] = \{(.*?)\};", re.S)
    maps = {}
    for m in map_re.finditer(text):
        vals = [int(x) for x in re.findall(r"\b\d+\b", m.group(2))]
        if len(vals) != 68 * 30:
            raise SystemExit(f"{m.group(1)}: expected 2040 cells, got {len(vals)}")
        maps[m.group(1)] = [vals[r * 30:(r + 1) * 30] for r in range(68)]
    return by_biome, all_hashes, maps


def parse_nm(elf):
    out = run(["riscv64-unknown-elf-nm", "-S", str(elf)]).stdout
    syms = {}
    for line in out.splitlines():
        p = line.split()
        if len(p) >= 4:
            syms[p[3]] = int(p[1], 16)
    return syms


def tile_report(src, outdir):
    header = src / "bg_tiles_assets.h"
    by_biome, all_hashes, maps = parse_header(header)

    elf = outdir / "flyover.elf"
    run(["riscv64-unknown-elf-gcc", "-march=rv32im", "-mabi=ilp32", "-Os",
         "-ffreestanding", "-nostdlib", "-nostartfiles",
         "-msmall-data-limit=0", f"-I{ROOT / 'archive' / 'programs'}",
         f"-I{src}", "-T", str(ROOT / "archive" / "programs" / "link.ld"),
         "-o", str(elf), str(ROOT / "archive" / "programs" / "crt0.S"),
         str(src / "flyover.c")])
    syms = parse_nm(elf)

    tile_re = re.compile(r"^bg_(?:tile_(sky|farm|forest|strat)|cloud_strat)_\d+$")
    sym_counts = {}
    sym_bytes = 0
    for name, size in syms.items():
        m = tile_re.match(name)
        if m:
            key = m.group(1) or "strat_cloud"
            sym_counts.setdefault(key, [0, 0])
            sym_counts[key][0] += 1
            sym_counts[key][1] += size
            sym_bytes += size

    map_names = ["bg_map_sky", "bg_map_farm", "bg_map_forest",
                 "bg_map_strat", "bg_cloud_map_strat"]
    ptr_names = ["bg_tiles_sky", "bg_tiles_farm", "bg_tiles_forest",
                 "bg_tiles_strat", "bg_cloud_tiles_strat",
                 "bg_tile_tables", "bg_tile_maps",
                 "bg_cloud_tables", "bg_cloud_maps"]
    map_bytes = sum(syms[n] for n in map_names)
    ptr_bytes = sum(syms[n] for n in ptr_names)

    arc1 = outdir / "full.arc1"
    run([str(CLI), "build", str(src / "flyover.c"), str(arc1)])
    inspect = run([str(CLI), "inspect", str(arc1)]).stdout
    m = re.search(r"ROM_USED (\d+) / (\d+)", inspect)
    rom_used, rom_cap = (int(m.group(1)), int(m.group(2))) if m else (0, 0)

    print("== tiles ==")
    order = ["sky", "farm", "forest", "strat", "strat_cloud"]
    for key in order:
        hashes = by_biome.get(key, [])
        unique = len(set(hashes))
        scount, sbytes = sym_counts.get(key, [0, 0])
        print(f"{key:11s} arrays={len(hashes):3d} unique={unique:3d} "
              f"tile_bytes={unique * 4096:7d} "
              f"elf_symbols={scount:3d} elf_bytes={sbytes:7d}")
    total_unique = len(all_hashes)
    print(f"total       unique={total_unique:3d} "
          f"tile_bytes={total_unique * 4096:7d} elf_bytes={sym_bytes:7d}")
    print(f"maps        count={len(maps)} bytes={map_bytes} "
          f"header_bytes={sum(len(row) for v in maps.values() for row in v)}")
    print(f"ptr_tables  bytes={ptr_bytes}")
    print(f"tile_total  bytes={sym_bytes + map_bytes + ptr_bytes}")
    print(f"rom         file={arc1.stat().st_size} used={rom_used} cap={rom_cap}")
    print(f"header_src  bytes={header.stat().st_size}")
    return maps


def patch_variant(src, name):
    p = src / "flyover.c"
    text = p.read_text(encoding="utf-8")
    if name == "clear":
        old = "    draw_ground();\n    draw_gobjs();"
        new = "    gfx_clear(0);\n    draw_gobjs();"
    elif name == "baseonly":
        old = "    if (cloud_tiles && cloud_map) {"
        new = "    if (0 && cloud_tiles && cloud_map) {"
    else:
        return
    if text.count(old) != 1:
        raise SystemExit(f"{name}: patch anchor count={text.count(old)}")
    p.write_text(text.replace(old, new), encoding="utf-8")


def parse_bench(text):
    out = {}
    for key, pat in [
        ("frames", r"ran (\d+) frames"),
        ("state_hash", r"final state hash=(0x[0-9A-Fa-f]+)"),
        ("fb_hash", r"fb hash=(0x[0-9A-Fa-f]+)"),
        ("median", r"BENCH_MS_MEDIAN ([\d.]+)"),
        ("p95", r"BENCH_MS_P95 ([\d.]+)"),
        ("max", r"BENCH_MS_MAX ([\d.]+)"),
        ("cpu", r"BENCH_CPU_MODEL (.+)"),
        ("px_avg", r"WORK_PX_AVG ([\d.]+)"),
        ("px_max", r"WORK_PX_MAX (\d+)"),
        ("px_last", r"WORK_PX_LAST (\d+)"),
        ("inst_avg", r"WORK_INST_AVG ([\d.]+)"),
        ("inst_max", r"WORK_INST_MAX (\d+)"),
        ("inst_last", r"WORK_INST_LAST (\d+)"),
    ]:
        m = re.search(pat, text)
        if m:
            out[key] = m.group(1)
    return out


def cloud_instances(cloud_map, scroll):
    world_h = 68 * 32
    sc = scroll % world_h
    b = sc // 32
    n = 0
    for k in range(18):
        r = (k - 1 - b) % 68
        n += sum(1 for v in cloud_map[r] if v != 0)
    return n


def timing_report(src, outdir, maps, frames, trials):
    variants = {}
    for name in ("full", "baseonly", "clear"):
        vdir = outdir / name
        shutil.copytree(src, vdir)
        patch_variant(vdir, name)
        arc1 = outdir / f"{name}.arc1"
        run([str(CLI), "build", str(vdir / "flyover.c"), str(arc1)])
        variants[name] = (arc1, outdir / f"{name}.syms")

    results = {}
    print("\n== timing ==")
    for name in ("full", "baseonly", "clear"):
        arc1, _ = variants[name]
        runs = []
        for _ in range(trials):
            text = run([str(CLI), "run", str(arc1), "--frames", str(frames),
                        "--bench", "--quiet"]).stdout
            runs.append(parse_bench(text))
        medians = [float(r["median"]) for r in runs]
        results[name] = runs
        print(f"{name:8s} median_ms={statistics.median(medians):.4f} "
              f"range={min(medians):.4f}..{max(medians):.4f} "
              f"p95={runs[0]['p95']} max={runs[0]['max']} "
              f"px_avg={runs[0]['px_avg']} px_max={runs[0]['px_max']} "
              f"inst_avg={runs[0]['inst_avg']} inst_max={runs[0]['inst_max']} "
              f"state={runs[0]['state_hash']} fb={runs[0]['fb_hash']}")
    print(f"cpu      {results['full'][0]['cpu']}")

    full_px = float(results["full"][0]["px_avg"])
    base_px = float(results["baseonly"][0]["px_avg"])
    clear_px = float(results["clear"][0]["px_avg"])
    print(f"pass_px  base_avg={base_px - clear_px:.2f} "
          f"cloud_avg={full_px - base_px:.2f} "
          f"ground_avg={full_px - clear_px:.2f}")

    full_arc1, full_syms = variants["full"]
    trace = run([str(CLI), "run", str(full_arc1), "--frames", str(frames),
                 "--var-every", "1", "--vars", "scroll,biome",
                 "--syms", str(full_syms)]).stdout
    scrolls = []
    biomes = []
    for m in re.finditer(r"vars\s+(\d+) scroll=(-?\d+) biome=(\d+)", trace):
        scrolls.append(int(m.group(2)))
        biomes.append(int(m.group(3)))
    cloud_map = maps["bg_cloud_map_strat"]
    counts = [cloud_instances(cloud_map, s) for s in scrolls]
    all_counts = [cloud_instances(cloud_map, s) for s in range(68 * 32)]
    print(f"instances base=540 cloud_min={min(counts)} cloud_max={max(counts)} "
          f"cloud_avg={sum(counts) / len(counts):.2f} "
          f"total_max={540 + max(counts)} "
          f"biomes={sorted(set(biomes))} "
          f"theoretical_cloud_max={max(all_counts)} "
          f"theoretical_total_max={540 + max(all_counts)}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--frames", type=int, default=600)
    ap.add_argument("--trials", type=int, default=5)
    args = ap.parse_args()
    if not CLI.exists():
        raise SystemExit(f"missing {CLI}")
    with tempfile.TemporaryDirectory(prefix="t0d-") as td:
        tmp = Path(td)
        extract_head(tmp)
        src = tmp / "games" / "flyover"
        maps = tile_report(src, tmp)
        timing_report(src, tmp, maps, args.frames, args.trials)
    return 0


if __name__ == "__main__":
    sys.exit(main())
