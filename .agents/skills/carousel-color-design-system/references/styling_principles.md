# LinkedIn Carousel Styling Principles (Data-Grounded)

## 1. Typography Hierarchy & Readability
- **Headline-to-Body Scale:** Keep `headline` at `2.2x-3.0x` body size (`56-84px` display vs `24-32px` body on `1080x1350`).
- **Line Length & Alignment:** Preserve detected corpus alignment (`left-aligned` for actionable tutorials & code/data cards; `centered` strictly for crisp 6-12 word hook statements).
- **Micro-Header & Footer Discipline:** Keep author handle/slide number in top `0-16%` or bottom `88-100%` band at subtle muted ink weight so `16-88%` owns 100% of cognitive focus.

## 2. Surface Layering, Borders & Shadows
- **Matte Elevation > Muddy Glow:** Prefer crisp `1px-2px` `border_subtle` outlines + `4-8%` luminance step between `bg_canvas` and `bg_card` over heavy blur drop shadows.
- **High-Chroma Accents as Pointers Only:** Never flood entire body paragraphs with neon/vibrant hues. Use `accent` exclusively for highlighted keywords (1-3 per headline), step badges, checkmarks, icons, and next-slide CTA arrows.

## 3. Deck Pacing (Cover -> Body -> Closer)
- **Cover Slide (`slide_01`):** Highest scale contrast and minimal body text.
- **Body Slides (`slide_02..N-1`):** Consistent inner safe margin (`T/R/B/L` locked within +/-1.5%), maximum 3-4 scannable blocks per slide.
- **Closing CTA (`slide_N`):** Reintroduce high contrast (`obsidian-dark` or inverted accent card) to prompt Save / Follow / Comment.

## 4. Style-Specific Rules
### Obsidian Dark & High-Chroma Accent (`obsidian-dark`)
_Deep obsidian/charcoal canvas (luminance <= 0.14) paired with luminous near-white ink and crisp high-chroma focal accents._

- Reserve 65-75% of slide area for deep matte obsidian/slate negative space so headlines pop cleanly on mobile feeds.
- Keep primary display ink crisp off-white (>= 10:1 WCAG contrast) rather than sterile #FFFFFF when paired with neon/lime or cyan highlights.
- Limit primary saturated accent strictly to 5-12% of pixels: pill tags, highlight words, step badges, and next-slide CTA arrows.
- Avoid gray-on-dark secondary body text below 4.5:1 contrast; enforce muted slate >= #94A3B8 on dark surfaces.

### Clean Light Minimalist Editorial (`clean-light-minimal`)
_Crisp white or cool alabaster surfaces (luminance >= 0.65) with deep ink typography, subtle hairline card borders, and a disciplined brand accent._

- Use subtle 1px hairline borders or micro-tinted card elevation instead of heavy drop shadows on light backgrounds.
- Anchor hierarchy with bold geometric sans headlines (>= 2.2x body height) and 55-75% breathing whitespace.
- Confine accent color to active step pills, underlined keywords, charts, and bottom-right directional indicators.
- Ensure muted captions and handles maintain >= 4.5:1 contrast against both canvas and elevated cards.

### Warm Paper & Cream Editorial (`warm-editorial`)
_Warm ivory, sand, parchment, or terracotta-tinted editorial canvases evoking tactile print typography and human-crafted storyboards._

- Pair warm cream/parchment surfaces with deep espresso, charcoal, or forest ink instead of pure jet black for refined warmth.
- Combine high-contrast editorial serif hooks with clean grotesque body copy for executive storytelling slides.
- Maintain consistent warm saturation harmony across accent strokes, hand-drawn arrows, and callout badges.
- Use gentle tonal surface stepping (+4% to -6% lightness) between canvas background and quote cards.

### Bold Corporate Cobalt & Navy Authority (`bold-corporate-blue`)
_LinkedIn-native cobalt, royal blue, or deep navy dominance balancing B2B trust with clean white structural cards and yellow/cyan focal cues._

- Pair deep navy/cobalt hero panels with pure white content blocks inside alternating slides to pace visual momentum.
- Use warm amber/gold or electric cyan sparingly as secondary contrast cues for key statistics and CTAs.
- Keep card corner radius crisp (12-18px equivalent on 1080x1350) and align logos/handles on a strict vertical axis.
- Break dense frameworks into max 3-4 scannable rows per card so mobile readers skim in under 4 seconds per slide.

### Vibrant Multi-Tone Gradient Tech & AI (`vibrant-gradient-tech`)
_Atmospheric violet, indigo, emerald, or cyan gradient fields with frosted UI cards, studio 3D cutouts, and futuristic contrast._

- Place legible body text inside high-opacity matte or crisp solid cards layered over saturated gradient backdrops.
- Anchor multi-tone blends along outer corners so center headline corridors remain distortion-free and readable.
- Pair gradient accents with sharp monochromatic ink inside nested cards to keep WCAG AA contrast above 7:1.
- Maintain the same gradient corner anchor and lighting temperature across every slide in the deck.

### Stark Monochrome & Swiss High Contrast (`monochrome-high-contrast`)
_Low-saturation black, white, charcoal, and paper gray compositions driven purely by scale contrast, negative space, and grid discipline._

- Rely on extreme typographic scale contrast (oversized hook vs whisper-clean metadata) rather than color variety.
- Alternate polarity deliberately (black cover slide -> crisp white framework slides -> black CTA closer) for rhythmic feed swipe.
- Use strict left-aligned or Swiss modular column alignment with uniform outer margins (>= 6-8% width).
- Reserve micro-accents (if present) strictly to a single focal punctuation mark or arrow icon.

