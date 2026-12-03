#!/usr/bin/env python3
"""Turn exported ArcForge frame PNGs and atlas.json into small GIF previews."""

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def command(program, *args):
    result = subprocess.run([program, *map(str, args)], capture_output=True)
    if result.returncode:
        sys.stderr.write(result.stderr.decode(errors="replace"))
        raise SystemExit(result.returncode)


def build_sequence(root, frames_dir, name, spec, scale, loops):
    frame_files = []
    for i in range(spec["frames"]):
        for _ in range(spec["durations"][i] * (1 if name != "attack" else 1)):
            frame_files.append(frames_dir / f"{name}_{i}.png")

    frame_files = frame_files * loops
    if not frame_files:
        raise SystemExit(f"animation {name} has no frames")

    with tempfile.TemporaryDirectory(prefix="arcforge-preview-") as temp:
        temp_dir = Path(temp)
        for i, frame in enumerate(frame_files):
            if not frame.exists():
                raise SystemExit(f"missing frame: {frame}")
            shutil.copyfile(frame, temp_dir / f"{i:04d}.png")

        out_dir = root / "out" / "previews"
        out_dir.mkdir(parents=True, exist_ok=True)
        gif = out_dir / f"{frames_dir.name}-{name}.gif"
        command(
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-framerate",
            str(spec["fps"]),
            "-i",
            str(temp_dir / "%04d.png"),
            "-vf",
            f"scale=iw*{scale}:ih*{scale}:flags=neighbor",
            "-loop",
            "0" if spec["loop"] else "-1",
            str(gif),
        )
        return gif


def main():
    parser = argparse.ArgumentParser(
        description="Create looped GIF previews from ArcForge render output."
    )
    parser.add_argument("directory", help="directory containing atlas.json and frame PNGs")
    parser.add_argument("--scale", type=int, default=16)
    parser.add_argument("--idle-loops", type=int, default=3)
    parser.add_argument("--walk-loops", type=int, default=3)
    args = parser.parse_args()

    frames_dir = Path(args.directory).resolve()
    atlas = json.loads((frames_dir / "atlas.json").read_text())
    root = frames_dir
    while root.parent != root and not (root / "out").exists():
        root = root.parent
    if not (root / "out").exists():
        root = Path.cwd()

    outputs = []
    animations = atlas["animations"]
    outputs.append(build_sequence(root, frames_dir, "idle", animations["idle"], args.scale, args.idle_loops))
    outputs.append(build_sequence(root, frames_dir, "walk", animations["walk"], args.scale, args.walk_loops))
    outputs.append(build_sequence(root, frames_dir, "attack", animations["attack"], args.scale, 1))

    for output in outputs:
        print(output)


if __name__ == "__main__":
    main()
