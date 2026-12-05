---
name: gemini-antigravity-carousel
description: Generates studio-grade 4:5 LinkedIn carousels inside Antigravity IDE (`image-generator` / `AntigravityIdeImageBackend`) using 3 explicit inputs (Content-Matched Layout Image 1 + Voice-Matched Color Palette Image 2 + Engineered Prompt 3) grounded in loaded AI image generation & design-system skills.
---

# Gemini & Antigravity IDE Image Carousel Pipeline

## Mandatory Workflow Checklist

```text
Task Progress:
- [ ] Step 1: Read/generate today's content & voice note FIRST (`draft.json`, `config/brand_profile.md`, `config/voice.md`)
- [ ] Step 2: Consult Root Node Skill (`skill-linkedin-carousel-automation/SKILL.md` & `design_system/design_system_index.json`) to choose the content-matched Layout Image (Input 1) & voice-matched Color Palette Image (Input 2)
- [ ] Step 3: Load ALL image generation & design skills (`ai-image-generation`, `carousel-layout-library`, `carousel-color-design-system`, `flux-carousel-prompt-engineer`) and craft Input 3 (3-input prompts in `flux_job.json`)
- [ ] Step 4: Execute image generation inside Antigravity IDE (`image-generator` / `antigravity-automate` / `generate-gemini`) passing ALL 3 Inputs + Loaded Skills
- [ ] Step 5: Normalize slides to 1080x1350 (4:5) PNGs, export `carousel.pdf`, run `review-bundle` pixel & copy QA, and inspect visuals
```

## Rules

1. **Content & Voice Drive Design Selection:** Never pick layout/palette refs blindly before inspecting today's post content, domain, and brand voice note. Serious security/architecture posts require disciplined technical palettes (`obsidian-dark`, `bold-corporate-blue`, `monochrome-high-contrast`) and structural grids/comparisons (`split-comparison`, `structured-framework-grid`).
2. **Full Multi-Reference Inputs + Styling JSON + Loaded Skills Required inside Antigravity IDE:**
   - **Loaded Skills:** `skill-linkedin-carousel-automation`, `ai-image-generation`, `carousel-layout-library`, `carousel-color-design-system`, `gemini-antigravity-carousel`, `flux-carousel-prompt-engineer`.
   - **Input 1 (`layout_slide_{cover,body,cta}.png` + `layout_pixel_zones.png` + `layout_telemetry.json`):** Per-role studio layout template + pixel-by-pixel Canny zone overlay locking exact typography weights, margins, box coordinates, borders, and visual framing **1:1**.
   - **Input 2 (`palette_ref.*` + `palette_swatches.png` + `palette_styling.json`):** Color palette source card + deterministic pixel color print strip + JSON styling rules defining dark/light polarity, canvas depth, card surfaces, and accent highlights matching the topic & voice note.
   - **Input 3 (`gemini_manifest.json` / `flux_job.json` Studio 1:1 Clone Prompt):** Changes **ONLY** the written topic copy (`quoted_headline <= 4 words`, `quoted_body <= 6 words`), swaps **ONLY** the 3D illustration prop inside the focal zone to fit today's concept, applies palette tint, removes third-party watermarks, and preserves the exact `P Venkata Sai` footer.
3. **Never print raw hex strings on slides:** Translate `palette_spec.json` hexes into descriptive lighting & color words; reserve raw hex codes strictly for pixel QA verification.
4. **Always verify pixel quality & copy:** Normalize to `1080x1350`, export `carousel.pdf`, run `uv run carousel-engine review-bundle`, and inspect generated images directly before publishing.
