from pathlib import Path
import re
from PIL import Image, ImageDraw
import pytest

from carousel_engine.extraction.layout_extractor import OfflineDesignAnalyzer, extract_references
from carousel_engine.generators.gemini_antigravity import build_gemini_3input_prompt
from carousel_engine.models import (
    BrandConfig,
    DaySlotKind,
    ExperimentalFormat,
    FluxCarouselJob,
    PillarId,
    PinAsset,
    ToolMention,
    TrendDomain,
)
from carousel_engine.prompt_engineer.engine import (
    PromptEngineeringError,
    compute_dynamic_slide_count,
    engineer_flux_carousel_job,
    hex_to_descriptive_color,
)

HEX_TOKEN_RE = re.compile(r"#[0-9A-Fa-f]{6}\b")


class _StubPromptEngineer:
    def __init__(self, response: str) -> None:
        self.response = response
        self.calls: list[tuple[str, int, int]] = []

    def generate_prompts(self, prompt: str, layout_image_bytes: bytes, palette_image_bytes: bytes) -> str:
        self.calls.append((prompt, len(layout_image_bytes), len(palette_image_bytes)))
        return self.response


def _sample_refs(tmp_path: Path):
    lpath = tmp_path / "layout.png"
    ppath = tmp_path / "palette.png"
    im1 = Image.new("RGB", (600, 750), (244, 244, 251))
    ImageDraw.Draw(im1).rectangle([80, 120, 520, 420], fill=(255, 255, 255))
    im1.save(lpath)
    im2 = Image.new("RGB", (600, 750), (13, 17, 23))
    d2 = ImageDraw.Draw(im2)
    d2.rectangle([70, 90, 530, 420], fill=(22, 29, 41))
    d2.rectangle([70, 480, 320, 550], fill=(184, 255, 46))
    im2.save(ppath)
    return extract_references(
        layout_pin=PinAsset(pin_id="pin_l", source="local", title="Layout", local_path=lpath),
        palette_pin=PinAsset(pin_id="pin_p", source="local", title="Palette", local_path=ppath),
        pillar=PillarId.BACKEND,
        out_dir=tmp_path / "refs",
        backend=OfflineDesignAnalyzer(),
    )


def test_engineer_flux_carousel_job_sends_both_images_and_parses_fenced_json(tmp_path: Path):
    refs = _sample_refs(tmp_path)
    brand = BrandConfig(author_name="Priya Dev", author_title="Staff SWE", linkedin_handle="@priyadev", cta_text="Follow for notes")
    slides_json = ",\n".join(
        [
            f'{{"index": {i}, "kind": "{("cover" if i == 1 else "cta" if i == 6 else "body")}", '
            f'"quoted_headline": "Slide {i} Title", "quoted_body": "Short insight {i}", '
            f'"tech_visual_prop": "isometric database node", '
            f'"kontext_prompt": "Recreate exact layout with \\"Slide {i} Title\\" in {refs.palette.accent}", '
            f'"dual_adapter_prompt": "Editorial slide reading \\"Slide {i} Title\\" in {refs.palette.bg_canvas}", '
            f'"negative_prompt": "blurry text, watermark"}}'
            for i in range(1, 7)
        ]
    )
    stub = _StubPromptEngineer(
        f'```json\n{{"caption": "Hook\\n\\nTakeaway\\n\\nQuestion?", "slides": [{slides_json}]}}\n```'
    )
    job = engineer_flux_carousel_job("Postgres Connection Pooling", refs, brand=brand, backend=stub)

    assert isinstance(job, FluxCarouselJob)
    assert len(job.slides) == 6
    assert len(stub.calls) == 1
    sent_prompt, layout_sz, pal_sz = stub.calls[0]
    assert layout_sz > 0 and pal_sz > 0
    assert "image 1" in sent_prompt.lower() and "image 2" in sent_prompt.lower()
    # Hex codes injected by an LLM backend must be stripped before reaching FLUX
    for slide in job.slides:
        assert not HEX_TOKEN_RE.search(slide.kontext_prompt)
        assert not HEX_TOKEN_RE.search(slide.dual_adapter_prompt)
    assert (tmp_path / "refs" / "flux_job.json").exists()


