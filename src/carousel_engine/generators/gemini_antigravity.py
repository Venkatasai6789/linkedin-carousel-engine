"""Gemini Multimodal Image & Antigravity CLI Automation Runner (3-input conditioning + skills)."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from typing import Any, Protocol

import httpx
from PIL import Image

from carousel_engine.config import generate_with_model_fallback
from carousel_engine.models import FluxCarouselJob, FluxSlidePrompt

DEFAULT_GEMINI_IMAGE_MODEL = "gemini-nano-banana-2.1"
DEFAULT_IMAGE_SKILLS_DIR = Path(".agents/skills")
LINKEDIN_SLIDE_SIZE = (1080, 1350)


class GeminiImageError(RuntimeError):
    """Raised when Gemini image generation fails or returns no image bytes."""


class AntigravityAutomationError(RuntimeError):
    """Raised when Antigravity ConversationService or `agy` CLI automation is unavailable."""


class GeminiImageBackend(Protocol):
    def generate_slide_image(self, prompt: str, layout_bytes: bytes, palette_bytes: bytes) -> bytes: ...


class GoogleGenAIImageBackend:
    """Calls current Gemini image models (`gemini-nano-banana-2.1`, `gemini-3-pro-image`) with 3 inputs."""

    def __init__(self, api_key: str, model: str = DEFAULT_GEMINI_IMAGE_MODEL) -> None:
        from google import genai

        self._client = genai.Client(api_key=api_key)
        self._model = model

    def generate_slide_image(self, prompt: str, layout_bytes: bytes, palette_bytes: bytes) -> bytes:
        from google.genai import types

        cfg = types.GenerateContentConfig(response_modalities=["IMAGE"])
        resp = generate_with_model_fallback(
            self._client,
            (self._model, "gemini-3-pro-image", "gemini-3.1-flash-image"),
            contents=[
                types.Part.from_bytes(data=layout_bytes, mime_type="image/png"),
                types.Part.from_bytes(data=palette_bytes, mime_type="image/jpeg"),
                prompt,
            ],
            config=cfg,
            error_cls=GeminiImageError,
        )
        candidates = getattr(resp, "candidates", None) or []
        for cand in candidates:
            content = getattr(cand, "content", None)
            for part in getattr(content, "parts", None) or []:
                inline = getattr(part, "inline_data", None)
                if inline and getattr(inline, "data", None):
                    return bytes(inline.data)
        raise GeminiImageError(f"Gemini model {self._model} returned no inline image bytes.")


class GeminiApiCliImageBackend:
    """Invokes the Gemini API plugin's `gemini-api image` CLI with two -i reference images."""

    def __init__(
        self,
        layout_ref_path: Path,
        palette_ref_path: Path,
        model: str = DEFAULT_GEMINI_IMAGE_MODEL,
        aspect_ratio: str = "4:5",
        cli_bin: str | None = None,
        runner=subprocess.run,
    ) -> None:
        self.layout_ref_path = layout_ref_path
        self.palette_ref_path = palette_ref_path
        self.model = model
        self.aspect_ratio = aspect_ratio
        self.cli_bin = cli_bin or shutil.which("gemini-api")
        self.runner = runner

    def generate_slide_image(self, prompt: str, layout_bytes: bytes, palette_bytes: bytes) -> bytes:
        if not self.cli_bin:
            raise GeminiImageError("`gemini-api` CLI is not installed on PATH.")
        with tempfile.TemporaryDirectory() as tmp_dir:
            out_path = Path(tmp_dir) / "slide.png"
            cmd = [
                self.cli_bin,
                "image",
                prompt,
                "-m",
                self.model,
                "-i",
                str(self.layout_ref_path.resolve()),
                "-i",
                str(self.palette_ref_path.resolve()),
                "--aspect-ratio",
                self.aspect_ratio,
                "--out",
                str(out_path),
            ]
            proc = self.runner(cmd, capture_output=True, text=True, check=False)
            if proc.returncode != 0:
                detail = (proc.stderr or proc.stdout or "").strip()
                raise GeminiImageError(f"`gemini-api image` failed: {detail}")
            if out_path.exists():
                return out_path.read_bytes()
            reported = Path((proc.stdout or "").strip().splitlines()[-1]) if (proc.stdout or "").strip() else None
            if reported and reported.exists():
                return reported.read_bytes()
            raise GeminiImageError("`gemini-api image` completed without writing an output image.")


IMAGE_SKILL_PRIORITY = (
    "skill-linkedin-carousel-automation",
    "ai-image-generation",
    "carousel-layout-library",
    "carousel-color-design-system",
    "gemini-antigravity-carousel",
    "flux-carousel-prompt-engineer",
    "carousel-writer",
    "linkedin-autopost-pipeline",
    "linkedin-humanized-minimal",
    "pinterest-inspiration-research",
    "flux-kaggle-carousel-pipeline",
)


def _strip_frontmatter(raw: str) -> str:
    text = raw.strip()
    if text.startswith("---"):
        parts = text.split("---", 2)
        if len(parts) == 3:
            return parts[2].strip()
    return text


