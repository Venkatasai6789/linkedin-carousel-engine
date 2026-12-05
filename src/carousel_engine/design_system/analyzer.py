"""Deterministic pixel-by-pixel layout analyzer & style-grouped palette extractor for curated carousels."""

from __future__ import annotations

from collections import Counter
import colorsys
import json
from pathlib import Path
import re

from PIL import Image, ImageDraw

from carousel_engine.config import contrast_ratio, hex_to_rgb, relative_luminance
from carousel_engine.extraction.layout_extractor import analyze_pixels_structure, extract_canny_edges
from carousel_engine.models import PillarId, PinAsset
from carousel_engine.templates.palette_extractor import (
    _crop_uniform_outer_frame,
    _quantize_clusters,
    extract_palette_from_pin,
)

from .models import (
    DeckDesignRecord,
    LayoutPixelTelemetry,
    MeasuredPaletteTokens,
    SlideAnalysisRecord,
    StyleClusterSpec,
)

VALID_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
_SAFE_SLUG_RE = re.compile(r"[^a-z0-9-]+")

STYLE_METADATA: dict[str, dict[str, object]] = {
    "obsidian-dark": {
        "display_name": "Obsidian Dark & High-Chroma Accent",
        "description": "Deep obsidian/charcoal canvas (luminance <= 0.14) paired with luminous near-white ink and crisp high-chroma focal accents.",
        "principles": [
            "Reserve 65-75% of slide area for deep matte obsidian/slate negative space so headlines pop cleanly on mobile feeds.",
            "Keep primary display ink crisp off-white (>= 10:1 WCAG contrast) rather than sterile #FFFFFF when paired with neon/lime or cyan highlights.",
            "Limit primary saturated accent strictly to 5-12% of pixels: pill tags, highlight words, step badges, and next-slide CTA arrows.",
            "Avoid gray-on-dark secondary body text below 4.5:1 contrast; enforce muted slate >= #94A3B8 on dark surfaces.",
        ],
    },
    "clean-light-minimal": {
        "display_name": "Clean Light Minimalist Editorial",
        "description": "Crisp white or cool alabaster surfaces (luminance >= 0.65) with deep ink typography, subtle hairline card borders, and a disciplined brand accent.",
        "principles": [
            "Use subtle 1px hairline borders or micro-tinted card elevation instead of heavy drop shadows on light backgrounds.",
            "Anchor hierarchy with bold geometric sans headlines (>= 2.2x body height) and 55-75% breathing whitespace.",
            "Confine accent color to active step pills, underlined keywords, charts, and bottom-right directional indicators.",
            "Ensure muted captions and handles maintain >= 4.5:1 contrast against both canvas and elevated cards.",
        ],
    },
    "warm-editorial": {
        "display_name": "Warm Paper & Cream Editorial",
        "description": "Warm ivory, sand, parchment, or terracotta-tinted editorial canvases evoking tactile print typography and human-crafted storyboards.",
        "principles": [
            "Pair warm cream/parchment surfaces with deep espresso, charcoal, or forest ink instead of pure jet black for refined warmth.",
            "Combine high-contrast editorial serif hooks with clean grotesque body copy for executive storytelling slides.",
            "Maintain consistent warm saturation harmony across accent strokes, hand-drawn arrows, and callout badges.",
            "Use gentle tonal surface stepping (+4% to -6% lightness) between canvas background and quote cards.",
        ],
    },
    "bold-corporate-blue": {
        "display_name": "Bold Corporate Cobalt & Navy Authority",
        "description": "LinkedIn-native cobalt, royal blue, or deep navy dominance balancing B2B trust with clean white structural cards and yellow/cyan focal cues.",
        "principles": [
            "Pair deep navy/cobalt hero panels with pure white content blocks inside alternating slides to pace visual momentum.",
            "Use warm amber/gold or electric cyan sparingly as secondary contrast cues for key statistics and CTAs.",
            "Keep card corner radius crisp (12-18px equivalent on 1080x1350) and align logos/handles on a strict vertical axis.",
            "Break dense frameworks into max 3-4 scannable rows per card so mobile readers skim in under 4 seconds per slide.",
        ],
    },
    "vibrant-gradient-tech": {
        "display_name": "Vibrant Multi-Tone Gradient Tech & AI",
        "description": "Atmospheric violet, indigo, emerald, or cyan gradient fields with frosted UI cards, studio 3D cutouts, and futuristic contrast.",
        "principles": [
            "Place legible body text inside high-opacity matte or crisp solid cards layered over saturated gradient backdrops.",
            "Anchor multi-tone blends along outer corners so center headline corridors remain distortion-free and readable.",
            "Pair gradient accents with sharp monochromatic ink inside nested cards to keep WCAG AA contrast above 7:1.",
            "Maintain the same gradient corner anchor and lighting temperature across every slide in the deck.",
        ],
    },
    "monochrome-high-contrast": {
        "display_name": "Stark Monochrome & Swiss High Contrast",
        "description": "Low-saturation black, white, charcoal, and paper gray compositions driven purely by scale contrast, negative space, and grid discipline.",
        "principles": [
            "Rely on extreme typographic scale contrast (oversized hook vs whisper-clean metadata) rather than color variety.",
            "Alternate polarity deliberately (black cover slide -> crisp white framework slides -> black CTA closer) for rhythmic feed swipe.",
            "Use strict left-aligned or Swiss modular column alignment with uniform outer margins (>= 6-8% width).",
            "Reserve micro-accents (if present) strictly to a single focal punctuation mark or arrow icon.",
        ],
    },
}

