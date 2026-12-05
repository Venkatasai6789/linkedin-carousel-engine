---
name: skill-linkedin-carousel-automation
description: Master Root Node Skill for Skill LinkedIn Carousel Automation (v2.0.0). Enforces the Content-First -> Root Sheet Layout & Voice-Matched Palette Lookup -> 3-Input + Loaded AI Image Generation Skills inside Antigravity IDE pipeline across all curated assets, Google Drive bundles, and Telegram Co-Pilot publishing.
---

# Skill LinkedIn Carousel Automation (`v2.0.0`) — Root Node Resource Router

Load this **Root Node Skill** first whenever generating LinkedIn carousels, selecting styles/layouts, or setting up an IDE workspace. Every resource path, design lookup rule, and image generation rule starts here.

---

## 1. Mandatory Content-First -> Antigravity Image Generation Workflow

Never select a random layout/palette first or render slides blind. Follow this exact 4-step loop in order:

1. **Step 1 — Read or Write Today's Content & Voice Note First:**
   - Inspect today's topic, trend context, target domain, `config/brand_profile.md`, `config/voice.md`, and `draft.json`.
   - Identify content structure (`comparison / showdown` vs `multi-step framework` vs `security alert` vs `storytelling`) and voice mood (`authoritative technical teardown`, `calm systems craft`, `tactile editorial`).
2. **Step 2 — Consult This Root Sheet & Select Content-Matched Layout + Voice-Matched Color Palette:**
   - Look up `design_system/design_system_index.json` + [.agents/skills/carousel-layout-library/SKILL.md](../carousel-layout-library/SKILL.md) to select the **best layout image** matching today's slide flow (`organized/multi_slide_carousels/` or `organized/single_slides/`).
   - Look up [.agents/skills/carousel-color-design-system/SKILL.md](../carousel-color-design-system/SKILL.md) + `design_system/palettes_by_style/` to pick a **suitable color palette** matching both the post's content & brand voice note (e.g., `obsidian-dark` or `bold-corporate-blue` for serious security advisories & engineering showdowns; never light whimsical pastels for critical CVE warnings).
3. **Step 3 — Load Required Skills & Build Adjusted 3-Input Prompt:**
   - Load ALL image generation & design skills before prompting:
     - **`skill-linkedin-carousel-automation`** (Root Node)
     - **`ai-image-generation`** ([../ai-image-generation/SKILL.md](../ai-image-generation/SKILL.md))
     - **`carousel-layout-library`** ([../carousel-layout-library/SKILL.md](../carousel-layout-library/SKILL.md))
     - **`carousel-color-design-system`** ([../carousel-color-design-system/SKILL.md](../carousel-color-design-system/SKILL.md))
     - **`gemini-antigravity-carousel`** ([../gemini-antigravity-carousel/SKILL.md](../gemini-antigravity-carousel/SKILL.md))
     - **`flux-carousel-prompt-engineer`** ([../flux-carousel-prompt-engineer/SKILL.md](../flux-carousel-prompt-engineer/SKILL.md))
   - Adjust the prompt (`flux_job.json`) to merge today's topic copy cleanly with Image 1's spatial grid and Image 2's descriptive color mood (zero raw `#RRGGBB` text on slides; concise headlines <= 4 words; subtext <= 6 words).
4. **Step 4 — Generate Inside Antigravity IDE With 3 Inputs + Loaded Skills:**
   - Pass ALL **3 Explicit Inputs** alongside the **Loaded Skills**:
     1. **Input 1:** Chosen **Layout Reference Image** (`layout_ref.png`)
     2. **Input 2:** Chosen **Color Palette Reference Image** (`palette_ref.jpg`)
     3. **Input 3:** **Engineered Image Generation Prompt** (crafted with **Loaded Skills**: `ai-image-generation`, `carousel-layout-library`, `carousel-color-design-system`, `gemini-antigravity-carousel`)
   - Generate via Antigravity IDE (`image-generator` subagent / `AntigravityIdeImageBackend`), normalize cleanly to `1080x1350` (`4:5`) PNGs, export `carousel.pdf`, run pixel + copy QA (`review-bundle`), and visually verify every slide.

