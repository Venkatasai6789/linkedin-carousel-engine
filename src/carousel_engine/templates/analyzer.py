"""Vision-LLM layout blueprint analyzer with collage isolation."""

import json
from pathlib import Path
import re
from typing import Protocol

from PIL import Image, ImageStat
from pydantic import ValidationError

from carousel_engine.models import LayoutBlueprint, PinAsset


class BlueprintParseError(ValueError):
    """Raised when Vision layout output cannot be parsed into LayoutBlueprint."""


class VisionBackend(Protocol):
    def analyze_image(self, image_bytes: bytes, mime_type: str, prompt: str) -> str: ...


class GeminiVisionBackend:
    """Multimodal Vision backend powered by Google GenAI."""

    def __init__(self, api_key: str, model: str = "gemini-2.5-flash") -> None:
        from google import genai  # lazy import so offline unit tests stay isolated
        self._client = genai.Client(api_key=api_key)
        self._model = model

    def analyze_image(self, image_bytes: bytes, mime_type: str, prompt: str) -> str:
        from google.genai import types

        response = self._client.models.generate_content(
            model=self._model,
            contents=[
                types.Part.from_bytes(data=image_bytes, mime_type=mime_type),
                prompt,
            ],
        )
        return response.text or ""


class OfflineFallbackVisionBackend:
    """Deterministic Pillow structural analyzer for offline smoke testing without an API key."""

    def analyze_image(self, image_bytes: bytes, mime_type: str, prompt: str) -> str:
        import io

        with Image.open(io.BytesIO(image_bytes)) as raw:
            img = raw.convert("RGB")
            w, h = img.size
            crop = img.crop((int(w * 0.08), int(h * 0.08), int(w * 0.92), int(h * 0.92))) if w >= 80 and h >= 80 else img
            stat = ImageStat.Stat(crop)
            mean_lum = sum(stat.mean) / 3.0
            std_dev = sum(stat.stddev) / 3.0
            is_wide_collage = (w / max(1, h)) > 1.05

        if mean_lum < 95 and std_dev > 55:
            archetype = "editorial_grid"
            effect = "solid_editorial"
            badge = "pill"
            align = "left"
            slot = "right_split"
        elif mean_lum < 145:
            archetype = "navy_case_study"
            effect = "gradient_glass"
            badge = "numbered"
            align = "left"
            slot = "bottom"
        else:
            archetype = "soft_aura_glass"
            effect = "aura_glow"
            badge = "pill"
            align = "center" if std_dev < 65 else "left"
            slot = "bottom"

        payload = {
            "template_id": "offline_extracted",
            "archetype": archetype,
            "source_pin_id": "offline",
            "was_collage_isolated": is_wide_collage,
            "header_alignment": align,
            "padding_px": 68,
            "card_radius_px": 20 if effect != "solid_editorial" else 12,
            "border_style": "hairline",
            "background_effect": effect,
            "headline_scale": "2xl" if archetype == "editorial_grid" else "xl",
            "badge_style": badge,
            "artwork_slot": slot,
            "footer_style": "avatar_cta",
        }
        return json.dumps(payload)


def _strip_code_fences(raw: str) -> str:
    text = raw.strip()
    fence_match = re.search(r"```(?:json)?\s*(.*?)\s*```", text, flags=re.DOTALL | re.IGNORECASE)
    if fence_match:
        return fence_match.group(1).strip()
    return text


def _build_layout_prompt(template_id: str, pin_id: str) -> str:
    return (
        "Analyze this Pinterest carousel inspiration image pixel-by-pixel for LAYOUT GEOMETRY ONLY.\n"
        "CRITICAL RULES:\n"
        "1. If the image is a multi-card mockup, banner, or 3x2/3x3 collage (e.g., with outer marketing banners like "
        "'LinkedIn Carousel Post Template'), set was_collage_isolated=true and analyze ONLY ONE single primary slide card inside it—ignore the outer collage frame and wrapper text.\n"
        "2. Do NOT output or invent any colors—color mood is supplied separately by topic palettes.\n"
        "3. Return ONLY valid JSON matching this exact schema (no prose):\n"
        "{\n"
        f'  "template_id": "{template_id}",\n'
        f'  "source_pin_id": "{pin_id}",\n'
        '  "archetype": "soft_aura_glass" | "editorial_grid" | "navy_case_study" | "tech_dot_grid" | "custom",\n'
        '  "was_collage_isolated": true | false,\n'
        '  "header_alignment": "left" | "center",\n'
        '  "padding_px": integer (36..120),\n'
        '  "card_radius_px": integer (0..40),\n'
        '  "border_style": "none" | "hairline" | "glow",\n'
        '  "background_effect": "aura_glow" | "solid_editorial" | "gradient_glass" | "dot_grid",\n'
        '  "headline_scale": "lg" | "xl" | "2xl",\n'
        '  "badge_style": "pill" | "tag" | "numbered" | "none",\n'
        '  "artwork_slot": "top" | "bottom" | "right_split" | "background_subtle",\n'
        '  "footer_style": "minimal_handle" | "progress_dots" | "avatar_cta"\n'
        "}"
    )


def analyze_pin_to_blueprint(
    pin: PinAsset,
    backend: VisionBackend,
    template_id: str | None = None,
) -> LayoutBlueprint:
    if not pin.local_path.exists():
        raise FileNotFoundError(f"Pin image not found: {pin.local_path}")

    resolved_id = template_id or f"tpl_{pin.pin_id}"
    ext = pin.local_path.suffix.lower().lstrip(".")
    mime = "image/jpeg" if ext in {"jpg", "jpeg"} else f"image/{ext or 'png'}"
    image_bytes = pin.local_path.read_bytes()

    prompt = _build_layout_prompt(resolved_id, pin.pin_id)
    raw_output = backend.analyze_image(image_bytes=image_bytes, mime_type=mime, prompt=prompt)
    cleaned = _strip_code_fences(raw_output)
    try:
        data = json.loads(cleaned)
        if not isinstance(data, dict):
            raise BlueprintParseError("Vision response JSON must be an object")
        data["template_id"] = resolved_id
        data["source_pin_id"] = pin.pin_id
        return LayoutBlueprint.model_validate(data)
    except (json.JSONDecodeError, ValidationError) as exc:
        raise BlueprintParseError(f"Invalid LayoutBlueprint from Vision backend: {exc}") from exc