ARCHETYPE_RULES: dict[str, str] = {
    "panoramic-continuous-strip": "Seamless multi-panel horizontal banner split across carousel swipes; zero outer card gutter between panels and strong continuous horizon flow.",
    "split-comparison": "Two-column contrast layout divided down the central vertical axis (40-60% band) comparing Before/After, Old/New, or Wrong/Right frameworks.",
    "structured-framework-grid": "Modular nested cards, numbered rows, checkboxes, or 2x2 matrices presenting actionable multi-step breakdowns with disciplined inner gutters.",
    "minimalist-high-whitespace": "High breathing room (>68% open canvas), oversized focal hook statement (10-18 words), tiny brand/page corner metadata, zero visual clutter.",
    "editorial-typography": "Typography-first layout driven by expressive serif/sans headline contrast, clean vertical rhythm bands, and tight horizontal alignment margins.",
    "hero-visual-narrative": "Anchored by a prominent visual artifact (portrait, 3D tech render, UI device mockup, or annotated screenshot) occupying the lower/side focal zone alongside concise copy.",
}


def _to_repo_rel(path: Path, base_dir: Path | None = None) -> str:
    """Return a stable forward-slash path relative to base_dir when possible."""
    resolved = path.resolve()
    root = (base_dir or Path(".")).resolve()
    try:
        return resolved.relative_to(root).as_posix()
    except ValueError:
        return path.as_posix()


def _slugify(raw: str, fallback: str = "carousel-deck") -> str:
    cleaned = _SAFE_SLUG_RE.sub("-", (raw or "").strip().lower()).strip("-")
    return cleaned[:64] or fallback


def _natural_sort_key(path: Path) -> tuple[int, str]:
    match = re.search(r"(\d+)", path.stem)
    return (int(match.group(1)) if match else 0, path.name.lower())


