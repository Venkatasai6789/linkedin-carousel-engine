"""Kaggle T4 GPU FLUX.2-klein-4B multi-reference carousel generator (offline Kaggle Model)."""

import argparse
import gc
import json
import os
from pathlib import Path, PureWindowsPath

from PIL import Image

os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")

TARGET_GEN_SIZE = (640, 800)
REF_IMAGE_SIZE = (448, 560)
LINKEDIN_SLIDE_SIZE = (1080, 1350)


def _find_local_model_dir() -> Path | None:
    input_root = Path("/kaggle/input")
    if not input_root.exists():
        return None
    for idx_file in input_root.rglob("model_index.json"):
        return idx_file.parent
    return None


def _find_work_dir() -> Path:
    input_root = Path("/kaggle/input")
    if input_root.exists():
        for job_file in input_root.rglob("flux_job.json"):
            return job_file.parent
    return Path(".")


def _export_pdf(slide_paths: list[Path], pdf_path: Path) -> None:
    images = [Image.open(p).convert("RGB") for p in slide_paths]
    if not images:
        return
    images[0].save(pdf_path, save_all=True, append_images=images[1:], resolution=100.0)


def run_flux2_klein_multiref(
    job: dict,
    work_dir: Path,
    model_dir: Path,
    out_dir: Path,
    steps: int = 4,
    guidance_scale: float = 1.0,
    seed: int = 42,
) -> list[Path]:
    import diffusers
    import torch
    from diffusers import Flux2KleinPipeline
    from diffusers.utils import load_image

    print(
        f"Loaded environment: torch={torch.__version__} diffusers={diffusers.__version__} "
        f"model_dir={model_dir}",
        flush=True,
    )
    if torch.cuda.is_available():
        for i in range(torch.cuda.device_count()):
            props = torch.cuda.get_device_properties(i)
            print(f"  GPU {i}: {props.name} ({props.total_memory / 1e9:.1f} GB)", flush=True)

    pipe = Flux2KleinPipeline.from_pretrained(str(model_dir), torch_dtype=torch.bfloat16)
    pipe.enable_sequential_cpu_offload()
    if hasattr(pipe, "vae") and hasattr(pipe.vae, "enable_tiling"):
        pipe.vae.enable_tiling()

    layout_name = PureWindowsPath(job["layout_ref_path"]).name
    palette_name = PureWindowsPath(job["palette_ref_path"]).name
    layout_img = load_image(str(work_dir / layout_name)).convert("RGB").resize(REF_IMAGE_SIZE, Image.Resampling.LANCZOS)
    palette_img = load_image(str(work_dir / palette_name)).convert("RGB").resize(REF_IMAGE_SIZE, Image.Resampling.LANCZOS)
    ref_images = [layout_img, palette_img]

    out_paths: list[Path] = []
    for slide in job["slides"]:
        idx = int(slide["index"])
        prompt = (
            "Follow the exact layout structure, typography scale, badge placement, card hierarchy, and UI style of image 1, "
            "and strictly apply the color palette, surface contrast, and lighting mood of image 2. "
            f"{slide['dual_adapter_prompt']}"
        )
        print(f"[Slide {idx}/{len(job['slides'])}] Generating '{slide['quoted_headline']}'...", flush=True)
        gen = torch.Generator("cpu").manual_seed(seed + idx)
        result = pipe(
            prompt=prompt,
            image=ref_images,
            width=TARGET_GEN_SIZE[0],
            height=TARGET_GEN_SIZE[1],
            num_inference_steps=steps,
            guidance_scale=guidance_scale,
            generator=gen,
        ).images[0]
        upscaled = result.resize(LINKEDIN_SLIDE_SIZE, Image.Resampling.LANCZOS)
        out_path = out_dir / f"slide_{idx:02d}.png"
        upscaled.save(out_path)
        out_paths.append(out_path)
        gc.collect()
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
        print(f"[Slide {idx}] Saved {out_path}", flush=True)

    return out_paths


def main() -> None:
    import diffusers
    print(f"Pre-installed diffusers version: {diffusers.__version__}", flush=True)
    print(f"Has Flux2KleinPipeline: {hasattr(diffusers, 'Flux2KleinPipeline')}", flush=True)
    print(f"Has FluxKontextPipeline: {hasattr(diffusers, 'FluxKontextPipeline')}", flush=True)

    default_work = _find_work_dir()
    default_out = Path("/kaggle/working") if Path("/kaggle/working").exists() else Path("flux_slides")

    parser = argparse.ArgumentParser(description="Run FLUX.2-klein multi-ref carousel on Kaggle GPU.")
    parser.add_argument("--work-dir", type=Path, default=default_work)
    parser.add_argument("--out-dir", type=Path, default=default_out)
    parser.add_argument("--model-dir", type=Path, default=None)
    parser.add_argument("--steps", type=int, default=None)
    parser.add_argument("--guidance-scale", type=float, default=None)
    parser.add_argument("--seed", type=int, default=42)
    args, _ = parser.parse_known_args()

    if Path("/kaggle/input").exists():
        print("Kaggle inputs mounted:", [str(p) for p in Path("/kaggle/input").iterdir()], flush=True)

    model_dir = args.model_dir or _find_local_model_dir()
    if model_dir is None:
        raise FileNotFoundError("No local model_index.json found under /kaggle/input")

    is_base_model = "base" in str(model_dir).lower()
    resolved_steps = args.steps if args.steps is not None else (20 if is_base_model else 4)
    resolved_cfg = args.guidance_scale if args.guidance_scale is not None else (3.5 if is_base_model else 1.0)
    print(f"Inference settings: steps={resolved_steps} guidance_scale={resolved_cfg} base={is_base_model}", flush=True)

    args.out_dir.mkdir(parents=True, exist_ok=True)
    job = json.loads((args.work_dir / "flux_job.json").read_text(encoding="utf-8"))
    slide_paths = run_flux2_klein_multiref(
        job,
        args.work_dir,
        model_dir,
        args.out_dir,
        steps=resolved_steps,
        guidance_scale=resolved_cfg,
        seed=args.seed,
    )
    _export_pdf(slide_paths, args.out_dir / "carousel.pdf")
    print(f"DONE: Generated {len(slide_paths)} FLUX.2 slides + carousel.pdf in {args.out_dir}", flush=True)


if __name__ == "__main__":
    main()
