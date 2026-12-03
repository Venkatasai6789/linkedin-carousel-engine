# Automated LinkedIn Trend-to-Auto-Post Engine (Milestone 2) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build and verify an automated 7-day LinkedIn trend scraping, copywriting, hybrid visual/carousel assembly, hard QA-gated Official LinkedIn REST API publishing, and 24/7 GitHub Actions scheduled pipeline integrated into `carousel-engine`.

**Architecture:** Extends `src/carousel_engine/` cleanly with three modular subpackages — `trends/` (resilient async/HTTP feed scraper across Dev, AI, Full-Stack & Cybersecurity feeds + 3-gate vetting + live URL/FACTS verification), `linkedin/` (Official REST API `/rest/posts`, `/rest/documents` PDF upload, OpenID `personUrn` lookup, OAuth 2.0 helper, first-comment poster, 7-day slot planner, LinkedIn-specific copywriter, hard fail-safe QA gate, and idempotent `published_history.json` ledger), and `config/` + `.agents/skills/` (15 curated `social-media-skills` + brand/voice/curriculum/schedule configs) — orchestrated by `.github/workflows/daily-linkedin-autopost.yml` at `09:00 AM IST` daily.

**Tech Stack:** Python 3.13, `uv`, Pydantic v2, `httpx`, Pillow, `google-genai`, Typer, PyYAML, `xml.etree.ElementTree`, `pytest`, `respx`, GitHub Actions (`cron: '30 3 * * *'`).

**Target Project Directory:** `C:\Users\pvenk\.gemini\antigravity\scratch\linkedin-carousel-engine`

**Spec:** `C:\Users\pvenk\.gemini\antigravity\brain\e44d1441-5eef-4f0e-b858-d7b3c2bc49cd\2026-12-04-linkedin-autoposter-design.md`

## Global Constraints
- Weekly 7-day cadence in `Asia/Kolkata` (`IST`): `Mon`/`Wed`/`Fri` = Rich Trend posts (AI, Dev Tools, Full-Stack SWE, Cybersecurity); `Tue`/`Thu`/`Sat` = Teaching Knowledge `1080×1350` 4:5 PDF Carousels; `Sunday` = Experimental Day rotating `tool_showdown`, `teardown_case_study`, and `contrarian_take`.
- Maximum `1` LinkedIn post per `IST` calendar day; enforced idempotently via `data/published_history.json`.
- Zero external URLs inside main `post_body` (protects LinkedIn feed distribution); verified primary-source links belong strictly in `first_comment`.
- Mobile `"…see more"` opening hook line MUST be `<= 145` characters, `post_body` within `200..3000` chars, hashtags `<= 5`, zero cliché engagement bait.
- Hard fail-safe before publish: if ANY FACTS URL verification, schema check, or Visual QA / PDF check fails, raise `PublishGateError` cleanly and abort (never auto-publish degraded or unverified content).
- Never bypass paywalls, CAPTCHAs, or LinkedIn authentication checks; use only documented public RSS/JSON feeds and LinkedIn Official OAuth 2.0 REST API (`w_member_social`, `openid`, `profile`).
- Activate ONLY the 15 curated LinkedIn/Trend/Calendar/Writer skills in `.agents/skills/`; keep full clone isolated inside `vendor/social-media-skills/`.

## Review Focus
1. **Expired 60-day `LINKEDIN_ACCESS_TOKEN` (`401`/`403`) or invalid URN response:** Client must raise `LinkedInAuthError` cleanly with `carousel-engine linkedin-auth` guidance and leave `data/published_history.json` untouched (pinned in Task 5).
2. **Duplicate cron firing or manual re-run on the same IST day:** Planner/publisher idempotency guard must detect same-day entry in `data/published_history.json` and skip safely unless `--force` is set (pinned in Task 4 & Task 5).
3. **Upstream feed outage or malformed XML/JSON (e.g., NVD 429 or RSS parse error):** Multi-source trend scraper must isolate per-source exceptions, continue collecting healthy feeds, and raise `TrendScrapingError` only when zero vetted candidates survive (pinned in Task 2).
4. **LLM leaking raw URLs into `post_body` or outputting dead/unverified links in `first_comment`:** Pre-publish `qa_gate.py` must reject body URLs, oversized hooks/bodies, bait phrases, or non-2xx/3xx source links cleanly via HTTP HEAD/GET check (pinned in Task 4).
5. **LinkedIn Document Upload (`/rest/documents`) asset status processing delay or failure before `/rest/posts`:** Client must initialize upload, upload PDF bytes, validate upload status, and abort cleanly before posting if document asset upload fails (pinned in Task 5).

---

