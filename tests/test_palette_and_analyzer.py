from pathlib import Path
from PIL import Image, ImageDraw
import pytest

from carousel_engine.config import contrast_ratio
from carousel_engine.models import LayoutBlueprint, PillarId, PinAsset, Polarity
from carousel_engine.templates.analyzer import (
    BlueprintParseError,
    OfflineFallbackVisionBackend,
    analyze_pin_to_blueprint,
)
from carousel_engine.templates.palette_extractor import extract_palette_from_pin


class _StubVisionBackend:
    def __init__(self, response: str) -> None:
        self.response = response
        self.prompts: list[str] = []

    def analyze_image(self, image_bytes: bytes, mime_type: str, prompt: str) -> str:
        self.prompts.append(prompt)
        return self.response


def _make_obsidian_lime_pin(path: Path) -> PinAsset:
    img = Image.new("RGB", (600, 750), (255, 255, 255))  # White browser margin outside
    draw = ImageDraw.Draw(img)
    # Main obsidian card interior
    draw.rectangle([50, 60, 550, 690], fill=(13, 17, 23))
    # Subtle darker/elevated card surface
    draw.rectangle([80, 120, 520, 480], fill=(22, 29, 41))
    # Crisp electric lime accent blocks
    draw.rectangle([80, 510, 290, 575], fill=(184, 255, 46))
    draw.rectangle([80, 90, 190, 108], fill=(184, 255, 46))
    # Light crisp headline bars
    draw.rectangle([80, 160, 460, 195], fill=(241, 245, 249))
    img.save(path)
    return PinAsset(pin_id="pin_obs_lime", source="local", title="Obsidian Lime", local_path=path)


def _make_frost_violet_pin(path: Path) -> PinAsset:
    img = Image.new("RGB", (600, 750), (244, 244, 251))
    draw = ImageDraw.Draw(img)
    draw.rectangle([60, 90, 540, 650], fill=(255, 255, 255))
    draw.rectangle([85, 130, 320, 180], fill=(91, 70, 246))
    draw.rectangle([85, 210, 480, 245], fill=(24, 24, 48))
    img.save(path)
    return PinAsset(pin_id="pin_frost_violet", source="local", title="Frost Violet", local_path=path)


def test_extract_palette_from_dark_pin_preserves_obsidian_and_lime_accent(tmp_path: Path):
    pin = _make_obsidian_lime_pin(tmp_path / "obs_lime.png")
    pal = extract_palette_from_pin(pin, pillar=PillarId.BACKEND)
    assert pal.source_pin_id == "pin_obs_lime"
    assert pal.polarity == Polarity.DARK
    assert contrast_ratio(pal.text_primary, pal.bg_canvas) >= 4.5
    assert contrast_ratio(pal.text_primary, pal.bg_card) >= 4.5
    # Verify accent stays green-lime vibrant rather than grey/white average
    r, g, b = int(pal.accent[1:3], 16), int(pal.accent[3:5], 16), int(pal.accent[5:7], 16)
    assert g > 200 and g > b + 100
    assert len(pal.extracted_swatches) >= 3


def test_extract_palette_from_light_pin_detects_light_polarity_and_violet_accent(tmp_path: Path):
    pin = _make_frost_violet_pin(tmp_path / "frost_violet.png")
    pal = extract_palette_from_pin(pin, pillar=PillarId.FRONTEND)
    assert pal.source_pin_id == "pin_frost_violet"
    assert pal.polarity == Polarity.LIGHT
    assert contrast_ratio(pal.text_primary, pal.bg_canvas) >= 4.5
    # Dominant canvas stays very bright
    r, g, b = int(pal.bg_canvas[1:3], 16), int(pal.bg_canvas[3:5], 16), int(pal.bg_canvas[5:7], 16)
    assert min(r, g, b) > 215
    # Accent preserves deep violet/indigo hue
    ar, ag, ab = int(pal.accent[1:3], 16), int(pal.accent[3:5], 16), int(pal.accent[5:7], 16)
    assert ab > ag + 80


