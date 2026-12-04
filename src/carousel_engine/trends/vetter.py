"""Three-gate trend vetter (FIT -> SAFETY -> TIMING) and FACTS URL liveness check."""

from __future__ import annotations

from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import re

from urllib.parse import urlparse

import httpx

from carousel_engine.models import PillarId, ToolMention, TrendCandidate, TrendDomain

CYBERSECURITY_KEYWORDS = (
    "cve-",
    "zero-day",
    "0-day",
    "vulnerability",
    "exploit",
    "ransomware",
    "cisa",
    "auth bypass",
    "security",
    "openssl",
    "supply-chain",
    "xss",
    "rce",
    "token rotation",
    "zero-trust",
    "oidc",
    "phishing",
)
AI_KEYWORDS = (
    "llm",
    "agent",
    "agents",
    "ai",
    "gemini",
    "claude",
    "openai",
    "anthropic",
    "diffusion",
    "flux",
    "eval",
    "benchmark",
    "rag",
    "embedding",
    "transformer",
    "reasoning",
    "mcp",
    "multimodal",
)
FRONTEND_KEYWORDS = (
    "react",
    "next.js",
    "nextjs",
    "typescript",
    "tailwind",
    "css",
    "svelte",
    "vue",
    "ssr",
    "hydration",
    "browser",
    "dom",
    "frontend",
)
UI_UX_KEYWORDS = (
    "ui/ux",
    "ui ux",
    "ux",
    "design system",
    "design systems",
    "design tokens",
    "component library",
    "ui components",
    "shadcn",
    "radix",
    "figma",
    "framer",
    "framer motion",
    "magic ui",
    "aceternity",
    "storybook",
    "daisyui",
    "chakra",
    "mantine",
    "accessibility",
    "a11y",
    "wcag",
    "micro-interaction",
    "micro-interactions",
    "typography",
    "bento grid",
    "gsap",
)
BACKEND_SYSTEM_KEYWORDS = (
    "postgres",
    "postgresql",
    "sql",
    "redis",
    "kafka",
    "kubernetes",
    "docker",
    "rust",
    "python",
    "golang",
    "database",
    "cache",
    "distributed",
    "microservices",
    "latency",
    "pool",
    "connection pooling",
    "git",
    "ci/cd",
    "compiler",
    "api",
)
UNSAFE_KEYWORDS = (
    "mass casualty",
    "tragedy",
    "disaster victims",
    "celebrity",
    "wedding",
    "fashion red carpet",
    "gossip",
    "betting",
    "casino",
    "meme coin",
    "airdrop",
    "exploit kit download",
)


def _compile_patterns(keywords: tuple[str, ...]) -> tuple[re.Pattern[str], ...]:
    patterns: list[re.Pattern[str]] = []
    for kw in keywords:
        term = kw.strip().lower()
        if term == "cve-":
            patterns.append(re.compile(r"(?:^|(?<![a-z0-9]))cve-\d+", re.IGNORECASE))
        else:
            patterns.append(
                re.compile(rf"(?:^|(?<![a-z0-9])){re.escape(term)}(?:$|(?![a-z0-9]))", re.IGNORECASE)
            )
    return tuple(patterns)


_CYBER_PATTERNS = _compile_patterns(CYBERSECURITY_KEYWORDS)
_AI_PATTERNS = _compile_patterns(AI_KEYWORDS)
_FE_PATTERNS = _compile_patterns(FRONTEND_KEYWORDS)
_UI_UX_PATTERNS = _compile_patterns(UI_UX_KEYWORDS)
_BE_PATTERNS = _compile_patterns(BACKEND_SYSTEM_KEYWORDS)
_UNSAFE_PATTERNS = _compile_patterns(UNSAFE_KEYWORDS)

