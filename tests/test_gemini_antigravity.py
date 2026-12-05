import base64
import io
import json
from pathlib import Path

from PIL import Image
import httpx
import pytest
import respx

from carousel_engine.extraction.layout_extractor import OfflineDesignAnalyzer, extract_references
from carousel_engine.generators.gemini_antigravity import (
    AntigravityAutomationError,
    AntigravityConversationClient,
    DEFAULT_GEMINI_IMAGE_MODEL,
    GeminiApiCliImageBackend,
    build_gemini_3input_prompt,
    export_gemini_antigravity_manifest,
    generate_gemini_carousel,
    load_image_generation_skills,
)
from carousel_engine.models import BrandConfig, PillarId, PinAsset
from carousel_engine.prompt_engineer.engine import engineer_flux_carousel_job


def _make_job(tmp_path: Path):
    lpath = tmp_path / "layout_pin.png"
    ppath = tmp_path / "palette_pin.png"
    Image.new("RGB", (896, 1120), (255, 255, 255)).save(lpath)
    Image.new("RGB", (896, 1120), (7, 7, 7)).save(ppath)
    refs = extract_references(
        layout_pin=PinAsset(pin_id="l1", source="local", title="L", local_path=lpath),
        palette_pin=PinAsset(pin_id="p1", source="local", title="P", local_path=ppath),
        pillar=PillarId.BACKEND,
        out_dir=tmp_path / "refs",
        backend=OfflineDesignAnalyzer(),
    )
    brand = BrandConfig(author_name="Priya Dev", author_title="Staff SWE", linkedin_handle="@priyadev", cta_text="Follow")
    return engineer_flux_carousel_job("PostgreSQL Connection Pooling", refs, brand=brand, offline=True)


def test_load_image_generation_skills_collects_markdown_rules(tmp_path: Path):
    skills_dir = tmp_path / ".agents" / "skills"
    (skills_dir / "flux-carousel-prompt-engineer").mkdir(parents=True)
    (skills_dir / "flux-carousel-prompt-engineer" / "SKILL.md").write_text("# Prompt Skill\nKeep headlines crisp.", encoding="utf-8")
    (skills_dir / "gemini-antigravity-carousel").mkdir(parents=True)
    (skills_dir / "gemini-antigravity-carousel" / "SKILL.md").write_text("# Gemini Skill\nRender 4:5 slides.", encoding="utf-8")

    bundle = load_image_generation_skills(skills_dir)
    assert "Keep headlines crisp." in bundle
    assert "Render 4:5 slides." in bundle


def test_build_gemini_3input_prompt_binds_both_images_palette_and_skills(tmp_path: Path):
    job = _make_job(tmp_path)
    prompt = build_gemini_3input_prompt(
        job.slides[0],
        job=job,
        skills_context="Skill Rule: Preserve left-aligned display hierarchy.",
    )
    assert "image 1" in prompt.lower()
    assert "image 2" in prompt.lower()
    assert job.slides[0].quoted_headline in prompt
    assert job.palette.accent in prompt
    assert "Preserve left-aligned display hierarchy." in prompt


def test_generate_gemini_carousel_saves_1080x1350_slides_and_pdf(tmp_path: Path):
    job = _make_job(tmp_path)
    buf = io.BytesIO()
    Image.new("RGB", (896, 1120), (10, 20, 12)).save(buf, format="PNG")
    raw_png = buf.getvalue()

    class _StubGeminiBackend:
        def __init__(self) -> None:
            self.calls: list[tuple[str, int, int]] = []

        def generate_slide_image(self, prompt: str, layout_bytes: bytes, palette_bytes: bytes) -> bytes:
            self.calls.append((prompt, len(layout_bytes), len(palette_bytes)))
            return raw_png

    backend = _StubGeminiBackend()
    out_dir = tmp_path / "gemini_out"
    paths, pdf_path = generate_gemini_carousel(job, out_dir=out_dir, backend=backend)

    assert len(paths) == 6
    assert len(backend.calls) == 6
    assert all(p[1] > 0 and p[2] > 0 for p in backend.calls)
    with Image.open(paths[0]) as im:
        assert im.size == (1080, 1350)
    assert pdf_path.exists()
    assert (out_dir / "gemini_manifest.json").exists()


