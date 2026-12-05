from pathlib import Path
from PIL import Image, ImageDraw

from carousel_engine.models import LayoutBlueprint, PillarId, PinAsset
from carousel_engine.renderer.comparison import build_comparison_sheet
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


def test_build_comparison_sheet_verifies_image_swatches_pure_pil(tmp_path: Path):
    layout_pin = _make_pin(tmp_path / "layout.png", bg=(244, 244, 251), accent=(91, 70, 246), pin_id="pin_layout")
    palette_pin = _make_pin(tmp_path / "palette.png", bg=(13, 17, 23), accent=(184, 255, 46), pin_id="pin_dark")
    palette = extract_palette_from_pin(palette_pin, pillar=PillarId.BACKEND)
    bp = _sample_blueprint()

    slides_dir = tmp_path / "rendered"
    slides_dir.mkdir(parents=True, exist_ok=True)
    slide_paths: list[Path] = []
    for i in range(1, 4):
        sp = slides_dir / f"slide_{i:02d}.png"
        slide = Image.new("RGB", (1080, 1350), (13, 17, 23))
        draw = ImageDraw.Draw(slide)
        draw.rectangle([80, 120, 1000, 900], fill=(22, 29, 41))
        draw.rectangle([80, 960, 480, 1040], fill=(184, 255, 46))
        draw.rectangle([80, 1100, 720, 1140], fill=(248, 250, 252))
        slide.save(sp)
        slide_paths.append(sp)

    report = build_comparison_sheet(
        layout_pin=layout_pin,
        palette_pin=palette_pin,
        blueprint=bp,
        palette=palette,
        slide_paths=slide_paths,
        qa_passed=True,
        out_dir=slides_dir,
    )
    assert report.comparison_image_path.exists()
    assert (slides_dir / "comparison_report.json").exists()
    assert report.palette_match_ratio >= 0.5
    assert report.missing_swatches == []
