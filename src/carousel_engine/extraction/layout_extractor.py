"""Single-slide isolation, Canny layout map generation, and visual UI analysis."""

import json
from pathlib import Path
import re
import shutil
from typing import Protocol

from PIL import Image, ImageEnhance, ImageFilter, ImageOps, ImageStat
from pydantic import ValidationError

from carousel_engine.config import validate_palette_accessibility
from carousel_engine.models import (
    ExtractedReferences,
    PillarId,
    PinAsset,
    VisualDesignAnalysis,
)
from carousel_engine.templates.palette_extractor import extract_palette_from_pin


class DesignExtractionError(ValueError):
    """Raised when Vision layout extraction fails schema validation."""


class VisionAnalyzerBackend(Protocol):
    def analyze_image(self, image_bytes: bytes, mime_type: str, prompt: str) -> str: ...


class GeminiDesignAnalyzer:
    """Multimodal Vision analyzer using Google GenAI for pixel/UI layout extraction."""

    def __init__(self, api_key: str, model: str = "gemini-2.5-flash") -> None:
        from google import genai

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


class OfflineDesignAnalyzer:
    """Heuristic analyzer for offline testing when GEMINI_API_KEY is absent."""

    def analyze_image(self, image_bytes: bytes, mime_type: str, prompt: str) -> str:
        import io

        with Image.open(io.BytesIO(image_bytes)) as raw:
            img = raw.convert("RGB")
            w, h = img.size
            aspect = w / max(1, h)
            stat = ImageStat.Stat(img)
            mean_lum = sum(stat.mean) / 3.0

        # Detect wide promo mockup banners (like 3x2 mockup on purple canvas) vs 3x3 square grid vs single card
        if aspect > 1.35:
            is_collage = True
            box = {"x_min": 0.47, "y_min": 0.20, "x_max": 0.59, "y_max": 0.50}
            archetype = "soft_aura_minimal_card"
            typography = "Bold condensed geometric sans-serif title on clean frosted surface with tiny bottom handle"
            ui_elements = [
                "soft radial corner aura blur",
                "centered bold geometric headline",
                "minimalist brand footer mark",
                "circular next-slide arrow button bottom-right",
            ]
            texture = "smooth matte frost surface with soft atmospheric gradient glow"
            illustration = "clean minimalist abstract accent without clutter"
        elif 0.72 <= aspect <= 0.85 and mean_lum < 120:
            is_collage = True
            box = {"x_min": 0.35, "y_min": 0.35, "x_max": 0.65, "y_max": 0.61}
            archetype = "obsidian_editorial_grid"
            typography = "Oversized tight-tracked uppercase condensed sans headline with small pill CTA"
            ui_elements = [
                "top-left brand wordmark",
                "oversized stacked condensed headline",
                "high-contrast 3D hero cutout center-bottom",
                "circular arrow badge bottom-right",
            ]
            texture = "deep matte obsidian background with sharp editorial typography contrast"
            illustration = "sleek studio-lit 3D isometric object cutout"
        elif aspect > 1.05:
            is_collage = True
            box = {"x_min": 0.10, "y_min": 0.24, "x_max": 0.43, "y_max": 0.86}
            archetype = "corporate_case_study_card"
            typography = "Clean modern grotesque headline inside crisp floating card with tag pill"
            ui_elements = [
                "uppercase category tag top-left",
                "clean editorial question/statement title",
                "rounded bottom visual strip inside card",
                "circular arrow action dot bottom-right",
            ]
            texture = "layered floating card over deep atmospheric gradient backdrop"
            illustration = "sleek cropped architectural 3D render strip"
        else:
            is_collage = False
            box = {"x_min": 0.04, "y_min": 0.04, "x_max": 0.96, "y_max": 0.96}
            archetype = "modern_tech_editorial"
            typography = "Crisp geometric sans-serif headline with balanced subtitle hierarchy"
            ui_elements = [
                "top badge pill",
                "elevated central content frame",
                "subtle grid or glow texture",
                "clean bottom slide indicator",
            ]
            texture = "modern glassmorphic surface with subtle glow depth"
            illustration = "clean 3D tech diagram or node graphic"

        payload = {
            "source_pin_id": "offline",
            "is_collage": is_collage,
            "primary_card_box": box,
            "design_archetype": archetype,
            "typography_style": typography,
            "ui_elements": ui_elements,
            "surface_texture": texture,
            "illustration_style": illustration,
            "spatial_zones": {
                "header": "top 12% reserved for small badge/logo and slide counter",
                "headline": "upper-middle bold typographic hook",
                "visual_body": "lower-middle card, code block, or 3D visual focal area",
                "footer": "bottom 10% for handle and circular swipe arrow",
            },
            "background_notes": "Isolated single card reference for FLUX layout conditioning",
        }
        return json.dumps(payload)


