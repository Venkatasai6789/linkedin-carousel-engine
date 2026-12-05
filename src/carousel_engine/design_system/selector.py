"""Non-repeating curated layout & palette selector replacing runtime Pinterest scraping."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from PIL import Image, ImageDraw
from pydantic import BaseModel

from carousel_engine.config import hex_to_rgb
from carousel_engine.models import PaletteSpec, PillarId, Polarity, TrendDomain, VisualDesignAnalysis

from .analyzer import _map_pillar


class CuratedRefSelection(BaseModel):
    """Resolved layout & palette reference files and exact curated metadata for a daily bundle."""

    layout_path: Path
    palette_path: Path
    layout_ref_id: str
    palette_ref_id: str
    layout_source_id: str
    palette_source_id: str
    organizer_name: str
    archetype: str
    style_id: str
    palette_tokens: dict[str, object]


_DOMAIN_CATEGORY_PREFS: dict[TrendDomain, tuple[str, ...]] = {
    TrendDomain.AI_TOOLS: ("tech-and-ai", "b2b-marketing", "ui-ux-design", "business-growth"),
    TrendDomain.UI_UX: ("ui-ux-design", "editorial-typography", "personal-branding"),
    TrendDomain.SOFTWARE_ENGINEERING: ("tech-and-ai", "ui-ux-design", "educational", "b2b-marketing"),
    TrendDomain.FULL_STACK: ("tech-and-ai", "ui-ux-design", "b2b-marketing", "personal-branding"),
    TrendDomain.CYBERSECURITY: ("tech-and-ai", "b2b-marketing", "editorial-typography"),
}


def _file_sha16(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()[:16]


def _render_cloud_fallback_card(
    out_path: Path,
    palette_tokens: dict[str, object],
    title: str,
    subtitle: str,
    mode: str,
) -> Path:
    """Render a deterministic exact-hex reference card from JSON tokens when organized/ binaries aren't present."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    w, h = 1080, 1350
    bg = hex_to_rgb(str(palette_tokens["bg_canvas"]))
    surf = hex_to_rgb(str(palette_tokens["bg_surface"]))
    card = hex_to_rgb(str(palette_tokens["bg_card"]))
    ink1 = hex_to_rgb(str(palette_tokens["text_primary"]))
    ink2 = hex_to_rgb(str(palette_tokens["text_secondary"]))
    acc = hex_to_rgb(str(palette_tokens["accent"]))
    border = hex_to_rgb(str(palette_tokens["border_subtle"]))

    img = Image.new("RGB", (w, h), bg)
    draw = ImageDraw.Draw(img)
    if mode == "palette":
        swatches = [bg, surf, card, ink1, ink2, acc]
        sw_w = (w - 160) // len(swatches)
        for idx, rgb in enumerate(swatches):
            x0 = 80 + idx * sw_w
            draw.rectangle([x0, 140, x0 + sw_w - 12, 860], fill=rgb, outline=border, width=2)
        draw.rectangle([80, 920, w - 80, 1210], fill=card, outline=acc, width=3)
        draw.text((110, 960), title[:60], fill=ink1)
        draw.text((110, 1020), subtitle[:70], fill=ink2)
    else:
        draw.rectangle([72, 72, w - 72, 200], fill=surf, outline=border, width=2)
        draw.rectangle([72, 240, w - 72, 740], fill=card, outline=acc, width=3)
        draw.rectangle([72, 780, w - 72, 1140], fill=surf, outline=border, width=2)
        draw.rectangle([72, 1180, w - 72, 1278], fill=acc)
        draw.text((100, 118), title[:60], fill=ink1)
        draw.text((100, 290), subtitle[:70], fill=ink1)
    img.save(out_path)
    return out_path


