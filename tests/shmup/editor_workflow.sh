#!/bin/sh
set -eu

root=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
cd "$root"

cli=build/arcade1
rom=build/shmup.arc1
syms=build/shmup-v1.syms
input=games/shmup/editor_input.txt
golden=games/shmup/editor_golden.txt
d=$(mktemp -d)
trap 'rm -rf "$d"' EXIT

fail() { echo "shmup editor workflow: FAIL: $1"; exit 1; }
expect() {
    case "$1" in
        *"$2"*) ;;
        *) fail "wanted '$2', got '$1'" ;;
    esac
}

run_editor() {
    "$cli" run "$rom" --syms "$syms" --input "$1" --frames "$2" \
        --strict --quiet --vars "$3"
}

move=$(run_editor games/shmup/editor_repeat_move_input.txt 20 \
    editor_cursor_row)
expect "$move" "var editor_cursor_row = 1"
move=$(run_editor games/shmup/editor_repeat_move_input.txt 21 \
    editor_cursor_row)
expect "$move" "var editor_cursor_row = 2"
move=$(run_editor games/shmup/editor_repeat_move_input.txt 25 \
    editor_cursor_row)
expect "$move" "var editor_cursor_row = 3"
move=$(run_editor games/shmup/editor_repeat_move_input.txt 29 \
    editor_cursor_row)
expect "$move" "var editor_cursor_row = 4"
move=$(run_editor games/shmup/editor_repeat_move_input.txt 48 \
    editor_cursor_row)
expect "$move" "var editor_cursor_row = 2"

resize=$(run_editor games/shmup/editor_repeat_resize_input.txt 25 \
    editor_selection_w)
expect "$resize" "var editor_selection_w = 2"
resize=$(run_editor games/shmup/editor_repeat_resize_input.txt 26 \
    editor_selection_w)
expect "$resize" "var editor_selection_w = 3"
resize=$(run_editor games/shmup/editor_repeat_resize_input.txt 30 \
    editor_selection_w)
expect "$resize" "var editor_selection_w = 4"
resize=$(run_editor games/shmup/editor_repeat_resize_input.txt 34 \
    editor_selection_w)
expect "$resize" "var editor_selection_w = 5"
resize=$(run_editor games/shmup/editor_repeat_resize_input.txt 39 \
    editor_selection_w,editor_paint_count,editor_cursor_x)
expect "$resize" "var editor_selection_w = 6"
expect "$resize" "var editor_paint_count = 0"
expect "$resize" "var editor_cursor_x = 15"

tile=$(run_editor games/shmup/editor_repeat_tile_input.txt 35 \
    editor_layer,editor_tile_choice_count,editor_cursor_x)
expect "$tile" "var editor_layer = 0"
expect "$tile" "var editor_tile_choice_count = 4"
expect "$tile" "var editor_cursor_x = 15"

enemy=$(run_editor games/shmup/editor_repeat_enemy_input.txt 52 \
    editor_layer,editor_enemy_count,editor_enemy_spacing,editor_cursor_row,editor_cursor_x)
expect "$enemy" "var editor_layer = 3"
expect "$enemy" "var editor_enemy_count = 3"
expect "$enemy" "var editor_enemy_spacing = 56"
expect "$enemy" "var editor_cursor_row = 0"
expect "$enemy" "var editor_cursor_x = 15"

release=$(run_editor games/shmup/editor_release_input.txt 8 \
    editor_paint_count)
expect "$release" "var editor_paint_count = 0"
release=$(run_editor games/shmup/editor_release_input.txt 9 \
    editor_paint_count)
expect "$release" "var editor_paint_count = 1"
release=$(run_editor games/shmup/editor_release_input.txt 14 \
    editor_paint_count,editor_cursor_x,editor_test_count)
expect "$release" "var editor_paint_count = 2"
expect "$release" "var editor_cursor_x = 15"
expect "$release" "var editor_test_count = 0"
release=$(run_editor games/shmup/editor_release_input.txt 17 \
    editor_paint_count,editor_cursor_x)
expect "$release" "var editor_paint_count = 2"
expect "$release" "var editor_cursor_x = 16"
release=$(run_editor games/shmup/editor_release_input.txt 21 \
    state,editor_paint_count,editor_cursor_x,editor_test_count)
expect "$release" "var state = 6"
expect "$release" "var editor_paint_count = 2"
expect "$release" "var editor_cursor_x = 16"
expect "$release" "var editor_test_count = 1"

chord=$(run_editor games/shmup/editor_start_first_chord_input.txt 9 \
    state,editor_paint_count,editor_test_count)
expect "$chord" "var state = 6"
expect "$chord" "var editor_paint_count = 0"
expect "$chord" "var editor_test_count = 1"
chord=$(run_editor games/shmup/editor_start_first_reload_input.txt 9 \
    state,editor_paint_count,editor_reload_count)
expect "$chord" "var state = 5"
expect "$chord" "var editor_paint_count = 0"
expect "$chord" "var editor_reload_count = 1"

confirm=$(run_editor games/shmup/editor_confirm_input.txt 10 \
    editor_dirty,editor_reload_confirmation,editor_reload_count,editor_paint_count)
