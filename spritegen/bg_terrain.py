import argparse, torch
from pathlib import Path
from diffusers import StableDiffusionPipeline, LCMScheduler

THEMES = {
    "ocean":     "aerial top-down view of deep blue ocean, gentle waves, subtle foam, small islands",
    "forest":    "aerial top-down view of dense green forest canopy, a winding river, small clearings",
    "farmland":  "aerial top-down view of patchwork farmland fields, roads, small villages",
    "desert":    "aerial top-down view of desert dunes, rocky ridges, dry riverbed",
    "mountains": "aerial top-down view of rugged mountain ridges, snow patches, valleys",
    "city":      "aerial top-down view of a dense city, rooftops, streets, rivers, parks",
    "snow":      "aerial top-down view of snowy tundra, frozen lakes, scattered pine trees",
}

p = argparse.ArgumentParser()
p.add_argument("--theme", default="forest", choices=list(THEMES))
p.add_argument("--prompt", default=None, help="override the theme text")
p.add_argument("--style", default="digital painting, concept art, soft shading, game background")
p.add_argument("--neg", default="horizon, perspective, sky, clouds, text, border, frame, people, vehicles, blurry")
p.add_argument("--n", type=int, default=4)
p.add_argument("--steps", type=int, default=6)
p.add_argument("--guidance", type=float, default=1.5)
p.add_argument("--size", type=int, default=512)
p.add_argument("--seed", type=int, default=0)
p.add_argument("--out", default="out/terrain")
a = p.parse_args()

pipe = StableDiffusionPipeline.from_pretrained(
    "stable-diffusion-v1-5/stable-diffusion-v1-5",
    torch_dtype=torch.float16, variant="fp16", safety_checker=None)
pipe.scheduler = LCMScheduler.from_config(pipe.scheduler.config)
pipe.load_lora_weights("latent-consistency/lcm-lora-sdv1-5", adapter_name="lcm")
pipe.set_adapters(["lcm"], [1.0])

# seamless tiling: make every conv in the UNet and VAE wrap around
for m in (pipe.unet, pipe.vae):
    for layer in m.modules():
        if isinstance(layer, torch.nn.Conv2d):
            layer.padding_mode = "circular"

pipe.enable_model_cpu_offload()
pipe.enable_vae_slicing()
pipe.enable_attention_slicing()

out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
prompt = f"{a.style}, {a.prompt or THEMES[a.theme]}"
print("PROMPT:", prompt)
for i in range(a.n):
    g = torch.Generator("cpu").manual_seed(a.seed + i)
    img = pipe(prompt=prompt, negative_prompt=a.neg, num_inference_steps=a.steps,
               guidance_scale=a.guidance, height=a.size, width=a.size, generator=g).images[0]
    img.save(out / f"{a.theme}_{i:02d}.png")
    # 2x2 tiling check
    from PIL import Image
    chk = Image.new("RGB", (a.size * 2, a.size * 2))
    for x in (0, a.size):
        for y in (0, a.size): chk.paste(img, (x, y))
    chk.save(out / f"{a.theme}_{i:02d}_check.png")
    print("saved", i, flush=True)