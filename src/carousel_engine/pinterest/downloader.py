"""Direct full-resolution Pinterest image downloader (HTTP + Chromium DOM, never screenshots)."""

from __future__ import annotations

from contextlib import contextmanager
import hashlib
import html as html_lib
import io
import json
from pathlib import Path
import re
from typing import Any, Callable
from urllib.parse import quote_plus, urlparse

import httpx
from PIL import Image, UnidentifiedImageError

from carousel_engine.models import PinAsset
from carousel_engine.pinterest.client import _load_index, _save_index

PINIMG_SIZE_RE = re.compile(r"^(https?://i\.pinimg\.com/)([^/]+)(/.+)$", re.IGNORECASE)
PINIMG_URL_RE = re.compile(
    r"https?://i\.pinimg\.com/[a-zA-Z0-9_x/-]+\.(?:jpg|jpeg|png|webp)",
    re.IGNORECASE,
)
OG_IMAGE_RE = re.compile(
    r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)["\']',
    re.IGNORECASE,
)
IMG_SRC_RE = re.compile(r'<img[^>]+src=["\'](https?://i\.pinimg\.com/[^"\']+)["\']', re.IGNORECASE)
PIN_ID_RE = re.compile(r"/pin/(?:[^/]+--)?([0-9]+)(?:/|$)")
PINTEREST_HOST_RE = re.compile(r"^(?:[a-z]{2}\.|www\.)?pinterest\.[a-z.]+$", re.IGNORECASE)
AVATAR_SIZE_SEGMENTS = {"30x30", "30x30_RS", "50x50", "60x60", "75x75", "75x75_RS", "140x140_RS"}
TIER_PRIORITY = {"originals": 5, "1200x": 4, "736x": 3, "564x": 2, "474x": 1, "236x": 0}

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
}


class PinDownloadError(RuntimeError):
    """Raised when a Pinterest pin URL cannot be resolved or downloaded cleanly."""


class LowResolutionPinError(PinDownloadError):
    """Raised when only blurry/low-resolution images are available below the pixel gate."""


def extract_pin_id(pin_url: str) -> str:
    """Validate a Pinterest pin URL and return its numeric pin ID."""
    parsed = urlparse(pin_url.strip())
    host = parsed.netloc.split(":")[0].lower()
    if parsed.scheme not in {"http", "https"} or not PINTEREST_HOST_RE.match(host):
        raise PinDownloadError(f"Expected a valid pinterest.*/pin/<id>/ URL, got {pin_url!r}")
    match = PIN_ID_RE.search(parsed.path)
    if not match:
        raise PinDownloadError(f"Could not find numeric pin ID in URL {pin_url!r}")
    return match.group(1)


def upgrade_pinimg_url(url: str, target_tier: str = "originals") -> str:
    """Promote any i.pinimg.com size URL (236x, 474x, 736x, etc.) to target_tier."""
    clean = html_lib.unescape(url.strip())
    match = PINIMG_SIZE_RE.match(clean)
    if not match:
        return clean
    prefix, segment, suffix = match.groups()
    if segment == target_tier:
        return clean
    return f"{prefix}{target_tier}{suffix}"


def _candidate_pinimg_urls(seed_urls: list[str]) -> list[str]:
    """Build ordered full-res candidate URLs (originals -> 1200x -> 736x -> seed)."""
    candidates: list[str] = []
    seen: set[str] = set()

    def _add(u: str) -> None:
        if u and u not in seen:
            seen.add(u)
            candidates.append(u)

    for seed in seed_urls:
        for tier in ("originals", "1200x", "736x"):
            _add(upgrade_pinimg_url(seed, tier))
        _add(html_lib.unescape(seed.strip()))
    return candidates


def _is_avatar_url(url: str) -> bool:
    match = PINIMG_SIZE_RE.match(url)
    return bool(match and match.group(2) in AVATAR_SIZE_SEGMENTS)


def _rank_seed_url(url: str) -> tuple[int, int]:
    match = PINIMG_SIZE_RE.match(url)
    segment = match.group(2) if match else ""
    tier_score = TIER_PRIORITY.get(segment, -1)
    is_avatar_penalty = 0 if _is_avatar_url(url) else 1
    return (is_avatar_penalty, tier_score)


def _extract_seed_urls_from_html(html_text: str) -> list[str]:
    seeds: list[str] = []
    seen: set[str] = set()

    def _add(raw_url: str) -> None:
        u = html_lib.unescape(raw_url.strip())
        if "i.pinimg.com" in u and not _is_avatar_url(u) and u not in seen:
            seen.add(u)
            seeds.append(u)

    for pattern in (OG_IMAGE_RE, IMG_SRC_RE, PINIMG_URL_RE):
        for match in pattern.findall(html_text):
            _add(match)

    seeds.sort(key=_rank_seed_url, reverse=True)
    return seeds


