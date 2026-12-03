---
name: flux-kaggle-carousel-pipeline
description: Executes 3-input carousel generation on Kaggle T4 GPUs (FLUX.2-klein-4b or unsloth-flux-2-klein-base-4b) or via the /ai-image-generation belt CLI, exports 1080x1350 slides and carousel.pdf, and builds a side-by-side comparison sheet against Pinterest inspirations. Use when running FLUX.2 or cloud multi-reference generation and comparing results.
---

# FLUX.2 Kaggle & Cloud Carousel Pipeline

## Workflow Checklist

```
Task Progress:
- [ ] Step 1: Verify full-res `output/refs/layout_ref_4x5.png`, `palette_ref.png`, and hex-free `flux_job.json` exist
- [ ] Step 2: Generate slides via Kaggle T4 GPU (`unsloth-flux-2-klein-base-4b` or `4b`) OR `/ai-image-generation` `generate-belt`
- [ ] Step 3: Collect generated `slide_01.png`..`slide_0N.png` (`1080x1350`) and `carousel.pdf`
- [ ] Step 4: Run `compare-outputs` to generate `comparison_sheet.png` and `comparison_report.json`
- [ ] Step 5: Inspect `comparison_sheet.png` visually for layout faithfulness, clean spelling, and color fidelity
```

## Option A: Kaggle GPU (`Flux2KleinPipeline`, Offline Kaggle Models)

PyPI DNS may fail inside Kaggle workers; attach models directly from Kaggle Models so zero downloads occur at runtime:
1. **Model selection (`kaggle_flux_worker/kernel-metadata.json` vs `kernel-metadata.base.json`):**
   - `dangkhoa2016/unsloth-flux-2-klein-base-4b/PyTorch/default/1` (non-distilled, `steps=20`, `guidance_scale=3.5`) — sharper spelling and tighter layout adherence.
   - `dangkhoa2016/unsloth-flux-2-klein-4b/PyTorch/default/1` (distilled, `steps=4`, `guidance_scale=1.0`) — fast 4-step iteration drafts.
2. **VRAM rules for 15.6 GB Tesla T4 (never OOM):**
   - Load `Flux2KleinPipeline.from_pretrained(..., torch_dtype=torch.bfloat16)`.
   - Call `pipe.enable_sequential_cpu_offload()` and `pipe.vae.enable_tiling()`.
   - Resize `layout_img` + `palette_img` to `(448, 560)` (`REF_IMAGE_SIZE`), generate at `(640, 800)` (`TARGET_GEN_SIZE`), then Lanczos upscale to `(1080, 1350)`.
3. **Pass 3 explicit inputs:**
   - `image=[layout_img, palette_img]`
   - `prompt="Follow the exact layout structure... of image 1, and strictly apply the color palette... of image 2. " + slide["dual_adapter_prompt"]`

## Option B: `/ai-image-generation` (`belt` CLI) 3-Input Cloud Pipeline

For studio-grade typography and crisp layout adherence without GPU quota limits, run any multi-image model via `belt` (`openai/gpt-image-2-6-sunburst`, `google/gemini-nano-banana-2-1`, `falai/flux-2-klein-lora`, `falai/reve`):

```bash
# Requires `npx skills add inference-sh/skills@infsh-cli` + `belt login`
uv run carousel-engine generate-belt \
  --flux-job output/refs/flux_job.json \
  --app-id openai/gpt-image-2-6-sunburst \
  --out-dir output/belt_run
```
Use `--manifest-only` to write `belt_manifest.json` even when `belt` CLI is not installed yet.

## Visual Comparison Verification

Compare Image 1 (`layout_ref_4x5.png`) and Image 2 (`palette_ref.png`) against generated slides:

```bash
uv run carousel-engine compare-outputs \
  --flux-job output/refs/flux_job.json \
  --slides-dir output/flux_run \
  --out-dir output/flux_run
```

Confirm `comparison_sheet.png` shows crisp spelled headlines, zero `#RRGGBB` literal text artifacts on cards, faithful layout zones from Image 1, and `palette_match_ratio >= 0.75` from Image 2.
