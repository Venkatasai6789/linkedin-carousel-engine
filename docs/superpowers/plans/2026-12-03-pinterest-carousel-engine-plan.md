# Pinterest-Driven Carousel Design Engine (Milestone 1) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use subagent-driven implementation (each task implemented + verified by fresh reviewer) task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build and verify the Pinterest-to-Carousel design engine that syncs pins via Pinterest API v5 (or local inspirations), extracts layout blueprints from Pin A and real pixel color palettes from Pin B (zero AI color hallucination), compiles polarity-agnostic HTML/CSS templates, renders QA-verified `1080×1350` PNGs + `carousel.pdf`, and outputs a visual side-by-side comparison sheet (`comparison_sheet.png`) + fidelity report (`comparison_report.json`).

**Architecture:** Python 3.13 CLI (`uv`-managed) organized into four focused modules: `pinterest` (API v5 board sync + OAuth + local folder ingestion), `templates` (Pillow pixel palette extractor + Vision-LLM single-slide layout extractor + Jinja2 CSS-tokenized HTML/CSS compiler), `renderer` (Playwright Headless Chromium `1080×1350` PNG/PDF exporter + Pygments highlighter + DOM overflow Visual QA + side-by-side comparison sheet), and `content` (Full-Stack topic pillar classifier + structured 6–8 slide script generator). Phase 2 modules (Kaggle FLUX.1 burst GPU and LinkedIn API auto-publishing) remain deferred until Milestone 1 visuals pass inspection.

**Tech Stack:** Python 3.13, `uv`, Pydantic v2, `httpx`, `google-genai`, Jinja2, Playwright (Chromium), Pygments, Pillow, PyYAML, Typer, `pytest`, `respx`.

**Target Project Directory:** `C:\Users\pvenk\.gemini\antigravity\scratch\linkedin-carousel-engine`