KNOWN_TOOLS_CATALOG: tuple[dict[str, str], ...] = (
    {
        "match": "shadcn",
        "name": "shadcn/ui",
        "domain": "ui.shadcn.com",
        "url": "https://ui.shadcn.com",
        "category": "UI Components",
        "tagline": "Copy-paste accessible React primitives",
        "logo_cue": "minimal monochrome diagonal-slash square geometric shadcn/ui mark",
    },
    {
        "match": "radix",
        "name": "Radix UI",
        "domain": "radix-ui.com",
        "url": "https://www.radix-ui.com",
        "category": "UI Primitives",
        "tagline": "Unstyled keyboard-accessible UI primitives",
        "logo_cue": "minimal geometric circle-and-pill Radix UI vector emblem",
    },
    {
        "match": "tailwind",
        "name": "Tailwind CSS",
        "domain": "tailwindcss.com",
        "url": "https://tailwindcss.com",
        "category": "Styling & Tokens",
        "tagline": "Utility-first CSS & v4 CSS tokens",
        "logo_cue": "twin-wave cyan geometric Tailwind CSS vector icon mark",
    },
    {
        "match": "figma",
        "name": "Figma",
        "domain": "figma.com",
        "url": "https://www.figma.com",
        "category": "UI/UX Design",
        "tagline": "Collaborative UI systems & variables",
        "logo_cue": "clean five-shape Figma geometric monogram badge",
    },
    {
        "match": "framer",
        "name": "Motion / Framer",
        "domain": "motion.dev",
        "url": "https://motion.dev",
        "category": "UI Motion",
        "tagline": "Spring physics & layout transitions",
        "logo_cue": "sharp angular Motion/Framer lightning geometric icon mark",
    },
    {
        "match": "magic ui",
        "name": "Magic UI",
        "domain": "magicui.design",
        "url": "https://magicui.design",
        "category": "UI Components",
        "tagline": "Animated React landing & bento blocks",
        "logo_cue": "minimalist sparkle-prism Magic UI vector logo mark",
    },
    {
        "match": "aceternity",
        "name": "Aceternity UI",
        "domain": "ui.aceternity.com",
        "url": "https://ui.aceternity.com",
        "category": "UI Components",
        "tagline": "Interactive Tailwind & Motion showcase blocks",
        "logo_cue": "sleek minimal monogram 'A' geometric Aceternity UI icon mark",
    },
    {
        "match": "storybook",
        "name": "Storybook",
        "domain": "storybook.js.org",
        "url": "https://storybook.js.org",
        "category": "UI Workshop",
        "tagline": "Isolated component states & a11y checks",
        "logo_cue": "rounded square book-S Storybook vector logo icon",
    },
    {
        "match": "lucide",
        "name": "Lucide Icons",
        "domain": "lucide.dev",
        "url": "https://lucide.dev",
        "category": "Iconography",
        "tagline": "Crisp consistent 24px stroke icons",
        "logo_cue": "clean thin-stroke concentric prism Lucide geometric badge",
    },
    {
        "match": "v0",
        "name": "v0 by Vercel",
        "domain": "v0.app",
        "url": "https://v0.app",
        "category": "AI UI Builder",
        "tagline": "Prompt-to-React/shadcn UI generation",
        "logo_cue": "sharp geometric monochrome 'v0' typographic logo pill",
    },
    {
        "match": "cursor",
        "name": "Cursor",
        "domain": "cursor.com",
        "url": "https://cursor.com",
        "category": "AI IDE",
        "tagline": "Multi-file codebase editing & agent loops",
        "logo_cue": "isometric 3D prism cube Cursor vector icon mark",
    },
    {
        "match": "antigravity",
        "name": "Antigravity",
        "domain": "antigravity.google",
        "url": "https://antigravity.google",
        "category": "AI Agent IDE",
        "tagline": "Autonomous multi-agent engineering workspace",
        "logo_cue": "sleek minimal orbital arc 'AG' geometric vector icon mark",
    },
    {
        "match": "gemini",
        "name": "Gemini API",
        "domain": "ai.google.dev",
        "url": "https://ai.google.dev",
        "category": "AI Platform",
        "tagline": "Multimodal vision, reasoning & image generation",
        "logo_cue": "four-point rounded star Gemini geometric icon badge",
    },
    {
        "match": "playwright",
        "name": "Playwright",
        "domain": "playwright.dev",
        "url": "https://playwright.dev",
        "category": "Browser QA",
        "tagline": "Cross-browser visual & layout verification",
        "logo_cue": "minimalist dual theater masks Playwright geometric icon",
    },
    {
        "match": "pgbouncer",
        "name": "PgBouncer",
        "domain": "pgbouncer.org",
        "url": "https://www.pgbouncer.org",
        "category": "Database Proxy",
        "tagline": "Lightweight Postgres transaction connection pooling",
        "logo_cue": "minimalist blue elephant shield PgBouncer badge",
    },
    {
        "match": "postgres",
        "name": "PostgreSQL",
        "domain": "postgresql.org",
        "url": "https://www.postgresql.org",
        "category": "Database",
        "tagline": "Transactional relational storage engine",
        "logo_cue": "clean stylized geometric elephant PostgreSQL mark",
    },
    {
        "match": "supabase",
        "name": "Supabase",
        "domain": "supabase.com",
        "url": "https://supabase.com",
        "category": "Full-Stack BaaS",
        "tagline": "Managed Postgres, Auth & Edge Functions",
        "logo_cue": "sharp emerald lightning bolt Supabase geometric vector icon",
    },
    {
        "match": "redis",
        "name": "Redis",
        "domain": "redis.io",
        "url": "https://redis.io",
        "category": "In-Memory Store",
        "tagline": "Sub-ms caching, queues & rate limiting",
        "logo_cue": "stacked geometric isometric disc Redis vector badge",
    },
)


