---
name: ai-image-generation
description: "Core AI Image Generation directives for Antigravity IDE (`image-generator`, `gemini-nano-banana-2.1`, `gemini-3-pro-image`) and multi-reference 3-input conditioning (Layout Ref + Color Palette Ref + Prompt + Loaded Skills) for studio-grade 4:5 LinkedIn carousels."
---

# AI Image Generation (Antigravity IDE Skill Set)

Load this skill alongside **Root Node (`skill-linkedin-carousel-automation`)**, **Layout Library (`carousel-layout-library`)**, and **Color Design System (`carousel-color-design-system`)** before calling Antigravity IDE image generation (`image-generator` / `AntigravityIdeImageBackend` / `generate-gemini`).

## Mandatory 4-Step Execution Order

1. **Inspect Today's Content & Voice First:**
   Read today's written topic, hook, full slide outline (`draft.json`), and voice/brand tone (`config/brand_profile.md`, `config/voice.md`).
2. **Select Content-Matched Layout & Voice-Matched Palette From Root Sheet:**
   Consult `.agents/skills/skill-linkedin-carousel-automation/SKILL.md` and `design_system/design_system_index.json` to pick:
   - **Image 1 (Layout Reference):** Structural archetype matching content intent (`split-comparison` for comparisons/showdowns, `structured-framework-grid` for checklists/architectures, `editorial-typography` for stories, `hero-visual-narrative` for product walkthroughs).
   - **Image 2 (Color Palette Reference):** Polarity & palette tone matching BOTH content gravity and brand voice (`obsidian-dark` or `bold-corporate-blue` for serious security/CVEs/engineering teardowns; `warm-editorial` or `clean-light-minimal` for thoughtful essays/playbooks).
3. **Engineer 1:1 Studio Replication Prompt (`flux_job.json` & `gemini_manifest.json`):**
   Embed **Studio 1:1 Replication Lock**: treat Layout Image 1 as an exact editorial template whose layout geometry, typography scale/weights, margins, borders, surface craft, and footer chrome stay **100% constant**. Change **ONLY** the written text for today's topic (`quoted_headline <= 4 words`, `quoted_body <= 6 words`), swap **ONLY** the 3D illustration prop in the focal zone to fit today's concept, and re-tint strictly via `palette_ref.*` + `palette_swatches.png` + `palette_styling.json` (NEVER emit raw `#RRGGBB` hex literals into rendered slide text, and strip all third-party source logos/domains in favor of `P Venkata Sai`).
4. **Generate in Antigravity IDE With Full Multi-Reference Inputs + Loaded Skills:**
   Every slide generation call MUST supply:
   - **Input 1 (Per-Role Layout + Pixel Zone Overlay + Layout JSON):** `layout_slide_{cover,body,cta}.png` + **`layout_pixel_zones.png`** + `layout_telemetry.json`
   - **Input 2 (Palette Reference + Swatch Color Print + Styling JSON):** `palette_ref.*` + **`palette_swatches.png`** + **`palette_styling.json`**
   - **Input 3 (Engineered 1:1 Clone Prompt):** Topic copy, 3D prop swap matching topic, negative prompt against generic AI glossy blobs
   - **Loaded Skills:** `ai-image-generation` + `skill-linkedin-carousel-automation` + `carousel-layout-library` + `carousel-color-design-system` + `gemini-antigravity-carousel` + `flux-carousel-prompt-engineer`

## Quality & Rendering Guardrails
- Output aspect ratio: `4:5` portrait normalized cleanly to `1080x1350` PNGs -> `carousel.pdf`.
- Zero gibberish or crowded sentences; keep typography crisp, high-contrast (`>= 4.5:1` WCAG AA), and consistent across Slides `1..N`.
- Visually inspect every generated slide + `review_report.json` before queueing or publishing.
