#!/usr/bin/env python3
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
CLI = REPO / "build" / "arcade1"
GAME = REPO / "games" / "flyover" / "flyover.arc1"
DEMO = REPO / "games" / "flyover" / "demo_input.txt"
OUT = REPO / "build" / "playtest"
VARS = ("frame_no,state,paused,score,lives,kills,wave,power,bombs,biome,"
        "hits_landed,shots,hi_score,px,py,boss_hp,n_boss,ev_i,ev_dropped,"
        "shield,chain,mult")
BOSS_FRAMES = 60001
DEATH_FRAMES = 18001


def parse_entries(path):
    entries = []
    for raw in path.read_text().splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        parts = line.split()
        if len(parts) < 3:
            continue
        try:
            first, last = int(parts[0]), int(parts[1])
        except ValueError:
            continue
        entries.append((first, last, " ".join(parts[2:])))
    return entries


def emit(entries, path):
    path.write_text("".join(f"{a} {b} {bt}\n" for a, b, bt in entries))


def make_scenarios():
    demo = parse_entries(DEMO)
    boss = [entry for entry in demo if entry[1] < 1406]
    boss.append((1406, 1410, "none"))
    frame = 1411
    while frame < 30000:
        boss.append((frame, frame + 119, "a right"))
        frame += 120
        if frame >= 30000:
            break
        boss.append((frame, frame + 119, "a left"))
        frame += 120
    boss.extend([
        (30001, 40000, "a right"),
        (40001, 50000, "a left"),
        (50001, 60000, "a right"),
    ])
    death = [entry for entry in demo if entry[1] < 6041]
    death.extend([
        (6043, 16400, "none"),
        (16401, 16402, "start"),
        (16403, 18000, "none"),
    ])
    return {
        "boss_run": (boss, BOSS_FRAMES),
        "death_restart": (death, DEATH_FRAMES),
    }


def parse_output(stdout):
    trace = {}
    final = {}
    summary = ""
    for line in stdout.splitlines():
        match = re.match(r"^vars\s+(\d+)\s+(.*)$", line)
        if match:
            trace[int(match.group(1))] = {
                key: int(value)
                for key, value in re.findall(r"([A-Za-z_]\w*)=(-?\d+)", match.group(2))
            }
            continue
        match = re.match(r"^var\s+(\w+)\s*=\s*(-?\d+)\s*$", line)
        if match:
            final[match.group(1)] = int(match.group(2))
        if line.startswith("ran "):
            summary = line
    return trace, final, summary


def check(name, ok, detail=""):
    return {"name": name, "ok": bool(ok), "detail": detail}


def boss_checks(trace, final):
    checks = []
    biomes = {row.get("biome") for row in trace.values() if "biome" in row}
    boss_hps = [row.get("boss_hp") for row in trace.values() if "boss_hp" in row]
    checks.append(check("final state is flight", final.get("state") == 1,
                       f"state={final.get('state')}"))
    checks.append(check("at least two lives remain", final.get("lives", 0) >= 2,
                       f"lives={final.get('lives')}"))
    checks.append(check("reached wave 12 or later", final.get("wave", 0) >= 12,
                       f"wave={final.get('wave')}"))
    checks.append(check("score at least 20000", final.get("score", 0) >= 20000,
                       f"score={final.get('score')}"))
    checks.append(check("all three bosses fought and cleared",
                       final.get("n_boss") == 3 and final.get("boss_hp") == 0,
                       f"n_boss={final.get('n_boss')} boss_hp={final.get('boss_hp')}"))
    checks.append(check("more than 50 kills", final.get("kills", 0) > 50,
                       f"kills={final.get('kills')}"))
    checks.append(check("max power reached", final.get("power", 0) >= 3,
                       f"power={final.get('power')}"))
    checks.append(check("bomb charge earned", final.get("bombs", 0) > 0,
                       f"bombs={final.get('bombs')}"))
    checks.append(check("all four biomes visited",
                       {0, 1, 2, 3} <= biomes,
                       f"biomes={sorted(item for item in biomes if item is not None)}"))
    checks.append(check("boss HP was actually fought",
                       bool(boss_hps) and max(boss_hps) > 0,
                       f"max boss_hp={max(boss_hps) if boss_hps else None}"))
    return checks


def death_checks(trace, final):
    checks = []
    death = trace.get(16300, {})
    summary = trace.get(16400, {})
    back = trace.get(16500, {})
    pause_on = trace.get(1620, {})
    pause_off = trace.get(1680, {})
    checks.append(check("reached game-over summary by frame 16300",
                       death.get("state") == 2, f"state={death.get('state')}"))
    checks.append(check("zero lives at death", death.get("lives") == 0,
                       f"lives={death.get('lives')}"))
    checks.append(check("death score is the high score",
                       death.get("score") == death.get("hi_score") and death.get("score", 0) > 0,
                       f"score={death.get('score')} hi_score={death.get('hi_score')}"))
    checks.append(check("summary holds frame_no steady",
                       summary.get("frame_no") == death.get("frame_no"),
                       f"frame_no {death.get('frame_no')} -> {summary.get('frame_no')}"))
    checks.append(check("START on summary returns to attract",
                       back.get("state") == 0, f"state={back.get('state')}"))
    checks.append(check("hi-score survives the restart",
                       final.get("hi_score") == death.get("hi_score") and final.get("hi_score", 0) > 0,
                       f"hi_score={final.get('hi_score')}"))
    checks.append(check("pause freezes frame_no",
                       pause_on.get("paused") == 1 and
                       pause_on.get("frame_no") == trace.get(1600, {}).get("frame_no"),
                       f"paused={pause_on.get('paused')} frame_no={pause_on.get('frame_no')}"))
    checks.append(check("pause resumes and advances",
                       pause_off.get("paused") == 0 and
                       pause_off.get("frame_no", 0) > pause_on.get("frame_no", 0),
                       f"paused={pause_off.get('paused')} frame_no={pause_off.get('frame_no')}"))
    checks.append(check("final state is attract", final.get("state") == 0,
                       f"state={final.get('state')}"))
    return checks


