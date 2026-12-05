"""Multi-platform high-resolution LinkedIn carousel image harvester (strictly excluding webdesigns)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import json
from pathlib import Path
import re
from typing import Any, Callable
from urllib.parse import quote_plus, urlparse

import httpx
from PIL import Image
from pydantic import BaseModel, Field

from carousel_engine.pinterest.downloader import (
    DEFAULT_HEADERS,
    _candidate_pinimg_urls,
    _decode_image_dimensions,
    _extension_for_image,
    _open_chromium_context,
    upgrade_pinimg_url,
)

WEBDESIGN_EXCLUDE_TERMS = (
    "website",
    "web design",
    "webdesign",
    "web-design",
    "landing page",
    "landing-page",
    "homepage",
    "hero section",
    "ui/ux",
    "ui ux",
    "ui-ux",
    "ux ui",
    "app design",
    "mobile app",
    "ios app",
    "android app",
    "web app",
    "webapp",
    "dashboard ui",
    "admin dashboard",
    "saas dashboard",
    "admin panel",
    "wireframe",
    "figma ui",
    "ecommerce",
    "e-commerce",
    "storefront",
    "shopify",
    "webflow",
    "wordpress",
    "framer template",
    "saas website",
    "portfolio website",
    "login screen",
    "signup screen",
    "checkout page",
    "pricing page",
    "desktop view",
    "responsive web",
    "saas ui",
    "product ui",
    "site template",
    "web template",
    "web ui",
    "interior design",
    "living room",
    "good morning",
    "draw animals",
    "tv series",
    "episode list",
    "stock vector",
    "alamy.com",
    "shutterstock",
    "istockphoto",
    "gettyimages",
)

NON_CONTENT_URL_TERMS = (
    "avatar",
    "favicon",
    "emoji",
    "badge",
    "16x16",
    "32x32",
    "30x30",
    "50x50",
    "60x60",
    "75x75",
    "140x140",
    "/icons/",
)

CAROUSEL_POSITIVE_TERMS = (
    "carousel",
    "carousels",
    "carousel slide",
    "carousel post",
    "swipe file",
    "swipe deck",
)

DEFAULT_PINTEREST_CAROUSEL_QUERIES = (
    "linkedin carousel design",
    "linkedin carousel post template",
    "linkedin carousel cover slide",
    "linkedin carousel typography layout",
    "b2b linkedin carousel design",
    "educational linkedin carousel post",
    "tech linkedin carousel design",
    "marketing linkedin carousel slide",
    "minimalist linkedin carousel layout",
    "personal brand linkedin carousel",
    "social media carousel post design",
    "dark editorial linkedin carousel",
    "clean typography carousel slide",
    "saas linkedin carousel post",
    "instagram carousel design layout",
    "instagram carousel template typography",
    "graphic design carousel post",
    "modern carousel slide design",
    "startup linkedin carousel",
    "ai linkedin carousel design",
    "business linkedin carousel template",
    "content creator carousel design",
)

DEFAULT_MULTIPLATFORM_SEARCH_QUERIES = (
    "linkedin carousel design",
    "linkedin carousel template",
    "linkedin carousel design behance",
    "linkedin carousel post behance",
    "linkedin carousel design dribbble",
    "linkedin carousel slides dribbble",
    "linkedin carousel design pinterest",
    "linkedin carousel template pinterest",
    "b2b linkedin carousel design",
    "educational linkedin carousel post",
    "tech linkedin carousel design",
    "saas linkedin carousel design",
    "marketing linkedin carousel template",
    "minimalist linkedin carousel design",
    "personal brand linkedin carousel",
    "dark linkedin carousel design",
    "linkedin carousel cover slide",
    "instagram carousel design behance",
    "instagram carousel template pinterest",
    "social media carousel design dribbble",
    "canva linkedin carousel template",
    "carousel post layout typography",
    "linkedin pdf carousel template",
    "modern carousel slide design",
)


class HarvestedCarouselItem(BaseModel):
    item_id: str
    platform: str
    query: str
    title: str = ""
    source_page_url: str = ""
    image_url: str
    local_path: Path
    width: int
    height: int
    aspect_ratio: float
    sha256: str
    file_bytes: int


class CarouselHarvestSummary(BaseModel):
    target_count: int
    total_saved: int
    platforms: dict[str, int] = Field(default_factory=dict)
    out_dir: Path
    index_path: Path


def classify_platform(image_url: str, source_page_url: str = "") -> str:
    """Infer platform label from source page or CDN host."""
    combined = f"{source_page_url} {image_url}".lower()
    if "pinimg.com" in combined or "pinterest." in combined:
        return "pinterest"
    if "behance.net" in combined:
        return "behance"
    if "dribbble.com" in combined:
        return "dribbble"
    if "postnitro.ai" in combined:
        return "postnitro"
    if "template.net" in combined:
        return "template_net"
    if "slidemodel.com" in combined:
        return "slidemodel"
    if "canva.com" in combined:
        return "canva"
    if "freepik." in combined:
        return "freepik"
    if "creativemarket." in combined:
        return "creativemarket"
    if "linkedin.com" in combined or "licdn.com" in combined:
        return "linkedin"
    host = urlparse(source_page_url or image_url).netloc.lower().lstrip("www.")
    return host.split(".")[0] if host else "web"


def is_webdesign_candidate(title: str, source_url: str = "", image_url: str = "") -> bool:
    """Return True if metadata suggests a website/UI/app mockup rather than a carousel slide."""
    haystack = f"{title} {source_url} {image_url}".lower()
    if any(term in haystack for term in WEBDESIGN_EXCLUDE_TERMS):
        return True
    if any(term in image_url.lower() for term in NON_CONTENT_URL_TERMS):
        return True
    return False


def has_carousel_signal(title: str, source_url: str = "", query: str = "") -> bool:
    """Require explicit carousel evidence in the item's own title or URL (never trust query fallback alone)."""
    haystack = f"{title} {source_url}".lower()
    if any(term in haystack for term in CAROUSEL_POSITIVE_TERMS):
        return True
    if "linkedin" in haystack and any(k in haystack for k in ("slide", "template", "post", "swipe")):
        return True
    return False


