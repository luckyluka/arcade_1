#!/usr/bin/env python3
"""flyover_pack.py - standalone SD 1.5 + LCM generator for FLYOVER asset packs.

Generates raw 512x512 sprites/tiles via local Stable Diffusion 1.5 + LCM LoRA
and post-processes them into clean, evenly-sized, 1-px-outlined RGBA PNGs
ready for `games/flyover/prep_art.py` and `arc1_assetc.py`.

Usage:
  spritegen/.venv/bin/python3 spritegen/flyover_pack.py --dry-run
  spritegen/.venv/bin/python3 spritegen/flyover_pack.py --only ground
  spritegen/.venv/bin/python3 spritegen/flyover_pack.py --no-offload
"""

import argparse
from pathlib import Path
from PIL import Image, ImageDraw, ImageFilter
import numpy as np

HERE = Path(__file__).resolve().parent
OUT_DEFAULT = HERE / "out" / "flyover_pack"

# (category, name, seed, target_h, outline, shape_hint, prompt)
PACK = [
    # Ground targets (top-down, crisp silhouettes)
    ("ground", "turret", 101, 24, True, "turret",
     "top-down view, sci-fi armored anti-aircraft gun turret, dark steel base, twin barrels pointing down, crisp pixel-friendly shading, isolated on a solid magenta background"),
    ("ground", "barn", 102, 28, True, "rect",
     "top-down view, rural red-roofed wooden barn depot, clean rectangular roof, crisp shading, isolated on a solid magenta background"),
    ("ground", "radar", 103, 26, True, "circle",
     "top-down view, military radar dish installation on concrete pad, rotating dish, crisp shading, isolated on a solid magenta background"),
    ("ground", "depot", 104, 30, True, "rect",
     "top-down view, industrial fuel storage tanks and metal roof depot, hazard stripes, crisp shading, isolated on a solid magenta background"),

    # Extra bosses (96 px tall)
    ("boss", "boss_2", 201, 96, True, "boss",
     "top-down view, massive heavy sci-fi dreadnought gunship facing down, twin heavy wing pods, dark crimson and gunmetal armor, crisp shading, isolated on a solid magenta background"),
    ("boss", "boss_3", 202, 96, True, "boss",
     "top-down view, giant futuristic stealth carrier boss ship facing down, angular swept wings, emerald and obsidian hull, crisp shading, isolated on a solid magenta background"),

    # Player ship variants (40 px tall, nose up)
    ("ships", "ship_needle", 301, 40, True, "needle",
     "top-down view, sleek ultra-fast needle-nose interceptor fighter jet, nose pointing up, symmetrical, silver and cyan metallic hull, isolated on a solid magenta background"),
    ("ships", "ship_bulwark", 302, 40, True, "heavy",
     "top-down view, heavy armored twin-fuselage assault gunship, nose pointing up, symmetrical, olive and amber metallic hull, isolated on a solid magenta background"),

    # Ground structure parts (top-down, crisp silhouettes for GST roles)
    ("ground", "runway", 501, 8, True, "rect",
     "top-down view, concrete airfield runway strip, long horizontal, dashed white centre line, yellow edge markings, crisp pixel-friendly shading, isolated on a solid magenta background"),
    ("ground", "parked", 502, 14, True, "turret",
     "top-down view, parked sci-fi fighter on tarmac, small delta-wing ship, dark grey hull, cockpit glass, isolated on a solid magenta background"),
    ("ground", "flank", 503, 22, True, "turret",
     "top-down view, military flank turret emplacement, dark steel base, twin barrels pointing up, crisp shading, isolated on a solid magenta background"),
    ("ground", "core", 504, 30, True, "circle",
     "top-down view, glowing bridge core reactor, circular energy core, crimson and obsidian, pulsing light, crisp shading, isolated on a solid magenta background"),
    ("ground", "radar", 505, 24, True, "circle",
     "top-down view, military radar dish installation on concrete pad, rotating dish, crisp shading, isolated on a solid magenta background"),
    ("ground", "bunker", 506, 20, True, "rect",
     "top-down view, hardened concrete bunker, sloped roof, hazard stripes, dark steel, crisp shading, isolated on a solid magenta background"),
    ("ground", "convoy", 507, 16, True, "rect",
     "top-down view, armored military convoy car, boxy hull, dark olive and gunmetal, small turret on roof, crisp shading, isolated on a solid magenta background"),

    # Sky cloud puffs (haze-coloured, translucent shapes drawn as sprite4)
    ("ground", "cloud_puff", 508, 32, True, "circle",
     "top-down view, fluffy cloud puff, soft white-grey cotton silhouette, isolated on a solid magenta background"),
    ("ground", "cloud_bank", 509, 48, True, "circle",
     "top-down view, elongated cloud bank, soft layered haze shape, isolated on a solid magenta background"),

    # Terrain tiles (32x32 tileable, no magenta key / no outline)
    ("terrain", "tile_farm", 401, 32, False, "tile",
     "top-down seamless aerial terrain texture, patchwork green and golden farmland fields with dirt roads, flat orthographic view, crisp pixel-friendly detail"),
    ("terrain", "tile_forest", 402, 32, False, "tile",
     "top-down seamless aerial terrain texture, dense dark green pine forest canopy with small clearings, flat orthographic view, crisp pixel-friendly detail"),
]