def load_image_generation_skills(skills_root: Path, skill_char_limit: int = 380) -> str:
    """Load every workspace image/carousel generation skill concisely so no priority skill gets truncated away."""
    if not skills_root.exists():
        return ""
    sections: list[str] = []
    seen_files: set[Path] = set()

    for name in IMAGE_SKILL_PRIORITY:
        skill_dir = skills_root / name
        if not skill_dir.exists():
            continue
        skill_md = skill_dir / "SKILL.md"
        if skill_md.exists():
            seen_files.add(skill_md.resolve())
            body = _strip_frontmatter(skill_md.read_text(encoding="utf-8"))[:skill_char_limit]
            sections.append(f"### Skill: {name}/SKILL.md\n{body}")
        ref_loaded = 0
        for md in sorted(skill_dir.rglob("*.md")):
            resolved = md.resolve()
            if resolved in seen_files:
                continue
            seen_files.add(resolved)
            if ref_loaded >= 1:
                continue
            body = _strip_frontmatter(md.read_text(encoding="utf-8"))[:220]
            sections.append(f"### Skill: {name}/{md.name}\n{body}")
            ref_loaded += 1

    for md in sorted(skills_root.rglob("SKILL.md")):
        resolved = md.resolve()
        if resolved not in seen_files:
            seen_files.add(resolved)
            body = _strip_frontmatter(md.read_text(encoding="utf-8"))[:300]
            sections.append(f"### Skill: {md.parent.name}\n{body}")

    return "\n\n".join(sections)


def _json_safe(value: Any) -> Any:
    """Recursively convert Pydantic models and Paths into JSON-serializable primitives."""
    if hasattr(value, "model_dump"):
        return _json_safe(value.model_dump())
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    if isinstance(value, Path):
        return str(value)
    return value


