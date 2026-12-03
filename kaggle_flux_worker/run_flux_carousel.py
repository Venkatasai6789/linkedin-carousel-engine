"""Kaggle GPU FLUX.2-klein-base-4B 3-input skill-driven carousel generator (offline Kaggle Model)."""

import argparse
import gc
import inspect
import json
import os
from pathlib import Path, PureWindowsPath
import re
import time

from PIL import Image, ImageStat

os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")

TARGET_GEN_SIZE = (640, 800)
SAFE_FALLBACK_SIZE = (512, 640)
REF_IMAGE_SIZE = (384, 480)
LINKEDIN_SLIDE_SIZE = (1080, 1350)
HEX_LITERAL_RE = re.compile(r"#[0-9A-Fa-f]{6}\b")


def _find_local_model_dir() -> Path | None:
    input_root = Path("/kaggle/input")
    if not input_root.exists():
        return None
    for idx_file in sorted(input_root.rglob("model_index.json")):
        if "base" in str(idx_file).lower():
            return idx_file.parent
    for idx_file in sorted(input_root.rglob("model_index.json")):
        return idx_file.parent
    return None


def _find_work_dir() -> Path:
    input_root = Path("/kaggle/input")
    if input_root.exists():
        for job_file in input_root.rglob("flux_job.json"):
            return job_file.parent
    return Path(".")


def _load_skill_directives(work_dir: Path) -> dict[str, str]:
    """Load mounted agent skill markdown files & pixel specs for runtime prompt verification."""
    loaded: dict[str, str] = {}
    for candidate in (
        work_dir / "skills" / "flux-carousel-prompt-engineer-SKILL.md",
        work_dir / "skills" / "flux-prompting-guide.md",
        work_dir / "skills" / "flux-kaggle-carousel-pipeline-SKILL.md",
        work_dir / "layout_spec.json",
        work_dir / "palette_spec.json",
    ):
        if candidate.exists():
            loaded[candidate.name] = candidate.read_text(encoding="utf-8")
    return loaded


def _export_pdf(slide_paths: list[Path], pdf_path: Path) -> None:
    images = [Image.open(p).convert("RGB") for p in slide_paths]
    if not images:
        return
    images[0].save(pdf_path, save_all=True, append_images=images[1:], resolution=100.0)


def _strip_hex_literals(text: str) -> str:
    return re.sub(r"\s{2,}", " ", HEX_LITERAL_RE.sub("", text)).strip()


def _build_3input_prompt(
    slide: dict,
    layout_spec: dict,
    palette_spec: dict,
) -> str:
    """Assemble skill-enforced 3-input prompt grounding Image 1 layout + Image 2 palette + clear text."""
    typo = str(layout_spec.get("typography_style") or "bold crisp geometric sans typography")
    illus = str(layout_spec.get("illustration_style") or "studio 3D tech cutout")
    texture = str(layout_spec.get("surface_texture") or "clean editorial canvas")
    zones = layout_spec.get("spatial_zones") or {}
    headline_zone = str(zones.get("headline") or "upper-middle bold display typography")
    body_zone = str(zones.get("visual_body") or "lower-right crisp focal 3D visual")

    base_prompt = _strip_hex_literals(str(slide.get("dual_adapter_prompt") or slide.get("kontext_prompt") or ""))
    return (
        "Follow the exact spatial layout, text alignment, progressive font weight, margin proportions, "
        f"({typo}, {headline_zone}), UI elements, and illustration style ({illus}, {body_zone}) of image 1. "
        f"Strictly apply the {palette_spec.get('polarity', 'dark')} color harmony, background depth, card surfaces, "
        "and glowing highlight mood of image 2 across the entire canvas. "
        f"Surface finish matching {texture}. Zero literal hex codes, zero collage grids, crystal clear typography. "
        f"{base_prompt}"
    )


def _select_turing_safe_dtype(torch_mod):
    """Use native FP16 tensor cores on SM < 8.0 (Tesla T4 Turing); BF16 on Ampere+."""
    if not torch_mod.cuda.is_available():
        return torch_mod.float32
    props = torch_mod.cuda.get_device_properties(0)
    if props.major >= 8:
        return torch_mod.bfloat16
    return torch_mod.float16


