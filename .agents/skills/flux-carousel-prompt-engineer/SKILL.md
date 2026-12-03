---
name: flux-carousel-prompt-engineer
description: Acts as an experienced visual design and FLUX prompt engineer to transform a Full-Stack topic, an isolated Pinterest Layout Reference (Image 1), and a Pinterest Color Palette Reference (Image 2) into slide-by-slide FLUX.1 Kontext and ControlNet+Redux prompts. Use whenever generating FLUX carousel prompts or slide scripts from Pinterest inspirations.
---

# FLUX Carousel Prompt Engineer

## Role & Objective

Act as a senior art director and **FLUX prompt engineer**. Produce a 6-to-8-slide LinkedIn carousel job (`flux_job.json`) that **faithfully replicates the exact layout geometry, font personality, UI widget anatomy, 3D/glass elements, and visual polish of Image 1 (Layout Reference)** while **transferring the exact extracted colors and atmospheric lighting of Image 2 (Color Mood Reference)** onto a Full-Stack Software Engineering topic.

## Prompt Engineering Principles

1. **Preserve Image 1's Visual DNA:** Explicitly name every recurring UI element observed in `layout_spec.json` (e.g., frosted glass pill badges, isometric 3D props, bold condensed geometric headline placement, hairline inner borders, progress dots, avatar CTA card, radial glow placement).
2. **Lock Image 2's Extracted Colors Explicitly:** Reference BOTH Image 2 visually AND its exact extracted `palette_spec.json` values (`bg_canvas`, `bg_card`, `accent`, `text_primary`) with lighting/surface descriptors so colors never drift toward generic defaults.
3. **Keep FLUX Typography Short & Quoted:** Diffusion models render text cleanly when text strings are concise and quoted:
   - Slide 1 Cover Headline: `<= 6 words`, quoted verbatim (e.g., `"Postgres Index Internals"`).
   - Body Slides: Short quoted header (`<= 6 words`) + 1 crisp 10-to-18-word takeaway card or concise 2-to-4-line focal code/diagram callout.
   - Final Slide CTA: Author handle + quoted CTA headline (`"Follow for Daily SWE Notes"`).
4. **Emit Dual Conditioning Specs per Slide:**
   - `kontext_prompt`: Direct editing/recreation instruction for `FLUX.1-Kontext-dev` conditioned on `layout_ref_4x5.png`.
   - `dual_adapter_prompt`: Structural + style prompt for `FLUX.1-dev` + `Canny ControlNet` (`layout_canny.png`) + `FLUX.1-Redux` (`palette_ref.png`).
5. **No HTML/CSS Fallback:** Every visual element—cards, typography, 3D icons, glass blur, code windows—is rendered directly by FLUX in `4:5` (`896x1120` -> `1080x1350`).

For concrete prompt patterns and negative prompts, see [references/flux-prompting-guide.md](references/flux-prompting-guide.md).

## Command

```bash
uv run carousel-engine engineer-prompts \
  --topic "PostgreSQL Connection Pooling" \
  --refs-dir output/refs \
  --out-file output/refs/flux_job.json
```

## Verification

Inspect `output/refs/flux_job.json` before Kaggle execution:
- `6 <= len(slides) <= 8` (Slide 1 `cover`, middle `body`/`diagram`/`code` slides, final `cta` slide).
- Every slide includes quoted text strings, Image 1 UI/typography directives, Image 2 hex/mood tokens, and non-empty `kontext_prompt` + `dual_adapter_prompt`.
