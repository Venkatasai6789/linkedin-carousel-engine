---
name: pinterest-inspiration-research
description: Downloads full-resolution Pinterest inspiration pins via direct URL or Chromium DOM (never screenshots), isolates clean single carousel slide cards from collages, extracts Canny structural edges, and samples zero-hallucination pixel color palettes. Use whenever sourcing Pinterest layout and color palette references for image-model carousel generation.
---

# Pinterest Inspiration Research

## Workflow Checklist

```
Task Progress:
- [ ] Step 1: Acquire full-resolution Layout (Image 1) and Color Palette (Image 2) pins via API v5 or `download-pin`
- [ ] Step 2: Verify pixel resolution >= 700x700 (never use blurry viewport screenshots or 236x thumbnails)
- [ ] Step 3: Isolate a clean 4:5 single-slide card + Canny layout map from Image 1
- [ ] Step 4: Extract deterministic pixel swatches + lighting mood from Image 2
- [ ] Step 5: Verify non-blank outputs and WCAG contrast before passing to prompt engineer
```

## Rules

1. **Download full-resolution originals — NEVER take screenshots:** Use `uv run carousel-engine download-pin` (which upgrades `i.pinimg.com` URLs to `originals` -> `1200x` -> `736x` and rejects blurry low-res thumbnails below `700x700`) or `--browser` Chromium DOM image byte fetching (equivalent to Save Image As). Never capture blurry page screenshots (`page.screenshot()`).
2. **Respect platform gates:** Use Pinterest API v5 (`boards:read`, `pins:read`), public pin URLs, or your own signed-in persistent Chromium session (`--browser --profile-dir ...`). Never bypass login walls, security checks, or CAPTCHAs automatically.
3. **Separate Layout (Image 1) from Color Mood (Image 2):** Pick Image 1 strictly for typography personality, spatial grid, UI components, 3D/glass props, and margin rhythm. Pick Image 2 for surface polarity, accent colors, and lighting mood matching the topic pillar.
4. **Never pass a multi-card promotional collage directly to generation:** Always isolate ONE primary slide card resized cleanly to `896x1120` (`4:5`) so models do not replicate collage thumbnails or promo wrapper banners.
5. **Never hallucinate or guess hex codes:** All colors come from deterministic Pillow pixel extraction (`palette_spec.json` recording `source_pin_id` and `extracted_swatches`).

## Commands

Download full-resolution inspiration pins from pin URLs (add `--browser` for interactive Chromium DOM fetching, `--allow-banner` for wide landscape collage banners):
```bash
uv run carousel-engine download-pin \
  --pin-url https://www.pinterest.com/pin/<LAYOUT_PIN_ID>/ \
  --pin-url https://www.pinterest.com/pin/<PALETTE_PIN_ID>/ \
  --out-dir assets/inspirations_hires
```

Or scrape public Pinterest search results for full-resolution single-card portrait pins (`>= 700x700`, `height > width`, never blurry screenshots):
```bash
uv run carousel-engine scrape-pins \
  --query "linkedin carousel ui design single slide" \
  --query "dark ui glassmorphism green neon tech card" \
  --limit-per-query 8 \
  --out-dir assets/inspirations_hires
```

Or sync pins from Pinterest API v5 board / local folder:
```bash
uv run carousel-engine sync-pins --board-id <BOARD_ID>
```

Extract clean single-slide layout reference (`layout_ref_4x5.png`, `layout_canny.png`, `layout_spec.json`) and pixel palette (`palette_spec.json`):
```bash
uv run carousel-engine extract-references \
  --layout-pin-path assets/inspirations/pin_<LAYOUT_PIN_ID>.jpg \
  --palette-pin-path assets/inspirations/pin_<PALETTE_PIN_ID>.jpg \
  --pillar <frontend|backend|system_design|ai_engineering|engineering_craft> \
  --out-dir output/refs
```

## Verification

Confirm `output/refs/` contains:
- `layout_ref_4x5.png` (crisp `896x1120` RGB single slide — check visual sharpness before generating!)
- `layout_canny.png` (`896x1120` structural edge map)
- `layout_spec.json` (detailed UI elements, font style, surface texture, and zone map)
- `palette_spec.json` (pixel-extracted swatches passing WCAG AA `>= 4.5:1` contrast)
