# FLUX Conditioning Prompt Patterns

## 1. FLUX.1-Kontext-dev Prompt Pattern (`kontext_prompt`)

Use imperative, structure-preserving instructions anchored to the single-card reference image:

> Recreate the exact layout structure, grid proportions, typography weight, pill badge placement, frosted glass card hierarchy, and premium Figma editorial design style of the reference carousel slide. Replace the headline text cleanly in bold geometric sans-serif with `"<HEADLINE>"` and subtitle `"<BODY_LINE>"`. Swap any decorative graphics for a sleek 3D isometric `<TECH_PROP>` matching the reference's polish. Shift the entire color theme strictly to `<POLARITY>` mode using `<BG_CANVAS>` background, `<BG_CARD>` elevated cards, `<ACCENT>` glowing accents and badges, and razor-sharp `<TEXT_PRIMARY>` typography. Clean 4:5 vertical LinkedIn slide, sharp readable lettering, zero watermarks, zero extra collage borders.

## 2. Dual-Adapter (`Canny ControlNet + Redux`) Pattern (`dual_adapter_prompt`)

Use descriptive composition language paired with Canny edge lock (`conditioning_scale=0.55..0.70`) and Redux style weights:

> Studio-grade editorial LinkedIn carousel slide in 4:5 vertical format, exact structural composition and typography zones matching the layout blueprint, bold clean geometric sans-serif title reading `"<HEADLINE>"`, secondary card reading `"<BODY_LINE>"`, `<ARCHETYPE>` aesthetic with `<SURFACE_TEXTURE>`, sleek 3D `<TECH_PROP>` illustration, colored strictly in `<BG_CANVAS>` canvas, `<BG_CARD>` cards, `<ACCENT>` highlights, crisp `<TEXT_PRIMARY>` text, soft studio lighting, crisp vector-like edges.

## 3. Recommended Negative Prompt (when supported by pipeline)

> blurry text, misspelled words, warped letters, gibberish typography, collage grid, multiple thumbnails, browser UI chrome, watermark, low resolution, cluttered layout, muddy colors
