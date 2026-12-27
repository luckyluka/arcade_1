#!/usr/bin/env python3
"""T1/T2 tile tests: deterministic exports, stable ids, overrides, alpha
rules, jungle kits, stamps, road compatibility and screen mock.

Standard library only. Run from anywhere:

    python3 games/flyover/test_tiles.py          # fast fixture tests (<30 s)
    python3 games/flyover/test_tiles.py --slow   # adds full generation check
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
import jungle_kits as jk  # noqa: E402
sys.path.insert(0, str(REPO / "tools"))
import stamp_paint as sp  # noqa: E402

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
    "contact_sheet_jungle_stamps.png",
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
        if include_jungle:
            old_gen = jt.generate_jungle
            jt.generate_jungle = lambda ts, spec_path=None: cached_jungle(ts)
            try:
                outputs, new_registry, entries = gt.generate_outputs(
                    out_dir, out_dir / "tile_registry.json", override_dir, 32,
                    registry or {}, include_jungle=True)
            finally:
                jt.generate_jungle = old_gen
        else:
            outputs, new_registry, entries = gt.generate_outputs(
                out_dir, out_dir / "tile_registry.json", override_dir, 32,
                registry or {}, include_jungle=False)
    return outputs, new_registry, entries


def write_outputs(outputs):
    for path, data in outputs.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)


_JUNGLE_CACHE = {}
_JUNGLE_GEN = jt.generate_jungle


def _clone_jungle(result):
    return {
        "entries": [{"name": e["name"], "meta": dict(e["meta"]),
                     "data": e["data"]} for e in result["entries"]],
        "sets": result["sets"],
        "wang_sets": result["wang_sets"],
        "context": result["context"],
    }


def cached_jungle(ts=32):
    key = int(ts)
    if key not in _JUNGLE_CACHE:
        _JUNGLE_CACHE[key] = _JUNGLE_GEN(key)
    return _clone_jungle(_JUNGLE_CACHE[key])


def _luminance_stats(data):
    vals = [0.299 * data[i] + 0.587 * data[i + 1] + 0.114 * data[i + 2]
            for i in range(0, len(data), 4)]
    mean = sum(vals) / float(len(vals))
    var = sum((v - mean) * (v - mean) for v in vals) / float(len(vals))
    return mean, var ** 0.5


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
        cls.result = cached_jungle(32)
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
        self.assertEqual(root.attrib["tilecount"], "449")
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
        self.assertEqual(len(ids), 449)
        self.assertEqual(sorted(ids.values()), list(range(449)))
        jungle_names = [e["name"] for e in self.result["entries"]]
        self.assertEqual(len(jungle_names), 187)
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
        self.assertEqual(max(new.values()), 448)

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
        self.assertEqual(len(by_name["jungle_road_straight_h"]["data"]),
                         16 * 16 * 4)
        self.assertEqual(len(by_name["jungle_tree_a_2x2"]["data"]),
                         32 * 32 * 4)
        self.assertEqual(by_name["jungle_tree_a_2x2"]["meta"]["width_cells"], 2)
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
            self.assertEqual(len(base_reg), 5 + 187)
            self.assertEqual(sorted(base_reg.values()),
                             list(range(len(base_reg))))
            self.assertIn("_meta", json.loads(
                base_out[out / "tile_registry.json"].decode()))
            for name in ("contact_sheet_jungle_materials.png",
                         "contact_sheet_jungle_wang.png",
                         "contact_sheet_jungle_placement.png",
                         "contact_sheet_jungle_hero_anim.png",
                         "contact_sheet_jungle_stamps.png"):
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


class TilesT1cTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.spec = jt.load_spec()
        cls.result = cached_jungle(32)
        cls.data = {e["name"]: e["data"] for e in cls.result["entries"]}

    def test_variant_mean_and_contrast_equalised(self):
        for mat, cfg in self.spec["materials"].items():
            means = []
            stds = []
            for v in range(cfg["variants"]):
                mean, std = _luminance_stats(
                    self.data["jungle_%s_v%d" % (mat, v)])
                means.append(mean)
                stds.append(std)
            self.assertLessEqual(max(means) - min(means), 2.0,
                                 "%s mean luminance spread" % mat)
            self.assertLessEqual(max(stds) - min(stds), 2.5,
                                 "%s contrast spread" % mat)
        # Asphalt is deliberately a calm, low-contrast fine grain.
        for v in range(self.spec["materials"]["asphalt"]["variants"]):
            _, std = _luminance_stats(
                self.data["jungle_asphalt_v%d" % v])
            self.assertLessEqual(std, 2.0)

    def test_variant_edge_compatibility_all_sides(self):
        ts = 32
        for mat, cfg in self.spec["materials"].items():
            tiles = [self.data["jungle_%s_v%d" % (mat, v)]
                     for v in range(cfg["variants"])]
            total = 0
            count = 0
            for a in range(len(tiles)):
                for b in range(len(tiles)):
                    if a == b:
                        continue
                    ta, tb = tiles[a], tiles[b]
                    # all four side pairings (right/left, left/right,
                    # bottom/top, top/bottom)
                    for y in range(ts):
                        ia_r = (y * ts + ts - 1) * 4
                        ib_l = (y * ts) * 4
                        ia_l = (y * ts) * 4
                        ib_r = (y * ts + ts - 1) * 4
                        for side_a, side_b in ((ia_r, ib_l), (ia_l, ib_r)):
                            for c in range(3):
                                total += abs(ta[side_a + c] -
                                             tb[side_b + c])
                                count += 1
                    for x in range(ts):
                        ia_b = ((ts - 1) * ts + x) * 4
                        ib_t = x * 4
                        ia_t = x * 4
                        ib_b = ((ts - 1) * ts + x) * 4
                        for side_a, side_b in ((ia_b, ib_t), (ia_t, ib_b)):
                            for c in range(3):
                                total += abs(ta[side_a + c] -
                                             tb[side_b + c])
                                count += 1
            mean_diff = total / float(count)
            self.assertLessEqual(mean_diff, 1.0,
                                 "%s edge mean diff %.3f" % (mat, mean_diff))

    def test_painted_field_has_no_tile_grid(self):
        ts = 32
        field_w, field_h = 20, 12
        for mat in ("water", "sand", "grass", "jungle_floor", "asphalt"):
            w, h, rgba = jt.paint_material_field(
                ts, self.result, mat, field_w, field_h)
            self.assertEqual((w, h), (field_w * ts, field_h * ts))
            means = [[0.0] * field_w for _ in range(field_h)]
            for gy in range(field_h):
                for gx in range(field_w):
                    s = 0.0
                    for y in range(ts):
                        base = ((gy * ts + y) * w + gx * ts) * 4
                        for x in range(ts):
                            i = base + x * 4
                            s += (0.299 * rgba[i] + 0.587 * rgba[i + 1] +
                                  0.114 * rgba[i + 2])
                    means[gy][gx] = s / float(ts * ts)

            def lag_energy(d):
                total = 0.0
                n = 0
                for y in range(field_h):
                    for x in range(field_w - d):
                        e = means[y][x + d] - means[y][x]
                        total += e * e
                        n += 1
                for y in range(field_h - d):
                    for x in range(field_w):
                        e = means[y + d][x] - means[y][x]
                        total += e * e
                        n += 1
                return total / float(n)

            e_tile = lag_energy(1)  # 32 px lag
            e_other = sum(lag_energy(d) for d in range(2, 6)) / 4.0
            ratio = e_tile / max(e_other, 1e-9)
            self.assertLessEqual(ratio, 0.5,
                                 "%s 32px-lag grid ratio %.3f" % (mat, ratio))

    def test_existing_biomes_artifacts_unchanged(self):
        expected = {
            "bg_tiles_assets.h":
                "737818f404570c31d691fb220c26285061050c5d5aa25812f94a052e29344836",
            "contact_sheet_sky.png":
                "6f273d4941f7b0f110eadaab9f6cb72b6d54491f70225998a1a8136968099654",
            "contact_sheet_farm.png":
                "c431fe918d8d2c3599dac10602685421c75b71239b39583df0be93c6ccd2f40b",
            "contact_sheet_forest.png":
                "c9c58245e5e2627a5f2c746966f91fa1f0df31c218da840765b2563520c1dff5",
            "contact_sheet_strat.png":
                "4a7df96b6a8be29f8703321679aba03c8606ac8716e13775a3bf2eef78367239",
        }
        for name, digest in expected.items():
            self.assertEqual(_sha((HERE / name).read_bytes()), digest, name)


T2_ROAD_NAMES = {"jungle_road_%s" % piece for piece in jk.ROAD_PIECES}
T2_ROOF_NAMES = {
    "jungle_bld_roof_%s_%s" % (rtype, part)
    for rtype in jk.ROOF_TYPES for part in jk.ROOF_PARTS
}
T2_WALL_NAMES = (
    {"jungle_bld_wall_win_%s" % style for style in jk.WALL_STYLES} |
    {"jungle_bld_wall_south"}
)
T2_DETAIL_NAMES = {"jungle_roof_%s" % k
                   for k in ("ac", "tank", "vent", "antenna")}
T2_TREE_NAMES = {
    "jungle_tree_a_1x1", "jungle_tree_b_1x1",
    "jungle_tree_a_2x2", "jungle_tree_b_2x2",
    "jungle_tree_trunk", "jungle_tree_shadow",
}
T2_SHORE_NAMES = {
    "jungle_shore_foam", "jungle_shore_wet_sand", "jungle_shore_rocks",
}
T2_BANK_NAMES = {"jungle_bank_cliff_%s" % side for side in "nesw"}
T2_RUNWAY_NAMES = {
    "jungle_runway_h", "jungle_runway_v",
    "jungle_runway_end_w", "jungle_runway_end_e",
}
T2_PARKING_NAMES = {
    "jungle_parking_blank", "jungle_parking_bay_h",
    "jungle_parking_bay_v", "jungle_parking_corner",
}
T2_KIT_NAMES = (
    T2_ROAD_NAMES | T2_ROOF_NAMES | T2_WALL_NAMES | T2_DETAIL_NAMES |
    T2_TREE_NAMES | T2_SHORE_NAMES | T2_BANK_NAMES |
    T2_RUNWAY_NAMES | T2_PARKING_NAMES
)


class TilesT2Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.spec = jt.load_spec()
        cls.result = cached_jungle(32)
        cls.ctx = cls.result["context"]
        cls.stamps = cls.ctx["stamps"]
        cls.entries = cls.result["entries"]
        cls.by_name = {e["name"]: e for e in cls.entries}
        cls.data = {e["name"]: e["data"] for e in cls.entries}
        cls.meta = {e["name"]: e["meta"] for e in cls.entries}
        cls.registry = json.loads((HERE / "tile_registry.json").read_text())
        cls.ids = {k: v for k, v in cls.registry.items() if k != "_meta"}
        cls.sample_map = sp.load_map(
            HERE / "sample_screen_map.txt", cls.stamps)

    def test_t2_kit_inventory_and_stamp_references(self):
        self.assertEqual(len(T2_KIT_NAMES), 80)
        kit_names = {name for name, meta in self.meta.items()
                     if meta.get("kind") == "kit"}
        self.assertEqual(kit_names, T2_KIT_NAMES)
        self.assertEqual(len([n for n in self.meta
                              if n.startswith("jungle_")]), 187)
        self.assertEqual(len(self.ids), 449)
        self.assertEqual(sorted(self.ids.values()), list(range(449)))
        # old T1 jungle ids stay put; T2 appends after them
        self.assertEqual(self.ids["jungle_water_v0"], 262)
        self.assertEqual(self.ids["jungle_hero_tower"], 368)
        for name in kit_names:
            self.assertGreaterEqual(self.ids[name], 369)
        self.assertEqual(max(self.ids.values()), 448)
        # every kit tile is referenced by stamps.yaml and vice versa
        referenced = set()
        for stamp in self.stamps["by_name"].values():
            for matrix in stamp["layers"].values():
                for row in matrix:
                    for cell in row:
                        if cell != ".":
                            referenced.add(cell)
        self.assertEqual(referenced, kit_names)
        # inventory categories present in the required quantities
        self.assertEqual(len(T2_ROAD_NAMES), 23)
        self.assertEqual(len(T2_ROOF_NAMES), 27)
        self.assertEqual(len(T2_WALL_NAMES), 5)
        self.assertEqual(len(T2_DETAIL_NAMES), 4)
        self.assertEqual(len(T2_TREE_NAMES), 6)
        self.assertEqual(len(T2_SHORE_NAMES), 3)
        self.assertEqual(len(T2_BANK_NAMES), 4)
        self.assertEqual(len(T2_RUNWAY_NAMES), 4)
        self.assertEqual(len(T2_PARKING_NAMES), 4)

    def test_jungle_alpha_rules_and_t2_override_checks(self):
        for entry in self.entries:
            meta = entry["meta"]
            data = entry["data"]
            name = entry["name"]
            want = "opaque" if meta["layer"] == "ground" else "alpha"
            self.assertEqual(meta["alpha_class"], want, name)
            jk.validate_entry_alpha(meta, data)
            alphas = data[3::4]
            if want == "opaque":
                self.assertTrue(all(a == 255 for a in alphas), name)
            else:
                self.assertTrue(any(a < 255 for a in alphas), name)
                self.assertTrue(any(a > 0 for a in alphas), name)
        road_alphas = self.data["jungle_road_straight_h"][3::4]
        self.assertTrue(all(a == 255 for a in road_alphas))
        shadow_alphas = self.data["jungle_tree_shadow"][3::4]
        self.assertTrue(any(a == 0 for a in shadow_alphas))
        self.assertTrue(any(0 < a < 255 for a in shadow_alphas))
        crown_alphas = self.data["jungle_tree_a_2x2"][3::4]
        self.assertTrue(any(a == 0 for a in crown_alphas))
        self.assertTrue(any(a == 255 for a in crown_alphas))
        # override alpha rules use the same class: transparent ground or
        # opaque alpha tile must both be rejected.
        bad_ground = bytes((1, 2, 3, 254)) * (32 * 32)
        with self.assertRaises(ValueError):
            gt.validate_override_alpha(
                Path("jungle_road_straight_h.png"),
                self.meta["jungle_road_straight_h"]["alpha_class"],
                bad_ground)
        opaque_alpha = bytes((1, 2, 3, 255)) * (32 * 32)
        with self.assertRaises(ValueError):
            gt.validate_override_alpha(
                Path("jungle_tree_shadow.png"),
                self.meta["jungle_tree_shadow"]["alpha_class"],
                opaque_alpha)

    def test_stamp_sizes_footprints_and_sheet(self):
        ts = 32
        self.assertEqual(len(self.stamps["by_name"]), 53)
        self.assertEqual(set(self.stamps["order"]),
                         set(self.stamps["by_name"]))
        for name in self.stamps["order"]:
            stamp = self.stamps["by_name"][name]
            self.assertGreater(stamp["width"], 0, name)
            self.assertGreater(stamp["height"], 0, name)
            self.assertTrue(stamp["layers"], name)
            for layer, matrix in stamp["layers"].items():
                self.assertIn(layer, jk.STAMP_LAYER_ORDER)
                self.assertEqual(len(matrix), stamp["height"], name)
                for row in matrix:
                    self.assertEqual(len(row), stamp["width"], name)
                    for cell in row:
                        if cell == ".":
                            continue
                        self.assertIn(cell, self.meta, (name, cell))
                        meta = self.meta[cell]
                        self.assertEqual(meta["layer"], layer, name)
                        want = "opaque" if layer == "ground" else "alpha"
                        self.assertEqual(meta["alpha_class"], want, name)
                        cw = meta.get("width_cells", 1)
                        ch = meta.get("height_cells", 1)
                        self.assertLessEqual(cw, stamp["width"], name)
                        self.assertLessEqual(ch, stamp["height"], name)
            w, h, rgba = jk.render_stamp_prefab(
                stamp, self.data, self.meta, ts)
            self.assertEqual((w, h),
                             (stamp["width"] * ts, stamp["height"] * ts))
            self.assertEqual(len(rgba), w * h * 4)
            self.assertTrue(any(a > 0 for a in rgba[3::4]), name)
        # tile pixel sizes match cell footprint metadata
        for name in T2_KIT_NAMES:
            meta = self.meta[name]
            self.assertEqual(meta["width"], meta["width_cells"] * ts)
            self.assertEqual(meta["height"], meta["height_cells"] * ts)
            self.assertEqual(len(self.data[name]),
                             meta["width"] * meta["height"] * 4)
        self.assertEqual(
            (self.meta["jungle_tree_a_2x2"]["width_cells"],
             self.meta["jungle_tree_a_2x2"]["height_cells"]), (2, 2))
        self.assertEqual(len(self.data["jungle_tree_a_2x2"]), 64 * 64 * 4)
        for name in T2_KIT_NAMES - {"jungle_tree_a_2x2",
                                    "jungle_tree_b_2x2"}:
            self.assertEqual(
                (self.meta[name]["width_cells"],
                 self.meta[name]["height_cells"]), (1, 1), name)
        for name in ("jungle_tree_a_2x2", "jungle_tree_b_2x2"):
            self.assertEqual(
                (self.meta[name]["width_cells"],
                 self.meta[name]["height_cells"]), (2, 2), name)
        # multi-cell footprints occupy only their top-left matrix cell
        for stamp_name in ("tree_a_2x2", "tree_b_2x2"):
            stamp = self.stamps["by_name"][stamp_name]
            self.assertEqual(stamp["width"], 2)
            self.assertEqual(stamp["height"], 2)
            tall = stamp["layers"]["tall"]
            self.assertEqual(tall[1][1], ".")
            self.assertTrue(tall[0][0].endswith("_2x2"))
        # contact sheet renders every stamp deterministically
        sheet1 = jk.make_stamps_sheet(ts, self.result)
        sheet2 = jk.make_stamps_sheet(ts, self.result)
        self.assertEqual(sheet1, sheet2)
        self.assertGreater(sheet1[0], 0)
        self.assertGreater(sheet1[1], 0)

    def test_road_piece_edge_compatibility(self):
        ts = 32
        road_names = {name for name in self.meta
                      if name.startswith("jungle_road_")}
        self.assertEqual(road_names, T2_ROAD_NAMES)
        canonical = self.data["jungle_road_straight_h"]

        def edges(data):
            top = data[0:ts * 4]
            bottom = data[(ts - 1) * ts * 4:ts * ts * 4]
            left = b"".join(data[(y * ts) * 4:(y * ts) * 4 + 4]
                            for y in range(ts))
            right = b"".join(data[(y * ts + ts - 1) * 4:(y * ts + ts) * 4]
                             for y in range(ts))
            return top, bottom, left, right

        canonical_edges = edges(canonical)
        for name in road_names:
            data = self.data[name]
            self.assertTrue(all(a == 255 for a in data[3::4]), name)
            self.assertEqual(edges(data), canonical_edges, name)
            arms = self.meta[name].get("arms")
            self.assertTrue(arms, name)
            self.assertTrue(set(arms) <= set("NESW"), name)
        self.assertEqual(set(jk.ROAD_ARMS.keys()), set(jk.ROAD_PIECES))

    def test_sample_map_no_overlap_and_no_building_over_road(self):
        parsed = self.sample_map
        self.assertEqual((parsed["cols"], parsed["rows"]), (30, 18))
        placements = parsed["placements"]
        self.assertGreater(len(placements), 50)
        occupied = {}
        total_cells = 0
        for placement in placements:
            stamp = placement["stamp"]
            total_cells += stamp["width"] * stamp["height"]
            for dy in range(stamp["height"]):
                for dx in range(stamp["width"]):
                    key = (placement["x"] + dx, placement["y"] + dy)
                    self.assertNotIn(key, occupied)
                    occupied[key] = placement
        self.assertEqual(len(occupied), total_cells)
        road_cells = set()
        building_cells = set()
        tree_tall = []
        for placement in placements:
            stamp = placement["stamp"]
            cells = {
                (placement["x"] + dx, placement["y"] + dy)
                for dy in range(stamp["height"])
                for dx in range(stamp["width"])
            }
            if stamp["kind"] == "road":
                road_cells |= cells
            elif stamp["kind"] == "building":
                building_cells |= cells
            if stamp["kind"] == "tree":
                tree_tall.append((placement, cells))
        self.assertTrue(road_cells)
        self.assertTrue(building_cells)
        self.assertTrue(road_cells.isdisjoint(building_cells))
        # the sample bridge crosses actual water tiles
        bridges = [p for p in placements
                   if p["name"] == "road_bridge_h"]
        self.assertEqual(len(bridges), 1)
        bridge = bridges[0]
        for dx in range(bridge["stamp"]["width"]):
            self.assertEqual(
                parsed["terrain"][bridge["y"]][bridge["x"] + dx], "water")
        # forest crowns are placed on the alpha tall layer
        self.assertTrue(any(
            'tall' in p["stamp"]["layers"] for p, _cells in tree_tall))
        # overlapping stamps in a hand-written map are rejected
        overlap_text = "\n".join([
            "terrain:", "gggggg", "gggggg", "gggggg",
            "gggggg", "gggggg", "gggggg",
            "stamps:", "A.....", "......", ".H....",
            "......", "......", "......",
        ])
        with self.assertRaises(ValueError) as cm:
            sp.parse_map_text(overlap_text, self.stamps, 6, 6)
        self.assertIn("overlap", str(cm.exception))
        # out-of-bounds stamp footprint is rejected too
        oob_text = "\n".join([
            "terrain:", "gggggg", "gggggg", "gggggg",
            "gggggg", "gggggg", "gggggg",
            "stamps:", ".....A", "......", "......",
            "......", "......", "......",
        ])
        with self.assertRaises(ValueError) as cm:
            sp.parse_map_text(oob_text, self.stamps, 6, 6)
        self.assertIn("exceeds map", str(cm.exception))

    def test_t2_exports_tsx_and_tiles_h(self):
        tree = ET.parse(str(HERE / "tileset.tsx"))
        root = tree.getroot()
        self.assertEqual(root.attrib["tilecount"], "449")
        tiles = root.findall("tile")
        self.assertEqual(len(tiles), 449)
        by_name = {}
        for tile in tiles:
            props = {p.attrib["name"]: p.attrib["value"]
                     for p in tile.findall("properties/property")}
            by_name[props["name"]] = (int(tile.attrib["id"]), props)
        for name in T2_KIT_NAMES:
            meta = self.meta[name]
            self.assertIn(name, by_name)
            tid, props = by_name[name]
            self.assertEqual(tid, self.ids[name])
            self.assertEqual(props["biome"], "jungle")
            self.assertEqual(props["layer"], meta["layer"])
            self.assertEqual(props["alpha_class"], meta["alpha_class"])
            self.assertEqual(int(props["width"]), meta["width"])
            self.assertEqual(int(props["height"]), meta["height"])
            self.assertEqual(int(props["width_cells"]), meta["width_cells"])
            self.assertEqual(int(props["height_cells"]),
                             meta["height_cells"])
        self.assertEqual(int(by_name["jungle_tree_a_2x2"][1]["width"]), 64)
        self.assertEqual(len(self.registry["_meta"]["hero_tiles"]), 1)
        self.assertEqual(len(self.registry["_meta"]["animated_tiles"]), 1)
        header = (HERE / "tiles.h").read_text()
        self.assertIn("#define TILE_COUNT 449", header)
        self.assertIn("#define TILE_JUNGLE_ROAD_STRAIGHT_H 369", header)
        self.assertIn("#define TILE_JUNGLE_TREE_A_2X2", header)
        self.assertIn('"jungle_bld_roof_a_center"', header)

    def test_determinism_mock_and_committed_files(self):
        parsed = self.sample_map
        first = sp.render_screen_mock(parsed, self.result, 32)
        second = sp.render_screen_mock(parsed, self.result, 32)
        self.assertEqual(first, second)
        self.assertEqual((first[0], first[1]), (960, 540))
        self.assertEqual(gt.png_encode_rgba(*first),
                         (HERE / "screen_mock_jungle.png").read_bytes())
        sheet = jk.make_stamps_sheet(32, self.result)
        self.assertEqual(gt.png_encode_rgba(*sheet),
                         (HERE / "contact_sheet_jungle_stamps.png").read_bytes())


if __name__ == "__main__":
    unittest.main(verbosity=2)
