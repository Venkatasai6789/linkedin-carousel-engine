import io
import json
from pathlib import Path
from PIL import Image
import httpx
import pytest
import respx
from typer.testing import CliRunner

from carousel_engine.cli import app
from carousel_engine.linkedin.reviewer import (
    OfflinePrePublishReviewBackend,
    PrePublishReviewError,
)
from carousel_engine.linkedin.watchtower import (
    DailyPrepBundle,
    PowerStatus,
    WatchtowerQuotaError,
    WifiStatus,
    build_windows_powershell_task_commands,
    build_windows_schtasks_commands,
    collect_used_pin_ids,
    parse_saved_wifi_profiles,
    prepare_daily_bundle,
    resolve_dynamic_pinterest_refs_with_ids,
    run_watchtower_bounded_window,
    run_watchtower_once,
)
from carousel_engine.models import (
    DaySlotKind,
    PillarId,
    PinAsset,
    PublishRecord,
    TrendCandidate,
    TrendDomain,
)


def _sample_trends() -> list[TrendCandidate]:
    return [
        TrendCandidate(
            trend_id="t1",
            title="wrong-nebula/forma: Pure Rust 3D B-rep Engine & MCP Server for Agents",
            url="https://github.com/wrong-nebula/forma",
            source="github_trending",
            domain=TrendDomain.AI_TOOLS,
            pillar=PillarId.AI_ENGINEERING,
            summary="A 1.2 MB pure-Rust rewrite of headless Blender built for AI agents.",
            fit_score=0.98,
            safety_passed=True,
            link_verified=True,
        )
    ]


def _make_stub_image_backend():
    buf = io.BytesIO()
    Image.new("RGB", (1080, 1350), (7, 7, 7)).save(buf, format="PNG")
    raw_png = buf.getvalue()

    class _StubBackend:
        def __init__(self) -> None:
            self.calls = 0

        def generate_slide_image(self, prompt: str, layout_bytes: bytes, palette_bytes: bytes) -> bytes:
            self.calls += 1
            assert len(layout_bytes) > 0
            assert len(palette_bytes) > 0
            return raw_png

    return _StubBackend()


def test_prepare_daily_bundle_creates_queue_with_refs_prompts_and_humanized_draft(tmp_path: Path):
    queue_root = tmp_path / "queue"
    history_path = tmp_path / "published_history.json"

    bundle = prepare_daily_bundle(
        target_date_str="2026-12-04",
        queue_root=queue_root,
        schedule_path=Path("config/linkedin_schedule.yaml"),
        curriculum_path=Path("config/curriculum.yaml"),
        brand_profile_path=Path("config/brand_profile.md"),
        voice_path=Path("config/voice.md"),
        brand_config_path=Path("config/brand.yaml"),
        history_path=history_path,
        trends=_sample_trends(),
        offline=True,
    )
    assert isinstance(bundle, DailyPrepBundle)
    assert bundle.date_ist == "2026-12-04"
    assert bundle.status == "pending"

    day_q = queue_root / "2026-12-04"
    assert (day_q / "draft.json").exists()
    assert (day_q / "flux_job.json").exists()
    assert (day_q / "gemini_manifest.json").exists()
    assert (day_q / "layout_ref.png").exists()
    assert (day_q / "palette_ref.jpg").exists()
    assert (day_q / "bundle.json").exists()


