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
    DaySlotKind,
    ExperimentalFormat,
    ExtractedReferences,
    FluxCarouselJob,
    FluxSlidePrompt,
    PillarId,
    SlideKind,
    ToolMention,
    TrendDomain,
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


_DEEP_ARCHITECTURE_TERMS = (
    "connection pooling",
    "postgres",
    "migrations",
    "distributed",
    "rate limiting",
    "kubernetes",
    "supply-chain",
    "jwt",
    "streaming",
    "architecture",
    "benchmark",
    "pipeline",
)


def compute_dynamic_slide_count(
    topic: str,
    slot_kind: DaySlotKind = DaySlotKind.KNOWLEDGE_CAROUSEL,
    domain: TrendDomain = TrendDomain.SOFTWARE_ENGINEERING,
    experimental_format: ExperimentalFormat | None = None,
    tool_mentions: list[ToolMention] | tuple[ToolMention, ...] = (),
    summary: str = "",
    max_slides: int = 7,
) -> int:
    """Compute an editorial-fit dynamic slide count bounded strictly within [1, min(max_slides, 7)]."""
    cap = max(1, min(int(max_slides), 7))
    text = f"{topic} {summary}".lower()
    n_tools = len(tool_mentions)

    if slot_kind == DaySlotKind.RICH_TREND:
        if n_tools >= 2:
            return min(cap, max(3, min(5, n_tools + 2)))
        if (
            domain == TrendDomain.UI_UX
            or len(summary.strip()) > 130
            or any(term in text for term in ("vs", "comparison", "workflow", "stack", "teardown", "benchmark", "steps"))
        ):
            return min(cap, 2)
        return 1

    if slot_kind == DaySlotKind.EXPERIMENTAL:
        if experimental_format == ExperimentalFormat.TOOL_SHOWDOWN:
            return min(cap, max(3, min(5, n_tools + 2 if n_tools >= 2 else 3)))
        if experimental_format == ExperimentalFormat.TEARDOWN_CASE_STUDY:
            return min(cap, 4 if n_tools >= 2 else 3)
        return min(cap, 2 if n_tools >= 1 else 1)

    # KNOWLEDGE_CAROUSEL
    if n_tools >= 2 and not any(term in text for term in ("distributed", "migrations", "pooling")):
        return min(cap, max(4, min(5, n_tools + 2)))
    if any(term in text for term in _DEEP_ARCHITECTURE_TERMS):
        return min(cap, 6)
    if domain == TrendDomain.UI_UX or any(term in text for term in ("tokens", "contrast", "minimal", "storybook", "quick")):
        return min(cap, 4)
    return min(cap, 5)


def _format_tool_directives(tool_mentions: list[ToolMention] | tuple[ToolMention, ...]) -> str:
    if not tool_mentions:
        return "None (keep illustration clean & purely architectural/conceptual)."
    lines = []
    for tm in tool_mentions[:4]:
        logo_hint = tm.logo_cue or f"crisp minimalist geometric vector brand logo mark for {tm.name}"
        role = tm.tagline or tm.category or "Developer tool"
        lines.append(f"- {tm.name} ({tm.domain or 'official tool'}): tagline='{role}' | logo={logo_hint}")
    return "\n".join(lines)


