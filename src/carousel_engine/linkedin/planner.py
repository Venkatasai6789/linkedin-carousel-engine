"""Seven-day LinkedIn content cadence planner aligned to Asia/Kolkata (IST)."""

from datetime import date, datetime, timedelta, timezone, tzinfo
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, Field
import yaml

from carousel_engine.models import (
    DaySlotKind,
    ExperimentalFormat,
    PillarId,
    ToolMention,
    TrendCandidate,
    TrendDomain,
    WeeklyScheduleSlot,
)
from carousel_engine.trends.vetter import extract_tool_mentions

_WEEKDAY_NAMES = (
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
    "sunday",
)


def ist_zone() -> tzinfo:
    """Return Asia/Kolkata timezone with fixed +05:30 fallback on minimal Windows images."""
    try:
        return ZoneInfo("Asia/Kolkata")
    except ZoneInfoNotFoundError:
        return timezone(timedelta(hours=5, minutes=30), name="IST")


def today_ist() -> date:
    """Return the current calendar date in Asia/Kolkata."""
    return datetime.now(ist_zone()).date()


class DailyPlannedSlot(BaseModel):
    """Resolved editorial plan for one IST publication day."""

    date_ist: str
    slot: WeeklyScheduleSlot
    topic: str
    pillar: PillarId
    domain: TrendDomain
    trend: TrendCandidate | None = None
    curriculum_topic: dict | None = None
    experimental_format: ExperimentalFormat | None = None
    source_urls: list[str] = Field(default_factory=list)
    tool_mentions: list[ToolMention] = Field(default_factory=list)


def load_schedule(schedule_path: Path) -> dict[str, WeeklyScheduleSlot]:
    """Load the 7-day cadence YAML keyed by lowercase weekday name."""
    raw = yaml.safe_load(schedule_path.read_text(encoding="utf-8")) or {}
    days_raw = raw.get("days", [])
    slots: dict[str, WeeklyScheduleSlot] = {}
    for entry in days_raw:
        slot = WeeklyScheduleSlot.model_validate(entry)
        slots[slot.day_of_week] = slot
    if len(slots) != 7:
        raise ValueError(f"Schedule {schedule_path} must define all 7 weekdays, found {sorted(slots)}")
    return slots


def load_curriculum(curriculum_path: Path) -> list[dict]:
    """Load evergreen curriculum topics for knowledge carousels and fallbacks."""
    raw = yaml.safe_load(curriculum_path.read_text(encoding="utf-8")) or {}
    topics = raw.get("topics", [])
    if not isinstance(topics, list) or not topics:
        raise ValueError(f"Curriculum {curriculum_path} must define a non-empty 'topics' list")
    return topics


def _pick_trend(
    trends: list[TrendCandidate],
    preferred_domains: list[TrendDomain],
    used_urls: set[str],
    used_topics: set[str],
) -> TrendCandidate | None:
    """Select highest-scoring unused, safety-passed trend favoring preferred domains."""
    eligible = [
        t
        for t in trends
        if t.safety_passed
        and t.url.rstrip("/") not in used_urls
        and t.title.strip().lower() not in used_topics
    ]
    if not eligible:
        return None

    domain_match = [t for t in eligible if t.domain in preferred_domains] if preferred_domains else eligible
    pool = domain_match or eligible

    def _rank_key(item: TrendCandidate) -> tuple[bool, float, float, int]:
        pref_idx = preferred_domains.index(item.domain) if item.domain in preferred_domains else 99
        return (not item.link_verified, -item.fit_score, -item.score, pref_idx)

    return min(pool, key=_rank_key)


def _pick_curriculum_topic(
    topics: list[dict],
    preferred_domains: list[TrendDomain],
    used_topics: set[str],
    target_date: date,
) -> dict:
    """Pick an unused curriculum topic preferring domain affinity order, with deterministic wrap-around."""
    unused = [item for item in topics if str(item.get("topic", "")).strip().lower() not in used_topics]
    pool = unused or topics
    domain_order = [d.value for d in preferred_domains]
    domain_values = set(domain_order)
    domain_matches = [item for item in pool if str(item.get("domain", "")).lower() in domain_values]
    candidates = sorted(
        domain_matches or pool,
        key=lambda item: (
            domain_order.index(str(item.get("domain", "")).lower())
            if str(item.get("domain", "")).lower() in domain_values
            else 99
        ),
    )
    if unused:
        return candidates[0]
    return candidates[target_date.toordinal() % len(candidates)]


def _sunday_experimental_format(slot: WeeklyScheduleSlot, target_date: date) -> ExperimentalFormat:
    """Rotate experimental Sunday formats deterministically by ISO week number."""
    rotation = slot.experimental_rotation or list(ExperimentalFormat)
    iso_year, iso_week, _ = target_date.isocalendar()
    return rotation[(iso_year * 53 + iso_week) % len(rotation)]