NEG_SPRITE = (
    "side view, front view, perspective, 3d, background glow, nebula, "
    "space, planet, stars, text, watermark, blurry, soft shadow"
)
NEG_TILE = "text, watermark, perspective, horizon, sky, people, blurry"


def make_init_image(shape_hint: str, size: int = 512) -> Image.Image:
    """Deterministic silhouette seed on solid magenta (#FF00FF)."""
    im = Image.new("RGB", (size, size), (255, 0, 255))
    if shape_hint == "tile":
        return Image.new("RGB", (size, size), (64, 96, 56))
    d = ImageDraw.Draw(im)
    c = (128, 136, 148)
    m = size // 2
    if shape_hint == "turret":
        d.ellipse([m - 120, m - 120, m + 120, m + 120], fill=(90, 96, 108))
        d.rectangle([m - 26, m, m + 26, m + 170], fill=(60, 64, 72))
    elif shape_hint == "rect":
        d.rectangle([m - 140, m - 110, m + 140, m + 110], fill=(160, 90, 72))
    elif shape_hint == "circle":
        d.ellipse([m - 130, m - 130, m + 130, m + 130], fill=c)
    elif shape_hint == "boss":
        d.polygon([(m, m + 190), (m - 180, m - 40), (m - 120, m - 180),
                   (m + 120, m - 180), (m + 180, m - 40)], fill=(120, 64, 72))
    elif shape_hint == "needle":
        d.polygon([(m, m - 190), (m - 70, m + 150), (m, m + 110),
                   (m + 70, m + 150)], fill=(140, 180, 210))
    else:  # heavy
        d.polygon([(m, m - 170), (m - 150, m + 130), (m - 60, m + 160),
                   (m + 60, m + 160), (m + 150, m + 130)], fill=(120, 136, 104))
    return im