def meets_carousel_geometry(
    width: int,
    height: int,
    min_width: int = 700,
    min_height: int = 850,
    min_ratio: float = 0.60,
    max_ratio: float = 0.90,
) -> bool:
    """Accept only crisp portrait single-slide dimensions (excludes wide web pages & multi-slide vertical strips)."""
    if width < min_width or height < min_height:
        return False
    if width * height < 600_000:
        return False
    ratio = width / float(height)
    return min_ratio <= ratio <= max_ratio


def _collect_pinterest_candidates(
    queries: list[str],
    headed: bool = False,
    timeout_ms: int = 22000,
    max_scrolls_per_query: int = 10,
) -> list[dict[str, str]]:
    candidates: list[dict[str, str]] = []
    seen_urls: set[str] = set()
    with _open_chromium_context(profile_dir=None, headed=headed) as context:
        page = context.pages[0] if context.pages else context.new_page()
        for q in queries:
            search_url = f"https://www.pinterest.com/search/pins/?q={quote_plus(q)}"
            try:
                page.goto(search_url, wait_until="domcontentloaded", timeout=timeout_ms)
                try:
                    page.wait_for_selector('img[src*="i.pinimg.com"]', timeout=8000)
                except Exception:
                    pass
                for _ in range(max_scrolls_per_query):
                    rows = page.evaluate(
                        """() => Array.from(document.querySelectorAll('img[src*="i.pinimg.com"]')).map(img => {
                            let bestUrl = img.currentSrc || img.src || "";
                            if (img.srcset) {
                                const parts = img.srcset.split(',').map(part => {
                                    const toks = part.trim().split(/\\s+/);
                                    const url = toks[0] || "";
                                    const desc = toks[1] || "1x";
                                    const weight = desc.endsWith('w') ? parseInt(desc, 10) : (parseFloat(desc) || 1) * 1000;
                                    return { url, weight: Number.isFinite(weight) ? weight : 1 };
                                }).filter(c => c.url.includes('i.pinimg.com'));
                                parts.sort((a, b) => b.weight - a.weight);
                                if (parts.length) bestUrl = parts[0].url;
                            }
                            const a = img.closest('a[href*="/pin/"]');
                            return {
                                src: bestUrl,
                                alt: (a && (a.getAttribute('aria-label') || a.innerText)) || img.alt || "",
                                href: a ? a.href : "",
                                w: img.naturalWidth || 0,
                                h: img.naturalHeight || 0
                            };
                        })"""
                    )
                    for row in rows:
                        src = str(row.get("src") or "").strip()
                        w = int(row.get("w") or 0)
                        h = int(row.get("h") or 0)
                        if not src or src in seen_urls or w < 140 or h <= w:
                            continue
                        alt = str(row.get("alt") or "")
                        href = str(row.get("href") or "")
                        if is_webdesign_candidate(alt, href, src):
                            continue
                        seen_urls.add(src)
                        candidates.append(
                            {
                                "image_url": src,
                                "title": alt if alt and alt != "Pin" else q,
                                "source_page_url": href or search_url,
                                "query": q,
                                "platform": "pinterest",
                            }
                        )
                    page.evaluate("window.scrollBy(0, 1400)")
                    page.wait_for_timeout(550)
            except Exception:
                continue
    return candidates


