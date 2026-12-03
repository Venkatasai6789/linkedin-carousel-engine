---
name: linkedin-autopost-pipeline
description: Orchestrates live AI/Full-Stack/Cybersecurity trend scraping, 7-day cadence planning, dwell-optimized copywriting, Gemini 3-input 4:5 visuals, hard FACTS verification, and official LinkedIn REST API publishing on an Asia/Kolkata (09:00 AM IST) schedule.
---

# LinkedIn Auto-Post Pipeline Orchestrator

## Weekly Editorial Cadence (`Asia/Kolkata`, `09:00 AM IST`)
- **Monday / Wednesday / Friday (`rich_trend`):** Live news scraped from Hacker News, Hugging Face Daily Papers, GitHub Search, Dev.to, CISA KEV, The Hacker News, BleepingComputer, Cloudflare Blog, ArXiv AI, and TechCrunch AI -> vetted through `FIT` (boundary-matched keywords), `SAFETY` (brand-safe filter), `TIMING` (<= 30-day recency window), and `FACTS` live HTTP reachability (`single_visual_post`).
- **Tuesday / Thursday / Saturday (`knowledge_carousel`):** High-save 4:5 (`1080x1350`) multi-slide PDF carousels sourced from `config/curriculum.yaml` (`pdf_carousel`).
- **Sunday (`experimental`):** Rotates weekly across `tool_showdown`, `teardown_case_study`, and `contrarian_take`.

## Non-Negotiable Safety & Reach Rules
1. **Zero Body URLs:** Never emit `http://` or `https://` in `post_body` or `hook_line`. Route verified primary citations exclusively to `first_comment` via `/rest/socialActions/{postUrn}/comments`.
2. **Mobile Hook Cutoff:** Keep line 1 <= 140 characters (`<= 145` hard maximum) with practitioner-focused framing so specialized topics travel broadly.
3. **FACTS Discipline:** Every trend URL and first-comment link must pass live HTTP checks (`< 400`). Never fabricate studies, benchmarks, or statistics.
4. **3-Input Gemini Visual Engine:** Generate `rich_trend` (`slide_01.png` cover) and `knowledge_carousel` (6-slide `carousel.pdf`) visuals exclusively through the Gemini Multimodal 3-Input Engine (`carousels/postgres-connection-pooling/refs/layout_ref_4x5.png` + `palette_ref.jpg` + skill-loaded prompts via `gemini-nano-banana-2.1`), never the legacy HTML/SVG box-diagram template.
5. **Fail-Safe Abort:** Any QA failure (URL in body, dead citation, unreadable/single-page carousel PDF, undersized PNG, missing 3-input refs, or duplicate `Asia/Kolkata` date in `data/published_history.json`) aborts before any LinkedIn API write.

## End-to-End CLI Workflow
```bash
# 1. Scrape & vet live trends
uv run carousel-engine scrape-trends --out-file output/trends_latest.json

# 2. Preview 7-day cadence
uv run carousel-engine plan-week --trends-file output/trends_latest.json --out-file output/weekly_plan.json

# 3. Safe end-to-end dry run (generates copy + 1080x1350 PDF/PNG + runs Playwright & FACTS QA)
uv run carousel-engine linkedin-autopost --dry-run

# 4. Live automated publish (runs via GitHub Actions cron: '30 3 * * *' == 09:00 AM IST)
uv run carousel-engine linkedin-autopost
```

## Activated External Playbooks (15 Skills in `.agents/skills/`)
- **Research & Trends:** `audience-research`, `content-research-and-sourcing`, `data-and-original-research`, `trend-jacking`, `viral-reverse-engineering`
- **Strategy & Calendar:** `content-pillars`, `content-calendar`, `batch-content-plan`, `linkedin-growth`
- **Brand, Voice & Copy:** `brand-profile`, `voice-builder`, `hook-writer`, `linkedin-post-writer`, `carousel-writer`, `educational-content-and-how-to`