def reconcile_organized_library(
    organized_root: Path = Path("assets/carousel_library/organized"),
    repo_root: Path | None = None,
) -> tuple[list[dict[str, object]], int]:
    """Scan surviving files under organized/ and rewrite organized_index.json + INDEX.md accurately."""
    multi_root = organized_root / "multi_slide_carousels"
    single_root = organized_root / "single_slides"
    idx_path = organized_root / "organized_index.json"

    prev_by_source: dict[str, dict[str, object]] = {}
    if idx_path.exists():
        try:
            old_data = json.loads(idx_path.read_text(encoding="utf-8"))
            for row in old_data.get("items", []):
                if isinstance(row, dict) and row.get("source_id"):
                    prev_by_source[str(row["source_id"])] = row
        except Exception:
            prev_by_source = {}

    prev_count = len(prev_by_source)
    items: list[dict[str, object]] = []

    if multi_root.exists():
        for folder in sorted((p for p in multi_root.iterdir() if p.is_dir()), key=lambda p: p.name.lower()):
            slides = sorted(
                (p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in VALID_IMAGE_EXTS),
                key=_natural_sort_key,
            )
            if not slides:
                continue
            parts = folder.name.split("__", 1)
            organizer_name = parts[0]
            source_id = parts[1] if len(parts) > 1 else folder.name
            meta_file = folder / "deck_meta.json"
            meta: dict[str, object] = {}
            if meta_file.exists():
                try:
                    meta = json.loads(meta_file.read_text(encoding="utf-8"))
                except Exception:
                    meta = {}
            prev = prev_by_source.get(source_id, {})
            category = str(meta.get("category") or prev.get("category") or "general")
            source_image = str(meta.get("source_image") or prev.get("source_image") or "")
            layout_type = str(meta.get("layout_type") or prev.get("layout_type") or "upright_grid")
            rel_slides = [_to_repo_rel(s, repo_root) for s in slides]
            folder_rel = _to_repo_rel(folder, repo_root)

            updated_meta = {
                "source_id": source_id,
                "source_image": source_image,
                "organizer_name": organizer_name,
                "category": category,
                "is_multi_slide": True,
                "layout_type": layout_type,
                "folder_path": folder_rel,
                "slide_paths": rel_slides,
                "sub_slide_count": len(rel_slides),
            }
            meta_file.write_text(json.dumps(updated_meta, indent=2), encoding="utf-8")
            items.append(updated_meta)

    if single_root.exists():
        for cat_dir in sorted((p for p in single_root.iterdir() if p.is_dir()), key=lambda p: p.name.lower()):
            category = cat_dir.name
            files = sorted(
                (p for p in cat_dir.iterdir() if p.is_file() and p.suffix.lower() in VALID_IMAGE_EXTS),
                key=lambda p: p.name.lower(),
            )
            for img_file in files:
                parts = img_file.stem.split("__", 1)
                organizer_name = parts[0]
                source_id = parts[1] if len(parts) > 1 else img_file.stem
                prev = prev_by_source.get(source_id, {})
                rel_img = _to_repo_rel(img_file, repo_root)
                items.append(
                    {
                        "source_id": source_id,
                        "source_image": str(prev.get("source_image") or rel_img),
                        "organizer_name": organizer_name,
                        "category": category,
                        "is_multi_slide": False,
                        "layout_type": "single_slide",
                        "folder_path": _to_repo_rel(cat_dir, repo_root),
                        "slide_paths": [rel_img],
                        "sub_slide_count": 1,
                    }
                )

    multi_items = [it for it in items if it["is_multi_slide"]]
    single_items = [it for it in items if not it["is_multi_slide"]]
    cropped_slides_total = sum(int(it["sub_slide_count"]) for it in multi_items)
    removed = max(0, prev_count - len(items))

    organized_root.mkdir(parents=True, exist_ok=True)
    index_payload = {
        "total_source_images": len(items),
        "reconciled_removed_since_last_index": removed,
        "multi_slide_decks": len(multi_items),
        "cropped_sub_slides": cropped_slides_total,
        "single_slides": len(single_items),
        "total_usable_slides": cropped_slides_total + len(single_items),
        "items": items,
    }
    idx_path.write_text(json.dumps(index_payload, indent=2), encoding="utf-8")

    # Refresh INDEX.md
    cat_counts = Counter(str(it["category"]) for it in single_items)
    md_lines = [
        "# Organized LinkedIn Carousel Library (Curated & Verified)",
        "",
        f"- **Curated decks & cards on disk:** {len(items)} (pruned {removed} removed entries)",
        f"- **Multi-slide carousel decks:** {len(multi_items)} decks -> **{cropped_slides_total} slides**",
        f"- **Standalone single-slide designs:** {len(single_items)}",
        f"- **Total usable slides:** **{cropped_slides_total + len(single_items)}**",
        "",
        "## Split Multi-Slide Carousel Decks (`multi_slide_carousels/`)",
        "",
        "| Deck Folder | Category | Slides |",
        "| :--- | :--- | ---: |",
    ]
    for it in multi_items:
        folder_name = Path(str(it["folder_path"])).name
        md_lines.append(f"| `{folder_name}` | `{it['category']}` | {it['sub_slide_count']} |")
    md_lines += [
        "",
        "## Standalone Single Slides (`single_slides/<category>/`)",
        "",
        "| Category | Count |",
        "| :--- | ---: |",
    ]
    for cat, cnt in cat_counts.most_common():
        md_lines.append(f"| `{cat}` | {cnt} |")
    (organized_root / "INDEX.md").write_text("\n".join(md_lines) + "\n", encoding="utf-8")

    return items, removed


def _compute_whitespace_and_splits(img: Image.Image, corner_rgb: list[int]) -> tuple[float, int]:
    """Measure canvas background whitespace percentage and detect vertical column split."""
    sw, sh = 120, 150
    small = img.convert("RGB").resize((sw, sh), Image.Resampling.BILINEAR)
    pixels = list(small.getdata())
    bg_count = 0
    for r, g, b in pixels:
        if abs(r - corner_rgb[0]) + abs(g - corner_rgb[1]) + abs(b - corner_rgb[2]) <= 36:
            bg_count += 1
    whitespace_pct = round((bg_count / max(1, len(pixels))) * 100.0, 1)

    # Scan vertical center band (38%..62%) across middle 65% height to detect 2-column comparison split
    y0, y1 = int(sh * 0.22), int(sh * 0.84)
    col_activity: list[float] = []
    for x in range(int(sw * 0.15), int(sw * 0.85)):
        active = 0
        for y in range(y0, y1):
            r, g, b = small.getpixel((x, y))
            if abs(r - corner_rgb[0]) + abs(g - corner_rgb[1]) + abs(b - corner_rgb[2]) > 36:
                active += 1
        col_activity.append(active / max(1, y1 - y0))

    if len(col_activity) >= 20:
        mid = len(col_activity) // 2
        left_peak = max(col_activity[: max(1, mid - 6)])
        right_peak = max(col_activity[min(len(col_activity) - 1, mid + 6) :])
        center_valley = min(col_activity[max(0, mid - 6) : min(len(col_activity), mid + 7)])
        if left_peak > 0.24 and right_peak > 0.24 and center_valley < 0.08:
            return whitespace_pct, 2
    return whitespace_pct, 1