def _collect_bing_multiplatform_candidates(
    queries: list[str],
    headed: bool = False,
    timeout_ms: int = 22000,
    max_scrolls_per_query: int = 5,
) -> list[dict[str, str]]:
    candidates: list[dict[str, str]] = []
    seen_urls: set[str] = set()
    negatives = "-website -webdesign -\"landing page\" -\"ui design\" -\"app design\" -dashboard -wireframe"
    with _open_chromium_context(profile_dir=None, headed=headed) as context:
        page = context.pages[0] if context.pages else context.new_page()
        for q in queries:
            full_q = f"{q} {negatives}"
            url = f"https://www.bing.com/images/search?q={quote_plus(full_q)}&qft=+filterui:aspect-tall"
            try:
                page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
                try:
                    page.wait_for_selector("a.iusc", timeout=8000)
                except Exception:
                    pass
                for _ in range(max_scrolls_per_query):
                    page.evaluate("window.scrollBy(0, 1500)")
                    page.wait_for_timeout(450)
                items = page.evaluate(
                    """() => Array.from(document.querySelectorAll('a.iusc')).map(a => {
                        try { return JSON.parse(a.getAttribute('m') || '{}'); } catch { return {}; }
                    }).filter(m => m.murl)"""
                )
                for it in items:
                    murl = str(it.get("murl") or "").strip()
                    title = str(it.get("t") or "").strip()
                    purl = str(it.get("purl") or "").strip()
                    if not murl or murl in seen_urls:
                        continue
                    if is_webdesign_candidate(title, purl, murl):
                        continue
                    if not has_carousel_signal(title, purl, q):
                        continue
                    seen_urls.add(murl)
                    candidates.append(
                        {
                            "image_url": murl,
                            "title": title or q,
                            "source_page_url": purl or url,
                            "query": q,
                            "platform": classify_platform(murl, purl),
                        }
                    )
            except Exception:
                continue
    return candidates


def _collect_postnitro_candidates() -> list[dict[str, str]]:
    """Collect full-resolution 1080x1350 PostNitro carousel template slides from public /templates."""
    out: list[dict[str, str]] = []
    for slug in ("design", "automate", "schedule"):
        for idx in range(1, 8):
            out.append(
                {
                    "image_url": f"https://postnitro.ai/images/templates/{slug}/page-{idx}.webp",
                    "title": f"PostNitro {slug} LinkedIn carousel slide {idx}",
                    "source_page_url": "https://postnitro.ai/templates",
                    "query": "postnitro linkedin carousel templates",
                    "platform": "postnitro",
                }
            )
    return out


