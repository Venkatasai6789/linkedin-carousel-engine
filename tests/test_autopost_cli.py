import json
from pathlib import Path
import httpx
from typer.testing import CliRunner
import pytest
import respx

from carousel_engine.cli import app
from carousel_engine.models import (
    DaySlotKind,
    LinkedInPostDraft,
    PillarId,
    PublishRecord,
    TrendCandidate,
    TrendDomain,
)

runner = CliRunner()


def _sample_trends() -> list[TrendCandidate]:
    return [
        TrendCandidate(
            trend_id="t1",
            title="CISA Adds Reverse Proxy Auth Bypass CVE-2026-9999 to KEV",
            url="https://nvd.nist.gov/vuln/detail/CVE-2026-9999",
            source="cisa_kev",
            domain=TrendDomain.CYBERSECURITY,
            pillar=PillarId.ENGINEERING_CRAFT,
            summary="Active exploitation observed on unpatched edge gateways.",
            fit_score=0.95,
            safety_passed=True,
            link_verified=True,
        ),
        TrendCandidate(
            trend_id="t2",
            title="Open-Weight Multimodal Tool Agents Hit 92% Pass Rate",
            url="https://huggingface.co/papers/2612.001",
            source="huggingface_papers",
            domain=TrendDomain.AI_TOOLS,
            pillar=PillarId.AI_ENGINEERING,
            summary="Tool reliability rises sharply under sandbox constraints.",
            fit_score=0.93,
            safety_passed=True,
            link_verified=True,
        ),
    ]


def test_cli_scrape_trends_and_plan_week(tmp_path: Path, monkeypatch):
    import carousel_engine.cli as cli_mod

    trends = _sample_trends()
    monkeypatch.setattr(cli_mod, "fetch_all_trends", lambda **kwargs: trends)
    monkeypatch.setattr(cli_mod, "vet_and_rank_trends", lambda raw, **kwargs: raw)

    trends_out = tmp_path / "trends.json"
    res1 = runner.invoke(
        app,
        ["scrape-trends", "--no-verify-links", "--out-file", str(trends_out)],
    )
    assert res1.exit_code == 0, res1.output
    data = json.loads(trends_out.read_text(encoding="utf-8"))
    assert len(data) == 2

    plan_out = tmp_path / "weekly_plan.json"
    res2 = runner.invoke(
        app,
        [
            "plan-week",
            "--start-date",
            "2026-12-07",
            "--trends-file",
            str(trends_out),
            "--history-path",
            str(tmp_path / "history.json"),
            "--out-file",
            str(plan_out),
        ],
    )
    assert res2.exit_code == 0, res2.output
    plan_data = json.loads(plan_out.read_text(encoding="utf-8"))
    assert len(plan_data) == 7
    assert plan_data[0]["slot"]["slot_kind"] == "rich_trend"
    assert plan_data[1]["slot"]["slot_kind"] == "knowledge_carousel"
    assert plan_data[6]["slot"]["slot_kind"] == "experimental"


def test_cli_linkedin_autopost_dry_run_offline_carousel_passes_qa(tmp_path: Path):
    history_path = tmp_path / "published_history.json"
    out_dir = tmp_path / "autopost"

    res = runner.invoke(
        app,
        [
            "linkedin-autopost",
            "--date",
            "2026-12-08",  # Tuesday -> knowledge_carousel (PDF)
            "--dry-run",
            "--offline",
            "--queue-root",
            str(tmp_path / "empty_queue"),
            "--out-dir",
            str(out_dir),
            "--history-path",
            str(history_path),
        ],
    )
    assert res.exit_code == 0, res.output
    day_dir = out_dir / "2026-12-08"
    draft_path = day_dir / "draft.json"
    assert draft_path.exists()
    draft = LinkedInPostDraft.model_validate_json(draft_path.read_text(encoding="utf-8"))
    assert draft.slot_kind == DaySlotKind.KNOWLEDGE_CAROUSEL
    assert "http://" not in draft.post_body and "https://" not in draft.post_body
    assert draft.pdf_path is not None and draft.pdf_path.exists()
    assert (day_dir / "flux_job.json").exists()
    manifest = json.loads((day_dir / "rendered" / "gemini_manifest.json").read_text(encoding="utf-8"))
    assert manifest["engine"] == "gemini-antigravity"
    assert 3 <= len(manifest["slides"]) <= 7
    assert Path(manifest["layout_ref_path"]).exists()
    assert Path(manifest["palette_ref_path"]).exists()
    assert not (day_dir / "_template").exists()
    assert not history_path.exists()

    # Friday (rich_trend) with a concise single alert produces a single visual slide_01.png dynamically.
    concise_trends = tmp_path / "concise_trends.json"
    concise_trends.write_text(
        json.dumps([_sample_trends()[0].model_dump(mode="json")]),
        encoding="utf-8",
    )
    res_fri = runner.invoke(
        app,
        [
            "linkedin-autopost",
            "--date",
            "2026-12-04",
            "--trends-file",
            str(concise_trends),
            "--dry-run",
            "--offline",
            "--queue-root",
            str(tmp_path / "empty_queue"),
            "--out-dir",
            str(out_dir),
            "--history-path",
            str(history_path),
            "--queue-root",
            str(tmp_path / "empty_queue"),
        ],
    )
    assert res_fri.exit_code == 0, res_fri.output
    fri_dir = out_dir / "2026-12-04"
    fri_draft = LinkedInPostDraft.model_validate_json((fri_dir / "draft.json").read_text(encoding="utf-8"))
    assert fri_draft.image_path is not None and fri_draft.image_path.exists()
    fri_manifest = json.loads((fri_dir / "rendered" / "gemini_manifest.json").read_text(encoding="utf-8"))
    assert len(fri_manifest["slides"]) == 1
    assert not (fri_dir / "_template").exists()