def test_engineer_flux_carousel_job_offline_uses_hex_free_palette_and_concise_copy(tmp_path: Path):
    refs = _sample_refs(tmp_path)
    brand = BrandConfig(author_name="Priya Dev", author_title="Staff SWE", linkedin_handle="@priyadev", cta_text="Follow for notes")
    job = engineer_flux_carousel_job("Postgres Connection Pooling", refs, brand=brand, offline=True)

    assert 6 <= len(job.slides) <= 8
    accent_desc = hex_to_descriptive_color(refs.palette.accent)
    canvas_desc = hex_to_descriptive_color(refs.palette.bg_canvas)
    for slide in job.slides:
        assert len(slide.quoted_headline.split()) <= 4
        assert len(slide.quoted_body.split()) <= 6
        assert not HEX_TOKEN_RE.search(slide.kontext_prompt)
        assert not HEX_TOKEN_RE.search(slide.dual_adapter_prompt)
    cover = job.slides[0]
    assert f'"{cover.quoted_headline}"' in cover.kontext_prompt
    assert accent_desc in cover.kontext_prompt
    assert canvas_desc in cover.dual_adapter_prompt
    assert "Priya Dev" in job.slides[-1].kontext_prompt


def test_engineer_flux_carousel_job_rejects_malformed_json(tmp_path: Path):
    refs = _sample_refs(tmp_path)
    brand = BrandConfig(author_name="Priya Dev", author_title="Staff SWE", linkedin_handle="@priyadev", cta_text="Follow")
    with pytest.raises(PromptEngineeringError):
        engineer_flux_carousel_job("Postgres", refs, brand=brand, backend=_StubPromptEngineer("{bad json"))


def test_dynamic_slide_count_and_tool_logos_scale_by_content(tmp_path: Path):
    refs = _sample_refs(tmp_path)
    brand = BrandConfig(author_name="Priya Dev", author_title="Staff SWE", linkedin_handle="@priyadev", cta_text="Follow")
    ui_tools = [
        ToolMention(name="shadcn/ui", domain="ui.shadcn.com", tagline="Copy-paste accessible UI", logo_cue="monochrome slash box badge"),
        ToolMention(name="Magic UI", domain="magicui.design", tagline="Animated bento components", logo_cue="sparkle prism vector icon"),
    ]

    assert compute_dynamic_slide_count("Single security alert", slot_kind=DaySlotKind.RICH_TREND) == 1
    assert (
        compute_dynamic_slide_count(
            "UI/UX Component Stack",
            slot_kind=DaySlotKind.RICH_TREND,
            domain=TrendDomain.UI_UX,
            tool_mentions=ui_tools,
        )
        == 4
    )
    assert (
        compute_dynamic_slide_count(
            "Quick Contrarian",
            slot_kind=DaySlotKind.EXPERIMENTAL,
            experimental_format=ExperimentalFormat.CONTRARIAN_TAKE,
        )
        == 1
    )

    single_job = engineer_flux_carousel_job(
        "Minimal Focus Rule",
        refs,
        brand=brand,
        slot_kind=DaySlotKind.RICH_TREND,
        offline=True,
    )
    assert len(single_job.slides) == 1

    showcase_job = engineer_flux_carousel_job(
        "UI/UX Component Stack",
        refs,
        brand=brand,
        slot_kind=DaySlotKind.RICH_TREND,
        domain=TrendDomain.UI_UX,
        tool_mentions=ui_tools,
        offline=True,
    )
    assert len(showcase_job.slides) == 4
    assert "shadcn/ui" in showcase_job.slides[1].kontext_prompt
    gemini_prompt = build_gemini_3input_prompt(showcase_job.slides[1], showcase_job)
    assert "TOOL LOGOS & NAMES" in gemini_prompt
    assert "shadcn/ui" in gemini_prompt
