import httpx
import pytest
import respx

from carousel_engine.models import PillarId, TrendCandidate, TrendDomain
from carousel_engine.trends.sources import (
    TrendScrapingError,
    fetch_all_trends,
    fetch_cisa_kev_trends,
    fetch_github_trending_repos,
    fetch_hacker_news_trends,
    fetch_huggingface_papers,
    fetch_rss_trends,
)
from carousel_engine.trends.vetter import (
    classify_domain_and_pillar,
    extract_tool_mentions,
    vet_and_rank_trends,
)


@respx.mock
def test_fetch_hacker_news_github_hf_cisa_and_rss_tolerate_partial_failures():
    # HN mocks
    respx.get("https://hacker-news.firebaseio.com/v0/topstories.json").mock(
        return_value=httpx.Response(200, json=[101, 102])
    )
    respx.get("https://hacker-news.firebaseio.com/v0/item/101.json").mock(
        return_value=httpx.Response(
            200,
            json={
                "id": 101,
                "title": "Show HN: Faster Postgres Query Planner & Connection Pooler",
                "url": "https://example.org/postgres-pool",
                "score": 320,
                "time": 1796300000,
            },
        )
    )
    respx.get("https://hacker-news.firebaseio.com/v0/item/102.json").mock(
        return_value=httpx.Response(500)
    )

    # Hugging Face mock
    respx.get("https://huggingface.co/api/daily_papers").mock(
        return_value=httpx.Response(
            200,
            json=[
                {
                    "paper": {
                        "id": "2612.00123",
                        "title": "Reliable Tool Use in Autonomous Coding Agents",
                        "summary": "Benchmarking multi-step tool verification in agents.",
                        "upvotes": 88,
                    }
                }
            ],
        )
    )

    # GitHub Search failing cleanly -> isolated!
    respx.get("https://api.github.com/search/repositories").mock(
        return_value=httpx.Response(403, json={"message": "rate limit"})
    )

    # Dev.to mock
    respx.get("https://dev.to/api/articles").mock(
        return_value=httpx.Response(
            200,
            json=[
                {
                    "id": 9001,
                    "title": "Next.js 16 Streaming SSR Patterns for Real-Time Apps",
                    "url": "https://dev.to/example/nextjs-streaming",
                    "description": "Production React streaming notes.",
                    "positive_reactions_count": 140,
                    "published_at": "2026-12-03T10:00:00Z",
                }
            ],
        )
    )

    # CISA KEV mock
    respx.get("https://www.cisa.gov/sites/default/files/feeds/known_exploited_vulnerabilities.json").mock(
        return_value=httpx.Response(
            200,
            json={
                "vulnerabilities": [
                    {
                        "cveID": "CVE-2026-9999",
                        "vendorProject": "Nginx",
                        "product": "HTTP Proxy",
                        "vulnerabilityName": "Critical Auth Bypass in HTTP Proxy",
                        "shortDescription": "Remote authentication bypass actively exploited.",
                        "dateAdded": "2026-12-03",
                    }
                ]
            },
        )
    )

    # RSS mocks (one healthy, one 503)
    rss_xml = """<?xml version="1.0" encoding="UTF-8" ?>
    <rss version="2.0"><channel><title>The Hacker News</title>
    <item>
      <title>Zero-Trust CI/CD Token Rotation Standard Released</title>
      <link>https://thehackernews.com/2026/12/token-rotation.html</link>
      <description>Short-lived OIDC workloads cut pipeline compromise.</description>
      <pubDate>Thu, 03 Dec 2026 09:00:00 GMT</pubDate>
    </item>
    </channel></rss>"""
    respx.get("https://feeds.feedburner.com/TheHackersNews").mock(
        return_value=httpx.Response(200, text=rss_xml)
    )
    respx.get("https://www.bleepingcomputer.com/feed/").mock(return_value=httpx.Response(503))
    respx.get("https://blog.cloudflare.com/rss/").mock(return_value=httpx.Response(503))
    respx.get("https://rss.arxiv.org/rss/cs.AI").mock(return_value=httpx.Response(503))
    respx.get("https://techcrunch.com/category/artificial-intelligence/feed/").mock(return_value=httpx.Response(503))
    respx.get("https://www.smashingmagazine.com/feed/").mock(return_value=httpx.Response(503))
    respx.get("https://tympanus.net/codrops/feed/").mock(return_value=httpx.Response(503))

    items = fetch_all_trends(max_per_source=5)
    sources_seen = {item.source for item in items}
    assert "hacker_news" in sources_seen
    assert "huggingface_papers" in sources_seen
    assert "dev_to" in sources_seen
    assert "cisa_kev" in sources_seen
    assert any(item.domain == TrendDomain.CYBERSECURITY for item in items)


