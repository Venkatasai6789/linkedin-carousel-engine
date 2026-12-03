"""Hard pre-publish FACTS + visual/asset QA gate and IST idempotency ledger."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re

from PIL import Image, UnidentifiedImageError
import httpx

from carousel_engine.models import (
    DaySlotKind,
    LinkedInPostDraft,
    PublishRecord,
    URL_RE,
    extract_clean_urls,
)
from carousel_engine.trends.vetter import verify_primary_url

_PDF_PAGE_OBJ_RE = re.compile(rb"/Type\s*/Page(?!s)\b")
_PDF_PAGES_COUNT_RE = re.compile(rb"/Count\s+(\d+)")
_ENGAGEMENT_BAIT_PATTERNS = (
    re.compile(r"\b(?:comment|type|drop)\s+['\"]?[A-Z]{2,}['\"]?\s+(?:and i'll|to get|below)\b", re.IGNORECASE),
    re.compile(r"\btag\s+\d+\s+(?:friends|people|engineers)\b", re.IGNORECASE),
)


class PublishGateError(RuntimeError):
    """Raised when a draft fails FACTS, copy, citation, or asset QA verification."""


class DuplicateDayPublishError(PublishGateError):
    """Raised when the target Asia/Kolkata date already has a recorded publish."""


def load_publish_history(history_path: Path) -> list[PublishRecord]:
    """Load persisted LinkedIn publish records from `data/published_history.json`."""
    if not history_path.exists():
        return []
    raw_text = history_path.read_text(encoding="utf-8").strip()
    if not raw_text:
        return []
    data = json.loads(raw_text)
    if not isinstance(data, list):
        raise PublishGateError(f"Expected JSON array in publish history {history_path}")
    return [PublishRecord.model_validate(item) for item in data]


def record_published_post(history_path: Path, record: PublishRecord) -> list[PublishRecord]:
    """Atomically append a verified publish record to `data/published_history.json`."""
    history_path.parent.mkdir(parents=True, exist_ok=True)
    records = load_publish_history(history_path)
    records.append(record)

    payload = json.dumps([item.model_dump(mode="json") for item in records], indent=2)
    tmp_path = history_path.with_suffix(".json.tmp")
    with tmp_path.open("w", encoding="utf-8") as handle:
        handle.write(payload)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp_path, history_path)
    return records


def _count_pdf_pages(pdf_path: Path) -> int:
    """Inspect a PDF binary header/trailer and count pages reliably without third-party PDF libs."""
    raw = pdf_path.read_bytes()
    if not raw.startswith(b"%PDF-") or len(raw) < 128:
        raise PublishGateError(f"Invalid or corrupt PDF artifact at {pdf_path}")
    if b"%%EOF" not in raw[-2048:]:
        raise PublishGateError(f"Truncated PDF artifact (missing %%EOF) at {pdf_path}")

    leaf_matches = len(_PDF_PAGE_OBJ_RE.findall(raw))
    count_matches = [int(m) for m in _PDF_PAGES_COUNT_RE.findall(raw)]
    tree_count = max(count_matches) if count_matches else 0
    pages = max(leaf_matches, tree_count)
    if pages <= 0:
        raise PublishGateError(f"PDF {pdf_path} contains zero detectable pages")
    return pages


def _validate_image_asset(image_path: Path, min_width: int = 600, min_height: int = 600) -> None:
    if not image_path.exists() or not image_path.is_file():
        raise PublishGateError(f"Image asset missing: {image_path}")
    try:
        with Image.open(image_path) as img:
            img.verify()
        with Image.open(image_path) as img:
            width, height = img.size
    except (UnidentifiedImageError, OSError) as exc:
        raise PublishGateError(f"Unreadable or corrupt image asset {image_path}: {exc}") from exc

    if width < min_width or height < min_height:
        raise PublishGateError(
            f"Image asset {image_path} below minimum resolution ({width}x{height} < {min_width}x{min_height})"
        )


def verify_publish_readiness(
    draft: LinkedInPostDraft,
    history_path: Path | None = None,
    verify_links: bool = True,
    http_client: httpx.Client | None = None,
    force: bool = False,
    min_pdf_pages: int | None = None,
) -> None:
    """Run all hard pre-publish FACTS, link, asset, and daily IST idempotency checks."""
    if history_path is not None and not force:
        existing = load_publish_history(history_path)
        for rec in existing:
            if rec.date_ist == draft.date_ist:
                raise DuplicateDayPublishError(
                    f"Already published on IST date {draft.date_ist} ({rec.post_urn}); pass --force to override."
                )

    if URL_RE.search(draft.post_body):
        raise PublishGateError("QA failed: post_body contains external URL(s); links belong in first_comment only.")

    body_stripped = draft.post_body.strip()
    if len(body_stripped) < 80 or len(body_stripped) > 3000:
        raise PublishGateError(f"QA failed: post_body length {len(body_stripped)} outside [80, 3000] chars.")

    missing_tags = [tag for tag in draft.hashtags if tag.lower() not in body_stripped.lower()]
    commentary_total = len(body_stripped) + (2 + len(" ".join(missing_tags)) if missing_tags else 0)
    if commentary_total > 3000:
        raise PublishGateError(
            f"QA failed: combined post_body + hashtags length {commentary_total} exceeds LinkedIn 3000-char limit."
        )

    first_line = body_stripped.splitlines()[0].strip()
    if len(first_line) > 145 or len(draft.hook_line.strip()) > 145:
        raise PublishGateError("QA failed: opening hook exceeds 145-character LinkedIn mobile cutoff.")

    if len(draft.hashtags) > 5:
        raise PublishGateError(f"QA failed: too many hashtags ({len(draft.hashtags)} > 5).")

    for pat in _ENGAGEMENT_BAIT_PATTERNS:
        if pat.search(body_stripped):
            raise PublishGateError("QA failed: engagement-bait pattern detected in post_body.")

    if draft.source_urls and not any(url in draft.first_comment for url in draft.source_urls):
        raise PublishGateError("QA failed: source_urls must be cited inside first_comment (FACTS discipline).")

    if verify_links:
        urls_to_check = list(dict.fromkeys([*draft.source_urls, *extract_clean_urls(draft.first_comment)]))
        client = http_client or httpx.Client(
            timeout=12.0,
            headers={"User-Agent": "carousel-engine/1.0 (+https://github.com/)"},
        )
        close_client = http_client is None
        try:
            for url in urls_to_check:
                if not verify_primary_url(url, client):
                    raise PublishGateError(f"FACTS check failed: source URL unreachable or returned error: {url}")
        finally:
            if close_client:
                client.close()

    if draft.pdf_path is not None:
        if not draft.pdf_path.exists() or not draft.pdf_path.is_file():
            raise PublishGateError(f"PDF carousel artifact missing: {draft.pdf_path}")
        pages = _count_pdf_pages(draft.pdf_path)
        required_pages = min_pdf_pages if min_pdf_pages is not None else (2 if draft.slot_kind == DaySlotKind.KNOWLEDGE_CAROUSEL else 1)
        if pages < required_pages:
            raise PublishGateError(f"PDF {draft.pdf_path} has {pages} pages, requires at least {required_pages} pages.")

    if draft.image_path is not None:
        _validate_image_asset(draft.image_path)