def bare_domain_from_url(url: str) -> str:
    """Extract clean bare hostname without scheme or `www.` for link-clean LinkedIn body copy."""
    parsed = urlparse((url or "").strip())
    host = (parsed.netloc or "").lower().split(":", 1)[0]
    return host[4:] if host.startswith("www.") else host


def extract_tool_mentions(
    text: str,
    url: str = "",
    explicit_tools: list[dict] | None = None,
    limit: int = 4,
) -> list[ToolMention]:
    """Identify real developer/UI-UX/AI tools with crisp logo cues and bare domains."""
    catalog_by_name = {entry["name"].lower(): entry for entry in KNOWN_TOOLS_CATALOG}
    mentions: list[ToolMention] = []
    seen_names: set[str] = set()

    for item in explicit_tools or []:
        name = str(item.get("name") or "").strip()
        if not name:
            continue
        key = name.lower()
        if key in seen_names:
            continue
        seen_names.add(key)
        cat_match = catalog_by_name.get(key)
        t_url = str(item.get("url") or (cat_match["url"] if cat_match else "")).strip()
        domain = str(item.get("domain") or (cat_match["domain"] if cat_match else "")).strip() or bare_domain_from_url(t_url)
        logo_cue = (
            str(item.get("logo_cue") or "").strip()
            or (cat_match["logo_cue"] if cat_match else "")
            or f"clean minimal vector icon badge for {name}"
        )
        mentions.append(
            ToolMention(
                name=name,
                tagline=str(item.get("tagline") or (cat_match["tagline"] if cat_match else "")).strip(),
                domain=domain,
                url=t_url,
                category=str(item.get("category") or (cat_match["category"] if cat_match else "Developer Tool")).strip(),
                logo_cue=logo_cue,
            )
        )

    lowered = f" {text or ''} ".lower()
    for entry in KNOWN_TOOLS_CATALOG:
        if len(mentions) >= limit:
            break
        token = entry["match"]
        if re.search(rf"(?<![a-z0-9]){re.escape(token)}(?![a-z0-9])", lowered):
            key = entry["name"].lower()
            if key in seen_names:
                continue
            seen_names.add(key)
            mentions.append(
                ToolMention(
                    name=entry["name"],
                    tagline=entry["tagline"],
                    domain=entry["domain"],
                    url=entry["url"],
                    category=entry["category"],
                    logo_cue=entry["logo_cue"],
                )
            )

    if not mentions and url:
        parsed = urlparse(url)
        domain = bare_domain_from_url(url)
        if domain == "github.com" and parsed.path.count("/") >= 2:
            repo_slug = "/".join(parsed.path.strip("/").split("/")[:2])
            repo_short = parsed.path.strip("/").split("/")[1]
            mentions.append(
                ToolMention(
                    name=repo_short,
                    tagline=f"Open-source repo ({repo_slug})",
                    domain=f"github.com/{repo_slug}",
                    url=url,
                    category="Open-Source Tool",
                    logo_cue=f"crisp minimal monochrome geometric app badge for '{repo_short}'",
                )
            )

    return mentions[:limit]


def _count_matches(text: str, patterns: tuple[re.Pattern[str], ...]) -> int:
    return sum(1 for pat in patterns if pat.search(text))


def classify_domain_and_pillar(text: str) -> tuple[TrendDomain, PillarId]:
    """Classify a headline/summary into one of 5 target domains + matching carousel pillar."""
    cyber_hits = _count_matches(text, _CYBER_PATTERNS)
    ai_hits = _count_matches(text, _AI_PATTERNS)
    ui_ux_hits = _count_matches(text, _UI_UX_PATTERNS)
    fe_hits = _count_matches(text, _FE_PATTERNS)
    be_hits = _count_matches(text, _BE_PATTERNS)

    scores: list[tuple[int, TrendDomain, PillarId]] = [
        (ai_hits, TrendDomain.AI_TOOLS, PillarId.AI_ENGINEERING),
        (cyber_hits, TrendDomain.CYBERSECURITY, PillarId.ENGINEERING_CRAFT),
        (ui_ux_hits, TrendDomain.UI_UX, PillarId.FRONTEND),
        (fe_hits, TrendDomain.FULL_STACK, PillarId.FRONTEND),
        (be_hits, TrendDomain.FULL_STACK, PillarId.BACKEND),
    ]
    best_hits, best_domain, best_pillar = max(scores, key=lambda item: item[0])
    if best_hits > 0:
        return best_domain, best_pillar
    return TrendDomain.SOFTWARE_ENGINEERING, PillarId.SYSTEM_DESIGN