def build_gemini_3input_prompt(
    slide: FluxSlidePrompt,
    job: FluxCarouselJob,
    skills_context: str = "",
    layout_ref_override: Path | None = None,
) -> str:
    """Build a studio-clone prompt binding Layout Ref, Pixel-by-Pixel Zone Image, Palette Ref + Styling JSON & skills."""
    da = job.design_analysis
    pal = job.palette
    skill_block = f"\nLOADED IMAGE SKILLS:\n{skills_context[:14000]}\n" if skills_context else ""

    work_dir = job.layout_ref_path.parent
    pixel_zones_img = work_dir / "layout_pixel_zones.png"
    swatches_img = work_dir / "palette_swatches.png"
    palette_styling_path = work_dir / "palette_styling.json"
    layout_telemetry_path = work_dir / "layout_telemetry.json"
    active_layout_ref = layout_ref_override if (layout_ref_override and layout_ref_override.exists()) else job.layout_ref_path

    palette_styling_json: dict[str, Any] = {
        "style_id": pal.mood_keywords[0] if pal.mood_keywords else pal.polarity.value,
        "polarity": pal.polarity.value,
        "tokens": {
            "bg_canvas": pal.bg_canvas,
            "bg_surface": pal.bg_surface,
            "bg_card": pal.bg_card,
            "text_primary": pal.text_primary,
            "text_secondary": pal.text_secondary,
            "accent": pal.accent,
            "border_subtle": pal.border_subtle,
            "extracted_swatches": pal.extracted_swatches,
        },
    }
    if palette_styling_path.exists():
        try:
            loaded_ps = json.loads(palette_styling_path.read_text(encoding="utf-8"))
            palette_styling_json["styling_principles"] = loaded_ps.get("styling_principles", [])
            palette_styling_json["display_name"] = loaded_ps.get("display_name", "")
        except Exception:
            pass

    pixel_layout_json: dict[str, Any] = _json_safe({
        "design_archetype": da.design_archetype,
        "typography_style": da.typography_style,
        "primary_card_box": da.primary_card_box,
        "spatial_zones": da.spatial_zones,
        "surface_texture": da.surface_texture,
        "ui_elements": da.ui_elements,
    })
    if layout_telemetry_path.exists():
        try:
            loaded_lt = json.loads(layout_telemetry_path.read_text(encoding="utf-8"))
            pixel_layout_json["telemetry"] = _json_safe(loaded_lt)
        except Exception:
            pass

    slide_tools = slide.tool_mentions or (job.tool_mentions[:2] if slide.index == 1 else [])
    tool_lines = ""
    if slide_tools:
        rendered_badges = [
            f"- Brand/Tool Badge: '{tm.name}' | logo mark: {tm.logo_cue or f'crisp minimalist vector badge for {tm.name}'}"
            + (f" | label: {tm.domain}" if tm.domain else "")
            for tm in slide_tools[:3]
        ]
        tool_lines = (
            "\nTOOL LOGOS & NAMES (render ultra-clean minimalist vector icon marks with exact spelled names, no clutter):\n"
            + "\n".join(rendered_badges)
            + "\n"
        )
    ref_list_lines = [
        f"- INPUT 1 (Layout Reference Image): {active_layout_ref} — REPLICATE this exact typography weight, card borders, background texture, shadows, and spatial rhythm 1:1.",
        f"- INPUT 2 (Pixel-by-Pixel Zone & Edge Reference): {pixel_zones_img if pixel_zones_img.exists() else job.layout_canny_path} — Obey the exact safe margins & structural zones.",
        f"- INPUT 3 (Color Palette Reference Image): {job.palette_ref_path}"
        + (f" + Swatch Print Strip: {swatches_img}" if swatches_img.exists() else "")
        + " — Match polarity, luminance contrast, and accent restraint.",
        "- INPUT 4: THIS STRUCTURED PROMPT + DESIGN-SYSTEM JSON + LOADED SKILLS.",
    ]
    return (
        "Follow the loaded visual design skills and generate ONE non-AI-looking studio LinkedIn carousel slide.\n"
        "YOU RECEIVE EXPLICIT VISUAL & JSON REFERENCES:\n"
        + "\n".join(ref_list_lines)
        + "\n\n"
        "STUDIO 1:1 REPLICATION LOCK (ANTI-GENERIC-AI DIRECTIVE):\n"
        "- DO NOT invent extra boxes, neon glows, or generic cards. Keep Image 1's EXACT layout grid, font hierarchy, "
        "surface texture, lighting finish, borders, and footer geometry IDENTICAL.\n"
        "- Change ONLY (1) wording inside existing text slots for today's topic, (2) swap the 3D visual prop/diagram "
        "in the illustration zone to fit today's concept in matching studio realism, and (3) apply the Color Palette Styling JSON.\n\n"
        f"TOPIC: {job.topic} (Pillar: {job.pillar.value}) | SLIDE {slide.index}/{len(job.slides)} ({slide.kind.value})\n"
        f"IMAGE 1 PIXEL LAYOUT JSON:\n{json.dumps(pixel_layout_json, indent=2)}\n\n"
        f"IMAGE 3 COLOR PALETTE & STYLING JSON (for visual color fidelity ONLY — DO NOT print raw hex codes on the slide):\n"
        f"{json.dumps(palette_styling_json, indent=2)}\n\n"
        f"IMAGE 2 PIXEL-EXTRACTED COLOR PALETTE:\n"
        f"- Polarity: {pal.polarity.value}\n"
        f"- Canvas: {pal.bg_canvas} | Surface: {pal.bg_surface} | Card: {pal.bg_card}\n"
        f"- Accent Glow: {pal.accent} | Primary Text: {pal.text_primary} | Secondary Text: {pal.text_secondary}\n\n"
        f"EXACT SLIDE CONTENT (100% legible, zero spelling errors):\n"
        f'- Primary Headline: "{slide.quoted_headline}"\n'
        f'- Supporting Copy: "{slide.quoted_body}"\n'
        f"- Swap Focal 3D Visual Prop To: {slide.tech_visual_prop}\n"
        f"{tool_lines}"
        "- Rules: Preserve Image 1 exact margins and typography hierarchy, invert/transfer colors strictly to Image 2/3's palette, "
        "no watermarks, no collages, no source logos, no literal hex text printed on the image.\n"
        f"{skill_block}"
    ).strip()


def _export_pdf(slide_paths: list[Path], pdf_path: Path) -> None:
    imgs = [Image.open(p).convert("RGB") for p in slide_paths]
    if not imgs:
        return
    imgs[0].save(pdf_path, save_all=True, append_images=imgs[1:], resolution=100.0)


def export_gemini_antigravity_manifest(
    job: FluxCarouselJob,
    out_dir: Path,
    model: str = DEFAULT_GEMINI_IMAGE_MODEL,
    skills_dir: Path | None = None,
    max_slides: int | None = None,
) -> Path:
    """Export multi-reference Gemini / Antigravity slide generation briefs, pixel maps, swatches, and styling JSON."""
    out_dir.mkdir(parents=True, exist_ok=True)
    resolved_skills = skills_dir if (skills_dir and skills_dir.exists()) else (
        DEFAULT_IMAGE_SKILLS_DIR if DEFAULT_IMAGE_SKILLS_DIR.exists() else None
    )
    skills_text = load_image_generation_skills(resolved_skills) if resolved_skills else ""
    selected_slides = job.slides[:max_slides] if max_slides is not None else job.slides

    work_dir = job.layout_ref_path.parent
    pixel_zones_img = work_dir / "layout_pixel_zones.png"
    swatches_img = work_dir / "palette_swatches.png"
    role_slide_dir = work_dir / "curated_refs"

    slides_data: list[dict[str, Any]] = []
    for slide in selected_slides:
        role_key = "cover" if slide.index == 1 else ("cta" if slide.index == len(selected_slides) else "body")
        role_layout = role_slide_dir / f"layout_slide_{role_key}.png"
        effective_layout_ref = role_layout if role_layout.exists() else job.layout_ref_path
        prompt = build_gemini_3input_prompt(
            slide,
            job=job,
            skills_context=skills_text,
            layout_ref_override=effective_layout_ref,
        )
        images_list = [
            str(effective_layout_ref.resolve()),
            str((pixel_zones_img if pixel_zones_img.exists() else job.layout_canny_path).resolve()),
            str(job.palette_ref_path.resolve()),
        ]
        if swatches_img.exists():
            images_list.append(str(swatches_img.resolve()))
        slides_data.append(
            {
                "index": slide.index,
                "kind": slide.kind.value,
                "model": model,
                "images": images_list,
                "prompt": prompt,
            }
        )
    manifest = {
        "engine": "gemini-antigravity",
        "model": model,
        "topic": job.topic,
        "pillar": job.pillar.value,
        "layout_ref_path": str(job.layout_ref_path.resolve()),
        "pixel_zones_path": str(pixel_zones_img.resolve()) if pixel_zones_img.exists() else str(job.layout_canny_path.resolve()),
        "palette_ref_path": str(job.palette_ref_path.resolve()),
        "palette_swatches_path": str(swatches_img.resolve()) if swatches_img.exists() else "",
        "slides": slides_data,
    }
    manifest_path = out_dir / "gemini_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest_path


