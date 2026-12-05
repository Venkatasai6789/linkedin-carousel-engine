"""Public Google Drive asset pack builder, verified downloader, and interactive source setup."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
import re
import sys
from typing import Literal
from urllib.parse import unquote
import zipfile

import httpx
from pydantic import BaseModel
import yaml

from .analyzer import VALID_IMAGE_EXTS

DEFAULT_REMOTE_CONFIG_PATH = Path("config/design_system_remote.yaml")


class DesignSystemRemoteConfig(BaseModel):
    version: str = "2.0.0"
    folder_name: str = "LinkedIn-Carousel-Design-System-v2"
    folder_id: str = ""
    folder_url: str = ""
    zip_filename: str = "design_system_assets_v2.zip"
    zip_file_id: str = ""
    zip_download_url: str = ""
    zip_sha256: str = ""
    zip_bytes: int = 0
    total_organized_images: int = 439
    total_design_system_images: int = 115


def load_remote_config(path: Path = DEFAULT_REMOTE_CONFIG_PATH) -> DesignSystemRemoteConfig:
    data: dict = {}
    if path.exists():
        loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            data = loaded
    cfg = DesignSystemRemoteConfig.model_validate(data)
    env_file_id = os.environ.get("CAROUSEL_GDRIVE_FILE_ID", "").strip()
    env_folder_url = os.environ.get("CAROUSEL_GDRIVE_FOLDER_URL", "").strip()
    if env_file_id:
        cfg = cfg.model_copy(update={"zip_file_id": env_file_id})
    if env_folder_url:
        cfg = cfg.model_copy(update={"folder_url": env_folder_url})
    return cfg


def save_remote_config(cfg: DesignSystemRemoteConfig, path: Path = DEFAULT_REMOTE_CONFIG_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(cfg.model_dump(), sort_keys=False), encoding="utf-8")


def has_local_organized_assets(organized_root: Path = Path("assets/carousel_library/organized")) -> bool:
    multi = organized_root / "multi_slide_carousels"
    if not multi.exists():
        return False
    return any(p.is_file() and p.suffix.lower() in VALID_IMAGE_EXTS for p in multi.rglob("*"))


def build_gdrive_release_zip(
    out_zip: Path,
    organized_root: Path = Path("assets/carousel_library/organized"),
    design_system_root: Path = Path("design_system"),
    repo_root: Path | None = None,
) -> tuple[Path, str, int, int]:
    """Bundle organized/ slides + design_system/ visual overlays & swatch PNGs into a deterministic ZIP."""
    root = (repo_root or Path(".")).resolve()
    out_zip.parent.mkdir(parents=True, exist_ok=True)

    candidates: list[tuple[Path, str]] = []
    if organized_root.exists():
        for p in sorted(organized_root.rglob("*")):
            if p.is_file() and (p.suffix.lower() in VALID_IMAGE_EXTS or p.suffix.lower() in {".json", ".md"}):
                if p.name == "_analysis_cache.json":
                    continue
                rel = f"assets/carousel_library/organized/{p.relative_to(organized_root).as_posix()}"
                candidates.append((p, rel))

    if design_system_root.exists():
        for p in sorted(design_system_root.rglob("*")):
            if p.is_file() and p.suffix.lower() in VALID_IMAGE_EXTS:
                rel = f"design_system/{p.relative_to(design_system_root).as_posix()}"
                candidates.append((p, rel))

    with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for src, arcname in candidates:
            info = zipfile.ZipInfo(arcname, date_time=(2026, 12, 1, 0, 0, 0))
            zf.writestr(info, src.read_bytes(), compress_type=zipfile.ZIP_DEFLATED)

    h = hashlib.sha256()
    with out_zip.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    size_bytes = out_zip.stat().st_size
    return out_zip, h.hexdigest(), size_bytes, len(candidates)


def resolve_gdrive_direct_url(file_id: str) -> str:
    clean = file_id.strip()
    if clean.startswith("http://") or clean.startswith("https://"):
        m = re.search(r"/d/([a-zA-Z0-9_-]+)|id=([a-zA-Z0-9_-]+)", clean)
        if m:
            clean = m.group(1) or m.group(2)
    return f"https://drive.usercontent.google.com/download?id={clean}&export=download&confirm=t"


def _extract_gdrive_confirm_url(html_text: str, fallback_file_id: str) -> str | None:
    """Parse Google Drive HTML virus-scan interstitial form or download link when returned instead of ZIP."""
    action_m = re.search(r'<form[^>]+action="([^"]+)"', html_text, re.IGNORECASE)
    if action_m:
        action = unquote(action_m.group(1)).replace("&amp;", "&")
        inputs = dict(re.findall(r'<input[^>]+name="([^"]+)"[^>]+value="([^"]*)"', html_text, re.IGNORECASE))
        if "id" not in inputs and fallback_file_id:
            inputs["id"] = fallback_file_id
        if "confirm" not in inputs:
            inputs["confirm"] = "t"
        qs = "&".join(f"{k}={v}" for k, v in inputs.items())
        sep = "&" if "?" in action else "?"
        return f"{action}{sep}{qs}"
    confirm_m = re.search(r'href="([^"]*confirm=[^"]+)"', html_text, re.IGNORECASE)
    if confirm_m:
        href = confirm_m.group(1).replace("&amp;", "&")
        if href.startswith("/"):
            return f"https://drive.google.com{href}"
        return href
    return None


def _safe_extract_zip(zip_path: Path, dest_root: Path) -> int:
    """Safely extract archive into dest_root without allowing path traversal."""
    root_resolved = dest_root.resolve()
    extracted = 0
    with zipfile.ZipFile(zip_path, "r") as zf:
        for member in zf.infolist():
            if member.is_dir():
                continue
            rel_path = Path(member.filename)
            if rel_path.is_absolute() or ".." in rel_path.parts:
                raise RuntimeError(f"Unsafe zip entry rejected: {member.filename}")
            target = (root_resolved / rel_path).resolve()
            if root_resolved not in target.parents and target != root_resolved:
                raise RuntimeError(f"Zip traversal rejected: {member.filename}")
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(member, "r") as src, target.open("wb") as dst:
                dst.write(src.read())
            extracted += 1
    return extracted


def download_gdrive_design_pack(
    file_id: str | None = None,
    dest_root: Path = Path("."),
    remote_config_path: Path = DEFAULT_REMOTE_CONFIG_PATH,
    expected_sha256: str | None = None,
    client: httpx.Client | None = None,
) -> tuple[int, str]:
    """Download public Google Drive ZIP bundle (handling large-file confirm pages) and extract locally."""
    cfg = load_remote_config(remote_config_path)
    resolved_id = (file_id or cfg.zip_file_id or cfg.zip_download_url).strip()
    if not resolved_id:
        raise RuntimeError(
            "No Google Drive file ID configured yet. Run `gdrive` upload first or pass `--file-id` / CAROUSEL_GDRIVE_FILE_ID."
        )

    url = resolve_gdrive_direct_url(resolved_id)
    sha_target = (expected_sha256 if expected_sha256 is not None else cfg.zip_sha256).strip().lower()

    zip_dest = dest_root / ".scratch" / "design_system_assets_v2.zip"
    zip_dest.parent.mkdir(parents=True, exist_ok=True)

    owns_client = client is None
    http = client or httpx.Client(follow_redirects=True, timeout=180.0)
    try:
        with http.stream("GET", url) as resp:
            resp.raise_for_status()
            ctype = resp.headers.get("content-type", "").lower()
            if "text/html" in ctype:
                html_body = resp.read().decode("utf-8", errors="ignore")
                next_url = _extract_gdrive_confirm_url(html_body, resolved_id)
                if not next_url:
                    raise RuntimeError("Google Drive returned HTML preview instead of ZIP download.")
                with http.stream("GET", next_url) as resp2:
                    resp2.raise_for_status()
                    ctype2 = resp2.headers.get("content-type", "").lower()
                    if "text/html" in ctype2:
                        raise RuntimeError("Google Drive still returned HTML after virus-scan confirm step.")
                    with zip_dest.open("wb") as out:
                        for chunk in resp2.iter_bytes(chunk_size=1024 * 256):
                            out.write(chunk)
            else:
                with zip_dest.open("wb") as out:
                    for chunk in resp.iter_bytes(chunk_size=1024 * 256):
                        out.write(chunk)
    finally:
        if owns_client:
            http.close()

    h = hashlib.sha256()
    with zip_dest.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    actual_sha = h.hexdigest().lower()
    if sha_target and actual_sha != sha_target:
        zip_dest.unlink(missing_ok=True)
        raise RuntimeError(f"Checksum mismatch for Google Drive bundle: expected {sha_target}, got {actual_sha}")

    extracted_count = _safe_extract_zip(zip_dest, dest_root)
    zip_dest.unlink(missing_ok=True)
    return extracted_count, actual_sha


SetupSource = Literal["gdrive", "pinterest", "skip"]


def prompt_source_choice(non_interactive_source: SetupSource | None = None) -> SetupSource:
    """Prompt user interactively to load curated Google Drive pack or scrape fresh Pinterest layouts."""
    if non_interactive_source is not None:
        return non_interactive_source
    if not sys.stdin.isatty():
        return "skip"

    print("\n=== Skill LinkedIn Carousel Automation — Asset Source Setup ===")
    print("  [1] Download curated Design System pack from Google Drive (Recommended — 439 pixel-verified slides + style palettes)")
    print("  [2] Scrape fresh carousel layouts via Pinterest / Behance / PostNitro")
    print("  [3] Skip heavy images (use lightweight git-tracked JSON & Skill .md specs only)")
    try:
        choice = input("Choose option [1/2/3] (default 1): ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        return "skip"
    if choice in {"", "1", "gdrive", "drive"}:
        return "gdrive"
    if choice in {"2", "pinterest", "scrape"}:
        return "pinterest"
    return "skip"
