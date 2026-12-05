"""Pydantic schemas for pixel-by-pixel carousel layout telemetry and non-hallucinated color design systems."""

from __future__ import annotations

from pydantic import BaseModel, Field


class LayoutPixelTelemetry(BaseModel):
    """Exact pixel-measured geometry and spatial zones for a single carousel slide."""

    image_path: str
    width: int
    height: int
    aspect_ratio: float
    margin_top_pct: float
    margin_right_pct: float
    margin_bottom_pct: float
    margin_left_pct: float
    whitespace_pct: float
    edge_density_pct: float
    split_columns: int = 1
    mean_luminance: float
    flat_canvas: bool
    alignment: str
    visual_anchor: str
    band_activity: dict[str, float] = Field(default_factory=dict)
    foreground_bbox: dict[str, float] = Field(default_factory=dict)
    archetype: str
    slide_role: str = "standalone_card"


class MeasuredPaletteTokens(BaseModel):
    """Deterministic WCAG-verified palette tokens quantized directly from slide pixels."""

    source_image_path: str
    style_id: str
    polarity: str
    bg_canvas: str
    bg_surface: str
    bg_card: str
    text_primary: str
    text_secondary: str
    accent: str
    accent_glow: str
    border_subtle: str
    raw_dominant_hexes: list[str] = Field(default_factory=list)
    wcag_primary_ratio: float
    wcag_secondary_ratio: float
    accent_contrast_ratio: float
    saturation_mean: float
    canvas_luminance: float
    code_theme: str


class SlideAnalysisRecord(BaseModel):
    """Combined pixel layout and palette record for one slide image."""

    slide_index: int
    filename: str
    image_path: str
    layout: LayoutPixelTelemetry
    palette: MeasuredPaletteTokens


class DeckDesignRecord(BaseModel):
    """Complete pixel-by-pixel and style record for a multi-slide deck or standalone slide."""

    source_id: str
    kind: str  # "multi_slide" | "single_slide"
    organizer_name: str
    category: str
    folder_path: str
    slide_count: int
    slide_paths: list[str] = Field(default_factory=list)
    dominant_archetype: str
    primary_style: str
    secondary_styles: list[str] = Field(default_factory=list)
    alternates_polarity: bool = False
    avg_whitespace_pct: float
    avg_edge_density_pct: float
    avg_margins_pct: dict[str, float] = Field(default_factory=dict)
    palette_tokens: MeasuredPaletteTokens
    layout_spec_path: str
    zone_overlay_path: str
    slides: list[SlideAnalysisRecord] = Field(default_factory=list)


class StyleClusterSpec(BaseModel):
    """Aggregated non-hallucinated design tokens & source carousel links for one visual style."""

    style_id: str
    display_name: str
    description: str
    deck_count: int
    slide_count: int
    swatch_image_path: str
    spec_path: str
    styling_principles: list[str] = Field(default_factory=list)
    representative_palettes: list[dict[str, object]] = Field(default_factory=list)
    source_images: list[str] = Field(default_factory=list)


class DesignSystemSummary(BaseModel):
    """Output summary from running pixel-by-pixel design system analysis and Skill generation."""

    multi_slide_decks: int
    multi_slide_total_images: int
    single_slides: int
    total_analyzed_images: int
    reconciled_removed: int
    design_system_root: str
    skills_created: list[str] = Field(default_factory=list)
    archetype_counts: dict[str, int] = Field(default_factory=dict)
    style_counts: dict[str, int] = Field(default_factory=dict)