def test_extract_palette_handles_midtone_lavender_backdrop_with_white_cards(tmp_path: Path):
    img = Image.new("RGB", (600, 750), (136, 122, 228))  # #887AE4 midtone lavender backdrop
    draw = ImageDraw.Draw(img)
    # Two prominent crisp frost-white inner cards + royal violet pills
    draw.rectangle([70, 140, 285, 600], fill=(246, 244, 253))
    draw.rectangle([315, 140, 530, 600], fill=(246, 244, 253))
    draw.rectangle([105, 210, 250, 260], fill=(102, 67, 217))
    draw.rectangle([350, 210, 495, 260], fill=(102, 67, 217))
    path = tmp_path / "midtone_lavender.png"
    img.save(path)
    pin = PinAsset(pin_id="pin_mid_lav", source="local", title="Mid Lavender", local_path=path)

    pal = extract_palette_from_pin(pin, pillar=PillarId.FRONTEND)
    assert pal.polarity == Polarity.LIGHT
    assert contrast_ratio(pal.text_primary, pal.bg_canvas) >= 4.5
    assert contrast_ratio(pal.text_primary, pal.bg_card) >= 4.5
    # Royal violet accent preserved (blue > green + 70)
    ar, ag, ab = int(pal.accent[1:3], 16), int(pal.accent[3:5], 16), int(pal.accent[5:7], 16)
    assert ab > ag + 70


def test_extract_palette_prefers_dark_majority_and_chromatic_lime_in_mixed_grid(tmp_path: Path):
    img = Image.new("RGB", (600, 750), (14, 18, 16))
    draw = ImageDraw.Draw(img)
    # Simulate dark cards split across subtle dark tones + 1 uniform cream tile + lime accent
    draw.rectangle([0, 0, 200, 250], fill=(10, 14, 12))
    draw.rectangle([200, 0, 400, 250], fill=(20, 24, 22))
    draw.rectangle([400, 0, 600, 250], fill=(28, 34, 30))
    draw.rectangle([0, 250, 200, 500], fill=(16, 20, 18))
    draw.rectangle([200, 250, 460, 520], fill=(229, 227, 223))  # 1 large uniform cream tile
    draw.rectangle([40, 560, 170, 610], fill=(164, 214, 32))    # lime accent
    path = tmp_path / "mixed_grid.png"
    img.save(path)
    pin = PinAsset(pin_id="pin_mixed_grid", source="local", title="Mixed Grid", local_path=path)

    pal = extract_palette_from_pin(pin, pillar=PillarId.BACKEND)
    assert pal.polarity == Polarity.DARK
    ar, ag, ab = int(pal.accent[1:3], 16), int(pal.accent[3:5], 16), int(pal.accent[5:7], 16)
    assert ag > 160 and ag > ab + 80


def test_analyze_pin_strips_markdown_fences_and_validates_collage_isolation(tmp_path: Path):
    pin = _make_obsidian_lime_pin(tmp_path / "pin.png")
    fenced_json = """```json
    {
      "template_id": "tpl_editorial_1",
      "archetype": "editorial_grid",
      "source_pin_id": "pin_obs_lime",
      "was_collage_isolated": true,
      "header_alignment": "left",
      "padding_px": 72,
      "card_radius_px": 16,
      "border_style": "hairline",
      "background_effect": "solid_editorial",
      "headline_scale": "2xl",
      "badge_style": "pill",
      "artwork_slot": "right_split",
      "footer_style": "minimal_handle"
    }
    ```"""
    backend = _StubVisionBackend(fenced_json)
    blueprint = analyze_pin_to_blueprint(pin, backend=backend)
    assert isinstance(blueprint, LayoutBlueprint)
    assert blueprint.was_collage_isolated is True
    assert blueprint.archetype == "editorial_grid"
    assert "single" in backend.prompts[0].lower() and "collage" in backend.prompts[0].lower()


def test_analyze_pin_raises_blueprint_parse_error_on_invalid_json(tmp_path: Path):
    pin = _make_obsidian_lime_pin(tmp_path / "pin.png")
    backend = _StubVisionBackend("Here is my analysis: {invalid json")
    with pytest.raises(BlueprintParseError):
        analyze_pin_to_blueprint(pin, backend=backend)


def test_offline_fallback_vision_backend_produces_valid_blueprint(tmp_path: Path):
    pin = _make_frost_violet_pin(tmp_path / "pin.png")
    blueprint = analyze_pin_to_blueprint(pin, backend=OfflineFallbackVisionBackend())
    assert blueprint.source_pin_id == "pin_frost_violet"
    assert blueprint.archetype in {"soft_aura_glass", "editorial_grid", "navy_case_study", "tech_dot_grid", "custom"}