def test_cli_linkedin_autopost_aborts_on_duplicate_ist_date_and_publishes_on_new_date(
    tmp_path: Path, monkeypatch
):
    history_path = tmp_path / "published_history.json"
    history_path.write_text(
        json.dumps(
            [
                PublishRecord(
                    date_ist="2026-12-07",
                    slot_kind=DaySlotKind.RICH_TREND,
                    topic="Already Posted",
                    post_urn="urn:li:share:old1",
                    published_at_utc="2026-12-07T03:30:00Z",
                ).model_dump(mode="json")
            ]
        ),
        encoding="utf-8",
    )

    trends_file = tmp_path / "trends.json"
    trends_file.write_text(
        json.dumps([t.model_dump(mode="json") for t in _sample_trends()]),
        encoding="utf-8",
    )

    monkeypatch.setenv("LINKEDIN_ACCESS_TOKEN", "live-test-token")

    # Same IST day (2026-12-07) must fail before any LinkedIn HTTP request occurs.
    with respx.mock(assert_all_called=False) as mock_http:
        post_route = mock_http.post("https://api.linkedin.com/rest/posts").mock(
            return_value=httpx.Response(201, headers={"x-restli-id": "urn:li:share:should-not-run"})
        )
        dup_res = runner.invoke(
            app,
            [
                "linkedin-autopost",
                "--date",
                "2026-12-07",
                "--offline",
                "--skip-render",
                "--trends-file",
                str(trends_file),
                "--history-path",
                str(history_path),
                "--out-dir",
                str(tmp_path / "out"),
            ],
        )
        assert dup_res.exit_code != 0
        assert not post_route.called

    # Next IST day (2026-12-09, offline skip-render) publishes via REST and records history.
    with respx.mock(assert_all_called=True) as mock_http:
        mock_http.get("https://api.linkedin.com/v2/userinfo").mock(
            return_value=httpx.Response(200, json={"sub": "member42"})
        )
        mock_http.post("https://api.linkedin.com/rest/posts").mock(
            return_value=httpx.Response(201, headers={"x-restli-id": "urn:li:share:new999"})
        )
        mock_http.post(
            "https://api.linkedin.com/rest/socialActions/urn%3Ali%3Ashare%3Anew999/comments"
        ).mock(return_value=httpx.Response(201, json={"id": "comment123"}))

        ok_res = runner.invoke(
            app,
            [
                "linkedin-autopost",
                "--date",
                "2026-12-09",
                "--offline",
                "--skip-render",
                "--trends-file",
                str(trends_file),
                "--history-path",
                str(history_path),
                "--queue-root",
                str(tmp_path / "empty_queue"),
                "--out-dir",
                str(tmp_path / "out"),
            ],
        )
        assert ok_res.exit_code == 0, ok_res.output

    saved = json.loads(history_path.read_text(encoding="utf-8"))
    assert [r["date_ist"] for r in saved] == ["2026-12-07", "2026-12-09"]
    assert saved[1]["post_urn"] == "urn:li:share:new999"


