from datetime import date
from pathlib import Path
import re
import pytest

from carousel_engine.linkedin.planner import (
    DailyPlannedSlot,
    build_weekly_plan,
    resolve_day_slot,
)
from carousel_engine.linkedin.writer import (
    LinkedInCopyError,
    generate_linkedin_post,
)
from carousel_engine.models import (
    DaySlotKind,
    ExperimentalFormat,
    LinkedInPostDraft,
    PillarId,
    TrendCandidate,
    TrendDomain,
)


def _sample_trends() -> list[TrendCandidate]:
    return [
        TrendCandidate(
            trend_id="ai_1",
            title="Open-Weight Multimodal Tool Agents Hit 92% Pass Rate",
            url="https://huggingface.co/papers/2612.001",
            source="huggingface_papers",
            domain=TrendDomain.AI_TOOLS,
            pillar=PillarId.AI_ENGINEERING,
            summary="Multi-step sandbox evaluation improves tool reliability cleanly.",
            fit_score=0.95,
            safety_passed=True,
            link_verified=True,
        ),
        TrendCandidate(
            trend_id="sec_1",
            title="CISA Adds Reverse Proxy Auth Bypass CVE-2026-9999 to KEV",
            url="https://nvd.nist.gov/vuln/detail/CVE-2026-9999",
            source="cisa_kev",
            domain=TrendDomain.CYBERSECURITY,
            pillar=PillarId.ENGINEERING_CRAFT,
            summary="Active exploitation observed on unpatched edge gateways.",
            fit_score=0.92,
            safety_passed=True,
            link_verified=True,
        ),
        TrendCandidate(
            trend_id="fs_1",
            title="PostgreSQL 18 Native Async I/O Benchmarks Released",
            url="https://www.postgresql.org/docs/current/",
            source="hacker_news",
            domain=TrendDomain.FULL_STACK,
            pillar=PillarId.BACKEND,
            summary="Up to 2.4x faster buffered table scans under heavy read concurrency.",
            fit_score=0.90,
            safety_passed=True,
            link_verified=True,
        ),
    ]


def test_resolve_day_slot_assigns_3_rich_3_knowledge_and_sunday_rotation():
    sched = Path("config/linkedin_schedule.yaml")
    curr = Path("config/curriculum.yaml")
    trends = _sample_trends()

    mon = resolve_day_slot(date(2026, 12, 7), sched, curr, trends)  # Monday
    tue = resolve_day_slot(date(2026, 12, 8), sched, curr, trends)  # Tuesday
    wed = resolve_day_slot(date(2026, 12, 9), sched, curr, trends)  # Wednesday
    sun_w1 = resolve_day_slot(date(2026, 12, 6), sched, curr, trends)  # Sunday week 49
    sun_w2 = resolve_day_slot(date(2026, 12, 13), sched, curr, trends)  # Sunday week 50

    assert mon.slot.slot_kind == DaySlotKind.RICH_TREND
    assert mon.trend is not None and mon.trend.trend_id == "ai_1"
    assert tue.slot.slot_kind == DaySlotKind.KNOWLEDGE_CAROUSEL
    assert tue.curriculum_topic is not None
    assert wed.slot.slot_kind == DaySlotKind.RICH_TREND
    assert wed.trend is not None and wed.trend.trend_id == "sec_1"
    assert sun_w1.slot.slot_kind == DaySlotKind.EXPERIMENTAL
    assert sun_w2.experimental_format != sun_w1.experimental_format


def test_build_weekly_plan_produces_7_unique_slots():
    plan = build_weekly_plan(
        start_date=date(2026, 12, 7),
        schedule_path=Path("config/linkedin_schedule.yaml"),
        curriculum_path=Path("config/curriculum.yaml"),
        trends=_sample_trends(),
    )
    assert len(plan) == 7
    used_trends = [p.trend.trend_id for p in plan if p.trend is not None]
    assert len(used_trends) == len(set(used_trends))


def test_generate_linkedin_post_enforces_zero_body_links_mobile_hook_and_first_comment():
    slot = resolve_day_slot(
        date(2026, 12, 7),
        Path("config/linkedin_schedule.yaml"),
        Path("config/curriculum.yaml"),
        _sample_trends(),
    )
    draft = generate_linkedin_post(
        slot,
        brand_profile_path=Path("config/brand_profile.md"),
        voice_path=Path("config/voice.md"),
        offline=True,
    )
    assert isinstance(draft, LinkedInPostDraft)
    assert not re.search(r"https?://", draft.post_body)
    first_line = draft.post_body.splitlines()[0]
    assert len(first_line) <= 145
    assert "https://" in draft.first_comment
    assert 1 <= len(draft.hashtags) <= 5


