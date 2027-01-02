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

probe=$("$cli" run "$rom" --syms "$syms" --project "$d/probe.sav" \
    --input "$input" --frames 90 --strict --quiet \
    --vars state,editor_layer,editor_selection_w,editor_paint_count,editor_probe_tile,editor_probe_enemy_count)
expect "$probe" "var editor_probe_tile = 33"
expect "$probe" "var editor_probe_enemy_count = 0"
expect "$probe" "var editor_selection_w = 2"
expect "$probe" "var editor_paint_count = 2"

run=$("$cli" run "$rom" --syms "$syms" --project "$d/workflow.sav" \
    --input "$input" --frames 125 --strict --quiet \
    --vars state,editor_layer,editor_cursor_x,editor_cursor_row,editor_selection_w,editor_enemy_count,editor_enemy_spacing,editor_paint_count,editor_enemy_place_count,editor_save_count,editor_reload_count,editor_test_count,editor_test_cursor_row,editor_return_count,editor_probe_enemy_count)
expect "$run" "var state = 5"
expect "$run" "var editor_layer = 1"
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

overrides=$("$cli" run build/shmup_tiny.arc1 \
    --syms build/shmup_tiny-v1.syms --project "$d/overrides.sav" \
    --input games/shmup/editor_override_input.txt --frames 8 \
    --strict --quiet \
    --vars state,level_override_count,editor_save_count,editor_reload_count)
expect "$overrides" "var state = 5"
expect "$overrides" "var level_override_count = 1"
expect "$overrides" "var editor_save_count = 1"
expect "$overrides" "var editor_reload_count = 1"

"$cli" test "$rom" --syms "$syms" --project "$d/golden.sav" \
    --input "$input" --frames 125 --strict --golden "$golden"
echo "shmup editor workflow: OK"
