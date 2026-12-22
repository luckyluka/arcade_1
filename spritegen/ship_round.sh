#!/bin/sh
# usage: sh ship_round.sh ROUND STRENGTH GUIDANCE SEED [N]
set -e
R=$1; ST=$2; GD=$3; SEED=$4; N=${5:-8}
OUT=out/ddp_r$R
: "${SHIP_PROMPT:=single player fighter spacecraft seen directly from above, top-down view, vertical shooter sprite, nose pointing up, symmetrical, compact sleek hull, bright royal blue wings, white fuselage, red wingtips, glowing cyan cockpit canopy, engine glow at the rear}"
: "${SHIP_NEG:=black, dark, dark armor, silhouette, side view, front view, perspective, 3d, nebula, space, stars, multiple ships, detached parts, floating parts, text, blurry, circle, badge, icon, frame, border}"
mkdir -p out
.venv/bin/python ddp_ship.py gen --n "$N" --seed "$SEED" --strength "$ST" --steps 8 --guidance "$GD" \
  --out "$OUT" --prompt "$SHIP_PROMPT" --neg "$SHIP_NEG"
.venv/bin/python dd_score.py raw "$OUT/cands" --sheet
echo "ROUND $R DONE"