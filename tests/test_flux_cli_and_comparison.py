import json
from pathlib import Path
from PIL import Image, ImageDraw
from typer.testing import CliRunner

from carousel_engine.cli import app
from carousel_engine.extraction.layout_extractor import OfflineDesignAnalyzer, extract_references
from carousel_engine.models import BrandConfig, PillarId, PinAsset
from carousel_engine.prompt_engineer.engine import engineer_flux_carousel_job
from carousel_engine.renderer.comparison import compare_flux_outputs


def _make_sample_pin(path: Path, bg=(244, 244, 251), accent=(91, 70, 246)) -> Path:
    img = Image.new("RGB", (600, 750), bg)
    draw = ImageDraw.Draw(img)
    draw.rectangle([70, 90, 530, 420], fill=(22, 29, 41) if bg[0] < 100 else (255, 255, 255))
    draw.rectangle([70, 480, 320, 550], fill=accent)
    img.save(path)
    return path


def _fake_flux_slide(path: Path, bg_hex: str, accent_hex: str, text_hex: str) -> None:
    def _rgb(h: str) -> tuple[int, int, int]:
        h = h.lstrip("#")
        return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))

    img = Image.new("RGB", (1080, 1350), _rgb(bg_hex))
    draw = ImageDraw.Draw(img)
    draw.rectangle([100, 200, 980, 500], fill=_rgb(accent_hex))
    draw.rectangle([100, 580, 980, 900], fill=_rgb(text_hex))
    img.save(path)


def test_compare_flux_outputs_generates_comparison_sheet_and_report(tmp_path: Path):
    lpath = _make_sample_pin(tmp_path / "layout.png", bg=(244, 244, 251), accent=(91, 70, 246))
    ppath = _make_sample_pin(tmp_path / "palette.png", bg=(13, 17, 23), accent=(184, 255, 46))
    refs = extract_references(
        layout_pin=PinAsset(pin_id="pin_l", source="local", title="Layout", local_path=lpath),
        palette_pin=PinAsset(pin_id="pin_p", source="local", title="Palette", local_path=ppath),
        pillar=PillarId.BACKEND,
        out_dir=tmp_path / "refs",
        backend=OfflineDesignAnalyzer(),
    )
    brand = BrandConfig(author_name="Priya Dev", author_title="Staff SWE", linkedin_handle="@priyadev", cta_text="Follow")
    job = engineer_flux_carousel_job("Postgres Connection Pooling", refs, brand=brand, offline=True)

    slides_dir = tmp_path / "flux_out"
    slides_dir.mkdir()
    for i in range(1, 7):
        _fake_flux_slide(
            slides_dir / f"slide_{i:02d}.png",
            job.palette.bg_canvas,
            job.palette.accent,
            job.palette.text_primary,
        )

    report = compare_flux_outputs(job, slides_dir=slides_dir, out_dir=slides_dir)
    assert report.comparison_image_path.exists()
    assert (slides_dir / "comparison_report.json").exists()
    assert report.palette_match_ratio == 1.0
    assert report.missing_swatches == []


def test_cli_extract_references_engineer_prompts_and_compare_outputs(tmp_path: Path):
    runner = CliRunner()
    lpath = _make_sample_pin(tmp_path / "layout.png", bg=(244, 244, 251), accent=(91, 70, 246))
    ppath = _make_sample_pin(tmp_path / "palette.png", bg=(13, 17, 23), accent=(184, 255, 46))
    brand_file = tmp_path / "brand.yaml"
    brand_file.write_text(
        "author_name: Priya Dev\nauthor_title: Staff SWE\nlinkedin_handle: '@priyadev'\ncta_text: Follow.\n",
        encoding="utf-8",
    )
    refs_dir = tmp_path / "refs"
    slides_dir = tmp_path / "flux_out"
    slides_dir.mkdir()

    res1 = runner.invoke(
        app,
        [
            "extract-references",
            "--layout-pin-path",
            str(lpath),
            "--palette-pin-path",
            str(ppath),
            "--pillar",
            "backend",
            "--out-dir",
            str(refs_dir),
            "--offline",
        ],
    )
    assert res1.exit_code == 0, res1.output
    assert (refs_dir / "layout_ref_4x5.png").exists()
    assert (refs_dir / "layout_canny.png").exists()
    assert (refs_dir / "palette_spec.json").exists()

    job_file = refs_dir / "flux_job.json"
    res2 = runner.invoke(
        app,
        [
            "engineer-prompts",
            "--topic",
            "PostgreSQL Connection Pooling",
            "--refs-dir",
            str(refs_dir),
            "--brand-file",
            str(brand_file),
            "--out-file",
            str(job_file),
            "--offline",
        ],
    )
    assert res2.exit_code == 0, res2.output
    job_payload = json.loads(job_file.read_text(encoding="utf-8"))
    assert len(job_payload["slides"]) == 6

    pal = job_payload["palette"]
    for i in range(1, 7):
        _fake_flux_slide(slides_dir / f"slide_{i:02d}.png", pal["bg_canvas"], pal["accent"], pal["text_primary"])

    res3 = runner.invoke(
        app,
        [
            "compare-outputs",
            "--flux-job",
            str(job_file),
            "--slides-dir",
            str(slides_dir),
            "--out-dir",
            str(slides_dir),
        ],
    )
    assert res3.exit_code == 0, res3.output
    assert (slides_dir / "comparison_sheet.png").exists()
    assert (slides_dir / "comparison_report.json").exists()
