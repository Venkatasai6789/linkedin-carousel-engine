# Root Resource Map & Fast Agent Search Guide

## Directory Blueprint

```text
linkedin-carousel-engine/
├── .agents/skills/
│   ├── skill-linkedin-carousel-automation/   # Root Node Router Skill (START HERE)
│   ├── carousel-layout-library/              # 48 multi-slide decks + 61 single cards + 5 archetypes
│   ├── carousel-color-design-system/         # 6 visual styles, WCAG hex tables & styling rules
│   ├── carousel-writer/                      # Copywriting & hook rules
│   └── gemini-antigravity-carousel/          # 3-input 1080x1350 slide renderer skill
├── config/
│   └── design_system_remote.yaml             # Public Google Drive folder URL, ZIP file ID & SHA-256
├── design_system/                            # Tracked JSON specs + local PNG overlays/swatches
│   ├── design_system_index.json              # Master 109-deck/card search index
│   ├── layouts/<archetype>/<slug>.json       # Pixel telemetry per deck/card
│   └── palettes_by_style/<style>/style_spec.json
└── assets/carousel_library/organized/        # Local / Google Drive binary image library
    ├── multi_slide_carousels/<deck>/slide_XX.png
    └── single_slides/<category>/<card>.png
```

## Fast Python Search Recipes (1-Second Filtering)

```powershell
# Find all obsidian-dark multi-slide frameworks in tech-and-ai:
uv run python -c "import json; idx=json.load(open('design_system/design_system_index.json')); print([(d['source_id'], d['dominant_archetype'], d['slide_paths'][0]) for d in idx['decks'] if d['kind']=='multi_slide' and d['primary_style']=='obsidian-dark' and d['category']=='tech-and-ai'])"
```

## Google Drive Hydration vs Pinterest Scraping

- **Public Google Drive Library:** https://drive.google.com/drive/folders/14-5iRKke0xzfHpKcfE5nfzRvq2s0NMq- (`design_system_assets_v2.zip` ID: `1y5RpvKxAdkyoNgcAlgelojo6wA70IQS2`)
- **Curated Google Drive Pack (Recommended):** `uv run carousel-engine setup --source gdrive`
- **Fresh Multi-Platform Scraping:** `uv run carousel-engine setup --source pinterest --target-count 220`
- **Rebuild Local Skills After Adding Custom Slides:** `uv run carousel-engine build-design-system`