def filter_portrait_seed_urls(items: list[dict[str, Any]], portrait_only: bool = True) -> list[str]:
    """Deduplicate DOM pin img candidates, filtering out avatars and non-portrait items when requested."""
    urls: list[str] = []
    seen: set[str] = set()
    for item in items:
        src = html_lib.unescape(str(item.get("src") or "").strip())
        if "i.pinimg.com" not in src or _is_avatar_url(src) or src in seen:
            continue
        w = int(item.get("w") or 0)
        h = int(item.get("h") or 0)
        if portrait_only and not (h > w and w >= 180):
            continue
        seen.add(src)
        urls.append(src)
    return urls


def _meets_resolution_gate(
    width: int,
    height: int,
    min_width: int,
    min_height: int,
    allow_banner: bool,
    portrait_only: bool = False,
) -> bool:
    if portrait_only and height <= width:
        return False
    if allow_banner:
        return width >= min_width and height >= 250
    return width >= min_width and height >= min_height


def _decode_image_dimensions(raw: bytes) -> tuple[int, int, str]:
    try:
        with Image.open(io.BytesIO(raw)) as im:
            im.verify()
        with Image.open(io.BytesIO(raw)) as im:
            w, h = im.size
            fmt = (im.format or "PNG").lower()
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise PinDownloadError(f"Downloaded bytes are not a valid image: {exc}") from exc
    return w, h, fmt


def _extension_for_image(url: str, pil_fmt: str) -> str:
    path_suffix = Path(urlparse(url).path).suffix.lower()
    if path_suffix in {".jpg", ".jpeg", ".png", ".webp"}:
        return path_suffix
    return ".jpg" if pil_fmt == "jpeg" else f".{pil_fmt}"


def _write_pin_asset(
    raw: bytes,
    image_url: str,
    pin_id: str,
    title: str,
    description: str,
    dest_dir: Path,
    pil_fmt: str,
) -> PinAsset:
    dest_dir.mkdir(parents=True, exist_ok=True)
    ext = _extension_for_image(image_url, pil_fmt)
    out_path = dest_dir / f"pin_{pin_id}{ext}"
    tmp_path = out_path.with_suffix(f"{ext}.tmp")
    tmp_path.write_bytes(raw)
    tmp_path.replace(out_path)

    asset = PinAsset(
        pin_id=pin_id,
        source="pinterest_web",
        title=title.strip(),
        description=description.strip(),
        image_url=image_url,
        local_path=out_path,
    )
    index_path = dest_dir / "pins_index.json"
    idx = _load_index(index_path)
    idx[pin_id] = json.loads(asset.model_dump_json())
    _save_index(index_path, idx)
    return asset


def _download_best_candidate(
    candidates: list[str],
    fetch_bytes,
    pin_id: str,
    title: str,
    description: str,
    dest_dir: Path,
    min_width: int,
    min_height: int,
    allow_banner: bool,
    portrait_only: bool = False,
) -> PinAsset:
    best_small: tuple[int, int, str] | None = None
    last_error: str | None = None

    for url in candidates:
        try:
            raw = fetch_bytes(url)
        except Exception as exc:
            last_error = str(exc)
            continue
        if not raw:
            continue
        try:
            width, height, fmt = _decode_image_dimensions(raw)
        except PinDownloadError as exc:
            last_error = str(exc)
            continue

        if _meets_resolution_gate(
            width,
            height,
            min_width=min_width,
            min_height=min_height,
            allow_banner=allow_banner,
            portrait_only=portrait_only,
        ):
            return _write_pin_asset(
                raw=raw,
                image_url=url,
                pin_id=pin_id,
                title=title,
                description=description,
                dest_dir=dest_dir,
                pil_fmt=fmt,
            )

        if best_small is None or (width * height) > (best_small[0] * best_small[1]):
            best_small = (width, height, url)

    if best_small is not None:
        bw, bh, burl = best_small
        raise LowResolutionPinError(
            f"Pin {pin_id} largest downloadable image ({bw}x{bh} from {burl}) is below "
            f"the minimum quality gate ({min_width}x{min_height}). "
            "Rejecting blurry thumbnail to protect reference fidelity."
        )
    detail = f" ({last_error})" if last_error else ""
    raise PinDownloadError(f"Unable to download any valid image bytes for pin {pin_id}{detail}.")