@respx.mock
def test_vet_and_rank_trends_filters_unsafe_offtopic_seen_and_dead_links():
    respx.head("https://valid.example.org/ai-agent").mock(return_value=httpx.Response(200))
    respx.head("https://dead.example.org/404").mock(return_value=httpx.Response(404))
    respx.get("https://dead.example.org/404").mock(return_value=httpx.Response(404))

    raw = [
        TrendCandidate(
            trend_id="ok_ai",
            title="New Open-Source AI Coding Agent Eval Harness Released",
            url="https://valid.example.org/ai-agent",
            source="hacker_news",
            domain=TrendDomain.AI_TOOLS,
            pillar=PillarId.AI_ENGINEERING,
            summary="Deterministic coding evals for local tools.",
            score=400.0,
        ),
        TrendCandidate(
            trend_id="unsafe_item",
            title="Tragedy mass casualty war disaster breaking news",
            url="https://valid.example.org/ai-agent",
            source="rss",
            domain=TrendDomain.SOFTWARE_ENGINEERING,
            pillar=PillarId.ENGINEERING_CRAFT,
            score=999.0,
        ),
        TrendCandidate(
            trend_id="offtopic",
            title="Celebrity wedding fashion red carpet highlights",
            url="https://valid.example.org/ai-agent",
            source="rss",
            domain=TrendDomain.FULL_STACK,
            pillar=PillarId.FRONTEND,
            score=500.0,
        ),
        TrendCandidate(
            trend_id="dead_link",
            title="Kubernetes autoscaling deep dive with benchmarks",
            url="https://dead.example.org/404",
            source="dev_to",
            domain=TrendDomain.SOFTWARE_ENGINEERING,
            pillar=PillarId.SYSTEM_DESIGN,
            score=300.0,
        ),
        TrendCandidate(
            trend_id="seen_already",
            title="PostgreSQL 18 query tuning",
            url="https://already-posted.example.org/pg",
            source="hacker_news",
            domain=TrendDomain.FULL_STACK,
            pillar=PillarId.BACKEND,
            score=350.0,
        ),
    ]

    vetted = vet_and_rank_trends(
        raw,
        seen_urls={"https://already-posted.example.org/pg"},
        verify_links=True,
    )
    assert [c.trend_id for c in vetted] == ["ok_ai"]
    assert vetted[0].link_verified is True


def test_classify_domain_and_pillar_routes_cybersec_ai_fullstack_and_swe():
    d1, p1 = classify_domain_and_pillar("Critical CISA zero-day CVE vulnerability patch in OpenSSL")
    assert d1 == TrendDomain.CYBERSECURITY
    d2, p2 = classify_domain_and_pillar("LLM multi-agent coding evaluation with Gemini")
    assert (d2, p2) == (TrendDomain.AI_TOOLS, PillarId.AI_ENGINEERING)
    d3, p3 = classify_domain_and_pillar("React Server Components streaming hydration performance")
    assert (d3, p3) == (TrendDomain.FULL_STACK, PillarId.FRONTEND)
    # Boundary regression: "open-source" must NOT trigger "rce" -> cybersecurity
    d4, p4 = classify_domain_and_pillar("New open-source Postgres migration tool with clean API")
    assert (d4, p4) == (TrendDomain.FULL_STACK, PillarId.BACKEND)
    d5, p5 = classify_domain_and_pillar("UI/UX design system patterns with shadcn and Figma tokens")
    assert (d5, p5) == (TrendDomain.UI_UX, PillarId.FRONTEND)

    tools = extract_tool_mentions("UI/UX stack with shadcn/ui, Radix UI, and Tailwind CSS for clean apps")
    names = [t.name for t in tools]
    assert "shadcn/ui" in names and "Radix UI" in names
    assert any(t.domain == "ui.shadcn.com" and "logo" in t.logo_cue.lower() or "mark" in t.logo_cue.lower() for t in tools)


@respx.mock
def test_cisa_kev_sorts_by_newest_date_added_and_timing_drops_stale():
    respx.get("https://www.cisa.gov/sites/default/files/feeds/known_exploited_vulnerabilities.json").mock(
        return_value=httpx.Response(
            200,
            json={
                "vulnerabilities": [
                    {
                        "cveID": "CVE-2026-8888",
                        "vendorProject": "Acme",
                        "product": "Gateway",
                        "vulnerabilityName": "Recent Gateway Auth Bypass",
                        "shortDescription": "Actively exploited in edge gateways.",
                        "dateAdded": "2026-12-03",
                    },
                    {
                        "cveID": "CVE-2021-1111",
                        "vendorProject": "OldVendor",
                        "product": "Legacy",
                        "vulnerabilityName": "Old 2021 Vulnerability",
                        "shortDescription": "Old advisory.",
                        "dateAdded": "2021-11-03",
                    },
                ]
            },
        )
    )
    items = fetch_cisa_kev_trends(httpx.Client(), limit=2)
    assert [i.trend_id for i in items] == ["cisa_CVE-2026-8888", "cisa_CVE-2021-1111"]

    vetted = vet_and_rank_trends(items, verify_links=False, max_age_days=30)
    assert [v.trend_id for v in vetted] == ["cisa_CVE-2026-8888"]
