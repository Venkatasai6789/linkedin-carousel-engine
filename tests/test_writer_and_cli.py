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
from carousel_engine.models import PillarId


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


def test_cli_extract_palette_saves_yaml_from_pin(tmp_path: Path):
    runner = CliRunner()
    palette_pin = _make_sample_pin(tmp_path / "palette_pin.png", bg=(13, 17, 23), accent=(184, 255, 46))
    palettes_yaml = tmp_path / "topic_palettes.yaml"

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
    assert palettes_yaml.exists()