@respx.mock
def test_antigravity_conversation_client_creates_automation_conversation(tmp_path: Path):
    job = _make_job(tmp_path)
    manifest = export_gemini_antigravity_manifest(job, out_dir=tmp_path / "agy_out", model="gemini-2.5-flash-image")
    assert manifest.exists()

    route = respx.post("http://127.0.0.1:43210/product.v1.ConversationService/CreateConversation").mock(
        return_value=httpx.Response(200, json={"conversation": {"id": "conv-123", "title": "Carousel Automation"}})
    )
    client = AntigravityConversationClient(
        ls_address="127.0.0.1:43210",
        csrf_token="tok-xyz",
        project_id="proj-1",
    )
    result = client.create_carousel_task(job, manifest_path=manifest)
    assert route.called
    assert result["conversation"]["id"] == "conv-123"


def test_antigravity_conversation_client_from_env_errors_when_unconfigured(monkeypatch):
    monkeypatch.delenv("ANTIGRAVITY_LS_ADDRESS", raising=False)
    monkeypatch.delenv("ANTIGRAVITY_CSRF_TOKEN", raising=False)
    with pytest.raises(AntigravityAutomationError):
        AntigravityConversationClient.from_env()


def test_gemini_api_cli_backend_passes_two_refs_prompt_and_4_5_aspect(tmp_path: Path):
    from types import SimpleNamespace

    assert DEFAULT_GEMINI_IMAGE_MODEL == "gemini-nano-banana-2.1"
    lpath = tmp_path / "layout_ref.png"
    ppath = tmp_path / "palette_ref.jpg"
    Image.new("RGB", (600, 750), (250, 250, 250)).save(lpath)
    Image.new("RGB", (600, 750), (10, 12, 14)).save(ppath)

    buf = io.BytesIO()
    Image.new("RGB", (1080, 1350), (8, 12, 10)).save(buf, format="PNG")
    out_png = buf.getvalue()

    calls: list[list[str]] = []

    def _fake_run(cmd, **kwargs):
        calls.append(cmd)
        out_flag_idx = cmd.index("--out")
        Path(cmd[out_flag_idx + 1]).write_bytes(out_png)
        return SimpleNamespace(returncode=0, stdout=cmd[out_flag_idx + 1], stderr="")

    backend = GeminiApiCliImageBackend(
        layout_ref_path=lpath,
        palette_ref_path=ppath,
        model="gemini-3-pro-image",
        cli_bin="gemini-api",
        runner=_fake_run,
    )
    raw = backend.generate_slide_image("Render slide", lpath.read_bytes(), ppath.read_bytes())
    assert raw == out_png
    assert calls[0][:3] == ["gemini-api", "image", "Render slide"]
    assert "-m" in calls[0] and "gemini-3-pro-image" in calls[0]
    assert "--aspect-ratio" in calls[0] and "4:5" in calls[0]
    assert calls[0].count("-i") == 2


