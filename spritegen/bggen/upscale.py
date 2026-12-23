import argparse
import hashlib
import json
import time
from pathlib import Path
from typing import Iterable

from PIL import Image

from .config import Stage, Layer, load_stage


def tile_positions(layer: Layer) -> list[tuple[int, int, int, int]]:
    tile_w = min(layer.width, 512)
    tile_h = 512
    stride_x = 448 if layer.width > 512 else tile_w
    stride_y = 384
    positions: list[tuple[int, int, int, int]] = []
    xs = list(range(0, max(1, layer.width - tile_w + 1), stride_x))
    if xs[-1] + tile_w < layer.width:
        xs.append(layer.width - tile_w)
    if xs[0] != 0:
        xs.insert(0, 0)
    height = layer.height
    ys = list(range(0, max(1, height - tile_h + 1), stride_y))
    if ys[-1] + tile_h < height:
        ys.append(height - tile_h)
    if ys[0] != 0:
        ys.insert(0, 0)
    for y in ys:
        for x in xs:
            positions.append((x, y, tile_w, tile_h))
    return positions


def region_prompt(stage: Stage, layer: Layer, center_x: int, center_y: int) -> str:
    fraction = 1.0 - center_y / max(1, layer.height)
    cursor = 0.0
    for region in layer.regions:
        cursor += region.len
        if fraction <= cursor:
            return layer.prompts.get(region.kind, region.kind)
    return layer.prompts.get(layer.regions[-1].kind, layer.regions[-1].kind)


def padded_loop_base(full: Image.Image, overlap: int = 128) -> tuple[Image.Image, int]:
    width, height = full.size
    padded = Image.new(full.mode, (width, height + 2 * overlap))
    top = full.crop((0, height - overlap, width, height))
    bottom = full.crop((0, 0, width, overlap))
    padded.paste(top, (0, 0))
    padded.paste(full, (0, overlap))
    padded.paste(bottom, (0, overlap + height))
    return padded, overlap


def _wrap_upscale(image: Image.Image, out_width: int, out_height: int,
                  master_scale: int) -> Image.Image:
    in_w, in_h = image.size
    pad = max(1, round(128 / max(1, master_scale)))
    padded, _ = padded_loop_base(image, overlap=pad)
    scale_y = out_height / in_h
    target_h = max(1, int(round(padded.height * scale_y)))
    upscaled = padded.resize((out_width, target_h), Image.Resampling.BICUBIC)
    start = max(0, int(round(pad * scale_y)))
    return upscaled.crop((0, start, out_width, start + out_height))


def _scale_image(image: Image.Image, layer: Layer) -> Image.Image:
    if layer.kind == "loop":
        return _wrap_upscale(image, layer.width, layer.height, layer.master_scale)
    return image.resize((layer.width, layer.height), Image.Resampling.BICUBIC)


def upscale_dry(stage: Stage, root: Path, layer_names: set[str] | None = None) -> list[Path]:
    outputs: list[Path] = []
    stage_dir = root / "work" / stage.name
    for layer in stage.layers:
        if layer_names and layer.name not in layer_names:
            continue
        layer_dir = stage_dir / layer.name
        master_path = layer_dir / "master.png"
        if not master_path.exists():
            raise FileNotFoundError(f"missing master: {master_path}")

        master = Image.open(master_path).convert("RGB")
        base = _scale_image(master, layer)
        base_path = layer_dir / "base.png"
        base.save(base_path)
        outputs.append(base_path)

        mask_path = layer_dir / "mask.png"
        if mask_path.exists():
            mask = Image.open(mask_path).convert("L")
            mask_full = _scale_image(mask, layer)
            mask_full_path = layer_dir / "full_mask.png"
            mask_full.save(mask_full_path)
            outputs.append(mask_full_path)
    return outputs


