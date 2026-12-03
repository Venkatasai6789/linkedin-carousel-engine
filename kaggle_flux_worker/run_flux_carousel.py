"""Kaggle T4 GPU FLUX carousel generator script (ungated FLUX.1-Kontext-dev FP8->NF4)."""

import argparse
import gc
import json
from pathlib import Path
import subprocess
import sys

from PIL import Image


TARGET_GEN_SIZE = (896, 1120)
LINKEDIN_SLIDE_SIZE = (1080, 1350)
DEFAULT_KONTEXT_REPO = "AlekseyCalvin/Flux_Kontext_Dev_fp8_scaled_diffusers"


def _ensure_dependencies() -> None:
    missing: list[str] = []
    try:
        from diffusers import FluxKontextPipeline  # noqa: F401
    except Exception:
        missing.append("diffusers>=0.35.0")
    for pkg in ("bitsandbytes", "accelerate", "transformers", "sentencepiece", "protobuf", "safetensors"):
        try:
            __import__(pkg)
        except Exception:
            missing.append(pkg)

    if missing:
        print(f"Installing missing PyPI packages: {missing}", flush=True)
        subprocess.check_call([sys.executable, "-m", "pip", "install", "-q", "-U", *missing])

    import torch
    import diffusers
    print(
        f"Env ready: torch={torch.__version__} diffusers={diffusers.__version__} "
        f"cuda={torch.cuda.is_available()} devices={torch.cuda.device_count()}",
        flush=True,
    )
    if torch.cuda.is_available():
        for i in range(torch.cuda.device_count()):
            props = torch.cuda.get_device_properties(i)
            print(f"  GPU {i}: {props.name} ({props.total_memory / 1e9:.1f} GB)", flush=True)


def _export_pdf(slide_paths: list[Path], pdf_path: Path) -> None:
    images = [Image.open(p).convert("RGB") for p in slide_paths]
    if not images:
        return
    images[0].save(pdf_path, save_all=True, append_images=images[1:], resolution=100.0)


def _load_kontext_pipeline(repo_id: str):
    import torch
    from diffusers import BitsAndBytesConfig as DiffusersBnBConfig
    from diffusers import FluxKontextPipeline, FluxTransformer2DModel
    from transformers import BitsAndBytesConfig as TransformersBnBConfig
    from transformers import T5EncoderModel

    try:
        print(f"Loading {repo_id} with 4-bit NF4 quantization for T4 VRAM...", flush=True)
        t5_bnb = TransformersBnBConfig(
            load_in_4bit=True,
            bnb_4bit_quant_type="nf4",
            bnb_4bit_compute_dtype=torch.float16,
        )
        text_encoder_2 = T5EncoderModel.from_pretrained(
            repo_id,
            subfolder="text_encoder_2",
            quantization_config=t5_bnb,
            torch_dtype=torch.float16,
        )
        dit_bnb = DiffusersBnBConfig(
            load_in_4bit=True,
            bnb_4bit_quant_type="nf4",
            bnb_4bit_compute_dtype=torch.float16,
        )
        transformer = FluxTransformer2DModel.from_pretrained(
            repo_id,
            subfolder="transformer",
            quantization_config=dit_bnb,
            torch_dtype=torch.float16,
        )
        pipe = FluxKontextPipeline.from_pretrained(
            repo_id,
            text_encoder_2=text_encoder_2,
            transformer=transformer,
            torch_dtype=torch.float16,
            low_cpu_mem_usage=True,
        )
        pipe.enable_model_cpu_offload()
        return pipe
    except Exception as exc:
        print(f"4-bit NF4 load fallback triggered ({exc}); using sequential CPU offload...", flush=True)
        gc.collect()
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
        pipe = FluxKontextPipeline.from_pretrained(
            repo_id,
            torch_dtype=torch.float16,
            low_cpu_mem_usage=True,
        )
        pipe.enable_sequential_cpu_offload()
        return pipe


def run_kontext_pipeline(
    job: dict,
    work_dir: Path,
    out_dir: Path,
    repo_id: str = DEFAULT_KONTEXT_REPO,
    steps: int = 20,
    seed: int = 42,
) -> list[Path]:
    import torch
    from diffusers.utils import load_image

    pipe = _load_kontext_pipeline(repo_id)
    layout_filename = Path(job["layout_ref_path"]).name
    layout_img = load_image(str(work_dir / layout_filename)).convert("RGB").resize(TARGET_GEN_SIZE)
    width, height = TARGET_GEN_SIZE
    max_area = width * height
    out_paths: list[Path] = []

    for slide in job["slides"]:
        idx = int(slide["index"])
        print(f"[Slide {idx}/{len(job['slides'])}] Generating '{slide['quoted_headline']}'...", flush=True)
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
        gc.collect()
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
        print(f"[Slide {idx}] Saved {out_path}", flush=True)

    return out_paths


def main() -> None:
    kaggle_input_dir = Path("/kaggle/input/flux-carousel-inputs")
    default_work = kaggle_input_dir if kaggle_input_dir.exists() else Path(".")
    default_out = Path("/kaggle/working/flux_slides") if Path("/kaggle/working").exists() else Path("flux_slides")

    parser = argparse.ArgumentParser(description="Run FLUX carousel generation on Kaggle GPU.")
    parser.add_argument("--work-dir", type=Path, default=default_work)
    parser.add_argument("--out-dir", type=Path, default=default_out)
    parser.add_argument("--repo-id", type=str, default=DEFAULT_KONTEXT_REPO)
    parser.add_argument("--steps", type=int, default=20)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    _ensure_dependencies()
    args.out_dir.mkdir(parents=True, exist_ok=True)
    job = json.loads((args.work_dir / "flux_job.json").read_text(encoding="utf-8"))

    slide_paths = run_kontext_pipeline(
        job,
        args.work_dir,
        args.out_dir,
        repo_id=args.repo_id,
        steps=args.steps,
        seed=args.seed,
    )
    _export_pdf(slide_paths, args.out_dir / "carousel.pdf")
    print(f"DONE: Generated {len(slide_paths)} FLUX slides + carousel.pdf in {args.out_dir}", flush=True)


if __name__ == "__main__":
    main()
