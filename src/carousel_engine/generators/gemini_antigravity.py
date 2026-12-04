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
    "gemini-antigravity-carousel",
    "flux-carousel-prompt-engineer",
    "pinterest-inspiration-research",
    "flux-kaggle-carousel-pipeline",
    "carousel-writer",
    "linkedin-autopost-pipeline",
    "linkedin-humanized-minimal",
)


def _strip_frontmatter(raw: str) -> str:
    text = raw.strip()
    if text.startswith("---"):
        parts = text.split("---", 2)
        if len(parts) == 3:
            return parts[2].strip()
    return text


def load_image_generation_skills(skills_root: Path, skill_char_limit: int = 550) -> str:
    """Load every workspace image/carousel generation skill concisely so no skill gets truncated away."""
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
        for md in sorted(skill_dir.rglob("*.md")):
            resolved = md.resolve()
            if resolved in seen_files:
                continue
            seen_files.add(resolved)
            body = _strip_frontmatter(md.read_text(encoding="utf-8"))[:260]
            sections.append(f"### Skill: {name}/{md.name}\n{body}")

    for md in sorted(skills_root.rglob("SKILL.md")):
        resolved = md.resolve()
        if resolved not in seen_files:
            seen_files.add(resolved)
            body = _strip_frontmatter(md.read_text(encoding="utf-8"))[:300]
            sections.append(f"### Skill: {md.parent.name}\n{body}")

    return "\n\n".join(sections)


