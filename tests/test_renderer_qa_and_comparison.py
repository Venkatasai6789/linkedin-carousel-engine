from pathlib import Path
from PIL import Image, ImageDraw
import pytest

from carousel_engine.models import (
    BrandConfig,
    CarouselDeck,
    LayoutBlueprint,
    PillarId,
    PinAsset,
    Polarity,
    SlideContent,
    SlideKind,
)
from carousel_engine.renderer.comparison import build_comparison_sheet
from carousel_engine.renderer.slide_renderer import render_carousel
from carousel_engine.renderer.visual_qa import run_visual_qa
from carousel_engine.templates.compiler import compile_blueprint_to_template, render_deck_html
from carousel_engine.templates.palette_extractor import extract_palette_from_pin


def _make_pin(path: Path, bg=(13, 17, 23), accent=(184, 255, 46), pin_id="pin_obs") -> PinAsset:
    img = Image.new("RGB", (600, 750), bg)
    draw = ImageDraw.Draw(img)
    draw.rectangle([70, 90, 530, 420], fill=(22, 29, 41) if bg[0] < 80 else (255, 255, 255))
    draw.rectangle([70, 470, 320, 540], fill=accent)
    img.save(path)
    return PinAsset(pin_id=pin_id, source="local", title=pin_id, local_path=path)


def _sample_blueprint() -> LayoutBlueprint:
    return LayoutBlueprint(
        template_id="tpl_qa",
        archetype="soft_aura_glass",
        source_pin_id="pin_layout",
        was_collage_isolated=True,
        header_alignment="left",
        padding_px=68,
        card_radius_px=22,
        border_style="hairline",
        background_effect="aura_glow",
        headline_scale="xl",
        badge_style="pill",
        artwork_slot="bottom",
        footer_style="avatar_cta",
    )


def _sample_deck(long_overflow: bool = False) -> CarouselDeck:
    body_text = ("Overflow line " * 180) if long_overflow else "Postgres reads B-Tree leaf pages directly when columns are covered."
    return CarouselDeck(
        topic="Postgres Index Internals",
        pillar=PillarId.BACKEND,
        caption="Fast Postgres lookups.\n\nSave this guide.",
        slides=[
            SlideContent(index=1, kind=SlideKind.COVER, badge="BACKEND", headline="Why SQL Queries Scan Full Tables", body="How B-Tree indexes work."),
            SlideContent(index=2, kind=SlideKind.BODY, badge="01", headline="Covering Indexes Cut Disk Reads", body=body_text),
            SlideContent(index=3, kind=SlideKind.CODE, badge="02", headline="Add INCLUDE Columns", body="Keep lookup predicates tight.", code_snippet="CREATE INDEX idx_u ON orders (user_id) INCLUDE (total);", code_language="sql"),
            SlideContent(index=4, kind=SlideKind.COMPARISON, badge="03", headline="Heap Lookup vs Index-Only", body="Fewer random reads.", comparison_left="Heap fetch per row", comparison_right="Zero heap fetches"),
            SlideContent(index=5, kind=SlideKind.BODY, badge="04", headline="Check Buffers in EXPLAIN", body="Watch shared hit vs read counts."),
            SlideContent(index=6, kind=SlideKind.CTA, badge="SAVE", headline="Follow for Full-Stack Notes", body="Bookmark for your next code review."),
        ],
    )


def test_render_carousel_exports_exact_1080x1350_pngs_and_pdf(tmp_path: Path):
    layout_pin = _make_pin(tmp_path / "layout.png", bg=(244, 244, 251), accent=(91, 70, 246), pin_id="pin_layout")
    palette_pin = _make_pin(tmp_path / "palette.png", bg=(13, 17, 23), accent=(184, 255, 46), pin_id="pin_dark")
    palette = extract_palette_from_pin(palette_pin, pillar=PillarId.BACKEND)
    bp = _sample_blueprint()
    tpl_dir = compile_blueprint_to_template(bp, tmp_path / "tpl")
    brand = BrandConfig(author_name="Priya Dev", author_title="Staff SWE", linkedin_handle="@priyadev", cta_text="Follow for more!")
    html = render_deck_html(tpl_dir, _sample_deck(), palette, brand)

    qa = run_visual_qa(html, template_id=bp.template_id, polarity=palette.polarity, expected_slides=6)
    assert qa.passed, f"QA unexpectedly failed: {qa.issues}"

    out = render_carousel(html, tmp_path / "rendered")
    assert len(out.slide_paths) == 6
    for p in out.slide_paths:
        assert p.exists()
        with Image.open(p) as im:
            assert im.size == (1080, 1350)
    assert out.pdf_path.exists()
    assert out.pdf_path.read_bytes().startswith(b"%PDF")

    report = build_comparison_sheet(
        layout_pin=layout_pin,
        palette_pin=palette_pin,
        blueprint=bp,
        palette=palette,
        slide_paths=out.slide_paths,
        qa_passed=qa.passed,
        out_dir=tmp_path / "rendered",
    )
    assert report.comparison_image_path.exists()
    assert (tmp_path / "rendered" / "comparison_report.json").exists()
    assert report.palette_match_ratio >= 0.5
    assert report.missing_swatches == []


def test_visual_qa_fails_on_overflowing_text(tmp_path: Path):
    palette_pin = _make_pin(tmp_path / "palette.png", bg=(244, 244, 251), accent=(91, 70, 246), pin_id="pin_light")
    palette = extract_palette_from_pin(palette_pin, pillar=PillarId.FRONTEND)
    bp = _sample_blueprint()
    tpl_dir = compile_blueprint_to_template(bp, tmp_path / "tpl")
    brand = BrandConfig(author_name="Priya Dev", author_title="Staff SWE", linkedin_handle="@priyadev", cta_text="Follow for more!")
    html = render_deck_html(tpl_dir, _sample_deck(long_overflow=True), palette, brand)

    qa = run_visual_qa(html, template_id=bp.template_id, polarity=palette.polarity, expected_slides=6)
    assert qa.passed is False
    assert any("overflow" in issue.lower() for issue in qa.issues)
