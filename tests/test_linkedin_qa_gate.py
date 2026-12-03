from pathlib import Path
from PIL import Image
import httpx
import pytest
import respx

from carousel_engine.linkedin.qa_gate import (
    DuplicateDayPublishError,
    PublishGateError,
    load_publish_history,
    record_published_post,
    verify_publish_readiness,
)
from carousel_engine.models import (
    DaySlotKind,
    LinkedInPostDraft,
    PillarId,
    PublishRecord,
    TrendDomain,
)


def _valid_draft(**overrides) -> LinkedInPostDraft:
    defaults = dict(
        date_ist="2026-12-07",
        slot_kind=DaySlotKind.RICH_TREND,
        topic="Async PostgreSQL Connection Limits",
        pillar=PillarId.BACKEND,
        domain=TrendDomain.FULL_STACK,
        hook_line="Most connection storms begin in your app tier, not Postgres.",
        post_body=(
            "Most connection storms begin in your app tier, not Postgres.\n\n"
            "Bounding transaction pools keeps tail latency predictable during deploys.\n\n"
            "How do you size PgBouncer pools across microservices?"
        ),
        first_comment="Primary docs: https://www.postgresql.org/docs/current/",
        source_urls=["https://www.postgresql.org/docs/current/"],
        hashtags=["#PostgreSQL", "#Backend", "#SystemDesign"],
    )
    defaults.update(overrides)
    return LinkedInPostDraft(**defaults)


def _make_pdf(path: Path, pages: int) -> Path:
    imgs = [Image.new("RGB", (1080, 1350), color=(20 * i, 30, 40)) for i in range(pages)]
    imgs[0].save(path, format="PDF", save_all=True, append_images=imgs[1:])
    return path


def _make_png(path: Path, size: tuple[int, int]) -> Path:
    Image.new("RGB", size, color=(15, 25, 45)).save(path, format="PNG")
    return path


def test_verify_publish_readiness_rejects_url_in_post_body():
    draft = LinkedInPostDraft.model_construct(
        date_ist="2026-12-07",
        slot_kind=DaySlotKind.RICH_TREND,
        topic="Bypassed body link",
        pillar=PillarId.BACKEND,
        domain=TrendDomain.FULL_STACK,
        hook_line="Short valid opening hook line.",
        post_body=(
            "Short valid opening hook line.\n\n"
            "See https://evil-or-noisy-link.example/post directly inside body copy.\n\n"
            "What do you think?"
        ),
        first_comment="Source: https://www.postgresql.org/docs/current/",
        source_urls=["https://www.postgresql.org/docs/current/"],
        hashtags=["#FullStack"],
    )
    with pytest.raises(PublishGateError, match="post_body"):
        verify_publish_readiness(draft, verify_links=False)


def test_verify_publish_readiness_rejects_dead_citation_and_passes_live():
    draft = _valid_draft(
        first_comment="Primary docs: https://example.org/dead-reference",
        source_urls=["https://example.org/dead-reference"],
    )
    with respx.mock(assert_all_called=True) as mock_http:
        mock_http.head("https://example.org/dead-reference").mock(return_value=httpx.Response(405))
        mock_http.get("https://example.org/dead-reference").mock(return_value=httpx.Response(404))
        with pytest.raises(PublishGateError, match="404|unreachable|failed"):
            verify_publish_readiness(draft, verify_links=True)

    with respx.mock(assert_all_called=True) as mock_http:
        mock_http.head("https://example.org/dead-reference").mock(return_value=httpx.Response(200))
        verify_publish_readiness(draft, verify_links=True)


def test_verify_publish_readiness_validates_pdf_and_image_assets(tmp_path: Path):
    corrupt_pdf = tmp_path / "broken.pdf"
    corrupt_pdf.write_text("NOT_A_PDF_BYTES", encoding="utf-8")
    draft_bad_pdf = _valid_draft(slot_kind=DaySlotKind.KNOWLEDGE_CAROUSEL, pdf_path=corrupt_pdf)
    with pytest.raises(PublishGateError, match="PDF"):
        verify_publish_readiness(draft_bad_pdf, verify_links=False)

    one_page_pdf = _make_pdf(tmp_path / "one_page.pdf", pages=1)
    draft_short_pdf = _valid_draft(slot_kind=DaySlotKind.KNOWLEDGE_CAROUSEL, pdf_path=one_page_pdf)
    with pytest.raises(PublishGateError, match="pages"):
        verify_publish_readiness(draft_short_pdf, verify_links=False)

    good_pdf = _make_pdf(tmp_path / "carousel.pdf", pages=4)
    verify_publish_readiness(
        _valid_draft(slot_kind=DaySlotKind.KNOWLEDGE_CAROUSEL, pdf_path=good_pdf),
        verify_links=False,
    )

    tiny_png = _make_png(tmp_path / "tiny.png", (200, 200))
    with pytest.raises(PublishGateError, match="resolution|dimension"):
        verify_publish_readiness(_valid_draft(image_path=tiny_png), verify_links=False)

    good_png = _make_png(tmp_path / "visual.png", (1080, 1350))
    verify_publish_readiness(_valid_draft(image_path=good_png), verify_links=False)


def test_idempotency_ledger_blocks_same_day_ist_duplicate_unless_forced(tmp_path: Path):
    history_path = tmp_path / "published_history.json"
    record = PublishRecord(
        date_ist="2026-12-07",
        slot_kind=DaySlotKind.RICH_TREND,
        topic="Async PostgreSQL Connection Limits",
        post_urn="urn:li:share:123456789",
        comment_urn="urn:li:comment:(urn:li:share:123456789,987654)",
        source_urls=["https://www.postgresql.org/docs/current/"],
        published_at_utc="2026-12-07T03:30:05Z",
    )
    record_published_post(history_path, record)

    loaded = load_publish_history(history_path)
    assert len(loaded) == 1
    assert loaded[0].post_urn == "urn:li:share:123456789"

    same_day_draft = _valid_draft(date_ist="2026-12-07")
    with pytest.raises(DuplicateDayPublishError, match="2026-12-07"):
        verify_publish_readiness(same_day_draft, history_path=history_path, verify_links=False)

    # force=True explicitly overrides same-day guard; next IST day always passes cleanly.
    verify_publish_readiness(same_day_draft, history_path=history_path, verify_links=False, force=True)
    verify_publish_readiness(
        _valid_draft(date_ist="2026-12-08"),
        history_path=history_path,
        verify_links=False,
    )
