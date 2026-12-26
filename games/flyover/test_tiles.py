#!/usr/bin/env python3
"""T1 tile tests: deterministic exports, stable ids, overrides, alpha rules.

Standard library only. Run from anywhere:

    python3 games/flyover/test_tiles.py          # fast fixture tests (<30 s)
    python3 games/flyover/test_tiles.py --slow   # adds full 262-tile test
    FLYOVER_SLOW_TESTS=1 python3 games/flyover/test_tiles.py
"""
import contextlib
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
GEN = HERE / "gen_bg_tiles.py"
sys.path.insert(0, str(HERE))
import gen_bg_tiles as gt  # noqa: E402
import jungle_tiles as jt  # noqa: E402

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
    "contact_sheet_jungle_materials.png",
    "contact_sheet_jungle_wang.png",
    "contact_sheet_jungle_placement.png",
    "contact_sheet_jungle_hero_anim.png",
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


def fixture_outputs(out_dir, override_dir, registry=None,
                    include_jungle=False):
    with fixture_maps():
        outputs, new_registry, entries = gt.generate_outputs(
            out_dir, out_dir / "tile_registry.json", override_dir, 32,
            registry or {}, include_jungle=include_jungle)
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


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _mask_bits(mask):
    return (1 if mask & 1 else 0, 1 if mask & 2 else 0,
            1 if mask & 4 else 0, 1 if mask & 8 else 0)


