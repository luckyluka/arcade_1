# FLYOVER playtest rig

This is a way to actually play FLYOVER and to assess the result, using the
existing CLI and the game's own named state. It adds no guest code and no
machine behaviour. The automated half is deterministic; the human half is a
live recording that can be replayed byte-for-byte.

## Run the automated assessment

```sh
python3 games/flyover/playtest/scorecard.py
```

Requires `build/arcade1` and `games/flyover/flyover.arc1` (build the game
with `make game G=flyover` if needed). It uses only the Python standard
library and writes evidence under `build/playtest/` (gitignored).

The scorecard runs two scripted sessions twice each and checks strict video
draws, byte-identical replays, and named-game outcomes:

| scenario | what it does | what it proves |
| --- | --- | --- |
| `boss_run` | follows the demo opening, then holds fire and weaves for 60,001 frames | reaches wave 12, clears all three bosses, visits all four biomes, keeps at least two lives, earns power and bombs |
| `death_restart` | follows the demo, parks, dies, waits on the summary, presses START, then exercises the pause | reaches state 2 with zero lives and `score == hi_score`, summary holds `frame_no`, START returns to the attract with `hi_score` intact, pause freezes and resumes `frame_no` |

The scripts are regenerated from `games/flyover/demo_input.txt` on every run,
so they track the shipped session instead of copying a stale input file.
The full scorecard takes a few minutes because the boss session is 60,001
frames; `make verify G=flyover` remains the fast determinism/warning gate.

Current result:

```text
scenario            frames  strict  deterministic   result
------------------------------------------------------------
boss_run             60001  ok      yes             PASS
death_restart        18001  ok      yes             PASS
```

The full check output, including every assertion, is in
`build/playtest/scorecard.md`; the two runs per scenario are kept as
`build/playtest/<scenario>.run1.txt` and `.run2.txt`.

## Play it by hand

```sh
build/arcade1 run games/flyover/flyover.arc1 --live --record /tmp/play.txt --scale 2 2>/tmp/live.err | tee /tmp/live.txt
```

Play a full run. The window is 960x540 scaled by `--scale` (use `2` for
1920x1080). Arrows/WASD fly, Z fires, X charges/fires the heavy bolt or
drops the bomb, Enter starts/pauses, R ends the session and writes the
recorded keys. ESC or closing the window quits and finishes the recording.

Replay the recording headlessly and compare it with the live run:

```sh
FRAMES=$(python3 - <<'PY'
mx = 0
for line in open('/tmp/play.txt'):
    line = line.split('#', 1)[0].strip()
    if not line:
        continue
    parts = line.split()
    if len(parts) >= 2:
        mx = max(mx, int(parts[0]), int(parts[1]))
print(mx + 1)
PY
)

build/arcade1 run games/flyover/flyover.arc1 --input /tmp/play.txt \
    --frames "$FRAMES" --audio /tmp/play.wav \
    --capture-dir /tmp/frames --capture-every 300 --format png --scale 2 \
    --strict --var-every 60 \
    --vars frame_no,state,paused,score,lives,kills,wave,power,bombs,biome,hits_landed,shots,hi_score,px,py,boss_hp,n_boss \
    > /tmp/replay.txt 2>/tmp/replay.err

grep '^frame ' /tmp/live.txt > /tmp/live.frames
grep '^frame ' /tmp/replay.txt > /tmp/replay.frames
diff -u /tmp/live.frames /tmp/replay.frames
```

An empty diff means the human session is a faithful, replayable recording.
`/tmp/play.wav` is the headless audio for that exact input; `/tmp/frames`
has PNGs every 300 frames for visual review. Use `--capture-every 60` for
denser evidence, or run short separate sessions for specific moments.

Assess the recording with a fixed rubric so sessions compare:

| axis | question |
| --- | --- |
| Outcome | Did you reach the intended states, death/summary/restart, and any boss attempt without a softlock? |
| Controls | Did the d-pad, fire, charge/bomb and pause respond without dead edges or missed inputs? |
| Readability | Could you tell the player, enemies, bullets, terrain and effects apart? Was the HUD readable? |
| Difficulty | Were deaths fair, or cheap/unfair? Was the pacing and boss fight tense but winnable? |
| Engagement | Was it varied and fun, or repetitive / frustrating? |
| Audio | Were cues synced and audible, with no clipping or dead zones? |
| Regression | Did `make verify G=flyover` stay green, and did the scorecard stay green? |

Record the score, the evidence paths, and any bugs in the playtest note for
the session. Compare against the previous session; a change that only moves
numbers but not the feel is not a playtest result.

## What the current tree shows

- `make verify G=flyover` checks determinism and build warnings, but it does
  not assert the documented death/summary outcome: its greps are not
  failure gates, and the committed `demo_input.txt` is stale against the
  current build. Running it now ends in flight at 6,401 frames with two
  lives and wave 3, and pauses at the old summary START, not the documented
  frame 5,908 / score 2,200 death. The game's death, summary, restart and
  pause paths work; the shipped demo/attract needs regenerating or the README
  correction.
- The `boss_run` scenario is a scripted bot, not human play. It proves the
  content and mechanics are reachable and clearable; it does not prove the
  game is fun. The live `--live --record` path is the actual-play half.
- For an AI/agent to play in real time, the CLI has no mid-run control
  primitive: it takes a complete input script up front. The practical options
  are a human on `--live`, an offline scripted/evolved session, or a separate
  in-process runner that steps the VM and feeds inputs per frame. The
  replay workflow above is the bridge between the live and scripted halves.

## Adding a scenario

Add an entry to `make_scenarios()` in `scorecard.py` and a check function.
Keep inputs in the documented format: inclusive frame ranges, later lines
win, and a press is an edge, so release a button for one frame between
presses. Use `--var-every` frames that include every frame you assert on,
and assert named globals (`state`, `lives`, `score`, `hi_score`, `frame_no`,
`boss_hp`, ...) rather than only frame hashes; hashes prove reproducibility,
named state proves the game did the thing.