def test_watchtower_enforces_daily_image_quota_power_guard_and_publishes(tmp_path: Path):
    queue_root = tmp_path / "queue"
    history_path = tmp_path / "published_history.json"
    state_path = tmp_path / "watchtower_state.json"

    prepare_daily_bundle(
        target_date_str="2026-12-04",
        queue_root=queue_root,
        schedule_path=Path("config/linkedin_schedule.yaml"),
        curriculum_path=Path("config/curriculum.yaml"),
        brand_profile_path=Path("config/brand_profile.md"),
        voice_path=Path("config/voice.md"),
        brand_config_path=Path("config/brand.yaml"),
        history_path=history_path,
        trends=_sample_trends(),
        offline=True,
    )

    backend = _make_stub_image_backend()

    # Low battery on DC power skips without touching quota or publishing.
    paused = run_watchtower_once(
        queue_root=queue_root,
        history_path=history_path,
        state_path=state_path,
        target_date_str="2026-12-04",
        image_backend=backend,
        verify_links=False,
        dry_run=True,
        ac_only=True,
        power_status=PowerStatus(ac_online=False, battery_percent=18),
    )
    assert paused.action == "paused_battery"
    assert backend.calls == 0

    # Quota exceeded (> max_daily_images) aborts safely before image generation.
    state_path.write_text(
        json.dumps({"2026-12-04": {"images_generated": 7}}),
        encoding="utf-8",
    )
    with pytest.raises(WatchtowerQuotaError):
        run_watchtower_once(
            queue_root=queue_root,
            history_path=history_path,
            state_path=state_path,
            target_date_str="2026-12-04",
            image_backend=backend,
            verify_links=False,
            dry_run=True,
            max_daily_images=7,
            power_status=PowerStatus(ac_online=True, battery_percent=100),
        )

    # Fresh daily budget + AC power -> generates image, passes QA, publishes via REST, locks ledger!
    state_path.write_text("{}", encoding="utf-8")
    with respx.mock(assert_all_called=True) as mock_http:
        mock_http.get("https://api.linkedin.com/v2/userinfo").mock(
            return_value=httpx.Response(200, json={"sub": "member42"})
        )
        mock_http.post("https://api.linkedin.com/rest/images?action=initializeUpload").mock(
            return_value=httpx.Response(
                200,
                json={"value": {"uploadUrl": "https://upload.linkedin.example/img", "image": "urn:li:image:wt1"}},
            )
        )
        mock_http.put("https://upload.linkedin.example/img").mock(return_value=httpx.Response(201))
        mock_http.get("https://api.linkedin.com/rest/images/urn%3Ali%3Aimage%3Awt1").mock(
            return_value=httpx.Response(200, json={"status": "AVAILABLE"})
        )
        mock_http.post("https://api.linkedin.com/rest/posts").mock(
            return_value=httpx.Response(201, headers={"x-restli-id": "urn:li:ugcPost:wtpost1"})
        )
        mock_http.post(
            "https://api.linkedin.com/rest/socialActions/urn%3Ali%3AugcPost%3Awtpost1/comments"
        ).mock(return_value=httpx.Response(201, json={"id": "wtcomment1"}))

        res = run_watchtower_once(
            queue_root=queue_root,
            history_path=history_path,
            state_path=state_path,
            target_date_str="2026-12-04",
            image_backend=backend,
            review_backend=OfflinePrePublishReviewBackend(),
            linkedin_access_token="wt-token",
            verify_links=False,
            dry_run=False,
            max_daily_images=7,
            power_status=PowerStatus(ac_online=True, battery_percent=100),
        )
    assert res.action == "published"
    assert res.post_urn == "urn:li:ugcPost:wtpost1"
    assert backend.calls == 1
    assert json.loads(state_path.read_text(encoding="utf-8"))["2026-12-04"]["images_generated"] == 1
    updated_bundle = DailyPrepBundle.model_validate_json((queue_root / "2026-12-04" / "bundle.json").read_text(encoding="utf-8"))
    assert updated_bundle.status == "published"


def test_build_windows_schtasks_commands_and_cli_watchtower_dry_run(tmp_path: Path):
    cmds = build_windows_schtasks_commands(
        repo_dir=tmp_path,
        uv_bin="uv",
        times=("08:45", "09:05"),
    )
    assert len(cmds) == 2
    assert "schtasks" in cmds[0][0].lower()
    assert "08:45" in cmds[0]
    assert "09:05" in cmds[1]

    runner = CliRunner()
    q_dir = tmp_path / "queue"
    h_path = tmp_path / "history.json"
    s_path = tmp_path / "state.json"

    res1 = runner.invoke(
        app,
        [
            "prepare-bundle",
            "--date",
            "2026-12-04",
            "--offline",
            "--queue-root",
            str(q_dir),
            "--history-path",
            str(h_path),
        ],
    )
    assert res1.exit_code == 0, res1.output

    res2 = runner.invoke(
        app,
        [
            "watchtower-run",
            "--date",
            "2026-12-04",
            "--once",
            "--dry-run",
            "--offline",
            "--allow-on-battery",
            "--no-git-pull",
            "--queue-root",
            str(q_dir),
            "--history-path",
            str(h_path),
            "--state-path",
            str(s_path),
        ],
    )
    assert res2.exit_code == 0, res2.output
    assert (q_dir / "2026-12-04" / "rendered" / "slide_01.png").exists()


