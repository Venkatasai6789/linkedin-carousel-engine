# Automated Daily Full-Stack LinkedIn Carousel Engine — Design Document

## 1. Intent & Why
Grow a personal LinkedIn profile in **Full-Stack Web Development and Software Engineering** through consistent, hands-free daily posting of concise high-reach commentary paired with studio-grade storytelling carousels. The system dynamically converts curated Pinterest carousel inspirations into clean, polarity-adaptive HTML/CSS templates, pairs them with topic-matched color moods and **FLUX.1** artwork via scheduled burst GPU runs on Kaggle, and publishes automatically via the LinkedIn REST API—without 24/7 GPU costs or account-banning scraping.

---

## 2. Goals, Non-Goals, and Anti-Goals

### Goals
- **Hands-Free Daily Publishing:** Automatically research, write, generate visuals, QA, and publish 1 post per day at ~09:00 AM IST (`Asia/Kolkata`, UTC+05:30) using LinkedIn's official REST API (`w_member_social`).
- **Weekly Content Mix (2 Trending + 5 Evergreen):**
  - **2 days/week (Tue, Thu) — Trending Breakdowns:** Deep, accurate explanations of specific trending repos, framework releases, or engineering articles grounded by fetching the actual README/article content.
  - **5 days/week (Mon, Wed, Fri, Sat, Sun) — Evergreen Engineering Lessons:** Timeless visual Full-Stack lessons inspired by current developer trends (optimized for LinkedIn saves and dwell time).
