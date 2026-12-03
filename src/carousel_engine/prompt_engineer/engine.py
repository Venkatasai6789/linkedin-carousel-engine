"""Experienced FLUX prompt engineer transforming Layout Ref + Palette Ref + Topic into FluxCarouselJob."""

import json
from pathlib import Path
import re
from typing import Protocol

from pydantic import ValidationError

from carousel_engine.content.writer import classify_topic_pillar
from carousel_engine.models import (
    BrandConfig,
    ExtractedReferences,
    FluxCarouselJob,
    FluxSlidePrompt,
    PillarId,
    SlideKind,
)

DEFAULT_NEGATIVE_PROMPT = (
    "blurry text, misspelled words, warped typography, gibberish letters, "
    "collage grid, multiple thumbnail frames, browser UI chrome, watermark, muddy colors"
)


class PromptEngineeringError(ValueError):
    """Raised when prompt engineer output cannot be parsed or validated."""


class PromptEngineerBackend(Protocol):
    def generate_prompts(
        self,
        prompt: str,
        layout_image_bytes: bytes,
        palette_image_bytes: bytes,
    ) -> str: ...


class GeminiPromptEngineerBackend:
    """Multimodal experienced prompt engineer seeing both Layout Ref and Palette Ref."""

    def __init__(self, api_key: str, model: str = "gemini-2.5-flash") -> None:
        from google import genai

        self._client = genai.Client(api_key=api_key)
        self._model = model

    def generate_prompts(
        self,
        prompt: str,
        layout_image_bytes: bytes,
        palette_image_bytes: bytes,
    ) -> str:
        from google.genai import types

        resp = self._client.models.generate_content(
            model=self._model,
            contents=[
                types.Part.from_bytes(data=layout_image_bytes, mime_type="image/png"),
                types.Part.from_bytes(data=palette_image_bytes, mime_type="image/png"),
                prompt,
            ],
        )
        return resp.text or ""


def _strip_code_fences(raw: str) -> str:
    text = raw.strip()
    match = re.search(r"```(?:json)?\s*(.*?)\s*```", text, flags=re.DOTALL | re.IGNORECASE)
    return match.group(1).strip() if match else text


def _build_prompt_engineer_instruction(
    topic: str,
    pillar: PillarId,
    refs: ExtractedReferences,
    brand: BrandConfig,
) -> str:
    da = refs.design_analysis
    pal = refs.palette
    ui_list = ", ".join(da.ui_elements)
    return (
        "You are an experienced Visual Creative Director and senior FLUX Image Prompt Engineer.\n"
        "You have been given TWO Pinterest reference images:\n"
        "- IMAGE 1 (first image): The isolated Layout Reference. You MUST faithfully preserve its exact spatial structure, card hierarchy, font personality, UI elements, margins, and 3D/graphic aesthetic.\n"
        "- IMAGE 2 (second image): The Color Mood Reference. You MUST transfer ONLY Image 2's color mood and lighting using its exact pixel-extracted hex palette.\n\n"
        f"TOPIC: {topic} (Full-Stack Pillar: {pillar.value})\n"
        f"AUTHOR CTA HANDLE: {brand.author_name} ({brand.linkedin_handle}) - '{brand.cta_text}'\n\n"
        f"IMAGE 1 LAYOUT ANALYSIS:\n"
        f"- Archetype: {da.design_archetype}\n"
        f"- Typography: {da.typography_style}\n"
        f"- UI Elements: {ui_list}\n"
        f"- Surface Texture: {da.surface_texture}\n"
        f"- Illustration Style: {da.illustration_style}\n"
        f"- Spatial Zones: {json.dumps(da.spatial_zones)}\n\n"
        f"IMAGE 2 PIXEL-EXTRACTED COLOR PALETTE (DO NOT INVENT COLORS):\n"
        f"- Polarity: {pal.polarity.value}\n"
        f"- Background Canvas: {pal.bg_canvas}\n"
        f"- Card Surface: {pal.bg_card}\n"
        f"- Accent Color: {pal.accent}\n"
        f"- Primary Text Ink: {pal.text_primary}\n"
        f"- Secondary Text Ink: {pal.text_secondary}\n\n"
        "TASK: Design a 6-slide storytelling LinkedIn carousel and write ultra-specific FLUX conditioning prompts for each slide.\n"
        "CRITICAL FLUX TYPOGRAPHY RULES:\n"
        "- Keep quoted text crisp and short so FLUX renders clean lettering (quoted_headline <= 6 words, quoted_body <= 18 words).\n"
        "- In EVERY slide's kontext_prompt and dual_adapter_prompt, explicitly specify:\n"
        "  1) Exact quoted text strings (`\"...\"`) to render in Image 1's exact font personality & placement.\n"
        "  2) Exact UI widgets/badges/cards/textures from Image 1.\n"
        "  3) Topic-relevant 3D/glass/vector visual prop matching Image 1's illustration style.\n"
        "  4) Exact Image 2 hex colors (`bg_canvas`, `bg_card`, `accent`, `text_primary`) and polarity lighting.\n"
        "- Slide 1 kind='cover', Slides 2-5 kind='body'/'code'/'comparison', Slide 6 kind='cta' featuring author handle.\n\n"
        "Return ONLY valid JSON:\n"
        "{\n"
        '  "caption": "Short punchy LinkedIn post (<180 char hook + 3 bullets + 1 question)",\n'
        '  "slides": [\n'
        "    {\n"
        '      "index": 1,\n'
        '      "kind": "cover",\n'
        '      "quoted_headline": "...",\n'
        '      "quoted_body": "...",\n'
        '      "tech_visual_prop": "...",\n'
        '      "kontext_prompt": "...",\n'
        '      "dual_adapter_prompt": "...",\n'
        '      "negative_prompt": "..."\n'
        "    }\n"
        "  ]\n"
        "}"
    )


