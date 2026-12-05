---
name: carousel-color-design-system
description: Non-hallucinated LinkedIn carousel color palettes, WCAG AA contrast contracts, and typography/surface styling principles derived deterministically from curated multi-slide & single-slide images.
---

# Carousel Color Design System & Styling Principles

Every hex token in this skill was extracted **directly from pixels** (`carousel_engine.design_system.analyzer.extract_non_hallucinated_palette`) across the user-curated carousel corpus — **zero colors are invented or hallucinated**.

## Visual Style Directory

| Style ID | Display Name | Decks/Cards | Slides | Key Principles & Measured Palettes |
| :--- | :--- | ---: | ---: | :--- |
| `obsidian-dark` | Obsidian Dark & High-Chroma Accent | 49 | 164 | [obsidian-dark.md](references/styles/obsidian-dark.md) |
| `clean-light-minimal` | Clean Light Minimalist Editorial | 33 | 134 | [clean-light-minimal.md](references/styles/clean-light-minimal.md) |
| `warm-editorial` | Warm Paper & Cream Editorial | 4 | 12 | [warm-editorial.md](references/styles/warm-editorial.md) |
| `bold-corporate-blue` | Bold Corporate Cobalt & Navy Authority | 15 | 87 | [bold-corporate-blue.md](references/styles/bold-corporate-blue.md) |
| `vibrant-gradient-tech` | Vibrant Multi-Tone Gradient Tech & AI | 2 | 8 | [vibrant-gradient-tech.md](references/styles/vibrant-gradient-tech.md) |
| `monochrome-high-contrast` | Stark Monochrome & Swiss High Contrast | 6 | 34 | [monochrome-high-contrast.md](references/styles/monochrome-high-contrast.md) |

## Core Styling Laws (Measured Across Corpus)
1. **Strict 60-30-10 Token Discipline:** Every deck locks 1 `bg_canvas` (~60-75% area), 1 elevated `bg_card`/`bg_surface` (~20-30% area), and 1 saturated `accent` (~5-12% area).
2. **Zero-Hallucination Contrast Floor:** `text_primary` must clear `>= 4.5:1` WCAG AA contrast against both `bg_canvas` and `bg_card`; `text_secondary` must remain muted yet readable (`>= 4.5:1`).
3. **Multi-Slide Polarity Rhythm:** `31` of `48` multi-slide decks deliberately alternate or shift slide polarity/surface across slides (`cover` -> `body` -> `closing`) to stop scroll fatigue.
4. **Content- & Voice-Matched Style Selection:** Read today's topic, written post body, and `config/voice.md` FIRST before picking a style — choose `obsidian-dark` or `bold-corporate-blue` for serious CVE advisories, architecture showdowns, and hard-tech teardowns; choose `warm-editorial` or `clean-light-minimal` for creator lessons & calm UI playbooks.
5. **Multi-Reference + Styling JSON Generation in Antigravity IDE (Studio 1:1 Lock):** Pass `(1)` per-role **Layout Image** (`layout_slide_{cover,body,cta}.png`) + **Pixel Zone Overlay Image** (`layout_pixel_zones.png`) + `layout_telemetry.json`, `(2)` **Color Palette Reference** (`palette_ref.*`) + **Color Print Swatch Strip** (`palette_swatches.png`) + **`palette_styling.json`**, and `(3)` **1:1 Replication Prompt** together with `ai-image-generation` and design-system skills into Antigravity IDE. Keep layout, typography, margins, borders, and surface craft identical to Image 1 while updating ONLY the text content, 3D illustration prop, and palette colors.

## Reference Files
- [Full Carousel Styling Principles Guide](references/styling_principles.md)
- [Obsidian Dark & High-Chroma Accent](references/styles/obsidian-dark.md)
- [Clean Light Minimalist Editorial](references/styles/clean-light-minimal.md)
- [Warm Paper & Cream Editorial](references/styles/warm-editorial.md)
- [Bold Corporate Cobalt & Navy Authority](references/styles/bold-corporate-blue.md)
- [Vibrant Multi-Tone Gradient Tech & AI](references/styles/vibrant-gradient-tech.md)
- [Stark Monochrome & Swiss High Contrast](references/styles/monochrome-high-contrast.md)