def test_antigravity_ide_backend_creates_conversation_polls_and_loads_skills(tmp_path: Path):
    import io
    import re
    import httpx
    from PIL import Image
    from carousel_engine.config import load_brand_config
    from carousel_engine.extraction.layout_extractor import OfflineDesignAnalyzer, extract_references
    from carousel_engine.generators.gemini_antigravity import (
        AntigravityConversationClient,
        AntigravityIdeImageBackend,
        export_gemini_antigravity_manifest,
    )
    from carousel_engine.models import PillarId, PinAsset
    from carousel_engine.prompt_engineer.engine import engineer_flux_carousel_job

    brand = load_brand_config(Path("config/brand.yaml"))
    assert brand.author_name == "P Venkata Sai"
    assert brand.linkedin_handle == "P Venkata Sai"
    assert brand.pinned_layout_ref is None
    assert brand.pinned_palette_ref is None

    lpath = tmp_path / "l.png"
    ppath = tmp_path / "p.jpg"
    Image.new("RGB", (600, 750), (7, 7, 7)).save(lpath)
    Image.new("RGB", (600, 750), (77, 172, 6)).save(ppath)
    refs = extract_references(
        layout_pin=PinAsset(pin_id="pl", source="local", title="L", local_path=lpath),
        palette_pin=PinAsset(pin_id="pp", source="local", title="P", local_path=ppath),
        pillar=PillarId.UI_UX if hasattr(PillarId, "UI_UX") else PillarId.FRONTEND,
        out_dir=tmp_path / "refs",
        backend=OfflineDesignAnalyzer(),
    )
    job = engineer_flux_carousel_job("UI Tokens", refs, brand=brand, offline=True)
    # Even without explicit skills_dir, export automatically loads `.agents/skills`!
    manifest_path = export_gemini_antigravity_manifest(job, out_dir=tmp_path / "m")
    manifest_data = json.loads(manifest_path.read_text(encoding="utf-8"))
    prompt0 = manifest_data["slides"][0]["prompt"]
    assert "LOADED IMAGE SKILLS" in prompt0
    for expected_skill in (
        "gemini-antigravity-carousel",
        "flux-carousel-prompt-engineer",
        "pinterest-inspiration-research",
        "flux-kaggle-carousel-pipeline",
        "carousel-writer",
    ):
        assert expected_skill in prompt0
    assert "P Venkata Sai" in job.slides[0].kontext_prompt

    out_png_buf = io.BytesIO()
    Image.new("RGB", (1080, 1350), (7, 7, 7)).save(out_png_buf, format="PNG")
    out_bytes = out_png_buf.getvalue()

    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url).endswith("/CreateConversation"):
            body = json.loads(request.content)
            text = body["prompt"][0]["text"]
            m = re.search(r"Required Output File Path \(save/copy final image here\): (.+)", text)
            assert m is not None
            target = Path(m.group(1).strip())
            target.write_bytes(out_bytes)
            return httpx.Response(200, json={"conversation": {"id": "conv_slide_1"}})
        if str(request.url).endswith("/GetConversation"):
            return httpx.Response(200, json={"conversation": {"id": "conv_slide_1", "state": {"runState": "RUN_STATE_IDLE"}}})
        raise AssertionError(f"Unexpected URL {request.url}")

    transport = httpx.MockTransport(handler)
    with httpx.Client(transport=transport) as client:
        ag_client = AntigravityConversationClient(
            ls_address="127.0.0.1:43199",
            csrf_token="csrf-1",
            http_client=client,
        )
        ide_backend = AntigravityIdeImageBackend(
            layout_ref_path=lpath,
            palette_ref_path=ppath,
            model="flash",
            poll_interval=0.01,
            client=ag_client,
        )
        raw = ide_backend.generate_slide_image("Render slide", lpath.read_bytes(), ppath.read_bytes())
        assert raw == out_bytes


def test_pillow_dynamic_backend_renders_light_palette_with_zero_hardcoding(tmp_path: Path):
    from carousel_engine.extraction.layout_extractor import OfflineDesignAnalyzer, extract_references
    from carousel_engine.generators.gemini_antigravity import PillowDynamicCarouselBackend
    from carousel_engine.models import BrandConfig, PillarId, PinAsset, Polarity
    from carousel_engine.prompt_engineer.engine import engineer_flux_carousel_job

    lpath = tmp_path / "l_light.png"
    ppath = tmp_path / "p_light.png"
    Image.new("RGB", (896, 1120), (250, 246, 240)).save(lpath)
    Image.new("RGB", (896, 1120), (245, 240, 232)).save(ppath)
    refs = extract_references(
        layout_pin=PinAsset(pin_id="ll", source="local", title="L", local_path=lpath),
        palette_pin=PinAsset(pin_id="pl", source="local", title="P", local_path=ppath),
        pillar=PillarId.UI_UX if hasattr(PillarId, "UI_UX") else PillarId.FRONTEND,
        out_dir=tmp_path / "refs",
        backend=OfflineDesignAnalyzer(),
    )
    assert refs.palette.polarity == Polarity.LIGHT
    brand = BrandConfig(author_name="P Venkata Sai", author_title="Systems Builder", linkedin_handle="P Venkata Sai", cta_text="Follow")
    job = engineer_flux_carousel_job("Minimalist Design Tokens", refs, brand=brand, offline=True)
    pil_backend = PillowDynamicCarouselBackend(job=job, author_name=brand.linkedin_handle, author_title=brand.author_title)
    png_bytes = pil_backend.generate_slide_image(f"SLIDE 1/{len(job.slides)} Primary Headline: \"Design Tokens\"", lpath.read_bytes(), ppath.read_bytes())
    with Image.open(io.BytesIO(png_bytes)) as rendered:
        assert rendered.size == (1080, 1350)
        # Background corner pixel must reflect the light extracted canvas palette, NOT dark obsidian!
        r, g, b = rendered.convert("RGB").getpixel((20, 20))
        assert (r + g + b) / 3 > 180