def _build_prompt_engineer_instruction(
    topic: str,
    pillar: PillarId,
    refs: ExtractedReferences,
    brand: BrandConfig,
    target_slides: int = 6,
    tool_mentions: list[ToolMention] | tuple[ToolMention, ...] = (),
) -> str:
    da = refs.design_analysis
    pal = refs.palette
    ui_list = ", ".join(da.ui_elements)
    canvas_desc = hex_to_descriptive_color(pal.bg_canvas)
    surface_desc = hex_to_descriptive_color(pal.bg_surface)
    card_desc = hex_to_descriptive_color(pal.bg_card)
    accent_desc = hex_to_descriptive_color(pal.accent)
    text_desc = hex_to_descriptive_color(pal.text_primary)
    tool_block = _format_tool_directives(tool_mentions)

    if target_slides == 1:
        structure_rule = (
            "- Generate EXACTLY 1 high-impact self-contained Slide 1 (kind='cover') summarizing the core insight cleanly."
        )
    elif target_slides == 2:
        structure_rule = (
            "- Generate EXACTLY 2 crisp slides: Slide 1 kind='cover' (hook + core shift), Slide 2 kind='cta' (practical takeaway + author CTA)."
        )
    else:
        structure_rule = (
            f"- Generate EXACTLY {target_slides} tight slides: Slide 1 kind='cover', Slides 2..{target_slides - 1} kind='body'/'code'/'comparison' "
            f"(focus 1 clear idea or 1-2 tools per slide so layouts stay simple), Slide {target_slides} kind='cta' featuring author name."
        )

    return (
        "You are an experienced Visual Creative Director and senior FLUX Image Prompt Engineer.\n"
        "The image generation model receives THREE explicit inputs:\n"
        "1) IMAGE 1 (first reference image): Layout & Typography Reference. Faithfully preserve its exact spatial geometry, card hierarchy, font weight/personality, badges, margins, and editorial aesthetic.\n"
        "2) IMAGE 2 (second reference image): Color Mood & Surface Lighting Reference. Strictly transfer Image 2's extracted color harmony and contrast polarity.\n"
        "3) THIS ENGINEERED PROMPT.\n\n"
        f"TOPIC: {topic} (Pillar: {pillar.value})\n"
        f"DYNAMIC SLIDE COUNT: {target_slides} slide(s)\n"
        f"AUTHOR HANDLE / FOOTER TAG: {brand.linkedin_handle} (render exact spelling '{brand.linkedin_handle}' in bottom-left; NEVER write '@fullstack.notes')\n"
        f"AUTHOR CTA: {brand.author_name} - '{brand.cta_text}'\n\n"
        f"FEATURED TOOLS & LOGO BADGES (if any, keep cards minimal with crisp vector brand logo mark + exact tool name):\n"
        f"{tool_block}\n\n"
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
        f"TASK: Design a {target_slides}-slide minimalist LinkedIn deck and write crisp 3-input FLUX conditioning prompts.\n"
        "CRITICAL FLUX TYPOGRAPHY, LOGO & COLOR RULES:\n"
        "- NEVER include raw #RRGGBB hex strings or hexadecimal values inside kontext_prompt or dual_adapter_prompt — diffusion models literally print hex strings on cards! Describe colors verbally and tie them to Image 2.\n"
        "- Keep quoted text super short and clean so visuals render zero spelling errors: quoted_headline <= 4 words, quoted_body <= 6 words, plain words only.\n"
        "- When tools are present on a slide, populate `tool_mentions` on that slide (max 2 tools per slide) AND describe a crisp minimalist vector brand logo badge + exact tool name label cleanly integrated inside the card.\n"
        "- In EVERY slide's kontext_prompt and dual_adapter_prompt, explicitly specify:\n"
        "  1) Preserve exact composition, typography scale, spacing, and UI widgets from Image 1.\n"
        "  2) Exact short quoted headline and subtext strings (\"...\").\n"
        "  3) Topic-relevant 3D/vector focal illustration (and clean tool logo badges when tools appear) matching Image 1's style.\n"
        "  4) Strictly apply Image 2's color palette, surface contrast, and lighting using natural color descriptions.\n"
        f"{structure_rule}\n\n"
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
        '      "tool_mentions": [{"name": "...", "tagline": "...", "domain": "...", "logo_cue": "..."}],\n'
        '      "kontext_prompt": "...",\n'
        '      "dual_adapter_prompt": "...",\n'
        '      "negative_prompt": "..."\n'
        "    }\n"
        "  ]\n"
        "}"
    )


def _clamp_words(text: str, max_words: int) -> str:
    return " ".join((text or "").split()[:max_words]).strip()


