#!/usr/bin/env python3
"""T1a tests: deterministic exports, stable ids, overrides, alpha rules.

Standard library only. Run from anywhere:

    python3 games/flyover/test_tiles.py
"""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
GEN = HERE / "gen_bg_tiles.py"
sys.path.insert(0, str(HERE))
import gen_bg_tiles as gt  # noqa: E402

OUTPUT_NAMES = (
    "bg_tiles_assets.h",
    "tile_registry.json",
    "tileset.png",
    "tileset.tsx",
    "tiles.h",
    "contact_sheet_sky.png",
    "contact_sheet_farm.png",
    "contact_sheet_forest.png",
    "contact_sheet_strat.png",
)


def run_gen(*args):
    return subprocess.run(
        [sys.executable, str(GEN)] + [str(a) for a in args],
        cwd=str(REPO), text=True,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def snapshot(out_dir):
    result = {}
    for name in OUTPUT_NAMES:
        path = out_dir / name
        if path.exists():
            result[name] = path.read_bytes()
    return result


class TilesT1aTests(unittest.TestCase):
    def test_registry_preserves_old_ids_and_appends_new(self):
        old = {"old_tile": 7, "another": 2}
        new = gt.assign_registry(old, ["old_tile", "new_tile", "another", "later"])
        self.assertEqual(new["old_tile"], 7)
        self.assertEqual(new["another"], 2)
        self.assertEqual(new["new_tile"], 8)
        self.assertEqual(new["later"], 9)
        self.assertEqual(old, {"old_tile": 7, "another": 2})

    def test_alpha_rule_validation(self):
        path = Path("override.png")
        opaque = bytes((1, 2, 3, 255)) * 16
        gt.validate_override_alpha(path, "opaque", opaque)
        with self.assertRaises(ValueError):
            gt.validate_override_alpha(path, "opaque",
                                       bytes((1, 2, 3, 254)) * 16)
        mixed = bytes((1, 2, 3, 255)) * 8 + bytes((1, 2, 3, 0)) * 8
        gt.validate_override_alpha(path, "alpha", mixed)
        with self.assertRaises(ValueError):
            gt.validate_override_alpha(path, "alpha", opaque)
        with self.assertRaises(ValueError):
            gt.validate_override_alpha(path, "alpha",
                                       bytes((1, 2, 3, 0)) * 16)

    def test_determinism_and_stable_ids(self):
        with tempfile.TemporaryDirectory(prefix="flyover-t1a-") as td:
            td = Path(td)
            out = td / "out"
            empty_overrides = td / "no_overrides"
            empty_overrides.mkdir()
            args = ("--out-dir", out, "--override-dir", empty_overrides)

            proc = run_gen(*args)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            first = snapshot(out)
            self.assertEqual(sorted(first), sorted(OUTPUT_NAMES))
            registry = json.loads((out / "tile_registry.json").read_text())
            self.assertEqual(len(registry), 262)
            self.assertEqual(sorted(registry.values()), list(range(262)))
            self.assertEqual((out / "tile_registry.json").read_bytes(),
                             (HERE / "tile_registry.json").read_bytes())
            self.assertEqual((out / "bg_tiles_assets.h").read_bytes(),
                             (HERE / "bg_tiles_assets.h").read_bytes())

            proc = run_gen(*args)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            second = snapshot(out)
            self.assertEqual(first, second)
            self.assertEqual(
                json.loads((out / "tile_registry.json").read_text()), registry)

            check = run_gen("--check", *args)
            self.assertEqual(check.returncode, 0, check.stderr)

    def test_override_replaces_its_tile(self):
        name = "sky_valley_m00_v0"
        override_rgba = bytearray(bytes((9, 8, 7, 255)) * (32 * 32))
        override_rgba[0:4] = bytes((1, 2, 3, 255))
        with tempfile.TemporaryDirectory(prefix="flyover-t1a-ov-") as td:
            td = Path(td)
            out = td / "out"
            ov = td / "overrides"
            out.mkdir()
            ov.mkdir()
            shutil.copyfile(HERE / "tile_registry.json", out / "tile_registry.json")
            (ov / (name + ".png")).write_bytes(
                gt.png_encode_rgba(32, 32, bytes(override_rgba)))

            proc = run_gen("--out-dir", out, "--override-dir", ov)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            registry = json.loads((out / "tile_registry.json").read_text())
            tid = registry[name]
            width, height, atlas = gt.png_read_rgba(out / "tileset.png")
            self.assertEqual((width, height), (512, 544))
            col = tid % gt.ATLAS_COLS
            row = tid // gt.ATLAS_COLS
            off = ((row * 32) * width + col * 32) * 4
            self.assertEqual(atlas[off:off + 4], bytes((1, 2, 3, 255)))
            self.assertNotEqual((out / "tileset.png").read_bytes(),
                                (HERE / "tileset.png").read_bytes())
            header = (out / "bg_tiles_assets.h").read_text()
            self.assertIn("0xFF030201u", header)
            self.assertNotEqual((out / "bg_tiles_assets.h").read_bytes(),
                                (HERE / "bg_tiles_assets.h").read_bytes())

    def test_wrong_size_override_rejected(self):
        with tempfile.TemporaryDirectory(prefix="flyover-t1a-bad-") as td:
            td = Path(td)
            out = td / "out"
            ov = td / "overrides"
            ov.mkdir()
            (ov / "sky_valley_m00_v0.png").write_bytes(
                gt.png_encode_rgba(16, 16, bytes((1, 2, 3, 255)) * 256))
            proc = run_gen("--out-dir", out, "--override-dir", ov)
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("expected 32x32", proc.stderr)
            self.assertFalse(out.exists() and list(out.iterdir()))


if __name__ == "__main__":
    unittest.main(verbosity=2)