def test_watchtower_wifi_parser_bounded_window_and_powershell_wake_task(tmp_path: Path):
    raw_netsh = """
Profiles on interface Wi-Fi:

User profiles
-------------
    All User Profile     : HomeFiber_5G
    All User Profile     : BackupHotspot
"""
    assert parse_saved_wifi_profiles(raw_netsh) == ["HomeFiber_5G", "BackupHotspot"]

    ps_cmds = build_windows_powershell_task_commands(
        repo_dir=tmp_path,
        uv_bin=r"C:\tools\uv.exe",
        times=("08:45",),
        watch_window_minutes=15,
        poll_interval_seconds=60,
        power_after="hibernate",
        allow_on_battery=True,
    )
    assert len(ps_cmds) == 1
    ps_script = ps_cmds[0][-1]
    assert "-WakeToRun" in ps_script
    assert "-AllowStartIfOnBatteries" in ps_script
    assert "-StartWhenAvailable" not in ps_script
    assert "-WindowStyle Hidden" in ps_script
    assert "watchtower.log" in ps_script
    assert "-ExecutionTimeLimit (New-TimeSpan -Minutes 17)" in ps_script
    assert "--watch-window-minutes 15" in ps_script
    assert "--power-after hibernate" in ps_script
    assert "--allow-on-battery" in ps_script

    # Simulated clock: polls GitHub twice while queue missing, then expires at 15m and hibernates when user is idle!
    clock = [0.0]
    power_calls: list[str] = []
    pulls = [0]

    def fake_mono() -> float:
        return clock[0]

    def fake_sleep(sec: float) -> None:
        clock[0] += sec

    outcome = run_watchtower_bounded_window(
        watch_window_minutes=15,
        poll_interval_seconds=300,
        do_git_pull=True,
        do_git_push=False,
        wait_for_wifi=True,
        power_after="hibernate",
        queue_root=tmp_path / "empty_queue",
        history_path=tmp_path / "published_history.json",
        state_path=tmp_path / "state.json",
        target_date_str="2026-12-05",
        verify_links=False,
        dry_run=False,
        offline=False,
        ac_only=False,
        power_status=PowerStatus(ac_online=False, battery_percent=65),
        wifi_fn=lambda **_kw: WifiStatus(connected=True, ssid="HomeFiber_5G", internet_reachable=True),
        pull_fn=lambda _dir: pulls.__setitem__(0, pulls[0] + 1),
        push_fn=lambda **_kw: False,
        sleep_fn=fake_sleep,
        power_fn=lambda action, _delay: power_calls.append(action) or True,
        monotonic_fn=fake_mono,
        user_idle_seconds_fn=lambda: 600.0,
    )
    assert outcome.action == "window_expired"
    assert pulls[0] >= 3
    assert power_calls == ["hibernate"]

    # Must NEVER hibernate if an active user is typing/moving the mouse!
    power_calls.clear()
    clock[0] = 0.0
    run_watchtower_bounded_window(
        watch_window_minutes=1,
        poll_interval_seconds=60,
        do_git_pull=False,
        do_git_push=False,
        wait_for_wifi=False,
        power_after="hibernate",
        queue_root=tmp_path / "empty_queue",
        history_path=tmp_path / "published_history.json",
        state_path=tmp_path / "state.json",
        target_date_str="2026-12-05",
        verify_links=False,
        dry_run=False,
        offline=False,
        ac_only=False,
        power_status=PowerStatus(ac_online=True, battery_percent=100),
        sleep_fn=fake_sleep,
        power_fn=lambda action, _delay: power_calls.append(action) or True,
        monotonic_fn=fake_mono,
        user_idle_seconds_fn=lambda: 5.0,
    )
    assert power_calls == []

    # Must NEVER hibernate when Watchtower raises an exception!
    power_calls.clear()
    with pytest.raises(RuntimeError, match="boom"):
        run_watchtower_bounded_window(
            watch_window_minutes=0,
            do_git_pull=True,
            do_git_push=False,
            wait_for_wifi=False,
            power_after="hibernate",
            pull_fn=lambda _dir: (_ for _ in ()).throw(RuntimeError("boom")),
            power_fn=lambda action, _delay: power_calls.append(action) or True,
            user_idle_seconds_fn=lambda: 600.0,
        )
    assert power_calls == []