def download_pin_from_url(
    pin_url: str,
    dest_dir: Path,
    min_width: int = 700,
    min_height: int = 700,
    allow_banner: bool = False,
    http_client: httpx.Client | None = None,
) -> PinAsset:
    """Resolve a public Pinterest pin URL and download raw full-resolution image bytes (no screenshots)."""
    pin_id = extract_pin_id(pin_url)
    canonical_url = f"https://www.pinterest.com/pin/{pin_id}/"
    client = http_client or httpx.Client(timeout=30.0, headers=DEFAULT_HEADERS, follow_redirects=True)
    close_after = http_client is None

    try:
        title = ""
        seed_urls: list[str] = []

        try:
            oembed_resp = client.get(
                "https://www.pinterest.com/oembed.json",
                params={"url": canonical_url},
            )
            if oembed_resp.status_code == 200:
                payload = oembed_resp.json()
                title = str(payload.get("title") or "")
                thumb = payload.get("thumbnail_url")
                if isinstance(thumb, str) and "i.pinimg.com" in thumb:
                    seed_urls.append(thumb)
        except Exception:
            pass

        try:
            page_resp = client.get(canonical_url)
            if page_resp.status_code == 200:
                html_seeds = _extract_seed_urls_from_html(page_resp.text)
                seed_urls = html_seeds + [u for u in seed_urls if u not in html_seeds]
        except Exception:
            pass

        if not seed_urls:
            raise PinDownloadError(
                f"No i.pinimg.com image URLs found for {canonical_url}. "
                "If Pinterest requires sign-in, use interactive Chromium mode (`--browser`) or save the original image locally."
            )

        candidates = _candidate_pinimg_urls(seed_urls)

        def _fetch(url: str) -> bytes | None:
            resp = client.get(url)
            if resp.status_code >= 400:
                return None
            return resp.content

        return _download_best_candidate(
            candidates=candidates,
            fetch_bytes=_fetch,
            pin_id=pin_id,
            title=title,
            description="",
            dest_dir=dest_dir,
            min_width=min_width,
            min_height=min_height,
            allow_banner=allow_banner,
        )
    finally:
        if close_after:
            client.close()


@contextmanager
def _open_chromium_context(profile_dir: Path | None, headed: bool):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        if profile_dir is not None:
            profile_dir.mkdir(parents=True, exist_ok=True)
            context = p.chromium.launch_persistent_context(
                user_data_dir=str(profile_dir),
                headless=not headed,
                viewport={"width": 1440, "height": 900},
            )
            browser = None
        else:
            browser = p.chromium.launch(headless=not headed)
            context = browser.new_context(viewport={"width": 1440, "height": 900})
        try:
            yield context
        finally:
            context.close()
            if browser is not None:
                browser.close()


def _abort_on_verification_challenge(page, url: str) -> None:
    page_text_lower = (page.locator("body").inner_text(timeout=3000) or "").lower()
    if any(token in page_text_lower for token in ("verify you are human", "captcha", "security check")):
        raise PinDownloadError(
            f"Pinterest presented a verification challenge on {url}. "
            "Complete verification manually in Chromium or download the image directly in your browser."
        )


def download_pins_with_playwright(
    pin_urls: list[str],
    dest_dir: Path,
    profile_dir: Path | None = None,
    headed: bool = True,
    min_width: int = 700,
    min_height: int = 700,
    allow_banner: bool = False,
    timeout_ms: int = 30000,
) -> list[PinAsset]:
    """Open Pinterest pins in Chromium and download original img bytes via network request (never screenshots)."""
    if not pin_urls:
        return []

    assets: list[PinAsset] = []
    with _open_chromium_context(profile_dir=profile_dir, headed=headed) as context:
        page = context.pages[0] if context.pages else context.new_page()
        for raw_url in pin_urls:
            pin_id = extract_pin_id(raw_url)
            canonical_url = f"https://www.pinterest.com/pin/{pin_id}/"
            page.goto(canonical_url, wait_until="domcontentloaded", timeout=timeout_ms)
            try:
                page.wait_for_selector('img[src*="i.pinimg.com"]', timeout=min(timeout_ms, 8000))
            except Exception:
                pass
            _abort_on_verification_challenge(page, canonical_url)

            dom_urls: list[str] = page.evaluate(
                """() => {
                    const imgs = Array.from(document.querySelectorAll('img[src*="i.pinimg.com"]'));
                    imgs.sort((a, b) => (b.naturalWidth * b.naturalHeight) - (a.naturalWidth * a.naturalHeight));
                    return imgs.map(img => img.src);
                }"""
            )
            dom_urls = [u for u in dom_urls if not _is_avatar_url(u)]
            if not dom_urls:
                dom_urls = _extract_seed_urls_from_html(page.content())
            if not dom_urls:
                raise PinDownloadError(
                    f"No high-resolution pin <img> loaded for {canonical_url} in Chromium. "
                    "Sign in manually if Pinterest gated the pin, then re-run."
                )

            title = page.title() or ""
            candidates = _candidate_pinimg_urls(dom_urls)

            def _browser_fetch(url: str) -> bytes | None:
                resp = context.request.get(url)
                if not resp.ok:
                    return None
                return resp.body()

            assets.append(
                _download_best_candidate(
                    candidates=candidates,
                    fetch_bytes=_browser_fetch,
                    pin_id=pin_id,
                    title=title,
                    description="",
                    dest_dir=dest_dir,
                    min_width=min_width,
                    min_height=min_height,
                    allow_banner=allow_banner,
                )
            )
    return assets