def _offline_engineered_slides(
    topic: str,
    pillar: PillarId,
    refs: ExtractedReferences,
    brand: BrandConfig,
) -> tuple[str, list[FluxSlidePrompt]]:
    da = refs.design_analysis
    pal = refs.palette
    ui_desc = ", ".join(da.ui_elements[:3])

    prop_by_pillar: dict[PillarId, str] = {
        PillarId.FRONTEND: "sleek 3D translucent browser component layers and glowing DOM nodes",
        PillarId.BACKEND: "isometric 3D PostgreSQL database stack and glowing connection pool pipelines",
        PillarId.SYSTEM_DESIGN: "3D isometric distributed microservice clusters and traffic gateway beams",
        PillarId.AI_ENGINEERING: "3D glowing vector embedding cubes connected by light beams",
        PillarId.ENGINEERING_CRAFT: "clean 3D glass code module cards and git branch nodes",
    }
    prop = prop_by_pillar[pillar]
    short_title = " ".join(topic.split()[:5])

    slide_specs: list[tuple[int, SlideKind, str, str, str]] = [
        (1, SlideKind.COVER, short_title, f"Why {topic} breaks at scale", prop),
        (2, SlideKind.BODY, "The Hidden Bottleneck", "Default setups stall under real production concurrency", f"minimal {prop} warning diagram"),
        (3, SlideKind.CODE, "Production-Safe Pattern", "Bound pools and composite index keys explicitly", "clean floating IDE card showing concise 3-line SQL or code snippet"),
        (4, SlideKind.COMPARISON, "Naive vs Scaled Setup", "Unbounded retries vs backpressure with tight p99 bounds", "two side-by-side glass comparison cards with glowing check badge"),
        (5, SlideKind.BODY, "Measure Before Shipping", "Track p95 latency, memory pressure, and buffer hits", "minimal 3D telemetry chart card inside layout frame"),
        (6, SlideKind.CTA, "Save & Follow", f"{brand.author_name} {brand.linkedin_handle} — Daily SWE Notes", "circular author profile badge card and clean follow pill button"),
    ]

    slides: list[FluxSlidePrompt] = []
    for idx, kind, q_head, q_body, slide_prop in slide_specs:
        kontext = (
            f"Recreate the exact layout composition, spatial proportions, {da.typography_style}, "
            f"and recurring UI elements ({ui_desc}) from the reference carousel slide on a crisp 4:5 vertical canvas. "
            f'Render the main headline clearly reading "{q_head}" and supporting card copy reading "{q_body}" '
            f"with badge {idx:02d}/06. Replace the focal graphic with a {slide_prop} matching {da.illustration_style}. "
            f"Apply a {pal.polarity.value} color mood using {pal.bg_canvas} background, {pal.bg_card} surfaces, "
            f"{pal.accent} highlights and badges, and crisp {pal.text_primary} lettering on {da.surface_texture}."
        )
        dual = (
            f"Studio-grade editorial LinkedIn carousel slide ({da.design_archetype}) in 4:5 vertical format, "
            f"preserving the exact structural zones and {ui_desc}, {da.typography_style}, "
            f'bold clean headline reading "{q_head}", subtext reading "{q_body}", '
            f"featuring {slide_prop}, colored strictly in {pal.bg_canvas} canvas, {pal.bg_card} elevated cards, "
            f"{pal.accent} glowing accents, and razor-sharp {pal.text_primary} typography, {da.surface_texture}."
        )
        slides.append(
            FluxSlidePrompt(
                index=idx,
                kind=kind,
                quoted_headline=q_head,
                quoted_body=q_body,
                tech_visual_prop=slide_prop,
                kontext_prompt=kontext,
                dual_adapter_prompt=dual,
                negative_prompt=DEFAULT_NEGATIVE_PROMPT,
            )
        )

    caption = (
        f"Most teams miss the real bottleneck in {topic}.\n\n"
        f"- Isolate the hot path before rewriting\n"
        f"- Bound pools, queues, and memory explicitly\n"
        f"- Measure p95/p99 under real load\n\n"
        f"What lesson cost you the most debugging time in {topic}?"
    )
    return caption, slides