def test_generate_linkedin_post_strips_body_links_from_llm_output():
    class _LeakyUrlBackend:
        def generate_post_json(self, prompt: str) -> str:
            return """```json
            {
              "hook_line": "Edge proxies just became a top outage vector.",
              "post_body": "Edge proxies just became a top outage vector.\\n\\nRead the alert at https://nvd.nist.gov/vuln/detail/CVE-2026-9999 today.\\n\\nPatch auth headers and isolate admin ports before scaling traffic.\\n\\nHow fast does your team patch zero-day CVEs?",
              "first_comment": "Primary advisory: https://nvd.nist.gov/vuln/detail/CVE-2026-9999",
              "hashtags": ["#Cybersecurity", "#DevOps", "#FullStack"]
            }
            ```"""

    slot = resolve_day_slot(
        date(2026, 12, 9),
        Path("config/linkedin_schedule.yaml"),
        Path("config/curriculum.yaml"),
        _sample_trends(),
    )
    draft = generate_linkedin_post(
        slot,
        brand_profile_path=Path("config/brand_profile.md"),
        voice_path=Path("config/voice.md"),
        backend=_LeakyUrlBackend(),
    )
    assert "https://" not in draft.post_body
    assert "https://nvd.nist.gov/vuln/detail/CVE-2026-9999" in draft.first_comment


def test_generate_linkedin_post_handles_uppercase_urls_markdown_and_short_first_word():
    import json

    class _WeirdUrlBackend:
        def generate_post_json(self, prompt: str) -> str:
            return json.dumps(
                {
                    "hook_line": "Read [advisory](HTTPS://nvd.nist.gov/vuln/detail/CVE-2026-7777.) now.",
                    "post_body": (
                        "A "
                        + ("x" * 150)
                        + "\n\nVisit HTTPS://nvd.nist.gov/vuln/detail/CVE-2026-7777. before updating dependencies today for safety."
                        + "\n\nHow do you gate critical patches?"
                    ),
                    "first_comment": "",
                    "hashtags": ["#Security", "#AppSec"],
                }
            )

    slot = resolve_day_slot(
        date(2026, 12, 9),
        Path("config/linkedin_schedule.yaml"),
        Path("config/curriculum.yaml"),
        _sample_trends(),
    )
    draft = generate_linkedin_post(
        slot,
        brand_profile_path=Path("config/brand_profile.md"),
        voice_path=Path("config/voice.md"),
        backend=_WeirdUrlBackend(),
    )
    assert "https://" not in draft.post_body.lower()
    assert "https://" not in draft.hook_line.lower()
    assert 8 <= len(draft.hook_line) <= 145
    assert "HTTPS://nvd.nist.gov/vuln/detail/CVE-2026-7777" in draft.first_comment


def test_generate_linkedin_post_loads_copywriting_skills_and_scrubs_ai_cliches():
    import json

    seen_prompts: list[str] = []

    class _RecordingBackend:
        def generate_post_json(self, prompt: str) -> str:
            seen_prompts.append(prompt)
            return json.dumps(
                {
                    "hook_line": "I'm excited to share: Postgres connection spikes hit harder than disk alerts.",
                    "post_body": (
                        "I'm excited to share: Postgres connection spikes hit harder than disk alerts.\n\n"
                        "In today's fast-paced world, let's delve into transaction pooling.\n\n"
                        "- Cap app pool sizes early\n"
                        "- Watch p95 wait queue depth\n\n"
                        "What pool size surprised you first?"
                    ),
                    "first_comment": "Docs: https://www.postgresql.org/docs/current/",
                    "hashtags": ["#PostgreSQL", "#Backend"],
                }
            )

    slot = resolve_day_slot(
        date(2026, 12, 7),
        Path("config/linkedin_schedule.yaml"),
        Path("config/curriculum.yaml"),
        _sample_trends(),
    )
    draft = generate_linkedin_post(
        slot,
        brand_profile_path=Path("config/brand_profile.md"),
        voice_path=Path("config/voice.md"),
        backend=_RecordingBackend(),
        skills_dir=Path(".agents/skills"),
    )
    assert "ACTIVATED COPY & HUMANIZER SKILLS" in seen_prompts[0]
    assert "linkedin-humanized-minimal" in seen_prompts[0]
    assert "I'm excited to share" not in draft.post_body
    assert "delve into" not in draft.post_body.lower()
    assert 2 <= len(draft.hashtags) <= 4


def test_ui_ux_curriculum_topic_includes_bare_domains_in_body_and_urls_in_comment():
    slot = resolve_day_slot(
        date(2026, 12, 8),  # Tuesday preferred ui_ux curriculum match
        Path("config/linkedin_schedule.yaml"),
        Path("config/curriculum.yaml"),
        trends=[],
        used_topics={
            "postgresql connection pooling",
            "zero-downtime database migrations",
            "streaming server components & backpressure in full-stack apps",
        },
    )
    assert slot.domain == TrendDomain.UI_UX
    assert len(slot.tool_mentions) >= 2
    draft = generate_linkedin_post(
        slot,
        brand_profile_path=Path("config/brand_profile.md"),
        voice_path=Path("config/voice.md"),
        offline=True,
    )
    assert "http://" not in draft.post_body.lower()
    assert "https://" not in draft.post_body.lower()
    assert "ui.shadcn.com" in draft.post_body
    assert "https://ui.shadcn.com" in draft.first_comment
    assert "#UIUX" in draft.hashtags or "#DesignSystems" in draft.hashtags
