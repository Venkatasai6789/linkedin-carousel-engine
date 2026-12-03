---
name: flux-kaggle-carousel-pipeline
description: Executes FLUX.1-Kontext-dev or FLUX.1-dev+ControlNet+Redux on Kaggle T4 GPUs using engineered flux_job.json prompts, exports 1080x1350 slides and carousel.pdf, and builds a side-by-side visual comparison against Pinterest inspirations. Use when running FLUX image generation on Kaggle (via Kaggle MCP or Kaggle CLI) and verifying visual fidelity.
---

# FLUX Kaggle Carousel Pipeline

## Workflow Checklist

```
Task Progress:
- [ ] Step 1: Verify `output/refs/flux_job.json`, `layout_ref_4x5.png`, `layout_canny.png`, and `palette_ref.png` exist
- [ ] Step 2: Run FLUX generation on Kaggle T4 GPU (via Kaggle MCP server or `kaggle kernels push`)
- [ ] Step 3: Collect generated `slide_01.png`..`slide_0N.png` (upscaled to 1080x1350) and `carousel.pdf`
- [ ] Step 4: Run `compare-outputs` to generate `comparison_sheet.png` and `comparison_report.json`
- [ ] Step 5: Inspect `comparison_sheet.png` visually for layout faithfulness, typography legibility, and color accuracy
```

## Kaggle T4 Memory Rules

1. **Always use 4-bit NF4 quantization + CPU offloading on 16GB T4 GPUs:** Full BF16/FP16 12B FLUX weights exceed 16GB VRAM and OOM. Use `BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4", bnb_4bit_compute_dtype=torch.float16)` with `pipe.enable_model_cpu_offload()`.
2. **Generate at `896x1120` (4:5 multiple of 32), then Lanczos upscale to `1080x1350`:** Keeps T4 peak VRAM safe and maintains exact LinkedIn 4:5 dimensions.
3. **Never pass a list of two images directly to `FluxKontextPipeline(image=...)`:** Pass the single isolated `layout_ref_4x5.png` with explicit `width=896, height=1120, max_area=896*1120` (or use `dual_controlnet_redux` mode for Canny + Redux dual image inputs).
4. **Shut down cleanly after generating all slides:** Exit the Kaggle runner script once PNGs/PDF are saved so weekly GPU quota (~30h/week) stays near ~1.5h/week.

## Running & Comparing

Push/run `kaggle_flux_worker/run_flux_carousel.py` on Kaggle (via Kaggle MCP server or CLI), pull generated PNGs into `output/flux_run/`, then build the visual comparison board:

```bash
uv run carousel-engine compare-outputs \
  --flux-job output/refs/flux_job.json \
  --slides-dir output/flux_run \
  --out-dir output/flux_run
```

## Acceptance Check

- Inspect `output/flux_run/comparison_sheet.png` alongside `comparison_report.json`.
- Verify quoted slide headlines are spelled cleanly, visual hierarchy/UI cards mirror `layout_ref_4x5.png`, and surface/accent colors match `palette_ref.png` swatches.
- If text/layout drifts, adjust `guidance_scale` / `controlnet_conditioning_scale` or tighten quoted copy in `flux-carousel-prompt-engineer` and re-run.
