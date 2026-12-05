"""Pixel-by-pixel design system analysis, non-hallucinated palettes, skill generation, and curated selection."""

from .analyzer import (
    ARCHETYPE_RULES,
    STYLE_METADATA,
    build_design_system,
    extract_non_hallucinated_palette,
    measure_slide_pixels,
    reconcile_organized_library,
)
from .gdrive_assets import (
    DesignSystemRemoteConfig,
    build_gdrive_release_zip,
    download_gdrive_design_pack,
    has_local_organized_assets,
    load_remote_config,
    prompt_source_choice,
    resolve_gdrive_direct_url,
    save_remote_config,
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
    "DesignSystemRemoteConfig",
    "DesignSystemSummary",
    "LayoutPixelTelemetry",
    "MeasuredPaletteTokens",
    "STYLE_METADATA",
    "SlideAnalysisRecord",
    "StyleClusterSpec",
    "build_design_system",
    "build_gdrive_release_zip",
    "download_gdrive_design_pack",
    "extract_non_hallucinated_palette",
    "generate_design_system_skills",
    "has_local_organized_assets",
    "load_remote_config",
    "measure_slide_pixels",
    "prompt_source_choice",
    "reconcile_organized_library",
    "resolve_gdrive_direct_url",
    "save_remote_config",
    "select_curated_design_refs",
]
