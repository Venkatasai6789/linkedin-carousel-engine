<div align="center">

<img src="assets/svg/hero_banner.svg" alt="LinkedIn Carousel Engine Banner" width="100%"/>

<br/><br/>

[![Version v2.0.0](https://img.shields.io/badge/version-v2.0.0%20Skill%20Automation-031802?style=flat-square&logo=github&logoColor=5FBA0E&labelColor=030303)](https://github.com/Venkatasai6789/linkedin-carousel-engine/releases)
[![Google Drive Asset Pack](https://img.shields.io/badge/Google%20Drive-439%20Slides%20%2B%20Palettes-031802?style=flat-square&logo=googledrive&logoColor=5FBA0E&labelColor=030303)](https://drive.google.com/drive/folders/14-5iRKke0xzfHpKcfE5nfzRvq2s0NMq-)
[![CI Quality Gate](https://github.com/Venkatasai6789/linkedin-carousel-engine/actions/workflows/ci.yml/badge.svg)](https://github.com/Venkatasai6789/linkedin-carousel-engine/actions/workflows/ci.yml)
[![Daily Cloud Prep Bundle](https://github.com/Venkatasai6789/linkedin-carousel-engine/actions/workflows/daily-prep-bundle.yml/badge.svg)](https://github.com/Venkatasai6789/linkedin-carousel-engine/actions/workflows/daily-prep-bundle.yml)
[![Daily LinkedIn Auto-Post](https://github.com/Venkatasai6789/linkedin-carousel-engine/actions/workflows/daily-linkedin-autopost.yml/badge.svg)](https://github.com/Venkatasai6789/linkedin-carousel-engine/actions/workflows/daily-linkedin-autopost.yml)
[![Python 3.13+](https://img.shields.io/badge/python-3.13%2B-031802?style=flat-square&logo=python&logoColor=5FBA0E&labelColor=030303)](pyproject.toml)
[![Pytest Suite](https://img.shields.io/badge/tests-97%20passed-5FBA0E?style=flat-square&logo=pytest&logoColor=F0F6EE&labelColor=030303)](tests/)
[![Antigravity Pro](https://img.shields.io/badge/Antigravity-Pro%20%7C%20nano--banana--2.1-031802?style=flat-square&logo=googlegemini&logoColor=5FBA0E&labelColor=030303)](src/carousel_engine/generators/gemini_antigravity.py)

# Skill LinkedIn Carousel Automation (`v2.0.0`)

**Hands-free Skill-Driven LinkedIn carousel production, interactive Telegram Co-Pilot, & publishing system** pairing **pixel-by-pixel analyzed curated layouts** (`design_system/layouts/`) + **non-hallucinated WCAG-verified style palettes** (`design_system/palettes_by_style/`) encoded into **27 modular IDE Skills** (`.agents/skills/`), connected directly to a public **Google Drive Visual Asset Pack** (`439` curated slides + `115` pixel zone & swatch diagrams) so GitHub stays fast and clean while teams choose 1-click Google Drive hydration or live Pinterest scraping.

### One-Command IDE Skill Install (`npx`)
```powershell
# Install the Root Node Skill + Layout & Color Design System Skills into Antigravity / Cursor / Claude Code / Codex:
npx skills add Venkatasai6789/linkedin-carousel-engine --all

# Or run the all-in-one installer + interactive Google Drive vs Pinterest setup wizard:
npx --yes github:Venkatasai6789/linkedin-carousel-engine
```

</div>

---

## <img src="assets/svg/icons/pixel.svg" width="20" height="20" valign="middle"/> Visual Pipeline Showcase (Inputs → Pixel Analysis → Live Output)

Real artifacts from the live published deck **ORGWorld: AI Agents** (`urn:li:ugcPost:7534553830575874048`), demonstrating how **Image 1 (Layout)**, **Image 2 (Palette)**, pixel extraction, and skill-grounded prompts produce `1080×1350` (`4:5`) LinkedIn slides:

<table>
  <tr>
    <th align="center">1. Layout Reference (Image 1)</th>
    <th align="center">2. Pixel Canny Contour Map</th>
    <th align="center">3. Palette Reference (Image 2)</th>
  </tr>
  <tr>
    <td align="center"><img src="assets/showcase/layout_ref.png" width="240" alt="Layout Reference"/></td>
    <td align="center"><img src="assets/showcase/layout_canny.png" width="240" alt="Canny Edge Structure Map"/></td>
    <td align="center"><img src="assets/showcase/palette_ref.jpg" width="240" alt="Color Palette Reference"/></td>
  </tr>
  <tr>
    <td align="center"><code>dark_tech_editorial</code><br/>Spatial boxes &amp; typography grid</td>
    <td align="center">Structural edge boundaries<br/>Preserves margin &amp; 3D focal zones</td>
    <td align="center">Pixel-sampled dark polarity<br/>Obsidian canvas + emerald aurora</td>
  </tr>
</table>

<div align="center">
  <img src="assets/svg/palette_swatches.svg" alt="Pixel-Extracted Color Palette Swatches" width="96%"/>
</div>

<br/>

<table>
  <tr>
    <th align="center">Rendered Slide 1 (Cover · 1080×1350)</th>
    <th align="center">Rendered Slide 2 (CTA · 1080×1350)</th>
    <th align="center">Pixel &amp; Swatch Comparison Sheet</th>
  </tr>
  <tr>
    <td align="center"><img src="assets/showcase/output_slide_01.png" width="240" alt="Published Slide 1"/></td>
    <td align="center"><img src="assets/showcase/output_slide_02.png" width="240" alt="Published Slide 2"/></td>
    <td align="center"><img src="assets/showcase/comparison_sheet.png" width="275" alt="Side-by-Side Comparison Sheet"/></td>
  </tr>
  <tr>
    <td align="center"><code>palette_match_ratio: 1.0</code><br/>Verified crisp obsidian + lime 3D manifold</td>
    <td align="center"><code>layout_score: 1.0</code><br/>Zero watermark or text clipping defects</td>
    <td align="center">Automated <code>compare-outputs</code> audit<br/>Swatches + layout vs rendered PNGs</td>
  </tr>
</table>

---

## <img src="assets/svg/icons/architecture.svg" width="20" height="20" valign="middle"/> Hybrid Cloud-to-Watchtower Architecture

The workflow separates **cloud preparation** (`08:30 AM IST`), **local Watchtower wake + visual QA + publishing** (`08:45 AM IST`), and **idempotent cloud fallback** (`09:00 AM IST`):

```mermaid
flowchart TD
    A["08:30 AM IST — GitHub Actions (daily-prep-bundle.yml)"] -->|"1. Run pytest gate<br/>2. Scrape live trends (8 sources)<br/>3. Resolve pinned signature or HD Pinterest refs<br/>4. Pixel extraction + 3-input prompts (.agents/skills)"| B["Commit & Push queue/YYYY-MM-DD/ to master"]
    B -->|"08:45 AM IST — Windows RTCWAKE"| C["LinkedInAutopostWatchtower_1 (watchtower-run)"]
    C -->|"1. Reconnect saved Wi-Fi + assert ES_SYSTEM_REQUIRED<br/>2. Poll GitHub queue (up to 15m)<br/>3. Generate missing 1-7 HD 1080x1350 slides + PDF"| D["Gemini Pre-Publish Reviewer Agent (gemini-3.8-flash)"]
    D -->|"Layout/Palette/Copy Approved (temp 0.0)"| E["Publish Document/Image + First-Comment Citations to LinkedIn"]
    D -->|"Slide Flaw Found"| F["Regenerate Failed Slide(s) Only & Re-Review"]
    F --> D
    E -->|"Sync published_history.json + bundle.json [skip ci]"| G["Auto Hibernate (--power-after hibernate, 0W draw)"]
    G -.->|"09:00 AM IST Safety Net"| H["daily-linkedin-autopost.yml (--skip-if-published)"]
```

---

## <img src="assets/svg/icons/pinterest.svg" width="20" height="20" valign="middle"/> How Each Stage Performs

### 1. High-Resolution Pinterest Scraping & Cross-Day Deduplication (`src/carousel_engine/pinterest/downloader.py`, `watchtower.py`)
- **Direct Full-Resolution DOM Scraping:** Uses Playwright Chromium (`scrape-pins`) to scroll public Pinterest search results, extract the widest `img.srcset` / `currentSrc` candidates, sort by pixel area descending, and download raw image bytes via **`originals` → `1200x` → `736x`** URL promotion (never screenshots or blurry thumbnails).
- **Tiered Quality Gates (`_select_highest_res_pin`):** Enforces **`>= 900×1100`** portrait minimums for Layout pins (falling back to `720×900` only if unavailable) and **`>= 800×800`** for Palette pins (falling back to `600×600`), picking the highest-pixel-area candidate (`3240×4050` / `2747×4096` originals in live tests).
- **Zero Repeat Designs:** `collect_used_pin_ids()` tracks previously used pin IDs and SHA-256 digests across `data/published_history.json` and `queue/*/bundle.json` so dynamic Pinterest picks never duplicate consecutive days.
- **Signature Style Pinning:** Configured via `config/brand.yaml` (`pinned_layout_ref`, `pinned_palette_ref`) to preserve the `P Venkata Sai` obsidian + emerald signature aesthetic, overridable anytime with `--dynamic-pinterest`.

### 2. Pixel-by-Pixel Layout & Color Palette Extraction (`src/carousel_engine/extraction/`, `templates/palette_extractor.py`)
- **Structural Isolation (`isolate_and_analyze_layout`):** Uses Gemini Vision (`gemini-4-hydrogen` with fallback to `gemini-3.8-flash` / `gemini-2.5-flash`) to classify `is_collage`, normalize `primary_card_box` coordinates, map spatial zones (`header`, `headline`, `visual_body`, `footer`), generate a Canny contour edge map (`layout_canny.png`), and output a crisp `1080×1350` layout reference when HD inputs are supplied.
- **Zero-Hallucination Pixel Swatch Extraction (`extract_palette_from_pin`):** Reads raw pixels from Image 2 directly using Pillow quantization to determine dark/light polarity, canvas (`#030303`), surface (`#030F02`), card (`#031802`), accent (`#5FBA0E`), and primary/secondary ink colors, verified by WCAG contrast rules (`validate_palette_accessibility`).

### 3. Dynamic Trend Intelligence, Carousel Sizing (`1–7`), Tool Logos & Skills Loading
- **8-Source Trend Discovery (`src/carousel_engine/trends/sources.py`, `vetter.py`):** Pulls live items across GitHub Trending (including `ui-components` / `design-system` / `ai-tools`), Hacker News, arXiv CS, Dev.to, CISA KEV advisories, Smashing Magazine, Codrops, and AI/UI-UX tool releases.
- **Dynamic Slide Count (`compute_dynamic_slide_count`):** Scales between **`1`** slide (`quick_take` / compact insights), **`2–4`** slides (`rich_trend` paper/CVE/tool launches), and **`5–7`** slides (`knowledge_carousel` / deep full-stack UI component breakdowns), bounded by a 7-image daily quota cap.
- **UI/UX Tool Logos & Clean Link Etiquette (`writer.py`):** Automatically enriches featured tools (e.g., `shadcn/ui`, `Radix UI`, `Tailwind CSS`) with minimalist vector logo cues for slides, places only **bare domains** (`ui.shadcn.com`) in `post_body` (zero raw `http://` links), and puts full verified source URLs into `first_comment`.

### 4. <img src="assets/svg/icons/skills.svg" width="18" height="18" valign="middle"/> Automatic Image-Generation Skills & <img src="assets/svg/icons/antigravity.svg" width="18" height="18" valign="middle"/> Antigravity Pro Generation
Every `export_gemini_antigravity_manifest`, `generate_gemini_carousel`, and Watchtower retry call loads compressed frontmatter-stripped instructions from `.agents/skills/` (`IMAGE_SKILL_PRIORITY`) without truncation loss:

| Skill Directory | Role in Slide & Copy Generation |
| :--- | :--- |
| `.agents/skills/gemini-antigravity-carousel/` | 3-input prompting contract, `1080×1350` PDF export, Antigravity automation |
| `.agents/skills/flux-carousel-prompt-engineer/` | Spatial zone alignment, exact quoted text rules, `3D` prop framing |
| `.agents/skills/pinterest-inspiration-research/` | High-resolution Pinterest search, portrait filtering, anti-collage isolation |
| `.agents/skills/flux-kaggle-carousel-pipeline/` | T4 multi-reference conditioning & deterministic layout/palette grounding |
| `.agents/skills/carousel-writer/` | Slide craft, swipe momentum, architecture cards, platform typography |
| `.agents/skills/linkedin-autopost-pipeline/` | Weekly cadence, clean link discipline, practitioner post copy structure |
| `.agents/skills/linkedin-humanized-minimal/` | Anti-slop tone rules & authentic developer voice constraints |

- **Model Tier Priority:**
  1. **Antigravity IDE Automode (Default in IDE Sessions):** `AntigravityIdeImageBackend` runs `ConversationService` (`model="pro"`, delegating to `image-generator` with top Pro inheritance) whenever `ANTIGRAVITY_LS_ADDRESS` & `ANTIGRAVITY_CSRF_TOKEN` are present.
  2. **Gemini API / CLI Fallback:** Uses `gemini-nano-banana-2.1` (top Google Gemini multimodal image model, up to 4K & 14 references) with fallback to `gemini-3-pro-image` and `gemini-3.1-flash-image`.

### 5. <img src="assets/svg/icons/reviewer.svg" width="18" height="18" valign="middle"/> Multimodal Pre-Publish Reviewer Agent (`src/carousel_engine/linkedin/reviewer.py`)
Before anything touches LinkedIn, `review_before_publish`:
- Computes a deterministic pixel swatch comparison (`compare_flux_outputs` → `comparison_sheet.png` + `comparison_report.json`).
- Invokes **`gemini-3.8-flash` (`temperature=0.0`)** with explicitly labeled `REFERENCE IMAGE A`, `REFERENCE IMAGE B`, every `GENERATED SLIDE 1..N`, expected slide specs, and `post_body` (strictly isolated from `first_comment` URLs).
- Checks **layout alignment**, **palette match**, **text/logo legibility**, and **post copy voice**. If a slide fails, Watchtower regenerates *only* the failed slide(s) within quota and re-reviews before allowing publish.

### 6. <img src="assets/svg/icons/watchtower.svg" width="18" height="18" valign="middle"/> GitHub Actions & Zero-Drain Windows Watchtower

| Layer | Schedule / Trigger | Key Responsibility |
| :--- | :--- | :--- |
| [`ci.yml`](.github/workflows/ci.yml) | Every push & PR | Runs Chromium install, `pytest` (`90` tests), and offline end-to-end dry run |
| [`daily-prep-bundle.yml`](.github/workflows/daily-prep-bundle.yml) | `08:30 AM IST` daily | Tests code, scrapes trends & HD refs, builds `queue/YYYY-MM-DD/` |
| Windows `LinkedInAutopostWatchtower_1` | `08:45 AM IST` daily | Wakes via `RTCWAKE`, reconnects saved Wi-Fi, asserts `ES_SYSTEM_REQUIRED` keep-awake, polls 15m, renders/reviews/publishes, pushes `published_history.json`, and hibernates (`shutdown /h`) |
| [`daily-linkedin-autopost.yml`](.github/workflows/daily-linkedin-autopost.yml) | `09:00 AM IST` daily | Cloud fallback with `--skip-if-published` if Watchtower could not wake |

> **Unattended Quota Note:** On a standalone `08:45 AM` Task Scheduler wake outside an Antigravity IDE session, `ANTIGRAVITY_LS_ADDRESS` / `ANTIGRAVITY_CSRF_TOKEN` are not injected, so image generation falls back to `GEMINI_API_KEY`. Either pre-render slides in an Antigravity session or ensure your Google AI Studio `GEMINI_API_KEY` has image-generation billing enabled (`gemini-nano-banana-2.1` returns `429 limit: 0` on free tier).

---

## <img src="assets/svg/icons/cli.svg" width="20" height="20" valign="middle"/> Installation, Google Drive Connected Library & Usage

### Prerequisites
- Node.js `>= 20` (`npx skills`) & Python `>= 3.13` with [`uv`](https://docs.astral.sh/uv/)
- **Connected Public Google Drive Asset Library (`LinkedIn-Carousel-Design-System-v2`):**
  - **Browse on Google Drive:** [LinkedIn-Carousel-Design-System-v2 Public Folder](https://drive.google.com/drive/folders/14-5iRKke0xzfHpKcfE5nfzRvq2s0NMq-) (`48` multi-slide decks / `378` slides + `61` single slides + `115` pixel zone & swatch diagrams)
  - **1-Click Archive Bundle (`design_system_assets_v2.zip`, `180.3 MB`):** [Direct Drive File](https://drive.google.com/file/d/1y5RpvKxAdkyoNgcAlgelojo6wA70IQS2/view?usp=drivesdk) • File ID `1y5RpvKxAdkyoNgcAlgelojo6wA70IQS2` (tracked in [`config/design_system_remote.yaml`](config/design_system_remote.yaml))

```powershell
# 1. Install IDE Skills globally or into your workspace (Antigravity, Cursor, Claude Code, Codex)
npx skills add Venkatasai6789/linkedin-carousel-engine --all

# 2. Clone & install Python dependencies
git clone https://github.com/Venkatasai6789/linkedin-carousel-engine.git
cd linkedin-carousel-engine
uv sync

# 3. Interactive Asset Setup (prompts: [1] Google Drive curated pack [2] Fresh Pinterest scrape [3] JSON-only)
uv run carousel-engine setup
# Or non-interactive direct Google Drive hydration:
uv run carousel-engine setup --source gdrive --yes

# 4. Configure local secrets in .env (never committed)
# GEMINI_API_KEY=...
# GEMINI_REVIEW_API_KEY=...          # Optional dedicated reviewer key
# LINKEDIN_CLIENT_ID=...
# LINKEDIN_CLIENT_SECRET=...
# LINKEDIN_ACCESS_TOKEN=...
# TELEGRAM_BOT_TOKEN=...             # Optional Telegram Co-Pilot Bot token
# TELEGRAM_CHAT_ID=...               # Strict allowlisted Telegram user/chat ID
```

**GitHub Actions Repository Secrets** (`Settings → Secrets and variables → Actions`):
- `GEMINI_API_KEY`
- `LINKEDIN_ACCESS_TOKEN`
- `TELEGRAM_BOT_TOKEN` & `TELEGRAM_CHAT_ID` *(interactive Co-Pilot digest, approvals & swaps)*
- `GEMINI_REVIEW_API_KEY` *(optional)*

### Core CLI Commands (`uv run carousel-engine ...`)

| Command | Purpose |
| :--- | :--- |
| `scrape-pins --query "..." --out-dir assets/inspirations_hires` | Scrape full-resolution portrait Pinterest references (`>= 700×700`) |
| `download-pin --url "https://www.pinterest.com/pin/<id>/"` | Download a specific pin via `originals → 1200x → 736x` resolution gate |
| `extract-references --layout-pin-path ... --palette-pin-path ... --pillar ai_engineering` | Run Vision layout isolation, Canny mapping, and pixel palette extraction |
| `engineer-prompts --topic "..." --refs-dir ...` | Build dynamically sized (`1–7` slides) 3-input briefs & `flux_job.json` |
| `generate-gemini --flux-job ... --skills-dir .agents/skills` | Generate `1080×1350` slides & `carousel.pdf` via Antigravity Pro / Gemini |
| `antigravity-automate --flux-job ... --model pro` | Dispatch skill-loaded manifest directly to Antigravity `ConversationService` |
| `prepare-bundle [--date YYYY-MM-DD] [--dynamic-pinterest]` | Build portable `queue/YYYY-MM-DD/` cloud prep handoff bundle |
| `batch-prepare [--days 2] [--dynamic-pinterest] [--push]` | Pre-generate upcoming carousels (Pinterest refs + Antigravity Pro images + QA) & push organized `queue/` |
| `harvest-carousels [--target-count 220]` | Scrape 200+ high-res LinkedIn carousel images across Pinterest, Behance, PostNitro & others (excluding webdesigns) |
| `organize-carousels [--force]` | Analyze pixel-by-pixel + Vision grids, split multi-slide mockups into `slide_XX.png` folders, and index single slides |
| `setup [--source gdrive\|pinterest\|skip]` | Interactive onboarding: pull public 180.3 MB Google Drive design pack (`config/design_system_remote.yaml`) or scrape Pinterest fresh |
| `build-design-system` | Reconcile kept `organized/` carousels, extract pixel geometry + non-hallucinated palettes by style, and regenerate `.agents/skills/` |
| `telegram-digest [--date YYYY-MM-DD]` | Push daily curated layout/palette preview, slides, PDF & inline Co-Pilot buttons (`Approve`, `Swap Layout`, `Swap Palette`, `Skip`) |
| `telegram-bot [--once / --poll]` | Process Telegram Co-Pilot callbacks & slash commands (`/approve`, `/swap_layout`, `/swap_palette`, `/caption`, `/pause`, `/status`) |
| `review-bundle --date YYYY-MM-DD` | Run pixel swatch comparison + `gemini-3.8-flash` pre-publish QA audit |
| `watchtower-run --once --watch-window-minutes 15 --power-after hibernate` | Poll GitHub queue, render/review/publish live, sync state, and hibernate |
| `watchtower-install --time 08:45 --watch-window-minutes 15 --power-after hibernate` | Register `LinkedInAutopostWatchtower_1` daily wake task in Windows |
| `linkedin-autopost [--dry-run] [--skip-if-published]` | Standalone full pipeline (`scrape → copy → render → review → publish`) |
| `linkedin-auth` | Interactive 3-legged LinkedIn OAuth helper (`w_member_social`, `openid`, `profile`) |

### Verification Tests
```powershell
uv run pytest -v
```

---

## Repository Layout

```text
linkedin-carousel-engine/
├── .agents/skills/                   # 27 IDE skills (Root Node `skill-linkedin-carousel-automation`, `carousel-layout-library`, `carousel-color-design-system`, ...)
├── .github/workflows/                # ci.yml, daily-prep-bundle.yml (08:30 IST), daily-linkedin-autopost.yml (09:00 IST)
├── bin/cli.mjs & package.json        # `npx` IDE Skill installer & interactive setup launcher
├── assets/
│   ├── inspirations/                 # Built-in fallback visual references
│   ├── showcase/                     # Verified sample inputs, Canny map, rendered slides & comparison sheet
│   ├── signature_style/              # Pinned P Venkata Sai obsidian + lime-emerald cover references
│   └── svg/                          # Vector hero banner, palette swatches & section icons
├── config/
│   ├── brand.yaml                    # Author branding ('P Venkata Sai') & pinned signature layout/palette
│   ├── brand_profile.md & voice.md   # Editorial voice constraints enforced by Pre-Publish Reviewer
│   ├── curriculum.yaml               # Evergreen full-stack, backend, AI & UI/UX carousel topics
│   ├── design_system_remote.yaml     # Public Google Drive folder URL, ZIP file ID & SHA-256 checksum
│   └── linkedin_schedule.yaml        # 7-day cadence mixing live trends and curriculum carousels
├── data/published_history.json       # IST idempotency ledger, URNs & used pin/URL history
├── design_system/                    # Pixel-by-pixel layouts/ telemetry & non-hallucinated palettes_by_style/ catalogs
├── queue/YYYY-MM-DD/                 # Daily portable cloud-to-Watchtower handoff bundles
├── src/carousel_engine/
│   ├── design_system/                # Pixel geometry analyzer, style palette quantizer, GDrive hydration, skill builder & selector
│   ├── extraction/                   # Vision layout isolation, Canny map & reference extractor
│   ├── generators/                   # Antigravity Pro IDE backend, Gemini API/CLI & inference.sh runners
│   ├── linkedin/                     # Planner, writer, OAuth, REST client, reviewer agent & Watchtower
│   ├── pinterest/                    # Multi-slide splitter, Playwright DOM scraper & Pinterest client
│   ├── prompt_engineer/              # Dynamic 1-7 slide sizer, tool logo cue binder & 3-input prompts
│   ├── renderer/                     # Pixel swatch comparator & side-by-side comparison board
│   ├── telegram/                     # Interactive Co-Pilot bot, inline approval buttons & command processor
│   ├── templates/                    # Pure-Pillow palette pixel quantizer
│   └── trends/                       # 8-source live scraper, vetting, link verifier & tool catalog
└── tests/                            # 97 automated unit & contract tests
```