def run_case(name, entries, frames, var_every):
    script = OUT / f"{name}.input"
    emit(entries, script)
    runs = []
    for _ in range(2):
        command = [
            str(CLI), "run", str(GAME),
            "--input", str(script),
            "--frames", str(frames),
            "--strict", "--quiet",
            "--var-every", str(var_every),
            "--vars", VARS,
        ]
        runs.append(subprocess.run(command, capture_output=True, text=True))
    strict = all(run.returncode == 0 for run in runs)
    deterministic = (runs[0].returncode == runs[1].returncode and
                     runs[0].stdout == runs[1].stdout)
    trace, final, summary = parse_output(runs[0].stdout)
    (OUT / f"{name}.run1.txt").write_text(runs[0].stdout)
    (OUT / f"{name}.run2.txt").write_text(runs[1].stdout)
    if runs[0].stderr:
        (OUT / f"{name}.run1.err").write_text(runs[0].stderr)
    if runs[1].stderr:
        (OUT / f"{name}.run2.err").write_text(runs[1].stderr)
    return {
        "name": name,
        "frames": frames,
        "strict": strict,
        "deterministic": deterministic,
        "trace": trace,
        "final": final,
        "summary": summary,
        "stderr": runs[0].stderr.strip(),
        "script": script,
    }


def main():
    if not CLI.exists():
        print(f"missing {CLI}; run 'make cli' or rebuild the CLI first", file=sys.stderr)
        return 2
    if not GAME.exists():
        print(f"missing {GAME}; run 'make game G=flyover' first", file=sys.stderr)
        return 2
    OUT.mkdir(parents=True, exist_ok=True)
    scenarios = make_scenarios()
    results = []
    for name, (entries, frames) in scenarios.items():
        case = run_case(name, entries, frames, 1000 if name == "boss_run" else 20)
        if name == "boss_run":
            checks = boss_checks(case["trace"], case["final"])
        else:
            checks = death_checks(case["trace"], case["final"])
        passed = case["strict"] and case["deterministic"] and all(item["ok"] for item in checks)
        results.append({
            "name": name,
            "frames": frames,
            "strict": case["strict"],
            "deterministic": case["deterministic"],
            "summary": case["summary"],
            "final": case["final"],
            "checks": checks,
            "passed": passed,
            "stderr": case["stderr"],
        })

    print("FLYOVER playtest scorecard")
    print(f"CLI:  {CLI}")
    print(f"ROM:  {GAME}")
    print()
    print(f"{'scenario':<18} {'frames':>7}  {'strict':<7} {'deterministic':<15} result")
    print("-" * 72)
    for result in results:
        print(f"{result['name']:<18} {result['frames']:>7}  "
              f"{'ok' if result['strict'] else 'FAIL':<7} "
              f"{'yes' if result['deterministic'] else 'FAIL':<15} "
              f"{'PASS' if result['passed'] else 'FAIL'}")
    print()
    for result in results:
        print(f"== {result['name']} ==")
        print(result["summary"])
        if result["stderr"]:
            print(f"stderr: {result['stderr']}")
        for item in result["checks"]:
            mark = "PASS" if item["ok"] else "FAIL"
            detail = f"  [{item['detail']}]" if item["detail"] else ""
            print(f"  [{mark}] {item['name']}{detail}")
        print()

    lines = [
        "# FLYOVER playtest scorecard",
        "",
        f"CLI: `{CLI}`  ",
        f"ROM: `{GAME}`  ",
        f"Vars: `{VARS}`",
        "",
        "| scenario | frames | strict | deterministic | result |",
        "| --- | ---: | :---: | :---: | :---: |",
    ]
    for result in results:
        lines.append(
            f"| {result['name']} | {result['frames']} | "
            f"{'ok' if result['strict'] else 'FAIL'} | "
            f"{'yes' if result['deterministic'] else 'FAIL'} | "
            f"{'PASS' if result['passed'] else 'FAIL'} |"
        )
    lines.append("")
    for result in results:
        lines.extend([
            f"## {result['name']}",
            "",
            "```",
            result["summary"],
            "```",
            "",
        ])
        for item in result["checks"]:
            lines.append(f"- [{'PASS' if item['ok'] else 'FAIL'}] {item['name']}"
                         + (f" — {item['detail']}" if item["detail"] else ""))
        lines.append("")
    lines.append(
        "The input scripts are regenerated from `games/flyover/demo_input.txt` "
        "on every run. The boss scenario holds fire and weaves; the death "
        "scenario parks, dies, returns from the summary, and exercises the "
        "pause. Human play and the live/record/replay workflow are documented "
        "in `games/flyover/playtest/README.md`."
    )
    (OUT / "scorecard.md").write_text("\n".join(lines) + "\n")
    return 0 if all(result["passed"] for result in results) else 1


if __name__ == "__main__":
    sys.exit(main())