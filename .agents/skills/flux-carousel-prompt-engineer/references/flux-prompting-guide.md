# Multi-Reference FLUX & Cloud Image Prompt Patterns

## 1. Three-Input Conditioning Prefix (Image 1 = Layout, Image 2 = Color)

Prepend this explicit role mapping whenever invoking `Flux2KleinPipeline(image=[layout_img, palette_img], ...)` or `/ai-image-generation` `belt` multi-image apps (`{"prompt": ..., "images": [layout_ref, palette_ref]}`):

> Follow the exact layout composition, typography scale, margins, badges, and UI elements of image 1, and strictly transfer the color palette, surface contrast, and lighting mood of image 2.

## 2. Clean Slide Prompt Body (`dual_adapter_prompt` — Zero Hex Codes!)

Never embed `#0B1111` or hex codes inside the prompt string — translate colors verbally (`near-black obsidian`, `deep charcoal`, `vibrant lime chartreuse`, `crisp pure off-white`):

> High-craft LinkedIn carousel slide (<ARCHETYPE>) in 4:5 vertical format, preserving the exact layout zones, margins, and <UI_ELEMENTS> from image 1 with <TYPOGRAPHY_STYLE>, bold razor-sharp headline reading "<HEADLINE_LE_4_WORDS>", clean subtext reading "<BODY_LE_6_WORDS>", featuring <TECH_PROP>, strictly styled with image 2 palette: <CANVAS_COLOR_WORDS> canvas, <CARD_COLOR_WORDS> glass cards, <ACCENT_COLOR_WORDS> accents, and high-contrast <TEXT_COLOR_WORDS> lettering, <SURFACE_TEXTURE>.

## 3. Recommended Negative Prompt

> blurry text, misspelled words, warped typography, gibberish letters, literal hex color codes, collage grid, multiple thumbnail frames, browser UI chrome, watermark, muddy colors
