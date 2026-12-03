"""Three-gate trend vetter (FIT -> SAFETY -> TIMING) and FACTS URL liveness check."""

from __future__ import annotations

from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import re

import httpx

from carousel_engine.models import PillarId, TrendCandidate, TrendDomain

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
    "ui",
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
_BE_PATTERNS = _compile_patterns(BACKEND_SYSTEM_KEYWORDS)
_UNSAFE_PATTERNS = _compile_patterns(UNSAFE_KEYWORDS)


def _count_matches(text: str, patterns: tuple[re.Pattern[str], ...]) -> int:
    return sum(1 for pat in patterns if pat.search(text))


def classify_domain_and_pillar(text: str) -> tuple[TrendDomain, PillarId]:
    """Classify a headline/summary into one of 4 target domains + matching carousel pillar."""
    cyber_hits = _count_matches(text, _CYBER_PATTERNS)
    ai_hits = _count_matches(text, _AI_PATTERNS)
    fe_hits = _count_matches(text, _FE_PATTERNS)
    be_hits = _count_matches(text, _BE_PATTERNS)

    scores: list[tuple[int, TrendDomain, PillarId]] = [
        (ai_hits, TrendDomain.AI_TOOLS, PillarId.AI_ENGINEERING),
        (cyber_hits, TrendDomain.CYBERSECURITY, PillarId.ENGINEERING_CRAFT),
        (fe_hits, TrendDomain.FULL_STACK, PillarId.FRONTEND),
        (be_hits, TrendDomain.FULL_STACK, PillarId.BACKEND),
    ]
    best_hits, best_domain, best_pillar = max(scores, key=lambda item: item[0])
    if best_hits > 0:
        return best_domain, best_pillar
    return TrendDomain.SOFTWARE_ENGINEERING, PillarId.SYSTEM_DESIGN


def compute_fit_score(candidate: TrendCandidate) -> float:
    """Measure topical FIT against AI, Software Engineering, Full-Stack, and Cybersecurity."""
    text = f"{candidate.title} {candidate.summary}"
    if _count_matches(text, _UNSAFE_PATTERNS) > 0:
        return 0.0
    hits = (
        _count_matches(text, _CYBER_PATTERNS)
        + _count_matches(text, _AI_PATTERNS)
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
            filtered.append(
                item.model_copy(
                    update={
                        "fit_score": round(min(1.0, fit + recency_bonus), 3),
                        "safety_passed": True,
                        "link_verified": link_ok,
                    }
                )
            )
    finally:
        if close_after and client is not None:
            client.close()

    filtered.sort(key=lambda c: (c.fit_score, c.score), reverse=True)
    return filtered