def _write_curated_sidecars(
    deck_dict: dict[str, object],
    palette_dict: dict[str, object],
    pillar: PillarId,
    work_dir: Path,
    layout_spec_json_path: Path | None,
) -> None:
    """Write layout_spec.json and palette_spec.json from measured JSON so downstream pipeline uses zero guesses."""
    margins = deck_dict.get("avg_margins_pct", {}) or {}
    arch = str(deck_dict.get("dominant_archetype", "structured-framework-grid"))
    slides_detail: list[dict] = []
    if layout_spec_json_path and layout_spec_json_path.exists():
        try:
            full_spec = json.loads(layout_spec_json_path.read_text(encoding="utf-8"))
            slides_detail = full_spec.get("slides", [])
        except Exception:
            slides_detail = []

    first_layout = slides_detail[0]["layout"] if slides_detail else {}
    bands = first_layout.get("band_activity", {"header": 0.14, "headline": 0.42, "visual_body": 0.32, "footer": 0.12})
    bbox = first_layout.get("foreground_bbox", {"x_min": 0.06, "y_min": 0.06, "x_max": 0.94, "y_max": 0.94})
    align = str(first_layout.get("alignment", "left-aligned"))
    anchor = str(first_layout.get("visual_anchor", "centered lower-middle"))

    da = VisualDesignAnalysis(
        source_pin_id=str(deck_dict["source_id"]),
        is_collage=False,
        primary_card_box=bbox,
        design_archetype=arch,
        typography_style=f"{align} geometric editorial display headline with crisp modular body hierarchy",
        ui_elements=[
            "top safe-margin brand tag",
            f"{align} headline focus zone",
            f"structured content module ({anchor})",
            "bottom handle & directional swipe cue",
        ],
        surface_texture=f"Curated {deck_dict.get('primary_style', 'clean-light-minimal')} matte canvas ({deck_dict.get('avg_whitespace_pct', 55)}% open whitespace)",
        illustration_style=f"{arch} composition anchored {anchor}",
        spatial_zones={
            "header": f"y=0.00-0.16 ({round(float(bands.get('header', 0.12)) * 100, 1)}% foreground density)",
            "headline": f"y=0.16-0.60 ({round(float(bands.get('headline', 0.4)) * 100, 1)}% density), {align}",
            "visual_body": f"y=0.58-0.88 ({round(float(bands.get('visual_body', 0.3)) * 100, 1)}% density), {anchor}",
            "footer": f"y=0.88-1.00 ({round(float(bands.get('footer', 0.12)) * 100, 1)}% density), margins T:{margins.get('top', 6)}% L:{margins.get('left', 6)}%",
        },
        background_notes=f"Pixel-verified curated layout {deck_dict['organizer_name']} ({deck_dict['source_id']})",
    )
    (work_dir / "layout_spec.json").write_text(da.model_dump_json(indent=2), encoding="utf-8")

    pol = Polarity.DARK if str(palette_dict.get("polarity", "dark")).lower() == "dark" else Polarity.LIGHT
    swatches: list[str] = []
    for hx in [
        *(str(x) for x in palette_dict.get("raw_dominant_hexes", [])),  # type: ignore[union-attr]
        str(palette_dict["bg_canvas"]),
        str(palette_dict["bg_card"]),
        str(palette_dict["accent"]),
        str(palette_dict["text_primary"]),
    ]:
        if hx and hx not in swatches:
            swatches.append(hx)
    if len(swatches) < 2:
        swatches.append(str(palette_dict["text_primary"]))
    spec = PaletteSpec(
        pillar=pillar,
        name=f"{deck_dict.get('organizer_name', 'curated')} ({palette_dict.get('style_id', pol.value)})",
        polarity=pol,
        source_pin_id=str(palette_dict.get("source_id") or deck_dict["source_id"]),
        extracted_swatches=swatches[:6],
        bg_canvas=str(palette_dict["bg_canvas"]),
        bg_surface=str(palette_dict["bg_surface"]),
        bg_card=str(palette_dict["bg_card"]),
        bg_glass=str(palette_dict.get("accent_glow", "rgba(15, 23, 42, 0.78)")),
        text_primary=str(palette_dict["text_primary"]),
        text_secondary=str(palette_dict["text_secondary"]),
        accent=str(palette_dict["accent"]),
        accent_glow=str(palette_dict.get("accent_glow", "rgba(95, 186, 14, 0.28)")),
        border_subtle=str(palette_dict["border_subtle"]),
        code_theme=str(palette_dict.get("code_theme", "tokyo-night" if pol == Polarity.DARK else "github-light")),
        mood_keywords=[str(palette_dict.get("style_id", pol.value)), str(deck_dict.get("category", "curated"))],
    )
    (work_dir / "palette_spec.json").write_text(spec.model_dump_json(indent=2), encoding="utf-8")