def extract_canny_edges(img: Image.Image) -> Image.Image:
    """Produce a crisp black-background white-edge structural map via Pillow."""
    # Downscale briefly to normalize upscaled soft thumbnails before edge pass
    gray = ImageOps.autocontrast(img.convert("L"))
    norm = gray.resize((224, 280), Image.Resampling.BILINEAR)
    edges = norm.filter(ImageFilter.FIND_EDGES)
    boosted = ImageOps.autocontrast(edges)
    # Keep top structural contours (headline blocks, cards, buttons) cleanly visible
    hist = boosted.histogram()
    total = sum(hist)
    cutoff = 28
    acc = 0
    for val in range(255, -1, -1):
        acc += hist[val]
        if acc >= total * 0.12:
            cutoff = max(18, val)
            break
    clean = boosted.point(lambda p: 255 if p >= cutoff else 0).resize(img.size, Image.Resampling.NEAREST)
    return clean.convert("RGB")


def _strip_code_fences(raw: str) -> str:
    text = raw.strip()
    match = re.search(r"```(?:json)?\s*(.*?)\s*```", text, flags=re.DOTALL | re.IGNORECASE)
    return match.group(1).strip() if match else text


def _build_design_analysis_prompt(pin_id: str) -> str:
    return (
        "Inspect this Pinterest carousel inspiration image pixel-by-pixel.\n"
        "You are extracting UI elements, typography personality, spatial geometry, and single-card crop bounds so an image generation model (FLUX) can replicate the exact design aesthetic.\n"
        "RULES:\n"
        "1. If the image is a collage, 3x2 grid, 3x3 grid, or marketing banner showing multiple carousel slides (e.g., 'LinkedIn Carousel Post Template'), set is_collage=true and set primary_card_box to normalized [0..1] coordinates tightly framing ONE clean, readable single slide card inside the image (excluding browser buttons and promo banners).\n"
        "2. Describe every concrete UI element, font personality (weight, condensed vs geometric, uppercase vs sentence case, alignment), surface texture (matte, frosted glass, radial aura, dot matrix), and illustration/3D style.\n"
        "3. Return ONLY valid JSON matching this schema:\n"
        "{\n"
        f'  "source_pin_id": "{pin_id}",\n'
        '  "is_collage": true | false,\n'
        '  "primary_card_box": {"x_min": float, "y_min": float, "x_max": float, "y_max": float},\n'
        '  "design_archetype": "concise snake_case style name",\n'
        '  "typography_style": "detailed font weight, tracking, alignment, hierarchy description",\n'
        '  "ui_elements": ["list every visible UI widget, badge, border, button, icon, avatar card"],\n'
        '  "surface_texture": "exact surface material, glass blur, glow, grain, or dot-grid description",\n'
        '  "illustration_style": "3D render, cutout photo, vector icon, or minimalist style",\n'
        '  "spatial_zones": {"header": "...", "headline": "...", "visual_body": "...", "footer": "..."},\n'
        '  "background_notes": "brief note on what was isolated"\n'
        "}"
    )


