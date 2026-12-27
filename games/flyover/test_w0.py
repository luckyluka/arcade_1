#!/usr/bin/env python3
"""Fast W0 tests: tmx2c validation, determinism and timeline edits.

Standard library only.  Run from anywhere:

    python3 games/flyover/test_w0.py
"""
import base64
import copy
import json
import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
TMX2C = HERE / "tmx2c.py"
MAP = HERE / "w0_stage.tmj"
TIMELINE = HERE / "w0_timeline.json"
TSX = HERE / "tileset.tsx"


def load_map():
    doc = json.loads(MAP.read_text(encoding="utf-8"))
    # Tests write copies into a temp dir; reference the real tileset.
    doc["tilesets"][0]["source"] = str(TSX.resolve())
    return doc


def load_timeline():
    return json.loads(TIMELINE.read_text(encoding="utf-8"))


def layer(doc, name):
    for item in doc["layers"]:
        if item.get("name") == name:
            return item
    raise KeyError(name)


def objects(doc):
    return layer(doc, "objects")["objects"]


class W0CompileTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def compile(self, doc=None, timeline=None, check=False, out_name="out.h"):
        map_path = self.dir / "map.tmj"
        tl_path = self.dir / "timeline.json"
        out_path = self.dir / out_name
        map_path.write_text(json.dumps(doc if doc is not None else load_map()),
                            encoding="utf-8")
        tl_path.write_text(
            json.dumps(timeline if timeline is not None else load_timeline()),
            encoding="utf-8")
        cmd = [sys.executable, str(TMX2C)]
        if check:
            cmd.append("--check")
        cmd += [str(map_path), str(tl_path), str(out_path)]
        return subprocess.run(cmd, text=True, capture_output=True), out_path

    def assert_error(self, doc=None, timeline=None, needle=""):
        proc, _ = self.compile(doc=doc, timeline=timeline)
        self.assertNotEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn(needle, proc.stderr)

    def test_default_map_compiles_30x90(self):
        proc, out = self.compile()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        text = out.read_text(encoding="utf-8")
        self.assertIn("#define W0_MAP_W 30\n", text)
        self.assertIn("#define W0_MAP_H 90\n", text)
        self.assertIn("static const unsigned short w0_ground_cells"
                      "[W0_MAP_LAYER_LEN]", text)
        self.assertIn("static const unsigned short w0_tall_cells"
                      "[W0_MAP_LAYER_LEN]", text)
        doc = load_map()
        self.assertEqual(doc["width"], 30)
        self.assertEqual(doc["height"], 90)
        self.assertEqual([l["name"] for l in doc["layers"]],
                         ["ground", "tall", "objects"])

    def test_deterministic_bytes_and_check_mode(self):
        proc1, out = self.compile(out_name="a.h")
        self.assertEqual(proc1.returncode, 0, proc1.stderr)
        data = out.read_bytes()
        proc2, _ = self.compile(check=True, out_name="a.h")
        self.assertEqual(proc2.returncode, 0, proc2.stderr)
        self.assertIn("matches", proc2.stdout)
        proc3, _ = self.compile(out_name="b.h")
        self.assertEqual(proc3.returncode, 0, proc3.stderr)
        self.assertEqual(data, (self.dir / "b.h").read_bytes())
        # A stale header is detected.
        out.write_bytes(data + b"/* stale */\n")
        proc4, _ = self.compile(check=True, out_name="a.h")
        self.assertEqual(proc4.returncode, 1)
        self.assertIn("stale", proc4.stderr)

    def test_timeline_edit_changes_header_without_code_edit(self):
        doc = load_map()
        _, out = self.compile(doc=doc, out_name="before.h")
        before = out.read_text(encoding="utf-8")
        tl = load_timeline()
        tl["air_wave"].update({"trigger_scroll": 300, "enemy": "weaver",
                               "count": 5, "spacing": 80, "side": "right"})
        tl["stage_clear"]["trigger_scroll"] = 2000
        _, out = self.compile(doc=doc, timeline=tl, out_name="after.h")
        after = out.read_text(encoding="utf-8")
        self.assertNotEqual(before, after)
        self.assertIn("#define W0_AIR_TRIGGER 300\n", after)
        self.assertIn("#define W0_AIR_ENEMY 1 /* weaver */\n", after)
        self.assertIn("#define W0_AIR_COUNT 5\n", after)
        self.assertIn("#define W0_AIR_SPACING 80\n", after)
        self.assertIn("#define W0_AIR_SIDE 1 /* right */\n", after)
        self.assertIn("#define W0_CLEAR_TRIGGER 2000\n", after)
        # Same map cells, same tile set: only timeline constants moved.
        self.assertIn("w0_ground_cells", before)
        self.assertIn("w0_ground_cells", after)

    def test_base64_zlib_tile_layer_is_accepted(self):
        doc = load_map()
        ground = layer(doc, "ground")
        raw = b"".join(int(v).to_bytes(4, "little") for v in ground["data"])
        ground.pop("data")
        ground["encoding"] = "base64"
        ground["compression"] = "zlib"
        ground["data"] = base64.b64encode(zlib.compress(raw)).decode("ascii")
        proc, _ = self.compile(doc=doc)
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_bad_tile_id_rejected(self):
        doc = load_map()
        layer(doc, "ground")["data"][0] = 10000
        self.assert_error(doc=doc, needle="outside 0..448")

    def test_ground_must_be_opaque_and_tall_alpha(self):
        doc = load_map()
        layer(doc, "ground")["data"][0] = 428 + 1   # alpha jungle tile
        self.assert_error(doc=doc, needle="ground layer needs 'opaque'")
        doc = load_map()
        layer(doc, "tall")["data"][0] = 262 + 1     # opaque water
        self.assert_error(doc=doc, needle="tall layer needs 'alpha'")

    def test_ground_cannot_be_empty(self):
        doc = load_map()
        layer(doc, "ground")["data"][0] = 0
        self.assert_error(doc=doc, needle="ground layer has an empty cell")

    def test_diagonal_flip_rejected(self):
        doc = load_map()
        layer(doc, "ground")["data"][0] |= 0x20000000
        self.assert_error(doc=doc, needle="diagonal flips")

    def test_layer_size_mismatch_rejected(self):
        doc = load_map()
        layer(doc, "ground")["data"].pop()
        self.assert_error(doc=doc, needle="expected 2700")

    def test_multi_cell_tile_rejected(self):
        doc = load_map()
        layer(doc, "ground")["data"][0] = 368 + 1   # 4x4 hero tower
        self.assert_error(doc=doc, needle="multi-cell")

    def test_object_out_of_bounds_rejected(self):
        doc = load_map()
        objects(doc)[0]["x"] = 30 * 32 - 4
        self.assert_error(doc=doc, needle="outside map")

    def test_timeline_validation(self):
        tl = load_timeline()
        tl["air_wave"]["enemy"] = "ufo"
        self.assert_error(timeline=tl, needle="air_wave.enemy")

        tl = load_timeline()
        tl["ground_target"] = "no_such_object"
        self.assert_error(timeline=tl, needle="not an object")

        tl = load_timeline()
        tl["stage_clear"]["trigger_scroll"] = 100
        self.assert_error(timeline=tl, needle="must not precede")

        tl = load_timeline()
        tl["air_wave"]["count"] = 0
        self.assert_error(timeline=tl, needle="count")

        tl = load_timeline()
        tl["extra"] = 1
        self.assert_error(timeline=tl, needle="unknown field")

        doc = load_map()
        objects(doc)[0]["type"] = "decoration"
        self.assert_error(doc=doc, needle="not ground_target")

        doc = load_map()
        del objects(doc)[0]
        self.assert_error(doc=doc, needle="objects layer is empty")


if __name__ == "__main__":
    unittest.main(verbosity=2)
