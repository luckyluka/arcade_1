import argparse
import struct
import subprocess
from pathlib import Path


def read_v1_rom(path: Path) -> bytes:
    image = path.read_bytes()
    if image[:4] != b"ARC1":
        raise SystemExit(f"{path}: expected ARC1 container")
    if len(image) < 16:
        raise SystemExit(f"{path}: ARC1 header is too short")
    version = image[4]
    if version != 1:
        raise SystemExit(f"{path}: expected v1 container, found version {version}")
    size = struct.unpack_from("<I", image, 8)[0]
    if len(image) != 16 + size:
        raise SystemExit(f"{path}: payload size mismatch")
    return image[16:]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("game_arc1", type=Path)
    parser.add_argument("aset", type=Path)
    parser.add_argument("demo_arc1", type=Path)
    parser.add_argument("--packer", type=Path, default=Path("build/packarc1"))
    args = parser.parse_args()

    rom_path = Path("build") / f"{args.game_arc1.stem}.rom.bin"
    rom_path.parent.mkdir(parents=True, exist_ok=True)
    rom_path.write_bytes(read_v1_rom(args.game_arc1))
    args.demo_arc1.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [str(args.packer), str(rom_path), str(args.aset),
         str(args.demo_arc1), "--zlib"],
        check=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
