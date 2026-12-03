"""Experienced FLUX prompt engineer transforming Layout Ref + Palette Ref + Topic into FluxCarouselJob."""

import colorsys
import json
from pathlib import Path
import re
from typing import Protocol

from pydantic import ValidationError

from carousel_engine.config import generate_with_model_fallback, hex_to_rgb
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
    "blurry text, misspelled words, warped typography, gibberish letters, literal hex color codes, "
    "collage grid, multiple thumbnail frames, browser UI chrome, watermark, muddy colors"
)

HEX_LITERAL_RE = re.compile(r"#[0-9A-Fa-f]{6}\b")


def hex_to_descriptive_color(hex_color: str) -> str:
    """Convert a #RRGGBB hex color into descriptive natural-language color words for FLUX."""
    r, g, b = (channel / 255.0 for channel in hex_to_rgb(hex_color))
    h, l, s = colorsys.rgb_to_hls(r, g, b)

    if s < 0.12:
        if l < 0.12:
            return "near-black obsidian"
        if l < 0.25:
            return "deep charcoal"
        if l < 0.45:
            return "slate gray"
        if l < 0.72:
            return "cool silver gray"
        if l < 0.90:
            return "soft warm fog white"
        return "crisp pure off-white"

    deg = h * 360.0
    if deg < 15.0 or deg >= 345.0:
        hue_name = "crimson red"
    elif deg < 38.0:
        hue_name = "warm amber orange"
    elif deg < 64.0:
        hue_name = "golden yellow"
    elif deg < 92.0:
        hue_name = "lime chartreuse"
    elif deg < 150.0:
        hue_name = "emerald green"
    elif deg < 190.0:
        hue_name = "teal cyan"
    elif deg < 230.0:
        hue_name = "cobalt blue"
    elif deg < 265.0:
        hue_name = "indigo violet"
    elif deg < 315.0:
        hue_name = "magenta plum"
    else:
        hue_name = "rose pink"

    if l < 0.25:
        modifier = "deep dark "
    elif s >= 0.65 and 0.35 <= l <= 0.70:
        modifier = "vibrant "
    elif l > 0.70:
        modifier = "soft pastel "
    elif s < 0.45:
        modifier = "muted "
    else:
        modifier = ""
    return f"{modifier}{hue_name}".strip()


