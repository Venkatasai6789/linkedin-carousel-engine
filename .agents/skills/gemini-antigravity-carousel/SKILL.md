---
name: gemini-antigravity-carousel
description: Uses Gemini multimodal image models (gemini-nano-banana-2.1, gemini-3-pro-image) or Antigravity image-generator / ConversationService to generate studio-grade 4:5 LinkedIn carousels with crystal-clear text grounded in Layout Reference (Image 1), Color Palette Reference (Image 2), and loaded design skills. Use whenever switching from FLUX or automating Gemini carousel generation via Antigravity or gemini-api CLI.
---

# Gemini & Antigravity Image Carousel Pipeline

## Workflow Checklist

```
Task Progress:
- [ ] Step 1: Download full-resolution portrait Pinterest refs (`scrape-pins` or `download-pin`, >= 700x700)
- [ ] Step 2: Run `extract-references` to produce pixel-measured `layout_ref_4x5.png` (Image 1) + `palette_ref.jpg` (Image 2)
- [ ] Step 3: Load all image generation skills + run `generate-gemini` / `antigravity-automate` / `image-generator`
- [ ] Step 4: Normalize slides to 1080x1350 (4:5), export `carousel.pdf`, and run `compare-outputs`
- [ ] Step 5: Present outputs in a standalone side-pane HTML subpage artifact + verify zero spelling errors
```

## Rules

1. **Three explicit inputs required:** Every Gemini image generation call MUST receive:
   - **Image 1 (`layout_ref_4x5.png`):** Defines spatial geometry, alignment, progressive font weights, margins, and 3D/illustration framing.
   - **Image 2 (`palette_ref.*`):** Defines dark/light polarity, canvas depth, card surfaces, and accent glow hues (extracted deterministically via `palette_spec.json`).
   - **Loaded Skills + Prompt:** Combines `pinterest-inspiration-research`, `flux-carousel-prompt-engineer`, and `gemini-antigravity-carousel` directives with short, 100%-verifiable copy (`quoted_headline <= 4 words`, `quoted_body <= 6 words`).
2. **Never print raw hex strings on slides:** Instruct Gemini visually with polarity and color mood words while keeping exact pixel hex verification in `palette_spec.json` and `comparison_report.json`.
3. **Always verify pixel quality (`compare-outputs`):** Check every generated slide visually before exporting `carousel.pdf` and rendering the showcase HTML subpage.

## CLI Commands

Direct Gemini multimodal image generation (`gemini-nano-banana-2.1` or `gemini-3-pro-image`, uses `gemini-api` CLI or `GEMINI_API_KEY`):
```bash
uv run carousel-engine generate-gemini \
  --flux-job output/flux_refs_hires/flux_job.json \
  --skills-dir .agents/skills \
  --model gemini-nano-banana-2.1 \
  --out-dir output/gemini_run
```

Antigravity ConversationService / `agy` CLI automation (uses `ANTIGRAVITY_LS_ADDRESS` + `ANTIGRAVITY_CSRF_TOKEN` in Antigravity sessions, or `--manifest-only`):
```bash
uv run carousel-engine antigravity-automate \
  --flux-job output/flux_refs_hires/flux_job.json \
  --skills-dir .agents/skills \
  --out-dir output/gemini_run
```