def run_flux2_klein_multiref(
    job: dict,
    work_dir: Path,
    model_dir: Path,
    out_dir: Path,
    steps: int = 12,
    guidance_scale: float = 3.0,
    seed: int = 42,
) -> list[Path]:
    import diffusers
    import torch
    from diffusers import Flux2KleinPipeline
    from diffusers.utils import load_image

    skills = _load_skill_directives(work_dir)
    print(f"Loaded workspace skills & specs into runner: {sorted(skills.keys())}", flush=True)
    layout_spec = json.loads(skills["layout_spec.json"]) if "layout_spec.json" in skills else job.get("design_analysis", {})
    palette_spec = json.loads(skills["palette_spec.json"]) if "palette_spec.json" in skills else job.get("palette", {})

    run_dtype = _select_turing_safe_dtype(torch)
    print(
        f"Environment: torch={torch.__version__} diffusers={diffusers.__version__} "
        f"dtype={run_dtype} model_dir={model_dir}",
        flush=True,
    )
    if torch.cuda.is_available():
        for i in range(torch.cuda.device_count()):
            props = torch.cuda.get_device_properties(i)
            print(f"  GPU {i}: {props.name} sm={props.major}.{props.minor} ({props.total_memory / 1e9:.1f} GB)", flush=True)

    pipe = Flux2KleinPipeline.from_pretrained(str(model_dir), torch_dtype=run_dtype)
    if hasattr(pipe, "enable_attention_slicing"):
        pipe.enable_attention_slicing("auto")
    pipe.enable_model_cpu_offload()
    if hasattr(pipe, "vae") and hasattr(pipe.vae, "enable_tiling"):
        pipe.vae.enable_tiling()

    call_params = inspect.signature(pipe.__call__).parameters
    supports_neg = "negative_prompt" in call_params and guidance_scale > 1.0
    supports_cb = "callback_on_step_end" in call_params
    print(f"Pipeline features: negative_prompt={supports_neg} callback_on_step_end={supports_cb}", flush=True)

    layout_name = PureWindowsPath(job["layout_ref_path"]).name
    palette_name = PureWindowsPath(job["palette_ref_path"]).name
    layout_img = load_image(str(work_dir / layout_name)).convert("RGB").resize(REF_IMAGE_SIZE, Image.Resampling.LANCZOS)
    palette_img = load_image(str(work_dir / palette_name)).convert("RGB").resize(REF_IMAGE_SIZE, Image.Resampling.LANCZOS)
    ref_images = [layout_img, palette_img]

    gen_size = TARGET_GEN_SIZE
    active_steps = steps
    out_paths: list[Path] = []
    for slide in job["slides"]:
        idx = int(slide["index"])
        prompt = _build_3input_prompt(slide, layout_spec=layout_spec, palette_spec=palette_spec)
        neg = _strip_hex_literals(str(slide.get("negative_prompt") or "blurry text, misspelled words, hex codes, collage grid"))
        print(f"[Slide {idx}/{len(job['slides'])}] Generating '{slide['quoted_headline']}' at {gen_size} ({active_steps} steps, dtype={run_dtype})...", flush=True)

        t0 = time.monotonic()

        def _invoke(size: tuple[int, int], step_count: int):
            kwargs = {
                "prompt": prompt,
                "image": ref_images,
                "width": size[0],
                "height": size[1],
                "num_inference_steps": step_count,
                "guidance_scale": guidance_scale,
                "generator": torch.Generator("cpu").manual_seed(seed + idx),
            }
            if supports_neg:
                kwargs["negative_prompt"] = neg
            if supports_cb:
                def _step_cb(_pipe, step_idx, _ts, cb_kwargs):
                    elapsed = time.monotonic() - t0
                    print(f"  [Slide {idx}] step {step_idx + 1}/{step_count} ({elapsed:.1f}s)", flush=True)
                    return cb_kwargs
                kwargs["callback_on_step_end"] = _step_cb
            with torch.inference_mode():
                return pipe(**kwargs).images[0]

        try:
            result = _invoke(gen_size, active_steps)
        except torch.cuda.OutOfMemoryError:
            print(f"CUDA OOM at {gen_size}; switching to sequential offload + {SAFE_FALLBACK_SIZE}...", flush=True)
            gc.collect()
            torch.cuda.empty_cache()
            pipe.enable_sequential_cpu_offload()
            gen_size = SAFE_FALLBACK_SIZE
            result = _invoke(gen_size, active_steps)

        # Guard against rare FP16 numerical underflow/overflow producing blank image
        if max(ImageStat.Stat(result).stddev) < 1.0 and run_dtype == torch.float16:
            print(f"[Slide {idx}] Detected flat/NaN output under float16; retrying safely in bfloat16...", flush=True)
            run_dtype = torch.bfloat16
            pipe.to(torch.bfloat16)
            active_steps = min(active_steps, 8)
            result = _invoke(SAFE_FALLBACK_SIZE, active_steps)

        if result.size != LINKEDIN_SLIDE_SIZE:
            result = result.resize(LINKEDIN_SLIDE_SIZE, Image.Resampling.LANCZOS)

        out_path = out_dir / f"slide_{idx:02d}.png"
        result.save(out_path)
        out_paths.append(out_path)

        gc.collect()
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
        print(f"[Slide {idx}] Saved {out_path} in {time.monotonic() - t0:.1f}s", flush=True)

    return out_paths


def main() -> None:
    import diffusers

    print(f"Pre-installed diffusers version: {diffusers.__version__}", flush=True)
    default_work = _find_work_dir()
    default_out = Path("/kaggle/working") if Path("/kaggle/working").exists() else Path("flux_slides")

    parser = argparse.ArgumentParser(description="Run FLUX.2-klein 3-input skill-driven carousel on Kaggle GPU.")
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
    resolved_steps = args.steps if args.steps is not None else (12 if is_base_model else 4)
    resolved_cfg = args.guidance_scale if args.guidance_scale is not None else (3.0 if is_base_model else 1.0)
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