class TilesT1bTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.spec = jt.load_spec()
        cls.result = jt.generate_jungle(32)
        cls.by_name = {e["name"]: e for e in cls.result["entries"]}
        cls.registry = json.loads((HERE / "tile_registry.json").read_text())

    def test_spec_materials_ramps_variants(self):
        self.assertEqual(self.spec["hierarchy"],
                         ["water", "sand", "grass", "jungle_floor"])
        self.assertEqual(self.spec["tile_size"], 32)
        mats = self.spec["materials"]
        for name, cfg in mats.items():
            self.assertGreaterEqual(len(cfg["ramp"]), 3, name)
            self.assertLessEqual(len(cfg["ramp"]), 5, name)
            self.assertGreaterEqual(cfg["variants"], 4, name)
            self.assertLessEqual(cfg["variants"], 6, name)
            self.assertIn("recipe", cfg)
            names = [e["name"] for e in self.result["entries"]
                     if e["meta"].get("kind") == "material"
                     and e["meta"]["material"] == name]
            self.assertEqual(len(names), cfg["variants"], name)
        families = {cfg["family"] for cfg in mats.values()}
        self.assertTrue({"ground", "surface", "roof", "wall"} <= families)
        for m in ("asphalt", "sidewalk", "concrete"):
            self.assertEqual(mats[m]["family"], "surface")
        for m in ("roof_a", "roof_b", "roof_c"):
            self.assertEqual(mats[m]["family"], "roof")
        self.assertEqual(mats["wall_face"]["recipe"], "wall_windows")
        self.assertEqual(mats["wall_south"]["recipe"], "wall_south_slats")

    def test_wang_completeness_and_wang_sets_in_tsx(self):
        pairs = self.spec["wang_pairs"]
        self.assertEqual(len(pairs), 3)
        for low, high in pairs:
            pair = "jungle_{0}_{1}".format(low, high)
            tile_names = [e["name"] for e in self.result["entries"]
                          if e["meta"].get("kind") == "wang"
                          and e["meta"].get("wang_pair") == pair]
            self.assertEqual(len(tile_names), 16, pair)
            masks = sorted(self.by_name[n]["meta"]["mask"] for n in tile_names)
            self.assertEqual(masks, list(range(16)), pair)
        tree = ET.parse(str(HERE / "tileset.tsx"))
        root = tree.getroot()
        self.assertEqual(root.attrib["tilecount"], "369")
        wangsets = root.findall("wangset")
        self.assertEqual(len(wangsets), 3)
        name_by_id = {tid: name for name, tid in self.registry.items()
                      if name != "_meta"}
        for ws, (low, high) in zip(wangsets, pairs):
            self.assertEqual(ws.attrib["type"], "corner")
            self.assertEqual(len(ws.findall("wangcolor")), 2)
            wts = ws.findall("wangtile")
            self.assertEqual(len(wts), 16)
            ids = sorted(int(w.attrib["tileid"]) for w in wts)
            self.assertEqual(ids, sorted(self.registry[
                "jungle_{0}_{1}_w{2:02x}".format(low, high, m)]
                for m in range(16)))
            for w in wts:
                name = name_by_id[int(w.attrib["tileid"])]
                self.assertTrue(name.startswith("jungle_%s_%s_w" % (low, high)))
                parts = w.attrib["wangid"].split(",")
                self.assertEqual(len(parts), 8)
                self.assertEqual(parts[1::2], ["0", "0", "0", "0"])

    def test_wang_edge_compatibility(self):
        data = {e["name"]: e["data"] for e in self.result["entries"]}
        ts = 32
        worst = 0
        for pair in self.result["context"]["wang"]:
            tiles = pair["tiles"]
            for ma in range(16):
                ta = data[tiles[ma]]
                a_tl, a_tr, a_br, a_bl = _mask_bits(ma)
                for mb in range(16):
                    tb = data[tiles[mb]]
                    b_tl, b_tr, b_br, b_bl = _mask_bits(mb)
                    if a_tr == b_tl and a_br == b_bl:
                        # A is left of B: compare A right column with B left.
                        for y in range(ts):
                            ia = (y * ts + (ts - 1)) * 4
                            ib = (y * ts + 0) * 4
                            for c in range(3):
                                worst = max(worst, abs(ta[ia + c] - tb[ib + c]))
                    if a_bl == b_tl and a_br == b_tr:
                        # A is above B: compare A bottom row with B top row.
                        for x in range(ts):
                            ia = ((ts - 1) * ts + x) * 4
                            ib = (0 * ts + x) * 4
                            for c in range(3):
                                worst = max(worst, abs(ta[ia + c] - tb[ib + c]))
        self.assertLessEqual(worst, 2)

    def test_variant_determinism_and_sheets_bytes(self):
        counts = {m: c["variants"] for m, c in self.spec["materials"].items()}
        for material, count in counts.items():
            seen = set()
            for y in range(12):
                for x in range(20):
                    v1 = jt.pick_variant(material, x, y,
                                         variant_counts=counts)
                    v2 = jt.pick_variant(material, x, y, count=count)
                    self.assertEqual(v1, v2)
                    self.assertGreaterEqual(v1, 0)
                    self.assertLess(v1, count)
                    seen.add(v1)
            self.assertGreater(len(seen), 1, material)
            self.assertEqual(jt.tone_map(material, 3, 4),
                             jt.tone_map(material, 3, 4))
        second = jt.generate_jungle(32)
        self.assertEqual(
            [(e["name"], _sha(e["data"])) for e in self.result["entries"]],
            [(e["name"], _sha(e["data"])) for e in second["entries"]])
        sheets1 = jt.build_contact_sheets(32, self.result)
        sheets2 = jt.build_contact_sheets(32, second)
        self.assertEqual(sheets1, sheets2)

    def test_stable_ids_append_only_and_no_duplicate_hashes(self):
        ids = {k: v for k, v in self.registry.items() if k != "_meta"}
        old_names = [
            "sky_crop_m22_v0", "sky_crop_m76_v0", "sky_valley_ma3_v0",
            "strat_cloud_m6e_v0",
        ]
        for name in old_names:
            self.assertEqual(ids[name],
                             {"sky_crop_m22_v0": 0, "sky_crop_m76_v0": 1,
                              "sky_valley_ma3_v0": 2,
                              "strat_cloud_m6e_v0": 261}[name])
        self.assertEqual(len(ids), 369)
        self.assertEqual(sorted(ids.values()), list(range(369)))
        jungle_names = [e["name"] for e in self.result["entries"]]
        self.assertEqual(len(jungle_names), 107)
        for name in jungle_names:
            self.assertIn(name, ids)
            self.assertGreaterEqual(ids[name], 262)
        hashes = [_sha(e["data"]) for e in self.result["entries"]]
        self.assertEqual(len(set(hashes)), len(hashes))
        # append-only assignment keeps old ids and appends at max+1
        old = {k: v for k, v in ids.items()
               if not k.startswith("jungle_")}
        new = gt.assign_registry(old, jungle_names)
        for name, tid in old.items():
            self.assertEqual(new[name], tid)
        self.assertEqual(max(new.values()), 368)

    def test_hero_animated_metadata_and_sets(self):
        sets = self.registry["_meta"]
        self.assertEqual(len(sets["hero_tiles"]), 1)
        hero = sets["hero_tiles"][0]
        self.assertEqual(hero["name"], "jungle_hero_tower")
        self.assertEqual((hero["width"], hero["height"]), (128, 128))
        self.assertEqual((hero["width_cells"], hero["height_cells"]), (4, 4))
        self.assertEqual(hero["id"], self.registry["jungle_hero_tower"])
        anims = sets["animated_tiles"]
        self.assertEqual(len(anims), 1)
        anim = anims[0]
        self.assertEqual(anim["name"], "jungle_water_anim")
        self.assertEqual(anim["period"], 12)
        self.assertEqual(len(anim["frames"]), 4)
        self.assertEqual(anim["frame_ids"],
                         [self.registry[f] for f in anim["frames"]])
        hero_data = self.by_name["jungle_hero_tower"]["data"]
        self.assertEqual(len(hero_data), 128 * 128 * 4)
        self.assertTrue(any(a == 0 for a in hero_data[3::4]))
        self.assertTrue(any(0 < a < 255 for a in hero_data[3::4]))
        self.assertTrue(any(a == 255 for a in hero_data[3::4]))

    def test_tile_size_is_a_parameter(self):
        small = jt.generate_jungle(16)
        by_name = {e["name"]: e for e in small["entries"]}
        self.assertEqual(len(by_name["jungle_water_v0"]["data"]), 16 * 16 * 4)
        self.assertEqual(len(by_name["jungle_water_sand_w05"]["data"]),
                         16 * 16 * 4)
        self.assertEqual(len(by_name["jungle_hero_tower"]["data"]),
                         64 * 64 * 4)
        self.assertEqual(small["sets"]["hero_tiles"][0]["width"], 64)
        w, h, _ = jt.paint_placement(16, small)
        self.assertEqual((w, h), (20 * 16, 12 * 16))

    def test_override_jungle_hero_and_exports_fast(self):
        with tempfile.TemporaryDirectory(prefix="flyover-t1b-") as td:
            td = Path(td)
            out = td / "out"
            empty = td / "empty"
            empty.mkdir()
            base_out, base_reg, base_entries = fixture_outputs(
                out, empty, include_jungle=True)
            self.assertEqual(len(base_reg), 5 + 107)
            self.assertEqual(sorted(base_reg.values()),
                             list(range(len(base_reg))))
            self.assertIn("_meta", json.loads(
                base_out[out / "tile_registry.json"].decode()))
            for name in ("contact_sheet_jungle_materials.png",
                         "contact_sheet_jungle_wang.png",
                         "contact_sheet_jungle_placement.png",
                         "contact_sheet_jungle_hero_anim.png"):
                self.assertIn(out / name, base_out)
            tmp_png = td / "read.png"
            tmp_png.write_bytes(base_out[out / "contact_sheet_jungle_placement.png"])
            w, h, _ = gt.png_read_rgba(tmp_png)
            self.assertEqual((w, h), (20 * 32, 12 * 32))
            second_out, second_reg, _ = fixture_outputs(
                out, empty, registry=base_reg, include_jungle=True)
            self.assertEqual(base_reg, second_reg)
            self.assertEqual(
                {p.name: _sha(d) for p, d in base_out.items()},
                {p.name: _sha(d) for p, d in second_out.items()})

            name = "jungle_water_v0"
            ov = td / "overrides"
            ov.mkdir()
            rid = base_reg[name]
            pixels = bytes((11, 22, 33, 255)) * (32 * 32)
            (ov / (name + ".png")).write_bytes(
                gt.png_encode_rgba(32, 32, pixels))
            ov_out, ov_reg, ov_entries = fixture_outputs(
                out, ov, registry=base_reg, include_jungle=True)
            self.assertEqual(ov_reg[name], rid)
            positions = gt.layout_atlas(ov_entries, 32)[2]
            x, y = positions[rid]
            tmp_png.write_bytes(ov_out[out / "tileset.png"])
            width, height, atlas = gt.png_read_rgba(tmp_png)
            off = (y * width + x) * 4
            self.assertEqual(atlas[off:off + 4], bytes((11, 22, 33, 255)))
            self.assertNotEqual(ov_out[out / "tileset.png"],
                                base_out[out / "tileset.png"])
            self.assertEqual(ov_out[out / "bg_tiles_assets.h"],
                             base_out[out / "bg_tiles_assets.h"])
            self.assertIn("jungle_water_v0", ov_out[out / "tiles.h"].decode())

            bad = td / "badov"
            bad.mkdir()
            (bad / "jungle_hero_tower.png").write_bytes(
                gt.png_encode_rgba(32, 32, pixels))
            with self.assertRaises(ValueError) as cm:
                fixture_outputs(out, bad, registry=base_reg,
                                include_jungle=True)
            self.assertIn("expected 128x128", str(cm.exception))

if __name__ == "__main__":
    unittest.main(verbosity=2)
