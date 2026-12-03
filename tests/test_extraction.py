from pathlib import Path
from PIL import Image, ImageDraw
import pytest

from carousel_engine.extraction.layout_extractor import (
    DesignExtractionError,
    OfflineDesignAnalyzer,
    analyze_pixels_structure,
    extract_canny_edges,
    extract_references,
    isolate_and_analyze_layout,
)
from carousel_engine.models import ExtractedReferences, PillarId, PinAsset


class _StubDesignAnalyzer:
    def __init__(self, payload: str) -> None:
        self.payload = payload
        self.prompts: list[str] = []

    def analyze_image(self, image_bytes: bytes, mime_type: str, prompt: str) -> str:
        self.prompts.append(prompt)
        return self.payload


def _make_collage_banner(path: Path) -> PinAsset:
    img = Image.new("RGB", (900, 500), (95, 78, 175))
    draw = ImageDraw.Draw(img)
    # Marketing text on left, crisp white single card mockup on right
    draw.rectangle([40, 180, 320, 260], fill=(255, 255, 255))
    draw.rectangle([480, 80, 630, 270], fill=(248, 248, 255))
    draw.rectangle([500, 120, 610, 155], fill=(20, 20, 40))
    draw.rectangle([660, 80, 810, 270], fill=(24, 24, 34))
    img.save(path)
    return PinAsset(pin_id="pin_collage", source="local", title="Collage", local_path=path)


def _make_palette_pin(path: Path) -> PinAsset:
    img = Image.new("RGB", (600, 750), (13, 17, 23))
    draw = ImageDraw.Draw(img)
    draw.rectangle([70, 90, 530, 420], fill=(22, 29, 41))
    draw.rectangle([70, 480, 320, 550], fill=(184, 255, 46))
    img.save(path)
    return PinAsset(pin_id="pin_obsidian", source="local", title="Obsidian", local_path=path)


def test_isolate_and_analyze_layout_crops_single_card_to_896x1120_and_generates_canny(tmp_path: Path):
    pin = _make_collage_banner(tmp_path / "collage.png")
    fenced = """```json
    {
      "source_pin_id": "pin_collage",
      "is_collage": true,
      "primary_card_box": {"x_min": 0.53, "y_min": 0.16, "x_max": 0.70, "y_max": 0.54},
      "design_archetype": "soft_aura_minimal_card",
      "typography_style": "Bold geometric sans-serif title centered with clean grey body copy",
      "ui_elements": ["frosted aura corner glow", "top pill badge", "bottom handle and circular arrow button"],
      "surface_texture": "smooth matte frost surface with subtle violet corner blur",
      "illustration_style": "minimal soft 3D abstract accent",
      "spatial_zones": {"header": "top 15%", "title": "middle 35%", "footer": "bottom 12%"},
      "background_notes": "Clean single card isolated from 6-card Figma promo collage"
    }
    ```"""
    backend = _StubDesignAnalyzer(fenced)
    ref_path, canny_path, analysis = isolate_and_analyze_layout(pin, tmp_path / "refs", backend=backend)

    assert ref_path.exists()
    assert canny_path.exists()
    with Image.open(ref_path) as im:
        assert im.size == (896, 1120)
    with Image.open(canny_path) as cim:
        assert cim.size == (896, 1120)
    assert analysis.is_collage is True
    assert "frosted aura corner glow" in analysis.ui_elements
    assert "ui elements" in backend.prompts[0].lower() and "collage" in backend.prompts[0].lower()


def test_isolate_raises_design_extraction_error_on_malformed_json(tmp_path: Path):
    pin = _make_collage_banner(tmp_path / "collage.png")
    with pytest.raises(DesignExtractionError):
        isolate_and_analyze_layout(pin, tmp_path / "refs", backend=_StubDesignAnalyzer("not valid json"))


def test_extract_references_combines_layout_pin_and_palette_pin(tmp_path: Path):
    layout_pin = _make_collage_banner(tmp_path / "layout.png")
    palette_pin = _make_palette_pin(tmp_path / "palette.png")
    refs = extract_references(
        layout_pin=layout_pin,
        palette_pin=palette_pin,
        pillar=PillarId.BACKEND,
        out_dir=tmp_path / "refs",
        backend=OfflineDesignAnalyzer(),
    )
    assert isinstance(refs, ExtractedReferences)
    assert refs.layout_pin_id == "pin_collage"
    assert refs.palette_pin_id == "pin_obsidian"
    assert refs.palette.source_pin_id == "pin_obsidian"
    assert (tmp_path / "refs" / "layout_spec.json").exists()
    assert (tmp_path / "refs" / "palette_spec.json").exists()
    assert (tmp_path / "refs" / "refs_manifest.json").exists()


def test_extract_canny_edges_produces_grayscale_edges():
    img = Image.new("RGB", (200, 250), (15, 20, 30))
    draw = ImageDraw.Draw(img)
    draw.rectangle([40, 50, 160, 200], outline=(240, 240, 240), width=4)
    edges = extract_canny_edges(img)
    assert edges.size == (200, 250)
    assert max(edges.convert("L").getdata()) > 100


def test_analyze_pixels_structure_measures_alignment_bands_and_bbox():
    # White portrait card with left-aligned header/headline blocks + bottom-right visual prop
    img = Image.new("RGB", (400, 500), (255, 255, 255))
    draw = ImageDraw.Draw(img)
    draw.rectangle([40, 40, 160, 65], fill=(30, 35, 50))
    draw.rectangle([40, 120, 260, 290], fill=(20, 24, 38))
    draw.rectangle([200, 310, 395, 440], fill=(15, 18, 25))
    draw.rectangle([40, 445, 140, 465], fill=(40, 45, 70))

    metrics = analyze_pixels_structure(img)
    assert metrics["alignment"] == "left-aligned"
    assert metrics["corner_rgb"] == [255, 255, 255]
    assert metrics["foreground_bbox"]["x_min"] <= 0.12
    assert metrics["band_activity"]["headline"] > 0.25
    assert metrics["band_activity"]["visual_body"] > 0.20

    import json, io
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    parsed = json.loads(OfflineDesignAnalyzer().analyze_image(buf.getvalue(), "image/png", ""))
    assert "left-aligned" in parsed["typography_style"].lower()
    assert "pixel" in parsed["background_notes"].lower()
