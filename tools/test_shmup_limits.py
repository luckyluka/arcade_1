#!/usr/bin/env python3
"""Check Shmup frames stay below the instruction cap and video FIFO limit,
and verify the saturated stress fixture draws every layer and pool slot.

Standard library only. Run after games/shmup/build.sh has built the ROMs.
"""

import re
import struct
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "build" / "arcade1"

FRAME_INST_CAP = 1_000_000
FIFO_DEPTH = 256

# 1 CLEAR + 3 map-layer batches + 1 player + 32 player shots + 64 enemies
# + 64 enemy shots + 1 HUD backing rect + 37 HUD glyphs.
STRESS_COMMANDS = 1 + 3 + 1 + 32 + 64 + 64 + 1 + 37


def fail(message):
    raise SystemExit("shmup limits: FAIL: " + message)


def run(rom, extra):
    rom_path = Path(rom)
    if not rom_path.is_absolute():
        rom_path = ROOT / "build" / rom_path
    cmd = [str(CLI), "run", str(rom_path)]
    cmd += [str(arg) for arg in extra]
    proc = subprocess.run(cmd, cwd=ROOT, text=True, capture_output=True)
    if proc.returncode != 0:
        sys.stderr.write(proc.stdout)
        sys.stderr.write(proc.stderr)
        fail("%s exited %d" % (rom, proc.returncode))
    return proc.stdout


def command(args):
    proc = subprocess.run([str(arg) for arg in args], cwd=ROOT, text=True,
                          capture_output=True)
    if proc.returncode != 0:
        sys.stderr.write(proc.stdout)
        sys.stderr.write(proc.stderr)
        fail("command exited %d: %s" %
             (proc.returncode, " ".join(str(arg) for arg in args)))
    return proc.stdout


def frame_hashes(output, expected_frames):
    lines = [line for line in output.splitlines()
             if re.match(r"^frame\s+\d+ hash=0x[0-9A-Fa-f]+ "
                         r"fb=0x[0-9A-Fa-f]+$", line)]
    if len(lines) != expected_frames:
        fail("run emitted %d frame hashes, expected %d" %
             (len(lines), expected_frames))
    return lines


def make_bad_level_save(source, destination):
    data = bytearray(source.read_bytes())
    record_count = struct.unpack_from("<I", data, 16)[0]
    for index in range(record_count):
        entry = 40 + index * 56
        if data[entry + 24:entry + 56].split(b"\0", 1)[0] == b"shmup.level":
            payload_offset, payload_size = struct.unpack_from("<II", data,
                                                               entry + 8)
            if payload_size < 8:
                fail("generated level record is too short")
            if payload_size < 104:
                fail("generated level has no complete SPAWN event")
            struct.pack_into("<h", data, payload_offset + 80 + 12, 2048)
            struct.pack_into("<I", data, payload_offset + 12,
                             zlib.crc32(data[payload_offset + 80:
                                             payload_offset + payload_size]))
            struct.pack_into("<I", data, entry + 16,
                             zlib.crc32(data[payload_offset:
                                             payload_offset + payload_size]))
            data_end = struct.unpack_from("<I", data, 24)[0]
            struct.pack_into("<I", data, 28, zlib.crc32(data[40:data_end]))
            struct.pack_into("<I", data, 36, zlib.crc32(data[:36]))
            destination.write_bytes(data)
            return
    fail("generated save has no shmup.level record")


def check_project_level():
    compiler = ROOT / "tools" / "shmup_levelc.py"
    source = ROOT / "games" / "shmup" / "long_level.json"
    symbols = ROOT / "build" / "shmup-v1.syms"

    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        save = tmp / "long.sav"
        packed = tmp / "long.arc1"
        bad_save = tmp / "bad-level.sav"
        command([sys.executable, compiler, source, "--out", save])
        command([CLI, "pack", ROOT / "build" / "shmup.arc1", save,
                 "-o", packed])

        fallback = run("shmup.arc1", [
            "--frames", "1", "--quiet", "--syms", symbols,
            "--vars", "level_loaded,level_error",
        ])
        if "var level_loaded = 1" not in fallback or \
                "var level_error = 0" not in fallback:
            fail("built-in level did not load without a save")

        saved = run("shmup.arc1", [
            "--project", save, "--frames", "3800",
        ])
        embedded = run(packed, ["--frames", "3800"])
        saved_frames = frame_hashes(saved, 3800)
        packed_frames = frame_hashes(embedded, 3800)
        if saved_frames != packed_frames:
            mismatch = next(index for index, (left, right) in
                            enumerate(zip(saved_frames, packed_frames))
                            if left != right)
            fail("Project Store and packed frame %d hashes differ" % mismatch)

        make_bad_level_save(save, bad_save)
        invalid = run("shmup.arc1", [
            "--project", bad_save, "--frames", "1", "--quiet",
            "--syms", symbols, "--vars", "level_loaded,level_error",
        ])
        if "var level_loaded = 0" not in invalid or \
                "var level_error = 2" not in invalid:
            fail("malformed level did not enter the visible level-error state")
    print("shmup project: built-in fallback, malformed-level error, "
          "and saved/packed hashes OK")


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


def quantize_direct_fill(r, g, b):
    """Direct RGB565 fills pass through the XRGB8888 compositor first."""
    return quantize_preview((r >> 3) * 255 // 31,
                            (g >> 2) * 255 // 63,
                            (b >> 3) * 255 // 31)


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

    def check(label, points, rgb, direct_fill=False):
        expected = (quantize_direct_fill(*rgb) if direct_fill
                    else quantize_preview(*rgb))
        for index, (x, y) in enumerate(points):
            actual = pixel(x, y)
            if actual != expected:
                fail("stress %s[%d] at (%d,%d): got %r, expected %r" %
                     (label, index, x, y, actual, expected))

    # Top map layer is solid ground 0x21; these points are not covered by
    # any entity or the HUD.
    check("map", [(5, 300), (955, 300), (5, 220), (955, 220)],
          (31, 60, 54))
    check("hud_backing", [(435, 25)], (5, 9, 16), direct_fill=True)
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
    check_project_level()
    print("shmup limits: stress map layers, player, 32 shots, 64 enemies, "
          "64 enemy shots all visible OK")


if __name__ == "__main__":
    main()
