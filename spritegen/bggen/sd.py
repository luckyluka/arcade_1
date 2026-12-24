"""Shared Stable Diffusion loader for bggen.

This module is the only place that knows the SD model id, the LCM-LoRA id,
the local-only flag and the fp16/safetensors variant the cached model ships
with.  `upscale` loads one pipeline per run (not per layer) and frees it when
the run is over.

Everything here raises on failure: a missing model or a missing LCM-LoRA must
stop the run, never fall back to an unguided pipeline.
"""

from __future__ import annotations

import gc
from pathlib import Path

MODEL_ID = "stable-diffusion-v1-5/stable-diffusion-v1-5"
LORA_ID = "latent-consistency/lcm-lora-sdv1-5"
# Offline, diffusers cannot guess the file name from the hub, so name it.
LORA_WEIGHT_NAME = "pytorch_lora_weights.safetensors"
LOCAL_FILES_ONLY = True
STYLE_LORA_PATH = Path("loras/pixelart.safetensors")
STYLE_LORA_WEIGHT = 0.8


def load_pipeline(model_id: str = MODEL_ID, device: str = "cuda"):
    """Load SD 1.5 img2img + LCM-LoRA (plus the style LoRA when present).

    The cache holds fp16 `.safetensors` only, hence `variant="fp16"` and
    `use_safetensors=True`: asking for `.bin` was the M8 failure.
    """
    import torch
    from diffusers import LCMScheduler, StableDiffusionImg2ImgPipeline

    pipeline = StableDiffusionImg2ImgPipeline.from_pretrained(
        model_id,
        torch_dtype=torch.float16,
        variant="fp16",
        use_safetensors=True,
        local_files_only=LOCAL_FILES_ONLY,
        safety_checker=None,
        requires_safety_checker=False,
    )
    pipeline.scheduler = LCMScheduler.from_config(pipeline.scheduler.config)

    try:
        pipeline.load_lora_weights(
            LORA_ID,
            weight_name=LORA_WEIGHT_NAME,
            local_files_only=LOCAL_FILES_ONLY,
            adapter_name="lcm",
        )
    except Exception as exc:
        raise RuntimeError(f"LCM-LoRA load failed: {exc}") from exc

    if STYLE_LORA_PATH.exists():
        try:
            pipeline.load_lora_weights(
                str(STYLE_LORA_PATH.parent),
                weight_name=STYLE_LORA_PATH.name,
                adapter_name="style",
            )
        except Exception as exc:
            raise RuntimeError(f"style LoRA load failed: {exc}") from exc
        pipeline.set_adapters(["lcm", "style"], [1.0, STYLE_LORA_WEIGHT])
    else:
        pipeline.set_adapters(["lcm"], [1.0])

    pipeline.enable_attention_slicing()
    pipeline.enable_vae_tiling()
    return pipeline.to(device)


def free_pipeline(pipeline=None) -> None:
    """Release a pipeline loaded by `load_pipeline`.

    Drop your own reference first (`pipeline = None`) or pass it in; either
    way this collects the garbage and returns the freed blocks to the driver.
    """
    if pipeline is not None:
        del pipeline
    gc.collect()
    try:
        import torch

        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    except Exception:
        pass


def main(argv: list[str] | None = None) -> int:
    """Load and immediately release the pipeline: a smoke test for the cache."""
    import argparse

    parser = argparse.ArgumentParser(prog="bggen sd")
    parser.add_argument("--device", default="cuda")
    args = parser.parse_args(argv)
    pipeline = load_pipeline(device=args.device)
    print(f"loaded {MODEL_ID} on {args.device}")
    pipeline = None
    free_pipeline()
    print("released")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