def _parse_prompt_hex(prompt: str, label: str) -> tuple[int, int, int] | None:
    import re
    from carousel_engine.config import hex_to_rgb

    m = re.search(rf"{re.escape(label)}:\s*(#[0-9A-Fa-f]{{6}})", prompt)
    if not m:
        return None
    try:
        return hex_to_rgb(m.group(1))
    except ValueError:
        return None


class OfflineGeminiSpecimenBackend:
    """Deterministic 1080x1350 preview backend strictly driven by each day's extracted PaletteSpec."""

    def __init__(
        self,
        palette_bg: tuple[int, int, int] | None = None,
        accent: tuple[int, int, int] | None = None,
        author_name: str = "P Venkata Sai",
    ) -> None:
        self.palette_bg = palette_bg
        self.accent = accent
        self.author_name = author_name

    def generate_slide_image(self, prompt: str, layout_bytes: bytes, palette_bytes: bytes) -> bytes:
        import io
        from PIL import ImageDraw

        bg = self.palette_bg or _parse_prompt_hex(prompt, "Canvas") or (24, 24, 27)
        acc = self.accent or _parse_prompt_hex(prompt, "Accent Glow") or (100, 149, 237)
        fg = _parse_prompt_hex(prompt, "Primary Text") or (248, 250, 252)
        muted = _parse_prompt_hex(prompt, "Secondary Text") or (160, 168, 176)

        canvas = Image.new("RGB", LINKEDIN_SLIDE_SIZE, bg)
        draw = ImageDraw.Draw(canvas)
        draw.rectangle([72, 90, 260, 102], fill=acc)
        draw.rounded_rectangle([72, 760, 1008, 1180], radius=24, outline=acc, width=3)
        headline_match = [ln for ln in prompt.splitlines() if "Primary Headline:" in ln]
        label = headline_match[0].split("Primary Headline:", 1)[1].strip(' "') if headline_match else "LinkedIn Visual"
        draw.text((72, 240), label[:64], fill=fg)
        draw.text((72, 1240), f"{self.author_name} | 3-Input Dynamic Specimen", fill=muted)
        buf = io.BytesIO()
        canvas.save(buf, format="PNG")
        return buf.getvalue()


