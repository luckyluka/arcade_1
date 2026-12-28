#!/usr/bin/env python3
"""FLYOVER G0 golden baseline compare/re-record harness.

Builds four isolated biome variants of games/flyover in a temporary
directory (never modifying the working tree) and runs the fixed 600-frame
scripted session for each. In compare mode it checks every per-frame state
and framebuffer hash plus the four PNG captures (frames 0, 150, 300, 599),
reports the first differing frame, and writes visual diff images under
build/golden_diff/.

The temporary biome switch is inserted in a copy of flyover.c inside
biome_of(): `#define G0_BIOME <0..3>` makes biome_of() return that constant.
The stored flyover.c is untouched.

Python standard library only; deterministic output.
"""
import argparse
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
DEFAULT_SOURCE = REPO / "games" / "flyover"
DEFAULT_CLI = REPO / "build" / "arcade1"
INPUT = HERE / "input.txt"
DIFF_DIR = REPO / "build" / "golden_diff"

BIOMES = (
    ("sky", 0),
    ("farmland", 1),
    ("forest", 2),
    ("stratosphere", 3),
)
FRAMES = 600
CAPTURE_FRAMES = (0, 150, 300, 599)

FRAME_RE = re.compile(
    r"^frame\s+(\d+)\s+hash=(0x[0-9A-Fa-f]+)\s+fb=(0x[0-9A-Fa-f]+)\s*$")
FRAME_LINE_RE = re.compile(
    r"^frame\s+\d+\s+hash=0x[0-9A-Fa-f]+\s+fb=0x[0-9A-Fa-f]+\s*$")

BIOME_OF_OLD = (
    "static int biome_of(int a)\n"
    "{\n"
    "    int i;\n"
    "    for (i = 0; i < 4; i++)\n"
    "        if (a >= alt_biome_tab[i].min_alt)\n"
    "            return alt_biome_tab[i].biome;\n"
    "    return 2;\n"
    "}"
)

BIOME_OF_NEW = (
    "/* G0 test harness: build-time biome override (temporary copy only). */\n"
    "#define G0_BIOME {biome}\n\n"
    "static int biome_of(int a)\n"
    "{{\n"
    "#ifdef G0_BIOME\n"
    "    (void)a;\n"
    "    return G0_BIOME;\n"
    "#else\n"
    "    int i;\n"
    "    for (i = 0; i < 4; i++)\n"
    "        if (a >= alt_biome_tab[i].min_alt)\n"
    "            return alt_biome_tab[i].biome;\n"
    "    return 2;\n"
    "#endif\n"
    "}}"
)


