#!/usr/bin/env python3
"""Check Shmup frames stay below the instruction cap and video FIFO limit,
and verify the saturated stress fixture draws every layer and pool slot.

Standard library only. Run after games/shmup/build.sh has built the ROMs.
"""

import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "build" / "arcade1"

FRAME_INST_CAP = 1_000_000
FIFO_DEPTH = 256

# 1 CLEAR + 3 map-layer batches + 1 player + 32 player shots + 64 enemies
# + 64 enemy shots + 37 HUD glyphs (5 labels + 14 digits).
STRESS_COMMANDS = 1 + 3 + 1 + 32 + 64 + 64 + 37


def fail(message):
    raise SystemExit("shmup limits: FAIL: " + message)


def run(rom, extra):
    cmd = [str(CLI), "run", str(ROOT / "build" / rom)]
    cmd += [str(arg) for arg in extra]
    proc = subprocess.run(cmd, cwd=ROOT, text=True, capture_output=True)
    if proc.returncode != 0:
        sys.stderr.write(proc.stdout)
        sys.stderr.write(proc.stderr)
        fail("%s exited %d" % (rom, proc.returncode))
    return proc.stdout


def bench_values(output):
    values = {}
    for line in output.splitlines():
        match = re.match(
            r"^(WORK_(?:INST|CMD|PX)_(?:AVG|MAX|MAX_FRAME|LAST)) (\S+)$",
            line)
        if match:
            token = match.group(2)
            try:
                values[match.group(1)] = (float(token) if "." in token
                                          else int(token))
            except ValueError:
                fail("bad bench value %r" % line)
    for key in ("WORK_INST_MAX", "WORK_INST_MAX_FRAME",
                "WORK_CMD_MAX", "WORK_CMD_MAX_FRAME"):
        if key not in values:
            fail("run output has no %s" % key)
    return values


def check_work(name, output, expected_cmd=None):
    values = bench_values(output)
    inst = values["WORK_INST_MAX"]
    cmd = values["WORK_CMD_MAX"]
    if inst >= FRAME_INST_CAP:
        fail("%s: frame %d reached instruction cap (%d >= %d)" %
             (name, values["WORK_INST_MAX_FRAME"], inst, FRAME_INST_CAP))
    if cmd >= FIFO_DEPTH:
        fail("%s: frame %d reached command FIFO limit (%d >= %d)" %
             (name, values["WORK_CMD_MAX_FRAME"], cmd, FIFO_DEPTH))
    if expected_cmd is not None and cmd != expected_cmd:
        fail("%s: expected %d video commands, got %d" %
             (name, expected_cmd, cmd))
    print("shmup limits: %s max_inst=%d at frame %d (<%d) "
          "max_cmd=%d at frame %d (<%d) OK" %
          (name, inst, values["WORK_INST_MAX_FRAME"], FRAME_INST_CAP,
           cmd, values["WORK_CMD_MAX_FRAME"], FIFO_DEPTH))
    return values


def quantize_preview(r, g, b):
    """The PPM writer expands the RGB565 scanout exactly this way."""
    r5 = r * 31 // 255
    g6 = g * 63 // 255
    b5 = b * 31 // 255
    return (r5 * 255 // 31, g6 * 255 // 63, b5 * 255 // 31)


def load_ppm(path):
    data = path.read_bytes()
    parts = data.split(b"\n", 3)
    if len(parts) != 4 or parts[0] != b"P6" or parts[2] != b"255":
        fail("bad PPM header in %s" % path)
    width, height = (int(v) for v in parts[1].split())
    pixels = parts[3]
    if (width, height) != (960, 540) or len(pixels) != width * height * 3:
        fail("unexpected PPM geometry in %s" % path)
    return width, pixels


def check_stress_capture(path):
    width, pixels = load_ppm(path)

    def pixel(x, y):
        offset = (y * width + x) * 3
        return (pixels[offset], pixels[offset + 1], pixels[offset + 2])

    def check(label, points, rgb):
        expected = quantize_preview(*rgb)
        for index, (x, y) in enumerate(points):
            actual = pixel(x, y)
            if actual != expected:
                fail("stress %s[%d] at (%d,%d): got %r, expected %r" %
                     (label, index, x, y, actual, expected))

    # Top map layer is solid ground 0x21; these points are not covered by
    # any entity or the HUD.
    check("map", [(5, 300), (955, 300), (5, 220), (955, 220)],
          (56, 120, 78))
    check("player", [(480, 512)], (90, 160, 235))
    check("player_shot",
          [(30 + (i % 16) * 60, 420 + (i // 16) * 16) for i in range(32)],
          (255, 235, 110))
    check("enemy",
          [(40 + (i % 8) * 110, 48 + (i // 8) * 48) for i in range(64)],
          (220, 80, 72))
    check("enemy_shot",
          [(30 + (i % 16) * 60, 460 + (i // 16) * 18)
           for i in range(64)],
          (255, 210, 120))


def main():
    if not CLI.exists():
        fail("missing %s (run make cli and games/shmup/build.sh)" % CLI)

    tiny = run("shmup_tiny.arc1", [
        "--input", ROOT / "games/shmup/win_input.txt",
        "--frames", "400", "--strict", "--quiet",
        "--syms", ROOT / "build/shmup_tiny-v1.syms", "--bench",
    ])
    check_work("tiny_win_400f", tiny)

    long = run("shmup.arc1", [
        "--input", ROOT / "games/shmup/loss_input.txt",
        "--frames", "2560", "--strict", "--quiet",
        "--syms", ROOT / "build/shmup-v1.syms", "--bench",
    ])
    check_work("long_loss_2560f", long)

    with tempfile.TemporaryDirectory() as tmp:
        capture = Path(tmp) / "stress.ppm"
        stress = run("shmup_stress.arc1", [
            "--frames", "1", "--strict", "--quiet",
            "--syms", ROOT / "build/shmup_stress-v1.syms",
            "--bench", "--capture", capture,
        ])
        values = check_work("stress_full_pool_1f", stress,
                            expected_cmd=STRESS_COMMANDS)
        # Each of the three full-screen map layers writes 960x540 pixels;
        # entity pixels come on top.
        min_pixels = 3 * 960 * 540
        if values["WORK_PX_MAX"] < min_pixels:
            fail("stress: %d pixels written < three full layers (%d)" %
                 (values["WORK_PX_MAX"], min_pixels))
        check_stress_capture(capture)
    print("shmup limits: stress map layers, player, 32 shots, 64 enemies, "
          "64 enemy shots all visible OK")


if __name__ == "__main__":
    main()