def test_linkedin_autopost_skip_if_published_exits_zero(tmp_path: Path):
    history_path = tmp_path / "published_history.json"
    history_path.write_text(
        json.dumps(
            [
                {
                    "date_ist": "2026-12-04",
                    "slot_kind": "rich_trend",
                    "topic": "Existing Post",
                    "post_urn": "urn:li:share:123",
                    "comment_urn": None,
                    "source_urls": [],
                    "published_at_utc": "2026-12-04T03:00:00Z",
                }
            ]
        ),
        encoding="utf-8",
    )
    runner = CliRunner()
    res = runner.invoke(
        app,
        [
            "linkedin-autopost",
            "--date",
            "2026-12-04",
            "--offline",
            "--skip-if-published",
            "--history-path",
            str(history_path),
        ],
    )
    assert res.exit_code == 0, res.output
    assert "Skipped cleanly" in res.output


def test_watchtower_dynamically_builds_multi_slide_uiux_tool_pdf_on_rich_trend_day(tmp_path: Path):
    from carousel_engine.models import ToolMention

    queue_root = tmp_path / "queue"
    history_path = tmp_path / "published_history.json"
    state_path = tmp_path / "state.json"

    ui_trend = TrendCandidate(
        trend_id="uiux_t1",
        title="shadcn/ui + Magic UI Component Toolkit for Next.js",
        url="https://ui.shadcn.com",
        source="github_uiux_tools",
        domain=TrendDomain.UI_UX,
        pillar=PillarId.FRONTEND,
        summary="Clean copy-paste accessible UI primitives paired with animated bento blocks.",
        fit_score=0.95,
        safety_passed=True,
        link_verified=True,
        tool_mentions=[
            ToolMention(name="shadcn/ui", domain="ui.shadcn.com", url="https://ui.shadcn.com", tagline="Accessible copy-paste primitives", logo_cue="monochrome slash box badge"),
            ToolMention(name="Magic UI", domain="magicui.design", url="https://magicui.design", tagline="Animated bento UI blocks", logo_cue="sparkle prism vector icon"),
        ],
    )

    bundle = prepare_daily_bundle(
        target_date_str="2026-12-07",  # Monday (rich_trend) with 2 UI/UX tools -> dynamic 4-slide PDF!
        queue_root=queue_root,
        schedule_path=Path("config/linkedin_schedule.yaml"),
        curriculum_path=Path("config/curriculum.yaml"),
        brand_profile_path=Path("config/brand_profile.md"),
        voice_path=Path("config/voice.md"),
        brand_config_path=Path("config/brand.yaml"),
        history_path=history_path,
        trends=[ui_trend],
        offline=True,
    )
    assert bundle.slot_kind == DaySlotKind.RICH_TREND
    assert bundle.expected_slides == 4

    backend = _make_stub_image_backend()
    outcome = run_watchtower_once(
        queue_root=queue_root,
        history_path=history_path,
        state_path=state_path,
        target_date_str="2026-12-07",
        image_backend=backend,
        verify_links=False,
        dry_run=True,
        ac_only=False,
        power_status=PowerStatus(ac_online=True, battery_percent=100),
    )
    assert outcome.action == "dry_run"
    assert outcome.images_generated == 4
    assert (queue_root / "2026-12-07" / "rendered" / "carousel.pdf").exists()


