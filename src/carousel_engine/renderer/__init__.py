"""Playwright carousel renderer, visual QA gate, and inspiration comparison builder."""

from carousel_engine.renderer.comparison import build_comparison_sheet
from carousel_engine.renderer.slide_renderer import RenderedOutputs, render_carousel
from carousel_engine.renderer.visual_qa import run_visual_qa

__all__ = [
    "RenderedOutputs",
    "build_comparison_sheet",
    "render_carousel",
    "run_visual_qa",
]