def _classify_archetype(
    aspect: float,
    whitespace_pct: float,
    edge_density_pct: float,
    split_columns: int,
    band_activity: dict[str, float],
    alignment: str,
) -> str:
    if aspect >= 1.8:
        return "panoramic-continuous-strip"
    if split_columns >= 2:
        return "split-comparison"
    if whitespace_pct >= 68.0 and edge_density_pct < 12.5:
        return "minimalist-high-whitespace"
    if band_activity.get("visual_body", 0.0) >= 0.42 and edge_density_pct >= 11.5:
        return "hero-visual-narrative"
    if band_activity.get("headline", 0.0) >= 0.30 and band_activity.get("footer", 0.0) >= 0.14:
        return "structured-framework-grid"
    if alignment in {"left-aligned", "centered"}:
        return "editorial-typography"
    return "structured-framework-grid"


def measure_slide_pixels(
    img_path: Path,
    slide_index: int = 1,
    total_slides: int = 1,
    kind: str = "single_slide",
    repo_root: Path | None = None,
) -> LayoutPixelTelemetry:
    """Perform pure-Pillow pixel-by-pixel telemetry analysis on a single slide image."""
    with Image.open(img_path) as raw:
        rgb = raw.convert("RGB")
        px_stats = analyze_pixels_structure(rgb)
        canny = extract_canny_edges(rgb).convert("L")
        canny_small = canny.resize((120, 150), Image.Resampling.NEAREST)
        canny_data = list(canny_small.getdata())
        edge_density_pct = round((sum(1 for v in canny_data if v > 128) / max(1, len(canny_data))) * 100.0, 1)
        whitespace_pct, split_columns = _compute_whitespace_and_splits(rgb, px_stats["corner_rgb"])

    bbox = px_stats["foreground_bbox"]
    w, h = px_stats["image_size"]
    aspect = float(px_stats["aspect"])
    bands = px_stats["band_activity"]

    margin_left_pct = round(max(0.0, float(bbox["x_min"]) * 100.0), 1)
    margin_top_pct = round(max(0.0, float(bbox["y_min"]) * 100.0), 1)
    margin_right_pct = round(max(0.0, (1.0 - float(bbox["x_max"])) * 100.0), 1)
    margin_bottom_pct = round(max(0.0, (1.0 - float(bbox["y_max"])) * 100.0), 1)

    archetype = _classify_archetype(
        aspect=aspect,
        whitespace_pct=whitespace_pct,
        edge_density_pct=edge_density_pct,
        split_columns=split_columns,
        band_activity=bands,
        alignment=str(px_stats["alignment"]),
    )
    if kind == "multi_slide":
        if slide_index == 1:
            slide_role = "cover_hook"
        elif total_slides >= 3 and slide_index == total_slides:
            slide_role = "closing_cta"
        else:
            slide_role = "framework_body"
    else:
        slide_role = "standalone_card"

    return LayoutPixelTelemetry(
        image_path=_to_repo_rel(img_path, repo_root),
        width=int(w),
        height=int(h),
        aspect_ratio=round(aspect, 3),
        margin_top_pct=margin_top_pct,
        margin_right_pct=margin_right_pct,
        margin_bottom_pct=margin_bottom_pct,
        margin_left_pct=margin_left_pct,
        whitespace_pct=whitespace_pct,
        edge_density_pct=edge_density_pct,
        split_columns=split_columns,
        mean_luminance=float(px_stats["mean_luminance"]),
        flat_canvas=bool(px_stats["flat_canvas"]),
        alignment=str(px_stats["alignment"]),
        visual_anchor=str(px_stats["visual_anchor"]),
        band_activity=bands,
        foreground_bbox=bbox,
        archetype=archetype,
        slide_role=slide_role,
    )


