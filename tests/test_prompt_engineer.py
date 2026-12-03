from pathlib import Path
from PIL import Image, ImageDraw
import pytest

from carousel_engine.extraction.layout_extractor import OfflineDesignAnalyzer, extract_references
from carousel_engine.models import BrandConfig, FluxCarouselJob, PillarId, PinAsset
from carousel_engine.prompt_engineer.engine import (
    PromptEngineeringError,
    engineer_flux_carousel_job,
)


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
    assert refs.palette.bg_canvas in sent_prompt and refs.palette.accent in sent_prompt
    assert (tmp_path / "refs" / "flux_job.json").exists()


def test_engineer_flux_carousel_job_offline_embeds_layout_ui_and_extracted_palette(tmp_path: Path):
    refs = _sample_refs(tmp_path)
    brand = BrandConfig(author_name="Priya Dev", author_title="Staff SWE", linkedin_handle="@priyadev", cta_text="Follow for notes")
    job = engineer_flux_carousel_job("Postgres Connection Pooling", refs, brand=brand, offline=True)

    assert 6 <= len(job.slides) <= 8
    cover = job.slides[0]
    assert f'"{cover.quoted_headline}"' in cover.kontext_prompt
    assert refs.palette.accent in cover.kontext_prompt
    assert refs.palette.bg_canvas in cover.dual_adapter_prompt
    assert "@priyadev" in job.slides[-1].kontext_prompt


def test_engineer_flux_carousel_job_rejects_malformed_json(tmp_path: Path):
    refs = _sample_refs(tmp_path)
    brand = BrandConfig(author_name="Priya Dev", author_title="Staff SWE", linkedin_handle="@priyadev", cta_text="Follow")
    with pytest.raises(PromptEngineeringError):
        engineer_flux_carousel_job("Postgres", refs, brand=brand, backend=_StubPromptEngineer("{bad json"))
