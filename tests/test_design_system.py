"""Unit tests for pixel-by-pixel design system analysis, non-hallucinated palettes, Skills generation & curated selector."""

from pathlib import Path
from PIL import Image, ImageDraw

from carousel_engine.design_system import (
    build_design_system,
    generate_design_system_skills,
    select_curated_design_refs,
)
from carousel_engine.models import TrendDomain


def _make_card(path: Path, bg: tuple[int, int, int], accent: tuple[int, int, int], split: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", (300, 375), bg)
    draw = ImageDraw.Draw(img)
    if split:
        draw.rectangle([24, 90, 132, 310], fill=(248, 250, 252))
        draw.rectangle([168, 90, 276, 310], fill=accent)
    else:
        draw.rectangle([24, 30, 140, 52], fill=accent)
        draw.rectangle([24, 90, 270, 240], fill=(248, 250, 252) if sum(bg) < 300 else (15, 23, 42))
        draw.rectangle([24, 270, 180, 330], fill=accent)
    img.save(path)


def test_design_system_builds_pixel_layouts_palettes_skills_and_selects_non_repeating(tmp_path: Path) -> None:
    org = tmp_path / "assets/carousel_library/organized"
    _make_card(org / "multi_slide_carousels/obsidian-deck__deck1/slide_01.png", (12, 12, 12), (95, 186, 14))
    _make_card(org / "multi_slide_carousels/obsidian-deck__deck1/slide_02.png", (14, 14, 14), (95, 186, 14), split=True)
    _make_card(org / "single_slides/ui-ux-design/clean-split__card2.png", (245, 247, 250), (37, 99, 235), split=True)

    ds_root = tmp_path / "design_system"
    skills_root = tmp_path / ".agents/skills"

    summary = build_design_system(
        organized_root=org,
        design_system_root=ds_root,
        repo_root=tmp_path,
        render_visual_diagnostics=True,
    )
    assert summary["multi_slide_decks"] == 1
    assert summary["multi_slide_total_images"] == 2
    assert summary["single_slides"] == 1
    assert summary["total_analyzed_images"] == 3
    assert (ds_root / "design_system_index.json").exists()
    assert (ds_root / "palettes_by_style/palettes_catalog.json").exists()

    skills = generate_design_system_skills(
        design_system_root=ds_root,
        skills_root=skills_root,
        repo_root=tmp_path,
    )
    assert len(skills) >= 12
    layout_md = (skills_root / "carousel-layout-library/SKILL.md").read_text(encoding="utf-8")
    multi_md = (skills_root / "carousel-layout-library/references/multi_slide_decks.md").read_text(encoding="utf-8")
    color_md = (skills_root / "carousel-color-design-system/SKILL.md").read_text(encoding="utf-8")
    assert "pixel-by-pixel" in layout_md.lower()
    assert "slide_01.png" in multi_md
    assert "obsidian-dark" in color_md

    # Test non-repeating curated selector with Content-First + Voice matching
    sel1 = select_curated_design_refs(
        date_ist="2026-12-10",
        domain=TrendDomain.CYBERSECURITY,
        work_dir=tmp_path / "q/2026-12-10",
        design_system_root=ds_root,
        topic="Azure APIM Vulnerability Showdown",
        post_body="Edge-coupled vs decoupled vault authorization bypass breakdown.",
        experimental_format="tool_showdown",
        voice_tone="Authoritative obsidian technical teardown",
    )
    assert sel1.layout_path.exists()
    assert sel1.palette_path.exists()
    assert sel1.style_id == "obsidian-dark"
    assert (tmp_path / "q/2026-12-10/layout_spec.json").exists()
    assert (tmp_path / "q/2026-12-10/palette_spec.json").exists()

    sel2 = select_curated_design_refs(
        date_ist="2026-12-11",
        domain=TrendDomain.UI_UX,
        work_dir=tmp_path / "q/2026-12-11",
        design_system_root=ds_root,
        used_layout_ids={sel1.layout_source_id},
        used_palette_ids={sel1.palette_source_id},
    )
    assert sel2.layout_source_id != sel1.layout_source_id
