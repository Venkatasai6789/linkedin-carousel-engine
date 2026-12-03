from pathlib import Path
from pydantic import ValidationError
import pytest
import yaml

from carousel_engine.models import (
    DaySlotKind,
    ExperimentalFormat,
    LinkedInPostDraft,
    PillarId,
    PublishRecord,
    PublishResult,
    TrendCandidate,
    TrendDomain,
    WeeklyScheduleSlot,
)


def test_trend_candidate_validates_url_and_domain():
    c = TrendCandidate(
        trend_id="hn_42001",
        title="Postgres 18 AIO improves async I/O throughput",
        url="https://www.postgresql.org/about/news/postgres-18/",
        source="hacker_news",
        domain=TrendDomain.FULL_STACK,
        pillar=PillarId.BACKEND,
        summary="Asynchronous I/O cuts read latency under concurrency.",
        score=245.0,
    )
    assert c.domain == TrendDomain.FULL_STACK

    with pytest.raises(ValidationError):
        TrendCandidate(
            trend_id="bad",
            title="Bad URL",
            url="not-a-url",
            source="hacker_news",
            domain=TrendDomain.AI_TOOLS,
            pillar=PillarId.AI_ENGINEERING,
        )


def test_linkedin_post_draft_blocks_urls_in_body_and_oversized_hooks():
    valid = LinkedInPostDraft(
        date_ist="2026-12-04",
        slot_kind=DaySlotKind.RICH_TREND,
        topic="Postgres 18 Async I/O",
        hook_line="Most database stalls aren't CPU limits.",
        post_body=(
            "Most database stalls aren't CPU limits.\n\n"
            "Waiting synchronously on storage queues locks worker threads under burst traffic.\n\n"
            "Batching I/O readiness fixes tail latency before scaling hardware.\n\n"
            "What tail-latency bottleneck surprised your team this quarter?"
        ),
        first_comment="Primary release notes & benchmarks: https://www.postgresql.org/about/news/postgres-18/",
        source_urls=["https://www.postgresql.org/about/news/postgres-18/"],
        hashtags=["#SoftwareEngineering", "#PostgreSQL", "#Backend"],
    )
    assert valid.slot_kind == DaySlotKind.RICH_TREND

    with pytest.raises(ValidationError):
        LinkedInPostDraft(
            date_ist="2026-12-04",
            slot_kind=DaySlotKind.RICH_TREND,
            topic="Bad link in body",
            hook_line="Short hook",
            post_body=(
                "Short hook\n\nCheck out https://evil-suppressor.example.com inside the main post body "
                "which hurts LinkedIn feed distribution according to our growth skill."
            ),
            source_urls=["https://evil-suppressor.example.com"],
        )

    with pytest.raises(ValidationError):
        LinkedInPostDraft(
            date_ist="2026-12-04",
            slot_kind=DaySlotKind.RICH_TREND,
            topic="Huge hook",
            hook_line="X" * 160,
            post_body=("X" * 160) + "\n\nMore explanation text that crosses the minimum body length cleanly.",
        )


def test_schedule_config_has_exact_3_rich_3_knowledge_1_experimental_sunday():
    cfg_path = Path("config/linkedin_schedule.yaml")
    assert cfg_path.exists()
    data = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    assert data["timezone"] == "Asia/Kolkata"
    slots = [WeeklyScheduleSlot.model_validate(s) for s in data["days"]]
    assert len(slots) == 7
    counts = {k: sum(1 for s in slots if s.slot_kind == k) for k in DaySlotKind}
    assert counts[DaySlotKind.RICH_TREND] == 3
    assert counts[DaySlotKind.KNOWLEDGE_CAROUSEL] == 3
    assert counts[DaySlotKind.EXPERIMENTAL] == 1
    sunday = next(s for s in slots if s.day_of_week == "sunday")
    assert sunday.slot_kind == DaySlotKind.EXPERIMENTAL
    assert sunday.experimental_rotation == [
        ExperimentalFormat.TOOL_SHOWDOWN,
        ExperimentalFormat.TEARDOWN_CASE_STUDY,
        ExperimentalFormat.CONTRARIAN_TAKE,
    ]
