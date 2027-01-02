#!/bin/sh
set -eu

cli=build/arcade1
d=$(mktemp -d)
trap 'rm -rf "$d"' EXIT

fail() { echo "editor input chords: FAIL: $1"; exit 1; }
expect() {
    case "$1" in
        *"$2"*) ;;
        *) fail "wanted '$2', got '$1'" ;;
    esac
}

"$cli" build games/editor/editor.c "$d/editor.arc1" >/dev/null

saved=$("$cli" run "$d/editor.arc1" --input tests/editor/b_start.txt \
    --project "$d/editor.sav" --frames 5 --quiet --vars level)
expect "$saved" "var level = 1"

loaded=$("$cli" run "$d/editor.arc1" --project "$d/editor.sav" \
    --frames 1 --quiet --vars level)
expect "$loaded" "var level = 1"

resized=$("$cli" run "$d/editor.arc1" --input tests/editor/a_resize.txt \
    --frames 3 --quiet --vars level,sel_w)
expect "$resized" "var level = 0"
expect "$resized" "var sel_w = 5"

echo "editor input chords: OK"