def _classify_style(
    bg_canvas: str,
    accent: str,
    raw_dominant_hexes: list[str],
    saturation_mean: float,
    flat_canvas: bool,
) -> str:
    """Classify a measured palette into a concrete design style from exact HSV & luminance."""
    bg_rgb = hex_to_rgb(bg_canvas)
    bg_lum = relative_luminance(bg_canvas)
    bg_h, bg_s, _ = colorsys.rgb_to_hsv(*(c / 255.0 for c in bg_rgb))
    acc_h, acc_s, _ = colorsys.rgb_to_hsv(*(c / 255.0 for c in hex_to_rgb(accent)))

    # Blue dominance check: 195 deg..245 deg hue (0.54..0.68 in 0..1)
    is_blue_canvas = bg_s >= 0.30 and 0.54 <= bg_h <= 0.69
    is_blue_accent = acc_s >= 0.45 and 0.54 <= acc_h <= 0.69 and bg_lum < 0.85

    if bg_lum <= 0.13:
        if is_blue_canvas or is_blue_accent:
            return "bold-corporate-blue"
        if acc_s < 0.16 and saturation_mean < 0.12:
            return "monochrome-high-contrast"
        return "obsidian-dark"

    if is_blue_canvas:
        return "bold-corporate-blue"

    if not flat_canvas and saturation_mean >= 0.28 and len(raw_dominant_hexes) >= 4:
        return "vibrant-gradient-tech"

    if acc_s < 0.18 and bg_s < 0.12:
        return "monochrome-high-contrast"

    # Warm paper/beige/cream/terracotta canvas: red-orange-yellow hue (<= 0.16 or >= 0.90) with light saturation
    if (bg_h <= 0.16 or bg_h >= 0.90) and bg_s >= 0.08:
        return "warm-editorial"

    if acc_s >= 0.55 and bg_s >= 0.25 and not flat_canvas:
        return "vibrant-gradient-tech"

    return "clean-light-minimal"


def _map_pillar(category: str) -> PillarId:
    cat = category.lower()
    if "ai" in cat or "tech" in cat:
        return PillarId.AI_ENGINEERING
    if "ui" in cat or "ux" in cat or "editorial" in cat:
        return PillarId.FRONTEND
    if "b2b" in cat or "business" in cat:
        return PillarId.SYSTEM_DESIGN
    return PillarId.ENGINEERING_CRAFT


def extract_non_hallucinated_palette(
    img_path: Path,
    category: str,
    organizer_name: str,
    flat_canvas: bool,
    repo_root: Path | None = None,
) -> MeasuredPaletteTokens:
    """Measure exact pixel palette tokens & WCAG ratios directly from an image file."""
    pillar = _map_pillar(category)
    pin = PinAsset(
        pin_id=img_path.stem,
        source="local",
        title=organizer_name,
        local_path=img_path,
        width=1080,
        height=1350,
    )
    spec = extract_palette_from_pin(pin=pin, pillar=pillar, name=organizer_name)

    with Image.open(img_path) as raw:
        cropped = _crop_uniform_outer_frame(raw.convert("RGB"))
        clusters = _quantize_clusters(cropped, n_colors=12)

    total_px = max(1, sum(c for c, _ in clusters))
    sat_weighted = 0.0
    raw_hexes: list[str] = []
    for count, rgb in clusters[:6]:
        hx = f"#{rgb[0]:02X}{rgb[1]:02X}{rgb[2]:02X}"
        if hx not in raw_hexes:
            raw_hexes.append(hx)
        _, s, _ = colorsys.rgb_to_hsv(*(c / 255.0 for c in rgb))
        sat_weighted += s * (count / total_px)

    sat_mean = round(sat_weighted, 3)
    style_id = _classify_style(
        bg_canvas=spec.bg_canvas,
        accent=spec.accent,
        raw_dominant_hexes=raw_hexes,
        saturation_mean=sat_mean,
        flat_canvas=flat_canvas,
    )

    return MeasuredPaletteTokens(
        source_image_path=_to_repo_rel(img_path, repo_root),
        style_id=style_id,
        polarity=spec.polarity.value,
        bg_canvas=spec.bg_canvas,
        bg_surface=spec.bg_surface,
        bg_card=spec.bg_card,
        text_primary=spec.text_primary,
        text_secondary=spec.text_secondary,
        accent=spec.accent,
        accent_glow=spec.accent_glow,
        border_subtle=spec.border_subtle,
        raw_dominant_hexes=raw_hexes,
        wcag_primary_ratio=round(contrast_ratio(spec.text_primary, spec.bg_canvas), 2),
        wcag_secondary_ratio=round(contrast_ratio(spec.text_secondary, spec.bg_canvas), 2),
        accent_contrast_ratio=round(contrast_ratio(spec.accent, spec.bg_canvas), 2),
        saturation_mean=sat_mean,
        canvas_luminance=round(relative_luminance(spec.bg_canvas), 3),
        code_theme=spec.code_theme,
    )


