from pathlib import Path
from PIL import Image, ImageDraw
import pytest
from typer.testing import CliRunner

from carousel_engine.cli import app
from carousel_engine.content.writer import (
    DeckGenerationError,
    classify_topic_pillar,
    generate_carousel_deck,
)
from carousel_engine.models import PillarId, VisualQAReport


class _StubTextLLM:
    def __init__(self, response: str) -> None:
        self.response = response

    def generate_text(self, prompt: str) -> str:
        return self.response


def _make_sample_pin(path: Path, bg=(15, 23, 42), accent=(56, 189, 248)) -> Path:
    img = Image.new("RGB", (600, 750), bg)
    draw = ImageDraw.Draw(img)
    draw.rectangle([70, 90, 530, 420], fill=(30, 41, 59) if bg[0] < 100 else (255, 255, 255))
    draw.rectangle([70, 480, 300, 540], fill=accent)
    img.save(path)
    return path


def test_classify_topic_pillar_routes_fullstack_topics():
    assert classify_topic_pillar("React Server Components Hydration Deep Dive") == PillarId.FRONTEND
    assert classify_topic_pillar("PostgreSQL B-Tree Index Tuning") == PillarId.BACKEND
    assert classify_topic_pillar("Kubernetes Pod Autoscaling and Load Balancers") == PillarId.SYSTEM_DESIGN
    assert classify_topic_pillar("RAG Vector Search Chunking Pipelines") == PillarId.AI_ENGINEERING
    assert classify_topic_pillar("Clean Code Review Habits for Senior Engineers") == PillarId.ENGINEERING_CRAFT


def test_generate_carousel_deck_strips_fences_and_rejects_bad_json():
    fenced = """```json
    {
      "topic": "SQL Indexing",
      "pillar": "backend",
      "caption": "Fast SQL reads.",
      "slides": [
        {"index": 1, "kind": "cover", "badge": "SQL", "headline": "H1", "body": "B1"},
        {"index": 2, "kind": "body", "badge": "01", "headline": "H2", "body": "B2"},
        {"index": 3, "kind": "code", "badge": "02", "headline": "H3", "body": "B3", "code_snippet": "SELECT 1;", "code_language": "sql"},
        {"index": 4, "kind": "comparison", "badge": "03", "headline": "H4", "body": "B4", "comparison_left": "Slow", "comparison_right": "Fast"},
        {"index": 5, "kind": "body", "badge": "04", "headline": "H5", "body": "B5"},
        {"index": 6, "kind": "cta", "badge": "SAVE", "headline": "H6", "body": "B6"}
      ]
    }
    ```"""
    deck = generate_carousel_deck("SQL Indexing", backend=_StubTextLLM(fenced))
    assert len(deck.slides) == 6
    assert deck.pillar == PillarId.BACKEND

    with pytest.raises(DeckGenerationError):
        generate_carousel_deck("SQL Indexing", backend=_StubTextLLM("{broken json"))


def test_cli_extract_palette_compile_template_and_generate_carousel_cross_pin(tmp_path: Path):
    runner = CliRunner()
    layout_pin = _make_sample_pin(tmp_path / "layout_pin.png", bg=(244, 244, 251), accent=(91, 70, 246))
    palette_pin = _make_sample_pin(tmp_path / "palette_pin.png", bg=(13, 17, 23), accent=(184, 255, 46))
    palettes_yaml = tmp_path / "topic_palettes.yaml"
    brand_yaml = tmp_path / "brand.yaml"
    brand_yaml.write_text(
        "author_name: Alex Dev\nauthor_title: Full-Stack Engineer\nlinkedin_handle: '@alexdev'\ncta_text: Follow for daily notes.\n",
        encoding="utf-8",
    )
    templates_dir = tmp_path / "templates"
    out_dir = tmp_path / "output"

    res1 = runner.invoke(
        app,
        [
            "extract-palette",
            "--pin-path",
            str(palette_pin),
            "--pillar",
            "backend",
            "--palettes-file",
            str(palettes_yaml),
        ],
    )
    assert res1.exit_code == 0, res1.output

    res2 = runner.invoke(
        app,
        [
            "compile-template",
            "--pin-path",
            str(layout_pin),
            "--template-id",
            "tpl_test_aura",
            "--templates-dir",
            str(templates_dir),
            "--brand-file",
            str(brand_yaml),
            "--offline",
        ],
    )
    assert res2.exit_code == 0, res2.output
    assert (templates_dir / "verified" / "registry.json").exists()

    res3 = runner.invoke(
        app,
        [
            "generate-carousel",
            "--topic",
            "PostgreSQL Connection Pooling",
            "--layout-pin-path",
            str(layout_pin),
            "--palette-pin-path",
            str(palette_pin),
            "--template-id",
            "tpl_test_aura",
            "--templates-dir",
            str(templates_dir),
            "--palettes-file",
            str(palettes_yaml),
            "--brand-file",
            str(brand_yaml),
            "--out-dir",
            str(out_dir),
            "--offline",
        ],
    )
    assert res3.exit_code == 0, res3.output
    assert (out_dir / "slide_01.png").exists()
    assert (out_dir / "carousel.pdf").exists()
    assert (out_dir / "comparison_sheet.png").exists()
    assert (out_dir / "comparison_report.json").exists()


def test_cli_compile_template_blocks_promotion_when_qa_fails(tmp_path: Path, monkeypatch):
    runner = CliRunner()
    layout_pin = _make_sample_pin(tmp_path / "layout_pin.png")
    templates_dir = tmp_path / "templates"
    brand_yaml = tmp_path / "brand.yaml"
    brand_yaml.write_text(
        "author_name: Alex Dev\nauthor_title: Full-Stack Engineer\nlinkedin_handle: '@alexdev'\ncta_text: Follow.\n",
        encoding="utf-8",
    )

    def _fail_qa(html, template_id, polarity, expected_slides):
        return VisualQAReport(
            template_id=template_id,
            polarity=polarity,
            passed=False,
            checked_slides=expected_slides,
            issues=["Slide 2: content overflow"],
        )

    monkeypatch.setattr("carousel_engine.cli.run_visual_qa", _fail_qa)
    res = runner.invoke(
        app,
        [
            "compile-template",
            "--pin-path",
            str(layout_pin),
            "--template-id",
            "tpl_broken",
            "--templates-dir",
            str(templates_dir),
            "--brand-file",
            str(brand_yaml),
            "--offline",
        ],
    )
    assert res.exit_code != 0
    assert not (templates_dir / "verified" / "registry.json").exists()