def isolate_and_analyze_layout(
    pin: PinAsset,
    out_dir: Path,
    backend: VisionAnalyzerBackend,
    target_size: tuple[int, int] = (896, 1120),
) -> tuple[Path, Path, VisualDesignAnalysis]:
    """Analyze pin, isolate single slide card at 896x1120 (4:5), and generate Canny map."""
    if not pin.local_path.exists():
        raise FileNotFoundError(f"Layout pin not found: {pin.local_path}")

    out_dir.mkdir(parents=True, exist_ok=True)
    ext = pin.local_path.suffix.lower().lstrip(".")
    mime = "image/jpeg" if ext in {"jpg", "jpeg"} else f"image/{ext or 'png'}"
    raw_bytes = pin.local_path.read_bytes()

    raw_output = backend.analyze_image(raw_bytes, mime, _build_design_analysis_prompt(pin.pin_id))
    cleaned = _strip_code_fences(raw_output)
    try:
        parsed = json.loads(cleaned)
        if not isinstance(parsed, dict):
            raise DesignExtractionError("Vision layout analysis JSON must be an object")
        parsed["source_pin_id"] = pin.pin_id
        analysis = VisualDesignAnalysis.model_validate(parsed)
    except (json.JSONDecodeError, ValidationError) as exc:
        raise DesignExtractionError(f"Invalid VisualDesignAnalysis JSON: {exc}") from exc

    with Image.open(pin.local_path) as raw_img:
        rgb = raw_img.convert("RGB")
        w, h = rgb.size
        box = analysis.primary_card_box
        crop_coords = (
            int(round(box.x_min * w)),
            int(round(box.y_min * h)),
            max(int(round(box.x_max * w)), int(round(box.x_min * w)) + 8),
            max(int(round(box.y_max * h)), int(round(box.y_min * h)) + 8),
        )
        isolated = rgb.crop(crop_coords)
        iso_aspect = isolated.width / max(1, isolated.height)
        if abs(iso_aspect - (target_size[0] / target_size[1])) <= 0.35:
            canvas = ImageOps.fit(isolated, target_size, method=Image.Resampling.LANCZOS)
        else:
            fitted = ImageOps.contain(isolated, target_size, method=Image.Resampling.LANCZOS)
            edge_bg = isolated.resize((1, 1), Image.Resampling.BILINEAR).getpixel((0, 0))
            canvas = Image.new("RGB", target_size, edge_bg)
            ox = (target_size[0] - fitted.width) // 2
            oy = (target_size[1] - fitted.height) // 2
            canvas.paste(fitted, (ox, oy))

    ref_path = out_dir / "layout_ref_4x5.png"
    canny_path = out_dir / "layout_canny.png"
    canvas.save(ref_path)
    extract_canny_edges(canvas).save(canny_path)
    (out_dir / "layout_spec.json").write_text(analysis.model_dump_json(indent=2), encoding="utf-8")
    return ref_path, canny_path, analysis


def extract_references(
    layout_pin: PinAsset,
    palette_pin: PinAsset,
    pillar: PillarId,
    out_dir: Path,
    backend: VisionAnalyzerBackend,
) -> ExtractedReferences:
    """Extract single-slide Layout Ref (Image 1) and pixel-grounded Palette Ref (Image 2)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    ref_path, canny_path, analysis = isolate_and_analyze_layout(layout_pin, out_dir, backend=backend)

    palette = extract_palette_from_pin(palette_pin, pillar=pillar)
    validate_palette_accessibility(palette)

    palette_copy_path = out_dir / f"palette_ref{palette_pin.local_path.suffix.lower() or '.png'}"
    shutil.copy2(palette_pin.local_path, palette_copy_path)
    (out_dir / "palette_spec.json").write_text(palette.model_dump_json(indent=2), encoding="utf-8")

    refs = ExtractedReferences(
        layout_pin_id=layout_pin.pin_id,
        palette_pin_id=palette_pin.pin_id,
        layout_ref_path=ref_path,
        layout_canny_path=canny_path,
        palette_ref_path=palette_copy_path,
        design_analysis=analysis,
        palette=palette,
    )
    (out_dir / "refs_manifest.json").write_text(refs.model_dump_json(indent=2), encoding="utf-8")
    return refs