def test_cli_linkedin_autopost_fails_fast_without_gemini_on_live_and_records_partial_publish(
    tmp_path: Path, monkeypatch
):
    history_path = tmp_path / "published_history.json"
    trends_file = tmp_path / "trends.json"
    trends_file.write_text(
        json.dumps([t.model_dump(mode="json") for t in _sample_trends()]),
        encoding="utf-8",
    )

    monkeypatch.setenv("LINKEDIN_ACCESS_TOKEN", "live-test-token")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    # Without --dry-run and --offline, missing GEMINI_API_KEY aborts before posting.
    no_llm = runner.invoke(
        app,
        [
            "linkedin-autopost",
            "--date",
            "2026-12-08",
            "--trends-file",
            str(trends_file),
            "--history-path",
            str(history_path),
            "--queue-root",
            str(tmp_path / "empty_queue"),
            "--out-dir",
            str(tmp_path / "out"),
        ],
    )
    assert no_llm.exit_code != 0
    assert "GEMINI_API_KEY" in no_llm.output

    # Partial publish (post succeeds, first comment fails) MUST still record post_urn to lock day.
    with respx.mock(assert_all_called=True) as mock_http:
        mock_http.get("https://api.linkedin.com/v2/userinfo").mock(
            return_value=httpx.Response(200, json={"sub": "member42"})
        )
        mock_http.post("https://api.linkedin.com/rest/posts").mock(
            return_value=httpx.Response(201, headers={"x-restli-id": "urn:li:share:partial555"})
        )
        mock_http.post(
            "https://api.linkedin.com/rest/socialActions/urn%3Ali%3Ashare%3Apartial555/comments"
        ).mock(return_value=httpx.Response(503, text="Comment service down"))

        partial_res = runner.invoke(
            app,
            [
                "linkedin-autopost",
                "--date",
                "2026-12-10",
                "--offline",
                "--skip-render",
                "--trends-file",
                str(trends_file),
                "--history-path",
                str(history_path),
                "--queue-root",
                str(tmp_path / "empty_queue"),
                "--out-dir",
                str(tmp_path / "out"),
            ],
        )
        assert partial_res.exit_code == 0, partial_res.output

    saved = json.loads(history_path.read_text(encoding="utf-8"))
    assert [r["post_urn"] for r in saved] == ["urn:li:share:partial555"]
    assert saved[0]["comment_urn"] is None


def test_cli_linkedin_autopost_consumes_prerendered_queue_and_updates_status(tmp_path: Path, monkeypatch):
    from PIL import Image
    from carousel_engine.generators.gemini_antigravity import _export_pdf
    from carousel_engine.linkedin.watchtower import DailyPrepBundle, prepare_daily_bundle

    monkeypatch.setenv("LINKEDIN_ACCESS_TOKEN", "live-test-token")
    queue_root = tmp_path / "queue"
    history_path = tmp_path / "published_history.json"
    bundle = prepare_daily_bundle(
        target_date_str="2026-12-08",
        queue_root=queue_root,
        history_path=history_path,
        trends=_sample_trends(),
        offline=True,
    )
    rendered_dir = queue_root / "2026-12-08" / "rendered"
    rendered_dir.mkdir(parents=True, exist_ok=True)
    # Write real 1080x1350 sentinel PNGs + valid PDF representing Antigravity Pro output
    sentinel_imgs: list[Path] = []
    for i in range(1, bundle.expected_slides + 1):
        p = rendered_dir / f"slide_{i:02d}.png"
        Image.new("RGB", (1080, 1350), (12, 18, 28)).save(p, format="PNG")
        sentinel_imgs.append(p)
    first_slide_bytes = sentinel_imgs[0].read_bytes()
    _export_pdf(sentinel_imgs, rendered_dir / "carousel.pdf")

    dry = runner.invoke(
        app,
        [
            "linkedin-autopost",
            "--date",
            "2026-12-08",
            "--dry-run",
            "--offline",
            "--queue-root",
            str(queue_root),
            "--history-path",
            str(history_path),
        ],
    )
    assert dry.exit_code == 0, dry.output
    assert "Using pre-rendered queue bundle" in dry.output
    # Exact pre-rendered Antigravity slide bytes must remain untouched!
    assert sentinel_imgs[0].read_bytes() == first_slide_bytes

    with respx.mock(assert_all_called=True) as mock_http:
        mock_http.get("https://api.linkedin.com/v2/userinfo").mock(
            return_value=httpx.Response(200, json={"sub": "member42"})
        )
        mock_http.post("https://api.linkedin.com/rest/documents?action=initializeUpload").mock(
            return_value=httpx.Response(
                200,
                json={"value": {"uploadUrl": "https://upload.linkedin.test/doc", "document": "urn:li:document:q1"}},
            )
        )
        mock_http.put("https://upload.linkedin.test/doc").mock(return_value=httpx.Response(201))
        mock_http.get("https://api.linkedin.com/rest/documents/urn%3Ali%3Adocument%3Aq1").mock(
            return_value=httpx.Response(200, json={"status": "AVAILABLE"})
        )
        mock_http.post("https://api.linkedin.com/rest/posts").mock(
            return_value=httpx.Response(201, headers={"x-restli-id": "urn:li:ugcPost:queued777"})
        )
        mock_http.post(
            "https://api.linkedin.com/rest/socialActions/urn%3Ali%3AugcPost%3Aqueued777/comments"
        ).mock(return_value=httpx.Response(201, json={"id": "comment_q1"}))
        live = runner.invoke(
            app,
            [
                "linkedin-autopost",
                "--date",
                "2026-12-08",
                "--offline",
                "--queue-root",
                str(queue_root),
                "--history-path",
                str(history_path),
            ],
        )
        assert live.exit_code == 0, live.output
        assert "urn:li:ugcPost:queued777" in live.output

    updated = DailyPrepBundle.model_validate_json((queue_root / "2026-12-08" / "bundle.json").read_text(encoding="utf-8"))
    assert updated.status == "published"
    assert updated.post_urn == "urn:li:ugcPost:queued777"
    assert "urn:li:ugcPost:queued777" in (queue_root / "INDEX.md").read_text(encoding="utf-8")
