from pathlib import Path
import pytest
from pydantic import ValidationError

from carousel_engine.config import contrast_ratio, load_brand_config, load_palettes, save_palettes
from carousel_engine.models import (
    BrandConfig,
    CarouselDeck,
    LayoutBlueprint,
    PaletteSpec,
    PillarId,
    Polarity,
    SlideContent,
    SlideKind,
)


def test_contrast_ratio_black_white():
    assert contrast_ratio("#000000", "#FFFFFF") == pytest.approx(21.0, rel=1e-2)
    assert contrast_ratio("#FFFFFF", "#FFFFFF") == pytest.approx(1.0, rel=1e-3)


def test_palette_spec_requires_source_pin_and_swatches_and_valid_hex():
    with pytest.raises(ValidationError):
        PaletteSpec(
            pillar=PillarId.BACKEND,
            name="Bad",
            polarity=Polarity.DARK,
            source_pin_id="",
            extracted_swatches=[],
            bg_canvas="#0B0F19",
            bg_surface="#111827",
            bg_card="#161E2E",
            bg_glass="rgba(22,30,46,0.72)",
            text_primary="#F8FAFC",
            text_secondary="#94A3B8",
            accent="#A3E635",
            accent_glow="rgba(163,230,53,0.28)",
            border_subtle="#273244",
            code_theme="tokyo-night",
        )


def test_load_palettes_validates_wcag_aa_and_saves_roundtrip(tmp_path: Path):
    good = PaletteSpec(
        pillar=PillarId.BACKEND,
        name="Obsidian Lime",
        polarity=Polarity.DARK,
        source_pin_id="pin_obs_lime",
        extracted_swatches=["#0D1117", "#161B22", "#B8FF2E", "#F0F6FC"],
        bg_canvas="#0D1117",
        bg_surface="#131922",
        bg_card="#161B22",
        bg_glass="rgba(22,27,34,0.78)",
        text_primary="#F0F6FC",
        text_secondary="#9CA3AF",
        accent="#B8FF2E",
        accent_glow="rgba(184,255,46,0.24)",
        border_subtle="#263042",
        code_theme="tokyo-night",
    )
    yaml_path = tmp_path / "topic_palettes.yaml"
    save_palettes({PillarId.BACKEND: good}, yaml_path)
    loaded = load_palettes(yaml_path)
    assert loaded[PillarId.BACKEND].source_pin_id == "pin_obs_lime"
    assert contrast_ratio(loaded[PillarId.BACKEND].text_primary, loaded[PillarId.BACKEND].bg_canvas) >= 4.5

    low_contrast = good.model_copy(update={"text_primary": "#1A202C"})
    save_palettes({PillarId.BACKEND: low_contrast}, yaml_path)
    with pytest.raises(ValueError, match="contrast"):
        load_palettes(yaml_path)


def test_carousel_deck_enforces_slide_count_bounds():
    slides = [
        SlideContent(index=i, kind=SlideKind.BODY, headline=f"Slide {i}", body="Clear short takeaway")
        for i in range(1, 7)
    ]
    deck = CarouselDeck(
        topic="Postgres Indexes",
        pillar=PillarId.BACKEND,
        caption="Hook\n\nTakeaway\n\nQuestion?",
        slides=slides,
    )
    assert len(deck.slides) == 6
    single_deck = CarouselDeck(
        topic="Single Focus Pattern",
        pillar=PillarId.FRONTEND,
        caption="Hook\n\nTakeaway\n\nQuestion?",
        slides=slides[:1],
    )
    assert len(single_deck.slides) == 1

    with pytest.raises(ValidationError):
        CarouselDeck(topic="Empty", pillar=PillarId.BACKEND, caption="Hi", slides=[])
    with pytest.raises(ValidationError):
        CarouselDeck(topic="Too long", pillar=PillarId.BACKEND, caption="Hi", slides=slides + slides[:2])


def test_brand_config_loads_yaml(tmp_path: Path):
    cfg_path = tmp_path / "brand.yaml"
    cfg_path.write_text(
        "author_name: Alex Dev\nauthor_title: Staff Full-Stack Engineer\nlinkedin_handle: '@alexdev'\ncta_text: Save this post & follow for daily architecture notes.\n",
        encoding="utf-8",
    )
    brand = load_brand_config(cfg_path)
    assert brand.author_name == "Alex Dev"
