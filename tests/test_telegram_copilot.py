"""Unit tests for Telegram Co-Pilot digest, inline callbacks, chat-ID allowlist, swaps, and Watchtower gating."""

from pathlib import Path

from PIL import Image
import respx
from httpx import Response

from carousel_engine.design_system import build_design_system
from carousel_engine.linkedin.watchtower import DailyPrepBundle, PowerStatus, prepare_daily_bundle, run_watchtower_once
from carousel_engine.telegram import (
    TelegramClient,
    TelegramConfig,
    is_automation_paused,
    process_telegram_updates,
    push_daily_digest,
)


def _seed_design_system(root: Path) -> Path:
    org = root / "organized"
    for name, bg, acc in (
        ("deck-a__d1", (10, 12, 16), (95, 186, 14)),
        ("deck-b__d2", (245, 247, 250), (37, 99, 235)),
    ):
        p = org / "multi_slide_carousels" / name / "slide_01.png"
        p.parent.mkdir(parents=True, exist_ok=True)
        img = Image.new("RGB", (240, 300), bg)
        img.save(p)
    ds = root / "design_system"
    build_design_system(organized_root=org, design_system_root=ds, repo_root=root, render_visual_diagnostics=False)
    return ds


def _seed_queue_day(queue_root: Path, ds_root: Path, date_ist: str = "2026-12-10") -> Path:
    prepare_daily_bundle(
        target_date_str=date_ist,
        queue_root=queue_root,
        offline=True,
        use_curated_design_system=True,
        design_system_root=ds_root,
        require_telegram_approval=True,
    )
    day_q = queue_root / date_ist
    rendered = day_q / "rendered"
    rendered.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (200, 250), (15, 20, 28)).save(rendered / "slide_01.png")
    (rendered / "carousel.pdf").write_bytes(b"%PDF-1.4 mock")
    return day_q


@respx.mock
def test_telegram_digest_and_callbacks_enforce_allowlist_and_swap_curated_refs(tmp_path: Path) -> None:
    ds_root = _seed_design_system(tmp_path)
    q_root = tmp_path / "queue"
    day_q = _seed_queue_day(q_root, ds_root, "2026-12-10")
    before = DailyPrepBundle.model_validate_json((day_q / "bundle.json").read_text(encoding="utf-8"))
    assert before.approval_status == "pending"

    cfg = TelegramConfig(bot_token="123:ABC", allowed_chat_id="999888")
    client = TelegramClient(cfg)

    photo_route = respx.post("https://api.telegram.org/bot123:ABC/sendPhoto").mock(
        return_value=Response(200, json={"ok": True, "result": {"message_id": 10}})
    )
    media_group_route = respx.post("https://api.telegram.org/bot123:ABC/sendMediaGroup").mock(
        return_value=Response(200, json={"ok": True, "result": [{"message_id": 15}]})
    )
    doc_route = respx.post("https://api.telegram.org/bot123:ABC/sendDocument").mock(
        return_value=Response(200, json={"ok": True, "result": {"message_id": 11}})
    )
    msg_route = respx.post("https://api.telegram.org/bot123:ABC/sendMessage").mock(
        return_value=Response(200, json={"ok": True, "result": {"message_id": 12}})
    )
    ans_route = respx.post("https://api.telegram.org/bot123:ABC/answerCallbackQuery").mock(
        return_value=Response(200, json={"ok": True, "result": True})
    )

    push_daily_digest(client, "2026-12-10", queue_root=q_root)
    assert photo_route.called
    assert doc_route.called
    assert msg_route.called

    # Simulate unauthorized user /pause + owner swap_layout + owner approve
    respx.post("https://api.telegram.org/bot123:ABC/getUpdates").mock(
        return_value=Response(
            200,
            json={
                "ok": True,
                "result": [
                    {"update_id": 100, "message": {"chat": {"id": 111111}, "text": "/pause"}},
                    {
                        "update_id": 101,
                        "callback_query": {
                            "id": "cb_swap",
                            "message": {"chat": {"id": 999888}},
                            "data": "cb:swap_layout:2026-12-10",
                        },
                    },
                    {
                        "update_id": 102,
                        "callback_query": {
                            "id": "cb_ok",
                            "message": {"chat": {"id": 999888}},
                            "data": "cb:approve:2026-12-10",
                        },
                    },
                ],
            },
        )
    )

    tg_state = tmp_path / "tg_state.json"
    auto_state = tmp_path / "auto_state.json"
    summary = process_telegram_updates(
        client,
        queue_root=q_root,
        design_system_root=ds_root,
        state_path=tg_state,
        automation_state_path=auto_state,
    )
    assert summary["ignored"] == 1
    assert summary["processed"] == 2
    assert summary["actions"] == ["swap_layout:2026-12-10", "approve:2026-12-10"]
    assert media_group_route.called
    assert ans_route.called
    assert not is_automation_paused(auto_state)

    updated = DailyPrepBundle.model_validate_json((day_q / "bundle.json").read_text(encoding="utf-8"))
    assert updated.approval_status == "approved"
    assert updated.layout_offset == 1
    assert updated.layout_ref_id != before.layout_ref_id


def test_watchtower_holds_unapproved_bundle_until_telegram_approve(tmp_path: Path) -> None:
    ds_root = _seed_design_system(tmp_path)
    q_root = tmp_path / "queue"
    _seed_queue_day(q_root, ds_root, "2026-12-10")
    outcome = run_watchtower_once(
        queue_root=q_root,
        history_path=tmp_path / "history.json",
        state_path=tmp_path / "wt_state.json",
        target_date_str="2026-12-10",
        offline=True,
        dry_run=False,
        power_status=PowerStatus(ac_online=True, battery_percent=100),
        design_system_root=ds_root,
    )
    assert outcome.action == "awaiting_approval"
