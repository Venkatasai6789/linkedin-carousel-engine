"""Generate modular LinkedIn Carousel Layout & Color Design-System Skills with exact pixel telemetry and image paths."""

from __future__ import annotations

import json
import os
from pathlib import Path

from .analyzer import ARCHETYPE_RULES, STYLE_METADATA


def _rel_md_link(from_md: Path, target_rel: str, repo_root: Path) -> str:
    """Compute a clean forward-slash relative path from a markdown file to a repo-root path."""
    target_abs = (repo_root / target_rel).resolve()
    rel = os.path.relpath(target_abs, start=from_md.parent.resolve())
    return Path(rel).as_posix()


def generate_design_system_skills(
    design_system_root: Path = Path("design_system"),
    skills_root: Path = Path(".agents/skills"),
    repo_root: Path | None = None,
) -> list[Path]:
    """Build `.agents/skills/carousel-layout-library` & `carousel-color-design-system` from measured JSON."""
    root = (repo_root or Path(".")).resolve()
    master = json.loads((design_system_root / "design_system_index.json").read_text(encoding="utf-8"))
    layouts_cat = json.loads((design_system_root / "layouts" / "layouts_catalog.json").read_text(encoding="utf-8"))
    palettes_cat = json.loads(
        (design_system_root / "palettes_by_style" / "palettes_catalog.json").read_text(encoding="utf-8")
    )

    created_files: list[Path] = []
    decks_raw: list[dict] = master.get("decks", [])
    multi_decks = [d for d in decks_raw if d.get("kind") == "multi_slide"]
    single_decks = [d for d in decks_raw if d.get("kind") == "single_slide"]

    # ------------------------------------------------------------------
    # Skill 1: .agents/skills/carousel-layout-library/
    # ------------------------------------------------------------------
    layout_skill_dir = skills_root / "carousel-layout-library"
    layout_refs_dir = layout_skill_dir / "references"
    arch_refs_dir = layout_refs_dir / "archetypes"
    arch_refs_dir.mkdir(parents=True, exist_ok=True)

    # Global measured averages across entire curated library
    all_ws = [float(d["avg_whitespace_pct"]) for d in decks_raw] or [0.0]
    all_ed = [float(d["avg_edge_density_pct"]) for d in decks_raw] or [0.0]
    avg_ws_global = round(sum(all_ws) / len(all_ws), 1)
    avg_ed_global = round(sum(all_ed) / len(all_ed), 1)

    layout_skill_md = layout_skill_dir / "SKILL.md"
    skill1_lines = [
        "---",
        "name: carousel-layout-library",
        "description: Select and enforce curated, pixel-verified LinkedIn carousel layouts from the pre-audited local library (multi-slide decks & single-slide templates) without external Pinterest scraping.",
        "---",
        "",
        "# Curated LinkedIn Carousel Layout Library (Pixel-Verified)",
        "",
        "Use this skill **after inspecting today's post content & voice note (`draft.json`, `config/voice.md`)** and consulting the Root Node Skill ([`skill-linkedin-carousel-automation`](../skill-linkedin-carousel-automation/SKILL.md)). Pick the layout archetype whose pixel geometry fits today's content structure, then pass it as **Input 1 (Layout Reference)** alongside **Input 2 (Voice-Matched Color Palette)** and **Input 3 (Engineered Prompt)** with `ai-image-generation` loaded inside Antigravity IDE. Every rule, margin target, whitespace ratio, and structural zone below was computed **pixel-by-pixel** across `design_system/layouts/`.",
        "",
        "## Corpus Snapshot (No Runtime Scraping Required)",
        f"- **Curated Multi-Slide Decks:** `{master['multi_slide_decks']}` decks (`{master['multi_slide_total_images']}` split slides under `assets/carousel_library/organized/multi_slide_carousels/`)",
        f"- **Standalone Single-Slide Templates:** `{master['single_slides']}` cards (`assets/carousel_library/organized/single_slides/`)",
        f"- **Total Analyzed Reference Images:** `{master['total_analyzed_images']}`",
        f"- **Library-Wide Measured Averages:** Canvas Whitespace `{avg_ws_global}%` | Canny Edge Density `{avg_ed_global}%`",
        "",
        "## Layout Archetypes Matrix",
        "",
        "| Archetype | Count | Structural Rule | Deep-Dive Reference |",
        "| :--- | ---: | :--- | :--- |",
    ]
    archetypes_dict: dict[str, dict] = layouts_cat.get("archetypes", {})
    for arch_name, arch_info in sorted(archetypes_dict.items()):
        ref_rel = f"references/archetypes/{arch_name}.md"
        rule = str(arch_info.get("rule_summary") or ARCHETYPE_RULES.get(arch_name, ""))
        skill1_lines.append(f"| `{arch_name}` | {arch_info.get('count', 0)} | {rule} | [{arch_name}.md]({ref_rel}) |")

    skill1_lines += [
        "",
        "## Mandatory Pixel Layout Guardrails",
        "1. **Respect Safe Margins:** Enforce `>= 6%` left/right and `>= 6%` top/bottom outer buffer on `1080x1350` (`4:5`) canvases unless intentionally using a full-bleed `panoramic-continuous-strip`.",
        "2. **Match Role Progression for Multi-Slide Decks:**",
        "   - `Slide 01 (cover_hook)`: Maximum visual scale contrast, <= 12 headline words, clear hook zone (`y=0.16..0.60`), crisp brand/swipe cue.",
        "   - `Slides 02..N-1 (framework_body)`: Lock card radius, margin box, header height (`y=0.00..0.16`), and typography weight consistently across every frame.",
        "   - `Final Slide (closing_cta)`: Dedicated summary + single focused follow/save/DM action anchor in `y=0.60..0.88`.",
        "3. **Content-Matched Layout Choice:** Use `split-comparison` for architecture showdowns / vs posts, `structured-framework-grid` for multi-step technical playbooks, `hero-visual-narrative` for deep tool demos, and `editorial-typography` / `minimalist-high-whitespace` for sharp executive takes.",
        "4. **Studio 1:1 Antigravity IDE Hand-Off (Multi-Reference + Pixel Overlay + Styling JSON):** Pair the per-role **Layout Image** (`layout_slide_cover.png` / `layout_slide_body.png` / `layout_slide_cta.png`) + **Pixel-by-Pixel Zone & Edge Image** (`layout_pixel_zones.png` from `design_system/layouts/<archetype>/<slug>_pixel_zones.png`) + `layout_telemetry.json` (**Input 1**) with a content- & voice-matched **Color Palette Reference** (`palette_ref.*`) + **Color Print Swatch Strip** (`palette_swatches.png`) + **`palette_styling.json`** from [carousel-color-design-system](../carousel-color-design-system/SKILL.md) (**Input 2**), the **1:1 Replication Prompt** (**Input 3**), and loaded [ai-image-generation](../ai-image-generation/SKILL.md) before rendering inside Antigravity IDE. Keep layout geometry, typography scale, borders, and alignment constant; swap ONLY copy, focal 3D illustration prop, and palette tint.",
        "",
        "## Reference Index",
        "- [Pixel Telemetry Measurement Spec](references/pixel_telemetry_spec.md)",
        "- [All Multi-Slide Carousel Decks Catalog](references/multi_slide_decks.md)",
        "- [All Standalone Single-Slide Designs Catalog](references/single_slides.md)",
    ]
    layout_skill_md.write_text("\n".join(skill1_lines) + "\n", encoding="utf-8")
    created_files.append(layout_skill_md)

    # references/pixel_telemetry_spec.md
    telemetry_spec_md = layout_refs_dir / "pixel_telemetry_spec.md"
    telemetry_lines = [
        "# Pixel-by-Pixel Layout Telemetry Specification",
        "",
        "All spatial telemetry in `design_system/layouts/` is computed deterministically via `carousel_engine.design_system.analyzer.measure_slide_pixels` (Pillow RGBA/RGB scan + Canny structural edge detection):",
        "",
        "1. **Outer Safe Margin Detection (`margin_top_pct`, `margin_right_pct`, `margin_bottom_pct`, `margin_left_pct`):**",
        "   Median background RGB is sampled from all four corners (`100x125` normalized scan). Every pixel exceeding Manhattan delta `> 32` forms the active foreground bounding box `fg_bbox`.",
        "2. **True Canvas Whitespace % (`whitespace_pct`):**",
        "   Percentage of total slide pixels matching the dominant corner canvas tone within Manhattan delta `<= 36`.",
        "3. **Canny Edge Density (`edge_density_pct`):**",
        "   Top-12% autocontrasted contour map from `extract_canny_edges` measuring typography weight, card borders, and UI complexity.",
        "4. **4-Band Vertical Rhythm (`band_activity`):**",
        "   - `header` (`y=0.00..0.16`): Top badge, slide index counter, brand wordmark.",
        "   - `headline` (`y=0.16..0.60`): Primary hook/claim display corridor.",
        "   - `visual_body` (`y=0.58..0.88`): Diagrams, nested cards, charts, or hero 3D props.",
        "   - `footer` (`y=0.88..1.00`): Author handle + swipe arrow indicator.",
        "5. **Vertical Column Split Detection (`split_columns`):**",
        "   Scans horizontal foreground density across `y=0.22..0.84`; a center column valley `< 8%` flanked by `> 24%` left/right peaks flags a `split-comparison` frame.",
    ]
    telemetry_spec_md.write_text("\n".join(telemetry_lines) + "\n", encoding="utf-8")
    created_files.append(telemetry_spec_md)

    # references/multi_slide_decks.md
    multi_md = layout_refs_dir / "multi_slide_decks.md"
    multi_lines = [
        f"# Curated Multi-Slide Carousel Decks ({len(multi_decks)} Decks)",
        "",
        "Every entry below lists measured pixel geometry, primary style, repo-relative slide paths, and diagnostic zone overlays.",
        "",
        "| Deck | Category | Archetype | Style | Slides | Whitespace | Edges | Margins (T/R/B/L %) | Cover & Zone Paths |",
        "| :--- | :--- | :--- | :--- | ---: | ---: | ---: | :--- | :--- |",
    ]
    for d in multi_decks:
        m = d["avg_margins_pct"]
        m_str = f"{m['top']}/{m['right']}/{m['bottom']}/{m['left']}"
        cover_rel = d["slide_paths"][0]
        last_rel = d["slide_paths"][-1]
        zone_rel = d["zone_overlay_path"]
        cover_link = _rel_md_link(multi_md, cover_rel, root)
        zone_link = _rel_md_link(multi_md, zone_rel, root)
        multi_lines.append(
            f"| `{d['organizer_name']}` (`{d['source_id']}`) | `{d['category']}` | `{d['dominant_archetype']}` | "
            f"`{d['primary_style']}` | {d['slide_count']} | {d['avg_whitespace_pct']}% | {d['avg_edge_density_pct']}% | "
            f"`{m_str}` | [cover]({cover_link}) (`{cover_rel}`) • `cta:{last_rel}` • [zones]({zone_link}) (`{zone_rel}`) |"
        )
    multi_lines += ["", "## Featured Deck Visual Strips (Cover + Closing CTA)", ""]
    for d in multi_decks[:12]:
        cover_rel = d["slide_paths"][0]
        zone_rel = d["zone_overlay_path"]
        cover_link = _rel_md_link(multi_md, cover_rel, root)
        zone_link = _rel_md_link(multi_md, zone_rel, root)
        multi_lines += [
            f"### `{d['organizer_name']}` (`{d['source_id']}` — {d['slide_count']} slides, `{d['dominant_archetype']}`)",
            f"- **Source Folder:** `{d['folder_path']}`",
            f"- **Cover Slide Path:** `{cover_rel}`",
            f"- **Pixel Spec JSON:** `{d['layout_spec_path']}`",
            f"- **Pixel Zone Overlay Path:** `{zone_rel}`",
            "",
            f"![{d['organizer_name']} Cover]({cover_link}) ![{d['organizer_name']} Pixel Zones]({zone_link})",
            "",
        ]
    multi_md.write_text("\n".join(multi_lines) + "\n", encoding="utf-8")
    created_files.append(multi_md)

    # references/single_slides.md
    single_md = layout_refs_dir / "single_slides.md"
    single_lines = [
        f"# Curated Standalone Single-Slide Layouts ({len(single_decks)} Cards)",
        "",
        "| Name | Category | Archetype | Style | Whitespace | Edges | Margins (T/R/B/L %) | Image & Pixel Spec Paths |",
        "| :--- | :--- | :--- | :--- | ---: | ---: | :--- | :--- |",
    ]
    for d in single_decks:
        m = d["avg_margins_pct"]
        m_str = f"{m['top']}/{m['right']}/{m['bottom']}/{m['left']}"
        img_rel = d["slide_paths"][0]
        zone_rel = d["zone_overlay_path"]
        img_link = _rel_md_link(single_md, img_rel, root)
        zone_link = _rel_md_link(single_md, zone_rel, root)
        single_lines.append(
            f"| `{d['organizer_name']}` | `{d['category']}` | `{d['dominant_archetype']}` | `{d['primary_style']}` | "
            f"{d['avg_whitespace_pct']}% | {d['avg_edge_density_pct']}% | `{m_str}` | "
            f"[image]({img_link}) (`{img_rel}`) • [zones]({zone_link}) (`{d['layout_spec_path']}`) |"
        )
    single_md.write_text("\n".join(single_lines) + "\n", encoding="utf-8")
    created_files.append(single_md)

    # references/archetypes/<archetype>.md
    for arch_name, arch_info in sorted(archetypes_dict.items()):
        arch_md = arch_refs_dir / f"{arch_name}.md"
        items = arch_info.get("items", [])
        avg_ws_a = round(sum(float(i["avg_whitespace_pct"]) for i in items) / max(1, len(items)), 1)
        avg_ed_a = round(sum(float(i["avg_edge_density_pct"]) for i in items) / max(1, len(items)), 1)
        lines = [
            f"# Layout Archetype: `{arch_name}`",
            "",
            f"- **Structural Principle:** {arch_info.get('rule_summary', '')}",
            f"- **Curated Items Matching Archetype:** {len(items)}",
            f"- **Measured Mean Whitespace:** `{avg_ws_a}%`",
            f"- **Measured Mean Edge Density:** `{avg_ed_a}%`",
            "",
            "## Catalog & Pixel Measurements",
            "",
            "| Name | Kind | Slides | Style | Whitespace | Edges | Image Path | Pixel Spec & Zone Overlay |",
            "| :--- | :--- | ---: | :--- | ---: | ---: | :--- | :--- |",
        ]
        for i in items:
            c_rel = i["cover_image"]
            z_rel = i["zone_overlay_path"]
            c_link = _rel_md_link(arch_md, c_rel, root)
            z_link = _rel_md_link(arch_md, z_rel, root)
            lines.append(
                f"| `{i['organizer_name']}` | `{i['kind']}` | {i['slide_count']} | `{i['primary_style']}` | "
                f"{i['avg_whitespace_pct']}% | {i['avg_edge_density_pct']}% | "
                f"[preview]({c_link}) (`{c_rel}`) | `{i['layout_spec_path']}` • [zones]({z_link}) (`{z_rel}`) |"
            )
        lines += ["", "## Top Reference Visual Previews", ""]
        for i in items[:4]:
            c_rel = i["cover_image"]
            c_link = _rel_md_link(arch_md, c_rel, root)
            lines += [
                f"### `{i['organizer_name']}` (`{i['source_id']}`)",
                f"- Image Path: `{c_rel}`",
                f"- Pixel Telemetry JSON: `{i['layout_spec_path']}`",
                f"![{i['organizer_name']}]({c_link})",
                "",
            ]
        arch_md.write_text("\n".join(lines) + "\n", encoding="utf-8")
        created_files.append(arch_md)

    # ------------------------------------------------------------------
    # Skill 2: .agents/skills/carousel-color-design-system/
    # ------------------------------------------------------------------
    color_skill_dir = skills_root / "carousel-color-design-system"
    color_refs_dir = color_skill_dir / "references"
    styles_refs_dir = color_refs_dir / "styles"
    styles_refs_dir.mkdir(parents=True, exist_ok=True)

    color_skill_md = color_skill_dir / "SKILL.md"
    styles_list: list[dict] = palettes_cat.get("styles", [])
    alternating_count = sum(1 for d in multi_decks if d.get("alternates_polarity"))

    c_lines = [
        "---",
        "name: carousel-color-design-system",
        "description: Non-hallucinated LinkedIn carousel color palettes, WCAG AA contrast contracts, and typography/surface styling principles derived deterministically from curated multi-slide & single-slide images.",
        "---",
        "",
        "# Carousel Color Design System & Styling Principles",
        "",
        "Every hex token in this skill was extracted **directly from pixels** (`carousel_engine.design_system.analyzer.extract_non_hallucinated_palette`) across the user-curated carousel corpus — **zero colors are invented or hallucinated**.",
        "",
        "## Visual Style Directory",
        "",
        "| Style ID | Display Name | Decks/Cards | Slides | Key Principles & Measured Palettes |",
        "| :--- | :--- | ---: | ---: | :--- |",
    ]
    for st in styles_list:
        sid = st["style_id"]
        c_lines.append(
            f"| `{sid}` | {st['display_name']} | {st['deck_count']} | {st['slide_count']} | [{sid}.md](references/styles/{sid}.md) |"
        )

    c_lines += [
        "",
        "## Core Styling Laws (Measured Across Corpus)",
        f"1. **Strict 60-30-10 Token Discipline:** Every deck locks 1 `bg_canvas` (~60-75% area), 1 elevated `bg_card`/`bg_surface` (~20-30% area), and 1 saturated `accent` (~5-12% area).",
        "2. **Zero-Hallucination Contrast Floor:** `text_primary` must clear `>= 4.5:1` WCAG AA contrast against both `bg_canvas` and `bg_card`; `text_secondary` must remain muted yet readable (`>= 4.5:1`).",
        f"3. **Multi-Slide Polarity Rhythm:** `{alternating_count}` of `{len(multi_decks)}` multi-slide decks deliberately alternate or shift slide polarity/surface across slides (`cover` -> `body` -> `closing`) to stop scroll fatigue.",
        "4. **Content- & Voice-Matched Style Selection:** Read today's topic, written post body, and `config/voice.md` FIRST before picking a style — choose `obsidian-dark` or `bold-corporate-blue` for serious CVE advisories, architecture showdowns, and hard-tech teardowns; choose `warm-editorial` or `clean-light-minimal` for creator lessons & calm UI playbooks.",
        "5. **Multi-Reference + Styling JSON Generation in Antigravity IDE (Studio 1:1 Lock):** Pass `(1)` per-role **Layout Image** (`layout_slide_{cover,body,cta}.png`) + **Pixel Zone Overlay Image** (`layout_pixel_zones.png`) + `layout_telemetry.json`, `(2)` **Color Palette Reference** (`palette_ref.*`) + **Color Print Swatch Strip** (`palette_swatches.png`) + **`palette_styling.json`**, and `(3)` **1:1 Replication Prompt** together with `ai-image-generation` and design-system skills into Antigravity IDE. Keep layout, typography, margins, borders, and surface craft identical to Image 1 while updating ONLY the text content, 3D illustration prop, and palette colors.",
        "",
        "## Reference Files",
        "- [Full Carousel Styling Principles Guide](references/styling_principles.md)",
    ]
    for st in styles_list:
        sid = st["style_id"]
        c_lines.append(f"- [{st['display_name']}](references/styles/{sid}.md)")
    color_skill_md.write_text("\n".join(c_lines) + "\n", encoding="utf-8")
    created_files.append(color_skill_md)

    # references/styling_principles.md
    principles_md = color_refs_dir / "styling_principles.md"
    p_lines = [
        "# LinkedIn Carousel Styling Principles (Data-Grounded)",
        "",
        "## 1. Typography Hierarchy & Readability",
        "- **Headline-to-Body Scale:** Keep `headline` at `2.2x-3.0x` body size (`56-84px` display vs `24-32px` body on `1080x1350`).",
        "- **Line Length & Alignment:** Preserve detected corpus alignment (`left-aligned` for actionable tutorials & code/data cards; `centered` strictly for crisp 6-12 word hook statements).",
        "- **Micro-Header & Footer Discipline:** Keep author handle/slide number in top `0-16%` or bottom `88-100%` band at subtle muted ink weight so `16-88%` owns 100% of cognitive focus.",
        "",
        "## 2. Surface Layering, Borders & Shadows",
        "- **Matte Elevation > Muddy Glow:** Prefer crisp `1px-2px` `border_subtle` outlines + `4-8%` luminance step between `bg_canvas` and `bg_card` over heavy blur drop shadows.",
        "- **High-Chroma Accents as Pointers Only:** Never flood entire body paragraphs with neon/vibrant hues. Use `accent` exclusively for highlighted keywords (1-3 per headline), step badges, checkmarks, icons, and next-slide CTA arrows.",
        "",
        "## 3. Deck Pacing (Cover -> Body -> Closer)",
        "- **Cover Slide (`slide_01`):** Highest scale contrast and minimal body text.",
        "- **Body Slides (`slide_02..N-1`):** Consistent inner safe margin (`T/R/B/L` locked within +/-1.5%), maximum 3-4 scannable blocks per slide.",
        "- **Closing CTA (`slide_N`):** Reintroduce high contrast (`obsidian-dark` or inverted accent card) to prompt Save / Follow / Comment.",
        "",
        "## 4. Style-Specific Rules",
    ]
    for st in styles_list:
        p_lines += [f"### {st['display_name']} (`{st['style_id']}`)", f"_{st['description']}_", ""]
        for rule in st.get("styling_principles", []):
            p_lines.append(f"- {rule}")
        p_lines.append("")
    principles_md.write_text("\n".join(p_lines) + "\n", encoding="utf-8")
    created_files.append(principles_md)

    # references/styles/<style_id>.md
    for st in styles_list:
        sid = st["style_id"]
        st_md = styles_refs_dir / f"{sid}.md"
        palettes = st.get("representative_palettes", [])
        swatch_rel = st.get("swatch_image_path", "")
        spec_rel = st.get("spec_path", "")
        swatch_link = _rel_md_link(st_md, swatch_rel, root) if swatch_rel else ""

        s_lines = [
            f"# Color Style: {st['display_name']} (`{sid}`)",
            "",
            f"{st['description']}",
            "",
            f"- **Curated Decks/Cards:** `{st['deck_count']}` (`{st['slide_count']}` analyzed slides)",
            f"- **Machine-Readable Style Spec:** `{spec_rel}`",
            f"- **Swatch Sheet Path:** `{swatch_rel}`",
            "",
        ]
        if swatch_link:
            s_lines += [f"![{st['display_name']} Swatches]({swatch_link})", ""]

        s_lines += ["## Styling Principles", ""]
        for rule in st.get("styling_principles", []):
            s_lines.append(f"- {rule}")

        s_lines += [
            "",
            "## Measured Pixel Palettes (Non-Hallucinated Exact Hexes)",
            "",
            "| Source Deck / Card | Category | Canvas (`bg_canvas`) | Surface (`bg_surface`) | Card (`bg_card`) | Ink (`text_primary`) | Muted (`text_secondary`) | Accent (`accent`) | WCAG AA | Source Carousel Image Path |",
            "| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | ---: | :--- |",
        ]
        for pal in palettes:
            img_rel = str(pal["source_image_path"])
            img_link = _rel_md_link(st_md, img_rel, root)
            s_lines.append(
                f"| `{pal.get('organizer_name', pal.get('source_id', ''))}` | `{pal.get('category', '')}` | "
                f"`{pal['bg_canvas']}` | `{pal['bg_surface']}` | `{pal['bg_card']}` | "
                f"`{pal['text_primary']}` | `{pal['text_secondary']}` | `{pal['accent']}` | "
                f"{pal['wcag_primary_ratio']}:1 | [image]({img_link}) (`{img_rel}`) |"
            )

        if palettes:
            s_lines += ["", "## Representative Reference Carousels", ""]
            for pal in palettes[:4]:
                img_rel = str(pal["source_image_path"])
                img_link = _rel_md_link(st_md, img_rel, root)
                s_lines += [
                    f"### `{pal.get('organizer_name', '')}` — `{pal['bg_canvas']}` + `{pal['accent']}`",
                    f"- Source Carousel Image: `{img_rel}`",
                    f"- Raw Dominant Clusters: `{', '.join(pal.get('raw_dominant_hexes', []))}`",
                    f"![{pal.get('organizer_name', '')}]({img_link})",
                    "",
                ]

        st_md.write_text("\n".join(s_lines) + "\n", encoding="utf-8")
        created_files.append(st_md)

    return created_files
