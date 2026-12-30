#!/bin/sh
# guest -> save -> restart -> pack -> run the packed cartridge -> replay
set -eu
cli=build/arcade1
d=$(mktemp -d)
trap 'rm -rf "$d"' EXIT
fail() { echo "roundtrip: FAIL: $1"; exit 1; }
run() { "$cli" run "$@" --frames 3 --syms "$d/p.syms" --vars boots,status | sed -n 's/^var \(.*\) = \(.*\)/\1=\2 /p' | tr -d '\n'; }
expect() { case "$1" in *"$2"*) ;; *) fail "wanted '$2', got '$1'";; esac; }

"$cli" build games/projtest/projtest.c "$d/p.arc1" >/dev/null
cp "$d/p.arc1" "$d/orig.arc1"
expect "$(run "$d/p.arc1")" "status=1 "                      # no storage
expect "$(run "$d/p.arc1" --project "$d/p.sav")" "boots=1 status=0"
expect "$(run "$d/p.arc1" --project "$d/p.sav")" "boots=2 status=0"
cmp -s "$d/p.arc1" "$d/orig.arc1" || fail "cartridge was modified"

"$cli" pack "$d/p.arc1" "$d/p.sav" -o "$d/shared.arc1" >/dev/null
if "$cli" pack "$d/p.arc1" "$d/p.sav" -o "$d/p.arc1" 2>/dev/null; then fail "pack overwrote"; fi
expect "$(run "$d/shared.arc1" --project "$d/fresh.sav")" "boots=3 status=0"  # seeded
"$cli" pack "$d/shared.arc1" "$d/fresh.sav" -o "$d/shared2.arc1" >/dev/null   # repack v2

# replay identity: same cartridge id packed or not; data change is detected
cp "$d/p.sav" "$d/before.sav"
"$cli" run "$d/p.arc1" --project "$d/p.sav" --frames 3 --record "$d/rec.txt" >/dev/null
a=$(grep '^# cartridge' "$d/rec.txt")
"$cli" run "$d/shared.arc1" --project "$d/s.sav" --frames 3 --record "$d/rec2.txt" >/dev/null
[ "$a" = "$(grep '^# cartridge' "$d/rec2.txt")" ] || fail "cartridge id changed by pack"
if "$cli" run "$d/p.arc1" --project "$d/p.sav" --input "$d/rec.txt" --frames 3 >/dev/null 2>&1
then fail "replay accepted changed project data"; fi
cp "$d/before.sav" "$d/replay.sav"
"$cli" run "$d/p.arc1" --project "$d/replay.sav" --input "$d/rec.txt" --frames 3 >/dev/null
cmp -s "$d/before.sav" "$d/replay.sav" || fail "replay modified the save"
# libretro: two separate processes, SAVE_RAM carried in a .srm file
"$cli" build games/projtest/projtest.c "$d/l.arc1" >/dev/null
build/libretro_host ./arcade1_libretro.so "$d/l.arc1" "$d/l.srm"
build/libretro_host ./arcade1_libretro.so "$d/l.arc1" "$d/l.srm"
cmp -s "$d/l.arc1" "$d/orig.arc1" || fail "core modified the cartridge"
expect "$(run "$d/l.arc1" --project "$d/l.srm")" "boots=3 status=0"  # .srm == .sav
echo "roundtrip: OK"
