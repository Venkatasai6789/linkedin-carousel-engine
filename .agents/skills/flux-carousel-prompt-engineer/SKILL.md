---
name: flux-carousel-prompt-engineer
description: Acts as an experienced visual design and FLUX prompt engineer to combine three explicit inputs — Layout Reference (Image 1), Color Palette Reference (Image 2), and Full-Stack Topic — into slide-by-slide hex-free multi-reference prompts. Use whenever generating FLUX.2 or belt image-generation prompts from Pinterest inspirations.
---

# FLUX Carousel Prompt Engineer

## Role & Objective

Act as a senior art director and **image prompt engineer**. Produce a 6-to-8-slide LinkedIn carousel job (`flux_job.json`) tailored for **three-input conditioning**:
1. **Image 1 (`layout_ref_4x5.png`):** Replicate its exact spatial geometry, card hierarchy, typography scale, UI widget anatomy, margins, and 3D/glass polish.
2. **Image 2 (`palette_ref.png`):** Transfer ONLY Image 2's pixel-grounded surface colors, accent highlights, and lighting polarity.
3. **Engineered Prompt:** Bind both images cleanly to the Full-Stack topic with short, crisp typography.

## Prompt Engineering Principles

1. **NEVER emit raw `#RRGGBB` hex literals inside prompts:** Diffusion models literally render hexadecimal tokens (`#0B1111`, `A7BA44`) onto UI cards! Always translate extracted `palette_spec.json` swatches into descriptive material/color words (`hex_to_descriptive_color`) and tie color control visually to **image 2**.
2. **Keep FLUX Typography Short & High-Contrast:** Diffusion text fidelity drops sharply on long sentences or punctuation clutter:
   - `quoted_headline`: `<= 4 words`, quoted verbatim (`"Safe Pool Config"`).
   - `quoted_body`: `<= 6 words`, plain words (`"Bound connections and queue timeouts"`).
   - Avoid secondary micro-counters like `01/06` or punctuation-heavy `@handle — ...` strings inside image prompts.
3. **Name Image 1's Structural UI DNA Explicitly:** Reference UI widgets from `layout_spec.json` (`corner pill badge`, `frosted glass card`, `bold geometric sans headline`, `3D isometric center prop`) and tell the model to follow **image 1** for layout/type and **image 2** for palette/lighting.
4. **No HTML/CSS Fallback:** Every visual element—cards, typography, 3D icons, glass blur, code cards—is rendered directly by the image model in `4:5` (`1080x1350`).

For prompt templates and negative prompts, see [references/flux-prompting-guide.md](references/flux-prompting-guide.md).

## Command

```bash
uv run carousel-engine engineer-prompts \
  --topic "PostgreSQL Connection Pooling" \
  --refs-dir output/refs \
  --out-file output/refs/flux_job.json
```

## Verification

Inspect `output/refs/flux_job.json` before running Kaggle FLUX.2 or `generate-belt`:
- `6 <= len(slides) <= 8` (Slide 1 `cover`, middle `body`/`code`/`comparison` slides, Slide 6 `cta`).
- Zero `#RRGGBB` hex literals inside `kontext_prompt` or `dual_adapter_prompt`.
- Every `quoted_headline` `<= 4 words` and `quoted_body` `<= 6 words`.