def _params_hash(strength, steps, guidance, seed, model_id, layer, base_size):
    payload = {
        "strength": strength, "steps": steps, "guidance": guidance,
        "seed": seed, "model_id": model_id,
        "width": layer.width, "height": layer.height,
        "kind": layer.kind, "master_scale": layer.master_scale,
        "base_size": base_size,
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()[:16]


def upscale_gpu(
    stage: Stage,
    root: Path,
    layer_names: set[str] | None = None,
    resume: bool = True,
    strength: float = 0.40,
    steps: int = 5,
    guidance: float = 1.5,
    model_id: str = "stable-diffusion-v1-5/stable-diffusion-v1-5",
) -> list[Path]:
    if not 0.0 <= strength <= 1.0:
        raise ValueError("strength must be between 0.0 and 1.0")

    outputs: list[Path] = []
    stage_dir = root / "work" / stage.name
    pipeline = None
    try:
        for layer in stage.layers:
            if layer_names and layer.name not in layer_names:
                continue

            layer_dir = stage_dir / layer.name
            master_path = layer_dir / "master.png"
            if not master_path.exists():
                raise FileNotFoundError(f"missing master: {master_path}")
            master = Image.open(master_path).convert("RGB")
            base = _scale_image(master, layer)
            base_path = layer_dir / "base.png"
            base.save(base_path)
            outputs.append(base_path)

            mask_path = layer_dir / "mask.png"
            if mask_path.exists():
                mask = Image.open(mask_path).convert("L")
                mask_full = _scale_image(mask, layer)
                mask_full_path = layer_dir / "full_mask.png"
                mask_full.save(mask_full_path)
                outputs.append(mask_full_path)

            padded, offset = padded_loop_base(base) if layer.kind == "loop" else (base, 0)
            padded_height = padded.height
            tile_dir = layer_dir / "tiles"
            tile_dir.mkdir(parents=True, exist_ok=True)
            manifest_path = tile_dir / "manifest.json"
            params_hash = _params_hash(strength, steps, guidance, stage.seed, model_id, layer, base.size)
            tile_manifest = {
                "stage": stage.name,
                "layer": layer.name,
                "strength": strength,
                "steps": steps,
                "guidance": guidance,
                "seed": stage.seed,
                "loop_offset": offset,
                "params_hash": params_hash,
                "tiles": [],
            }

            existing_manifest = None
            if resume and manifest_path.exists():
                try:
                    existing_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                except (json.JSONDecodeError, OSError):
                    existing_manifest = None
            existing_tiles = {}
            existing_hash = None
            if existing_manifest is not None:
                existing_hash = existing_manifest.get("params_hash")
                for item in existing_manifest.get("tiles", []):
                    existing_tiles[int(item["index"])] = item

            if strength > 0.0:
                import torch
                from diffusers import LCMScheduler, StableDiffusionImg2ImgPipeline

                pipeline = StableDiffusionImg2ImgPipeline.from_pretrained(
                    model_id,
                    torch_dtype=torch.float16,
                    variant="fp16",
                    local_files_only=True,
                    safety_checker=None,
                    requires_safety_checker=False,
                )
                pipeline.scheduler = LCMScheduler.from_config(pipeline.scheduler.config)
                try:
                    pipeline.load_lora_weights(
                        "latent-consistency/lcm-lora-sdv1-5",
                        local_files_only=True,
                    )
                except Exception as exc:
                    raise RuntimeError(f"LCM-LoRA load failed: {exc}") from exc
                lora_path = Path("loras/pixelart.safetensors")
                if lora_path.exists():
                    try:
                        pipeline.load_lora_weights(
                            str(lora_path.parent), weight_name=lora_path.name,
                            adapter_name="style",
                        )
                        pipeline.set_adapters(["lcm", "style"], [1.0, 0.8])
                    except Exception as exc:
                        raise RuntimeError(f"style LoRA load failed: {exc}") from exc
                else:
                    pipeline.set_adapters(["lcm"], [1.0])
                pipeline.enable_attention_slicing()
                pipeline.enable_vae_tiling()
                pipeline = pipeline.to("cuda")

            tile_positions_for_padded = tile_positions(
                type("LoopLayer", (), {"width": padded.width, "height": padded_height})()
            )
            tile_index = 0
            for x, y, tile_w, tile_h in tile_positions_for_padded:
                crop = padded.crop((x, y, x + tile_w, y + tile_h)).convert("RGB")
                tile_name = f"tile_{tile_index:04d}_{y:04d}_{x:04d}.png"
                tile_path = tile_dir / tile_name
                skip = False
                if resume and tile_path.exists() and existing_hash == params_hash and tile_index in existing_tiles:
                    tile_manifest["tiles"].append({
                        "index": tile_index, "x": x, "y": y,
                        "width": tile_w, "height": tile_h, "file": tile_name,
                    })
                    tile_index += 1
                    continue

                start = time.monotonic()
                if strength == 0.0:
                    tile = crop
                else:
                    prompt_y = max(0, y + tile_h // 2 - offset)
                    prompt = (
                        stage.style
                        + ", "
                        + region_prompt(stage, layer, x + tile_w // 2, prompt_y)
                        + ", no text"
                    )
                    negative = stage.negative
                    seed = stage.seed + tile_index
                    generator = __import__("torch").Generator(device="cuda").manual_seed(seed)
                    result = pipeline(
                        prompt=prompt,
                        negative_prompt=negative,
                        image=crop,
                        strength=strength,
                        num_inference_steps=steps,
                        guidance_scale=guidance,
                        generator=generator,
                    )
                    tile = result.images[0].resize((tile_w, tile_h), Image.Resampling.BICUBIC)
                tile.save(tile_path)
                elapsed = time.monotonic() - start
                print(
                    f"tile {tile_index}: {tile_w}x{tile_h} "
                    f"at {x},{y} {elapsed:.3f}s"
                )
                tile_manifest["tiles"].append({
                    "index": tile_index, "x": x, "y": y,
                    "width": tile_w, "height": tile_h,
                    "file": tile_name,
                    "seed": stage.seed + tile_index,
                })
                tile_index += 1

            manifest_path.write_text(
                json.dumps(tile_manifest, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
            )

            # Assemble pasted tile canvas (raw paste, no LAB match).
            canvas = Image.new("RGB", padded.size)
            for item in tile_manifest["tiles"]:
                canvas.paste(
                    Image.open(tile_dir / item["file"]).convert("RGB"),
                    (item["x"], item["y"]),
                )
            if layer.kind == "loop":
                canvas = canvas.crop((0, offset, layer.width, offset + layer.height))
            pasted_path = layer_dir / "pasted.png"
            canvas.save(pasted_path)
            outputs.append(pasted_path)

            if pipeline is not None:
                del pipeline
                pipeline = None
                try:
                    import torch
                    torch.cuda.empty_cache()
                except Exception:
                    pass
    finally:
        if pipeline is not None:
            del pipeline
    return outputs


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="bggen upscale")
    parser.add_argument("stage")
    parser.add_argument("--layer")
    parser.add_argument("--dry", action="store_true")
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args(argv)
    stage = load_stage(args.stage)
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
            strength=0.40,
            steps=5,
            guidance=1.5,
        )
    return 0
