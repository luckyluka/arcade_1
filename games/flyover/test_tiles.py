#!/usr/bin/env python3
"""T1 tile tests: deterministic exports, stable ids, overrides, alpha rules.

Standard library only. Run from anywhere:

    python3 games/flyover/test_tiles.py          # fast fixture tests (<30 s)
    python3 games/flyover/test_tiles.py --slow   # adds full 262-tile test
    FLYOVER_SLOW_TESTS=1 python3 games/flyover/test_tiles.py
"""
import contextlib
import json
import os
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

RUN_SLOW = os.environ.get("FLYOVER_SLOW_TESTS", "") not in ("", "0")
if "--slow" in sys.argv:
    RUN_SLOW = True
    sys.argv.remove("--slow")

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


def small_fixture_maps():
    """Tiny deterministic maps: 5 unique tiles total, rendered in <1 s."""
    cols, rows = gt.COLS, gt.ROWS
    sky = [[0] * cols for _ in range(rows)]
    farm = [[0] * cols for _ in range(rows)]
    forest = [[0] * cols for _ in range(rows)]
    strat = [[0] * cols for _ in range(rows)]
    strat[0][0] = 1
    return {"sky": sky, "farm": farm, "forest": forest, "strat": strat}


@contextlib.contextmanager
def fixture_maps():
    old = gt.make_maps
    gt.make_maps = small_fixture_maps
    try:
        yield
    finally:
        gt.make_maps = old


def fixture_outputs(out_dir, override_dir, registry=None):
    with fixture_maps():
        outputs, new_registry, entries = gt.generate_outputs(
            out_dir, out_dir / "tile_registry.json", override_dir, 32,
            registry or {})
    return outputs, new_registry, entries


def write_outputs(outputs):
    for path, data in outputs.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)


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
        with tempfile.TemporaryDirectory(prefix="flyover-t1a-fast-") as td:
            td = Path(td)
            out = td / "out"
            empty = td / "empty"
            empty.mkdir()
            first, reg1, _ = fixture_outputs(out, empty)
            self.assertEqual(len(reg1), 5)
            self.assertEqual(sorted(reg1.values()), list(range(5)))
            first_bytes = {p.name: data for p, data in first.items()}

            second, reg2, _ = fixture_outputs(out, empty, reg1)
            self.assertEqual(reg1, reg2)
            second_bytes = {p.name: data for p, data in second.items()}
            self.assertEqual(first_bytes, second_bytes)
            self.assertEqual(
                json.loads(first[out / "tile_registry.json"].decode()), reg1)

    def test_override_replaces_its_tile(self):
        name = "sky_valley_m00_v0"
        override_rgba = bytearray(bytes((9, 8, 7, 255)) * (32 * 32))
        override_rgba[0:4] = bytes((1, 2, 3, 255))
        with tempfile.TemporaryDirectory(prefix="flyover-t1a-ov-") as td:
            td = Path(td)
            out = td / "out"
            ov = td / "overrides"
            ov.mkdir()
            (ov / (name + ".png")).write_bytes(
                gt.png_encode_rgba(32, 32, bytes(override_rgba)))

            # baseline without override
            empty = td / "no_ov"
            empty.mkdir()
            base_out, base_reg, _ = fixture_outputs(out, empty)
            self.assertIn(name, base_reg)
            proc_out, proc_reg, _ = fixture_outputs(out, ov)
            self.assertEqual(proc_reg[name], base_reg[name])
            write_outputs(proc_out)
            tid = proc_reg[name]
            width, height, atlas = gt.png_read_rgba(out / "tileset.png")
            self.assertEqual(width, 16 * 32)
            col = tid % gt.ATLAS_COLS
            row = tid // gt.ATLAS_COLS
            off = ((row * 32) * width + col * 32) * 4
            self.assertEqual(atlas[off:off + 4], bytes((1, 2, 3, 255)))
            self.assertNotEqual(proc_out[out / "tileset.png"],
                                base_out[out / "tileset.png"])
            header = proc_out[out / "bg_tiles_assets.h"].decode()
            self.assertIn("0xFF030201u", header)
            self.assertNotEqual(proc_out[out / "bg_tiles_assets.h"],
                                base_out[out / "bg_tiles_assets.h"])

    def test_wrong_size_override_rejected(self):
        with tempfile.TemporaryDirectory(prefix="flyover-t1a-bad-") as td:
            td = Path(td)
            out = td / "out"
            ov = td / "overrides"
            ov.mkdir()
            (ov / "sky_valley_m00_v0.png").write_bytes(
                gt.png_encode_rgba(16, 16, bytes((1, 2, 3, 255)) * 256))
            with self.assertRaises(ValueError) as cm:
                fixture_outputs(out, ov)
            self.assertIn("expected 32x32", str(cm.exception))

    @unittest.skipUnless(RUN_SLOW, "slow full test: use --slow or FLYOVER_SLOW_TESTS=1")
    def test_full_generation_slow(self):
        with tempfile.TemporaryDirectory(prefix="flyover-t1a-slow-") as td:
            td = Path(td)
            out = td / "out"
            empty = td / "empty"
            empty.mkdir()
            proc = run_gen("--out-dir", out, "--override-dir", empty)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            for name in OUTPUT_NAMES:
                self.assertEqual((out / name).read_bytes(),
                                 (HERE / name).read_bytes(), name)


if __name__ == "__main__":
    unittest.main(verbosity=2)
