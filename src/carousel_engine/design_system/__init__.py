"""Pixel-by-pixel design system analysis, non-hallucinated palettes, skill generation, and curated selection."""

from .analyzer import (
    ARCHETYPE_RULES,
    STYLE_METADATA,
    build_design_system,
    extract_non_hallucinated_palette,
    measure_slide_pixels,
    reconcile_organized_library,
)
from .models import (
    DeckDesignRecord,
    DesignSystemSummary,
    LayoutPixelTelemetry,
    MeasuredPaletteTokens,
    SlideAnalysisRecord,
    StyleClusterSpec,
)
from .selector import CuratedRefSelection, select_curated_design_refs
from .skills_builder import generate_design_system_skills

__all__ = [
    "ARCHETYPE_RULES",
    "CuratedRefSelection",
    "DeckDesignRecord",
    "DesignSystemSummary",
    "LayoutPixelTelemetry",
    "MeasuredPaletteTokens",
    "STYLE_METADATA",
    "SlideAnalysisRecord",
    "StyleClusterSpec",
    "build_design_system",
    "extract_non_hallucinated_palette",
    "generate_design_system_skills",
    "measure_slide_pixels",
    "reconcile_organized_library",
    "select_curated_design_refs",
]
