"""Deterministic pixel-quantization color palette extractor for Pinterest pins."""

import colorsys

from PIL import Image

from carousel_engine.config import contrast_ratio, hex_to_rgb, relative_luminance
from carousel_engine.models import PaletteSpec, PillarId, PinAsset, Polarity


def _rgb_to_hex(rgb: tuple[int, int, int]) -> str:
    r, g, b = (max(0, min(255, int(c))) for c in rgb)
    return f"#{r:02X}{g:02X}{b:02X}"


def _rgb_distance(a: tuple[int, int, int], b: tuple[int, int, int]) -> float:
    return sum((x - y) ** 2 for x, y in zip(a, b)) ** 0.5


def _shift_rgb(rgb: tuple[int, int, int], delta: int) -> tuple[int, int, int]:
    return tuple(max(0, min(255, c + delta)) for c in rgb)  # type: ignore[return-value]


def _blend_rgb(a: tuple[int, int, int], b: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    return tuple(int(round(x * (1.0 - t) + y * t)) for x, y in zip(a, b))  # type: ignore[return-value]


def _scale_value(rgb: tuple[int, int, int], factor: float) -> tuple[int, int, int]:
    h, s, v = colorsys.rgb_to_hsv(*(c / 255.0 for c in rgb))
    new_v = max(0.03, min(0.99, v * factor))
    r, g, b = colorsys.hsv_to_rgb(h, s, new_v)
    return (int(round(r * 255)), int(round(g * 255)), int(round(b * 255)))


def _crop_uniform_outer_frame(img: Image.Image) -> Image.Image:
    """Trim uniform outer browser/mockup margin when inner card contrasts strongly."""
    w, h = img.size
    if w < 80 or h < 80:
        return img
    border_px = max(4, int(min(w, h) * 0.04))
    top_strip = list(img.crop((0, 0, w, border_px)).getdata())
    avg_border = tuple(sum(p[i] for p in top_strip) // len(top_strip) for i in range(3))
    border_var = sum(_rgb_distance(p, avg_border) for p in top_strip) / len(top_strip)

    inset_x, inset_y = int(w * 0.12), int(h * 0.12)
    center = img.crop((inset_x, inset_y, w - inset_x, h - inset_y))
    center_px = list(center.resize((60, 60), Image.Resampling.NEAREST).getdata())
    avg_center = tuple(sum(p[i] for p in center_px) // len(center_px) for i in range(3))

    if border_var < 16.0 and _rgb_distance(avg_border, avg_center) > 40.0:
        margin_x, margin_y = int(w * 0.08), int(h * 0.08)
        return img.crop((margin_x, margin_y, w - margin_x, h - margin_y))
    return img


def _quantize_clusters(img: Image.Image, n_colors: int = 24) -> list[tuple[int, tuple[int, int, int]]]:
    sample = img.convert("RGB")
    sample.thumbnail((280, 280), Image.Resampling.NEAREST)
    quantized = sample.quantize(colors=n_colors, method=Image.Quantize.MEDIANCUT)
    palette_data = quantized.getpalette() or []
    counts = quantized.getcolors() or []
    clusters: list[tuple[int, tuple[int, int, int]]] = []
    for count, idx in sorted(counts, reverse=True):
        base = idx * 3
        if base + 2 < len(palette_data):
            rgb = (palette_data[base], palette_data[base + 1], palette_data[base + 2])
            clusters.append((count, rgb))
    return clusters


def _extract_vivid_candidates(img: Image.Image) -> list[tuple[int, tuple[int, int, int]]]:
    """Capture small high-chroma accent pixels before global MEDIANCUT dilutes them."""
    sm = img.convert("RGB")
    sm.thumbnail((160, 160), Image.Resampling.NEAREST)
    pixels = list(sm.getdata())
    vivid = [
        rgb
        for rgb in pixels
        if (max(rgb) - min(rgb)) >= 55
        and colorsys.rgb_to_hsv(*(c / 255.0 for c in rgb))[1] >= 0.42
        and colorsys.rgb_to_hsv(*(c / 255.0 for c in rgb))[2] >= 0.42
    ]
    if len(vivid) < max(12, int(len(pixels) * 0.008)):
        return []
    strip = Image.new("RGB", (len(vivid), 1))
    strip.putdata(vivid)
    q = strip.quantize(colors=min(4, len(vivid)), method=Image.Quantize.MEDIANCUT)
    pdata = q.getpalette() or []
    out: list[tuple[int, tuple[int, int, int]]] = []
    for cnt, idx in sorted(q.getcolors() or [], reverse=True):
        base = idx * 3
        if base + 2 < len(pdata):
            out.append((cnt, (pdata[base], pdata[base + 1], pdata[base + 2])))
    return out


def extract_palette_from_pin(
    pin: PinAsset,
    pillar: PillarId,
    name: str | None = None,
) -> PaletteSpec:
    """Extract a WCAG-verified color palette directly from a Pinterest pin's pixels."""
    if not pin.local_path.exists():
        raise FileNotFoundError(f"Pin image not found: {pin.local_path}")

    with Image.open(pin.local_path) as raw:
        cropped = _crop_uniform_outer_frame(raw.convert("RGB"))
        clusters = _quantize_clusters(cropped, n_colors=24)
        vivid_clusters = _extract_vivid_candidates(cropped)

    if not clusters:
        raise ValueError(f"Could not extract pixel clusters from {pin.local_path}")

    total_pixels = sum(c for c, _ in clusters)
    # Aggregate light vs dark pixel area so split dark shades still beat 1 uniform cream bucket
    light_weight = sum(c for c, rgb in clusters if relative_luminance(_rgb_to_hex(rgb)) >= 0.42)
    dark_weight = total_pixels - light_weight
    polarity = Polarity.LIGHT if light_weight > dark_weight else Polarity.DARK

    # Select bg_canvas within winning polarity (preferring clean readable canvas luminance)
    if polarity == Polarity.LIGHT:
        canvas_pool = [item for item in clusters if relative_luminance(_rgb_to_hex(item[1])) >= 0.58]
    else:
        canvas_pool = [item for item in clusters if relative_luminance(_rgb_to_hex(item[1])) <= 0.14]
    if not canvas_pool:
        canvas_pool = [
            item
            for item in clusters
            if (relative_luminance(_rgb_to_hex(item[1])) >= 0.42) == (polarity == Polarity.LIGHT)
        ] or clusters

    canvas_rgb = max(
        canvas_pool,
        key=lambda item: (item[0] / total_pixels) * (1.2 - 0.6 * colorsys.rgb_to_hsv(*(x / 255.0 for x in item[1]))[1]),
    )[1]

    # Secondary surface / card cluster near winning polarity
    surface_candidates = [
        rgb
        for count, rgb in clusters
        if (count / total_pixels) >= 0.02
        and 10.0 <= _rgb_distance(rgb, canvas_rgb) <= 95.0
        and ((relative_luminance(_rgb_to_hex(rgb)) >= 0.42) == (polarity == Polarity.LIGHT))
    ]
    if surface_candidates:
        card_rgb = surface_candidates[0]
        surface_rgb = _blend_rgb(canvas_rgb, card_rgb, 0.55)
    else:
        delta = -10 if polarity == Polarity.LIGHT else 12
        surface_rgb = _shift_rgb(canvas_rgb, delta // 2)
        card_rgb = (255, 255, 255) if polarity == Polarity.LIGHT and sum(canvas_rgb) < 730 else _shift_rgb(canvas_rgb, delta)

    # Text primary: prefer low-saturation pin ink clearing WCAG AA >= 4.5 on both canvas & card
    fallback_ink = "#0F172A" if polarity == Polarity.LIGHT else "#F8FAFC"
    # Guarantee canvas/card contrast against target ink by adjusting brightness slightly along exact hue if mid-tone
    for _ in range(8):
        if contrast_ratio(fallback_ink, _rgb_to_hex(canvas_rgb)) >= 4.7 and contrast_ratio(fallback_ink, _rgb_to_hex(card_rgb)) >= 4.7:
            break
        factor = 1.08 if polarity == Polarity.LIGHT else 0.78
        canvas_rgb = _scale_value(canvas_rgb, factor)
        surface_rgb = _scale_value(surface_rgb, factor)
        card_rgb = _scale_value(card_rgb, factor)

    bg_canvas = _rgb_to_hex(canvas_rgb)
    bg_surface = _rgb_to_hex(surface_rgb)
    bg_card = _rgb_to_hex(card_rgb)

    ink_candidates = [
        _rgb_to_hex(rgb)
        for _, rgb in clusters
        if colorsys.rgb_to_hsv(*(c / 255.0 for c in rgb))[1] < 0.35
        and contrast_ratio(_rgb_to_hex(rgb), bg_canvas) >= 4.5
        and contrast_ratio(_rgb_to_hex(rgb), bg_card) >= 4.5
    ]
    text_primary = max(ink_candidates, key=lambda hx: contrast_ratio(hx, bg_canvas)) if ink_candidates else fallback_ink

    # Chromatic accent: enforce real chroma & value so pitch black/grey doesn't beat neon/royal accents
    def _accent_score(item: tuple[int, tuple[int, int, int]], require_chroma: bool = True) -> float:
        count, rgb = item
        if _rgb_distance(rgb, canvas_rgb) < 35.0:
            return -1.0
        chroma = max(rgb) - min(rgb)
        h, s, v = colorsys.rgb_to_hsv(*(c / 255.0 for c in rgb))
        if require_chroma and (chroma < 38 or v < 0.25 or s < 0.24):
            return -1.0
        hex_c = _rgb_to_hex(rgb)
        cr = min(contrast_ratio(hex_c, bg_canvas), 9.0)
        if cr < 2.2:
            return -1.0
        area_boost = (count / total_pixels) ** 0.22
        return (s ** 1.45) * (chroma / 255.0) * (0.4 + 0.6 * v) * cr * area_boost

    accent_pool = vivid_clusters + clusters
    chromatic_accent = max(accent_pool, key=lambda item: _accent_score(item, require_chroma=True))
    if _accent_score(chromatic_accent, require_chroma=True) > 0:
        accent_rgb = chromatic_accent[1]
    else:
        fallback_accent = max(clusters, key=lambda item: _accent_score(item, require_chroma=False))
        accent_rgb = fallback_accent[1] if _accent_score(fallback_accent, require_chroma=False) > 0 else hex_to_rgb(text_primary)
    accent = _rgb_to_hex(accent_rgb)

    tp_rgb = hex_to_rgb(text_primary)
    sec_rgb = _blend_rgb(tp_rgb, canvas_rgb, 0.34)
    text_secondary = _rgb_to_hex(sec_rgb)
    if contrast_ratio(text_secondary, bg_canvas) < 4.5:
        text_secondary = _rgb_to_hex(_blend_rgb(tp_rgb, canvas_rgb, 0.20))

    border_rgb = _blend_rgb(card_rgb, tp_rgb, 0.16)
    border_subtle = _rgb_to_hex(border_rgb)

    swatches: list[str] = []
    for hx in [bg_canvas, bg_card, accent, text_primary, *(_rgb_to_hex(rgb) for _, rgb in clusters[:6])]:
        if hx not in swatches:
            swatches.append(hx)

    cr, cg, cb = card_rgb
    ar, ag, ab = accent_rgb
    return PaletteSpec(
        pillar=pillar,
        name=name or f"{pin.title or pin.pin_id} ({polarity.value})",
        polarity=polarity,
        source_pin_id=pin.pin_id,
        extracted_swatches=swatches[:6],
        bg_canvas=bg_canvas,
        bg_surface=bg_surface,
        bg_card=bg_card,
        bg_glass=f"rgba({cr}, {cg}, {cb}, 0.78)",
        text_primary=text_primary,
        text_secondary=text_secondary,
        accent=accent,
        accent_glow=f"rgba({ar}, {ag}, {ab}, 0.28)",
        border_subtle=border_subtle,
        code_theme="github-light" if polarity == Polarity.LIGHT else "tokyo-night",
        mood_keywords=[polarity.value, f"pin:{pin.pin_id}"],
    )