def _offline_engineered_slides(
    topic: str,
    pillar: PillarId,
    refs: ExtractedReferences,
    brand: BrandConfig,
    target_slides: int = 6,
    tool_mentions: list[ToolMention] | tuple[ToolMention, ...] = (),
) -> tuple[str, list[FluxSlidePrompt]]:
    da = refs.design_analysis
    pal = refs.palette
    ui_desc = ", ".join(da.ui_elements[:3])
    canvas_desc = hex_to_descriptive_color(pal.bg_canvas)
    card_desc = hex_to_descriptive_color(pal.bg_card)
    accent_desc = hex_to_descriptive_color(pal.accent)
    text_desc = hex_to_descriptive_color(pal.text_primary)

    prop_by_pillar: dict[PillarId, str] = {
        PillarId.FRONTEND: "sleek 3D translucent browser UI component cards and glowing layout grid nodes",
        PillarId.BACKEND: "isometric 3D database stack and glowing connection pool pipelines",
        PillarId.SYSTEM_DESIGN: "3D isometric distributed microservice clusters and traffic gateway beams",
        PillarId.AI_ENGINEERING: "3D glowing vector embedding cubes and minimalist AI workflow nodes",
        PillarId.ENGINEERING_CRAFT: "clean 3D glass code module cards and git branch nodes",
    }
    prop = prop_by_pillar[pillar]
    short_title = _clamp_words(topic, 4)
    tools = list(tool_mentions)

    specs: list[tuple[int, SlideKind, str, str, str, list[ToolMention]]] = []
    if target_slides == 1:
        lead_tools = tools[:2]
        sub = _clamp_words(lead_tools[0].tagline, 6) if lead_tools and lead_tools[0].tagline else "Why simplicity wins in production"
        specs.append((1, SlideKind.COVER, short_title, sub, prop, lead_tools))
    elif target_slides == 2:
        specs.append((1, SlideKind.COVER, short_title, "Key engineering pattern to keep", prop, tools[:2]))
        specs.append(
            (
                2,
                SlideKind.CTA,
                "Save & Apply",
                _clamp_words(f"Follow {brand.author_name}", 6),
                "minimal checklist card with glowing check pill and author avatar",
                [],
            )
        )
    else:
        specs.append(
            (
                1,
                SlideKind.COVER,
                short_title,
                "Clean stack for modern builders" if tools else "Why systems stall at scale",
                prop,
                tools[:2] if tools else [],
            )
        )
        middle_needed = target_slides - 2
        if tools and middle_needed > 0:
            for offset in range(middle_needed):
                idx = offset + 2
                if offset < len(tools):
                    tm = tools[offset]
                    q_head = _clamp_words(tm.name, 4)
                    q_body = _clamp_words(tm.tagline or f"Official {tm.category}", 6)
                    slide_prop = (
                        f"clean minimalist card spotlight featuring vector logo emblem ({tm.logo_cue or tm.name}) "
                        f"next to floating UI preview card"
                    )
                    specs.append((idx, SlideKind.BODY, q_head, q_body, slide_prop, [tm]))
                elif offset == middle_needed - 1 and len(tools) >= 2:
                    names = " + ".join(t.name for t in tools[:2])
                    specs.append(
                        (
                            idx,
                            SlideKind.COMPARISON,
                            "How They Fit",
                            _clamp_words(names, 6),
                            f"side-by-side glass workflow cards linking {names} badges",
                            tools[:2],
                        )
                    )
                else:
                    specs.append(
                        (
                            idx,
                            SlideKind.BODY,
                            "Verify UI States",
                            "Test accessibility and contrast early",
                            "clean dark UI token preview panel with subtle highlight glow",
                            [],
                        )
                    )
        else:
            default_middle: list[tuple[SlideKind, str, str, str]] = [
                (SlideKind.BODY, "Hidden Bottleneck", "Unbounded requests stall workers fast", f"minimal {prop} bottleneck diagram"),
                (SlideKind.CODE, "Safe Pool Config", "Bound connections and queue timeouts", "clean floating dark editor card showing 3 tidy code lines"),
                (SlideKind.COMPARISON, "Naive vs Scaled", "Unbounded retries vs tight backpressure", "two clean side-by-side glass cards with check badge"),
                (SlideKind.BODY, "Measure p95 Latency", "Track queue wait before shipping", "minimal 3D glowing telemetry line chart card"),
                (SlideKind.BODY, "Ship Clean Guardrails", "Automate health checks before deploy", "clean modular monitoring card with green status pill"),
            ]
            for offset in range(middle_needed):
                kind, qh, qb, sp = default_middle[offset % len(default_middle)]
                specs.append((offset + 2, kind, qh, qb, sp, []))

        specs.append(
            (
                target_slides,
                SlideKind.CTA,
                "Save & Follow",
                _clamp_words(f"Follow {brand.author_name}", 6),
                "circular author avatar badge and glowing follow pill button",
                [],
            )
        )

    slides: list[FluxSlidePrompt] = []
    for idx, kind, q_head, q_body, slide_prop, slide_tools in specs:
        logo_clause = ""
        if slide_tools:
            parts = [f"minimalist vector brand logo for '{t.name}' ({t.logo_cue or t.name})" for t in slide_tools]
            logo_clause = f" Include crisp icon badges with exact spelled tool names: {', '.join(parts)}."
        kontext = sanitize_flux_prompt(
            f"Follow the exact spatial layout, card proportions, {da.typography_style}, "
            f"and recurring UI elements ({ui_desc}) from image 1 on a clean 4:5 vertical canvas. "
            f'Render crisp spelled headline reading "{q_head}" and short supporting copy reading "{q_body}". '
            f'Place footer handle reading "{brand.linkedin_handle}" cleanly at the bottom-left. '
            f"Replace the central visual with {slide_prop} matching {da.illustration_style}.{logo_clause} "
            f"Strictly transfer the {pal.polarity.value} color harmony from image 2: {canvas_desc} background, "
            f"{card_desc} elevated surfaces, {accent_desc} glowing highlights, and sharp {text_desc} text on {da.surface_texture}."
        )
        dual = sanitize_flux_prompt(
            f"High-craft LinkedIn carousel slide ({da.design_archetype}) in 4:5 vertical format, "
            f"preserving the exact layout zones, margins, and {ui_desc} from image 1 with {da.typography_style}, "
            f'bold razor-sharp headline reading "{q_head}", clean subtext reading "{q_body}", '
            f'footer handle reading "{brand.linkedin_handle}", '
            f"featuring {slide_prop},{logo_clause} strictly styled with image 2 palette: {canvas_desc} canvas, {card_desc} glass cards, "
            f"{accent_desc} accents, and high-contrast {text_desc} lettering, {da.surface_texture}."
        )
        slides.append(
            FluxSlidePrompt(
                index=idx,
                kind=kind,
                quoted_headline=q_head,
                quoted_body=q_body,
                tech_visual_prop=slide_prop,
                tool_mentions=slide_tools,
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
    target_slides: int | None = None,
    tool_mentions: list[ToolMention] | None = None,
    slot_kind: DaySlotKind = DaySlotKind.KNOWLEDGE_CAROUSEL,
    domain: TrendDomain = TrendDomain.SOFTWARE_ENGINEERING,
    experimental_format: ExperimentalFormat | None = None,
    summary: str = "",
) -> FluxCarouselJob:
    """Build and persist a validated dynamic FluxCarouselJob combining Layout Ref + Palette Ref."""
    resolved_pillar = pillar or classify_topic_pillar(topic)
    tools = list(tool_mentions or [])
    resolved_slides = (
        max(1, min(int(target_slides), 7))
        if target_slides is not None
        else compute_dynamic_slide_count(
            topic=topic,
            slot_kind=slot_kind,
            domain=domain,
            experimental_format=experimental_format,
            tool_mentions=tools,
            summary=summary,
        )
    )

    if offline or backend is None:
        caption, slides = _offline_engineered_slides(
            topic,
            resolved_pillar,
            refs,
            brand,
            target_slides=resolved_slides,
            tool_mentions=tools,
        )
    else:
        instruction = _build_prompt_engineer_instruction(
            topic,
            resolved_pillar,
            refs,
            brand,
            target_slides=resolved_slides,
            tool_mentions=tools,
        )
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
            for item in list(parsed["slides"])[:7]:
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
        tool_mentions=tools,
        slides=slides,
    )
    target_path = out_file or (refs.layout_ref_path.parent / "flux_job.json")
    target_path.parent.mkdir(parents=True, exist_ok=True)
    target_path.write_text(job.model_dump_json(indent=2), encoding="utf-8")
    return job
