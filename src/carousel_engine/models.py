"""Typed domain models for the Pinterest-driven carousel engine."""

from enum import StrEnum
from pathlib import Path
import re
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

HEX_COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")


def _validate_hex(value: str) -> str:
    if not HEX_COLOR_RE.match(value):
        raise ValueError(f"Expected #RRGGBB hex color, got {value!r}")
    return value.upper()


class Polarity(StrEnum):
    LIGHT = "light"
    DARK = "dark"


class PillarId(StrEnum):
    FRONTEND = "frontend"
    BACKEND = "backend"
    SYSTEM_DESIGN = "system_design"
    AI_ENGINEERING = "ai_engineering"
    ENGINEERING_CRAFT = "engineering_craft"


class SlideKind(StrEnum):
    COVER = "cover"
    BODY = "body"
    CODE = "code"
    COMPARISON = "comparison"
    CTA = "cta"


class PinAsset(BaseModel):
    pin_id: str = Field(min_length=1)
    source: Literal["pinterest_api", "local"]
    title: str = ""
    description: str = ""
    image_url: str | None = None
    local_path: Path
    board_id: str | None = None


class PaletteSpec(BaseModel):
    pillar: PillarId
    name: str = Field(min_length=1)
    polarity: Polarity
    source_pin_id: str = Field(min_length=1)
    extracted_swatches: list[str] = Field(min_length=2)
    bg_canvas: str
    bg_surface: str
    bg_card: str
    bg_glass: str = Field(min_length=1)
    text_primary: str
    text_secondary: str
    accent: str
    accent_glow: str = Field(min_length=1)
    border_subtle: str
    code_theme: str = Field(min_length=1)
    mood_keywords: list[str] = Field(default_factory=list)

    @field_validator(
        "bg_canvas",
        "bg_surface",
        "bg_card",
        "text_primary",
        "text_secondary",
        "accent",
        "border_subtle",
    )
    @classmethod
    def check_hex_field(cls, v: str) -> str:
        return _validate_hex(v)

    @field_validator("extracted_swatches")
    @classmethod
    def check_swatches(cls, values: list[str]) -> list[str]:
        return [_validate_hex(item) for item in values]


class BrandConfig(BaseModel):
    author_name: str = Field(min_length=1)
    author_title: str = Field(min_length=1)
    linkedin_handle: str = Field(min_length=1)
    cta_text: str = Field(min_length=1)
    avatar_path: Path | None = None


class LayoutBlueprint(BaseModel):
    template_id: str = Field(min_length=1)
    archetype: Literal[
        "soft_aura_glass",
        "editorial_grid",
        "navy_case_study",
        "tech_dot_grid",
        "custom",
    ]
    source_pin_id: str = Field(min_length=1)
    was_collage_isolated: bool = False
    header_alignment: Literal["left", "center"] = "left"
    padding_px: int = Field(ge=36, le=120, default=68)
    card_radius_px: int = Field(ge=0, le=40, default=20)
    border_style: Literal["none", "hairline", "glow"] = "hairline"
    background_effect: Literal[
        "aura_glow", "solid_editorial", "gradient_glass", "dot_grid"
    ] = "aura_glow"
    headline_scale: Literal["lg", "xl", "2xl"] = "xl"
    badge_style: Literal["pill", "tag", "numbered", "none"] = "pill"
    artwork_slot: Literal["top", "bottom", "right_split", "background_subtle"] = "bottom"
    footer_style: Literal["minimal_handle", "progress_dots", "avatar_cta"] = "avatar_cta"


class SlideContent(BaseModel):
    index: int = Field(ge=1)
    kind: SlideKind
    badge: str | None = None
    headline: str = Field(min_length=1)
    body: str = Field(min_length=1)
    code_snippet: str | None = None
    code_language: str | None = None
    comparison_left: str | None = None
    comparison_right: str | None = None
    visual_prompt: str | None = None


class CarouselDeck(BaseModel):
    topic: str = Field(min_length=1)
    pillar: PillarId
    caption: str = Field(min_length=1)
    slides: list[SlideContent]

    @model_validator(mode="after")
    def validate_slide_count(self) -> "CarouselDeck":
        if not (6 <= len(self.slides) <= 8):
            raise ValueError(f"CarouselDeck requires 6 to 8 slides, got {len(self.slides)}")
        return self


class VisualQAReport(BaseModel):
    template_id: str
    polarity: Polarity
    passed: bool
    checked_slides: int
    issues: list[str] = Field(default_factory=list)


class TemplateEntry(BaseModel):
    template_id: str
    source_pin_id: str
    template_dir: Path
    verified_light: bool
    verified_dark: bool
    created_at: str


class ComparisonReport(BaseModel):
    layout_pin_id: str
    palette_pin_id: str
    template_id: str
    pillar: PillarId
    layout_archetype: str
    palette_match_ratio: float
    missing_swatches: list[str] = Field(default_factory=list)
    comparison_image_path: Path
    visual_qa_passed: bool
