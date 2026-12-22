# Task: produce one player-ship sprite kit (generate -> score -> pack -> validate -> human gate)

You run in /home/luka/Documents/arcade1/spritegen. Work ONLY with the scripts already here:
ddp_ship.py, ddp_score.py, ship_round.sh. Do not edit them. If a command fails with a
traceback, STOP and show me the last 15 lines; do not try to fix the scripts.

## 0. Spec (edit this block for a different ship)
- Subject: top-down vertical-shooter player fighter, nose up, symmetrical
- Colours: royal blue wings, white fuselage, red wingtips, cyan canopy
- Kit name: ship_a        Frame height: 48 px        Max rounds: 4
- Machine: v0.5 — 8-bpp sprites, 1 byte per pixel, 0 transparent, 1..255 colours,
  palette banks of 256 XRGB8888 entries (bank × 256 + index)

## 1. Rules
- One GPU job at a time. Before each round: `nvidia-smi` must show no other python using
  more than 500 MiB. If it does, wait and re-check; never kill another process.
- A round of 8 images takes ~13-15 minutes. Run it in the background and poll:
    nohup sh ship_round.sh R STRENGTH GUIDANCE SEED 8 > out/roundR.log 2>&1 &
    sleep 120; ls out/ddp_rR/cands/raw_*.png | wc -l      # repeat until 8, then wait for "ROUND R DONE" in the log
- Never delete or overwrite earlier rounds. Each round writes to its own folder out/ddp_rR.
- Append one entry per round to out/loop_log.md (format below).
- You cannot judge appearance. The score is a filter. Never write "looks good" or "done".

## 2. Round schedule (use the next row unless section 4 tells you to adjust)
| Round | STRENGTH | GUIDANCE | SEED |
|---|---|---|---|
| 1 | 0.75 | 2.0 | 0 |
| 2 | 0.80 | 2.0 | 100 |
| 3 | 0.70 | 2.5 | 200 |
| 4 | 0.78 | 2.0 | 300 |

## 3. One round
1. Run `sh ship_round.sh R STRENGTH GUIDANCE SEED 8` (background, per section 1).
2. When it prints "ROUND R DONE", read the table it printed (also out/ddp_rR/cands/scores.json).
   Each row: rank, score, file, `ok` or `FAIL:reasons`, metrics.
3. Round PASSES if at least 2 rows are `ok` with score >= 70.
   - PASS -> go to section 5.
   - NOT pass -> diagnose with section 4, log it, start the next round.
4. If you finish round 4 without a PASS: take the 2 best-scoring rows even if FAIL, go to section 5
   but pack them WITHOUT `--no-mask` (the default clips to the init silhouette), and mark the report
   "NO CLEAN PASS".

## 4. Diagnose (most frequent fail reason across the rows decides the change)
| Fail reason | Meaning | Next round change |
|---|---|---|
| floating_parts, cropped, bad_aspect | SD redrew the shape | strength -0.05 (min 0.65), new seed |
| dark_drift | ship turned black | guidance +0.5 (max 3.0); put the word "bright" before each colour in SHIP_PROMPT |
| colour_missing | blue/white lost | strength -0.05; repeat the colour words twice in SHIP_PROMPT |
| no_background | bg not magenta | add "plain solid magenta background, no gradient" to SHIP_PROMPT; add "gradient background" to SHIP_NEG |
| all ok but detail < 0.02 | too flat | strength +0.05 (max 0.85) |
Set env vars for prompt changes: `SHIP_PROMPT="..." SHIP_NEG="..." nohup sh ship_round.sh ...`

## 5. Pack the top 3 passing candidates
For each of the top 3 `ok` rows (e.g. raw_005.png in out/ddp_r2):
    .venv/bin/python ddp_pack8.py out/ddp_r2/cands/raw_005.png --name ship8_005 --height 128 --out out/ddp_pack8
    .venv/bin/python dd_score.py pack out/ddp_pack8/ship8_005
The second command must print `RESULT: PASS`. If it prints FAIL:
- "covers > 15%" or colour problems: repack once with `--colors 15 --outline 0`
- anything else: report it, do not hide it.

## 6. Human gate (you stop here)
Write out/REPORT.md containing:
- the final parameters of the round used and the full score table
- paths: out/ddp_rR/cands/ranked_sheet.png and each out/ddp_pack/<name>/<name>_preview.png
- which pack validations passed
- one line: "Awaiting human choice. Candidates: <names>."
Then STOP. Do not choose, copy headers into the game, or continue until I reply.

## 7. After the human picks
Copy only the chosen kit's `<name>_assets.h` to the path I give you. Nothing else.

## loop_log.md entry format
    ## Round R  (strength S, guidance G, seed N)
    ok rows: <n>   best: <file> <score>   top fail reasons: <list>
    change for next round: <what and why>