def key_and_finish(raw: Image.Image, target_h: int, outline: bool) -> Image.Image:
    """Key magenta, crop, 2-step downscale, even width, optional 1-px outline."""
    if not outline and target_h == 32:
        # Terrain tile: direct Lanczos -> 32x32 RGB
        return raw.convert("RGB").resize((target_h, target_h), Image.LANCZOS)

    arr = np.array(raw.convert("RGB")).astype(int)
    dist = np.abs(arr - np.array([255, 0, 255])).sum(axis=2)
    alpha = np.clip((dist - 110) * 255 / 110, 0, 255).astype("uint8")
    solid = Image.fromarray(((alpha > 48) * 255).astype("uint8"))
    solid = solid.filter(ImageFilter.MinFilter(3)).filter(ImageFilter.MaxFilter(3))
    alpha = np.where(np.array(solid) > 0, alpha, 0).astype("uint8")

    rgba = raw.convert("RGBA")
    rgba.putalpha(Image.fromarray(alpha))
    bbox = rgba.getbbox()
    if bbox:
        rgba = rgba.crop(bbox)

    # 2-step downscale: Lanczos to 2x, then nearest to crisp target height
    w2 = max(2, int(round(rgba.width * (target_h * 2) / rgba.height)))
    mid = rgba.resize((w2, target_h * 2), Image.LANCZOS)
    tw = max(2, (mid.width // 2) & ~1)  # even width required by 4-bit SPRITE4
    out = mid.resize((tw, target_h), Image.NEAREST)

    # Binarize alpha + add 1-px dark outline (#101420) so sprites pop
    px = np.array(out)
    mask = px[:, :, 3] >= 128
    px[~mask] = [0, 0, 0, 0]
    px[mask, 3] = 255
    if outline:
        padded = np.pad(mask, 1, mode="constant", constant_values=False)
        nbr = (
            padded[:-2, 1:-1] | padded[2:, 1:-1] |
            padded[1:-1, :-2] | padded[1:-1, 2:]
        )
        edge = nbr & (~mask)
        px[edge] = [16, 20, 32, 255]
    return Image.fromarray(px, mode="RGBA")


def main() -> int:
    p = argparse.ArgumentParser(description="Generate FLYOVER SD 1.5 + LCM art pack.")
    p.add_argument("--out", default=str(OUT_DEFAULT), help="Output directory")
    p.add_argument("--only", choices=["ground", "boss", "ships", "terrain"],
                   help="Generate only one category")
    p.add_argument("--steps", type=int, default=6)
    p.add_argument("--strength", type=float, default=0.75)
    p.add_argument("--guidance", type=float, default=1.5)
    p.add_argument("--no-offload", action="store_true")
    p.add_argument("--dry-run", action="store_true",
                   help="Print planned generations without loading SD model")
    args = p.parse_args()

    items = [it for it in PACK if not args.only or it[0] == args.only]
    out_root = Path(args.out)

    if args.dry_run:
        for cat, name, seed, th, outline, hint, _ in items:
            print(f"[dry-run] {cat}/{name}.png  seed={seed} h={th} outline={outline} init={hint}")
        print(f"Total: {len(items)} assets -> {out_root}")
        return 0

    import torch
    from diffusers import StableDiffusionImg2ImgPipeline, LCMScheduler

    pipe = StableDiffusionImg2ImgPipeline.from_pretrained(
        "stable-diffusion-v1-5/stable-diffusion-v1-5",
        torch_dtype=torch.float16, variant="fp16", safety_checker=None,
    )
    pipe.scheduler = LCMScheduler.from_config(pipe.scheduler.config)
    pipe.load_lora_weights("latent-consistency/lcm-lora-sdv1-5", adapter_name="lcm")
    pipe.set_adapters(["lcm"], [1.0])
    if args.no_offload:
        pipe.to("cuda")
    else:
        pipe.enable_model_cpu_offload()
    pipe.enable_vae_slicing()
    pipe.enable_attention_slicing()

    for idx, (cat, name, seed, th, outline, hint, prompt) in enumerate(items, 1):
        cat_dir = out_root / cat
        raw_dir = cat_dir / "raw"
        cat_dir.mkdir(parents=True, exist_ok=True)
        raw_dir.mkdir(parents=True, exist_ok=True)

        dst = cat_dir / f"{name}.png"
        raw_dst = raw_dir / f"{name}_raw.png"
        if dst.exists():
            print(f"[{idx}/{len(items)}] {dst} exists, skipping")
            continue

        init = make_init_image(hint, 512)
        g = torch.Generator("cpu").manual_seed(seed)
        neg = NEG_TILE if cat == "terrain" else NEG_SPRITE
        raw = pipe(
            prompt=prompt, negative_prompt=neg, image=init,
            strength=args.strength, num_inference_steps=args.steps,
            guidance_scale=args.guidance, generator=g,
        ).images[0]
        raw.save(raw_dst)
        final = key_and_finish(raw, th, outline)
        final.save(dst)
        print(f"[{idx}/{len(items)}] saved {dst} ({final.width}x{final.height})")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