def engineer_flux_carousel_job(
    topic: str,
    refs: ExtractedReferences,
    brand: BrandConfig,
    pillar: PillarId | None = None,
    backend: PromptEngineerBackend | None = None,
    offline: bool = False,
    out_file: Path | None = None,
) -> FluxCarouselJob:
    """Build and persist a validated FluxCarouselJob combining Layout Ref + Palette Ref."""
    resolved_pillar = pillar or classify_topic_pillar(topic)

    if offline or backend is None:
        caption, slides = _offline_engineered_slides(topic, resolved_pillar, refs, brand)
    else:
        instruction = _build_prompt_engineer_instruction(topic, resolved_pillar, refs, brand)
        raw = backend.generate_prompts(
            prompt=instruction,
            layout_image_bytes=refs.layout_ref_path.read_bytes(),
            palette_image_bytes=refs.palette_ref_path.read_bytes(),
        )
        cleaned = _strip_code_fences(raw)
        try:
            parsed = json.loads(cleaned)
            if not isinstance(parsed, dict):
                raise PromptEngineeringError("Prompt engineer output must be a JSON object")
            caption = str(parsed["caption"])
            slides = [FluxSlidePrompt.model_validate(item) for item in parsed["slides"]]
        except (KeyError, json.JSONDecodeError, ValidationError, TypeError) as exc:
            raise PromptEngineeringError(f"Invalid FluxCarouselJob JSON from prompt engineer: {exc}") from exc

    job = FluxCarouselJob(
        topic=topic,
        pillar=resolved_pillar,
        caption=caption,
        layout_ref_path=refs.layout_ref_path,
        layout_canny_path=refs.layout_canny_path,
        palette_ref_path=refs.palette_ref_path,
        design_analysis=refs.design_analysis,
        palette=refs.palette,
        slides=slides,
    )
    target_path = out_file or (refs.layout_ref_path.parent / "flux_job.json")
    target_path.parent.mkdir(parents=True, exist_ok=True)
    target_path.write_text(job.model_dump_json(indent=2), encoding="utf-8")
    return job
