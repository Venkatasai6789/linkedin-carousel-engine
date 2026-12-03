import io
import json
from pathlib import Path
from types import SimpleNamespace

from PIL import Image
import httpx
import pytest
import respx

from carousel_engine.extraction.layout_extractor import OfflineDesignAnalyzer, extract_references
from carousel_engine.generators.inference_sh import (
    BeltNotInstalledError,
    BeltRunnerError,
    build_slide_input_payload,
    export_belt_manifest,
    run_belt_carousel,
)
from carousel_engine.models import BrandConfig, PillarId, PinAsset
from carousel_engine.prompt_engineer.engine import engineer_flux_carousel_job


def _make_job(tmp_path: Path):
    lpath = tmp_path / "layout_pin.png"
    ppath = tmp_path / "palette_pin.png"
    Image.new("RGB", (896, 1120), (242, 244, 248)).save(lpath)
    Image.new("RGB", (896, 1120), (14, 18, 24)).save(ppath)
    refs = extract_references(
        layout_pin=PinAsset(pin_id="l1", source="local", title="L", local_path=lpath),
        palette_pin=PinAsset(pin_id="p1", source="local", title="P", local_path=ppath),
        pillar=PillarId.BACKEND,
        out_dir=tmp_path / "refs",
        backend=OfflineDesignAnalyzer(),
    )
    brand = BrandConfig(author_name="Priya Dev", author_title="Staff SWE", linkedin_handle="@priyadev", cta_text="Follow")
    return engineer_flux_carousel_job("Postgres Pooling", refs, brand=brand, offline=True)


def test_build_slide_input_payload_combines_two_refs_and_hex_free_prompt(tmp_path: Path):
    job = _make_job(tmp_path)
    payload = build_slide_input_payload(
        job.slides[0],
        layout_ref_path=job.layout_ref_path,
        palette_ref_path=job.palette_ref_path,
        app_id="openai/gpt-image-2-6-sunburst",
    )
    assert len(payload["images"]) == 2
    assert Path(payload["images"][0]) == job.layout_ref_path.resolve()
    assert Path(payload["images"][1]) == job.palette_ref_path.resolve()
    assert "image 1" in payload["prompt"].lower()
    assert "image 2" in payload["prompt"].lower()
    assert "#" not in payload["prompt"]


def test_run_belt_carousel_raises_clear_error_when_belt_missing_but_exports_manifest(tmp_path: Path, monkeypatch):
    job = _make_job(tmp_path)
    monkeypatch.setattr("shutil.which", lambda _: None)
    out_dir = tmp_path / "belt_out"

    with pytest.raises(BeltNotInstalledError, match="belt login"):
        run_belt_carousel(job, out_dir=out_dir)

    assert (out_dir / "belt_manifest.json").exists()
    manifest = json.loads((out_dir / "belt_manifest.json").read_text(encoding="utf-8"))
    assert len(manifest["slides"]) == 6


@respx.mock
def test_run_belt_carousel_invokes_cli_and_saves_downloaded_slides(tmp_path: Path):
    job = _make_job(tmp_path)
    out_dir = tmp_path / "belt_out"
    calls: list[list[str]] = []

    buf = io.BytesIO()
    Image.new("RGB", (1024, 1280), (20, 30, 40)).save(buf, format="PNG")
    png_bytes = buf.getvalue()

    for idx in range(1, 7):
        respx.get(f"https://cdn.example.com/slide_{idx}.png").mock(
            return_value=httpx.Response(200, content=png_bytes, headers={"content-type": "image/png"})
        )

    def _fake_runner(cmd, **kwargs):
        calls.append(cmd)
        idx = len(calls)
        return SimpleNamespace(
            returncode=0,
            stdout=json.dumps({"outputs": [{"url": f"https://cdn.example.com/slide_{idx}.png"}]}),
            stderr="",
        )

    paths = run_belt_carousel(
        job,
        out_dir=out_dir,
        app_id="google/gemini-nano-banana-2-1",
        belt_bin="belt",
        runner=_fake_runner,
    )
    assert len(paths) == 6
    assert len(calls) == 6
    assert calls[0][:4] == ["belt", "app", "run", "google/gemini-nano-banana-2-1"]
    assert all(p.exists() for p in paths)