def _infer_content_and_voice_preferences(
    domain: TrendDomain,
    topic: str = "",
    post_body: str = "",
    slot_kind: str = "",
    experimental_format: str | None = None,
    voice_tone: str = "",
) -> tuple[tuple[str, ...], tuple[str, ...], set[str]]:
    """Infer ideal layout archetypes, voice-aligned color styles, and content tokens from written post."""
    blob = f"{topic}\n{post_body}".lower()
    voice_blob = voice_tone.lower()
    exp = (experimental_format or "").lower()

    is_comparison = (
        exp == "tool_showdown"
        or any(tok in blob for tok in ("showdown", " vs ", "versus", "comparison", "coupled", "decoupled", "tradeoff", "before", "after"))
    )
    is_security = (
        domain == TrendDomain.CYBERSECURITY
        or any(tok in blob for tok in ("cve-", "cisa", "kev", "vulnerability", "authorization", "bypass", "exploit", "security", "breach", "apim", "vault", "auth"))
    )
    is_ui_editorial = (
        domain == TrendDomain.UI_UX
        or any(tok in blob for tok in ("typography", "whitespace", "design system", "figma", "minimalist", "editorial", "layout"))
    )

    if is_comparison and is_security:
        arch_prefs = ("split-comparison", "structured-framework-grid", "editorial-typography", "hero-visual-narrative")
    elif is_comparison:
        arch_prefs = ("split-comparison", "structured-framework-grid", "hero-visual-narrative")
    elif is_ui_editorial:
        arch_prefs = ("editorial-typography", "minimalist-high-whitespace", "hero-visual-narrative", "structured-framework-grid")
    elif slot_kind == "knowledge_carousel":
        arch_prefs = ("structured-framework-grid", "hero-visual-narrative", "split-comparison", "editorial-typography")
    else:
        arch_prefs = ("structured-framework-grid", "hero-visual-narrative", "editorial-typography", "split-comparison")

    if is_security:
        style_prefs = ("obsidian-dark", "bold-corporate-blue", "monochrome-high-contrast")
    elif is_ui_editorial:
        style_prefs = ("clean-light-minimal", "warm-editorial", "monochrome-high-contrast", "obsidian-dark")
    elif any(k in voice_blob for k in ("obsidian", "minimal", "technical", "systems", "engineer")):
        style_prefs = ("obsidian-dark", "bold-corporate-blue", "clean-light-minimal", "vibrant-gradient-tech")
    else:
        style_prefs = ("bold-corporate-blue", "obsidian-dark", "clean-light-minimal", "vibrant-gradient-tech")

    tokens = {w for w in "".join(c if c.isalnum() else " " for c in blob).split() if len(w) >= 4}
    return arch_prefs, style_prefs, tokens


_OFF_TOPIC_PENALTY_TERMS = (
    "latte",
    "hibiscus",
    "food-produce",
    "animal-pencil",
    "english-school",
    "photography-carousel",
    "photographers",
    "side-hustle",
    "digital-marketing-services",
    "coach-link",
)
_TECH_LAYOUT_BOOST_TERMS = (
    "tech-solutions",
    "scalable-technology",
    "ai-app-builder",
    "ai-agent-solutions",
    "positioning",
)