### File Map
- `.agents/skills/` — Copy 15 curated skills from `vendor/social-media-skills/skills/` + add `.agents/skills/linkedin-autopost-pipeline/SKILL.md`.
- `config/brand_profile.md` & `config/voice.md` — Grounded personal brand positioning, audience, and anti-cringe voice rules derived from `config/brand.yaml`.
- `config/linkedin_schedule.yaml` — 7-day slot rules (`Mon..Sun`), `Asia/Kolkata` timezone, `09:00` schedule metadata, experimental format rotation.
- `config/curriculum.yaml` — Evergreen Full-Stack, AI, SWE, and Cybersecurity 4:5 carousel curriculum bank for `Tue`/`Thu`/`Sat` teaching slots.
- `src/carousel_engine/models.py` — Extend with Pydantic v2 models: `DaySlotKind`, `ExperimentalFormat`, `TrendSourceKind`, `TrendCandidate`, `LinkedInPostDraft`, `WeeklyPostPlan`, `PublishRecord`, `PublishResult`.
- `src/carousel_engine/trends/__init__.py`
- `src/carousel_engine/trends/sources.py` — Multi-source live collector (Hacker News, GitHub Trending/Search, Hugging Face Daily Papers, Dev.to, ArXiv RSS, CISA KEV, NVD CVEs, BleepingComputer RSS, official engineering blogs).
- `src/carousel_engine/trends/vetter.py` — 3-Gate `FIT`/`SAFETY`/`TIMING` filter, domain classifier (`AI`, `Full-Stack`, `SWE`, `Cybersecurity`), primary-source URL liveness verification, deduplication.
- `src/carousel_engine/linkedin/__init__.py`
- `src/carousel_engine/linkedin/planner.py` — 7-day IST scheduler, history deduplicator (`data/published_history.json`), curriculum/trend slot assignment.
- `src/carousel_engine/linkedin/writer.py` — `LinkedInCopyBackend`, `GeminiLinkedInCopyBackend`, offline deterministic builder enforcing sub-145-char hook, whitespace dwell layout, first-comment links, and loaded skill rules.
- `src/carousel_engine/linkedin/qa_gate.py` — Hard pre-publish FACTS + Copy + Visual/PDF gate (`PublishGateError`).
- `src/carousel_engine/linkedin/oauth.py` — LinkedIn OAuth 2.0 URL builder, PKCE/code exchange (`w_member_social openid profile`), local callback server.
- `src/carousel_engine/linkedin/client.py` — Official LinkedIn REST Client (`get_member_urn`, `upload_document_pdf`, `upload_image`, `create_post`, `create_first_comment`, `publish_bundle`).
- `src/carousel_engine/cli.py` — Add `scrape-trends`, `plan-week`, `linkedin-auth`, `linkedin-autopost` subcommands.
- `.github/workflows/ci.yml` — Pytest quality gate workflow.
- `.github/workflows/daily-linkedin-autopost.yml` — Scheduled `03:30 UTC` (`09:00 AM IST`) workflow with history commit + fail-safe abort.

---

### Task 1: Activate Curated Social Skills, Brand Foundation Configs, & Milestone 2 Domain Models

**Files:**
- Copy into `.agents/skills/`: 15 curated skill directories from `vendor/social-media-skills/skills/`
- Create: `config/brand_profile.md`, `config/voice.md`, `config/linkedin_schedule.yaml`, `config/curriculum.yaml`
- Modify: `src/carousel_engine/models.py`
- Test: `tests/test_linkedin_models_and_schedule.py`

**Interfaces:**
- Produces in `carousel_engine.models`: `DaySlotKind`, `ExperimentalFormat`, `TrendCandidate`, `LinkedInPostDraft`, `WeeklyScheduleSlot`, `PublishRecord`, `PublishResult`

- [ ] **Step 1: Write failing schema tests (`tests/test_linkedin_models_and_schedule.py`)**

Assert `TrendCandidate` validates non-empty URLs/source metadata; `LinkedInPostDraft` enforces hook `<= 145` chars on first line and rejects `http://`/`https://` URLs inside `post_body`; `WeeklyScheduleSlot` validates `3` `rich_trend` + `3` `knowledge_carousel` + `1` `experimental` Sunday slot across `Mon..Sun`.

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_linkedin_models_and_schedule.py -v`
Expected: FAIL (`ImportError`)

- [ ] **Step 3: Copy the 15 curated skills from `vendor/social-media-skills/skills/`, author brand/schedule configs, and extend `models.py`**

Implement Pydantic v2 models in `src/carousel_engine/models.py`, seed `config/brand_profile.md`, `config/voice.md`, `config/linkedin_schedule.yaml` (`Asia/Kolkata`, `09:00`), and `config/curriculum.yaml` (cover AI engineering, Full-Stack, backend systems, and Cybersecurity topics), and copy the 15 curated skills cleanly into `.agents/skills/`.

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/test_linkedin_models_and_schedule.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add .agents/skills/ config/ src/carousel_engine/models.py tests/test_linkedin_models_and_schedule.py
git commit -m "feat: activate curated LinkedIn/trend skills, brand configs, and scheduling schemas"
```

