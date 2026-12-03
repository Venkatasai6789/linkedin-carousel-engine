# LinkedIn Carousel Engine

Pinterest-inspired automated LinkedIn carousel design and 3-input multimodal generation engine (Milestone 1).

## Organized Project Structure

- `assets/inspirations_hires/` — Full-resolution (`>= 700x700`) portrait Pinterest inspiration pins acquired via direct HTTP / Chromium DOM (`scrape-pins`, `download-pin`, never blurry screenshots).
- `carousels/postgres-connection-pooling/` — Self-contained completed Milestone 1 deliverable package:
  - `showcase.html` — Interactive standalone visual subpage (`refs` + all 6 slides + comparison sheet)
  - `carousel.pdf` — LinkedIn-ready `1080x1350` (`4:5`) 6-slide document PDF
  - `comparison_sheet.png` & `comparison_report.json` — Visual & pixel-swatch comparison (`100%` palette match)
  - `refs/` — Isolated Layout Ref (`896x1120`), Canny map, Palette Ref, `layout_spec.json`, `palette_spec.json`, `refs_manifest.json`
  - `prompts/` — Engineered 3-input briefs (`flux_job.json`, `gemini_manifest.json`)
  - `slides/` — Final rendered `1080x1350` PNG slides (`slide_01.png`–`slide_06.png`)
- `.agents/skills/` — Workspace agent skills (`pinterest-inspiration-research`, `gemini-antigravity-carousel`, `flux-carousel-prompt-engineer`, `flux-kaggle-carousel-pipeline`)
- `src/carousel_engine/` — Core Python package & Typer CLI (`scrape-pins`, `download-pin`, `extract-references`, `engineer-prompts`, `generate-gemini`, `antigravity-automate`, `generate-belt`, `compare-outputs`)
- `kaggle_flux_worker/` — Kaggle T4 GPU worker scripts (`FLUX.2-klein-base-4b` & `FLUX.2-klein-4b`)
- `tests/` — Pytest suite covering Pinterest acquisition, pixel extraction, 3-input prompt engineering, runners, QA, and comparison sheets

## Quick Commands

```powershell
# 1. Scrape full-res single-card portrait Pinterest inspirations
uv run carousel-engine scrape-pins --query "minimalist tech carousel cover slide design" --out-dir assets/inspirations_hires

# 2. Extract pixel-measured layout & zero-hallucination color palette
uv run carousel-engine extract-references --layout-pin-path assets/inspirations_hires/pin_search_a8b6b9456968.jpg --palette-pin-path assets/inspirations_hires/pin_search_ad9d66b8545f.jpg --pillar backend --out-dir output/flux_refs_hires --offline

# 3. Engineer skill-grounded 3-input prompts & generate via Gemini / Antigravity
uv run carousel-engine engineer-prompts --topic "PostgreSQL Connection Pooling" --refs-dir output/flux_refs_hires --offline
uv run carousel-engine generate-gemini --flux-job output/flux_refs_hires/flux_job.json --skills-dir .agents/skills --out-dir output/gemini_run

# 4. Run full verification suite
uv run pytest -v
```
