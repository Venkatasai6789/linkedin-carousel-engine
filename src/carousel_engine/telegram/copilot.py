"""Interactive Telegram Co-Pilot for hands-free daily carousel review, swapping, approval, and commands."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
import time

from carousel_engine.design_system.selector import select_curated_design_refs
from carousel_engine.models import LinkedInPostDraft, PaletteSpec, TrendDomain, VisualDesignAnalysis

from .bot import TelegramClient

DEFAULT_TELEGRAM_STATE_PATH = Path("data/telegram_state.json")
DEFAULT_AUTOMATION_STATE_PATH = Path("data/automation_state.json")


def _read_json_dict(path: Path) -> dict[str, object]:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _write_json_atomic(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    tmp.replace(path)


def is_automation_paused(state_path: Path = DEFAULT_AUTOMATION_STATE_PATH) -> bool:
    return bool(_read_json_dict(state_path).get("paused", False))


def set_automation_paused(paused: bool, state_path: Path = DEFAULT_AUTOMATION_STATE_PATH) -> None:
    data = _read_json_dict(state_path)
    data["paused"] = bool(paused)
    data["updated_at_utc"] = datetime.now(timezone.utc).isoformat()
    _write_json_atomic(state_path, data)


def build_approval_keyboard(date_ist: str) -> dict[str, object]:
    """Build Telegram inline keyboard buttons for Co-Pilot control over a queued date."""
    return {
        "inline_keyboard": [
            [
                {"text": "Approve & Schedule", "callback_data": f"cb:approve:{date_ist}"},
                {"text": "Skip Today", "callback_data": f"cb:skip:{date_ist}"},
            ],
            [
                {"text": "Swap Layout", "callback_data": f"cb:swap_layout:{date_ist}"},
                {"text": "Swap Palette", "callback_data": f"cb:swap_palette:{date_ist}"},
            ],
            [
                {"text": "Pause Automation", "callback_data": "cb:pause:global"},
                {"text": "Queue Status", "callback_data": "cb:status:global"},
            ],
        ]
    }


def _find_latest_pending_date(queue_root: Path) -> str | None:
    if not queue_root.exists():
        return None
    for day_dir in sorted(queue_root.iterdir()):
        bundle_p = day_dir / "bundle.json"
        if day_dir.is_dir() and bundle_p.exists():
            data = _read_json_dict(bundle_p)
            if data.get("status") not in {"published", "skipped"}:
                return day_dir.name
    return None


def _format_digest_text(day_q: Path) -> str:
    bundle = _read_json_dict(day_q / "bundle.json")
    draft = _read_json_dict(day_q / "draft.json")
    layout_spec = _read_json_dict(day_q / "layout_spec.json")
    palette_spec = _read_json_dict(day_q / "palette_spec.json")

    date_ist = str(bundle.get("date_ist", day_q.name))
    topic = str(bundle.get("topic", draft.get("topic", "Untitled")))
    status = str(bundle.get("status", "pending"))
    approval = str(bundle.get("approval_status", "pending"))
    archetype = str(layout_spec.get("design_archetype", "curated-layout"))
    pal_name = str(palette_spec.get("name", "curated-palette"))
    bg = str(palette_spec.get("bg_canvas", ""))
    card = str(palette_spec.get("bg_card", ""))
    acc = str(palette_spec.get("accent", ""))
    hook = str(draft.get("hook_line", ""))
    body_preview = str(draft.get("post_body", ""))[:360]

    lines = [
        f"*LinkedIn Carousel Co-Pilot — {date_ist}*",
        f"*Topic:* {topic}",
        f"*Status:* `{status}` | *Approval:* `{approval}`",
        f"*Layout:* `{archetype}` (`{bundle.get('layout_ref_id', '')}`)",
        f"*Palette:* `{pal_name}` (`{bg}` / `{card}` / `{acc}`)",
        "",
        f"*Hook:* {hook}",
        f"*Caption Preview:*\n{body_preview}",
        "",
        "_Use buttons below or reply with `/caption <text>`, `/approve`, `/skip`, `/status`._",
    ]
    return "\n".join(lines)


def push_daily_digest(
    client: TelegramClient,
    date_ist: str,
    queue_root: Path = Path("queue"),
) -> dict[str, object]:
    """Push rendered slides (or curated ref previews), optional PDF, and interactive Co-Pilot controls."""
    day_q = queue_root / date_ist
    if not (day_q / "bundle.json").exists():
        raise FileNotFoundError(f"No queued bundle found at {day_q / 'bundle.json'}")

    rendered_dir = day_q / "rendered"
    slides = sorted(rendered_dir.glob("slide_*.png")) if rendered_dir.exists() else []
    if slides:
        client.send_media_group(slides, caption=f"Carousel preview for {date_ist} ({len(slides)} slides)")
    else:
        previews = [p for p in (day_q / "layout_ref.png", day_q / "palette_ref.jpg") if p.exists()]
        if previews:
            client.send_media_group(previews, caption=f"Curated Layout & Palette references for {date_ist}")

    pdf_path = rendered_dir / "carousel.pdf"
    if pdf_path.exists():
        client.send_document(pdf_path, caption=f"carousel_{date_ist}.pdf")

    msg = client.send_message(
        _format_digest_text(day_q),
        reply_markup=build_approval_keyboard(date_ist),
    )
    return msg


def _mutate_bundle_approval(
    queue_root: Path,
    date_ist: str,
    approval_status: str,
    status_override: str | None = None,
) -> bool:
    day_q = queue_root / date_ist
    bundle_p = day_q / "bundle.json"
    if not bundle_p.exists():
        return False
    data = _read_json_dict(bundle_p)
    data["approval_status"] = approval_status
    if status_override is not None:
        data["status"] = status_override
    _write_json_atomic(bundle_p, data)
    return True


def _swap_curated_component(
    queue_root: Path,
    date_ist: str,
    component: str,
    design_system_root: Path,
) -> tuple[bool, str]:
    """Rotate curated layout or palette offset and rewrite day_q ref assets + specs."""
    day_q = queue_root / date_ist
    bundle_p = day_q / "bundle.json"
    if not bundle_p.exists():
        return False, f"No bundle for {date_ist}."

    bundle = _read_json_dict(bundle_p)
    draft = _read_json_dict(day_q / "draft.json")
    raw_domain = str(draft.get("domain", TrendDomain.AI_TOOLS.value))
    try:
        domain = TrendDomain(raw_domain)
    except ValueError:
        domain = TrendDomain.AI_TOOLS

    layout_offset = int(bundle.get("layout_offset", 0))
    palette_offset = int(bundle.get("palette_offset", 0))
    cur_layout_id = str(bundle.get("layout_ref_id", "")).split("|", 1)[0]
    cur_palette_id = str(bundle.get("palette_ref_id", "")).split("|", 1)[0]

    used_layouts = {cur_layout_id} if (component == "layout" and cur_layout_id) else set()
    used_palettes = {cur_palette_id} if (component == "palette" and cur_palette_id) else set()
    if component == "layout":
        layout_offset += 1
    else:
        palette_offset += 1

    sel = select_curated_design_refs(
        date_ist=date_ist,
        domain=domain,
        work_dir=day_q,
        design_system_root=design_system_root,
        used_layout_ids=used_layouts,
        used_palette_ids=used_palettes,
        layout_step_offset=layout_offset,
        palette_step_offset=palette_offset,
    )

    if component == "layout":
        shutil.copy2(sel.layout_path, day_q / "layout_ref.png")
        bundle["layout_ref_id"] = sel.layout_ref_id
        bundle["layout_offset"] = layout_offset
        msg = f"Swapped layout for {date_ist} -> `{sel.archetype}` (`{sel.organizer_name}`)"
    else:
        shutil.copy2(sel.palette_path, day_q / "palette_ref.jpg")
        bundle["palette_ref_id"] = sel.palette_ref_id
        bundle["palette_offset"] = palette_offset
        tok = sel.palette_tokens
        msg = f"Swapped palette for {date_ist} -> `{sel.style_id}` (`{tok.get('bg_canvas')}` / `{tok.get('accent')}`)"

    bundle["approval_status"] = "pending"
    # Invalidate previously rendered slides so Watchtower re-renders with swapped reference
    rendered_dir = day_q / "rendered"
    if rendered_dir.exists():
        shutil.rmtree(rendered_dir, ignore_errors=True)
    if bundle.get("status") == "rendered":
        bundle["status"] = "pending"
    _write_json_atomic(bundle_p, bundle)
    return True, msg


def _format_queue_summary(queue_root: Path, automation_state_path: Path) -> str:
    paused = is_automation_paused(automation_state_path)
    lines = [f"*Automation State:* `{'PAUSED' if paused else 'ACTIVE'}`", "*Queued Carousels:*"]
    if not queue_root.exists():
        lines.append("_Queue directory empty._")
        return "\n".join(lines)
    count = 0
    for day_dir in sorted(queue_root.iterdir()):
        bp = day_dir / "bundle.json"
        if day_dir.is_dir() and bp.exists():
            d = _read_json_dict(bp)
            count += 1
            lines.append(
                f"- `{day_dir.name}`: status=`{d.get('status')}` approval=`{d.get('approval_status', 'approved')}` — {str(d.get('topic', ''))[:55]}"
            )
    if count == 0:
        lines.append("_No queued bundles._")
    return "\n".join(lines)


def _update_caption(queue_root: Path, date_ist: str, new_caption: str) -> tuple[bool, str]:
    day_q = queue_root / date_ist
    draft_p = day_q / "draft.json"
    if not draft_p.exists():
        return False, f"No draft found for {date_ist}."
    raw = _read_json_dict(draft_p)
    cleaned = new_caption.strip()
    if len(cleaned) < 80:
        return False, "Caption too short (<80 chars) for LinkedInPostDraft validation."
    raw["post_body"] = cleaned
    first_line = cleaned.splitlines()[0].strip()
    if len(first_line) <= 145 and len(first_line) >= 8:
        raw["hook_line"] = first_line
    draft = LinkedInPostDraft.model_validate(raw)
    draft_p.write_text(draft.model_dump_json(indent=2), encoding="utf-8")
    return True, f"Updated LinkedIn caption for `{date_ist}` ({len(cleaned)} chars)."


def process_telegram_updates(
    client: TelegramClient,
    queue_root: Path = Path("queue"),
    design_system_root: Path = Path("design_system"),
    state_path: Path = DEFAULT_TELEGRAM_STATE_PATH,
    automation_state_path: Path = DEFAULT_AUTOMATION_STATE_PATH,
    timeout: int = 0,
) -> dict[str, object]:
    """Poll Telegram updates once, enforce allowed_chat_id security, and execute Co-Pilot actions."""
    state = _read_json_dict(state_path)
    last_id = state.get("last_update_id")
    offset = int(last_id) + 1 if isinstance(last_id, int) else None
    updates = client.get_updates(offset=offset, timeout=timeout)

    allowed_chat = str(client.config.allowed_chat_id)
    processed = 0
    ignored = 0
    actions: list[str] = []
    max_update_id = int(last_id) if isinstance(last_id, int) else -1

    for upd in updates:
        uid = upd.get("update_id")
        if isinstance(uid, int) and uid > max_update_id:
            max_update_id = uid

        if "callback_query" in upd:
            cq = upd["callback_query"]
            cq_id = str(cq.get("id", ""))
            msg = cq.get("message", {}) or {}
            chat_id = str((msg.get("chat") or {}).get("id", ""))
            if chat_id != allowed_chat:
                ignored += 1
                continue

            data_str = str(cq.get("data", ""))
            parts = data_str.split(":", 2)
            action = parts[1] if len(parts) >= 2 else ""
            target = parts[2] if len(parts) >= 3 else (_find_latest_pending_date(queue_root) or "")

            if action == "approve" and target:
                ok = _mutate_bundle_approval(queue_root, target, approval_status="approved")
                reply = f"Approved `{target}` for scheduled LinkedIn publish." if ok else f"Bundle `{target}` not found."
                client.answer_callback_query(cq_id, "Approved")
                client.send_message(reply)
                actions.append(f"approve:{target}")
            elif action == "skip" and target:
                ok = _mutate_bundle_approval(queue_root, target, approval_status="skipped", status_override="skipped")
                reply = f"Skipped `{target}` — it will not be published." if ok else f"Bundle `{target}` not found."
                client.answer_callback_query(cq_id, "Skipped")
                client.send_message(reply)
                actions.append(f"skip:{target}")
            elif action in {"swap_layout", "swap_palette"} and target:
                comp = "layout" if action == "swap_layout" else "palette"
                ok, reply = _swap_curated_component(queue_root, target, comp, design_system_root)
                client.answer_callback_query(cq_id, f"Swapped {comp}" if ok else "Swap failed")
                client.send_message(reply)
                if ok:
                    push_daily_digest(client, target, queue_root=queue_root)
                actions.append(f"{action}:{target}")
            elif action == "pause":
                set_automation_paused(True, automation_state_path)
                client.answer_callback_query(cq_id, "Paused")
                client.send_message("Automation is now *PAUSED*. Send `/resume` to re-enable publishing.")
                actions.append("pause")
            elif action == "resume":
                set_automation_paused(False, automation_state_path)
                client.answer_callback_query(cq_id, "Resumed")
                client.send_message("Automation is now *ACTIVE*.")
                actions.append("resume")
            elif action == "status":
                client.answer_callback_query(cq_id, "Queue status")
                client.send_message(_format_queue_summary(queue_root, automation_state_path))
                actions.append("status")
            else:
                client.answer_callback_query(cq_id, "Unknown action")
            processed += 1

        elif "message" in upd:
            msg = upd["message"]
            chat_id = str((msg.get("chat") or {}).get("id", ""))
            if chat_id != allowed_chat:
                ignored += 1
                continue

            text = str(msg.get("text", "")).strip()
            if not text.startswith("/"):
                continue
            cmd_parts = text.split(maxsplit=1)
            cmd = cmd_parts[0].split("@", 1)[0].lower()
            arg = cmd_parts[1].strip() if len(cmd_parts) > 1 else ""
            target_date = arg if (arg and len(arg) == 10 and arg[4] == "-") else (_find_latest_pending_date(queue_root) or "")

            if cmd in {"/status", "/queue"}:
                client.send_message(_format_queue_summary(queue_root, automation_state_path))
                actions.append(cmd[1:])
            elif cmd == "/pause":
                set_automation_paused(True, automation_state_path)
                client.send_message("Automation *PAUSED*. Scheduled LinkedIn posting is held until `/resume`.")
                actions.append("pause")
            elif cmd == "/resume":
                set_automation_paused(False, automation_state_path)
                client.send_message("Automation *RESUMED*. Scheduled publishing active.")
                actions.append("resume")
            elif cmd == "/approve" and target_date:
                ok = _mutate_bundle_approval(queue_root, target_date, approval_status="approved")
                client.send_message(
                    f"Approved `{target_date}` for publishing." if ok else f"No bundle for `{target_date}`."
                )
                actions.append(f"approve:{target_date}")
            elif cmd == "/skip" and target_date:
                ok = _mutate_bundle_approval(queue_root, target_date, approval_status="skipped", status_override="skipped")
                client.send_message(f"Skipped `{target_date}`." if ok else f"No bundle for `{target_date}`.")
                actions.append(f"skip:{target_date}")
            elif cmd in {"/swap_layout", "/swap_palette"} and target_date:
                comp = "layout" if cmd == "/swap_layout" else "palette"
                ok, reply = _swap_curated_component(queue_root, target_date, comp, design_system_root)
                client.send_message(reply)
                if ok:
                    push_daily_digest(client, target_date, queue_root=queue_root)
                actions.append(f"{cmd[1:]}:{target_date}")
            elif cmd == "/caption" and arg and target_date:
                ok, reply = _update_caption(queue_root, target_date, arg)
                client.send_message(reply)
                actions.append(f"caption:{target_date}")
            else:
                client.send_message(
                    "*Telegram Co-Pilot Commands:*\n"
                    "`/status` `/queue` — list queued decks & state\n"
                    "`/approve [YYYY-MM-DD]` — approve bundle\n"
                    "`/skip [YYYY-MM-DD]` — skip bundle\n"
                    "`/swap_layout [YYYY-MM-DD]` — cycle curated layout\n"
                    "`/swap_palette [YYYY-MM-DD]` — cycle measured style palette\n"
                    "`/caption <text>` — update post caption\n"
                    "`/pause` `/resume` — hold or resume automation"
                )
                actions.append("help")
            processed += 1

    if max_update_id >= 0:
        state["last_update_id"] = max_update_id
        state["updated_at_utc"] = datetime.now(timezone.utc).isoformat()
        _write_json_atomic(state_path, state)

    return {"processed": processed, "ignored": ignored, "actions": actions, "last_update_id": max_update_id}


def run_telegram_polling_loop(
    client: TelegramClient,
    queue_root: Path = Path("queue"),
    design_system_root: Path = Path("design_system"),
    poll_seconds: int = 120,
    get_updates_timeout: int = 15,
) -> dict[str, object]:
    """Poll Telegram Co-Pilot updates for a bounded duration (e.g. Watchtower window)."""
    deadline = time.monotonic() + max(1, poll_seconds)
    total_processed = 0
    all_actions: list[str] = []
    while time.monotonic() < deadline:
        res = process_telegram_updates(
            client=client,
            queue_root=queue_root,
            design_system_root=design_system_root,
            timeout=get_updates_timeout,
        )
        total_processed += int(res["processed"])
        all_actions.extend(list(res["actions"]))
        if time.monotonic() >= deadline:
            break
    return {"processed": total_processed, "actions": all_actions}