---

### Task 2: Live Multi-Source Trend Scraper & 3-Gate Vetter (`trends/sources.py`, `trends/vetter.py`)

**Files:**
- Create: `src/carousel_engine/trends/__init__.py`
- Create: `src/carousel_engine/trends/sources.py`
- Create: `src/carousel_engine/trends/vetter.py`
- Test: `tests/test_trends_scraper_and_vetter.py`

**Interfaces:**
- Consumes: `TrendCandidate`, `PillarId` from `carousel_engine.models`
- Produces: `TrendScrapingError`, `fetch_all_trends(...) -> list[TrendCandidate]`, `vet_and_rank_trends(candidates, seen_urls, verify_links=True, ...) -> list[TrendCandidate]`

- [ ] **Step 1: Write failing tests covering HN, Hugging Face, GitHub, ArXiv, CISA KEV, NVD, RSS fallback, and SAFETY/TIMING gates**

Write `tests/test_trends_scraper_and_vetter.py` using `respx` mocks *(covering Review Focus #3: partial feed timeout degrades safely while filtering out tragedies/divisive clickbait/stale URLs and preserving CISA/NVD Cybersecurity + Dev/AI trends)*.

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_trends_scraper_and_vetter.py -v`
Expected: FAIL (`ModuleNotFoundError`)

- [ ] **Step 3: Implement `trends/sources.py` and `trends/vetter.py`**

Implement resilient per-feed JSON/RSS parsers (`timeout=15s`, zero anti-bot bypasses), 3-gate scoring (`FIT` domain keywords, `SAFETY` blocklist filter, `TIMING` recency decay), URL deduplication, and `verify_primary_url()` check.

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/test_trends_scraper_and_vetter.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/carousel_engine/trends/ tests/test_trends_scraper_and_vetter.py
git commit -m "feat: add multi-source Dev/AI/Cybersecurity trend scraper and 3-gate vetter"
```

---

### Task 3: 7-Day Mix Planner & LinkedIn Dwell-Optimized Copywriter (`linkedin/planner.py`, `linkedin/writer.py`)

**Files:**
- Create: `src/carousel_engine/linkedin/__init__.py`
- Create: `src/carousel_engine/linkedin/planner.py`
- Create: `src/carousel_engine/linkedin/writer.py`
- Test: `tests/test_linkedin_planner_and_writer.py`

**Interfaces:**
- Consumes: `TrendCandidate`, `LinkedInPostDraft`, `WeeklyScheduleSlot`, `DaySlotKind`, `ExperimentalFormat`
- Produces: `resolve_day_slot(...)`, `build_weekly_plan(...)`, `LinkedInCopyBackend`, `GeminiLinkedInCopyBackend`, `generate_linkedin_post(...)`

- [ ] **Step 1: Write failing tests for 3+3+1 schedule resolution, Sunday experimental rotation, and LinkedIn copy rules**

Write `tests/test_linkedin_planner_and_writer.py` verifying Mon/Wed/Fri map to `rich_trend`, Tue/Thu/Sat map to `knowledge_carousel`, Sundays rotate through `tool_showdown` -> `teardown_case_study` -> `contrarian_take`, and generated posts have sub-145-char hooks, zero links in `post_body`, and primary-source links cleanly in `first_comment`.

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_linkedin_planner_and_writer.py -v`
Expected: FAIL

- [ ] **Step 3: Implement `linkedin/planner.py` and `linkedin/writer.py`**

Load `config/brand_profile.md`, `config/voice.md`, and curated `linkedin-post-writer`/`hook-writer` rules into `GeminiLinkedInCopyBackend` (plus deterministic offline builder for CI/offline verification).

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/test_linkedin_planner_and_writer.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/carousel_engine/linkedin/__init__.py src/carousel_engine/linkedin/planner.py src/carousel_engine/linkedin/writer.py tests/test_linkedin_planner_and_writer.py
git commit -m "feat: add 7-day hybrid mix planner and LinkedIn dwell copywriter"
```

---

### Task 4: Hard Pre-Publish FACTS + QA Gate & History Idempotency Ledger (`linkedin/qa_gate.py`)

**Files:**
- Create: `src/carousel_engine/linkedin/qa_gate.py`
- Test: `tests/test_linkedin_qa_gate.py`

**Interfaces:**
- Consumes: `LinkedInPostDraft`, `PublishRecord`
- Produces: `PublishGateError`, `DuplicateDayPublishError`, `verify_publish_readiness(...)`, `load_publish_history(...)`, `record_published_post(...)`

- [ ] **Step 1: Write failing tests covering body-URL rejection, dead citation rejection, invalid PDF carousel check, and same-day IST duplicate prevention**

Write `tests/test_linkedin_qa_gate.py` *(covering Review Focus #2 & #4)*.

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_linkedin_qa_gate.py -v`
Expected: FAIL

- [ ] **Step 3: Implement `linkedin/qa_gate.py`**

Implement strict URL regex check on `post_body`, hook length check, live `httpx` check (`status_code < 400`) on `first_comment` source URLs, PDF page-count/image-dimension check when `asset_path` is set, and atomic `data/published_history.json` locking by `Asia/Kolkata` date (`YYYY-MM-DD`).

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/test_linkedin_qa_gate.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/carousel_engine/linkedin/qa_gate.py tests/test_linkedin_qa_gate.py
git commit -m "feat: add hard FACTS/QA pre-publish gate and daily IST idempotency ledger"
```

---

### Task 5: LinkedIn Official REST API Client, Document/Image Uploader, First-Comment & OAuth Helper

**Files:**
- Create: `src/carousel_engine/linkedin/oauth.py`
- Create: `src/carousel_engine/linkedin/client.py`
- Test: `tests/test_linkedin_client.py`

**Interfaces:**
- Consumes: `LinkedInPostDraft`, `PublishResult`
- Produces: `LinkedInAPIError`, `LinkedInAuthError`, `build_linkedin_auth_url(...)`, `exchange_linkedin_code(...)`, `LinkedInClient(access_token, ...)` with `.get_member_urn()`, `.upload_document_pdf(...)`, `.upload_image(...)`, `.create_post(...)`, `.create_first_comment(...)`, `.publish_bundle(...)`

- [ ] **Step 1: Write failing `respx` HTTP contract tests for `/v2/userinfo`, `/rest/documents?action=initializeUpload`, `/rest/posts`, `/rest/socialActions/{urn}/comments`, and `401`/`403` auth errors**

Write `tests/test_linkedin_client.py` *(covering Review Focus #1 & #5)*.

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_linkedin_client.py -v`
Expected: FAIL

- [ ] **Step 3: Implement `linkedin/oauth.py` and `linkedin/client.py`**

Implement OpenID `userinfo` -> `urn:li:person:<id>`, LinkedIn REST API headers (`LinkedIn-Version`, `X-Restli-Protocol-Version: 2.0.0`), multi-step document/image PUT upload + status check, post creation, and automatic first-comment publishing.

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/test_linkedin_client.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/carousel_engine/linkedin/oauth.py src/carousel_engine/linkedin/client.py tests/test_linkedin_client.py
git commit -m "feat: add LinkedIn Official REST API client, OAuth helper, and first-comment publisher"
```

---

### Task 6: CLI End-to-End Wiring (`scrape-trends`, `plan-week`, `linkedin-auth`, `linkedin-autopost`), Orchestrator Skill & GitHub Actions 24/7 Cron

**Files:**
- Modify: `src/carousel_engine/cli.py`
- Create: `.agents/skills/linkedin-autopost-pipeline/SKILL.md`
- Create: `.github/workflows/ci.yml`
- Create: `.github/workflows/daily-linkedin-autopost.yml`
- Test: `tests/test_autopost_cli.py`

**Interfaces:**
- CLI subcommands: `scrape-trends`, `plan-week`, `linkedin-auth`, `linkedin-autopost` (`--dry-run`, `--offline`, `--date`, `--force`)

- [ ] **Step 1: Write failing CLI end-to-end tests (`tests/test_autopost_cli.py`)**

Test full `scrape-trends -> plan-week -> linkedin-autopost --dry-run --offline` pipeline AND assert QA failure aborts before HTTP post.

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_autopost_cli.py -v`
Expected: FAIL

- [ ] **Step 3: Wire CLI subcommands, author `.agents/skills/linkedin-autopost-pipeline/SKILL.md`, and add GitHub Actions workflows**

Ensure `daily-linkedin-autopost.yml` runs on `cron: '30 3 * * *'` (`09:00 AM IST`) + `workflow_dispatch`, uses `uv sync`, runs `pytest`, executes `linkedin-autopost`, fails fast if QA blocks, and commits updated `data/published_history.json` cleanly when published.

- [ ] **Step 4: Run full verification suite (`uv run pytest -v`)**

Run: `uv run pytest -v`
Expected: ALL tests pass with zero warnings/skips.

- [ ] **Step 5: Commit**

```bash
git add src/carousel_engine/cli.py .agents/skills/linkedin-autopost-pipeline/ .github/workflows/ tests/test_autopost_cli.py
git commit -m "feat: wire LinkedIn auto-post CLI commands and 24/7 GitHub Actions IST cron"
```
