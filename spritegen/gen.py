import argparse, torch
from pathlib import Path
from PIL import Image
from diffusers import (StableDiffusionPipeline, StableDiffusionImg2ImgPipeline,
                       LCMScheduler)

p = argparse.ArgumentParser()
p.add_argument("prompt")
p.add_argument("--style", default="pixel art")
p.add_argument("--bg", default="flat magenta background")
p.add_argument("--neg", default="blurry, scenery, text, multiple objects, cropped, low quality")
p.add_argument("--init", help="init image (ArcForge render) -> img2img")
p.add_argument("--strength", type=float, default=0.55)
p.add_argument("--n", type=int, default=8)
p.add_argument("--steps", type=int, default=8)
p.add_argument("--guidance", type=float, default=1.5)
p.add_argument("--size", type=int, default=512)
p.add_argument("--lora", default="loras/pixelart.safetensors")
p.add_argument("--lora-weight", type=float, default=0.8)
p.add_argument("--out", default="out")
p.add_argument("--seed", type=int, default=0)
a = p.parse_args()

pipe = StableDiffusionPipeline.from_pretrained(
    "stable-diffusion-v1-5/stable-diffusion-v1-5",
    torch_dtype=torch.float16, variant="fp16", safety_checker=None)
pipe.scheduler = LCMScheduler.from_config(pipe.scheduler.config)
pipe.load_lora_weights("latent-consistency/lcm-lora-sdv1-5", adapter_name="lcm")

lp = Path(a.lora)
if lp.exists():
    pipe.load_lora_weights(str(lp.parent), weight_name=lp.name, adapter_name="style")
    pipe.set_adapters(["lcm", "style"], [1.0, a.lora_weight])
else:
    print(f"WARNING: {lp} not found, running without style LoRA")
    pipe.set_adapters(["lcm"], [1.0])

if a.init:
    pipe = StableDiffusionImg2ImgPipeline.from_pipe(pipe)
pipe.enable_model_cpu_offload()
pipe.enable_vae_slicing()
pipe.enable_attention_slicing()

Path(a.out).mkdir(parents=True, exist_ok=True)
prompt = f"{a.style}, {a.prompt}, {a.bg}"
neg = a.neg
print("PROMPT:", prompt)
print("NEG:   ", neg)

for i in range(a.n):
    g = torch.Generator("cpu").manual_seed(a.seed + i)
    kw = dict(prompt=prompt, negative_prompt=neg, num_inference_steps=a.steps,
              guidance_scale=a.guidance, generator=g)
    if a.init:
        init = Image.open(a.init).convert("RGB").resize((a.size, a.size), Image.NEAREST)
        img = pipe(image=init, strength=a.strength, **kw).images[0]
    else:
        img = pipe(height=a.size, width=a.size, **kw).images[0]
    img.save(f"{a.out}/raw_{i:03d}.png")
    print("saved", i)