def select_curated_design_refs(
    date_ist: str,
    domain: TrendDomain,
    work_dir: Path,
    design_system_root: Path = Path("design_system"),
    used_layout_ids: set[str] | None = None,
    used_palette_ids: set[str] | None = None,
    preferred_style: str | None = None,
    preferred_archetype: str | None = None,
    layout_step_offset: int = 0,
    palette_step_offset: int = 0,
    topic: str = "",
    post_body: str = "",
    slot_kind: str = "",
    experimental_format: str | None = None,
    voice_tone: str = "",
) -> CuratedRefSelection:
    """Select content- & voice-matched non-repeating curated layout & palette refs without web scraping."""
    idx_file = design_system_root / "design_system_index.json"
    if not idx_file.exists():
        raise FileNotFoundError(
            f"Design system index not found at {idx_file}. Run `uv run carousel-engine build-design-system` first."
        )

    master = json.loads(idx_file.read_text(encoding="utf-8"))
    decks: list[dict[str, object]] = list(master.get("decks", []))
    if not decks:
        raise RuntimeError("Curated design_system_index.json contains zero decks.")

    blocked_layouts = {x.split("|", 1)[0] for x in (used_layout_ids or set())} | set(used_layout_ids or set())
    blocked_palettes = {x.split("|", 1)[0] for x in (used_palette_ids or set())} | set(used_palette_ids or set())
    cat_prefs = _DOMAIN_CATEGORY_PREFS.get(domain, ("tech-and-ai", "b2b-marketing"))
    arch_prefs, style_prefs, content_tokens = _infer_content_and_voice_preferences(
        domain=domain,
        topic=topic,
        post_body=post_body,
        slot_kind=slot_kind,
        experimental_format=experimental_format,
        voice_tone=voice_tone,
    )
    seed = int(hashlib.sha256(f"{date_ist}:{topic}".encode("utf-8")).hexdigest(), 16)

    def _layout_rank(d: dict[str, object]) -> tuple[int, int, str]:
        sid = str(d["source_id"])
        unblocked = 1 if sid not in blocked_layouts else 0
        org = str(d.get("organizer_name", "")).lower()
        cat = str(d.get("category", "")).lower()
        arch = str(d.get("dominant_archetype", ""))
        style = str(d.get("primary_style", ""))

        score = 0
        if preferred_archetype and arch == preferred_archetype:
            score += 40
        elif arch in arch_prefs:
            score += 24 - 6 * arch_prefs.index(arch)
        if style in style_prefs:
            score += 12 - 3 * style_prefs.index(style)
        if d.get("kind") == "multi_slide":
            score += 10
        if cat in cat_prefs:
            score += 8 - 2 * cat_prefs.index(cat)
        name_tokens = set(org.replace("-", " ").split()) | set(cat.replace("-", " ").split())
        score += min(12, 4 * len(content_tokens & name_tokens))
        if domain in {TrendDomain.CYBERSECURITY, TrendDomain.SOFTWARE_ENGINEERING, TrendDomain.AI_TOOLS, TrendDomain.FULL_STACK}:
            if any(good in org for good in _TECH_LAYOUT_BOOST_TERMS):
                score += 10
        if any(bad in org for bad in _OFF_TOPIC_PENALTY_TERMS):
            score -= 30
        return (unblocked, score, sid)

    ranked_layouts = sorted(decks, key=_layout_rank, reverse=True)
    unblocked_layouts = [d for d in ranked_layouts if str(d["source_id"]) not in blocked_layouts] or ranked_layouts
    best_l_score = _layout_rank(unblocked_layouts[0])[1]
    top_layout_pool = [d for d in unblocked_layouts if _layout_rank(d)[1] >= best_l_score - 6][:5] or unblocked_layouts[:1]
    layout_pick = top_layout_pool[(seed + layout_step_offset) % len(top_layout_pool)]

    def _palette_rank(d: dict[str, object]) -> tuple[int, int, str]:
        sid = str(d["source_id"])
        unblocked = 1 if sid not in blocked_palettes else 0
        org = str(d.get("organizer_name", "")).lower()
        cat = str(d.get("category", "")).lower()
        style = str(d.get("primary_style", ""))

        score = 0
        if preferred_style and style == preferred_style:
            score += 45
        elif style in style_prefs:
            score += 28 - 6 * style_prefs.index(style)
        if cat in cat_prefs:
            score += 8 - 2 * cat_prefs.index(cat)
        if sid == str(layout_pick["source_id"]):
            score += 6
        if any(bad in org for bad in _OFF_TOPIC_PENALTY_TERMS):
            score -= 30
        return (unblocked, score, sid)

    ranked_palettes = sorted(decks, key=_palette_rank, reverse=True)
    pal_pool = [d for d in ranked_palettes if str(d["source_id"]) not in blocked_palettes] or ranked_palettes
    if preferred_style:
        styled = [d for d in pal_pool if d.get("primary_style") == preferred_style]
        if styled:
            pal_pool = styled
    best_p_score = _palette_rank(pal_pool[0])[1]
    top_pal_pool = [d for d in pal_pool if _palette_rank(d)[1] >= best_p_score - 6][:5] or pal_pool[:1]
    palette_pick = top_pal_pool[(seed + palette_step_offset) % len(top_pal_pool)]

    work_dir.mkdir(parents=True, exist_ok=True)
    curated_refs_dir = work_dir / "curated_refs"
    curated_refs_dir.mkdir(parents=True, exist_ok=True)

    # Resolve image files on disk if organized/ exists, else render measured-token fallback reference cards
    l_rel = Path(str(layout_pick["slide_paths"][0]))  # type: ignore[index]
    p_rel = Path(str(palette_pick["slide_paths"][0]))  # type: ignore[index]

    pal_tokens = dict(palette_pick["palette_tokens"])  # type: ignore[arg-type]
    pal_tokens["source_id"] = str(palette_pick["source_id"])
    pal_tokens["style_id"] = str(palette_pick["primary_style"])

    if l_rel.exists():
        layout_file = curated_refs_dir / f"layout_src{l_rel.suffix}"
        with Image.open(l_rel) as im:
            im.convert("RGB").save(layout_file)
    else:
        layout_file = _render_cloud_fallback_card(
            curated_refs_dir / "layout_src.png",
            dict(layout_pick["palette_tokens"]),  # type: ignore[arg-type]
            f"LAYOUT: {layout_pick['dominant_archetype']}",
            f"{layout_pick['organizer_name']} ({layout_pick['source_id']})",
            mode="layout",
        )

    if p_rel.exists():
        palette_file = curated_refs_dir / f"palette_src{p_rel.suffix}"
        with Image.open(p_rel) as im:
            im.convert("RGB").save(palette_file)
    else:
        palette_file = _render_cloud_fallback_card(
            curated_refs_dir / "palette_src.png",
            pal_tokens,
            f"STYLE: {palette_pick['primary_style']}",
            f"Canvas {pal_tokens['bg_canvas']} | Accent {pal_tokens['accent']}",
            mode="palette",
        )

    l_spec_rel = Path(str(layout_pick["layout_spec_path"]))
    pillar = _map_pillar(str(layout_pick.get("category", "tech-and-ai")))
    _write_curated_sidecars(
        deck_dict=layout_pick,
        palette_dict=pal_tokens,
        pillar=pillar,
        work_dir=work_dir,
        layout_spec_json_path=l_spec_rel if l_spec_rel.exists() else None,
    )

    # Copy pixel-by-pixel telemetry JSON, zone overlay image, palette styling JSON, swatch strip & per-role slides
    import shutil

    zone_rel = Path(str(layout_pick.get("zone_overlay_path", "")))
    if zone_rel and zone_rel.exists():
        shutil.copy2(zone_rel, work_dir / "layout_pixel_zones.png")
    if l_spec_rel.exists():
        shutil.copy2(l_spec_rel, work_dir / "layout_telemetry.json")

    style_id_str = str(palette_pick["primary_style"])
    style_dir = design_system_root / "palettes_by_style" / style_id_str
    swatch_src = style_dir / "style_swatches.png"
    style_json_src = style_dir / "style_spec.json"
    if swatch_src.exists():
        shutil.copy2(swatch_src, work_dir / "palette_swatches.png")
    if style_json_src.exists():
        style_data = json.loads(style_json_src.read_text(encoding="utf-8"))
        palette_styling_payload = {
            "style_id": style_id_str,
            "display_name": style_data.get("display_name", style_id_str),
            "description": style_data.get("description", ""),
            "styling_principles": style_data.get("styling_principles", []),
            "measured_tokens": pal_tokens,
        }
        (work_dir / "palette_styling.json").write_text(json.dumps(palette_styling_payload, indent=2), encoding="utf-8")

    # Save per-role slide layout templates (cover, body, cta) when multi-slide deck slides exist on disk
    all_slide_paths = [Path(str(s)) for s in layout_pick.get("slide_paths", [])]  # type: ignore[arg-type]
    if all_slide_paths:
        role_map = {
            "cover": all_slide_paths[0],
            "body": all_slide_paths[min(2, len(all_slide_paths) - 1)] if len(all_slide_paths) >= 3 else all_slide_paths[min(1, len(all_slide_paths) - 1)],
            "cta": all_slide_paths[-1],
        }
        for role_name, src_p in role_map.items():
            if src_p.exists():
                with Image.open(src_p) as rim:
                    rim.convert("RGB").save(curated_refs_dir / f"layout_slide_{role_name}.png")

    l_id = f"{layout_pick['source_id']}|sha:{_file_sha16(layout_file)}"
    p_id = f"{palette_pick['source_id']}|sha:{_file_sha16(palette_file)}"
    return CuratedRefSelection(
        layout_path=layout_file,
        palette_path=palette_file,
        layout_ref_id=l_id,
        palette_ref_id=p_id,
        layout_source_id=str(layout_pick["source_id"]),
        palette_source_id=str(palette_pick["source_id"]),
        organizer_name=str(layout_pick["organizer_name"]),
        archetype=str(layout_pick["dominant_archetype"]),
        style_id=str(palette_pick["primary_style"]),
        palette_tokens=pal_tokens,
    )