def _download_single_carousel_candidate(
    cand: dict[str, str],
    min_width: int,
    min_height: int,
    min_ratio: float,
    max_ratio: float,
) -> tuple[dict[str, str], bytes, int, int, str] | None:
    raw_url = cand["image_url"]
    urls_to_try = _candidate_pinimg_urls([raw_url]) if "i.pinimg.com" in raw_url.lower() else [raw_url]
    headers = dict(DEFAULT_HEADERS)
    if cand.get("source_page_url"):
        parsed = urlparse(cand["source_page_url"])
        if parsed.scheme and parsed.netloc:
            headers["Referer"] = f"{parsed.scheme}://{parsed.netloc}/"

    with httpx.Client(timeout=20.0, headers=headers, follow_redirects=True) as client:
        for url in urls_to_try:
            try:
                resp = client.get(url)
            except Exception:
                continue
            if resp.status_code >= 400 or not resp.content:
                continue
            ctype = (resp.headers.get("content-type") or "").lower()
            if ctype and "image/" not in ctype and "octet-stream" not in ctype:
                continue
            try:
                w, h, fmt = _decode_image_dimensions(resp.content)
            except Exception:
                continue
            if not meets_carousel_geometry(
                w,
                h,
                min_width=min_width,
                min_height=min_height,
                min_ratio=min_ratio,
                max_ratio=max_ratio,
            ):
                continue
            cand_copy = dict(cand)
            cand_copy["image_url"] = url
            return cand_copy, resp.content, w, h, fmt
    return None