def _render_pixel_zone_overlay(
    img_path: Path,
    telemetry: LayoutPixelTelemetry,
    out_path: Path,
) -> None:
    """Render a local diagnostic PNG illustrating pixel-measured margins, zones, and Canny map."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(img_path) as raw:
        rgb = raw.convert("RGB")
        thumb_w = 360
        scale = thumb_w / max(1, rgb.width)
        thumb_h = max(120, int(round(rgb.height * scale)))
        thumb_h = min(560, thumb_h)
        orig_panel = rgb.resize((thumb_w, thumb_h), Image.Resampling.LANCZOS)
        canny_panel = extract_canny_edges(orig_panel)

    pad = 16
    header_h = 46
    footer_h = 44
    canvas = Image.new("RGB", (pad * 3 + thumb_w * 2, header_h + thumb_h + footer_h), (18, 22, 30))
    canvas.paste(orig_panel, (pad, header_h))
    canvas.paste(canny_panel, (pad * 2 + thumb_w, header_h))
    draw = ImageDraw.Draw(canvas)

    bbox = telemetry.foreground_bbox
    x0 = pad + int(float(bbox.get("x_min", 0.04)) * thumb_w)
    y0 = header_h + int(float(bbox.get("y_min", 0.04)) * thumb_h)
    x1 = pad + int(float(bbox.get("x_max", 0.96)) * thumb_w)
    y1 = header_h + int(float(bbox.get("y_max", 0.96)) * thumb_h)
    draw.rectangle([x0, y0, x1, y1], outline=(95, 186, 14), width=2)

    for frac in (0.16, 0.60, 0.88):
        ly = header_h + int(thumb_h * frac)
        draw.line([(pad, ly), (pad + thumb_w, ly)], fill=(250, 204, 21), width=1)

    title = (
        f"Archetype: {telemetry.archetype} | Align: {telemetry.alignment} | "
        f"Whitespace: {telemetry.whitespace_pct}% | Edges: {telemetry.edge_density_pct}%"
    )
    draw.text((pad, 14), title[:115], fill=(240, 244, 248))
    margins = (
        f"Safe margins T:{telemetry.margin_top_pct}% R:{telemetry.margin_right_pct}% "
        f"B:{telemetry.margin_bottom_pct}% L:{telemetry.margin_left_pct}% | "
        f"Cols:{telemetry.split_columns} | Anchor:{telemetry.visual_anchor}"
    )
    draw.text((pad, header_h + thumb_h + 12), margins[:115], fill=(170, 185, 200))
    canvas.save(out_path)


def _render_style_swatch_sheet(
    style_id: str,
    palettes: list[dict[str, object]],
    out_path: Path,
    repo_root: Path | None = None,
) -> None:
    """Render a local diagnostic PNG swatch matrix for one color style with source thumbnails."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    rows = palettes[:10]
    row_h = 74
    pad = 16
    header_h = 46
    width = 980
    height = header_h + pad + max(1, len(rows)) * (row_h + 8) + pad
    canvas = Image.new("RGB", (width, height), (245, 247, 250))
    draw = ImageDraw.Draw(canvas)
    draw.text(
        (pad, 14),
        f"Style: {STYLE_METADATA[style_id]['display_name']} ({len(palettes)} measured palettes)",
        fill=(15, 23, 42),
    )

    root = (repo_root or Path(".")).resolve()
    for idx, entry in enumerate(rows):
        y = header_h + pad + idx * (row_h + 8)
        src_rel = str(entry["source_image_path"])
        src_abs = Path(src_rel) if Path(src_rel).is_absolute() else (root / src_rel)
        if src_abs.exists():
            with Image.open(src_abs) as raw:
                im = raw.convert("RGB")
                im.thumbnail((56, row_h - 4), Image.Resampling.LANCZOS)
                canvas.paste(im, (pad, y + 2))

        tokens = [
            ("bg", str(entry["bg_canvas"])),
            ("surf", str(entry["bg_surface"])),
            ("card", str(entry["bg_card"])),
            ("ink1", str(entry["text_primary"])),
            ("ink2", str(entry["text_secondary"])),
            ("acc", str(entry["accent"])),
        ]
        sx = pad + 72
        for lbl, hx in tokens:
            rgb = hex_to_rgb(hx)
            draw.rectangle([sx, y + 4, sx + 88, y + 46], fill=rgb, outline=(148, 163, 184), width=1)
            draw.text((sx, y + 50), f"{lbl}:{hx}", fill=(30, 41, 59))
            sx += 98

        meta_x = sx + 8
        draw.text(
            (meta_x, y + 8),
            f"{str(entry.get('organizer_name', ''))[:28]}",
            fill=(15, 23, 42),
        )
        draw.text(
            (meta_x, y + 28),
            f"WCAG {entry['wcag_primary_ratio']}:1 | lum={entry['canvas_luminance']}",
            fill=(71, 85, 105),
        )
    canvas.save(out_path)


