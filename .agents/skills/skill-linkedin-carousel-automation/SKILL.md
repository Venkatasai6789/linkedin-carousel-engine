---
name: skill-linkedin-carousel-automation
description: Master Root Node Skill for Skill LinkedIn Carousel Automation (v2.0.0). Declares exact paths and fast lookup rules across all curated pixel-verified layouts, non-hallucinated color design systems, Google Drive asset hydration, Pinterest fallback scraping, and interactive Telegram Co-Pilot publishing.
---

# Skill LinkedIn Carousel Automation (`v2.0.0`) — Root Node Resource Router

Load this **Root Node Skill** first whenever generating LinkedIn carousels, auditing styles/layouts, or setting up a new IDE environment. Every curated layout, non-hallucinated color palette, CLI workflow, and remote asset pack maps cleanly from this single entry point.

---

## 1. Complete Resource Directory & Exact File Paths

| Resource | Exact Repo Path | Purpose & When to Read |
| :--- | :--- | :--- |
| **Master Machine Index** | `design_system/design_system_index.json` | Single JSON lookup across all `48` multi-slide decks + `61` single cards (`439` total slides) |
| **Layout Telemetry Catalog** | `design_system/layouts/layouts_catalog.json` | Archetype-grouped specs (`editorial-typography`, `structured-framework-grid`, `split-comparison`, `hero-visual-narrative`, `minimalist-high-whitespace`) |
| **Per-Deck Pixel Specs & Zones** | `design_system/layouts/<archetype>/<slug>.json` & `*_pixel_zones.png` | Exact safe margins (`T/R/B/L %`), whitespace %, Canny edges, 4-band rhythm, visual overlay |
| **Color Palettes by Style** | `design_system/palettes_by_style/palettes_catalog.json` | Deterministic pixel-quantized hex swatches & WCAG AA contrast across 6 styles |
| **Style Swatch Strips** | `design_system/palettes_by_style/<style_id>/style_swatches.png` | Visual swatch comparison strip + `style_spec.json` (`obsidian-dark`, `clean-light-minimal`, `warm-editorial`, `bold-corporate-blue`, `vibrant-gradient-tech`, `monochrome-high-contrast`) |
| **Layout Sub-Skill** | `.agents/skills/carousel-layout-library/SKILL.md` | Rules + clickable image paths across all `48` multi-slide decks & `61` single slides |
| **Color & Styling Sub-Skill** | `.agents/skills/carousel-color-design-system/SKILL.md` | Styling laws, typography hierarchy, 60-30-10 rules & exact hex tables linked to source carousels |
| **Curated Multi-Slide Images** | `assets/carousel_library/organized/multi_slide_carousels/<deck>/slide_XX.png` | Hydrated locally via `carousel-engine setup --source gdrive` (378 split slide PNGs) |
| **Curated Single-Slide Images** | `assets/carousel_library/organized/single_slides/<category>/<name>.png` | Hydrated locally via `carousel-engine setup --source gdrive` (61 categorized cards) |
| **Google Drive Remote Manifest** | `config/design_system_remote.yaml` | Public folder: https://drive.google.com/drive/folders/14-5iRKke0xzfHpKcfE5nfzRvq2s0NMq- • ZIP ID: `1y5RpvKxAdkyoNgcAlgelojo6wA70IQS2` |
| **Copywriting & Pipeline Skills** | `.agents/skills/carousel-writer/SKILL.md`, `.agents/skills/gemini-antigravity-carousel/SKILL.md`, `.agents/skills/linkedin-autopost-pipeline/SKILL.md` | LinkedIn copy structure, 3-input prompt engineering & publishing pipeline |

---

## 2. Fast Deterministic Search Workflow (Zero Guessing)

Follow these 3 steps to locate the exact right layout and palette in seconds:

1. **Check Asset Hydration:**
   - Verify whether `assets/carousel_library/organized/multi_slide_carousels/` exists on disk.
   - If missing on a fresh install, ask or run `uv run carousel-engine setup` so the user chooses between:
     - **`[1] Download Curated Design System from Google Drive` (Recommended):** fetches `design_system_assets_v2.zip` directly into `assets/carousel_library/organized/` + `design_system/`.
     - **`[2] Scrape Fresh Pinterest Layouts`:** invokes `uv run carousel-engine harvest-carousels` + `organize-carousels`.
     - **`[3] Lightweight JSON-Only Mode`:** uses `design_system/design_system_index.json` exact hexes & spatial zones without large binary image downloads.
2. **Search Layouts Deterministically:**
   - Filter `design_system/layouts/layouts_catalog.json` by `dominant_archetype` (`structured-framework-grid`, `split-comparison`, `hero-visual-narrative`, `minimalist-high-whitespace`, `editorial-typography`) and `category` (`tech-and-ai`, `b2b-marketing`, `ui-ux-design`, `personal-branding`, `business-growth`, `editorial-typography`, `educational`).
   - Open `.agents/skills/carousel-layout-library/references/archetypes/<archetype>.md` for exact safe margins, band densities, and direct paths to `slide_01.png..slide_N.png`.
3. **Match Style & Non-Hallucinated Palette:**
   - Open `.agents/skills/carousel-color-design-system/references/styles/<style_id>.md` matching mood (`obsidian-dark`, `clean-light-minimal`, `bold-corporate-blue`, `warm-editorial`, `vibrant-gradient-tech`, `monochrome-high-contrast`).
   - Pass BOTH the chosen layout image path AND palette source image path + measured hex tokens (`bg_canvas`, `bg_card`, `text_primary`, `accent`) — **never invent unverified colors**.

---

## 3. Quick Setup & Hands-Free Automation Commands

```powershell
# 1. Install skills directly into Cursor / Antigravity / Claude Code / Codex:
npx skills add Venkatasai6789/linkedin-carousel-engine --all

# 2. Or initialize repo + interactive asset prompt (Google Drive vs Pinterest):
npx --yes github:Venkatasai6789/linkedin-carousel-engine
uv run carousel-engine setup

# 3. Daily hands-free generation + interactive Telegram Co-Pilot approval:
uv run carousel-engine prepare-bundle --send-telegram
uv run carousel-engine telegram-bot --once
uv run carousel-engine watchtower-run --once
```

See [Resource & Search Lookup Guide](references/resource_map.md) for JSON query one-liners and Google Drive mirror details.
