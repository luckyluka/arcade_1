#!/usr/bin/env python3
"""Lint games/flyover/level.h for tempo, variety, bounds, and structure."""

import re
import sys
from pathlib import Path

PIECE_NAMES = {
    "PIECE_WALL": 0,
    "PIECE_RAIN": 1,
    "PIECE_PINCER": 2,
    "PIECE_SWEEP": 3,
    "PIECE_NEST": 4,
    "PIECE_CURTAIN": 5,
    "PIECE_MIRROR": 6,
    "PIECE_COLUMN_G": 7,
    "PIECE_SILENCE": 8,
    "PIECE_SWARM": 9,
    "PIECE_AMBUSH": 10,
}

# Approximate foe HP spawned by each piece (for 600-px intensity curve).
def piece_hp(piece, x, b):
    if piece == "PIECE_WALL":
        return 8  # ~8 divers of hp 1
    if piece == "PIECE_RAIN":
        return 6  # 6 divers of hp 1
    if piece == "PIECE_PINCER":
        pairs = b if b > 0 else 2
        return pairs * 2 * 2  # weaver hp 2
    if piece == "PIECE_SWEEP":
        return 5  # 5 darts of hp 1
    if piece == "PIECE_NEST":
        return 2 * 3 + b  # 2 sentries (hp 3) + divers
    if piece == "PIECE_CURTAIN":
        tanks = b if b > 0 else 1
        return tanks * 5  # tank hp 5
    if piece == "PIECE_MIRROR":
        cnt = b if b > 0 else 1
        return cnt * 4  # ace hp 4
    if piece == "PIECE_COLUMN_G":
        return 5  # escort tank hp 5
    if piece == "PIECE_SILENCE":
        return 0
    if piece == "PIECE_SWARM":
        return b if b > 0 else 6
    if piece == "PIECE_AMBUSH":
        cnt = b if b > 0 else 3
        return cnt * 2
    return 0


def alt_band(dist):
    # Matches profile[] in flyover.c (v0.5: 960x540, dist doubled)
    if dist < 8000:
        return "strat"
    if dist < 43200:
        return "sky"
    if dist < 52800:
        return "farmland"
    return "forest"


def parse_events(text):
    ev_re = re.compile(
        r"\{\s*(\d+)\s*,\s*(EV_\w+)\s*,\s*([^,\s]+)\s*,\s*(-?\d+)\s*,\s*(\d+)\s*\}"
    )
    events = []
    for m in ev_re.finditer(text):
        at = int(m.group(1))
        op = m.group(2)
        a = m.group(3)
        x = int(m.group(4))
        b = int(m.group(5))
        events.append((at, op, a, x, b))
    return events


def main():
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else \
        Path(__file__).resolve().parent / "level.h"
    text = path.read_text(encoding="utf-8")
    events = parse_events(text)
    if not events:
        print(f"level_lint: no events found in {path}", file=sys.stderr)
        return 1

    errors = []
    prev_at = -1
    prev_piece = None
    last_piece_before_boss = None
    recent_pieces = []  # (at, piece)
    sec_has_silence = True
    sec_id = 0

    for at, op, a, x, b in events:
        if at < prev_at:
            errors.append(f"at={at}: out of order (prev={prev_at})")
        prev_at = at

        if op == "EV_BANNER":
            if sec_id > 0 and not sec_has_silence:
                errors.append(f"section {sec_id} has no PIECE_SILENCE")
            sec_id = int(a)
            sec_has_silence = False
            continue

        if op == "EV_GROUND":
            if x < 0 or x > 960:
                errors.append(f"at={at}: EV_GROUND x={x} out of [0, 960]")
            continue

        if op == "EV_STRUCT":
            if b < -128 or b > 0:
                errors.append(f"at={at}: EV_STRUCT y(b)={b} out of [-128, 0]")
            if x < 0 or x > 960:
                errors.append(f"at={at}: EV_STRUCT x={x} out of [0, 960]")
            continue

        if op == "EV_BOSS":
            if last_piece_before_boss != "PIECE_SILENCE":
                errors.append(f"at={at}: EV_BOSS not preceded by PIECE_SILENCE")
            last_piece_before_boss = None
            continue

        if op != "EV_PIECE":
            continue

        if a not in PIECE_NAMES:
            errors.append(f"at={at}: unknown piece {a}")
            continue

        if a != "PIECE_SWEEP" and (x < 0 or x > 960):
            errors.append(f"at={at}: {a} x={x} out of [0, 960]")

        if a == prev_piece:
            errors.append(f"at={at}: consecutive duplicate {a}")
        prev_piece = a
        last_piece_before_boss = a

        if a == "PIECE_SILENCE":
            sec_has_silence = True

        recent_pieces = [(t, p) for (t, p) in recent_pieces if at - t <= 3000]
        if sum(1 for (_, p) in recent_pieces if p == a) >= 2:
            errors.append(f"at={at}: {a} appears >2 times in 3000 px window")
        recent_pieces.append((at, a))

    if sec_id > 0 and not sec_has_silence:
        errors.append(f"section {sec_id} has no PIECE_SILENCE")

    # Field fit: every field must fit its C type in struct ev
    # at: unsigned short [0, 65535]; x: short [-32768, 32767];
    # b: short [-32768, 32767]; op: enum name (validated above); a: enum name or u16
    for at, op, a, x, b in events:
        if at < 0 or at > 65535:
            errors.append(f"at={at}: EV at out of unsigned short range")
        if x < -32768 or x > 32767:
            errors.append(f"at={at}: EV x={x} out of short range")
        if b < -32768 or b > 32767:
            errors.append(f"at={at}: EV b={b} out of short range")

    # 600-px intensity report & ceiling check
    max_at = max(e[0] for e in events)
    windows = {}
    for at, op, a, x, b in events:
        if op != "EV_PIECE":
            continue
        w = at // 600
        hp = piece_hp(a, x, b)
        windows.setdefault(w, []).append((a, hp))

    print("dist_win   band     hp  pieces")
    for w in range(0, (max_at // 600) + 1):
        items = windows.get(w, [])
        total_hp = sum(hp for _, hp in items)
        names = ",".join(p.replace("PIECE_", "") for p, _ in items) or "-"
        band = alt_band(w * 600)
        ceil = 0 if w == 0 else 28
        if total_hp > ceil:
            errors.append(f"window {w*600}..{(w+1)*600}: hp={total_hp} > ceiling {ceil}")
        print(f"{w*600:5d}..{(w+1)*600:<5d} {band:<8s} {total_hp:2d}  {names}")

    if errors:
        for err in errors:
            print(f"ERROR: {err}", file=sys.stderr)
        return 1
    print(f"level_lint: {len(events)} events OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