def build_gemini_3input_prompt(
    slide: FluxSlidePrompt,
    job: FluxCarouselJob,
    skills_context: str = "",
) -> str:
    """Build a crisp 3-input prompt grounding Image 1 layout + Image 2 palette + tool logos + loaded skills."""
    da = job.design_analysis
    pal = job.palette
    ui_list = ", ".join(da.ui_elements)
    zones = json.dumps(da.spatial_zones)
    skill_block = f"\nLOADED IMAGE SKILLS:\n{skills_context[:7000]}\n" if skills_context else ""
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
    return (
        "Follow the loaded visual design skills and generate ONE crisp vertical LinkedIn carousel slide.\n"
        "YOU RECEIVE THREE EXPLICIT INPUTS:\n"
        "- IMAGE 1 (first image): Spatial Layout, Progressive Typography, Margins, and 3D Hardware Illustration Reference.\n"
        "- IMAGE 2 (second image): Pixel-Grounded Color Palette & Surface Lighting Reference.\n"
        "- THIS DETAILED PROMPT.\n\n"
        f"TOPIC: {job.topic} (Pillar: {job.pillar.value}) | SLIDE {slide.index}/{len(job.slides)} ({slide.kind.value})\n"
        f"IMAGE 1 LAYOUT SPEC:\n"
        f"- Archetype: {da.design_archetype}\n"
        f"- Typography: {da.typography_style}\n"
        f"- UI Elements: {ui_list}\n"
        f"- Illustration Style: {da.illustration_style}\n"
        f"- Spatial Zones: {zones}\n\n"
        f"IMAGE 2 PIXEL-EXTRACTED COLOR PALETTE:\n"
        f"- Polarity: {pal.polarity.value}\n"
        f"- Canvas: {pal.bg_canvas} | Surface: {pal.bg_surface} | Card: {pal.bg_card}\n"
        f"- Accent Glow: {pal.accent} | Primary Text: {pal.text_primary} | Secondary Text: {pal.text_secondary}\n\n"
        f"EXACT SLIDE CONTENT (100% legible, zero spelling errors):\n"
        f'- Primary Headline: "{slide.quoted_headline}"\n'
        f'- Supporting Copy: "{slide.quoted_body}"\n'
        f"- Focal 3D Visual Prop: {slide.tech_visual_prop}\n"
        f"{tool_lines}"
        "- Rules: Preserve Image 1 exact margins and typography hierarchy, invert/transfer colors strictly to Image 2's palette, "
        "keep cards clean and uncrowded, no watermarks, no collages, no literal hex text on the image.\n"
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
    """Export 3-input Gemini / Antigravity slide generation briefs and metadata."""
    out_dir.mkdir(parents=True, exist_ok=True)
    resolved_skills = skills_dir if (skills_dir and skills_dir.exists()) else (
        DEFAULT_IMAGE_SKILLS_DIR if DEFAULT_IMAGE_SKILLS_DIR.exists() else None
    )
    skills_text = load_image_generation_skills(resolved_skills) if resolved_skills else ""
    selected_slides = job.slides[:max_slides] if max_slides is not None else job.slides
    slides_data: list[dict[str, Any]] = []
    for slide in selected_slides:
        prompt = build_gemini_3input_prompt(slide, job=job, skills_context=skills_text)
        slides_data.append(
            {
                "index": slide.index,
                "kind": slide.kind.value,
                "model": model,
                "images": [
                    str(job.layout_ref_path.resolve()),
                    str(job.palette_ref_path.resolve()),
                ],
                "prompt": prompt,
            }
        )
    manifest = {
        "engine": "gemini-antigravity",
        "model": model,
        "topic": job.topic,
        "pillar": job.pillar.value,
        "layout_ref_path": str(job.layout_ref_path.resolve()),
        "palette_ref_path": str(job.palette_ref_path.resolve()),
        "slides": slides_data,
    }
    manifest_path = out_dir / "gemini_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest_path


class OfflineGeminiSpecimenBackend:
    """Deterministic Obsidian/Lime 1080x1350 preview backend for --offline QA without network calls."""

    def __init__(self, palette_bg: tuple[int, int, int] = (7, 7, 7), accent: tuple[int, int, int] = (77, 172, 6)) -> None:
        self.palette_bg = palette_bg
        self.accent = accent

    def generate_slide_image(self, prompt: str, layout_bytes: bytes, palette_bytes: bytes) -> bytes:
        import io
        from PIL import ImageDraw

        canvas = Image.new("RGB", LINKEDIN_SLIDE_SIZE, self.palette_bg)
        draw = ImageDraw.Draw(canvas)
        draw.rectangle([72, 90, 260, 102], fill=self.accent)
        draw.rounded_rectangle([72, 760, 1008, 1180], radius=24, outline=self.accent, width=3)
        headline_match = [ln for ln in prompt.splitlines() if "Primary Headline:" in ln]
        label = headline_match[0].split("Primary Headline:", 1)[1].strip(' "') if headline_match else "LinkedIn Visual"
        draw.text((72, 240), label[:64], fill=(248, 250, 252))
        draw.text((72, 1240), "P Venkata Sai | Gemini 3-Input Offline Specimen", fill=(166, 167, 169))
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
        prompt = build_gemini_3input_prompt(slide, job=job, skills_context=skills_text)
        raw = backend.generate_slide_image(prompt=prompt, layout_bytes=layout_bytes, palette_bytes=palette_bytes)
        with Image.open(io.BytesIO(raw)) as im:
            rgb = im.convert("RGB")
            if rgb.size != LINKEDIN_SLIDE_SIZE:
                rgb = rgb.resize(LINKEDIN_SLIDE_SIZE, Image.Resampling.LANCZOS)
            out_path = out_dir / f"slide_{slide.index:02d}.png"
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
            "convert/copy that image directly to the Required Output File Path above so the caller receives it.\n\n"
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
        timeout_seconds: int = 180,
        poll_interval: float = 3.0,
        client: AntigravityConversationClient | None = None,
    ) -> None:
        self.layout_ref_path = layout_ref_path
        self.palette_ref_path = palette_ref_path
        self.model = model
        self.timeout_seconds = timeout_seconds
        self.poll_interval = poll_interval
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
            while time.monotonic() <= deadline:
                if target_out.exists() and target_out.stat().st_size > 1024:
                    return target_out.read_bytes()
                if conv_id:
                    meta = self.client.get_conversation(conv_id)
                    run_state = str(((meta.get("conversation") or meta).get("state") or {}).get("runState") or "")
                    if run_state == "RUN_STATE_IDLE":
                        if target_out.exists() and target_out.stat().st_size > 1024:
                            return target_out.read_bytes()
                        brain_bytes = self._find_brain_generated_image(conv_id, since_wall_ts=started_wall)
                        if brain_bytes:
                            return brain_bytes
                        break
                time.sleep(self.poll_interval)
        raise GeminiImageError(
            "Antigravity IDE ConversationService completed without writing target slide image."
        )


def detect_antigravity_cli() -> str | None:
    """Return path to `agy` CLI if installed on PATH."""
    return shutil.which("agy")