def test_cross_day_pinterest_layout_and_palette_never_duplicate(tmp_path: Path):
    pins_dir = tmp_path / "pool"
    pins_dir.mkdir(parents=True, exist_ok=True)
    l1 = pins_dir / "layout_1.png"
    l2 = pins_dir / "layout_2.png"
    p1 = pins_dir / "palette_1.jpg"
    p2 = pins_dir / "palette_2.jpg"
    Image.new("RGB", (800, 1000), (15, 23, 42)).save(l1)
    Image.new("RGB", (800, 1000), (30, 41, 59)).save(l2)
    Image.new("RGB", (700, 700), (7, 7, 7)).save(p1)
    Image.new("RGB", (700, 700), (20, 40, 20)).save(p2)

    layout_assets = [
        PinAsset(pin_id="pin_layout_day1", source="pinterest_web", image_url="https://i.pinimg.com/originals/aa.png", local_path=l1),
        PinAsset(pin_id="pin_layout_day2", source="pinterest_web", image_url="https://i.pinimg.com/originals/bb.png", local_path=l2),
    ]
    palette_assets = [
        PinAsset(pin_id="pin_palette_day1", source="pinterest_web", image_url="https://i.pinimg.com/originals/cc.jpg", local_path=p1),
        PinAsset(pin_id="pin_palette_day2", source="pinterest_web", image_url="https://i.pinimg.com/originals/dd.jpg", local_path=p2),
    ]

    def fake_scrape(queries, dest_dir, portrait_only=True, **_kw):
        return layout_assets if portrait_only else palette_assets

    queue_root = tmp_path / "queue"
    history_path = tmp_path / "published_history.json"

    # Day 1 picks pin_layout_day1 + pin_palette_day1
    lp1, pp1, lid1, pid1 = resolve_dynamic_pinterest_refs_with_ids(
        date_ist="2026-12-06",
        domain=TrendDomain.UI_UX,
        work_dir=queue_root / "2026-12-06",
        offline=False,
        scrape_fn=fake_scrape,
    )
    assert lp1 == l1
    assert pp1 == p1

    # Record Day 1 in published_history.json -> Day 2 MUST skip pin_layout_day1 & pin_palette_day1!
    history_path.write_text(
        json.dumps(
            [
                PublishRecord(
                    date_ist="2026-12-06",
                    slot_kind=DaySlotKind.RICH_TREND,
                    topic="Day 1",
                    post_urn="urn:li:share:d1",
                    layout_ref_id=lid1,
                    palette_ref_id=pid1,
                    published_at_utc="2026-12-06T03:30:00Z",
                ).model_dump(mode="json")
            ]
        ),
        encoding="utf-8",
    )
    used_l, used_p = collect_used_pin_ids(history_path=history_path, queue_root=queue_root, exclude_date_ist="2026-12-07")
    lp2, pp2, _, _ = resolve_dynamic_pinterest_refs_with_ids(
        date_ist="2026-12-07",
        domain=TrendDomain.UI_UX,
        work_dir=queue_root / "2026-12-07",
        offline=False,
        used_layout_ids=used_l,
        used_palette_ids=used_p,
        scrape_fn=fake_scrape,
    )
    assert lp2 == l2
    assert pp2 == p2


def test_reviewer_agent_blocks_flawed_publish_and_retries_failed_slide(tmp_path: Path):
    queue_root = tmp_path / "queue"
    history_path = tmp_path / "published_history.json"
    state_path = tmp_path / "state.json"

    prepare_daily_bundle(
        target_date_str="2026-12-04",
        queue_root=queue_root,
        schedule_path=Path("config/linkedin_schedule.yaml"),
        curriculum_path=Path("config/curriculum.yaml"),
        brand_profile_path=Path("config/brand_profile.md"),
        voice_path=Path("config/voice.md"),
        brand_config_path=Path("config/brand.yaml"),
        history_path=history_path,
        trends=_sample_trends(),
        offline=True,
    )

    class _FixOnRetryReviewer:
        def __init__(self) -> None:
            self.calls = 0

        def review(self, prompt: str, layout_bytes: bytes, palette_bytes: bytes, slide_images: list[bytes]) -> str:
            self.calls += 1
            assert len(layout_bytes) > 0 and len(palette_bytes) > 0 and len(slide_images) == 1
            assert "AUDIT CHECKLIST" in prompt
            if self.calls == 1:
                return json.dumps(
                    {
                        "approved": False,
                        "layout_score": 0.45,
                        "palette_score": 0.85,
                        "typography_score": 0.40,
                        "post_copy_approved": True,
                        "summary": "Slide 1 headline overlaps UI badge.",
                        "blocking_issues": ["Slide 1: text overlap"],
                        "slide_findings": [
                            {
                                "index": 1,
                                "layout_aligned": False,
                                "palette_matched": True,
                                "text_legible": False,
                                "content_accurate": True,
                                "issues": ["headline overlaps card border"],
                            }
                        ],
                    }
                )
            return json.dumps(
                {
                    "approved": True,
                    "layout_score": 0.94,
                    "palette_score": 0.92,
                    "typography_score": 0.96,
                    "post_copy_approved": True,
                    "summary": "Regenerated slide matches layout, palette, and crisp text.",
                    "blocking_issues": [],
                    "slide_findings": [
                        {
                            "index": 1,
                            "layout_aligned": True,
                            "palette_matched": True,
                            "text_legible": True,
                            "content_accurate": True,
                            "issues": [],
                        }
                    ],
                }
            )

    backend = _make_stub_image_backend()
    reviewer = _FixOnRetryReviewer()
    outcome = run_watchtower_once(
        queue_root=queue_root,
        history_path=history_path,
        state_path=state_path,
        target_date_str="2026-12-04",
        image_backend=backend,
        review_backend=reviewer,
        verify_links=False,
        dry_run=True,
        max_daily_images=7,
        power_status=PowerStatus(ac_online=True, battery_percent=100),
    )
    assert outcome.action == "dry_run"
    assert reviewer.calls == 2
    assert backend.calls == 2
    assert (queue_root / "2026-12-04" / "review_report.json").exists()
    assert (queue_root / "2026-12-04" / "comparison_sheet.png").exists()

    # Permanent copy failure must raise PrePublishReviewError and NEVER post to LinkedIn!
    class _RejectCopyReviewer:
        def review(self, prompt: str, layout_bytes: bytes, palette_bytes: bytes, slide_images: list[bytes]) -> str:
            return json.dumps(
                {
                    "approved": False,
                    "layout_score": 0.9,
                    "palette_score": 0.9,
                    "typography_score": 0.9,
                    "post_copy_approved": False,
                    "summary": "Post copy does not align with slide claims.",
                    "blocking_issues": ["Post body mismatches slide metrics"],
                    "slide_findings": [],
                }
            )

    with pytest.raises(PrePublishReviewError, match="blocked publishing"):
        run_watchtower_once(
            queue_root=queue_root,
            history_path=history_path,
            state_path=state_path,
            target_date_str="2026-12-04",
            image_backend=backend,
            review_backend=_RejectCopyReviewer(),
            verify_links=False,
            dry_run=True,
            max_daily_images=7,
            power_status=PowerStatus(ac_online=True, battery_percent=100),
        )