def harvest_linkedin_carousels(
    out_dir: Path = Path("assets/carousel_library"),
    target_count: int = 210,
    min_width: int = 700,
    min_height: int = 850,
    min_ratio: float = 0.60,
    max_ratio: float = 0.90,
    pinterest_queries: list[str] | None = None,
    multiplatform_queries: list[str] | None = None,
    headed: bool = False,
    max_workers: int = 10,
    candidate_collector: Callable[[], list[dict[str, str]]] | None = None,
) -> CarouselHarvestSummary:
    """Scrape 200+ high-res single-slide LinkedIn carousel images across Pinterest & other platforms, excluding webdesigns."""
    images_dir = out_dir / "images"
    images_dir.mkdir(parents=True, exist_ok=True)
    index_json_path = out_dir / "library_index.json"
    index_md_path = out_dir / "INDEX.md"

    existing_items: list[HarvestedCarouselItem] = []
    seen_hashes: set[str] = set()
    if index_json_path.exists():
        try:
            raw_idx = json.loads(index_json_path.read_text(encoding="utf-8"))
            for row in raw_idx.get("items", []):
                item = HarvestedCarouselItem.model_validate(row)
                keep_carousel = (
                    item.platform in {"pinterest", "postnitro"}
                    or has_carousel_signal(item.title, item.source_page_url)
                )
                if (
                    item.local_path.exists()
                    and keep_carousel
                    and not is_webdesign_candidate(item.title, item.source_page_url, item.image_url)
                ):
                    existing_items.append(item)
                    seen_hashes.add(item.sha256)
                elif item.local_path.exists():
                    item.local_path.unlink(missing_ok=True)
        except Exception:
            existing_items = []
            seen_hashes = set()

    if len(existing_items) >= target_count:
        platforms: dict[str, int] = {}
        for it in existing_items:
            platforms[it.platform] = platforms.get(it.platform, 0) + 1
        return CarouselHarvestSummary(
            target_count=target_count,
            total_saved=len(existing_items),
            platforms=platforms,
            out_dir=out_dir,
            index_path=index_json_path,
        )

    if candidate_collector is not None:
        raw_candidates = candidate_collector()
    else:
        p_cands = _collect_pinterest_candidates(
            list(pinterest_queries or DEFAULT_PINTEREST_CAROUSEL_QUERIES),
            headed=headed,
        )
        m_cands = _collect_bing_multiplatform_candidates(
            list(multiplatform_queries or DEFAULT_MULTIPLATFORM_SEARCH_QUERIES),
            headed=headed,
        )
        pn_cands = _collect_postnitro_candidates()
        # Interleave multi-platform + Pinterest + PostNitro so platforms stay diverse
        raw_candidates = []
        seen_cand_urls: set[str] = set()
        for bucket in (pn_cands, p_cands, m_cands):
            for c in bucket:
                u = upgrade_pinimg_url(c["image_url"], "originals") if "i.pinimg.com" in c["image_url"] else c["image_url"]
                if u in seen_cand_urls:
                    continue
                seen_cand_urls.add(u)
                raw_candidates.append(c)

    items = list(existing_items)
    next_num = len(items) + 1
    batch_size = max(max_workers * 3, 24)

    for start in range(0, len(raw_candidates), batch_size):
        if len(items) >= target_count:
            break
        chunk = raw_candidates[start : start + batch_size]
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            futs = [
                pool.submit(
                    _download_single_carousel_candidate,
                    c,
                    min_width,
                    min_height,
                    min_ratio,
                    max_ratio,
                )
                for c in chunk
            ]
            for fut in as_completed(futs):
                if len(items) >= target_count:
                    break
                res = fut.result()
                if res is None:
                    continue
                meta, raw_bytes, w, h, fmt = res
                digest = hashlib.sha256(raw_bytes).hexdigest()
                if digest in seen_hashes:
                    continue
                seen_hashes.add(digest)
                ext = _extension_for_image(meta["image_url"], fmt)
                plat = re.sub(r"[^a-z0-9_]", "_", meta.get("platform", "web").lower())
                fname = f"carousel_{next_num:03d}_{plat}_{digest[:10]}{ext}"
                out_file = images_dir / fname
                tmp_file = out_file.with_suffix(f"{ext}.tmp")
                tmp_file.write_bytes(raw_bytes)
                tmp_file.replace(out_file)
                items.append(
                    HarvestedCarouselItem(
                        item_id=f"carousel_{next_num:03d}",
                        platform=plat,
                        query=meta.get("query", ""),
                        title=meta.get("title", ""),
                        source_page_url=meta.get("source_page_url", ""),
                        image_url=meta["image_url"],
                        local_path=out_file,
                        width=w,
                        height=h,
                        aspect_ratio=round(w / float(h), 3),
                        sha256=digest,
                        file_bytes=len(raw_bytes),
                    )
                )
                next_num += 1

    platforms_count: dict[str, int] = {}
    for it in items:
        platforms_count[it.platform] = platforms_count.get(it.platform, 0) + 1

    index_payload = {
        "total": len(items),
        "platforms": platforms_count,
        "items": [json.loads(it.model_dump_json()) for it in items],
    }
    index_json_path.write_text(json.dumps(index_payload, indent=2), encoding="utf-8")

    md_lines = [
        f"# LinkedIn Carousel Reference Library ({len(items)} High-Res Slides)",
        "",
        "Strictly filtered for portrait LinkedIn/editorial carousels (`>= 700x850`, aspect `0.60-0.90`); webdesigns, dashboards, and app UIs excluded.",
        "",
        "## Platform Breakdown",
        "",
        "| Platform | Count |",
        "| :--- | ---: |",
    ]
    for plat_name, cnt in sorted(platforms_count.items(), key=lambda kv: (-kv[1], kv[0])):
        md_lines.append(f"| `{plat_name}` | {cnt} |")
    md_lines.extend(
        [
            "",
            "## Sample Entries (First 30)",
            "",
            "| ID | Platform | Resolution | Ratio | Title | File |",
            "| :--- | :--- | :--- | :--- | :--- | :--- |",
        ]
    )
    for it in items[:30]:
        t = it.title.replace("|", "/").replace("\n", " ")[:52]
        md_lines.append(
            f"| `{it.item_id}` | `{it.platform}` | `{it.width}x{it.height}` | `{it.aspect_ratio}` | {t} | `{it.local_path.name}` |"
        )
    index_md_path.write_text("\n".join(md_lines) + "\n", encoding="utf-8")

    return CarouselHarvestSummary(
        target_count=target_count,
        total_saved=len(items),
        platforms=platforms_count,
        out_dir=out_dir,
        index_path=index_json_path,
    )