def _load_dynamic_font(size: int, bold: bool = False):
    """Load a crisp TrueType sans-serif font across Windows and Linux runners."""
    from PIL import ImageFont

    candidates = (
        [
            "segoeuib.ttf",
            "arialbd.ttf",
            "DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        ]
        if bold
        else [
            "segoeui.ttf",
            "arial.ttf",
            "DejaVuSans.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        ]
    )
    for name in candidates:
        try:
            return ImageFont.truetype(name, size=size)
        except OSError:
            continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _wrap_text_to_width(draw, text: str, font, max_width: int) -> list[str]:
    """Word-wrap text strictly to pixel width."""
    words = text.split()
    if not words:
        return []
    lines: list[str] = []
    current = words[0]
    for word in words[1:]:
        candidate = f"{current} {word}"
        bbox = draw.textbbox((0, 0), candidate, font=font)
        if bbox[2] - bbox[0] <= max_width:
            current = candidate
        else:
            lines.append(current)
            current = word
    lines.append(current)
    return lines


class PillowDynamicCarouselBackend:
    """$0 free-tier pure-Pillow renderer dynamically styled strictly from Pinterest layout_spec & palette_spec."""

    def __init__(
        self,
        job: FluxCarouselJob,
        author_name: str = "P Venkata Sai",
        author_title: str = "Full-Stack Engineering Systems",
    ) -> None:
        self.job = job
        self.author_name = author_name
        self.author_title = author_title

    def _resolve_slide_index(self, prompt: str) -> int:
        import re

        m = re.search(r"\bSLIDE\s+(\d+)/\d+\b", prompt)
        if m:
            idx = int(m.group(1))
            if 1 <= idx <= len(self.job.slides):
                return idx
        return 1

    def generate_slide_image(self, prompt: str, layout_bytes: bytes, palette_bytes: bytes) -> bytes:
        import io
        from PIL import ImageDraw, ImageFilter
        from carousel_engine.config import hex_to_rgb

        idx = self._resolve_slide_index(prompt)
        slide = self.job.slides[idx - 1]
        pal = self.job.palette
        da = self.job.design_analysis
        total = len(self.job.slides)

        bg_canvas = hex_to_rgb(pal.bg_canvas)
        bg_surface = hex_to_rgb(pal.bg_surface)
        bg_card = hex_to_rgb(pal.bg_card)
        text_primary = hex_to_rgb(pal.text_primary)
        text_secondary = hex_to_rgb(pal.text_secondary)
        accent = hex_to_rgb(pal.accent)
        border_subtle = hex_to_rgb(pal.border_subtle)

        canvas = Image.new("RGBA", LINKEDIN_SLIDE_SIZE, (*bg_canvas, 255))
        glow_layer = Image.new("RGBA", LINKEDIN_SLIDE_SIZE, (0, 0, 0, 0))
        glow_draw = ImageDraw.Draw(glow_layer)
        glow_draw.ellipse([540, 380, 1220, 1080], fill=(*accent, 34))
        glow_draw.ellipse([-180, 320, 480, 960], fill=(*accent, 24))
        glow_layer = glow_layer.filter(ImageFilter.GaussianBlur(radius=95))
        canvas = Image.alpha_composite(canvas, glow_layer).convert("RGB")
        draw = ImageDraw.Draw(canvas)

        pad_x = 84
        pad_top = 76
        content_w = LINKEDIN_SLIDE_SIZE[0] - 2 * pad_x

        brand_bold_font = _load_dynamic_font(26, bold=True)
        brand_light_font = _load_dynamic_font(26, bold=False)
        counter_font = _load_dynamic_font(20, bold=True)
        headline_font = _load_dynamic_font(72, bold=True)
        body_font = _load_dynamic_font(31, bold=False)
        badge_font = _load_dynamic_font(21, bold=True)
        footer_font = _load_dynamic_font(28, bold=True)

        # Top row: Brand title + slide counter pill
        title_parts = self.author_title.split(" ", 1)
        draw.text((pad_x, pad_top), title_parts[0], fill=text_primary, font=brand_bold_font)
        if len(title_parts) == 2:
            draw.text((pad_x, pad_top + 32), title_parts[1], fill=text_secondary, font=brand_light_font)

        if total > 1:
            counter_text = f"{idx:02d} / {total:02d}"
            c_bbox = draw.textbbox((0, 0), counter_text, font=counter_font)
            pill_w = (c_bbox[2] - c_bbox[0]) + 36
            pill_h = 42
            pill_x0 = LINKEDIN_SLIDE_SIZE[0] - pad_x - pill_w
            draw.rounded_rectangle(
                [pill_x0, pad_top, pill_x0 + pill_w, pad_top + pill_h],
                radius=21,
                fill=bg_card,
                outline=border_subtle,
                width=2,
            )
            draw.text((pill_x0 + 18, pad_top + 9), counter_text, fill=text_primary, font=counter_font)

        is_centered = "center" in (da.typography_style + " " + json.dumps(da.spatial_zones)).lower()
        headline_lines = _wrap_text_to_width(draw, slide.quoted_headline.strip(), headline_font, min(820, content_w))
        y = 260
        last_line_idx = len(headline_lines) - 1
        for line_i, line in enumerate(headline_lines[:4]):
            l_bbox = draw.textbbox((0, 0), line, font=headline_font)
            line_w = l_bbox[2] - l_bbox[0]
            x = (LINKEDIN_SLIDE_SIZE[0] - line_w) // 2 if is_centered else pad_x
            if line_i == last_line_idx and " " in line:
                prefix, last_word = line.rsplit(" ", 1)
                prefix_with_space = f"{prefix} "
                p_bbox = draw.textbbox((0, 0), prefix_with_space, font=headline_font)
                draw.text((x, y), prefix_with_space, fill=text_primary, font=headline_font)
                draw.text((x + (p_bbox[2] - p_bbox[0]), y), last_word, fill=accent, font=headline_font)
            elif line_i == last_line_idx:
                draw.text((x, y), line, fill=accent, font=headline_font)
            else:
                draw.text((x, y), line, fill=text_primary, font=headline_font)
            y += 82

        # Body card dynamically styled from extracted palette + design analysis
        y += 28
        card_max_w = min(760, content_w)
        body_lines = _wrap_text_to_width(draw, slide.quoted_body.strip(), body_font, card_max_w - 64)[:5]
        body_line_h = 44
        card_h = max(92, len(body_lines) * body_line_h + 44)
        card_x0 = (LINKEDIN_SLIDE_SIZE[0] - card_max_w) // 2 if is_centered else pad_x
        draw.rounded_rectangle(
            [card_x0, y, card_x0 + card_max_w, y + card_h],
            radius=20,
            fill=bg_card,
            outline=border_subtle,
            width=2,
        )
        ty = y + 22
        for bline in body_lines:
            if is_centered:
                bb = draw.textbbox((0, 0), bline, font=body_font)
                bx = card_x0 + (card_max_w - (bb[2] - bb[0])) // 2
            else:
                bx = card_x0 + 32
            draw.text((bx, ty), bline, fill=text_secondary, font=body_font)
            ty += body_line_h
        y += card_h + 26

        # Tool mention badges
        tools = slide.tool_mentions or (self.job.tool_mentions[:2] if idx == 1 else [])
        badge_items = [
            f"{tm.name} · {tm.domain}" if tm.domain else tm.name
            for tm in tools[:3]
        ]
        bx = (LINKEDIN_SLIDE_SIZE[0] - card_max_w) // 2 if is_centered else pad_x
        by = y
        for btext in badge_items:
            tb = draw.textbbox((0, 0), btext, font=badge_font)
            bw = (tb[2] - tb[0]) + 56
            bh = 44
            if bx + bw > LINKEDIN_SLIDE_SIZE[0] - pad_x:
                bx = (LINKEDIN_SLIDE_SIZE[0] - card_max_w) // 2 if is_centered else pad_x
                by += bh + 12
            draw.rounded_rectangle([bx, by, bx + bw, by + bh], radius=22, fill=bg_card, outline=accent, width=2)
            draw.ellipse([bx + 16, by + 16, bx + 28, by + 28], fill=accent)
            draw.text((bx + 36, by + 10), btext, fill=text_primary, font=badge_font)
            bx += bw + 14

        # Bottom row: author footer + geometric vector motif
        draw.text((pad_x, LINKEDIN_SLIDE_SIZE[1] - 104), self.author_name, fill=text_primary, font=footer_font)
        mx, my = LINKEDIN_SLIDE_SIZE[0] - pad_x - 210, LINKEDIN_SLIDE_SIZE[1] - 246
        draw.rounded_rectangle([mx + 28, my + 24, mx + 178, my + 154], radius=20, fill=bg_surface, outline=border_subtle, width=2)
        draw.rounded_rectangle([mx + 10, my + 10, mx + 160, my + 140], radius=20, fill=bg_card, outline=accent, width=2)
        draw.ellipse([mx + 40, my + 38, mx + 76, my + 74], outline=accent, width=3)
        draw.rounded_rectangle([mx + 34, my + 92, mx + 130, my + 102], radius=5, fill=accent)
        draw.rounded_rectangle([mx + 34, my + 112, mx + 98, my + 120], radius=4, fill=text_secondary)

        buf = io.BytesIO()
        canvas.save(buf, format="PNG")
        return buf.getvalue()


def generate_gemini_carousel(
    job: FluxCarouselJob,
    out_dir: Path,
    backend: GeminiImageBackend,
    model: str = DEFAULT_GEMINI_IMAGE_MODEL,
    skills_dir: Path | None = None,
    max_slides: int | None = None,
    skip_existing: bool = False,
) -> tuple[list[Path], Path]:
    """Generate 1080x1350 carousel slides + PDF using a Gemini multimodal 3-input image backend."""
    import io

    export_gemini_antigravity_manifest(
        job,
        out_dir=out_dir,
        model=model,
        skills_dir=skills_dir,
        max_slides=max_slides,
    )
    layout_bytes = job.layout_ref_path.read_bytes()
    palette_bytes = job.palette_ref_path.read_bytes()
    resolved_skills = skills_dir if (skills_dir and skills_dir.exists()) else (
        DEFAULT_IMAGE_SKILLS_DIR if DEFAULT_IMAGE_SKILLS_DIR.exists() else None
    )
    skills_text = load_image_generation_skills(resolved_skills) if resolved_skills else ""
    selected_slides = job.slides[:max_slides] if max_slides is not None else job.slides

    slide_paths: list[Path] = []
    for slide in selected_slides:
        out_path = out_dir / f"slide_{slide.index:02d}.png"
        if skip_existing and out_path.exists() and out_path.stat().st_size > 1024:
            slide_paths.append(out_path)
            continue
        prompt = build_gemini_3input_prompt(slide, job=job, skills_context=skills_text)
        raw = backend.generate_slide_image(prompt=prompt, layout_bytes=layout_bytes, palette_bytes=palette_bytes)
        with Image.open(io.BytesIO(raw)) as im:
            rgb = im.convert("RGB")
            if rgb.size != LINKEDIN_SLIDE_SIZE:
                rgb = rgb.resize(LINKEDIN_SLIDE_SIZE, Image.Resampling.LANCZOS)
            rgb.save(out_path)
            slide_paths.append(out_path)

    pdf_path = out_dir / "carousel.pdf"
    if len(slide_paths) > 1:
        _export_pdf(slide_paths, pdf_path)
    return slide_paths, pdf_path


class AntigravityConversationClient:
    """Automates Antigravity workflows via Connect HTTP ConversationService or `agy` CLI."""

    def __init__(
        self,
        ls_address: str,
        csrf_token: str,
        project_id: str | None = None,
        http_client: httpx.Client | None = None,
    ) -> None:
        self.ls_address = ls_address.strip()
        self.csrf_token = csrf_token.strip()
        self.project_id = project_id
        self._external_client = http_client

    @classmethod
    def from_env(cls, http_client: httpx.Client | None = None) -> "AntigravityConversationClient":
        ls_addr = os.environ.get("ANTIGRAVITY_LS_ADDRESS", "").strip()
        csrf = os.environ.get("ANTIGRAVITY_CSRF_TOKEN", "").strip()
        if not ls_addr or not csrf:
            raise AntigravityAutomationError(
                "ANTIGRAVITY_LS_ADDRESS and ANTIGRAVITY_CSRF_TOKEN are not set in this shell. "
                "Run inside an active Antigravity IDE/CLI session, install `agy`, or set GEMINI_API_KEY for `generate-gemini`."
            )
        return cls(
            ls_address=ls_addr,
            csrf_token=csrf,
            project_id=os.environ.get("ANTIGRAVITY_PROJECT_ID"),
            http_client=http_client,
        )

    def create_carousel_task(
        self,
        job: FluxCarouselJob,
        manifest_path: Path,
        model: str = "pro",
    ) -> dict[str, Any]:
        """Submit an automated Antigravity conversation task referencing the 3-input manifest."""
        prompt_text = (
            f"Generate {len(job.slides)} vertical 4:5 carousel slides for topic '{job.topic}' using image-generator "
            f"with layout_ref={job.layout_ref_path} and palette_ref={job.palette_ref_path}. "
            f"Read exact per-slide 3-input briefs from {manifest_path} and save slides next to the manifest."
        )
        payload: dict[str, Any] = {
            "title": f"Carousel: {job.topic}",
            "model": model,
            "tags": ["carousel-engine", "gemini-image", job.pillar.value],
            "prompt": [{"text": prompt_text}],
        }
        if self.project_id:
            payload["projectId"] = self.project_id

        headers = {
            "Content-Type": "application/json",
            "Connect-Protocol-Version": "1",
            "x-antigravity-csrf-token": self.csrf_token,
        }
        client = self._external_client or httpx.Client(timeout=30.0)
        close_after = self._external_client is None
        try:
            resp = client.post(
                f"http://{self.ls_address}/product.v1.ConversationService/CreateConversation",
                headers=headers,
                json=payload,
            )
        finally:
            if close_after:
                client.close()

        if resp.status_code >= 400:
            raise AntigravityAutomationError(
                f"Antigravity ConversationService failed ({resp.status_code}): {resp.text}"
            )
        return resp.json()

    def get_conversation(self, conversation_id: str) -> dict[str, Any]:
        """Fetch conversation state via `ConversationService/GetConversation`."""
        headers = {
            "Content-Type": "application/json",
            "Connect-Protocol-Version": "1",
            "x-antigravity-csrf-token": self.csrf_token,
        }
        client = self._external_client or httpx.Client(timeout=30.0)
        close_after = self._external_client is None
        try:
            resp = client.post(
                f"http://{self.ls_address}/product.v1.ConversationService/GetConversation",
                headers=headers,
                json={"conversationId": conversation_id},
            )
        finally:
            if close_after:
                client.close()
        if resp.status_code >= 400:
            raise AntigravityAutomationError(
                f"Antigravity GetConversation failed ({resp.status_code}): {resp.text}"
            )
        return resp.json()

    def create_slide_image_task(
        self,
        prompt_text: str,
        layout_ref_path: Path,
        palette_ref_path: Path,
        target_out_path: Path,
        model: str = "pro",
    ) -> dict[str, Any]:
        """Submit a single-slide image generation conversation to Antigravity IDE using its top Pro tier."""
        instruction = (
            "Generate ONE studio-grade LinkedIn slide image using the `image-generator` tool/subagent "
            "(with Model=\"inherit\" / top Pro quality tier).\n"
            f"- Image 1 (Layout Reference): {layout_ref_path.resolve()}\n"
            f"- Image 2 (Color Palette Reference): {palette_ref_path.resolve()}\n"
            f"- Required Output File Path (save/copy final image here): {target_out_path.resolve()}\n"
            "IMPORTANT: When `image-generator` finishes and replies with an artifact file path (`.jpg` or `.png`), "
            "copy that exact file directly to the Required Output File Path above (no PIL resize needed; caller handles sizing).\n\n"
            f"{prompt_text}"
        )
        payload: dict[str, Any] = {
            "title": f"Slide Render: {target_out_path.name}",
            "model": model,
            "tags": ["carousel-engine", "image-generator", "auto"],
            "prompt": [{"text": instruction}],
        }
        if self.project_id:
            payload["projectId"] = self.project_id
        headers = {
            "Content-Type": "application/json",
            "Connect-Protocol-Version": "1",
            "x-antigravity-csrf-token": self.csrf_token,
        }
        client = self._external_client or httpx.Client(timeout=30.0)
        close_after = self._external_client is None
        try:
            resp = client.post(
                f"http://{self.ls_address}/product.v1.ConversationService/CreateConversation",
                headers=headers,
                json=payload,
            )
        finally:
            if close_after:
                client.close()
        if resp.status_code >= 400:
            raise AntigravityAutomationError(
                f"Antigravity CreateConversation failed ({resp.status_code}): {resp.text}"
            )
        return resp.json()


class AntigravityIdeImageBackend:
    """Generates slides hands-free via running Antigravity IDE ConversationService quota."""

    def __init__(
        self,
        layout_ref_path: Path,
        palette_ref_path: Path,
        model: str = "pro",
        timeout_seconds: int = 300,
        poll_interval: float = 3.0,
        idle_grace_seconds: int = 150,
        client: AntigravityConversationClient | None = None,
    ) -> None:
        self.layout_ref_path = layout_ref_path
        self.palette_ref_path = palette_ref_path
        self.model = model
        self.timeout_seconds = timeout_seconds
        self.poll_interval = poll_interval
        self.idle_grace_seconds = idle_grace_seconds
        self.client = client or AntigravityConversationClient.from_env()

    @staticmethod
    def _find_brain_generated_image(conv_id: str, since_wall_ts: float = 0.0) -> bytes | None:
        if not conv_id:
            return None
        app_dir = os.environ.get("ANTIGRAVITY_APP_DATA_DIR", "").strip()
        base = Path(app_dir) if app_dir else (Path.home() / ".gemini" / "antigravity")
        brain_root = base / "brain"
        conv_brain = brain_root / conv_id
        candidates: list[Path] = []
        if conv_brain.exists():
            candidates.extend(conv_brain.iterdir())
        if brain_root.exists() and since_wall_ts > 0:
            for sub in brain_root.iterdir():
                if sub.is_dir() and sub.name != conv_id and sub.stat().st_mtime >= since_wall_ts - 1.0:
                    candidates.extend(sub.iterdir())
        imgs = [
            p
            for p in sorted(candidates, key=lambda item: item.stat().st_mtime, reverse=True)
            if p.is_file()
            and p.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}
            and p.stat().st_size > 1024
            and (since_wall_ts <= 0 or p.stat().st_mtime >= since_wall_ts - 1.0)
        ]
        return imgs[0].read_bytes() if imgs else None

    def generate_slide_image(self, prompt: str, layout_bytes: bytes, palette_bytes: bytes) -> bytes:
        import time

        work_tmp = self.layout_ref_path.parent / ".ag_tmp"
        work_tmp.mkdir(parents=True, exist_ok=True)
        started_wall = time.time()
        with tempfile.TemporaryDirectory(dir=work_tmp) as tmp_dir:
            target_out = Path(tmp_dir) / "slide.png"
            created = self.client.create_slide_image_task(
                prompt_text=prompt,
                layout_ref_path=self.layout_ref_path,
                palette_ref_path=self.palette_ref_path,
                target_out_path=target_out,
                model=self.model,
            )
            conv_id = str((created.get("conversation") or {}).get("id") or "")
            deadline = time.monotonic() + self.timeout_seconds
            idle_started_at: float | None = None
            brain_seen_at: float | None = None
            while time.monotonic() <= deadline:
                if target_out.exists() and target_out.stat().st_size > 1024:
                    return target_out.read_bytes()
                if conv_id:
                    meta = self.client.get_conversation(conv_id)
                    run_state = str(((meta.get("conversation") or meta).get("state") or {}).get("runState") or "")
                    brain_bytes = self._find_brain_generated_image(conv_id, since_wall_ts=started_wall)
                    if brain_bytes:
                        if brain_seen_at is None:
                            brain_seen_at = time.monotonic()
                        elif run_state == "RUN_STATE_IDLE" or (time.monotonic() - brain_seen_at) >= self.poll_interval:
                            return target_out.read_bytes() if (target_out.exists() and target_out.stat().st_size > 1024) else brain_bytes
                    if run_state == "RUN_STATE_IDLE":
                        # Parent pauses in RUN_STATE_IDLE while image-generator subagent executes; wait before giving up.
                        if idle_started_at is None:
                            idle_started_at = time.monotonic()
                        elif (time.monotonic() - idle_started_at) >= self.idle_grace_seconds:
                            break
                    else:
                        idle_started_at = None
                time.sleep(self.poll_interval)
        raise GeminiImageError(
            "Antigravity IDE ConversationService completed without writing target slide image."
        )


def detect_antigravity_cli() -> str | None:
    """Return path to `agy` CLI if installed on PATH."""
    return shutil.which("agy")
