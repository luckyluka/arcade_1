import argparse, glob, re, time, torch
from pathlib import Path
from PIL import Image
from diffusers import StableDiffusionImg2ImgPipeline, LCMScheduler

p = argparse.ArgumentParser()
p.add_argument("--sil-dir", default="silhouettes")
p.add_argument("--out", default="out/ships")
p.add_argument("--prompt", default="spaceship seen directly from above, top-down view, vertical shooter sprite, nose pointing up, symmetrical, blue and red metallic hull, engine glow at the rear")
p.add_argument("--style", default="digital painting, concept art, detailed shading")
p.add_argument("--bg", default="isolated on a solid magenta background")
p.add_argument("--neg", default="side view, front view, perspective, 3d, background glow, nebula, space, planet, stars, text, blurry")
p.add_argument("--strength", type=float, default=0.75)
p.add_argument("--steps", type=int, default=6)
p.add_argument("--guidance", type=float, default=1.5)
p.add_argument("--size", type=int, default=512)
p.add_argument("--start", type=int, default=0)
p.add_argument("--limit", type=int, default=0, help="0 = all")
p.add_argument("--no-offload", action="store_true", help="keep the model on the GPU (faster, needs ~3 GB free VRAM)")
a = p.parse_args()

pipe = StableDiffusionImg2ImgPipeline.from_pretrained(
    "stable-diffusion-v1-5/stable-diffusion-v1-5",
    torch_dtype=torch.float16, variant="fp16", safety_checker=None)
pipe.scheduler = LCMScheduler.from_config(pipe.scheduler.config)
pipe.load_lora_weights("latent-consistency/lcm-lora-sdv1-5", adapter_name="lcm")
pipe.set_adapters(["lcm"], [1.0])
if a.no_offload:
    pipe.to("cuda")
else:
    pipe.enable_model_cpu_offload()
pipe.enable_vae_slicing()
pipe.enable_attention_slicing()

out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
sils = sorted(glob.glob(f"{a.sil_dir}/sil_*.png"),
              key=lambda f: int(re.search(r"sil_(\d+)", f).group(1)))
sils = [f for f in sils if int(re.search(r"sil_(\d+)", f).group(1)) >= a.start]
if a.limit:
    sils = sils[:a.limit]

prompt = f"{a.style}, {a.prompt}, {a.bg}"
print("PROMPT:", prompt)
print("NEG:   ", a.neg)
print(f"{len(sils)} silhouettes -> {out}/")

t0 = time.time(); done = 0
for f in sils:
    idx = int(re.search(r"sil_(\d+)", f).group(1))
    dst = out / f"raw_{idx:03d}.png"
    if dst.exists():
        continue
    init = Image.open(f).convert("RGB").resize((a.size, a.size), Image.NEAREST)
    g = torch.Generator("cpu").manual_seed(idx)
    img = pipe(prompt=prompt, negative_prompt=a.neg, image=init, strength=a.strength,
               num_inference_steps=a.steps, guidance_scale=a.guidance, generator=g).images[0]
    img.save(dst)
    done += 1
    el = time.time() - t0
    print(f"[{done}/{len(sils)}] sil_{idx} saved  ({el/done:.0f}s/img avg)", flush=True)
print("finished")