def compute_fit_score(candidate: TrendCandidate) -> float:
    """Measure topical FIT against AI, UI/UX, Software Engineering, Full-Stack, and Cybersecurity."""
    text = f"{candidate.title} {candidate.summary}"
    if _count_matches(text, _UNSAFE_PATTERNS) > 0:
        return 0.0
    hits = (
        _count_matches(text, _CYBER_PATTERNS)
        + _count_matches(text, _AI_PATTERNS)
        + _count_matches(text, _UI_UX_PATTERNS)
        + _count_matches(text, _FE_PATTERNS)
        + _count_matches(text, _BE_PATTERNS)
    )
    if hits == 0 and candidate.source not in {"huggingface_papers", "cisa_kev"}:
        return 0.0
    base = 0.45 + min(0.45, hits * 0.12)
    engagement_bonus = min(0.10, candidate.score / 5000.0)
    return round(min(1.0, base + engagement_bonus), 3)


def parse_published_timestamp(raw: str) -> datetime | None:
    """Parse ISO-8601 or RFC-2822 timestamps into UTC datetimes when available."""
    cleaned = (raw or "").strip()
    if not cleaned:
        return None
    try:
        iso_text = cleaned[:-1] + "+00:00" if cleaned.endswith("Z") else cleaned
        dt = datetime.fromisoformat(iso_text)
        return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        pass
    try:
        dt = parsedate_to_datetime(cleaned)
        return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def verify_primary_url(url: str, client: httpx.Client) -> bool:
    """Verify live HTTP reachability (FACTS gate) using HEAD then streaming GET fallback."""
    try:
        resp = client.head(url, follow_redirects=True)
        if resp.status_code < 400:
            return True
        if resp.status_code in {400, 403, 404, 405, 406, 501}:
            with client.stream("GET", url, follow_redirects=True) as get_resp:
                return get_resp.status_code < 400
    except Exception:
        return False
    return False


def vet_and_rank_trends(
    candidates: list[TrendCandidate],
    seen_urls: set[str] | None = None,
    verify_links: bool = True,
    min_fit: float = 0.45,
    max_age_days: int | None = 30,
    http_client: httpx.Client | None = None,
) -> list[TrendCandidate]:
    """Run Gate 1 (FIT), Gate 2 (SAFETY), Gate 3 (Deduplication, TIMING & FACTS) on raw trends."""
    seen = {u.rstrip("/") for u in (seen_urls or set())}
    filtered: list[TrendCandidate] = []
    client = http_client or (
        httpx.Client(timeout=12.0, headers={"User-Agent": "carousel-engine/1.0"}) if verify_links else None
    )
    close_after = http_client is None and client is not None
    now_utc = datetime.now(timezone.utc)

    try:
        for item in candidates:
            norm_url = item.url.rstrip("/")
            if norm_url in seen:
                continue

            if _count_matches(f"{item.title} {item.summary}", _UNSAFE_PATTERNS) > 0:
                continue

            if max_age_days is not None and item.published_at:
                pub_dt = parse_published_timestamp(item.published_at)
                if pub_dt is not None:
                    age_days = (now_utc - pub_dt).total_seconds() / 86400.0
                    if age_days > max_age_days:
                        continue

            fit = compute_fit_score(item)
            if fit < min_fit:
                continue

            recency_bonus = 0.0
            pub_dt = parse_published_timestamp(item.published_at)
            if pub_dt is not None:
                age_hours = max(0.0, (now_utc - pub_dt).total_seconds() / 3600.0)
                if age_hours <= 48:
                    recency_bonus = 0.05
                elif age_hours <= 168:
                    recency_bonus = 0.02

            link_ok = True
            if verify_links and client is not None:
                link_ok = verify_primary_url(item.url, client)
                if not link_ok:
                    continue

            seen.add(norm_url)
            extracted_tools = item.tool_mentions or extract_tool_mentions(
                f"{item.title} {item.summary}",
                url=item.url,
            )
            filtered.append(
                item.model_copy(
                    update={
                        "fit_score": round(min(1.0, fit + recency_bonus), 3),
                        "safety_passed": True,
                        "link_verified": link_ok,
                        "tool_mentions": extracted_tools,
                    }
                )
            )
    finally:
        if close_after and client is not None:
            client.close()

    filtered.sort(key=lambda c: (c.fit_score, c.score), reverse=True)
    return filtered
