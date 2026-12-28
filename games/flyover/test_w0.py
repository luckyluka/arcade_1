#!/usr/bin/env python3
"""Fast W0 .lvl tests: Step 0 rules, stagec compilation and runtime spawns.

Standard library only.  Run from anywhere:

    python3 games/flyover/test_w0.py

The runtime tests build temporary W0 ROMs from edited `.lvl` copies (never
editing the game's C source) with the prebuilt `build/arcade1` CLI.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
CLI = ROOT / "build" / "arcade1"
STAGE = HERE / "w0_stage.lvl"
HEADER = HERE / "w0_stage.h"
VALIDATOR = HERE / "validate_level.py"
STAGEC = HERE / "stagec.py"
GOLDEN = HERE / "golden"
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
if str(GOLDEN) not in sys.path:
    sys.path.insert(0, str(GOLDEN))

import compare as golden_compare  # noqa: E402
import stagec  # noqa: E402
import validate_level  # noqa: E402

SCREEN_W = 960
SCREEN_H = 540
TILE = 32
DIST_STEP = 2


def rgb565_capture(rgb):
    """The colour the CLI capture writes after XRGB8888 -> RGB565 -> PNG."""
    r, g, b = rgb[:3]
    r5 = (r * 31) // 255
    g6 = (g * 63) // 255
    b5 = (b * 31) // 255
    return ((r5 * 255) // 31, (g6 * 255) // 63, (b5 * 255) // 31)


def tiny_lvl_text(rows=12):
    """Minimal valid stage: row0=WT,row1=SD,row2=GR, rest JF at col0."""
    lines = [
        "[header]",
        "stage = w0_test",
        "biome = jungle",
        "cols = 30",
        "rows = %d" % rows,
        "tile_size = 32",
        "tileset = jungle_v1",
        "sprites = stage1_v1",
        "scroll_default = 3",
        "lead_rows = 2",
        "",
        "[profile]",
        "keyframe row=0 alt=340",
        "keyframe row=%d alt=300" % (rows - 1),
        "",
        "[legend]",
        ".. = empty",
        "WT = jungle_water_v0",
        "SD = jungle_sand_v0",
        "GR = jungle_grass_v0",
        "JF = jungle_jungle_floor_v0",
        "",
        "[layer gen_ground]",
    ]
    firsts = ["WT", "SD", "GR", "JF"]
    for r in range(rows):
        first = firsts[r] if r < len(firsts) else "JF"
        lines.append(" ".join([first] + ["JF"] * 29))
    for name in ("edit_ground", "decor", "tall", "overlay"):
        lines += ["", "[layer %s]" % name]
        lines += [" ".join([".."] * 30) for _ in range(rows)]
    lines += [
        "",
        "[objects]",
        "wave col=4 row=4 recipe=wall enemy=diver count=3 interval=0 "
        "path=none drop=none gap_x=320 gap_w=160",
        "target col=8 row=7 kind=g_turret angle=180 hp=1 drop=none",
        "event col=0 row=5 kind=wait_clear value=all",
        "event col=0 row=11 kind=stage_end value=clear",
        "",
    ]
    return "\n".join(lines)


class W0TestBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def write_stage(self, text, name="stage.lvl"):
        path = self.dir / name
        path.write_text(text, encoding="utf-8")
        return path

    def stagec_cli(self, lvl, out, check=False):
        cmd = [sys.executable, str(STAGEC)]
        if check:
            cmd.append("--check")
        cmd += [str(lvl), str(out)]
        return subprocess.run(cmd, text=True, capture_output=True)

    def build_temp_rom(self, lvl, tag):
        """Build a temporary W0 ROM against `lvl` without editing C."""
        if not CLI.exists():
            self.fail("%s is missing; build the arcade1 CLI first" % CLI)
        src = self.dir / ("src_" + tag)
        src.mkdir()
        header = self.dir / ("w0_%s.h" % tag)
        proc = self.stagec_cli(lvl, header)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        for child in HERE.iterdir():
            if child.name in ("w0_stage.h", "flyover.c", "flyover_w0.c"):
                continue
            os.symlink(child, src / child.name)
        shutil.copyfile(HERE / "flyover.c", src / "flyover.c")
        shutil.copyfile(HERE / "flyover_w0.c", src / "flyover_w0.c")
        shutil.copyfile(header, src / "w0_stage.h")
        rom = self.dir / ("w0_%s.arc1" % tag)
        proc = subprocess.run(
            [str(CLI), "build", str(src / "flyover_w0.c"), str(rom)],
            text=True, capture_output=True)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        return rom

    def run_vars(self, rom, frames, names):
        proc = subprocess.run(
            [str(CLI), "run", str(rom), "--frames", str(frames),
             "--var-every", "1", "--vars", ",".join(names)],
            text=True, capture_output=True)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        out = []
        for line in proc.stdout.splitlines():
            if not line.startswith("vars "):
                continue
            parts = line.split()
            rec = {"frame": int(parts[1])}
            for kv in parts[2:]:
                k, v = kv.split("=", 1)
                rec[k] = int(v)
            out.append(rec)
        self.assertTrue(out, proc.stdout)
        return out


class W0CompileTests(W0TestBase):
    def test_default_stage_compiles_and_header_is_in_sync(self):
        out = self.dir / "w0.h"
        proc = self.stagec_cli(STAGE, out)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        text = out.read_text(encoding="utf-8")
        self.assertIn("#define W0_MAP_W 30\n", text)
        self.assertIn("#define W0_MAP_H 90\n", text)
        self.assertIn("#define W0_MAP_TRAVEL 2848\n", text)
        self.assertIn("#define W0_WAVE_COUNT 1\n", text)
        self.assertIn("#define W0_TARGET_COUNT 1\n", text)
        self.assertIn("#define W0_EVENT_COUNT 2\n", text)
        self.assertIn("W0_LAYOUT_LINE_GAP", text)
        self.assertIn("gap_x", text)  # recipe params emitted in the wave table
        # Checked-in generated header must match the checked-in .lvl.
        proc = self.stagec_cli(STAGE, HEADER, check=True)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("matches", proc.stdout)

    def test_deterministic_and_check_detects_stale(self):
        out_a = self.dir / "a.h"
        out_b = self.dir / "b.h"
        proc = self.stagec_cli(STAGE, out_a)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        proc = self.stagec_cli(STAGE, out_b)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(out_a.read_bytes(), out_b.read_bytes())
        out_a.write_bytes(out_a.read_bytes() + b"/* stale */\n")
        proc = self.stagec_cli(STAGE, out_a, check=True)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("stale", proc.stderr)

    def test_validator_self_test_and_example(self):
        proc = subprocess.run([sys.executable, str(VALIDATOR), "--self-test"],
                              text=True, capture_output=True)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        proc = subprocess.run(
            [sys.executable, str(VALIDATOR), str(ROOT / "data" /
                                                  "stage_example.lvl")],
            text=True, capture_output=True)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        proc = subprocess.run([sys.executable, str(VALIDATOR), str(STAGE)],
                              text=True, capture_output=True)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_row_order_row0_first_layer_and_trigger_monotonic(self):
        text = STAGE.read_text(encoding="utf-8")
        st0 = stagec.compile_stage(self.write_stage(text, "a.lvl"))
        self.assertEqual(st0["rows"], 90)
        # row 0 line maps to array row 0, and is distinct from row 1.
        p = stagec.parse_lvl(text)
        legend = p["legend"]
        tokens = p["layers"]["gen_ground"][0]
        # compile_stage keeps cells in file order; decode by line order.
        row0_ids = [legend[c] for c in tokens]
        ts = st0["tsx"]
        name_to_tid = {m["name"]: tid for tid, m in ts["tiles"].items()}
        self.assertEqual(st0["layer_cells"]["gen_ground"][0],
                         name_to_tid[row0_ids[0]] + 1)
        self.assertNotEqual(st0["layer_cells"]["gen_ground"][0],
                            st0["layer_cells"]["gen_ground"][30])
        # An object at a higher row triggers no earlier than the same kind
        # at a lower row (row 0 is the start of the stage).
        base_wave = ("wave col=10 row=36 recipe=wall enemy=diver count=6 "
                     "interval=0 path=none drop=none gap_x=320 gap_w=160")
        self.assertIn(base_wave, text)
        early = text.replace(base_wave, base_wave.replace("row=36", "row=8"))
        late = text.replace(base_wave, base_wave.replace("row=36", "row=40"))
        st_early = stagec.compile_stage(self.write_stage(early, "early.lvl"))
        st_late = stagec.compile_stage(self.write_stage(late, "late.lvl"))
        self.assertEqual(st_early["waves"][0]["row"], 8)
        self.assertEqual(st_late["waves"][0]["row"], 40)
        self.assertLess(st_early["waves"][0]["trigger_dist"],
                        st_late["waves"][0]["trigger_dist"])
        self.assertEqual(st_early["waves"][0]["trigger_dist"],
                         st_early["dist_of_row"][8 - 2])

    def test_flak_rows_compile_to_dist(self):
        text = STAGE.read_text(encoding="utf-8")
        text += "event col=5 row=4 kind=flak value=2,6,30\n"
        lvl = self.write_stage(text, "flak.lvl")
        st = stagec.compile_stage(lvl)
        flak = [e for e in st["events"] if e["kind_name"] == "flak"]
        self.assertEqual(len(flak), 1)
        self.assertEqual(flak[0]["a"], st["dist_of_row"][2])
        self.assertEqual(flak[0]["b"], st["dist_of_row"][6])
        self.assertEqual(flak[0]["c"], 30)
        out = self.dir / "flak.h"
        proc = self.stagec_cli(lvl, out)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        header = out.read_text(encoding="utf-8")
        self.assertIn("/* flak row=4 trigger_dist=%d */" %
                      st["events"][0]["trigger_dist"], header)
        self.assertIn("%d, %d, 30" % (st["dist_of_row"][2],
                                      st["dist_of_row"][6]), header)

    def test_scroll_event_override_changes_dist_and_runtime(self):
        base_text = STAGE.read_text(encoding="utf-8")
        base = stagec.compile_stage(self.write_stage(base_text, "base.lvl"))
        ov_text = base_text + "event col=0 row=10 kind=scroll value=4\n"
        ov_lvl = self.write_stage(ov_text, "scroll.lvl")
        st = stagec.compile_stage(ov_lvl)
        self.assertEqual(len(st["scroll_events"]), 1)
        se = st["scroll_events"][0]
        self.assertEqual(se["row"], 10)
        self.assertEqual(se["speed"], 4)
        self.assertEqual(se["trigger_dist"], st["dist_of_row"][10])
        # Rows before the override are unchanged; later rows arrive sooner.
        self.assertEqual(base["dist_of_row"][:10], st["dist_of_row"][:10])
        self.assertLess(st["dist_of_row"][30], base["dist_of_row"][30])
        # Runtime simulation (dist += 2, alt_at(dist), scroll_v + override)
        # lands within one row of the integrated dist_of_row table.
        drift = validate_level.simulate_scroll(
            st["rows"], 32, st["dist_of_row"], st["dist_profile"],
            {se["row"]: se["speed"]})
        self.assertTrue(all(abs(x) <= 1.0 for x in drift), max(map(abs, drift)))
        out = self.dir / "scroll.h"
        proc = self.stagec_cli(ov_lvl, out)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        header = out.read_text(encoding="utf-8")
        self.assertIn("/* row=10 -> dist=%d speed=4 */" %
                      st["dist_of_row"][10], header)
        # Overlapping scroll overrides are lint errors.
        bad_text = (ov_text +
                    "event col=2 row=10 kind=scroll value=2\n")
        bad_lvl = self.write_stage(bad_text, "bad_scroll.lvl")
        proc = self.stagec_cli(bad_lvl, self.dir / "bad.h")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("overlapping scroll override", proc.stderr)

    def test_profile_threshold_keyframes_and_row_drift(self):
        text = STAGE.read_text(encoding="utf-8")
        text = text.replace(
            "keyframe row=0 alt=340\nkeyframe row=89 alt=300",
            "keyframe row=0 alt=800\nkeyframe row=40 alt=500\n"
            "keyframe row=89 alt=100")
        lvl = self.write_stage(text, "profile.lvl")
        st = stagec.compile_stage(lvl)
        alts = [a for _, a in st["dist_profile"]]
        self.assertIn(650, alts)
        self.assertIn(350, alts)
        # Dense dist-keyed keyframes keep runtime alt_at(dist)/scroll_v
        # within one ground row of the row-space integral for every row.
        drift = validate_level.simulate_scroll(
            st["rows"], 32, st["dist_of_row"], st["dist_profile"], {})
        self.assertTrue(all(abs(x) <= 1.0 for x in drift),
                        max(map(abs, drift)))
        # A scroll override integrates with the same profile.
        ov = text + "event col=0 row=30 kind=scroll value=2\n"
        ov_st = stagec.compile_stage(self.write_stage(ov, "profile_ov.lvl"))
        drift_ov = validate_level.simulate_scroll(
            ov_st["rows"], 32, ov_st["dist_of_row"],
            ov_st["dist_profile"], {30: 2})
        self.assertTrue(all(abs(x) <= 1.0 for x in drift_ov),
                        max(map(abs, drift_ov)))

    def test_stagec_rejects_invalid_stage(self):
        base = STAGE.read_text(encoding="utf-8")
        cases = {
            "unknown_legend": base.replace("JF JF GR", "ZZ JF GR", 1),
            "empty_ground": base.replace("JF JF GR", ".. JF GR", 1),
            "unsupported_target": base.replace("kind=g_turret",
                                                "kind=diver"),
        }
        for name, text in cases.items():
            lvl = self.write_stage(text, name + ".lvl")
            proc = self.stagec_cli(lvl, self.dir / (name + ".h"))
            self.assertNotEqual(proc.returncode, 0, name)
            self.assertTrue(proc.stderr.strip(), name)
        lvl = self.write_stage("not a lvl file\n", "garbage.lvl")
        proc = self.stagec_cli(lvl, self.dir / "garbage.h")
        self.assertNotEqual(proc.returncode, 0)


class W0RuntimeTests(W0TestBase):
    def test_edit_lvl_moves_wave_and_changes_count_without_c_edit(self):
        base_text = STAGE.read_text(encoding="utf-8")
        base = stagec.compile_stage(self.write_stage(base_text, "base.lvl"))
        self.assertEqual(base["waves"][0]["row"], 36)
        self.assertEqual(base["waves"][0]["count"], 6)
        self.assertEqual(base["waves"][0]["trigger_dist"], 726)
        old_line = ("wave col=10 row=36 recipe=wall enemy=diver count=6 "
                    "interval=0 path=none drop=none gap_x=320 gap_w=160")
        new_line = ("wave col=10 row=8 recipe=wall enemy=diver count=4 "
                    "interval=0 path=none drop=none gap_x=320 gap_w=160")
        self.assertIn(old_line, base_text)
        text = base_text.replace(old_line, new_line)
        lvl = self.write_stage(text, "edited.lvl")
        edited = stagec.compile_stage(lvl)
        trig = edited["waves"][0]["trigger_dist"]
        self.assertEqual(edited["waves"][0]["row"], 8)
        self.assertEqual(edited["waves"][0]["count"], 4)
        self.assertEqual(trig, edited["dist_of_row"][6])
        self.assertEqual(trig % DIST_STEP, 0)
        rom = self.build_temp_rom(lvl, "edited")
        records = self.run_vars(
            rom, 80,
            ["dist", "scroll", "w0_air_spawned", "w0_wave_dist",
             "enemies", "state"])
        spawned = [r for r in records if r["w0_air_spawned"] == 1]
        self.assertTrue(spawned)
        first = spawned[0]
        self.assertEqual(first["dist"], trig)
        self.assertEqual(first["w0_wave_dist"], trig)
        self.assertEqual(first["enemies"], 4)
        self.assertEqual(first["state"], 1)
        # No wave before its trigger arrives.
        self.assertTrue(all(r["w0_air_spawned"] == 0
                            for r in records if r["dist"] < trig))

        # Row direction on screen: row 0 is the bottom row, row 1 above it.
        cap = self.dir / "frame0.png"
        proc = subprocess.run(
            [str(CLI), "run", str(rom), "--frames", "1",
             "--capture", str(cap)], text=True, capture_output=True)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        w, h, pix = golden_compare.png_read_rgb(cap)
        self.assertEqual((w, h), (SCREEN_W, SCREEN_H))
        st = edited
        ts = st["tsx"]
        # frame 0 after one update: scroll = 3 (scroll_v(340) == 3).
        scroll0 = 3
        w0_row0_y = 508 - 0 * TILE + scroll0
        w0_row1_y = 508 - 1 * TILE + scroll0
        # Column 1 has no decor/tall overlay on rows 0/1.
        for layer in ("decor", "tall", "overlay"):
            self.assertEqual(st["layer_cells"][layer][0 * 30 + 1], 0)
            self.assertEqual(st["layer_cells"][layer][1 * 30 + 1], 0)
        tid_row0 = st["layer_cells"]["gen_ground"][0 * 30 + 1] - 1
        tid_row1 = st["layer_cells"]["gen_ground"][1 * 30 + 1] - 1
        self.assertNotEqual(tid_row0, tid_row1)
        rgba0 = stagec.tile_rgba(ts, tid_row0)
        rgba1 = stagec.tile_rgba(ts, tid_row1)
        sx = 1 * TILE + 16
        sy0 = w0_row0_y + 9      # inside row 0 near screen bottom
        sy1 = w0_row1_y + 11     # inside row 1 above it
        def cap_pixel(x, y):
            i = (y * w + x) * 3
            return tuple(pix[i:i + 3])
        i0 = (9 * 32 + 16) * 4
        i1 = (11 * 32 + 16) * 4
        self.assertEqual(cap_pixel(sx, sy0),
                         rgb565_capture(rgba0[i0:i0 + 3]))
        self.assertEqual(cap_pixel(sx, sy1),
                         rgb565_capture(rgba1[i1:i1 + 3]))

    def test_wave_wait_clear_target_and_stage_end(self):
        lvl = self.write_stage(tiny_lvl_text(), "tiny.lvl")
        st = stagec.compile_stage(lvl)
        wave = st["waves"][0]
        target = st["targets"][0]
        ev = {e["kind_name"]: e for e in st["events"]}
        self.assertEqual(wave["trigger_dist"], st["dist_of_row"][4 - 2])
        self.assertEqual(target["trigger_dist"], st["dist_of_row"][7 - 2])
        self.assertEqual(ev["wait_clear"]["trigger_dist"],
                         st["dist_of_row"][5 - 2])
        self.assertEqual(ev["stage_end"]["trigger_dist"],
                         st["dist_of_row"][11 - 2])
        rom = self.build_temp_rom(lvl, "tiny")
        names = ["dist", "scroll", "w0_air_spawned", "w0_wave_dist",
                 "w0_waiting_clear", "w0_target_dist", "w0_target_hp",
                 "w0_target_alive", "w0_stage_clear", "w0_clear_dist",
                 "enemies", "state"]
        records = self.run_vars(rom, 260, names)

        spawned = [r for r in records if r["w0_air_spawned"] == 1]
        self.assertTrue(spawned)
        self.assertEqual(spawned[0]["dist"], wave["trigger_dist"])
        self.assertEqual(spawned[0]["w0_wave_dist"], wave["trigger_dist"])
        self.assertEqual(spawned[0]["enemies"], wave["count"])

        armed = [r for r in records if r["w0_target_alive"] == 1]
        self.assertTrue(armed)
        self.assertEqual(armed[0]["dist"], target["trigger_dist"])
        self.assertEqual(armed[0]["w0_target_dist"], target["trigger_dist"])
        self.assertEqual(armed[0]["w0_target_hp"], target["hp"])

        # wait_clear fires at its trigger while enemies remain and holds the
        # script cursor: stage_end does not fire at its trigger.
        waiting = [r for r in records if r["w0_waiting_clear"] == 1]
        self.assertTrue(waiting)
        self.assertEqual(waiting[0]["dist"], ev["wait_clear"]["trigger_dist"])
        overdue = [r for r in records
                   if r["dist"] >= ev["stage_end"]["trigger_dist"]
                   and r["enemies"] > 0]
        self.assertTrue(overdue)
        self.assertTrue(all(r["w0_stage_clear"] == 0 for r in overdue))

        # Once the wave is gone, wait_clear releases and stage_end fires.
        ended = [r for r in records if r["w0_stage_clear"] == 1]
        self.assertTrue(ended)
        self.assertEqual(ended[0]["enemies"], 0)
        self.assertEqual(ended[0]["w0_waiting_clear"], 0)
        self.assertGreaterEqual(ended[0]["dist"],
                                ev["stage_end"]["trigger_dist"])
        self.assertGreaterEqual(ended[0]["w0_clear_dist"],
                                ev["stage_end"]["trigger_dist"])
        self.assertEqual(ended[0]["w0_clear_dist"], ended[0]["dist"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