def test_dynamic_pinterest_scraper_prefers_highest_resolution_pins(tmp_path: Path):
    pins_dir = tmp_path / "hd_pool"
    pins_dir.mkdir(parents=True, exist_ok=True)
    low_layout = pins_dir / "layout_low.png"
    hd_layout = pins_dir / "layout_hd.png"
    low_pal = pins_dir / "pal_low.jpg"
    hd_pal = pins_dir / "pal_hd.jpg"
    Image.new("RGB", (736, 920), (15, 23, 42)).save(low_layout)
    Image.new("RGB", (1080, 1350), (15, 23, 42)).save(hd_layout)
    Image.new("RGB", (630, 800), (7, 7, 7)).save(low_pal)
    Image.new("RGB", (1200, 1500), (7, 7, 7)).save(hd_pal)

    all_layouts = [
        PinAsset(pin_id="l_low", source="pinterest_web", image_url="https://i.pinimg.com/736x/l1.png", local_path=low_layout),
        PinAsset(pin_id="l_hd", source="pinterest_web", image_url="https://i.pinimg.com/originals/l2.png", local_path=hd_layout),
    ]
    all_palettes = [
        PinAsset(pin_id="p_low", source="pinterest_web", image_url="https://i.pinimg.com/736x/p1.jpg", local_path=low_pal),
        PinAsset(pin_id="p_hd", source="pinterest_web", image_url="https://i.pinimg.com/originals/p2.jpg", local_path=hd_pal),
    ]

    def fake_scrape(queries, dest_dir, portrait_only=True, min_width=700, min_height=700, **_kw):
        pool = all_layouts if portrait_only else all_palettes
        matched = []
        for item in pool:
            with Image.open(item.local_path) as im:
                if im.width >= min_width and im.height >= min_height:
                    matched.append(item)
        return matched

    lp, pp, _, _ = resolve_dynamic_pinterest_refs_with_ids(
        date_ist="2026-12-08",
        domain=TrendDomain.UI_UX,
        work_dir=tmp_path / "q",
        offline=False,
        scrape_fn=fake_scrape,
    )
    assert lp == hd_layout
    assert pp == hd_pal