expect "$confirm" "var editor_dirty = 1"
expect "$confirm" "var editor_reload_confirmation = 1"
expect "$confirm" "var editor_reload_count = 0"
expect "$confirm" "var editor_paint_count = 1"
confirm=$(run_editor games/shmup/editor_confirm_input.txt 14 \
    editor_dirty,editor_reload_confirmation,editor_reload_count,editor_probe_tile,editor_paint_count)
expect "$confirm" "var editor_dirty = 0"
expect "$confirm" "var editor_reload_confirmation = 0"
expect "$confirm" "var editor_reload_count = 1"
expect "$confirm" "var editor_probe_tile = 33"
expect "$confirm" "var editor_paint_count = 1"
cancel=$(run_editor games/shmup/editor_confirm_cancel_input.txt 13 \
    editor_dirty,editor_reload_confirmation,editor_reload_count,editor_paint_count)
expect "$cancel" "var editor_dirty = 1"
expect "$cancel" "var editor_reload_confirmation = 0"
expect "$cancel" "var editor_reload_count = 0"
expect "$cancel" "var editor_paint_count = 1"

save_press=$("$cli" run "$rom" --syms "$syms" --project "$d/press.sav" \
    --input "$input" --frames 153 --strict --quiet --vars editor_save_count)
expect "$save_press" "var editor_save_count = 0"
save_release=$("$cli" run "$rom" --syms "$syms" --project "$d/release.sav" \
    --input "$input" --frames 154 --strict --quiet --vars editor_save_count)
expect "$save_release" "var editor_save_count = 1"

probe=$("$cli" run "$rom" --syms "$syms" --project "$d/probe.sav" \
    --input "$input" --frames 139 --strict --quiet \
    --vars state,editor_layer,editor_cursor_row,editor_selection_w,editor_paint_count,editor_probe_tile)
expect "$probe" "var state = 5"
expect "$probe" "var editor_layer = 0"
expect "$probe" "var editor_cursor_row = 30"
expect "$probe" "var editor_probe_tile = 33"
expect "$probe" "var editor_selection_w = 2"
expect "$probe" "var editor_paint_count = 2"

run=$("$cli" run "$rom" --syms "$syms" --project "$d/workflow.sav" \
    --input "$input" --frames 162 --strict --quiet \
    --vars state,editor_layer,editor_cursor_x,editor_cursor_row,editor_selection_w,editor_enemy_count,editor_enemy_spacing,editor_paint_count,editor_enemy_place_count,editor_save_count,editor_reload_count,editor_test_count,editor_test_cursor_row,editor_return_count,editor_probe_enemy_count)
expect "$run" "var state = 5"
expect "$run" "var editor_layer = 3"
expect "$run" "var editor_cursor_x = 15"
expect "$run" "var editor_cursor_row = 30"
expect "$run" "var editor_test_cursor_row = 30"
expect "$run" "var editor_selection_w = 2"
expect "$run" "var editor_paint_count = 2"
expect "$run" "var editor_enemy_place_count = 1"
expect "$run" "var editor_enemy_count = 2"
expect "$run" "var editor_enemy_spacing = 40"
expect "$run" "var editor_probe_enemy_count = 1"
expect "$run" "var editor_save_count = 1"
expect "$run" "var editor_reload_count = 1"
expect "$run" "var editor_test_count = 1"
expect "$run" "var editor_return_count = 1"

cp "$d/workflow.sav" "$d/workflow-roundtrip.sav"
resave=$("$cli" run "$rom" --syms "$syms" \
    --project "$d/workflow-roundtrip.sav" \
    --input games/shmup/editor_resave_input.txt --frames 7 \
    --strict --quiet --vars editor_save_count)
expect "$resave" "var editor_save_count = 1"
python3 tests/shmup/compare_level_records.py \
    "$d/workflow.sav" "$d/workflow-roundtrip.sav"

overrides=$("$cli" run build/shmup_tiny.arc1 \
    --syms build/shmup_tiny-v1.syms --project "$d/overrides.sav" \
    --input games/shmup/editor_override_input.txt --frames 8 \
    --strict --quiet \
    --vars state,level_override_count,editor_save_count,editor_reload_count)
expect "$overrides" "var state = 5"
expect "$overrides" "var level_override_count = 1"
expect "$overrides" "var editor_save_count = 1"
expect "$overrides" "var editor_reload_count = 1"

cp "$d/overrides.sav" "$d/overrides-roundtrip.sav"
resave=$("$cli" run build/shmup_tiny.arc1 \
    --syms build/shmup_tiny-v1.syms --project "$d/overrides-roundtrip.sav" \
    --input games/shmup/editor_resave_input.txt --frames 7 \
    --strict --quiet --vars editor_save_count,level_override_count)
expect "$resave" "var editor_save_count = 1"
expect "$resave" "var level_override_count = 1"
python3 tests/shmup/compare_level_records.py \
    "$d/overrides.sav" "$d/overrides-roundtrip.sav"

"$cli" test "$rom" --syms "$syms" --project "$d/golden.sav" \
    --input "$input" --frames 162 --strict --golden "$golden"
echo "shmup editor workflow: OK"