---

## 2. Complete Resource Directory & Exact File Paths

| Resource | Exact Repo Path | Purpose & When to Read |
| :--- | :--- | :--- |
| **Master Machine Index** | `design_system/design_system_index.json` | Single JSON lookup across all `48` multi-slide decks + `61` single cards (`439` total slides) |
| **Layout Telemetry Catalog** | `design_system/layouts/layouts_catalog.json` | Archetype-grouped specs (`editorial-typography`, `structured-framework-grid`, `split-comparison`, `hero-visual-narrative`, `minimalist-high-whitespace`) |
| **Per-Deck Pixel Specs & Zones** | `design_system/layouts/<archetype>/<slug>.json` & `*_pixel_zones.png` | Exact safe margins (`T/R/B/L %`), whitespace %, Canny edges, 4-band rhythm, visual overlay |
| **Color Palettes by Style** | `design_system/palettes_by_style/palettes_catalog.json` | Deterministic pixel-quantized hex swatches & WCAG AA contrast across 6 styles |
| **Style Swatch Strips** | `design_system/palettes_by_style/<style_id>/style_swatches.png` | Visual swatch strip + `style_spec.json` (`obsidian-dark`, `clean-light-minimal`, `warm-editorial`, `bold-corporate-blue`, `vibrant-gradient-tech`, `monochrome-high-contrast`) |
| **AI Image Generation Skill** | `.agents/skills/ai-image-generation/SKILL.md` | Core Antigravity IDE multi-reference image generation rules & typography/quality laws |
| **Layout Sub-Skill** | `.agents/skills/carousel-layout-library/SKILL.md` | Rules + clickable image paths across all `48` multi-slide decks & `61` single slides |
| **Color & Styling Sub-Skill** | `.agents/skills/carousel-color-design-system/SKILL.md` | Styling laws, typography hierarchy, 60-30-10 rules & exact hex tables linked to source carousels |
| **Curated Multi-Slide Images** | `assets/carousel_library/organized/multi_slide_carousels/<deck>/slide_XX.png` | Hydrated locally via `carousel-engine setup --source gdrive` (378 split slide PNGs) |
| **Curated Single-Slide Images** | `assets/carousel_library/organized/single_slides/<category>/<name>.png` | Hydrated locally via `carousel-engine setup --source gdrive` (61 categorized cards) |
| **Google Drive Remote Manifest** | `config/design_system_remote.yaml` | Public folder: https://drive.google.com/drive/folders/14-5iRKke0xzfHpKcfE5nfzRvq2s0NMq- • ZIP ID: `1y5RpvKxAdkyoNgcAlgelojo6wA70IQS2` |
| **Antigravity & Prompt Skills** | `.agents/skills/gemini-antigravity-carousel/SKILL.md`, `.agents/skills/flux-carousel-prompt-engineer/SKILL.md`, `.agents/skills/carousel-writer/SKILL.md` | 3-input multimodal prompt assembly & slide copywriting |

---

## 3. Quick Setup & Hands-Free Automation Commands

```powershell
# 1. Install skills directly into Antigravity / Cursor / Claude Code / Codex:
npx skills add Venkatasai6789/linkedin-carousel-engine --all

# 2. Initialize curated Google Drive pack (or choose Pinterest scrape interactively):
uv run carousel-engine setup

# 3. Daily content-first bundle + Telegram Co-Pilot approval + Watchtower publish:
uv run carousel-engine prepare-bundle --send-telegram
uv run carousel-engine telegram-bot --once
uv run carousel-engine watchtower-run --once
```

See [Resource & Search Lookup Guide](references/resource_map.md) for JSON query one-liners and Google Drive mirror details.