def test_prepare_bundle_skips_already_published_date_and_never_uses_gemini_key_for_images(tmp_path: Path, monkeypatch):
    from carousel_engine.generators.gemini_antigravity import PillowDynamicCarouselBackend
    from carousel_engine.linkedin.watchtower import _resolve_local_image_backend

    queue_root = tmp_path / "queue"
    history_path = tmp_path / "published_history.json"
    b1 = prepare_daily_bundle(
        target_date_str="2026-12-10",
        queue_root=queue_root,
        history_path=history_path,
        trends=_sample_trends(),
        offline=True,
    )
    # Mark published and drop a rendered slide; re-running prepare_daily_bundle must NOT wipe it!
    rendered_slide = queue_root / "2026-12-10" / "rendered" / "slide_01.png"
    rendered_slide.parent.mkdir(parents=True, exist_ok=True)
    rendered_slide.write_bytes(b"keep-me")
    (queue_root / "2026-12-10" / "bundle.json").write_text(
        b1.model_copy(update={"status": "published", "post_urn": "urn:li:ugcPost:keep1"}).model_dump_json(indent=2),
        encoding="utf-8",
    )
    b2 = prepare_daily_bundle(
        target_date_str="2026-12-10",
        queue_root=queue_root,
        history_path=history_path,
        trends=_sample_trends(),
        offline=True,
    )
    assert b2.status == "published"
    assert b2.post_urn == "urn:li:ugcPost:keep1"
    assert rendered_slide.read_bytes() == b"keep-me"

    # Without Antigravity IDE env vars, GEMINI_API_KEY alone routes to $0 PillowDynamicCarouselBackend (NOT GoogleGenAIImageBackend)!
    monkeypatch.delenv("ANTIGRAVITY_LS_ADDRESS", raising=False)
    monkeypatch.delenv("ANTIGRAVITY_CSRF_TOKEN", raising=False)
    monkeypatch.setenv("GEMINI_API_KEY", "test-text-only-key")
    monkeypatch.setattr("shutil.which", lambda _name: None)
    from carousel_engine.models import FluxCarouselJob

    job = FluxCarouselJob.model_validate_json((queue_root / "2026-12-10" / "flux_job.json").read_text(encoding="utf-8"))
    resolved = _resolve_local_image_backend(job=job, offline=False, dry_run=False)
    assert isinstance(resolved, PillowDynamicCarouselBackend)


def test_prepare_daily_bundle_preserves_prerendered_pending_slides_and_builds_index(tmp_path: Path):
    queue_root = tmp_path / "queue"
    history_path = tmp_path / "published_history.json"
    b1 = prepare_daily_bundle(
        target_date_str="2026-12-11",
        queue_root=queue_root,
        history_path=history_path,
        trends=_sample_trends(),
        offline=True,
    )
    rendered_dir = queue_root / "2026-12-11" / "rendered"
    rendered_dir.mkdir(parents=True, exist_ok=True)
    for i in range(1, b1.expected_slides + 1):
        (rendered_dir / f"slide_{i:02d}.png").write_bytes(f"sentinel-slide-{i}".encode("utf-8"))
    if b1.expected_slides > 1:
        (rendered_dir / "carousel.pdf").write_bytes(b"%PDF-sentinel")

    # Simulates 07:43 AM daily-prep-bundle.yml running BEFORE publish: MUST preserve pre-rendered slides!
    b2 = prepare_daily_bundle(
        target_date_str="2026-12-11",
        queue_root=queue_root,
        history_path=history_path,
        trends=_sample_trends(),
        offline=True,
    )
    assert b2.date_ist == "2026-12-11"
    assert (rendered_dir / "slide_01.png").read_bytes() == b"sentinel-slide-1"
    assert (queue_root / "INDEX.md").exists()
    assert (queue_root / "queue_index.json").exists()
    idx_data = json.loads((queue_root / "queue_index.json").read_text(encoding="utf-8"))
    assert idx_data["total"] == 1
    assert idx_data["items"][0]["date_ist"] == "2026-12-11"