- **Dynamic Pinterest-to-Template Compiler:** Automatically sync newly saved pins from the user's own Pinterest Inspiration Board (via Pinterest API v5 + local `inspirations/` fallback), perform Vision-LLM structural layout extraction (isolating a single slide's geometry even from collage pins), compile polarity-agnostic HTML/CSS templates, verify them with automated visual QA, and add them to the active template rotation pool.
- **Full Light/Dark Mood Adaptation per Topic:** Keep the Pinterest reference's layout, text hierarchy, and alignment intact while shifting the **entire visual mood and light/dark polarity** based on today's Full-Stack sub-topic (5 curated WCAG-compliant palettes + matching syntax highlighting + matching FLUX artwork mood).
- **On-Demand Burst GPU (Kaggle):** Trigger a free **Kaggle T4 GPU** notebook via GitHub Actions cron (~08:15 IST), generate focal artwork with **FLUX.1 [schnell] (NF4)** in ~5–15 minutes, and shut down automatically (~1.5–2 GPU hrs/week vs. Kaggle's 30 hr/week cap).
- **Permanent Zero-Bloat Archival:** Archive generated `carousel.pdf`, slide PNGs, and prompts on **GitHub Releases** (`archive-YYYY-MM`) while keeping git history lean.

### Non-Goals
- Running a 24/7 GPU server or unattended scheduled notebooks on free Google Colab (Colab scheduling requires Colab Pro; Kaggle supports headless `kaggle kernels push`).
- Bypassing Pinterest login/anti-bot walls via headless search scraping, or scraping 100+ personal LinkedIn profiles with session cookies (risks permanent account bans).
- Automatic native PDF Document uploads to personal profiles (`/rest/documents` is restricted on self-serve personal profile API apps; the pipeline publishes `multiImage` PNG slides via `/rest/posts` and archives `carousel.pdf` on GitHub Releases).
- Publishing unverified raw AI-generated HTML directly to LinkedIn without automated layout/overflow QA.

### Anti-Goals
- Generic "AI slop" posts, hallucinated APIs for newly released tools, or illegible diffusion-generated body text.
- Committing daily binary PNGs/PDFs directly into git history.

---

## 3. Technical Constraints & Platform Realities
1. **LinkedIn Self-Serve API (`Share on LinkedIn` / `w_member_social`):**
   - Supports `POST /rest/images?action=initializeUpload` + `PUT` binary upload + `POST /rest/posts` (`multiImage`: 2–20 PNGs, `1080×1350` optimal).
   - Requires `Linkedin-Version: YYYYMM` and `X-Restli-Protocol-Version: 2.0.0` headers.
   - Access tokens expire every **60 days** with **no programmatic `refresh_token`** for standard self-serve apps. Runs hands-free for 60-day windows and alerts via GitHub Issue / notification at Day 50 for a 30-second 1-click OAuth renewal.
   - `r_member_social` (reading own analytics via API) is gated for self-serve apps; personal reach feedback is ingested via an optional CSV/XLSX import from LinkedIn's native Creator Analytics export.
2. **Pinterest Official API v5 (`boards:read`, `pins:read`):**
   - Requires a free Pinterest Business Account + Trial access app review to read your own curated boards cleanly (`GET /v5/boards/{board_id}/pins`).
   - Access tokens expire in **30 days** (refresh tokens in **60 days**), monitored alongside LinkedIn tokens.
   - Local folder `assets/inspirations/` provides an instant zero-OAuth fallback anytime the user drops screenshots manually.
3. **Kaggle Free T4 GPU (16GB VRAM):**
   - Requires a phone-verified Kaggle account (`KAGGLE_USERNAME` + `KAGGLE_KEY`).
   - `FLUX.1 [schnell]` requires **4-bit NF4 quantization (`bitsandbytes`) + `enable_model_cpu_offload()`** at `1024×1024` / `768×1024` (4 inference steps) to fit safely in 16GB VRAM.
4. **GitHub Actions Scheduling Buffer:**
   - Triggering daily at `02:45 UTC` (`08:15 IST`) absorbs GitHub Actions cron jitter (~5–15 min) and Kaggle cold-start/generation time (~10–20 min) before the ~09:00 IST publish window.

---

## 4. Chosen Architecture & Daily Pipeline

```
[Pinterest Sync Workflow / Weekly or On-New-Pin]
   ├─► Fetch new pins from User's Pinterest Board (API v5) + `assets/inspirations/`
   ├─► Vision LLM (`Gemini` multimodal): isolate single-slide anatomy (strip collage frames),
   │   extract layout geometry, spacing, font hierarchy, card/badge/grid rules
   ├─► Compile polarity-agnostic HTML/CSS template using semantic CSS tokens
   └─► Automated Playwright QA (test Light + Dark renders: overflow, contrast, min font)
       └─► Promote passing templates to `templates/verified/` (seeded with 4 initial styles)

[Daily GitHub Actions Cron: 02:45 UTC / 08:15 IST]
   │
   ├─► 1. Token & Cadence Gate
   │      • Check LinkedIn token expiry (open GitHub Issue alert if ≤ 10 days left)
   │      • Determine post mode: TRENDING_BREAKDOWN (Tue/Thu) vs EVERGREEN_DEEP_DIVE (other 5 days)
   │      • Select active template from `templates/verified/` (rotates across verified pool)
   │
   ├─► 2. Topic Miner, Grounding & Reach Scorer (`src/topics/`)
   │      • Fetch Hacker News, GitHub Trending, Dev.to & official tech RSS
   │      • If TRENDING_BREAKDOWN: fetch & extract actual GitHub README / article text (`httpx` + reader)
   │        to ground LLM in real APIs/facts; deduplicate by canonical URL & project slug
   │      • If EVERGREEN_DEEP_DIVE: cluster demand signals, pick non-repeating SWE concept
   │        (semantic 30-day topic-cluster deduplication vs `data/history.json`)
   │      • Score candidates via trend velocity + `benchmarks/swipe_file.json` + own analytics weights
   │      • Classify into 1 of 5 Full-Stack pillars → assign Topic Color Palette & Mood
   │
   ├─► 3. Carousel Script & FLUX Prompt Generator (`src/content/`)
   │      • LLM (Gemini API free tier default, configurable OpenAI-compatible)
   │      • Outputs strict JSON:
   │        - `caption`: hook (<180 chars before fold) + concise takeaway + question + optional source URL
   │        - `slides` (6–8 slides): Cover Hook → Story/Code/Architecture slides → Author CTA
   │        - `flux_prompts` (1–3 clean, text-free focal art prompts matching today's mood/palette)
   │
   ├─► 4. On-Demand GPU Burst (`kaggle_worker/` via `kaggle kernels push`)
   │      • Write `prompts.json` into `kaggle_worker/` and trigger `kaggle kernels push`
   │      • Kaggle T4 runs `FLUX.1 [schnell]` NF4 (4 steps, CPU offload), saves PNGs & auto-shuts down
   │      • GitHub Actions polls `kaggle kernels status` (max 22m) & pulls via `kaggle kernels output`
   │      • Fallback: if Kaggle fails/times out, procedural SVG/CSS atmospheric visuals render cleanly
   │
   ├─► 5. Carousel Slide Composition & Visual QA (`src/renderer/`)
   │      • Playwright renders verified HTML/CSS template + Topic CSS tokens + FLUX PNGs + Shiki/Prism code
   │      • Exports `slide_01.png`..`slide_0N.png` (`1080×1350`) + `carousel.pdf`
   │      • Verifies zero text clipping/overflow & valid contrast via Playwright DOM bounds checks
   │
   └─► 6. Publish & Archive (`src/publisher/`)
          • Upload PNGs (`POST /rest/images?action=initializeUpload` + `PUT`)
          • Publish via `POST /rest/posts` (`multiImage`, `w_member_social`)
          • Upload `carousel.pdf` + PNGs to GitHub Release `archive-YYYY-MM`
          • Commit updated `data/history.json` (`[skip ci]`)
```

---

## 5. Design Details Decided

### 5.1 Zero-Hallucination Pixel-Extracted Color Palettes & Cross-Pin Mixing
- **No AI-Invented Colors:** Color palettes are **never** generated or guessed by an LLM. Every palette is extracted deterministically from a real **Pinterest inspiration pin image** using pixel quantization/clustering (`src/templates/palette_extractor.py`):
  - Dominant canvas/surface colors, card container colors, and high-saturation accent swatches are sampled directly from the inspiration pin's pixels (`source_pin_id` + `extracted_swatches` recorded on every `PaletteSpec`).
  - Luminance automatically classifies `light` vs `dark` polarity and validates WCAG AA (`>= 4.5:1`) contrast for text ink and matching Pygments code theme.
- **Cross-Pin Layout + Palette Composition:** Any run can take **Layout Blueprint from Pinterest Pin A** and **Pixel Color Palette from Pinterest Pin B** (matched to today's Full-Stack sub-topic), preserving Pin A's exact structure, alignment, and typography scale while adopting Pin B's real color mood.
- **Side-by-Side Comparison Deliverable:** Every generation outputs `comparison_sheet.png` + `comparison_report.json` placing **Pin A (Layout Ref)**, **Pin B (Palette Ref + Swatches)**, and **Generated Slides** side by side with automated swatch fidelity verification.

### 5.2 Dynamic Template Selection Policy
- **Weekly default / reach-weighted pool:** Active verified templates sit in `templates/verified/` (populated automatically from the Pinterest board compiler + 4 initial seeded templates).
- By default, the selector rotates through verified templates week-by-week (or every *N* days configurable in `config/schedule.yaml`), preventing identical back-to-back monotony while maintaining consistent visual identity and clean A/B analytics per layout.

### 5.3 Source Grounding & Attribution for Trending Breakdowns
- On **Trending Breakdown** days (Tue/Thu), `src/topics/extractor.py` retrieves the target page/GitHub README (stripped cleanly to plain Markdown/text, capped at token budget) before LLM generation so version numbers, API names, and benchmarks match reality.
- Source URL attribution is appended cleanly at the bottom of the LinkedIn caption (and referenced on the final CTA slide) to credit original authors without needing extra comment API scopes.

### 5.4 Developer & Auth Tooling
- `config/brand.yaml`: Author name, role title, LinkedIn handle, avatar image, CTA phrasing.
- `scripts/linkedin_oauth.py`: Local OAuth helper (`http://localhost:8765/callback`) for initial setup and 60-day renewal.
- `scripts/pinterest_oauth.py`: Optional helper for Pinterest API v5 board sync tokens.
- `python -m carousel_engine ingest-pin <image_or_url>`: Local/CI command to compile and visual-QA new Pinterest designs on demand.
- `--dry-run` and `--skip-kaggle` flags for fast local testing without posting to LinkedIn or consuming GPU minutes.

---

## 6. Builder Calls Made (For Quick Review)
- **Archival storage:** Stored `carousel.pdf` and rendered PNGs on monthly **GitHub Releases (`archive-YYYY-MM`)** via built-in `GITHUB_TOKEN` instead of committing binaries to git (avoids repo bloat) or using 90-day-expiring Actions artifacts.
- **Pinterest ingestion path:** Used **official Pinterest API v5 (`boards:read`, `pins:read`)** on the user's own board + `assets/inspirations/` folder fallback instead of bypassing Pinterest search login/bot walls.
- **Vision template verification gate:** New Pinterest-compiled templates pass automated Playwright light/dark overflow & contrast QA into `templates/verified/` rather than running unvalidated HTML straight into live auto-publishing.
- **Source attribution placement:** Trending breakdown links go cleanly at the bottom of the post caption (avoids additional comment-API edge cases under self-serve tokens).
- **Token expiry alerting:** Proactive GitHub Issue + workflow warning opened automatically 10 days before the 60-day LinkedIn token expires (requires zero extra notification credentials).

---

## 7. What's Left to the Builder
- Specific public RSS/JSON feed URLs and ranking weights in `config/sources.yaml`.
- Exact bundled font stack (`.woff2` geometric sans + monospace code fonts) and syntax highlighting library (e.g. Pygments/Shiki) inside the Playwright renderer.
- Exact Vision LLM prompt structure and layout JSON schema inside `src/templates/compiler.py`.
- Kaggle notebook dependency install/caching strategy for fast T4 startup.
- Comprehensive pytest suite (topic scoring, article grounding/truncation, semantic deduplication, Playwright overflow assertions, and mocked LinkedIn/Pinterest/Kaggle API contracts).
