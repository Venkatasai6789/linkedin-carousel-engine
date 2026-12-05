---
name: carousel-layout-library
description: Select and enforce curated, pixel-verified LinkedIn carousel layouts from the pre-audited local library (multi-slide decks & single-slide templates) without external Pinterest scraping.
---

# Curated LinkedIn Carousel Layout Library (Pixel-Verified)

Use this skill whenever generating a LinkedIn carousel layout or 3-input visual brief. Every layout rule, margin target, whitespace ratio, and structural zone below was computed **pixel-by-pixel** across the user-curated carousel corpus (`design_system/layouts/`).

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
3. **Pair With Color System:** Pair any selected layout archetype with a matching curated style in [carousel-color-design-system](../carousel-color-design-system/SKILL.md).

## Reference Index
- [Pixel Telemetry Measurement Spec](references/pixel_telemetry_spec.md)
- [All Multi-Slide Carousel Decks Catalog](references/multi_slide_decks.md)
- [All Standalone Single-Slide Designs Catalog](references/single_slides.md)
