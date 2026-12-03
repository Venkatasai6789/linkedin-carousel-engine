"""Kaggle T4 GPU FLUX carousel generator script (Kontext + Dual ControlNet/Redux)."""

import argparse
import json
from pathlib import Path
from PIL import Image


TARGET_GEN_SIZE = (896, 1120)
LINKEDIN_SLIDE_SIZE = (1080, 1350)


def _export_pdf(slide_paths: list[Path], pdf_path: Path) -> None:
    images = [Image.open(p).convert("RGB") for p in slide_paths]
    if not images:
        return
    images[0].save(pdf_path, save_all=True, append_images=images[1:], resolution=100.0)


def run_kontext_pipeline(job: dict, work_dir: Path, out_dir: Path, steps: int = 24, seed: int = 42) -> list[Path]:
    import torch
    from diffusers import BitsAndBytesConfig, FluxKontextPipeline
    from diffusers.utils import load_image

    quant_cfg = BitsAndBytesConfig(
        load_in_4bit=True,
        bnb_4bit_quant_type="nf4",
        bnb_4bit_compute_dtype=torch.float16,
    )
    pipe = FluxKontextPipeline.from_pretrained(
        "black-forest-labs/FLUX.1-Kontext-dev",
        quantization_config=quant_cfg,
        torch_dtype=torch.float16,
    )
    pipe.enable_model_cpu_offload()

    layout_img = load_image(str(work_dir / Path(job["layout_ref_path"]).name)).convert("RGB").resize(TARGET_GEN_SIZE)
    width, height = TARGET_GEN_SIZE
    max_area = width * height
    out_paths: list[Path] = []

    for slide in job["slides"]:
        idx = int(slide["index"])
        gen = torch.Generator("cpu").manual_seed(seed + idx)
        result = pipe(
            image=layout_img,
            prompt=slide["kontext_prompt"],
            width=width,
            height=height,
            max_area=max_area,
            guidance_scale=3.0,
            num_inference_steps=steps,
            generator=gen,
        ).images[0]
        upscaled = result.resize(LINKEDIN_SLIDE_SIZE, Image.Resampling.LANCZOS)
        out_path = out_dir / f"slide_{idx:02d}.png"
        upscaled.save(out_path)
        out_paths.append(out_path)
    return out_paths


def run_dual_controlnet_redux_pipeline(job: dict, work_dir: Path, out_dir: Path, steps: int = 24, seed: int = 42) -> list[Path]:
    import torch
    from diffusers import BitsAndBytesConfig, FluxControlNetModel, FluxControlNetPipeline, FluxPriorReduxPipeline
    from diffusers.utils import load_image

    controlnet = FluxControlNetModel.from_pretrained(
        "InstantX/FLUX.1-dev-Controlnet-Canny",
        torch_dtype=torch.float16,
    )
    quant_cfg = BitsAndBytesConfig(
        load_in_4bit=True,
        bnb_4bit_quant_type="nf4",
        bnb_4bit_compute_dtype=torch.float16,
    )
    pipe = FluxControlNetPipeline.from_pretrained(
        "black-forest-labs/FLUX.1-dev",
        controlnet=controlnet,
        quantization_config=quant_cfg,
        torch_dtype=torch.float16,
    )
    pipe.enable_model_cpu_offload()

    prior_pipe = FluxPriorReduxPipeline.from_pretrained(
        "black-forest-labs/FLUX.1-Redux-dev",
        torch_dtype=torch.float16,
    )
    prior_pipe.enable_model_cpu_offload()

    palette_img = load_image(str(work_dir / Path(job["palette_ref_path"]).name)).convert("RGB")
    canny_img = load_image(str(work_dir / Path(job["layout_canny_path"]).name)).convert("RGB").resize(TARGET_GEN_SIZE)
    out_paths: list[Path] = []
    for slide in job["slides"]:
        idx = int(slide["index"])
        text_embeds, pooled_embeds, _ = pipe.encode_prompt(
            prompt=slide["dual_adapter_prompt"],
            prompt_2=slide["dual_adapter_prompt"],
        )
        prior_out = prior_pipe(
            image=palette_img,
            prompt_embeds=text_embeds,
            pooled_prompt_embeds=pooled_embeds,
            prompt_embeds_scale=0.65,
            pooled_prompt_embeds_scale=0.65,
        )
        gen = torch.Generator("cpu").manual_seed(seed + idx)
        result = pipe(
            prompt_embeds=prior_out.prompt_embeds,
            pooled_prompt_embeds=prior_out.pooled_prompt_embeds,
            control_image=canny_img,
            controlnet_conditioning_scale=0.62,
            width=TARGET_GEN_SIZE[0],
            height=TARGET_GEN_SIZE[1],
            guidance_scale=3.5,
            num_inference_steps=steps,
            generator=gen,
        ).images[0]
        upscaled = result.resize(LINKEDIN_SLIDE_SIZE, Image.Resampling.LANCZOS)
        out_path = out_dir / f"slide_{idx:02d}.png"
        upscaled.save(out_path)
        out_paths.append(out_path)
    return out_paths


def main() -> None:
    parser = argparse.ArgumentParser(description="Run FLUX carousel generation on Kaggle GPU.")
    parser.add_argument("--work-dir", type=Path, default=Path("."))
    parser.add_argument("--out-dir", type=Path, default=Path("flux_slides"))
    parser.add_argument("--mode", choices=["kontext", "dual_controlnet_redux"], default="kontext")
    parser.add_argument("--steps", type=int, default=24)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    args.out_dir.mkdir(parents=True, exist_ok=True)
    job = json.loads((args.work_dir / "flux_job.json").read_text(encoding="utf-8"))

    if args.mode == "kontext":
        slide_paths = run_kontext_pipeline(job, args.work_dir, args.out_dir, steps=args.steps, seed=args.seed)
    else:
        slide_paths = run_dual_controlnet_redux_pipeline(job, args.work_dir, args.out_dir, steps=args.steps, seed=args.seed)

    _export_pdf(slide_paths, args.out_dir / "carousel.pdf")
    print(f"Generated {len(slide_paths)} FLUX slides + carousel.pdf in {args.out_dir}")


if __name__ == "__main__":
    main()