def scrape_pinterest_search_pins(
    queries: list[str],
    dest_dir: Path,
    limit_per_query: int = 8,
    portrait_only: bool = True,
    min_width: int = 700,
    min_height: int = 700,
    headed: bool = False,
    profile_dir: Path | None = None,
    timeout_ms: int = 25000,
    http_client: httpx.Client | None = None,
    dom_collector: Callable[[str], list[str]] | None = None,
) -> list[PinAsset]:
    """Scrape public Pinterest search results via Chromium DOM and download full-resolution original pins."""
    if not queries:
        return []

    def _collect_from_chromium(q: str) -> list[str]:
        search_url = f"https://www.pinterest.com/search/pins/?q={quote_plus(q)}"
        with _open_chromium_context(profile_dir=profile_dir, headed=headed) as context:
            page = context.pages[0] if context.pages else context.new_page()
            page.goto(search_url, wait_until="domcontentloaded", timeout=timeout_ms)
            try:
                page.wait_for_selector('img[src*="i.pinimg.com"]', timeout=min(timeout_ms, 8000))
                page.evaluate("window.scrollBy(0, 900)")
                page.wait_for_timeout(700)
            except Exception:
                pass
            _abort_on_verification_challenge(page, search_url)
            items = page.evaluate(
                """() => Array.from(document.querySelectorAll('img[src*="i.pinimg.com"]')).map(img => {
                    let bestUrl = img.currentSrc || img.src || "";
                    if (img.srcset) {
                        const candidates = img.srcset.split(',').map(part => {
                            const tokens = part.trim().split(/\\s+/);
                            const url = tokens[0] || "";
                            const desc = tokens[1] || "1x";
                            const weight = desc.endsWith('w') ? parseInt(desc, 10) : (parseFloat(desc) || 1) * 1000;
                            return { url, weight: Number.isFinite(weight) ? weight : 1 };
                        }).filter(c => c.url.includes('i.pinimg.com'));
                        candidates.sort((a, b) => b.weight - a.weight);
                        if (candidates.length) bestUrl = candidates[0].url;
                    }
                    return {
                        src: bestUrl,
                        w: img.naturalWidth || 0,
                        h: img.naturalHeight || 0,
                    };
                })"""
            )
            items.sort(key=lambda item: int(item.get("w") or 0) * int(item.get("h") or 0), reverse=True)
            return filter_portrait_seed_urls(items, portrait_only=portrait_only)

    collector = dom_collector or _collect_from_chromium
    client = http_client or httpx.Client(timeout=30.0, headers=DEFAULT_HEADERS, follow_redirects=True)
    close_after = http_client is None
    assets: list[PinAsset] = []
    seen_seeds: set[str] = set()

    def _http_fetch(url: str) -> bytes | None:
        resp = client.get(url)
        if resp.status_code >= 400:
            return None
        return resp.content

    try:
        for query in queries:
            seeds = collector(query)
            downloaded_for_query = 0
            for seed_url in seeds:
                if downloaded_for_query >= limit_per_query:
                    break
                if seed_url in seen_seeds:
                    continue
                seen_seeds.add(seed_url)

                stem = Path(urlparse(seed_url).path).stem[:12] or hashlib.sha1(seed_url.encode()).hexdigest()[:12]
                pin_id = f"search_{stem}"
                try:
                    asset = _download_best_candidate(
                        candidates=_candidate_pinimg_urls([seed_url]),
                        fetch_bytes=_http_fetch,
                        pin_id=pin_id,
                        title=query,
                        description="",
                        dest_dir=dest_dir,
                        min_width=min_width,
                        min_height=min_height,
                        allow_banner=False,
                        portrait_only=portrait_only,
                    )
                except PinDownloadError:
                    continue
                assets.append(asset)
                downloaded_for_query += 1
    finally:
        if close_after:
            client.close()

    return assets
