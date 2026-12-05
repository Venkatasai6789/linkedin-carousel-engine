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
3. **Engineer 3-Input Multimodal Prompt (`flux_job.json`):**
   Translate pixel-extracted palette tokens into descriptive lighting & color-mood language (NEVER emit raw `#RRGGBB` hex literals into rendered slide text!), lock `quoted_headline <= 4 words` and `quoted_body <= 6 words`, strip all third-party source logos/domains, and brand footer cleanly (`P Venkata Sai`).
4. **Generate in Antigravity IDE With 3 Explicit Inputs + Loaded Skills:**
   Every slide generation call MUST supply:
   - **Input 1:** Chosen **Layout Reference Image** (`layout_ref.png`)
   - **Input 2:** Chosen **Color Palette Reference Image** matching content & voice (`palette_ref.jpg`)
   - **Input 3:** **Engineered Prompt** (combining visual framing, typography copy, and negative prompt)
   - **Loaded Skills:** `ai-image-generation` + `skill-linkedin-carousel-automation` + `carousel-layout-library` + `carousel-color-design-system` + `gemini-antigravity-carousel`

## Quality & Rendering Guardrails
- Output aspect ratio: `4:5` portrait normalized cleanly to `1080x1350` PNGs -> `carousel.pdf`.
- Zero gibberish or crowded sentences; keep typography crisp, high-contrast (`>= 4.5:1` WCAG AA), and consistent across Slides `1..N`.
- Visually inspect every generated slide + `review_report.json` before queueing or publishing.
