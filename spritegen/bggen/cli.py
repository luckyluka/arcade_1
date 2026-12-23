import argparse
import sys
from pathlib import Path

from .config import ConfigError, load_stage
from .master import write_master
from .upscale import upscale_dry, upscale_gpu
from .finish import finish_layer
from .blend import blend_tiles
from .pack import pack_stages, print_info


def _stage_argument(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("stage", help="path to stage YAML")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="bggen")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("master", "upscale", "blend", "finish", "pack", "all", "info"):
        command = sub.add_parser(name)
        if name == "pack":
            command.add_argument("stages", nargs="+", help="stage YAML files")
            command.add_argument("--out", required=True, help="output directory")
        elif name == "info":
            command.add_argument("manifest", help="build manifest JSON")
        elif name == "all":
            _stage_argument(command)
            command.add_argument("--dry", action="store_true")
            command.add_argument("--pack", action="store_true")
        else:
            _stage_argument(command)
            if name == "upscale":
                command.add_argument("--dry", action="store_true")
                command.add_argument("--resume", action="store_true")
                command.add_argument("--strength", type=float, default=0.40)
                command.add_argument("--steps", type=int, default=5)
                command.add_argument("--guidance", type=float, default=1.5)
                command.add_argument("--model", default="stable-diffusion-v1-5/stable-diffusion-v1-5")
            command.add_argument("--layer")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "all":
            stage = load_stage(args.stage)
            root = Path(args.stage).resolve().parent.parent
            write_master(stage, root)
            if args.dry:
                upscale_dry(stage, root)
            else:
                upscale_gpu(stage, root, strength=0.40, steps=5, guidance=1.5)
            blend_tiles(stage, root)
            finish_layer(stage, root)
            if getattr(args, "pack", False):
                pack_stages([args.stage], str(root / "build"))
                print(f"packed {stage.name} to {root / 'build'}")
            print(f"loaded stage {stage.name}: {len(stage.layers)} layers")
            return 0
        if args.command in ("master", "upscale", "blend", "finish"):
            stage = load_stage(args.stage)
            if args.command == "master":
                names = {args.layer} if args.layer else None
                root = Path(args.stage).resolve().parent.parent
                write_master(stage, root, names)
            elif args.command == "upscale":
                names = {args.layer} if args.layer else None
                root = Path(args.stage).resolve().parent.parent
                if args.dry:
                    upscale_dry(stage, root, names)
                else:
                    upscale_gpu(
                        stage,
                        root,
                        names,
                        resume=args.resume,
                        strength=args.strength,
                        steps=args.steps,
                        guidance=args.guidance,
                        model_id=args.model,
                    )
            elif args.command == "finish":
                names = {args.layer} if args.layer else None
                root = Path(args.stage).resolve().parent.parent
                finish_layer(stage, root, names)
            elif args.command == "blend":
                names = {args.layer} if args.layer else None
                root = Path(args.stage).resolve().parent.parent
                blend_tiles(stage, root, names)
            else:
                print(f"{args.command}: not implemented")
            return 0
        if args.command == "pack":
            pack_stages(args.stages, args.out)
            print(f"packed {len(args.stages)} stage(s) to {args.out}")
            return 0
        if args.command == "info":
            print_info(args.manifest)
            return 0
    except ConfigError as exc:
        print(f"bggen: error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
