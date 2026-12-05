---
name: carousel-layout-library
description: Select and enforce curated, pixel-verified LinkedIn carousel layouts from the pre-audited local library (multi-slide decks & single-slide templates) without external Pinterest scraping.
---

# Curated LinkedIn Carousel Layout Library (Pixel-Verified)

Use this skill **after inspecting today's post content & voice note (`draft.json`, `config/voice.md`)** and consulting the Root Node Skill ([`skill-linkedin-carousel-automation`](../skill-linkedin-carousel-automation/SKILL.md)). Pick the layout archetype whose pixel geometry fits today's content structure, then pass it as **Input 1 (Layout Reference)** alongside **Input 2 (Voice-Matched Color Palette)** and **Input 3 (Engineered Prompt)** with `ai-image-generation` loaded inside Antigravity IDE. Every rule, margin target, whitespace ratio, and structural zone below was computed **pixel-by-pixel** across `design_system/layouts/`.

## Corpus Snapshot (No Runtime Scraping Required)
- **Curated Multi-Slide Decks:** `48` decks (`378` split slides under `assets/carousel_library/organized/multi_slide_carousels/`)
- **Standalone Single-Slide Templates:** `61` cards (`assets/carousel_library/organized/single_slides/`)
- **Total Analyzed Reference Images:** `439`
- **Library-Wide Measured Averages:** Canvas Whitespace `41.1%` | Canny Edge Density `11.7%`

## Layout Archetypes Matrix

| Archetype | Count | Structural Rule | Deep-Dive Reference |
| :--- | ---: | :--- | :--- |
| `editorial-typography` | 5 | Typography-first layout driven by expressive serif/sans headline contrast, clean vertical rhythm bands, and tight horizontal alignment margins. | [editorial-typography.md](references/archetypes/editorial-typography.md) |
| `hero-visual-narrative` | 64 | Anchored by a prominent visual artifact (portrait, 3D tech render, UI device mockup, or annotated screenshot) occupying the lower/side focal zone alongside concise copy. | [hero-visual-narrative.md](references/archetypes/hero-visual-narrative.md) |
| `minimalist-high-whitespace` | 11 | High breathing room (>68% open canvas), oversized focal hook statement (10-18 words), tiny brand/page corner metadata, zero visual clutter. | [minimalist-high-whitespace.md](references/archetypes/minimalist-high-whitespace.md) |
| `split-comparison` | 3 | Two-column contrast layout divided down the central vertical axis (40-60% band) comparing Before/After, Old/New, or Wrong/Right frameworks. | [split-comparison.md](references/archetypes/split-comparison.md) |
| `structured-framework-grid` | 26 | Modular nested cards, numbered rows, checkboxes, or 2x2 matrices presenting actionable multi-step breakdowns with disciplined inner gutters. | [structured-framework-grid.md](references/archetypes/structured-framework-grid.md) |

## Mandatory Pixel Layout Guardrails
1. **Respect Safe Margins:** Enforce `>= 6%` left/right and `>= 6%` top/bottom outer buffer on `1080x1350` (`4:5`) canvases unless intentionally using a full-bleed `panoramic-continuous-strip`.
2. **Match Role Progression for Multi-Slide Decks:**
   - `Slide 01 (cover_hook)`: Maximum visual scale contrast, <= 12 headline words, clear hook zone (`y=0.16..0.60`), crisp brand/swipe cue.
   - `Slides 02..N-1 (framework_body)`: Lock card radius, margin box, header height (`y=0.00..0.16`), and typography weight consistently across every frame.
   - `Final Slide (closing_cta)`: Dedicated summary + single focused follow/save/DM action anchor in `y=0.60..0.88`.
3. **Content-Matched Layout Choice:** Use `split-comparison` for architecture showdowns / vs posts, `structured-framework-grid` for multi-step technical playbooks, `hero-visual-narrative` for deep tool demos, and `editorial-typography` / `minimalist-high-whitespace` for sharp executive takes.
4. **Studio 1:1 Antigravity IDE Hand-Off (Multi-Reference + Pixel Overlay + Styling JSON):** Pair the per-role **Layout Image** (`layout_slide_cover.png` / `layout_slide_body.png` / `layout_slide_cta.png`) + **Pixel-by-Pixel Zone & Edge Image** (`layout_pixel_zones.png` from `design_system/layouts/<archetype>/<slug>_pixel_zones.png`) + `layout_telemetry.json` (**Input 1**) with a content- & voice-matched **Color Palette Reference** (`palette_ref.*`) + **Color Print Swatch Strip** (`palette_swatches.png`) + **`palette_styling.json`** from [carousel-color-design-system](../carousel-color-design-system/SKILL.md) (**Input 2**), the **1:1 Replication Prompt** (**Input 3**), and loaded [ai-image-generation](../ai-image-generation/SKILL.md) before rendering inside Antigravity IDE. Keep layout geometry, typography scale, borders, and alignment constant; swap ONLY copy, focal 3D illustration prop, and palette tint.

## Reference Index
- [Pixel Telemetry Measurement Spec](references/pixel_telemetry_spec.md)
- [All Multi-Slide Carousel Decks Catalog](references/multi_slide_decks.md)
- [All Standalone Single-Slide Designs Catalog](references/single_slides.md)
