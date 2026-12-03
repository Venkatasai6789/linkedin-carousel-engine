"""Three-input (/ai-image-generation belt CLI) multi-reference carousel runner."""

from __future__ import annotations

import io
import json
from pathlib import Path
import re
import shutil
import subprocess
from typing import Any

import httpx
from PIL import Image

from carousel_engine.models import FluxCarouselJob, FluxSlidePrompt
from carousel_engine.prompt_engineer.engine import sanitize_flux_prompt

DEFAULT_MULTIREF_APP = "openai/gpt-image-2-6-sunburst"
SUPPORTED_MULTIREF_APPS: tuple[str, ...] = (
    "openai/gpt-image-2-6-sunburst",
    "openai/gpt-image-2-6-flare",
    "google/gemini-nano-banana-2-1",
    "google/gemini-3-pro-image",
    "falai/flux-2-klein-lora",
    "falai/flux-dev-lora",
    "falai/reve",
)
LINKEDIN_SLIDE_SIZE = (1080, 1350)
URL_OR_IMAGE_RE = re.compile(r"https?://[^\s\"'<>]+", re.IGNORECASE)
IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp")


class BeltRunnerError(RuntimeError):
    """Raised when an /ai-image-generation `belt` invocation fails or yields no image output."""


class BeltNotInstalledError(BeltRunnerError):
    """Raised when the `belt` CLI binary is not installed or configured on PATH."""


def build_slide_input_payload(
    slide: FluxSlidePrompt,
    layout_ref_path: Path,
    palette_ref_path: Path,
    app_id: str = DEFAULT_MULTIREF_APP,
) -> dict[str, Any]:
    """Build the 3-input payload (prompt + [layout_ref, palette_ref]) for a belt app run."""
    if "/" not in app_id.strip():
        raise BeltRunnerError(f"Invalid belt app_id {app_id!r}; expected '<provider>/<app>'.")
    if not layout_ref_path.exists():
        raise BeltRunnerError(f"Layout reference image not found: {layout_ref_path}")
    if not palette_ref_path.exists():
        raise BeltRunnerError(f"Palette reference image not found: {palette_ref_path}")

    combined_prompt = sanitize_flux_prompt(
        "Follow the exact layout composition, typography scale, margins, badges, and UI elements of image 1, "
        "and strictly transfer the color palette, surface contrast, and lighting mood of image 2. "
        f"{slide.dual_adapter_prompt}"
    )
    return {
        "prompt": combined_prompt,
        "images": [str(layout_ref_path.resolve()), str(palette_ref_path.resolve())],
    }


def export_belt_manifest(
    job: FluxCarouselJob,
    out_dir: Path,
    app_id: str = DEFAULT_MULTIREF_APP,
) -> Path:
    """Write validated 3-input `belt app run` commands and payloads to belt_manifest.json."""
    out_dir.mkdir(parents=True, exist_ok=True)
    slides_payload = []
    for slide in job.slides:
        payload = build_slide_input_payload(
            slide=slide,
            layout_ref_path=job.layout_ref_path,
            palette_ref_path=job.palette_ref_path,
            app_id=app_id,
        )
        slides_payload.append(
            {
                "index": slide.index,
                "kind": slide.kind.value,
                "app_id": app_id,
                "payload": payload,
                "cli_args": ["belt", "app", "run", app_id, "--input", json.dumps(payload)],
            }
        )
    manifest = {
        "app_id": app_id,
        "topic": job.topic,
        "pillar": job.pillar.value,
        "layout_ref_path": str(job.layout_ref_path.resolve()),
        "palette_ref_path": str(job.palette_ref_path.resolve()),
        "slides": slides_payload,
    }
    manifest_path = out_dir / "belt_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest_path


def _extract_output_locations(stdout: str) -> list[str]:
    locations: list[str] = []

    def _walk(node: Any) -> None:
        if isinstance(node, dict):
            for val in node.values():
                _walk(val)
        elif isinstance(node, list):
            for item in node:
                _walk(item)
        elif isinstance(node, str):
            trimmed = node.strip()
            if trimmed.startswith(("http://", "https://")) or trimmed.lower().endswith(IMAGE_SUFFIXES):
                locations.append(trimmed)

    stripped = stdout.strip()
    if stripped:
        try:
            _walk(json.loads(stripped))
        except json.JSONDecodeError:
            for url in URL_OR_IMAGE_RE.findall(stripped):
                locations.append(url)
    return locations


def _materialize_slide_image(location: str, dest_path: Path, http_client: httpx.Client | None = None) -> Path:
    if location.startswith(("http://", "https://")):
        client = http_client or httpx.Client(timeout=60.0, follow_redirects=True)
        close_after = http_client is None
        try:
            resp = client.get(location)
            resp.raise_for_status()
            raw = resp.content
        finally:
            if close_after:
                client.close()
    else:
        src = Path(location)
        if not src.exists():
            raise BeltRunnerError(f"Output file reported by belt does not exist: {src}")
        raw = src.read_bytes()

    with Image.open(io.BytesIO(raw)) as im:
        normalized = im.convert("RGB")
        if normalized.size != LINKEDIN_SLIDE_SIZE:
            normalized = normalized.resize(LINKEDIN_SLIDE_SIZE, Image.Resampling.LANCZOS)
        normalized.save(dest_path)
    return dest_path


def run_belt_carousel(
    job: FluxCarouselJob,
    out_dir: Path,
    app_id: str = DEFAULT_MULTIREF_APP,
    belt_bin: str | None = None,
    runner=subprocess.run,
    http_client: httpx.Client | None = None,
) -> list[Path]:
    """Generate all carousel slides via /ai-image-generation `belt` CLI using 3 explicit inputs."""
    manifest_path = export_belt_manifest(job, out_dir=out_dir, app_id=app_id)
    exe = belt_bin or shutil.which("belt")
    if not exe:
        raise BeltNotInstalledError(
            "`belt` CLI is not installed or not on PATH. "
            "Install it with `npx skills add inference-sh/skills@infsh-cli` and authenticate with `belt login` "
            f"before running `generate-belt`. Prepared manifest at {manifest_path}."
        )

    slide_paths: list[Path] = []
    for slide in job.slides:
        payload = build_slide_input_payload(
            slide=slide,
            layout_ref_path=job.layout_ref_path,
            palette_ref_path=job.palette_ref_path,
            app_id=app_id,
        )
        cmd = [exe, "app", "run", app_id, "--input", json.dumps(payload)]
        proc = runner(cmd, capture_output=True, text=True, check=False)
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or "").strip()
            raise BeltRunnerError(f"`belt app run` failed on slide {slide.index}: {detail}")

        locations = _extract_output_locations(proc.stdout or "")
        if not locations:
            raise BeltRunnerError(f"`belt app run` returned no output image URL or path for slide {slide.index}.")

        dest_path = out_dir / f"slide_{slide.index:02d}.png"
        slide_paths.append(_materialize_slide_image(locations[0], dest_path=dest_path, http_client=http_client))
    return slide_paths
