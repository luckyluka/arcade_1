#!/bin/sh
# Rainy Pixel Village — deterministic ambient-world vertical slice.

set -eu

CLI=${1:?usage: test_rainy_village.sh <arcade1-cli> <rom-dir> <seed> <world-dir>}
ROMDIR=${2:?}
SEED=${3:?}
WORLD_DIR=${4:?}
ROOT=$(cd "$(dirname "$0")/.." && pwd)
OUT=$(mktemp -d)
trap 'rm -rf "$OUT"' EXIT

fail() { echo "test-rainy-village: FAILED — $1" >&2; exit 1; }
note() { echo "  $1"; }

GAME=$ROMDIR/rainy_village.arc1
ELF=$ROMDIR/rainy_village.elf
[ -x "$CLI" ] || fail "CLI not built"
[ -f "$GAME" ] || fail "missing $GAME"

# --- Host world determinism -----------------------------------------------
python3 "$ROOT/tools/ambient_world.py" generate --seed "$SEED" --frames 3600 \
    --out "$OUT/world-a" > "$OUT/gen-a.txt"
python3 "$ROOT/tools/ambient_world.py" generate --seed "$SEED" --frames 3600 \
    --out "$OUT/world-b" > "$OUT/gen-b.txt"
diff -r "$OUT/world-a" "$OUT/world-b" >/dev/null ||
    fail "same seed produced different world files"
python3 "$ROOT/tools/ambient_world.py" generate --seed 4108 --frames 3600 \
    --out "$OUT/world-4108" > "$OUT/gen-4108.txt"
cmp -s "$OUT/world-a/world.json" "$OUT/world-4108/world.json" &&
    fail "changing the seed did not change world.json"
python3 - <<'PY' "$OUT/world-a/world.json" "$OUT/world-a/manifest.json"
import json, sys
world=json.load(open(sys.argv[1]))
manifest=json.load(open(sys.argv[2]))
assert world["world"]=="rainy_village"
assert world["seed"]==4107
assert world["fps"]==60
assert world["resolution"]==[480,270]
assert world["frame_count"]==3600
assert len(world["entities"])>=3
assert manifest["frame_count"]==3600
assert manifest["fps"]==60
assert manifest["resolution"]==[480,270]
assert manifest["world_hash"]==world["world_hash"]
PY
note "world seed — repeated seed byte-identical, changed seed differs"

# --- Guest replay determinism ---------------------------------------------
"$CLI" run "$GAME" --frames 360 --quiet \
    --capture "$OUT/frame-a.png" --format png --scale 1 \
    > "$OUT/run-a.txt" 2>/dev/null ||
    fail "first guest run failed"
"$CLI" run "$GAME" --frames 360 --quiet \
    --capture "$OUT/frame-b.png" --format png --scale 1 \
    > "$OUT/run-b.txt" 2>/dev/null ||
    fail "second guest run failed"
cmp -s "$OUT/frame-a.png" "$OUT/frame-b.png" ||
    fail "same guest seed/frame count produced different PNG bytes"

"$CLI" run "$GAME" --frames 360 --quiet > "$OUT/frame-hashes-a.txt" 2>&1
"$CLI" run "$GAME" --frames 360 --quiet > "$OUT/frame-hashes-b.txt" 2>&1
cmp -s "$OUT/frame-hashes-a.txt" "$OUT/frame-hashes-b.txt" ||
    fail "same guest run produced different frame hashes"
"$CLI" run "$GAME" --frames 360 > "$OUT/frame-hashes-golden.txt" 2>/dev/null ||
    fail "golden hash run failed"
GOLDEN=$ROOT/tests/ambient/golden/rainy_village_seed4107.txt
[ -f "$GOLDEN" ] || fail "missing rainy-village golden"
STATE_GOLDEN=$(sed -n 's/^final_state_hash=//p' "$GOLDEN")
FB_GOLDEN=$(sed -n 's/^final_fb_hash=//p' "$GOLDEN")
grep -q "final state hash=$STATE_GOLDEN" "$OUT/frame-hashes-golden.txt" ||
    fail "final state hash differs from the rainy-village golden"
grep -q "fb hash=$FB_GOLDEN" "$OUT/frame-hashes-golden.txt" ||
    fail "final framebuffer hash differs from the rainy-village golden"
note "guest replay — PNG and frame hashes identical across runs"

# --- Named simulation state -----------------------------------------------
SYMS="$ROMDIR/rainy_village.syms"
if [ ! -f "$SYMS" ] && [ -f "$ELF" ] &&
   command -v riscv64-unknown-elf-nm >/dev/null 2>&1; then
    riscv64-unknown-elf-nm "$ELF" > "$OUT/rainy_village.syms"
    SYMS="$OUT/rainy_village.syms"
fi
if [ -f "$SYMS" ]; then
    "$CLI" run "$GAME" --frames 360 --quiet --vars ambient_frame,npc_x,npc_moving,rain_phase \
        --syms "$SYMS" --var-every 360 > "$OUT/vars.txt" 2>/dev/null ||
        fail "named-state run failed"
    grep -q '^vars.*ambient_frame=0.*npc_moving=' "$OUT/vars.txt" ||
        fail "named simulation state did not initialize"
    note "named state — ambient_frame/rain_phase/NPC state visible"
fi

echo "test-rainy-village: rainy village ok (seed, replay, frame output)"