**Spec:** [2026-12-03-linkedin-carousel-design.md](file:///C:/Users/pvenk/.gemini/antigravity/brain/e44d1441-5eef-4f0e-b858-d7b3c2bc49cd/2026-12-03-linkedin-carousel-design.md)

## Global Constraints
- Target carousel slide canvas is strictly `1080×1350` pixels (`4:5` vertical ratio), exported both as individual PNG files (`slide_01.png`..`slide_0N.png`) and multi-page `carousel.pdf`.
- Carousel deck length is `6` to `8` slides (`Cover` → `Body/Code/Diagram` slides → `Author CTA`).
- Color palettes MUST NEVER be hallucinated or invented by an LLM; every `PaletteSpec` MUST record `source_pin_id` and `extracted_swatches` derived directly from a Pinterest inspiration image's pixels.
- Layout structure comes strictly from the layout reference pin (`LayoutBlueprint`); cross-pin composition applies Layout Pin A + Color Palette Pin B cleanly.
- Every active topic palette MUST pass WCAG AA contrast (`>= 4.5:1`) for `--text-primary` on `--bg-canvas` and `--bg-card` and pair matching light/dark Pygments syntax themes.
- Every generation MUST output `comparison_sheet.png` and `comparison_report.json` comparing Layout Pin A, Palette Pin B, and generated slides side by side.
- Templates MUST pass Playwright Visual QA (light + dark test renders with zero overflow) before promotion into `templates/verified/`.

## Review Focus
1. **Multi-card Pinterest collage screenshots (e.g., 3×2 grid banners with `"LinkedIn Carousel Post Template"` marketing text):** Vision analyzer must isolate the single-slide card structure and reject or strip collage chrome rather than replicating a 6-card grid inside one slide (pinned in Task 3).
2. **Noisy/non-uniform pixels when extracting color palettes from real Pinterest pins (e.g., white browser margins, shadows, tiny accent dots):** Palette extractor must ignore pure border white/noise or sample the card interior cleanly and preserve exact vibrant accent swatches rather than muddying them via naive global averaging (pinned in Task 3).
3. **Oversized titles or long code blocks overflowing `1080×1350` bounds:** Visual QA must detect `scrollHeight > clientHeight` or `scrollWidth > clientWidth` inside Playwright and fail verification instead of clipping copy silently (pinned in Task 5).
4. **Expired Pinterest OAuth tokens (`401`), restricted Trial access (`403`), or pins without usable image URLs:** Pinterest client must raise explicit actionable errors on auth failure and skip media-less pins cleanly without writing 0-byte images (pinned in Task 2).
5. **Markdown-fenced or malformed JSON from Vision/Content LLMs:** Parsers must strip ` ```json ` fences, validate with Pydantic, and raise `BlueprintParseError` / `DeckGenerationError` rather than silently rendering partial templates (pinned in Task 3 & Task 6).

---

### File Map
- `pyproject.toml` — Project metadata, dependencies, `pytest` config, CLI script entrypoint (`carousel-engine`).
- `config/topic_palettes.yaml` — Mapping from the 5 Full-Stack pillars (`frontend`, `backend`, `system_design`, `ai_engineering`, `engineering_craft`) to Pinterest-extracted `PaletteSpec` entries (or pin IDs to auto-extract from).
- `config/brand.yaml` — Personal brand fields (`author_name`, `author_title`, `linkedin_handle`, `cta_text`, `avatar_path`).
- `src/carousel_engine/models.py` — Pydantic domain models (`PinAsset`, `PaletteSpec`, `LayoutBlueprint`, `SlideContent`, `CarouselDeck`, `VisualQAReport`, `TemplateEntry`, `ComparisonReport`, `BrandConfig`).
- `src/carousel_engine/config.py` — YAML config loaders, WCAG `contrast_ratio()`, and `resolve_palette()`.
- `src/carousel_engine/pinterest/client.py` — Pinterest API v5 `PinterestClient` + `sync_local_inspirations()` + `pins_index.json` tracking.
- `src/carousel_engine/pinterest/oauth.py` — Pinterest OAuth 2.0 URL builder, token exchange, and local callback server (`127.0.0.1:8765/callback`).
- `src/carousel_engine/templates/palette_extractor.py` — Deterministic Pillow pixel-quantization color palette extractor (`extract_palette_from_pin`) assigning canvas, surface, card, accent, border, polarity, and WCAG-verified ink colors directly from Pinterest pin pixels.
- `src/carousel_engine/templates/analyzer.py` — `VisionProvider` protocol, `GeminiVisionBackend`, `OfflineFallbackVisionBackend`, and `analyze_pin_to_blueprint()`.
- `src/carousel_engine/templates/compiler.py` — `compile_blueprint_to_template()`, polarity-aware CSS base stylesheet, `render_deck_html()`, and `templates/verified/registry.json` manager.
- `src/carousel_engine/renderer/slide_renderer.py` — `render_carousel()` exporting `1080×1350` PNGs + `carousel.pdf` via Playwright + Pygments.
- `src/carousel_engine/renderer/visual_qa.py` — `run_visual_qa()` running Playwright DOM overflow & bounding checks + palette contrast verification.
- `src/carousel_engine/renderer/comparison.py` — `build_comparison_sheet()` & `verify_comparison()` generating `comparison_sheet.png` (Layout Pin | Palette Pin + Swatches | Generated Slides) and `comparison_report.json`.
- `src/carousel_engine/content/writer.py` — `classify_topic_pillar()`, `generate_carousel_deck()` (LLM + deterministic offline fixture mode).
- `src/carousel_engine/cli.py` — Typer CLI (`pinterest-auth`, `sync-pins`, `extract-palette`, `compile-template`, `generate-carousel`).

---

### Task 1: Project Scaffolding, Domain Schemas, & Grounded Config Loaders

**Files:**
- Create: `pyproject.toml`
- Create: `config/brand.yaml`
- Create: `config/topic_palettes.yaml`
- Create: `src/carousel_engine/__init__.py`
- Create: `src/carousel_engine/models.py`
- Create: `src/carousel_engine/config.py`
- Test: `tests/test_config_and_models.py`

**Interfaces:**
- Consumes: None
- Produces:
  - Models in `carousel_engine.models`: `Polarity`, `PillarId`, `PinAsset`, `PaletteSpec`, `BrandConfig`, `LayoutBlueprint`, `SlideKind`, `SlideContent`, `CarouselDeck`, `VisualQAReport`, `TemplateEntry`, `ComparisonReport`
  - Functions in `carousel_engine.config`: `contrast_ratio(hex_a: str, hex_b: str) -> float`, `load_palettes(path: Path) -> dict[PillarId, PaletteSpec]`, `save_palettes(palettes: dict[PillarId, PaletteSpec], path: Path) -> None`, `load_brand_config(path: Path) -> BrandConfig`

- [ ] **Step 1: Initialize project workspace and write failing schema & palette contract tests**

Initialize `C:\Users\pvenk\.gemini\antigravity\scratch\linkedin-carousel-engine`, create `pyproject.toml` (`pydantic>=2.9`, `httpx>=0.27`, `jinja2>=3.1`, `playwright>=1.48`, `pygments>=2.18`, `pillow>=11.0`, `google-genai>=1.0`, `pyyaml>=6.0`, `typer>=0.12`; dev: `pytest>=8.3`, `respx>=0.21`), and write `tests/test_config_and_models.py`:
- `test_contrast_ratio_black_white`
- `test_palette_spec_requires_source_pin_and_swatches`: Assert `PaletteSpec` enforces non-empty `source_pin_id` and `extracted_swatches`, valid `#RRGGBB` colors, and `load_palettes()` rejects any palette failing `>= 4.5:1` WCAG AA contrast.
- `test_carousel_deck_enforces_slide_count_bounds`: Assert `6 <= len(slides) <= 8`.

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_config_and_models.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'carousel_engine'`

- [ ] **Step 3: Implement `models.py`, `config.py`, and default `config/*.yaml`**

Implement Pydantic v2 models including `source_pin_id: str` and `extracted_swatches: list[str]` on `PaletteSpec`, and `ComparisonReport(layout_pin_id, palette_pin_id, template_id, pillar, layout_archetype, palette_match_ratio, missing_swatches, comparison_image_path, visual_qa_passed)`. Implement `contrast_ratio()`, `load_palettes()`, `save_palettes()`, and `load_brand_config()` in `config.py`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_config_and_models.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add pyproject.toml config/ src/carousel_engine/__init__.py src/carousel_engine/models.py src/carousel_engine/config.py tests/test_config_and_models.py
git commit -m "feat: scaffold project, schemas, and palette provenance contracts"
```

---

### Task 2: Pinterest API v5 Client, Local Inspiration Sync, & OAuth Helper

**Files:**
- Create: `src/carousel_engine/pinterest/__init__.py`
- Create: `src/carousel_engine/pinterest/client.py`
- Create: `src/carousel_engine/pinterest/oauth.py`
- Test: `tests/test_pinterest_client.py`

**Interfaces:**
- Consumes: `PinAsset` from `carousel_engine.models`
- Produces:
  - `PinterestAuthError`, `PinterestClient(access_token, base_url, http_client)` with `.list_boards()`, `.list_board_pins(board_id, max_pins=50)`, `.sync_board(board_id, dest_dir) -> list[PinAsset]`
  - `sync_local_inspirations(source_dir: Path, index_path: Path) -> list[PinAsset]`
  - `build_pinterest_auth_url(client_id, redirect_uri, state) -> str`, `exchange_pinterest_code(...) -> dict`

- [ ] **Step 1: Write failing tests for Pinterest API v5 pagination, error propagation, and local sync**

Write `tests/test_pinterest_client.py`:
- `test_sync_board_paginates_selects_highest_res_skips_missing_media_and_deduplicates`
- `test_sync_board_raises_auth_error_on_401_or_403` *(Review Focus #4)*
- `test_sync_local_inspirations_imports_new_images_only`
- `test_pinterest_oauth_url_and_code_exchange`

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_pinterest_client.py -v`
Expected: FAIL

- [ ] **Step 3: Implement `pinterest/client.py` and `pinterest/oauth.py`**

Implement pagination via `bookmark`, `401`/`403` explicit `PinterestAuthError`, atomic image file writes (no 0-byte remnants), `pins_index.json` tracking, local SHA-256 ingestion, and OAuth 2.0 helper.

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_pinterest_client.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/carousel_engine/pinterest/ tests/test_pinterest_client.py
git commit -m "feat: add Pinterest API v5 board sync, OAuth helper, and local inspiration ingest"
```

---

### Task 3: Pixel Color Palette Extractor & Vision Layout Analyzer

**Files:**
- Create: `src/carousel_engine/templates/__init__.py`
- Create: `src/carousel_engine/templates/palette_extractor.py`
- Create: `src/carousel_engine/templates/analyzer.py`
- Test: `tests/test_palette_and_analyzer.py`

**Interfaces:**
- Consumes: `PinAsset`, `PaletteSpec`, `PillarId`, `Polarity`, `LayoutBlueprint` from `carousel_engine.models`; `contrast_ratio` from `carousel_engine.config`
- Produces:
  - `extract_palette_from_pin(pin: PinAsset, pillar: PillarId, name: str | None = None) -> PaletteSpec`
  - `BlueprintParseError`, `VisionBackend`, `GeminiVisionBackend`, `OfflineFallbackVisionBackend`
  - `analyze_pin_to_blueprint(pin: PinAsset, backend: VisionBackend, template_id: str | None = None) -> LayoutBlueprint`

- [ ] **Step 1: Write failing tests for deterministic pixel palette extraction and Vision layout isolation**

Write `tests/test_palette_and_analyzer.py`:
- `test_extract_palette_from_dark_pin_preserves_obsidian_and_lime_accent` *(Review Focus #2)*: Generate a synthetic Pillow card mimicking an obsidian (`#0D1117`) + white border frame + electric lime (`#B8FF2E`) accent card; verify `extract_palette_from_pin()` ignores outer white margin noise, detects `Polarity.DARK`, extracts dark `bg_canvas` close to `#0D1117`, preserves vibrant lime `accent` (high saturation swatch), enforces `contrast_ratio(text_primary, bg_canvas) >= 4.5`, and sets `source_pin_id == pin.pin_id`.
- `test_extract_palette_from_light_pin_detects_light_polarity_and_violet_accent`: Generate a Frost White (`#F4F4FB`) + Deep Violet (`#5B46F6`) card; verify `Polarity.LIGHT`, light `bg_canvas`, violet `accent`, and matching light `code_theme`.
- `test_analyze_pin_strips_markdown_fences_and_validates_collage_isolation` *(Review Focus #1 & #5)*
- `test_analyze_pin_raises_blueprint_parse_error_on_invalid_json` *(Review Focus #5)*

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_palette_and_analyzer.py -v`
Expected: FAIL

- [ ] **Step 3: Implement `palette_extractor.py` and `analyzer.py`**

In `palette_extractor.py`:
- Crop away a small outer border margin (e.g., 8% perimeter) if outer pixels are uniform browser/mockup frame white/grey while center holds richer colors, quantize pixels using Pillow (`MEDIANCUT` to 12 dominant clusters), rank clusters by pixel coverage and HSV saturation:
  - Select highest-coverage low/moderate-saturation cluster as primary canvas (`bg_canvas`) → determines `Polarity.LIGHT` (relative luminance `> 0.35`) vs `Polarity.DARK`.
  - Derive `bg_surface` & `bg_card` from secondary pin surface cluster (or subtle contrast shift if single-tone pin), `bg_glass` translucent `rgba(...)` derived directly from `bg_card`, and pick highest-saturation non-neutral cluster with good visibility against `bg_canvas` as `accent` (plus `accent_glow` alpha variant).
  - Select `text_primary` / `text_secondary` from darkest/lightest ink pixels found in the pin if contrast `>= 4.5:1`, otherwise clamp luminance cleanly so WCAG AA `>= 4.5:1` always holds without shifting hue.
  - Store raw dominant hex swatches in `extracted_swatches` and `source_pin_id=pin.pin_id`.
In `analyzer.py`:
- Implement `VisionBackend`, `GeminiVisionBackend`, `OfflineFallbackVisionBackend` (derives archetype & alignment heuristics deterministically from Pillow image structure + dominant layout contrast for offline testing), and `analyze_pin_to_blueprint()`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_palette_and_analyzer.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/carousel_engine/templates/ tests/test_palette_and_analyzer.py
git commit -m "feat: add zero-hallucination pixel palette extractor and Vision layout analyzer"
```

---

### Task 4: Polarity-Agnostic HTML/CSS Template Compiler (`compiler.py`)

**Files:**
- Create: `src/carousel_engine/templates/base_styles.css`
- Create: `src/carousel_engine/templates/compiler.py`
- Test: `tests/test_template_compiler.py`

**Interfaces:**
- Consumes: `LayoutBlueprint`, `PaletteSpec`, `BrandConfig`, `CarouselDeck`, `TemplateEntry`
- Produces:
  - `compile_blueprint_to_template(blueprint: LayoutBlueprint, output_dir: Path) -> Path`
  - `render_deck_html(template_dir: Path, deck: CarouselDeck, palette: PaletteSpec, brand: BrandConfig) -> str`
  - `register_verified_template(entry: TemplateEntry, registry_path: Path) -> None`, `load_verified_templates(registry_path: Path) -> list[TemplateEntry]`

- [ ] **Step 1: Write failing tests for CSS variable compilation and cross-pin palette application**

Write `tests/test_template_compiler.py`:
- `test_compile_blueprint_emits_polarity_agnostic_css_variables`
- `test_render_deck_html_applies_extracted_light_and_dark_palettes_with_pygments_map`: Render the same compiled template using a light extracted `PaletteSpec` and a dark extracted `PaletteSpec`; verify injected CSS custom properties match each `PaletteSpec`, `PYGMENTS_STYLE_MAP` maps semantic theme names to installed Pygments styles without raising `ClassNotFound`, and final slide renders `BrandConfig` CTA card.
- `test_registry_persists_verified_templates_idempotently`

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_template_compiler.py -v`
Expected: FAIL

- [ ] **Step 3: Implement `base_styles.css` and `compiler.py`**

Implement `1080×1350`px responsive-free exact-pixel slide templates driven purely by `LayoutBlueprint` fields (`aura_glow`, `solid_editorial`, `gradient_glass`, `dot_grid`, header alignment, badge style, card radius, artwork slot with clean procedural SVG using `palette.accent` + `palette.bg_surface`, footer style) and `PYGMENTS_STYLE_MAP`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_template_compiler.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/carousel_engine/templates/base_styles.css src/carousel_engine/templates/compiler.py tests/test_template_compiler.py
git commit -m "feat: add polarity-agnostic HTML/CSS template compiler and verified registry"
```

---

### Task 5: Playwright `1080×1350` Renderer, Visual QA, & Side-by-Side Comparison Sheet

**Files:**
- Create: `src/carousel_engine/renderer/__init__.py`
- Create: `src/carousel_engine/renderer/slide_renderer.py`
- Create: `src/carousel_engine/renderer/visual_qa.py`
- Create: `src/carousel_engine/renderer/comparison.py`
- Test: `tests/test_renderer_qa_and_comparison.py`

**Interfaces:**
- Consumes: `render_deck_html` from `templates.compiler`; `PinAsset`, `PaletteSpec`, `LayoutBlueprint`, `VisualQAReport`, `ComparisonReport`, `Polarity`
- Produces:
  - `RenderedOutputs(slide_paths: list[Path], pdf_path: Path)`
  - `render_carousel(html: str, out_dir: Path) -> RenderedOutputs`
  - `run_visual_qa(html: str, template_id: str, polarity: Polarity, expected_slides: int) -> VisualQAReport`
  - `build_comparison_sheet(layout_pin: PinAsset, palette_pin: PinAsset, blueprint: LayoutBlueprint, palette: PaletteSpec, slide_paths: list[Path], qa_passed: bool, out_dir: Path) -> ComparisonReport`

- [ ] **Step 1: Install Chromium (`uv run playwright install chromium`) and write failing tests for rendering, overflow QA, and side-by-side comparison**

Write `tests/test_renderer_qa_and_comparison.py`:
- `test_render_carousel_exports_exact_1080x1350_pngs_and_pdf`
- `test_visual_qa_passes_clean_deck_in_light_and_dark`
- `test_visual_qa_fails_on_overflowing_text` *(Review Focus #3)*
- `test_build_comparison_sheet_creates_side_by_side_image_and_verifies_palette_presence`: Render a deck with a Pillow-extracted `PaletteSpec`, call `build_comparison_sheet()`, verify `comparison_sheet.png` and `comparison_report.json` exist, verify `palette_match_ratio > 0.0` (rendered slides actually contain the palette pin's background and accent pixel swatches within RGB tolerance), and `layout_archetype == blueprint.archetype`.

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_renderer_qa_and_comparison.py -v`
Expected: FAIL

- [ ] **Step 3: Implement `slide_renderer.py`, `visual_qa.py`, and `comparison.py`**

In `comparison.py`:
- Uses Pillow to compose a crisp, annotated side-by-side board (`comparison_sheet.png`):
  - Column 1: **Layout Inspiration (`layout_pin`)** + extracted `LayoutBlueprint` summary (`archetype`, alignment, effect, badge/footer style).
  - Column 2: **Color Mood Inspiration (`palette_pin`)** + rendered **Color Swatch Chips** (`bg_canvas`, `bg_card`, `accent`, `text_primary`) with exact extracted hex codes.
  - Column 3+: **Our Generated Carousel** (`Slide 1 Cover`, `Slide 2/3 Body/Code`, `Final Slide CTA`).
- Computes `palette_match_ratio` by checking pixel presence of `palette.bg_canvas` and `palette.accent` in `slide_01.png` (Euclidean RGB distance `<= 25`) and writes `comparison_report.json`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_renderer_qa_and_comparison.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/carousel_engine/renderer/ tests/test_renderer_qa_and_comparison.py
git commit -m "feat: add Playwright renderer, overflow QA, and side-by-side inspiration comparison"
```

---

### Task 6: Topic Classifier, Carousel Writer, End-to-End CLI, & Real Pinterest Screenshot Proof

**Files:**
- Create: `src/carousel_engine/content/__init__.py`
- Create: `src/carousel_engine/content/writer.py`
- Create: `src/carousel_engine/cli.py`
- Test: `tests/test_writer_and_cli.py`

**Interfaces:**
- Consumes: All modules from Tasks 1–5
- Produces:
  - `DeckGenerationError`, `classify_topic_pillar(topic: str) -> PillarId`, `generate_carousel_deck(...) -> CarouselDeck`
  - Typer CLI commands: `pinterest-auth`, `sync-pins`, `extract-palette`, `compile-template`, `generate-carousel`

- [ ] **Step 1: Write failing tests for topic pillar classification, JSON fence parsing, and cross-pin CLI pipeline**

Write `tests/test_writer_and_cli.py`:
- `test_classify_topic_pillar_routes_fullstack_topics`
- `test_generate_carousel_deck_strips_fences_and_rejects_bad_json` *(Review Focus #5)*
- `test_cli_extract_palette_compile_template_and_generate_carousel_cross_pin`:
  1. Run `extract-palette` on Palette Pin B (e.g., dark obsidian/lime card) and save to `topic_palettes.yaml` under `backend`.
  2. Run `compile-template --offline` on Layout Pin A (e.g., soft aura card) → promotes to `templates/verified/registry.json`.
  3. Run `generate-carousel --topic "PostgreSQL Index Internals" --layout-template ... --offline` → renders `slide_01.png`..`slide_06.png`, `carousel.pdf`, `comparison_sheet.png`, and `comparison_report.json`!
- `test_cli_compile_template_blocks_promotion_when_qa_fails`

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_writer_and_cli.py -v`
Expected: FAIL

- [ ] **Step 3: Implement `content/writer.py` and `cli.py`**

Implement `classify_topic_pillar()`, `generate_carousel_deck()` (supporting Gemini + `--offline` realistic Full-Stack deck generator with code slide), and Typer CLI commands supporting explicit `--layout-pin` + `--palette-pin` cross-mixing or automatic pillar-to-extracted-palette lookup from `config/topic_palettes.yaml`.

- [ ] **Step 4: Run full test suite**

Run: `uv run pytest -v`
Expected: PASS (all tests across Tasks 1–6 pass)

- [ ] **Step 5: Run real Pinterest screenshot proof & inspect `comparison_sheet.png`**

Crop real individual inspiration cards from the user's uploaded Pinterest screenshot (`media_1796308848333_7ef2d371.jpg`) into `assets/inspirations/` (e.g., `pin_soft_aura.png` for layout, `pin_obsidian_lime.png` and `pin_navy_glass.png` for topic color moods), run the real CLI end-to-end (testing both a layout+palette cross-mix and same-pin render), verify `VisualQAReport(passed=True)` and `comparison_report.json`, and present the generated `comparison_sheet.png` + slides to the user for direct visual review!

- [ ] **Step 6: Commit**

```bash
git add src/carousel_engine/content/ src/carousel_engine/cli.py tests/test_writer_and_cli.py
git commit -m "feat: add topic classifier, deck writer, and cross-pin carousel CLI"
```