def test_prepare_ahead_queue_deduplicates_days_and_waits_for_antigravity(tmp_path: Path, monkeypatch):
    from carousel_engine.generators.gemini_antigravity import OfflineGeminiSpecimenBackend
    from carousel_engine.linkedin.reviewer import OfflinePrePublishReviewBackend
    from carousel_engine.linkedin.watchtower import DailyPrepBundle, prepare_ahead_queue

    queue_root = tmp_path / "queue"
    history_path = tmp_path / "published_history.json"
    monkeypatch.delenv("ANTIGRAVITY_LS_ADDRESS", raising=False)
    monkeypatch.delenv("ANTIGRAVITY_CSRF_TOKEN", raising=False)

    # Unattended host without Antigravity session preserves quality (waits instead of downgrading)
    waiting = prepare_ahead_queue(
        days=2,
        start_date_str="2026-12-12",
        queue_root=queue_root,
        history_path=history_path,
        trends=_sample_trends(),
        require_antigravity=True,
        offline=False,
        push_to_git=False,
    )
    assert waiting.waiting_antigravity_dates == ["2026-12-12", "2026-12-13"]
    assert waiting.rendered_dates == []

    # With image backend (e.g. Antigravity Pro / specimen), batch-prepare renders, reviews, and deduplicates topics
    rendered = prepare_ahead_queue(
        days=2,
        start_date_str="2026-12-12",
        queue_root=queue_root,
        history_path=history_path,
        trends=_sample_trends(),
        image_backend=OfflineGeminiSpecimenBackend(),
        review_backend=OfflinePrePublishReviewBackend(),
        require_antigravity=False,
        offline=True,
        push_to_git=False,
    )
    assert rendered.rendered_dates == ["2026-12-12", "2026-12-13"]
    b1 = DailyPrepBundle.model_validate_json((queue_root / "2026-12-12" / "bundle.json").read_text(encoding="utf-8"))
    b2 = DailyPrepBundle.model_validate_json((queue_root / "2026-12-13" / "bundle.json").read_text(encoding="utf-8"))
    assert b1.status == "rendered"
    assert b2.status == "rendered"
    assert b1.topic != b2.topic
    assert (queue_root / "2026-12-12" / "review_report.json").exists()
    assert (queue_root / "2026-12-13" / "review_report.json").exists()

    # Re-running batch-prepare skips already rendered & QA-approved future days cleanly
    second = prepare_ahead_queue(
        days=2,
        start_date_str="2026-12-12",
        queue_root=queue_root,
        history_path=history_path,
        trends=_sample_trends(),
        image_backend=OfflineGeminiSpecimenBackend(),
        review_backend=OfflinePrePublishReviewBackend(),
        require_antigravity=False,
        offline=True,
        push_to_git=False,
    )
    assert second.skipped_dates == ["2026-12-12", "2026-12-13"]
    assert second.rendered_dates == []


def test_prepare_ahead_queue_preserves_completed_day_when_next_day_hits_quota(tmp_path: Path):
    from carousel_engine.generators.gemini_antigravity import GeminiImageError, OfflineGeminiSpecimenBackend
    from carousel_engine.linkedin.reviewer import OfflinePrePublishReviewBackend
    from carousel_engine.linkedin.watchtower import DailyPrepBundle, prepare_ahead_queue

    queue_root = tmp_path / "queue"
    history_path = tmp_path / "published_history.json"
    inner = OfflineGeminiSpecimenBackend()
    calls = {"count": 0}

    class _QuotaOnLaterSlideBackend:
        def generate_slide_image(self, prompt: str, layout_bytes: bytes, palette_bytes: bytes) -> bytes:
            calls["count"] += 1
            if calls["count"] > 6:
                raise GeminiImageError("HTTP 429 RESOURCE_EXHAUSTED quota reset in 2h")
            return inner.generate_slide_image(prompt, layout_bytes, palette_bytes)

    out = prepare_ahead_queue(
        days=2,
        start_date_str="2026-12-12",
        queue_root=queue_root,
        history_path=history_path,
        trends=_sample_trends(),
        image_backend=_QuotaOnLaterSlideBackend(),
        review_backend=OfflinePrePublishReviewBackend(),
        require_antigravity=False,
        offline=True,
        push_to_git=False,
    )
    assert out.rendered_dates == ["2026-12-12"]
    assert out.deferred_dates == ["2026-12-13"]
    b1 = DailyPrepBundle.model_validate_json((queue_root / "2026-12-12" / "bundle.json").read_text(encoding="utf-8"))
    b2 = DailyPrepBundle.model_validate_json((queue_root / "2026-12-13" / "bundle.json").read_text(encoding="utf-8"))
    assert b1.status == "rendered"
    assert b2.status == "pending"
    assert out.index_path is not None and out.index_path.exists()
