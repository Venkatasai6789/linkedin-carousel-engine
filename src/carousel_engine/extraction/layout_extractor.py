"""Single-slide isolation, Canny layout map generation, and visual UI analysis."""

import json
from pathlib import Path
import re
import shutil
from typing import Any, Protocol

from PIL import Image, ImageEnhance, ImageFilter, ImageOps, ImageStat
from pydantic import ValidationError

from carousel_engine.config import generate_with_model_fallback, validate_palette_accessibility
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

    def __init__(self, api_key: str, model: str = "gemini-4-hydrogen") -> None:
        from google import genai

        self._client = genai.Client(api_key=api_key)
        self._model = model

    def analyze_image(self, image_bytes: bytes, mime_type: str, prompt: str) -> str:
        from google.genai import types

        cfg = types.GenerateContentConfig(response_mime_type="application/json")
        response = generate_with_model_fallback(
            self._client,
            (self._model, "gemini-3.8-flash", "gemini-2.5-flash"),
            contents=[
                types.Part.from_bytes(data=image_bytes, mime_type=mime_type),
                prompt,
            ],
            config=cfg,
            error_cls=DesignExtractionError,
        )
        return response.text or ""


def analyze_pixels_structure(img: Image.Image) -> dict[str, Any]:
    """Perform pixel-by-pixel spatial, alignment, band activity, and bbox measurement."""
    rgb = img.convert("RGB")
    orig_w, orig_h = rgb.size
    sw, sh = 100, 125
    small = rgb.resize((sw, sh), Image.Resampling.BILINEAR)

    corners = [small.getpixel(pt) for pt in ((2, 2), (sw - 3, 2), (2, sh - 3), (sw - 3, sh - 3))]
    corner_rgb = [sorted(c[ch] for c in corners)[1] for ch in range(3)]
    corner_spread = sum(
        sum(abs(c[ch] - corner_rgb[ch]) for ch in range(3)) for c in corners
    ) / len(corners)

    fg_pts: list[tuple[int, int]] = []
    for y in range(sh):
        for x in range(sw):
            px = small.getpixel((x, y))
            if sum(abs(px[c] - corner_rgb[c]) for c in range(3)) > 32:
                fg_pts.append((x, y))

    if fg_pts:
        xs = [p[0] for p in fg_pts]
        ys = [p[1] for p in fg_pts]
        fg_bbox = {
            "x_min": round(max(0.0, min(xs) / sw), 2),
            "y_min": round(max(0.0, min(ys) / sh), 2),
            "x_max": round(min(1.0, (max(xs) + 1) / sw), 2),
            "y_max": round(min(1.0, (max(ys) + 1) / sh), 2),
        }
    else:
        fg_bbox = {"x_min": 0.04, "y_min": 0.04, "x_max": 0.96, "y_max": 0.96}

    bands = {
        "header": (0, int(sh * 0.16)),
        "headline": (int(sh * 0.16), int(sh * 0.60)),
        "visual_body": (int(sh * 0.58), int(sh * 0.88)),
        "footer": (int(sh * 0.88), sh),
    }
    band_activity: dict[str, float] = {}
    for name, (y0, y1) in bands.items():
        area = max(1, (y1 - y0) * sw)
        active = sum(1 for _, y in fg_pts if y0 <= y < y1)
        band_activity[name] = round(active / area, 3)

    hx0, hx1 = bands["headline"]
    h_left = sum(1 for x, y in fg_pts if hx0 <= y < hx1 and x < sw // 2)
    h_right = sum(1 for x, y in fg_pts if hx0 <= y < hx1 and x >= sw // 2)
    if h_left > max(8, int(h_right * 1.35)):
        alignment = "left-aligned"
    elif h_right > max(8, int(h_left * 1.35)):
        alignment = "right-aligned"
    else:
        alignment = "centered"

    vx0, vx1 = bands["visual_body"]
    v_left = sum(1 for x, y in fg_pts if vx0 <= y < vx1 and x < sw // 2)
    v_right = sum(1 for x, y in fg_pts if vx0 <= y < vx1 and x >= sw // 2)
    if v_right > max(8, int(v_left * 1.35)):
        visual_anchor = "lower-right anchored"
    elif v_left > max(8, int(v_right * 1.35)):
        visual_anchor = "lower-left anchored"
    else:
        visual_anchor = "centered lower-middle"

    stat = ImageStat.Stat(rgb)
    mean_lum = round(sum(stat.mean) / 3.0, 1)
    return {
        "image_size": [orig_w, orig_h],
        "aspect": round(orig_w / max(1, orig_h), 3),
        "corner_rgb": corner_rgb,
        "flat_canvas": corner_spread < 18.0,
        "mean_luminance": mean_lum,
        "foreground_bbox": fg_bbox,
        "band_activity": band_activity,
        "alignment": alignment,
        "visual_anchor": visual_anchor,
    }


class OfflineDesignAnalyzer:
    """Pixel-measurement analyzer for offline execution when GEMINI_API_KEY is absent."""

    def analyze_image(self, image_bytes: bytes, mime_type: str, prompt: str) -> str:
        import io

        with Image.open(io.BytesIO(image_bytes)) as raw:
            img = raw.convert("RGB")
            w, h = img.size
            metrics = analyze_pixels_structure(img)
            aspect = w / max(1, h)
            mean_lum = metrics["mean_luminance"]

        align = metrics["alignment"]
        anchor = metrics["visual_anchor"]
        bands = metrics["band_activity"]
        bbox = metrics["foreground_bbox"]
        surface_desc = (
            "clean flat matte single-tone canvas with generous negative space"
            if metrics["flat_canvas"]
            else "subtle tonal gradient background with soft ambient glow"
        )

        # Detect wide promo mockup banners vs editorial grid vs clean portrait single card
        if aspect > 1.35:
            is_collage = True
            box = {"x_min": 0.47, "y_min": 0.20, "x_max": 0.59, "y_max": 0.50}
            archetype = "soft_aura_minimal_card"
            typography = f"Bold condensed geometric sans-serif {align} title on clean frosted surface with tiny bottom handle"
            ui_elements = [
                "soft radial corner aura blur",
                f"{align} bold geometric headline",
                "minimalist brand footer mark",
                "circular next-slide arrow button bottom-right",
            ]
            texture = "smooth matte frost surface with soft atmospheric gradient glow"
            illustration = "clean minimalist abstract accent without clutter"
        elif 0.72 <= aspect <= 0.85 and mean_lum < 120 and bands["header"] > 0.20 and bands["footer"] > 0.20:
            is_collage = True
            box = {"x_min": 0.35, "y_min": 0.35, "x_max": 0.65, "y_max": 0.61}
            archetype = "obsidian_editorial_grid"
            typography = f"Oversized tight-tracked {align} condensed sans headline with small pill CTA"
            ui_elements = [
                "top-left brand wordmark",
                f"oversized stacked {align} headline",
                f"high-contrast 3D hero cutout {anchor}",
                "circular arrow badge bottom-right",
            ]
            texture = "deep matte obsidian background with sharp editorial typography contrast"
            illustration = "sleek studio-lit 3D isometric object cutout"
        elif aspect > 1.05:
            is_collage = True
            box = {"x_min": 0.10, "y_min": 0.24, "x_max": 0.43, "y_max": 0.86}
            archetype = "corporate_case_study_card"
            typography = f"Clean modern grotesque {align} headline inside crisp floating card with tag pill"
            ui_elements = [
                "uppercase category tag top-left",
                f"clean editorial {align} statement title",
                "rounded bottom visual strip inside card",
                "circular arrow action dot bottom-right",
            ]
            texture = "layered floating card over deep atmospheric gradient backdrop"
            illustration = "sleek cropped architectural 3D render strip"
        else:
            is_collage = False
            box = {"x_min": 0.0, "y_min": 0.0, "x_max": 1.0, "y_max": 1.0}
            archetype = "editorial_minimal_single_card" if metrics["flat_canvas"] else "modern_tech_editorial"
            typography = (
                f"progressive-weight {align} geometric sans-serif stacked display headline "
                "transitioning from light upper words to heavy bold lower emphasis with micro-header and footer handle"
            )
            ui_elements = [
                "top-left two-line brand wordmark lockup",
                f"{align} multi-line progressive-weight headline block",
                f"studio-lit 3D isometric tech cutout positioned {anchor}",
                "clean single-line bottom-left social handle",
            ]
            texture = surface_desc
            illustration = f"clean studio-lit 3D tech hardware cutout anchored {anchor}"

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
                "header": f"y=0.00-0.16 ({round(bands['header'] * 100, 1)}% foreground density), top-left header lockup",
                "headline": f"y=0.16-0.60 ({round(bands['headline'] * 100, 1)}% density), {align} bold display block inside x={bbox['x_min']}-{bbox['x_max']}",
                "visual_body": f"y=0.58-0.88 ({round(bands['visual_body'] * 100, 1)}% density), {anchor} studio 3D visual prop",
                "footer": f"y=0.88-1.00 ({round(bands['footer'] * 100, 1)}% density), left-aligned handle mark",
            },
            "background_notes": (
                f"Pixel-measured {w}x{h} single card | alignment={align} | anchor={anchor} | "
                f"corner_rgb={metrics['corner_rgb']} | fg_bbox={bbox}"
            ),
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


def _normalize_vision_payload(parsed: dict, img_w: int, img_h: int) -> dict:
    """Normalize Vision bounding boxes (0..1000 or pixel coords -> 0..1) and string zone values."""
    box = parsed.get("primary_card_box")
    if isinstance(box, dict):
        x0 = float(box.get("x_min", 0.0))
        y0 = float(box.get("y_min", 0.0))
        x1 = float(box.get("x_max", 1.0))
        y1 = float(box.get("y_max", 1.0))
        if max(x0, y0, x1, y1) > 1.0:
            if max(x0, x1) <= img_w and max(y0, y1) <= img_h:
                sx, sy = float(max(1, img_w)), float(max(1, img_h))
            else:
                sx = sy = 1000.0
            x0, y0, x1, y1 = x0 / sx, y0 / sy, x1 / sx, y1 / sy
        x0 = max(0.0, min(0.95, x0))
        y0 = max(0.0, min(0.95, y0))
        x1 = max(x0 + 0.04, min(1.0, x1))
        y1 = max(y0 + 0.04, min(1.0, y1))
        parsed["primary_card_box"] = {
            "x_min": round(x0, 4),
            "y_min": round(y0, 4),
            "x_max": round(x1, 4),
            "y_max": round(y1, 4),
        }

    zones = parsed.get("spatial_zones")
    if isinstance(zones, dict):
        parsed["spatial_zones"] = {
            str(k): (v if isinstance(v, str) else json.dumps(v))
            for k, v in zones.items()
        }
    return parsed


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

    with Image.open(pin.local_path) as dim_img:
        img_w, img_h = dim_img.size

    raw_output = backend.analyze_image(raw_bytes, mime, _build_design_analysis_prompt(pin.pin_id))
    cleaned = _strip_code_fences(raw_output)
    try:
        parsed = json.loads(cleaned)
        if not isinstance(parsed, dict):
            raise DesignExtractionError("Vision layout analysis JSON must be an object")
        parsed["source_pin_id"] = pin.pin_id
        parsed = _normalize_vision_payload(parsed, img_w=img_w, img_h=img_h)
        analysis = VisualDesignAnalysis.model_validate(parsed)
    except (json.JSONDecodeError, ValidationError, TypeError, ValueError) as exc:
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
    target_size: tuple[int, int] = (896, 1120),
) -> ExtractedReferences:
    """Extract single-slide Layout Ref (Image 1) and pixel-grounded Palette Ref (Image 2)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    ref_path, canny_path, analysis = isolate_and_analyze_layout(
        layout_pin,
        out_dir,
        backend=backend,
        target_size=target_size,
    )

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