def build_design_system(
    organized_root: Path = Path("assets/carousel_library/organized"),
    design_system_root: Path = Path("design_system"),
    repo_root: Path | None = None,
    render_visual_diagnostics: bool = True,
) -> dict[str, object]:
    """Analyze every kept slide pixel-by-pixel, organize layouts & style palettes, and save catalogs."""
    root = (repo_root or Path(".")).resolve()
    items, removed = reconcile_organized_library(organized_root=organized_root, repo_root=root)

    layouts_dir = design_system_root / "layouts"
    palettes_dir = design_system_root / "palettes_by_style"
    layouts_dir.mkdir(parents=True, exist_ok=True)
    palettes_dir.mkdir(parents=True, exist_ok=True)

    deck_records: list[DeckDesignRecord] = []
    archetype_buckets: dict[str, list[dict[str, object]]] = {}
    style_palettes: dict[str, list[dict[str, object]]] = {k: [] for k in STYLE_METADATA}
    style_sources: dict[str, list[str]] = {k: [] for k in STYLE_METADATA}
    style_deck_counts: Counter[str] = Counter()
    style_slide_counts: Counter[str] = Counter()
    total_images_analyzed = 0
    multi_slide_total_images = 0

    for item in items:
        source_id = str(item["source_id"])
        kind = "multi_slide" if item["is_multi_slide"] else "single_slide"
        organizer_name = str(item["organizer_name"])
        category = str(item["category"])
        slide_rel_paths = [str(p) for p in item.get("slide_paths", [])]
        slide_abs_paths = [
            Path(p) if Path(p).is_absolute() else (root / p)
            for p in slide_rel_paths
        ]
        slide_abs_paths = [p for p in slide_abs_paths if p.exists()]
        if not slide_abs_paths:
            continue

        slides_records: list[SlideAnalysisRecord] = []
        total_slides = len(slide_abs_paths)
        for idx, s_path in enumerate(slide_abs_paths, start=1):
            telemetry = measure_slide_pixels(
                s_path,
                slide_index=idx,
                total_slides=total_slides,
                kind=kind,
                repo_root=root,
            )
            palette = extract_non_hallucinated_palette(
                s_path,
                category=category,
                organizer_name=organizer_name,
                flat_canvas=telemetry.flat_canvas,
                repo_root=root,
            )
            slides_records.append(
                SlideAnalysisRecord(
                    slide_index=idx,
                    filename=s_path.name,
                    image_path=_to_repo_rel(s_path, root),
                    layout=telemetry,
                    palette=palette,
                )
            )
            total_images_analyzed += 1
            if kind == "multi_slide":
                multi_slide_total_images += 1
            style_slide_counts[palette.style_id] += 1

        arch_counts = Counter(s.layout.archetype for s in slides_records)
        dominant_arch = arch_counts.most_common(1)[0][0]
        deck_style_counts = Counter(s.palette.style_id for s in slides_records)
        primary_style = deck_style_counts.most_common(1)[0][0]
        secondary_styles = [st for st, _ in deck_style_counts.most_common() if st != primary_style]
        polarities = {s.palette.polarity for s in slides_records}
        alternates = len(polarities) > 1

        # Cover slide (slide_01) sets canonical palette when it matches primary style, else first matching slide
        rep_slide = next((s for s in slides_records if s.palette.style_id == primary_style), slides_records[0])
        avg_ws = round(sum(s.layout.whitespace_pct for s in slides_records) / len(slides_records), 1)
        avg_ed = round(sum(s.layout.edge_density_pct for s in slides_records) / len(slides_records), 1)
        avg_margins = {
            "top": round(sum(s.layout.margin_top_pct for s in slides_records) / len(slides_records), 1),
            "right": round(sum(s.layout.margin_right_pct for s in slides_records) / len(slides_records), 1),
            "bottom": round(sum(s.layout.margin_bottom_pct for s in slides_records) / len(slides_records), 1),
            "left": round(sum(s.layout.margin_left_pct for s in slides_records) / len(slides_records), 1),
        }

        slug = f"{_slugify(organizer_name)}__{_slugify(source_id)}"
        arch_dir = layouts_dir / dominant_arch
        arch_dir.mkdir(parents=True, exist_ok=True)
        layout_spec_file = arch_dir / f"{slug}.json"
        overlay_file = arch_dir / f"{slug}_pixel_zones.png"

        if render_visual_diagnostics:
            _render_pixel_zone_overlay(slide_abs_paths[0], slides_records[0].layout, overlay_file)

        deck_record = DeckDesignRecord(
            source_id=source_id,
            kind=kind,
            organizer_name=organizer_name,
            category=category,
            folder_path=str(item["folder_path"]),
            slide_count=len(slides_records),
            slide_paths=[s.image_path for s in slides_records],
            dominant_archetype=dominant_arch,
            primary_style=primary_style,
            secondary_styles=secondary_styles,
            alternates_polarity=alternates,
            avg_whitespace_pct=avg_ws,
            avg_edge_density_pct=avg_ed,
            avg_margins_pct=avg_margins,
            palette_tokens=rep_slide.palette,
            layout_spec_path=_to_repo_rel(layout_spec_file, root),
            zone_overlay_path=_to_repo_rel(overlay_file, root),
            slides=slides_records,
        )
        layout_spec_file.write_text(deck_record.model_dump_json(indent=2), encoding="utf-8")
        deck_records.append(deck_record)

        archetype_buckets.setdefault(dominant_arch, []).append(
            {
                "source_id": source_id,
                "organizer_name": organizer_name,
                "kind": kind,
                "category": category,
                "slide_count": deck_record.slide_count,
                "primary_style": primary_style,
                "avg_whitespace_pct": avg_ws,
                "avg_edge_density_pct": avg_ed,
                "avg_margins_pct": avg_margins,
                "cover_image": deck_record.slide_paths[0],
                "slide_paths": deck_record.slide_paths,
                "layout_spec_path": deck_record.layout_spec_path,
                "zone_overlay_path": deck_record.zone_overlay_path,
            }
        )

        style_deck_counts[primary_style] += 1
        pal_dict = rep_slide.palette.model_dump()
        pal_dict["source_id"] = source_id
        pal_dict["organizer_name"] = organizer_name
        pal_dict["category"] = category
        pal_dict["kind"] = kind
        pal_dict["alternates_polarity"] = alternates
        style_palettes[primary_style].append(pal_dict)
        if deck_record.slide_paths[0] not in style_sources[primary_style]:
            style_sources[primary_style].append(deck_record.slide_paths[0])

    # Write layouts_catalog.json
    layouts_catalog = {
        "total_decks_and_cards": len(deck_records),
        "total_images_analyzed": total_images_analyzed,
        "archetypes": {
            arch: {
                "count": len(entries),
                "rule_summary": ARCHETYPE_RULES.get(arch, ""),
                "items": entries,
            }
            for arch, entries in sorted(archetype_buckets.items())
        },
    }
    (layouts_dir / "layouts_catalog.json").write_text(json.dumps(layouts_catalog, indent=2), encoding="utf-8")

    # Write palettes_by_style/ specs & swatch PNGs
    style_specs: list[StyleClusterSpec] = []
    for style_id, meta in STYLE_METADATA.items():
        st_dir = palettes_dir / style_id
        st_dir.mkdir(parents=True, exist_ok=True)
        entries = style_palettes.get(style_id, [])
        swatch_path = st_dir / "style_swatches.png"
        spec_path = st_dir / "style_spec.json"
        if render_visual_diagnostics and entries:
            _render_style_swatch_sheet(style_id, entries, swatch_path, repo_root=root)

        spec = StyleClusterSpec(
            style_id=style_id,
            display_name=str(meta["display_name"]),
            description=str(meta["description"]),
            deck_count=style_deck_counts[style_id],
            slide_count=style_slide_counts[style_id],
            swatch_image_path=_to_repo_rel(swatch_path, root),
            spec_path=_to_repo_rel(spec_path, root),
            styling_principles=[str(p) for p in meta["principles"]],  # type: ignore[attr-defined]
            representative_palettes=entries,
            source_images=style_sources.get(style_id, []),
        )
        spec_path.write_text(spec.model_dump_json(indent=2), encoding="utf-8")
        style_specs.append(spec)

    palettes_catalog = {
        "total_styles": len(style_specs),
        "styles": [s.model_dump() for s in style_specs],
    }
    (palettes_dir / "palettes_catalog.json").write_text(json.dumps(palettes_catalog, indent=2), encoding="utf-8")

    multi_decks_count = sum(1 for d in deck_records if d.kind == "multi_slide")
    single_decks_count = sum(1 for d in deck_records if d.kind == "single_slide")
    master_index = {
        "version": "2.0.0",
        "multi_slide_decks": multi_decks_count,
        "multi_slide_total_images": multi_slide_total_images,
        "single_slides": single_decks_count,
        "total_analyzed_images": total_images_analyzed,
        "reconciled_removed": removed,
        "archetype_counts": {k: len(v) for k, v in sorted(archetype_buckets.items())},
        "style_counts": {k: style_deck_counts[k] for k in STYLE_METADATA},
        "decks": [d.model_dump(exclude={"slides"}) for d in deck_records],
    }
    (design_system_root / "design_system_index.json").write_text(json.dumps(master_index, indent=2), encoding="utf-8")
    return master_index
