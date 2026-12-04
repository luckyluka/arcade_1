#!/usr/bin/env python3
"""Generate Cloudfall's deterministic, palette-role ArcForge .px fragments."""

from pathlib import Path

OUT = Path(__file__).resolve().parents[2] / "arcforge/examples/fragments/cloudfall"

LEGEND = """\
  . transparent
  o outline
  s steel.shadow
  m steel.base
  l steel.light
  b blue.base
  c blue.light
  r red.base
  p red.light
  G gold.shadow
  g gold.base
  y gold.light"""


def fit(rows, width, height):
    too_wide = max(rows, key=len)
    if len(rows) > height or len(too_wide) > width:
        raise ValueError(
            f"art exceeds declared pixel dimensions ({len(rows)} rows, "
            f"widest row {len(too_wide)}px {too_wide!r}; "
            f"expected at most {width}x{height}"
        )
    blank = "." * width
    result = [blank] * ((height - len(rows)) // 2)
    result.extend(row.center(width, ".") for row in rows)
    result.extend([blank] * (height - len(result)))
    if any(len(row) != width for row in result):
        raise ValueError("art row did not fit declared width")
    return result


def write_px(name, width, height, rows, anchor=None):
    anchor = anchor or (width // 2, height // 2)
    body = fit(rows, width, height)
    text = [
        "px 1", f"name {name}", f"size {width} {height}",
        f"anchor attach {anchor[0]} {anchor[1]}", "legend", LEGEND, "rows",
        *("  " + row for row in body), "",
    ]
    (OUT / f"{name}.px").write_text("\n".join(text), encoding="ascii")


def player():
    rows = [
        "oooo",
        "ommmmo",
        "omllmo",
        "ommbbmmo",
        "ommbccbmmo",
        "ommbccbmmo",
        "ommbbbbmmo",
        "ommmmmmmmo",
        "omrrmmrrmmo",
        "omrrmmrrmmo",
        "ommmmmmmllmo",
        "ommmmmmmllmo",
        "ommmllmmmmmo",
        "ommmllmmmmmo",
        "ommmmmmmmmmo",
        "ommmmmmmmmmo",
        "ommmmmmmmmmo",
        "ommmmmmmmmmo",
        "ommmmmmmmmmo",
        "ommmmmmmmmmo",
        "ommmmmmmmmo",
        "ommmmmmmmmo",
        "ommmmmmmmo",
        "ommmmmmmmo",
        "ommmmmmo",
        "ommmmmmo",
        "ommmmo",
        "ommmmo",
        "ommo",
        "ommo",
        "oooo",
    ]
    write_px("player", 24, 32, rows, (12, 16))


def enemy_scout():
    rows = [
        "oo",
        "orpo",
        "orrppo",
        "orrppppo",
        "orrppppppo",
        "orrppppppppo",
        "orrppppppppo",
        "orrmrrppmrppo",
        "orrmmrrrrmmppo",
        "orrmrrrrrrmrppo",
        "orrppppppppppo",
        "orrppppppppo",
        "orrppppppo",
        "orrpppo",
        "orpo",
        "oo",
    ]
    write_px("enemy_scout", 16, 16, rows)


def enemy_interceptor():
    rows = [
        "oo",
        "orpo",
        "orrppo",
        "orrppppo",
        "orrppppppo",
        "orrppppppppo",
        "ooorrmmrrmmrrpppooo",
        "orrmmrrpppprrmmrrppo",
        "orrmmrrrrrrmmrrppo",
        "orrmmmrrrrmmmrrppo",
        "orrmmmrrppprrmmrrppo",
        "orrmmrrpppprrmmrrppo",
        "orrpppooorrpppo",
        "orrppo..orrppo",
        "orpo....orpo",
        "oo......oo",
    ]
    write_px("enemy_interceptor", 20, 16, rows)


def enemy_bomber():
    rows = [
        "oooo",
        "orrrroo",
        "orrrppprroo",
        "orrrpppppproo",
        "orrrppppppppproo",
        "orrrpppppppppppproo",
        "orrmmrrpppppprrmmrrppo",
        "orrmmmrrpppprrmmmrrppo",
        "orrmmmmrrrrrrmmmmrrppo",
        "orrmmmllmrrrrmllmmmrrppo",
        "orrmmmllmrrrrmllmmmrrppo",
        "orrmmmmrrrrrrmmmmrrppo",
        "orrmmmrrpppprrmmmrrppo",
        "orrmmrrpppppprrmmrrppo",
        "orrrpppppppppppproo",
        "orrrppppppppppproo",
        "orrrpppppppproo",
        "orrrppppproo",
        "orrrrroo",
        "oooo",
    ]
    write_px("enemy_bomber", 24, 20, rows)


def boss():
    width, height = 64, 48
    grid = [["."] * width for _ in range(height)]
    for y in range(3, 43):
        if y < 9:
            half = 8 + (y - 3) * 4
        elif y < 22:
            half = 31
        elif y < 34:
            half = 31 - (y - 22)
        else:
            half = max(4, 19 - (y - 34) * 2)
        left, right = width // 2 - half, width // 2 + half - 1
        for x in range(left, right + 1):
            grid[y][x] = "o" if x in (left, right) else "m"

    def paint(x1, y1, x2, y2, color):
        for y in range(y1, y2 + 1):
            for x in range(x1, x2 + 1):
                if 0 <= x < width and 0 <= y < height and grid[y][x] != ".":
                    grid[y][x] = color

    paint(22, 12, 41, 15, "s")
    paint(26, 13, 37, 17, "b")
    paint(29, 13, 34, 17, "c")
    paint(20, 22, 43, 26, "r")
    paint(22, 23, 41, 25, "p")
    paint(29, 34, 34, 39, "G")
    paint(30, 35, 33, 38, "y")
    for y in range(10, 19):
        paint(5, y, 9, y, "s")
        paint(54, y, 58, y, "s")
    for y in range(10, 16):
        paint(6, y, 8, y, "l")
        paint(55, y, 57, y, "l")
    write_px("boss", width, height, ["".join(row) for row in grid], (32, 24))


def bullet(name, base, highlight):
    rows = [
        "oo",
        "o" + base + "o",
        "o" + highlight + base + "o",
        "o" + highlight + base + "o",
        "o" + base + "o",
        "o" + base + "o",
        "oo",
    ]
    write_px(name, 8, 8, rows)


def explosion():
    width = height = 16
    frames = []
    radii = [2, 4, 6, 5]
    for frame, radius in enumerate(radii):
        grid = [["."] * width for _ in range(height)]
        for y in range(height):
            for x in range(width):
                d = max(abs(x - 7), abs(y - 7))
                if d <= radius:
                    if d == radius:
                        grid[y][x] = "o"
                    elif frame == 0:
                        grid[y][x] = "y" if d == 0 else "g"
                    elif frame == 1:
                        grid[y][x] = "y" if d < 2 else "g" if d < 3 else "r"
                    elif frame == 2:
                        grid[y][x] = "y" if d < 2 else "g" if d < 4 else "r"
                    else:
                        grid[y][x] = "g" if (x + y) % 2 else "r"
        if frame == 3:
            for x, y in ((2, 3), (12, 4), (3, 12), (11, 11)):
                grid[y][x] = "y"
        frames.append(grid)
    lines = [
        "px 2", "name explosion", "size 16 16", "frames 4", "fps 12",
        "anchor attach 8 8", "legend", LEGEND,
    ]
    for index, frame in enumerate(frames):
        lines.extend([f"frame {index}", *("  " + "".join(row) for row in frame)])
    lines.append("")
    (OUT / "explosion.px").write_text("\n".join(lines), encoding="ascii")


def clouds():
    width, height = 32, 24
    far = [["b"] * width for _ in range(height)]
    for y, start, end, color in (
        (4, 2, 13, "s"), (5, 1, 15, "m"), (6, 3, 12, "l"),
        (11, 17, 29, "s"), (12, 16, 30, "m"), (13, 19, 28, "l"),
        (18, 5, 20, "s"), (19, 3, 22, "m"), (20, 7, 18, "l"),
    ):
        for x in range(start, end + 1):
            far[y][x] = color
    write_px("cloud_far", width, height, ["".join(row) for row in far])

    near = [["."] * width for _ in range(height)]
    for x1, x2, y, color in (
        (2, 12, 5, "o"), (0, 15, 6, "l"), (3, 13, 7, "m"),
        (19, 30, 15, "o"), (17, 31, 16, "l"), (19, 28, 17, "m"),
        (6, 22, 21, "o"), (4, 24, 22, "l"),
    ):
        for x in range(x1, x2 + 1):
            near[y][x] = color
    write_px("cloud_near", width, height, ["".join(row) for row in near])


DIGITS = {
    "0": ("111", "101", "101", "101", "111"),
    "1": ("010", "110", "010", "010", "111"),
    "2": ("111", "001", "111", "100", "111"),
    "3": ("111", "001", "111", "001", "111"),
    "4": ("101", "101", "111", "001", "001"),
    "5": ("111", "100", "111", "001", "111"),
    "6": ("111", "100", "111", "101", "111"),
    "7": ("111", "001", "010", "010", "010"),
    "8": ("111", "101", "111", "101", "111"),
    "9": ("111", "101", "111", "001", "111"),
}


def digits():
    frames = []
    for digit in "0123456789":
        rows = []
        for row in DIGITS[digit]:
            rows.append("".join("l" if bit == "1" else "." for bit in row))
        frames.append(fit(rows, 8, 12))
    lines = [
        "px 2", "name digits", "size 8 12", "frames 10", "fps 8",
        "anchor attach 4 6", "legend", LEGEND,
    ]
    for index, frame in enumerate(frames):
        lines.extend([f"frame {index}", *("  " + row for row in frame)])
    lines.append("")
    (OUT / "digits.px").write_text("\n".join(lines), encoding="ascii")


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    player()
    enemy_scout()
    enemy_interceptor()
    enemy_bomber()
    boss()
    bullet("player_bullet", "b", "c")
    bullet("enemy_bullet", "r", "p")
    explosion()
    clouds()
    digits()


if __name__ == "__main__":
    main()