def test_antigravity_ide_backend_waits_through_idle_polls_until_subagent_writes_image(tmp_path: Path):
    import io
    import re
    import httpx
    from PIL import Image
    from carousel_engine.generators.gemini_antigravity import (
        AntigravityConversationClient,
        AntigravityIdeImageBackend,
    )

    lpath = tmp_path / "l.png"
    ppath = tmp_path / "p.jpg"
    Image.new("RGB", (600, 750), (7, 7, 7)).save(lpath)
    Image.new("RGB", (600, 750), (77, 172, 6)).save(ppath)

    out_buf = io.BytesIO()
    Image.new("RGB", (1080, 1350), (10, 20, 15)).save(out_buf, format="PNG")
    out_bytes = out_buf.getvalue()
    polls = {"count": 0, "target": None}

    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url).endswith("/CreateConversation"):
            body = json.loads(request.content)
            text = body["prompt"][0]["text"]
            m = re.search(r"Required Output File Path \(save/copy final image here\): (.+)", text)
            assert m is not None
            polls["target"] = Path(m.group(1).strip())
            return httpx.Response(200, json={"conversation": {"id": "conv_delayed"}})
        if str(request.url).endswith("/GetConversation"):
            polls["count"] += 1
            # Simulate parent pausing in RUN_STATE_IDLE for 3 polls while image-generator subagent runs.
            if polls["count"] >= 4 and polls["target"] is not None:
                polls["target"].write_bytes(out_bytes)
            return httpx.Response(200, json={"conversation": {"id": "conv_delayed", "state": {"runState": "RUN_STATE_IDLE"}}})
        raise AssertionError(f"Unexpected URL {request.url}")

    transport = httpx.MockTransport(handler)
    with httpx.Client(transport=transport) as client:
        ag_client = AntigravityConversationClient(
            ls_address="127.0.0.1:43199",
            csrf_token="csrf-1",
            http_client=client,
        )
        ide_backend = AntigravityIdeImageBackend(
            layout_ref_path=lpath,
            palette_ref_path=ppath,
            poll_interval=0.01,
            idle_grace_seconds=5,
            timeout_seconds=10,
            client=ag_client,
        )
        raw = ide_backend.generate_slide_image("Render slide", lpath.read_bytes(), ppath.read_bytes())
        assert raw == out_bytes
        assert polls["count"] >= 4


def test_gemini_manifest_includes_pixel_zones_swatches_and_styling_json(tmp_path: Path):
    job = _make_job(tmp_path)
    work_dir = job.layout_ref_path.parent
    (work_dir / "layout_pixel_zones.png").write_bytes(b"PNG_ZONE")
    (work_dir / "palette_swatches.png").write_bytes(b"PNG_SWATCH")
    (work_dir / "layout_telemetry.json").write_text(json.dumps({"archetype": "split-comparison", "avg_whitespace_pct": 61.5}), encoding="utf-8")
    (work_dir / "palette_styling.json").write_text(json.dumps({"style_id": "obsidian-dark", "display_name": "Obsidian Dark", "styling_principles": ["High contrast matte obsidian"]}), encoding="utf-8")
    curated_dir = work_dir / "curated_refs"
    curated_dir.mkdir(exist_ok=True)
    Image.new("RGB", (600, 750), (15, 15, 18)).save(curated_dir / "layout_slide_cover.png")

    manifest_path = export_gemini_antigravity_manifest(job, out_dir=tmp_path / "agy_multi")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    slide1 = manifest["slides"][0]
    assert manifest["pixel_zones_path"].endswith("layout_pixel_zones.png")
    assert manifest["palette_swatches_path"].endswith("palette_swatches.png")
    assert any(p.endswith("layout_slide_cover.png") for p in slide1["images"])
    assert any(p.endswith("layout_pixel_zones.png") for p in slide1["images"])
    assert any(p.endswith("palette_swatches.png") for p in slide1["images"])
    assert "STUDIO 1:1 REPLICATION LOCK" in slide1["prompt"]
    assert "High contrast matte obsidian" in slide1["prompt"]
    assert "split-comparison" in slide1["prompt"]

