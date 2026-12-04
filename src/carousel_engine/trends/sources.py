"""Resilient live collector across Dev, AI, Full-Stack SWE & Cybersecurity public feeds."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import html as html_lib
import re
from xml.etree import ElementTree as ET

import httpx
from pydantic import ValidationError

from carousel_engine.models import PillarId, TrendCandidate, TrendDomain
from carousel_engine.trends.vetter import classify_domain_and_pillar, extract_tool_mentions

DEFAULT_HEADERS = {"User-Agent": "linkedin-carousel-engine/1.0 (+public-feed-reader)"}
DEFAULT_RSS_FEEDS: tuple[tuple[str, str, TrendDomain | None], ...] = (
    ("the_hacker_news", "https://feeds.feedburner.com/TheHackersNews", TrendDomain.CYBERSECURITY),
    ("bleeping_computer", "https://www.bleepingcomputer.com/feed/", TrendDomain.CYBERSECURITY),
    ("cloudflare_blog", "https://blog.cloudflare.com/rss/", TrendDomain.FULL_STACK),
    ("arxiv_ai", "https://rss.arxiv.org/rss/cs.AI", TrendDomain.AI_TOOLS),
    ("techcrunch_ai", "https://techcrunch.com/category/artificial-intelligence/feed/", TrendDomain.AI_TOOLS),
    ("smashing_mag", "https://www.smashingmagazine.com/feed/", TrendDomain.UI_UX),
    ("codrops", "https://tympanus.net/codrops/feed/", TrendDomain.UI_UX),
)
TAG_RE = re.compile(r"<[^>]+>")


class TrendScrapingError(RuntimeError):
    """Raised when every configured trend source fails and zero candidates are gathered."""


def _clean_text(raw: str, max_len: int = 280) -> str:
    stripped = TAG_RE.sub(" ", html_lib.unescape(raw or ""))
    collapsed = re.sub(r"\s+", " ", stripped).strip()
    return collapsed[:max_len]


def _safe_candidate(**kwargs) -> TrendCandidate | None:
    try:
        return TrendCandidate(**kwargs)
    except ValidationError:
        return None


def fetch_hacker_news_trends(client: httpx.Client, limit: int = 8) -> list[TrendCandidate]:
    resp = client.get("https://hacker-news.firebaseio.com/v0/topstories.json")
    resp.raise_for_status()
    story_ids = (resp.json() or [])[: max(limit * 2, limit)]
    out: list[TrendCandidate] = []
    for sid in story_ids:
        if len(out) >= limit:
            break
        item_resp = client.get(f"https://hacker-news.firebaseio.com/v0/item/{sid}.json")
        if item_resp.status_code >= 400:
            continue
        item = item_resp.json() or {}
        url = str(item.get("url") or "").strip()
        title = str(item.get("title") or "").strip()
        if not url.startswith(("http://", "https://")) or len(title) < 4 or len(url) < 10:
            continue
        domain, pillar = classify_domain_and_pillar(title)
        ts = item.get("time")
        pub_iso = datetime.fromtimestamp(ts, tz=timezone.utc).isoformat() if isinstance(ts, (int, float)) else ""
        cand = _safe_candidate(
            trend_id=f"hn_{sid}",
            title=title,
            url=url,
            source="hacker_news",
            domain=domain,
            pillar=pillar,
            summary=f"Hacker News discussion ({item.get('score', 0)} points).",
            published_at=pub_iso,
            score=float(item.get("score") or 0),
        )
        if cand is not None:
            out.append(cand)
    return out


def fetch_huggingface_papers(client: httpx.Client, limit: int = 6) -> list[TrendCandidate]:
    resp = client.get("https://huggingface.co/api/daily_papers")
    resp.raise_for_status()
    raw_rows = resp.json()
    if not isinstance(raw_rows, list):
        return []
    out: list[TrendCandidate] = []
    for row in raw_rows[:limit]:
        if not isinstance(row, dict):
            continue
        paper = row.get("paper") if isinstance(row.get("paper"), dict) else row
        pid = str(paper.get("id") or "").strip()
        title = str(paper.get("title") or "").strip()
        if not pid or len(title) < 4:
            continue
        cand = _safe_candidate(
            trend_id=f"hf_{pid}",
            title=title,
            url=f"https://huggingface.co/papers/{pid}",
            source="huggingface_papers",
            domain=TrendDomain.AI_TOOLS,
            pillar=PillarId.AI_ENGINEERING,
            summary=_clean_text(str(paper.get("summary") or "")),
            published_at=str(paper.get("publishedAt") or ""),
            score=float(paper.get("upvotes") or 50),
        )
        if cand is not None:
            out.append(cand)
    return out


def fetch_github_trending_repos(client: httpx.Client, limit: int = 6) -> list[TrendCandidate]:
    since = (datetime.now(timezone.utc) - timedelta(days=7)).strftime("%Y-%m-%d")
    resp = client.get(
        "https://api.github.com/search/repositories",
        params={"q": f"created:>={since} stars:>50", "sort": "stars", "order": "desc", "per_page": limit},
    )
    resp.raise_for_status()
    payload = resp.json()
    items = payload.get("items") if isinstance(payload, dict) else []
    out: list[TrendCandidate] = []
    for repo in (items or [])[:limit]:
        name = str(repo.get("full_name") or "").strip()
        url = str(repo.get("html_url") or "").strip()
        desc = _clean_text(str(repo.get("description") or ""))
        if not name or len(url) < 10:
            continue
        domain, pillar = classify_domain_and_pillar(f"{name} {desc}")
        cand = _safe_candidate(
            trend_id=f"gh_{repo.get('id', name)}",
            title=f"{name}: {desc or 'Trending open-source developer repository'}",
            url=url,
            source="github_trending",
            domain=domain,
            pillar=pillar,
            summary=desc,
            published_at=str(repo.get("created_at") or ""),
            score=float(repo.get("stargazers_count") or 0),
        )
        if cand is not None:
            out.append(cand)
    return out


def fetch_github_uiux_and_tool_repos(client: httpx.Client, limit: int = 5) -> list[TrendCandidate]:
    """Fetch trending UI/UX component libraries, design systems, and developer/AI tool repos."""
    since = (datetime.now(timezone.utc) - timedelta(days=30)).strftime("%Y-%m-%d")
    resp = client.get(
        "https://api.github.com/search/repositories",
        params={
            "q": f"(topic:ui-components OR topic:design-system OR topic:shadcn OR topic:ai-tools) pushed:>={since} stars:>200",
            "sort": "stars",
            "order": "desc",
            "per_page": limit,
        },
    )
    resp.raise_for_status()
    payload = resp.json()
    items = payload.get("items") if isinstance(payload, dict) else []
    out: list[TrendCandidate] = []
    for repo in (items or [])[:limit]:
        name = str(repo.get("full_name") or "").strip()
        url = str(repo.get("html_url") or "").strip()
        desc = _clean_text(str(repo.get("description") or ""))
        if not name or len(url) < 10:
            continue
        domain, pillar = classify_domain_and_pillar(f"{name} {desc} ui/ux component library")
        tools = extract_tool_mentions(f"{name} {desc}", url=url)
        cand = _safe_candidate(
            trend_id=f"gh_uiux_{repo.get('id', name)}",
            title=f"{name}: {desc or 'Trending UI/UX & developer tool repository'}",
            url=url,
            source="github_uiux_tools",
            domain=domain,
            pillar=pillar,
            summary=desc,
            published_at=str(repo.get("pushed_at") or repo.get("created_at") or ""),
            score=float(repo.get("stargazers_count") or 0),
            tool_mentions=tools,
        )
        if cand is not None:
            out.append(cand)
    return out


def fetch_dev_to_trends(client: httpx.Client, limit: int = 6) -> list[TrendCandidate]:
    resp = client.get("https://dev.to/api/articles", params={"top": 3, "per_page": limit})
    resp.raise_for_status()
    raw_arts = resp.json()
    if not isinstance(raw_arts, list):
        return []
    out: list[TrendCandidate] = []
    for art in raw_arts[:limit]:
        if not isinstance(art, dict):
            continue
        title = str(art.get("title") or "").strip()
        url = str(art.get("url") or "").strip()
        if len(title) < 4 or len(url) < 10:
            continue
        desc = _clean_text(str(art.get("description") or ""))
        domain, pillar = classify_domain_and_pillar(f"{title} {desc}")
        cand = _safe_candidate(
            trend_id=f"devto_{art.get('id', title[:12])}",
            title=title,
            url=url,
            source="dev_to",
            domain=domain,
            pillar=pillar,
            summary=desc,
            published_at=str(art.get("published_at") or ""),
            score=float(art.get("positive_reactions_count") or 0),
        )
        if cand is not None:
            out.append(cand)
    return out


def fetch_cisa_kev_trends(client: httpx.Client, limit: int = 5) -> list[TrendCandidate]:
    resp = client.get("https://www.cisa.gov/sites/default/files/feeds/known_exploited_vulnerabilities.json")
    resp.raise_for_status()
    raw_vulns = resp.json().get("vulnerabilities") or []
    vulns = sorted(
        (v for v in raw_vulns if isinstance(v, dict)),
        key=lambda v: str(v.get("dateAdded") or ""),
        reverse=True,
    )[:limit]
    out: list[TrendCandidate] = []
    for v in vulns:
        cve = str(v.get("cveID") or "").strip()
        vendor = str(v.get("vendorProject") or "").strip()
        product = str(v.get("product") or "").strip()
        vname = str(v.get("vulnerabilityName") or "").strip()
        if not cve:
            continue
        summary = _clean_text(str(v.get("shortDescription") or ""))
        cand = _safe_candidate(
            trend_id=f"cisa_{cve}",
            title=f"CISA KEV {cve} ({vendor} {product}): {vname}",
            url=f"https://nvd.nist.gov/vuln/detail/{cve}",
            source="cisa_kev",
            domain=TrendDomain.CYBERSECURITY,
            pillar=PillarId.ENGINEERING_CRAFT,
            summary=summary,
            published_at=str(v.get("dateAdded") or ""),
            score=220.0,
        )
        if cand is not None:
            out.append(cand)
    return out


def _extract_atom_link(node: ET.Element) -> str:
    links = node.findall("{http://www.w3.org/2005/Atom}link")
    for link_el in links:
        if (link_el.attrib.get("rel") or "alternate").lower() == "alternate":
            href = str(link_el.attrib.get("href") or "").strip()
            if href:
                return href
    for link_el in links:
        href = str(link_el.attrib.get("href") or "").strip()
        if href:
            return href
    return ""


def fetch_rss_trends(
    client: httpx.Client,
    source_name: str,
    feed_url: str,
    forced_domain: TrendDomain | None = None,
    limit: int = 5,
) -> list[TrendCandidate]:
    resp = client.get(feed_url, follow_redirects=True)
    resp.raise_for_status()
    root = ET.fromstring(resp.content)
    items = (
        root.findall(".//item")
        or root.findall(".//{http://purl.org/rss/1.0/}item")
        or root.findall(".//{http://www.w3.org/2005/Atom}entry")
    )
    out: list[TrendCandidate] = []
    for idx, node in enumerate(items[:limit]):
        title = _clean_text(
            node.findtext("title")
            or node.findtext("{http://purl.org/rss/1.0/}title")
            or node.findtext("{http://www.w3.org/2005/Atom}title")
            or "",
            max_len=180,
        )
        link = (
            node.findtext("link")
            or node.findtext("{http://purl.org/rss/1.0/}link")
            or _extract_atom_link(node)
        ).strip()
        desc = _clean_text(
            node.findtext("description")
            or node.findtext("{http://purl.org/rss/1.0/}description")
            or node.findtext("{http://www.w3.org/2005/Atom}summary")
            or ""
        )
        pub = (
            node.findtext("pubDate")
            or node.findtext("{http://purl.org/dc/elements/1.1/}date")
            or node.findtext("{http://www.w3.org/2005/Atom}updated")
            or node.findtext("{http://www.w3.org/2005/Atom}published")
            or ""
        ).strip()
        if len(title) < 4 or len(link) < 10 or not link.startswith(("http://", "https://")):
            continue
        domain, pillar = classify_domain_and_pillar(f"{title} {desc}")
        if forced_domain is not None:
            domain = forced_domain
            if forced_domain == TrendDomain.CYBERSECURITY:
                pillar = PillarId.ENGINEERING_CRAFT
            elif forced_domain == TrendDomain.AI_TOOLS:
                pillar = PillarId.AI_ENGINEERING
            elif forced_domain == TrendDomain.UI_UX:
                pillar = PillarId.FRONTEND
        cand = _safe_candidate(
            trend_id=f"{source_name}_{idx}_{abs(hash(link)) % 100000}",
            title=title,
            url=link,
            source=source_name,
            domain=domain,
            pillar=pillar,
            summary=desc,
            published_at=pub,
            score=100.0 - idx * 5,
            tool_mentions=extract_tool_mentions(f"{title} {desc}", url=link),
        )
        if cand is not None:
            out.append(cand)
    return out


def fetch_all_trends(
    max_per_source: int = 6,
    http_client: httpx.Client | None = None,
) -> list[TrendCandidate]:
    """Collect public tech/AI/cybersecurity news & trends with per-source fault isolation."""
    client = http_client or httpx.Client(timeout=15.0, headers=DEFAULT_HEADERS, follow_redirects=True)
    close_after = http_client is None
    collected: list[TrendCandidate] = []

    collectors = [
        lambda: fetch_hacker_news_trends(client, limit=max_per_source),
        lambda: fetch_huggingface_papers(client, limit=max_per_source),
        lambda: fetch_github_trending_repos(client, limit=max_per_source),
        lambda: fetch_github_uiux_and_tool_repos(client, limit=max_per_source),
        lambda: fetch_dev_to_trends(client, limit=max_per_source),
        lambda: fetch_cisa_kev_trends(client, limit=max_per_source),
    ]
    for source_name, feed_url, forced_domain in DEFAULT_RSS_FEEDS:
        collectors.append(
            lambda sn=source_name, fu=feed_url, fd=forced_domain: fetch_rss_trends(
                client,
                source_name=sn,
                feed_url=fu,
                forced_domain=fd,
                limit=max_per_source,
            )
        )

    try:
        for collector in collectors:
            try:
                collected.extend(collector())
            except Exception:
                continue
    finally:
        if close_after:
            client.close()

    if not collected:
        raise TrendScrapingError("All public trend sources failed or returned empty feeds.")
    return collected
