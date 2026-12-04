"""Configuration loaders and WCAG contrast verification."""

from pathlib import Path
import re
import time
import yaml

from carousel_engine.models import BrandConfig, PaletteSpec, PillarId, Polarity

CODE_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)\s*```", flags=re.DOTALL | re.IGNORECASE)


def strip_code_fences(raw: str) -> str:
    """Extract inner payload from optional Markdown ```json ... ``` fences."""
    text = (raw or "").strip()
    match = CODE_FENCE_RE.search(text)
    return match.group(1).strip() if match else text


def generate_with_model_fallback(
    client,
    models: tuple[str, ...],
    contents,
    config=None,
    error_cls: type[Exception] = RuntimeError,
    max_attempts: int = 2,
    retry_delay_seconds: float = 2.0,
):
    """Try primary Gemini model, failing over across models and brief transient 503/429 backoff."""
    expanded = list(models)
    if "gemini-2.5-flash" in expanded and "gemini-2.5-flash-lite" not in expanded:
        expanded.append("gemini-2.5-flash-lite")

    unique_models: list[str] = []
    for m in expanded:
        if m and m not in unique_models:
            unique_models.append(m)

    last_exc: Exception | None = None
    for attempt in range(max_attempts):
        for model_name in unique_models:
            try:
                if config is not None:
                    return client.models.generate_content(model=model_name, contents=contents, config=config)
                return client.models.generate_content(model=model_name, contents=contents)
            except Exception as exc:
                last_exc = exc
                msg = str(exc).lower()
                status = getattr(exc, "code", None)
                if status in {404, 429, 500, 503, 504} or any(
                    tok in msg for tok in ("503", "429", "unavailable", "high demand", "overloaded", "not found")
                ):
                    continue
                raise error_cls(f"Gemini API failure on {model_name}: {exc}") from exc
        if attempt + 1 < max_attempts and retry_delay_seconds > 0:
            time.sleep(retry_delay_seconds * (attempt + 1))
    raise error_cls(f"All Gemini models failed ({', '.join(unique_models)}): {last_exc}") from last_exc

MIN_WCAG_AA_CONTRAST = 4.5
LIGHT_CODE_THEMES = {"github-light", "catppuccin-latte", "friendly", "default"}
DARK_CODE_THEMES = {"tokyo-night", "night-owl", "one-dark-pro", "monokai", "native", "dracula"}


def _srgb_channel_to_linear(channel_0_255: int) -> float:
    c = channel_0_255 / 255.0
    return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4


def hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    cleaned = hex_color.strip().lstrip("#")
    if len(cleaned) != 6:
        raise ValueError(f"Invalid hex color: {hex_color!r}")
    return int(cleaned[0:2], 16), int(cleaned[2:4], 16), int(cleaned[4:6], 16)


def relative_luminance(hex_color: str) -> float:
    r, g, b = hex_to_rgb(hex_color)
    return (
        0.2126 * _srgb_channel_to_linear(r)
        + 0.7152 * _srgb_channel_to_linear(g)
        + 0.0722 * _srgb_channel_to_linear(b)
    )


def contrast_ratio(hex_a: str, hex_b: str) -> float:
    """Compute WCAG 2.1 contrast ratio in [1.0, 21.0] between two #RRGGBB colors."""
    lum_a = relative_luminance(hex_a)
    lum_b = relative_luminance(hex_b)
    lighter = max(lum_a, lum_b)
    darker = min(lum_a, lum_b)
    return (lighter + 0.05) / (darker + 0.05)


def validate_palette_accessibility(palette: PaletteSpec) -> None:
    canvas_ratio = contrast_ratio(palette.text_primary, palette.bg_canvas)
    if canvas_ratio < MIN_WCAG_AA_CONTRAST:
        raise ValueError(
            f"Palette {palette.name!r} text_primary vs bg_canvas contrast {canvas_ratio:.2f} < {MIN_WCAG_AA_CONTRAST}"
        )
    card_ratio = contrast_ratio(palette.text_primary, palette.bg_card)
    if card_ratio < MIN_WCAG_AA_CONTRAST:
        raise ValueError(
            f"Palette {palette.name!r} text_primary vs bg_card contrast {card_ratio:.2f} < {MIN_WCAG_AA_CONTRAST}"
        )
    if palette.polarity == Polarity.LIGHT and palette.code_theme not in LIGHT_CODE_THEMES:
        raise ValueError(f"Light palette {palette.name!r} must use a light code_theme, got {palette.code_theme!r}")
    if palette.polarity == Polarity.DARK and palette.code_theme not in DARK_CODE_THEMES:
        raise ValueError(f"Dark palette {palette.name!r} must use a dark code_theme, got {palette.code_theme!r}")


def load_palettes(path: Path) -> dict[PillarId, PaletteSpec]:
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    entries = raw.get("palettes", raw) if isinstance(raw, dict) else {}
    palettes: dict[PillarId, PaletteSpec] = {}
    for key, payload in entries.items():
        pillar = PillarId(key)
        spec = PaletteSpec.model_validate({**payload, "pillar": pillar})
        validate_palette_accessibility(spec)
        palettes[pillar] = spec
    return palettes


def save_palettes(palettes: dict[PillarId, PaletteSpec], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    serialized = {
        "palettes": {
            pillar.value: spec.model_dump(mode="json")
            for pillar, spec in palettes.items()
        }
    }
    path.write_text(yaml.safe_dump(serialized, sort_keys=False), encoding="utf-8")


def load_brand_config(path: Path) -> BrandConfig:
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return BrandConfig.model_validate(raw)