def run(cmd):
    proc = subprocess.run(cmd, cwd=REPO, text=True,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if proc.returncode != 0:
        raise RuntimeError(
            "command failed ({0}): {1}\n{2}".format(
                proc.returncode, " ".join(str(c) for c in cmd),
                proc.stderr.strip() or proc.stdout.strip()))
    return proc.stdout


def dirty_changes_under(source):
    """Return git status lines for uncommitted changes under *source*.

    Returns an empty list if *source* is not inside a git work tree (for
    example a `git archive` export), where the clean-checkout test cannot
    apply.
    """
    try:
        top = subprocess.run(
            ["git", "-C", str(source), "rev-parse", "--show-toplevel"],
            text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except OSError:
        return []
    if top.returncode != 0:
        return []
    root = Path(top.stdout.strip()).resolve()
    try:
        rel = Path(source).resolve().relative_to(root)
    except ValueError:
        return []
    proc = subprocess.run(
        ["git", "-C", str(root), "status", "--porcelain",
         "--untracked-files=normal", "--", str(rel)],
        text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if proc.returncode != 0:
        raise RuntimeError("git status failed: %s" % proc.stderr.strip())
    return [line for line in proc.stdout.splitlines() if line.strip()]


def make_variant(source, dest, biome_id):
    """Symlink the source tree and patch only a temp flyover.c copy."""
    dest.mkdir(parents=True)
    for entry in sorted(source.iterdir(), key=lambda p: p.name):
        if entry.name in ("flyover.c", "flyover.arc1", "flyover.syms",
                          "__pycache__", "golden"):
            continue
        os.symlink(entry.resolve(), dest / entry.name)

    src_text = (source / "flyover.c").read_text(encoding="utf-8")
    if src_text.count(BIOME_OF_OLD) != 1:
        raise RuntimeError("cannot find biome_of() in %s" % (source / "flyover.c"))
    patched = src_text.replace(
        BIOME_OF_OLD, BIOME_OF_NEW.format(biome=biome_id))
    (dest / "flyover.c").write_text(patched, encoding="utf-8")


def parse_frames(text):
    frames = {}
    for raw in text.splitlines():
        m = FRAME_RE.match(raw.strip())
        if not m:
            continue
        frame = int(m.group(1))
        frames[frame] = (
            "0x" + m.group(2)[2:].upper(),
            "0x" + m.group(3)[2:].upper())
    return frames


def run_biome(cli, rom, captures):
    captures.mkdir(parents=True, exist_ok=True)
    cmd = [
        str(cli), "run", str(rom),
        "--input", str(INPUT),
        "--frames", str(FRAMES),
        "--strict",
        "--capture-dir", str(captures),
        "--capture-every", "150",
        "--format", "png",
        "--capture", str(captures / "frame_0599.png"),
    ]
    stdout = run(cmd)
    frames = parse_frames(stdout)
    missing = [f for f in range(FRAMES) if f not in frames]
    if missing:
        raise RuntimeError("run missing frame hashes: %s" % missing[:10])
    for frame in CAPTURE_FRAMES:
        p = captures / ("frame_%04d.png" % frame)
        if not p.exists():
            raise RuntimeError("missing capture %s" % p)
    return frames


def build_and_run(cli, source, work, name, biome_id):
    vdir = work / ("src_" + name)
    make_variant(source, vdir, biome_id)
    rom = work / (name + ".arc1")
    run([str(cli), "build", str(vdir / "flyover.c"), str(rom)])
    captures = work / ("cap_" + name)
    frames = run_biome(cli, rom, captures)
    return frames, captures


def png_read_rgb(path):
    data = path.read_bytes()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise RuntimeError("not a PNG: %s" % path)
    pos = 8
    width = height = bit_depth = color_type = interlace = None
    idat = []
    while pos + 8 <= len(data):
        length = int.from_bytes(data[pos:pos + 4], "big")
        ctype = data[pos + 4:pos + 8]
        body = data[pos + 8:pos + 8 + length]
        pos += 12 + length
        if ctype == b"IHDR":
            width, height, bit_depth, color_type, _c, _f, interlace = \
                struct.unpack(">IIBBBBB", body)
        elif ctype == b"IDAT":
            idat.append(body)
        elif ctype == b"IEND":
            break
    if bit_depth != 8 or interlace != 0 or color_type not in (2, 6):
        raise RuntimeError("unsupported PNG encoding in %s" % path)
    bpp = 3 if color_type == 2 else 4
    raw = zlib.decompress(b"".join(idat))
    stride = width * bpp
    rows = []
    prev = bytearray(stride)
    offset = 0
    for _y in range(height):
        ftype = raw[offset]
        offset += 1
        row = bytearray(raw[offset:offset + stride])
        offset += stride
        if ftype == 1:
            for i in range(bpp, stride):
                row[i] = (row[i] + row[i - bpp]) & 0xFF
        elif ftype == 2:
            for i in range(stride):
                row[i] = (row[i] + prev[i]) & 0xFF
        elif ftype == 3:
            for i in range(stride):
                left = row[i - bpp] if i >= bpp else 0
                row[i] = (row[i] + ((left + prev[i]) >> 1)) & 0xFF
        elif ftype == 4:
            for i in range(stride):
                a = row[i - bpp] if i >= bpp else 0
                b = prev[i]
                c = prev[i - bpp] if i >= bpp else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                row[i] = (row[i] + pr) & 0xFF
        elif ftype != 0:
            raise RuntimeError("unsupported PNG filter %d" % ftype)
        rows.append(row)
        prev = row
    if color_type == 2:
        rgb = bytearray().join(rows)
    else:
        rgb = bytearray()
        for row in rows:
            for i in range(0, len(row), 4):
                rgb.extend(row[i:i + 3])
    return width, height, bytes(rgb)


def png_write_rgb(path, width, height, rgb):
    stride = width * 3
    raw = bytearray()
    for y in range(height):
        raw.append(0)
        raw.extend(rgb[y * stride:(y + 1) * stride])

    def chunk(ctype, body):
        return (struct.pack(">I", len(body)) + ctype + body +
                struct.pack(">I", zlib.crc32(ctype + body) & 0xFFFFFFFF))

    out = (b"\x89PNG\r\n\x1a\n" +
           chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2,
                                      0, 0, 0)) +
           chunk(b"IDAT", zlib.compress(bytes(raw), 6)) +
           chunk(b"IEND", b""))
    path.write_bytes(out)


def image_diff(expected_path, actual_path, diff_path):
    ew, eh, epix = png_read_rgb(expected_path)
    aw, ah, apix = png_read_rgb(actual_path)
    if (ew, eh) != (aw, ah):
        raise RuntimeError("capture size mismatch: %s is %dx%d, %s is %dx%d" %
                           (expected_path, ew, eh, actual_path, aw, ah))
    out = bytearray(ew * eh * 3)
    changed = 0
    for i in range(0, len(out), 3):
        if epix[i:i + 3] == apix[i:i + 3]:
            out[i] = epix[i] // 4
            out[i + 1] = epix[i + 1] // 4
            out[i + 2] = epix[i + 2] // 4
        else:
            out[i] = 255
            out[i + 1] = 0
            out[i + 2] = 0
            changed += 1
    diff_path.parent.mkdir(parents=True, exist_ok=True)
    png_write_rgb(diff_path, ew, eh, out)
    return changed


def read_baseline_frames(path):
    frames = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        m = FRAME_RE.match(raw.strip())
        if not m:
            continue
        frames[int(m.group(1))] = (
            "0x" + m.group(2)[2:].upper(),
            "0x" + m.group(3)[2:].upper())
    for f in range(FRAMES):
        if f not in frames:
            raise RuntimeError("baseline %s missing frame %d" % (path, f))
    return frames


def write_baseline(cli, source, work):
    for name, biome_id in BIOMES:
        frames, captures = build_and_run(cli, source, work, name, biome_id)
        lines = []
        for f in range(FRAMES):
            state, fb = frames[f]
            lines.append("frame %4d hash=%s fb=%s\n" % (f, state, fb))
        (HERE / (name + ".txt")).write_text("".join(lines), encoding="utf-8")
        for frame in CAPTURE_FRAMES:
            shutil.copyfile(
                captures / ("frame_%04d.png" % frame),
                HERE / ("%s_%04d.png" % (name, frame)))
        print("wrote %s: %d frames, 4 captures" % (name, FRAMES))
    return 0


def compare_baseline(cli, source, work, diff_dir):
    failures = 0
    first_overall = None
    for name, biome_id in BIOMES:
        frames, captures = build_and_run(cli, source, work, name, biome_id)
        baseline = read_baseline_frames(HERE / (name + ".txt"))

        first_diff = None
        for f in range(FRAMES):
            if frames.get(f) != baseline.get(f):
                first_diff = f
                break

        capture_diffs = []
        for frame in CAPTURE_FRAMES:
            expected = HERE / ("%s_%04d.png" % (name, frame))
            actual = captures / ("frame_%04d.png" % frame)
            if expected.read_bytes() == actual.read_bytes():
                continue
            diff_path = diff_dir / ("diff_%s_frame_%04d.png" % (name, frame))
            changed = image_diff(expected, actual, diff_path)
            capture_diffs.append((frame, changed, diff_path))

        if first_diff is None and not capture_diffs:
            print("%-13s PASS  frames=%d captures=%d" %
                  (name, FRAMES, len(CAPTURE_FRAMES)))
            continue

        failures += 1
        detail = []
        if first_diff is not None:
            state, fb = baseline.get(first_diff, ("missing", "missing"))
            astate, afb = frames.get(first_diff, ("missing", "missing"))
            detail.append("first differing frame %d (expected state=%s fb=%s, "
                          "got state=%s fb=%s)" %
                          (first_diff, state, fb, astate, afb))
            if first_overall is None or first_diff < first_overall[0]:
                first_overall = (first_diff, name, state, fb, astate, afb)
        else:
            detail.append("all %d frame hashes match" % FRAMES)
        for frame, changed, diff_path in capture_diffs:
            rel = diff_path.relative_to(REPO) if diff_path.is_relative_to(REPO) \
                else diff_path
            detail.append("capture frame %d differs (%d pixels), diff image: %s" %
                          (frame, changed, rel))
        print("%-13s FAIL  %s" % (name, "; ".join(detail)))

    if failures:
        if first_overall is not None:
            f, name, state, fb, astate, afb = first_overall
            print("FAIL: first differing frame overall: %d (%s), expected "
                  "state=%s fb=%s, got state=%s fb=%s" %
                  (f, name, state, fb, astate, afb))
        else:
            print("FAIL: captures differ (see diff images above)")
        print("diff images: %s" % diff_dir)
        return 1
    print("PASS: all %d biomes, %d frames each, %d captures each match %s" %
          (len(BIOMES), FRAMES, len(CAPTURE_FRAMES), HERE))
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--write", action="store_true",
                    help="rewrite baseline files from current source")
    ap.add_argument("--source", default=str(DEFAULT_SOURCE),
                    help="games/flyover source directory (default: %(default)s)")
    ap.add_argument("--cli", default=str(DEFAULT_CLI),
                    help="arcade1 CLI (default: %(default)s)")
    ap.add_argument("--diff-dir", default=str(DIFF_DIR),
                    help="where mismatch diff PNGs are written")
    ap.add_argument("--allow-dirty", action="store_true",
                    help="run even if the source tree has uncommitted changes "
                         "(baselines from a dirty tree are not authoritative)")
    args = ap.parse_args()

    cli = Path(args.cli).resolve()
    source = Path(args.source).resolve()
    if not cli.exists():
        raise SystemExit("missing CLI: %s" % cli)
    if not (source / "flyover.c").exists():
        raise SystemExit("missing source: %s" % (source / "flyover.c"))
    if not INPUT.exists():
        raise SystemExit("missing fixed input: %s" % INPUT)

    if not args.allow_dirty:
        dirty = dirty_changes_under(source)
        if dirty:
            print("compare.py: refusing to run: uncommitted changes under %s "
                  "(baselines are only valid from a clean checkout)" % source,
                  file=sys.stderr)
            for line in dirty[:20]:
                print("  " + line, file=sys.stderr)
            if len(dirty) > 20:
                print("  ... (%d more)" % (len(dirty) - 20), file=sys.stderr)
            print("commit/stash these or pass --allow-dirty", file=sys.stderr)
            return 2

    with tempfile.TemporaryDirectory(prefix="flyover-g0-") as td:
        work = Path(td)
        if args.write:
            return write_baseline(cli, source, work)
        return compare_baseline(cli, source, work, Path(args.diff_dir))


if __name__ == "__main__":
    try:
        sys.exit(main())
    except RuntimeError as exc:
        print("compare.py: FAIL: %s" % exc, file=sys.stderr)
        sys.exit(2)