def sanitize_flux_prompt(prompt: str) -> str:
    """Replace any literal #RRGGBB hex tokens with descriptive color words so FLUX never prints them."""
    replaced = HEX_LITERAL_RE.sub(lambda m: hex_to_descriptive_color(m.group(0)), prompt)
    return re.sub(r"\s{2,}", " ", replaced).strip()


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

    def __init__(self, api_key: str, model: str = "gemini-4-hydrogen") -> None:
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

        cfg = types.GenerateContentConfig(response_mime_type="application/json")
        resp = generate_with_model_fallback(
            self._client,
            (self._model, "gemini-3.8-flash", "gemini-2.5-flash"),
            contents=[
                types.Part.from_bytes(data=layout_image_bytes, mime_type="image/png"),
                types.Part.from_bytes(data=palette_image_bytes, mime_type="image/png"),
                prompt,
            ],
            config=cfg,
            error_cls=PromptEngineeringError,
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
    canvas_desc = hex_to_descriptive_color(pal.bg_canvas)
    surface_desc = hex_to_descriptive_color(pal.bg_surface)
    card_desc = hex_to_descriptive_color(pal.bg_card)
    accent_desc = hex_to_descriptive_color(pal.accent)
    text_desc = hex_to_descriptive_color(pal.text_primary)
    return (
        "You are an experienced Visual Creative Director and senior FLUX Image Prompt Engineer.\n"
        "The image generation model receives THREE explicit inputs:\n"
        "1) IMAGE 1 (first reference image): Layout & Typography Reference. Faithfully preserve its exact spatial geometry, card hierarchy, font weight/personality, badges, margins, and editorial aesthetic.\n"
        "2) IMAGE 2 (second reference image): Color Mood & Surface Lighting Reference. Strictly transfer Image 2's extracted color harmony and contrast polarity.\n"
        "3) THIS ENGINEERED PROMPT.\n\n"
        f"TOPIC: {topic} (Full-Stack Pillar: {pillar.value})\n"
        f"AUTHOR CTA: {brand.author_name} - '{brand.cta_text}'\n\n"
        f"IMAGE 1 LAYOUT ANALYSIS:\n"
        f"- Archetype: {da.design_archetype}\n"
        f"- Typography: {da.typography_style}\n"
        f"- UI Elements: {ui_list}\n"
        f"- Surface Texture: {da.surface_texture}\n"
        f"- Illustration Style: {da.illustration_style}\n"
        f"- Spatial Zones: {json.dumps(da.spatial_zones)}\n\n"
        f"IMAGE 2 COLOR PALETTE DESCRIPTION (NEVER INVENT COLORS AND NEVER WRITE HEX CODES):\n"
        f"- Polarity: {pal.polarity.value}\n"
        f"- Background Canvas: {canvas_desc} / {surface_desc}\n"
        f"- Card Surface: {card_desc}\n"
        f"- Accent Highlights: {accent_desc}\n"
        f"- Primary Text Ink: {text_desc}\n\n"
        "TASK: Design a 6-slide storytelling LinkedIn carousel and write crisp 3-input FLUX conditioning prompts.\n"
        "CRITICAL FLUX TYPOGRAPHY & COLOR RULES:\n"
        "- NEVER include raw #RRGGBB hex strings or hexadecimal values inside kontext_prompt or dual_adapter_prompt — diffusion models literally print hex strings on cards! Describe colors verbally and tie them to Image 2.\n"
        "- Keep quoted text super short and clean so FLUX renders zero spelling errors: quoted_headline <= 4 words, quoted_body <= 6 words, plain words only (avoid punctuation-heavy handles like @user.notes).\n"
        "- In EVERY slide's kontext_prompt and dual_adapter_prompt, explicitly specify:\n"
        "  1) Preserve exact composition, typography scale, spacing, and UI widgets from Image 1.\n"
        "  2) Exact short quoted headline and subtext strings (\"...\").\n"
        "  3) Topic-relevant 3D/vector focal illustration matching Image 1's style.\n"
        "  4) Strictly apply Image 2's color palette, surface contrast, and lighting using natural color descriptions.\n"
        "- Slide 1 kind='cover', Slides 2-5 kind='body'/'code'/'comparison', Slide 6 kind='cta' featuring author name.\n\n"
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
    canvas_desc = hex_to_descriptive_color(pal.bg_canvas)
    card_desc = hex_to_descriptive_color(pal.bg_card)
    accent_desc = hex_to_descriptive_color(pal.accent)
    text_desc = hex_to_descriptive_color(pal.text_primary)

    prop_by_pillar: dict[PillarId, str] = {
        PillarId.FRONTEND: "sleek 3D translucent browser component layers and glowing DOM nodes",
        PillarId.BACKEND: "isometric 3D database stack and glowing connection pool pipelines",
        PillarId.SYSTEM_DESIGN: "3D isometric distributed microservice clusters and traffic gateway beams",
        PillarId.AI_ENGINEERING: "3D glowing vector embedding cubes connected by light beams",
        PillarId.ENGINEERING_CRAFT: "clean 3D glass code module cards and git branch nodes",
    }
    prop = prop_by_pillar[pillar]
    short_title = " ".join(topic.split()[:4])

    slide_specs: list[tuple[int, SlideKind, str, str, str]] = [
        (1, SlideKind.COVER, short_title, "Why systems stall at scale", prop),
        (2, SlideKind.BODY, "Hidden Bottleneck", "Unbounded requests stall workers fast", f"minimal {prop} bottleneck diagram"),
        (3, SlideKind.CODE, "Safe Pool Config", "Bound connections and queue timeouts", "clean floating dark editor card showing 3 tidy code lines"),
        (4, SlideKind.COMPARISON, "Naive vs Scaled", "Unbounded retries vs tight backpressure", "two clean side-by-side glass cards with check badge"),
        (5, SlideKind.BODY, "Measure p95 Latency", "Track queue wait before shipping", "minimal 3D glowing telemetry line chart card"),
        (6, SlideKind.CTA, "Save & Follow", f"Follow {brand.author_name}", "circular author avatar badge and glowing follow pill button"),
    ]

    slides: list[FluxSlidePrompt] = []
    for idx, kind, q_head, q_body, slide_prop in slide_specs:
        kontext = sanitize_flux_prompt(
            f"Follow the exact spatial layout, card proportions, {da.typography_style}, "
            f"and recurring UI elements ({ui_desc}) from image 1 on a clean 4:5 vertical canvas. "
            f'Render crisp spelled headline reading "{q_head}" and short supporting copy reading "{q_body}". '
            f"Replace the central visual with {slide_prop} matching {da.illustration_style}. "
            f"Strictly transfer the {pal.polarity.value} color harmony from image 2: {canvas_desc} background, "
            f"{card_desc} elevated surfaces, {accent_desc} glowing highlights, and sharp {text_desc} text on {da.surface_texture}."
        )
        dual = sanitize_flux_prompt(
            f"High-craft LinkedIn carousel slide ({da.design_archetype}) in 4:5 vertical format, "
            f"preserving the exact layout zones, margins, and {ui_desc} from image 1 with {da.typography_style}, "
            f'bold razor-sharp headline reading "{q_head}", clean subtext reading "{q_body}", '
            f"featuring {slide_prop}, strictly styled with image 2 palette: {canvas_desc} canvas, {card_desc} glass cards, "
            f"{accent_desc} accents, and high-contrast {text_desc} lettering, {da.surface_texture}."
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
            slides = []
            for item in parsed["slides"]:
                slide_obj = FluxSlidePrompt.model_validate(item)
                slide_obj = slide_obj.model_copy(
                    update={
                        "kontext_prompt": sanitize_flux_prompt(slide_obj.kontext_prompt),
                        "dual_adapter_prompt": sanitize_flux_prompt(slide_obj.dual_adapter_prompt),
                    }
                )
                slides.append(slide_obj)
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
