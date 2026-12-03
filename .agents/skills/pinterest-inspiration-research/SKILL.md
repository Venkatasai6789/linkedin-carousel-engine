---
name: pinterest-inspiration-research
description: Fetches Pinterest inspiration pins via Pinterest API v5 or local assets, isolates single carousel slide cards from collages, extracts Canny structural edges, and samples zero-hallucination pixel color palettes. Use whenever sourcing Pinterest layout and color palette references for FLUX carousel generation.
---

# Pinterest Inspiration Research

## Workflow Checklist

```
Task Progress:
- [ ] Step 1: Sync pins from Pinterest API v5 board or local inspirations folder
- [ ] Step 2: Select 1 Layout Reference pin (Image 1) and 1 Color Palette Reference pin (Image 2)
- [ ] Step 3: Isolate a clean 4:5 single-slide card + Canny layout map from Image 1
- [ ] Step 4: Extract deterministic pixel swatches + lighting mood from Image 2
- [ ] Step 5: Verify non-blank outputs and WCAG contrast before passing to prompt engineer
```

## Rules

1. **Always use sanctioned sources:** Read pins via Pinterest API v5 (`boards:read`, `pins:read`) on the user's curated board or locally saved screenshots in `assets/inspirations/`. Never scrape behind Pinterest login walls or bypass bot checks.
2. **Separate Layout (Image 1) from Color Mood (Image 2):** Pick Image 1 strictly for typography personality, spatial grid, UI components, 3D/glass props, and margin rhythm. Pick Image 2 for surface polarity, accent colors, and lighting mood matching the topic pillar.
3. **Never pass a multi-card promotional collage directly to FLUX:** Always isolate ONE primary slide card resized cleanly to `896x1120` (`4:5`, multiple of 32) so FLUX does not replicate collage thumbnails or promo wrapper banners.
4. **Never hallucinate or guess hex codes:** All colors come from deterministic Pillow pixel extraction (`palette_spec.json` recording `source_pin_id` and `extracted_swatches`).

## Commands

Sync new pins from Pinterest board (falls back to `assets/inspirations/` if offline):
```bash
uv run carousel-engine sync-pins --board-id <BOARD_ID>
```

Extract clean single-slide layout reference (`layout_ref_4x5.png`, `layout_canny.png`, `layout_spec.json`) and pixel palette (`palette_spec.json`):
```bash
uv run carousel-engine extract-references \
  --layout-pin-path assets/inspirations/<layout_pin>.png \
  --palette-pin-path assets/inspirations/<palette_pin>.png \
  --pillar <frontend|backend|system_design|ai_engineering|engineering_craft> \
  --out-dir output/refs
```

## Verification

Confirm `output/refs/` contains:
- `layout_ref_4x5.png` (exact `896x1120` RGB image showing a single clean slide, no collage grid)
- `layout_canny.png` (`896x1120` structural edge map for ControlNet)
- `layout_spec.json` (detailed UI elements, font style, surface texture, and zone map)
- `palette_spec.json` (pixel-extracted swatches passing WCAG AA `>= 4.5:1` contrast)
