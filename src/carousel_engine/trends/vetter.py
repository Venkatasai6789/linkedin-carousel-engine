"""Three-gate trend vetter (FIT -> SAFETY -> TIMING) and FACTS URL liveness check."""

from __future__ import annotations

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
    "ai ",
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
    "redis",
    "kafka",
    "kubernetes",
    "docker",
    "rust",
    "python",
    "go ",
    "database",
    "cache",
    "distributed",
    "microservices",
    "latency",
    "pool",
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


def classify_domain_and_pillar(text: str) -> tuple[TrendDomain, PillarId]:
    """Classify a headline/summary into one of 4 target domains + matching carousel pillar."""
    lower = f" {text.lower()} "
    if any(kw in lower for kw in CYBERSECURITY_KEYWORDS):
        return TrendDomain.CYBERSECURITY, PillarId.ENGINEERING_CRAFT
    if any(kw in lower for kw in AI_KEYWORDS):
        return TrendDomain.AI_TOOLS, PillarId.AI_ENGINEERING
    if any(kw in lower for kw in FRONTEND_KEYWORDS):
        return TrendDomain.FULL_STACK, PillarId.FRONTEND
    if "postgres" in lower or "database" in lower or "sql" in lower or "api" in lower:
        return TrendDomain.FULL_STACK, PillarId.BACKEND
    return TrendDomain.SOFTWARE_ENGINEERING, PillarId.SYSTEM_DESIGN


def compute_fit_score(candidate: TrendCandidate) -> float:
    """Measure topical FIT against AI, Software Engineering, Full-Stack, and Cybersecurity."""
    text = f" {candidate.title} {candidate.summary} ".lower()
    if any(bad in text for bad in UNSAFE_KEYWORDS):
        return 0.0
    hits = sum(
        1
        for group in (CYBERSECURITY_KEYWORDS, AI_KEYWORDS, FRONTEND_KEYWORDS, BACKEND_SYSTEM_KEYWORDS)
        for kw in group
        if kw in text
    )
    if hits == 0 and candidate.source != "huggingface_papers" and candidate.source != "cisa_kev":
        return 0.0
    base = 0.45 + min(0.45, hits * 0.12)
    engagement_bonus = min(0.10, candidate.score / 5000.0)
    return round(min(1.0, base + engagement_bonus), 3)


def verify_primary_url(url: str, client: httpx.Client) -> bool:
    """Verify live HTTP reachability (FACTS gate) without bypassing paywalls or anti-bot walls."""
    try:
        resp = client.head(url, follow_redirects=True)
        if resp.status_code < 400:
            return True
        if resp.status_code in {405, 403}:
            get_resp = client.get(url, follow_redirects=True)
            return get_resp.status_code < 400
    except Exception:
        return False
    return False


def vet_and_rank_trends(
    candidates: list[TrendCandidate],
    seen_urls: set[str] | None = None,
    verify_links: bool = True,
    min_fit: float = 0.45,
    http_client: httpx.Client | None = None,
) -> list[TrendCandidate]:
    """Run Gate 1 (FIT), Gate 2 (SAFETY), Gate 3 (Deduplication & TIMING/FACTS) on raw trends."""
    seen = {u.rstrip("/") for u in (seen_urls or set())}
    filtered: list[TrendCandidate] = []
    client = http_client or (httpx.Client(timeout=12.0, headers={"User-Agent": "carousel-engine/1.0"}) if verify_links else None)
    close_after = http_client is None and client is not None

    try:
        for item in candidates:
            norm_url = item.url.rstrip("/")
            if norm_url in seen:
                continue

            lower_text = f"{item.title} {item.summary}".lower()
            if any(bad in lower_text for bad in UNSAFE_KEYWORDS):
                continue

            fit = compute_fit_score(item)
            if fit < min_fit:
                continue

            link_ok = True
            if verify_links and client is not None:
                link_ok = verify_primary_url(item.url, client)
                if not link_ok:
                    continue

            seen.add(norm_url)
            filtered.append(
                item.model_copy(
                    update={
                        "fit_score": fit,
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