def _slot_from_curriculum(
    date_str: str,
    slot: WeeklyScheduleSlot,
    chosen_topic: dict,
    exp_format: ExperimentalFormat | None = None,
) -> DailyPlannedSlot:
    ref = str(chosen_topic.get("reference_source", "")).strip()
    raw_tools = chosen_topic.get("tools") if isinstance(chosen_topic.get("tools"), list) else None
    tools = extract_tool_mentions(
        f"{chosen_topic.get('topic', '')} {chosen_topic.get('hook', '')}",
        url=ref,
        explicit_tools=raw_tools,
    )
    urls = list(dict.fromkeys(([ref] if ref else []) + [t.url for t in tools if t.url]))
    return DailyPlannedSlot(
        date_ist=date_str,
        slot=slot,
        topic=str(chosen_topic["topic"]),
        pillar=PillarId(chosen_topic["pillar"]),
        domain=TrendDomain(chosen_topic["domain"]),
        curriculum_topic=chosen_topic,
        experimental_format=exp_format,
        source_urls=urls,
        tool_mentions=tools,
    )


def _resolve_trend_or_curriculum(
    date_str: str,
    target_date: date,
    slot: WeeklyScheduleSlot,
    trends: list[TrendCandidate],
    curriculum: list[dict],
    blocked_urls: set[str],
    blocked_topics: set[str],
    exp_format: ExperimentalFormat | None = None,
) -> DailyPlannedSlot:
    chosen = _pick_trend(trends, slot.preferred_domains, blocked_urls, blocked_topics)
    if chosen is not None:
        tools = chosen.tool_mentions or extract_tool_mentions(f"{chosen.title} {chosen.summary}", url=chosen.url)
        urls = list(dict.fromkeys([chosen.url, *(t.url for t in tools if t.url)]))
        return DailyPlannedSlot(
            date_ist=date_str,
            slot=slot,
            topic=chosen.title,
            pillar=chosen.pillar,
            domain=chosen.domain,
            trend=chosen,
            experimental_format=exp_format,
            source_urls=urls,
            tool_mentions=tools,
        )
    fallback = _pick_curriculum_topic(curriculum, slot.preferred_domains, blocked_topics, target_date)
    return _slot_from_curriculum(date_str, slot, fallback, exp_format=exp_format)


def resolve_day_slot(
    target_date: date,
    schedule_path: Path,
    curriculum_path: Path,
    trends: list[TrendCandidate],
    used_urls: set[str] | None = None,
    used_topics: set[str] | None = None,
) -> DailyPlannedSlot:
    """Resolve one day's topic, trend/curriculum anchor, and experimental format."""
    slots = load_schedule(schedule_path)
    curriculum = load_curriculum(curriculum_path)

    weekday_name = _WEEKDAY_NAMES[target_date.weekday()]
    slot = slots[weekday_name]
    blocked_urls = {u.rstrip("/") for u in (used_urls or set()) if u.strip()}
    blocked_topics = {item.strip().lower() for item in (used_topics or set()) if item.strip()}
    date_str = target_date.isoformat()

    if slot.slot_kind == DaySlotKind.KNOWLEDGE_CAROUSEL:
        chosen_topic = _pick_curriculum_topic(curriculum, slot.preferred_domains, blocked_topics, target_date)
        return _slot_from_curriculum(date_str, slot, chosen_topic)

    exp_format = (
        _sunday_experimental_format(slot, target_date)
        if slot.slot_kind == DaySlotKind.EXPERIMENTAL
        else None
    )
    return _resolve_trend_or_curriculum(
        date_str=date_str,
        target_date=target_date,
        slot=slot,
        trends=trends,
        curriculum=curriculum,
        blocked_urls=blocked_urls,
        blocked_topics=blocked_topics,
        exp_format=exp_format,
    )


def build_weekly_plan(
    start_date: date,
    schedule_path: Path,
    curriculum_path: Path,
    trends: list[TrendCandidate],
    used_urls: set[str] | None = None,
    used_topics: set[str] | None = None,
) -> list[DailyPlannedSlot]:
    """Generate a 7-day non-repeating content plan starting at `start_date`."""
    tracked_urls = {u.rstrip("/") for u in (used_urls or set()) if u.strip()}
    tracked_topics = {item.strip().lower() for item in (used_topics or set()) if item.strip()}
    plan: list[DailyPlannedSlot] = []

    for offset in range(7):
        day = start_date + timedelta(days=offset)
        planned = resolve_day_slot(
            target_date=day,
            schedule_path=schedule_path,
            curriculum_path=curriculum_path,
            trends=trends,
            used_urls=tracked_urls,
            used_topics=tracked_topics,
        )
        plan.append(planned)
        tracked_topics.add(planned.topic.strip().lower())
        tracked_urls.update(u.rstrip("/") for u in planned.source_urls)
        if planned.trend is not None:
            tracked_urls.add(planned.trend.url.rstrip("/"))

    return plan
