"""Path arguments for the spritegen scripts.

A bare `sys.argv[1]` turned `python fx.py --help` into a directory called
`--help` (that is how `spritegen/--help/` got committed).  Every script that
reads a path out of argv goes through `path_arg`, which refuses anything that
looks like an option, so `--help` can never become a directory again.
"""

from __future__ import annotations

import sys


def path_arg(index: int, default: str | None = None) -> str:
    """Return `sys.argv[index]` as a string, or `default` when it is absent.

    Raises SystemExit when the value starts with `-`, before the script has
    created or written anything.
    """
    if len(sys.argv) <= index:
        if default is None:
            raise SystemExit(f"usage: {sys.argv[0]} <path> [args...]")
        return default
    value = sys.argv[index]
    if value.startswith("-"):
        raise SystemExit(
            f"{sys.argv[0]}: path argument must not start with '-': {value}\n"
            f"usage: {sys.argv[0]} <path> [args...]"
        )
    return value
