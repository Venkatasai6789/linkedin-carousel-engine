"""Telegram Co-Pilot bot integration for hands-free LinkedIn carousel automation."""

from .bot import TelegramClient, TelegramConfig, TelegramError
from .copilot import (
    DEFAULT_AUTOMATION_STATE_PATH,
    DEFAULT_TELEGRAM_STATE_PATH,
    build_approval_keyboard,
    is_automation_paused,
    process_telegram_updates,
    push_daily_digest,
    run_telegram_polling_loop,
    set_automation_paused,
)

__all__ = [
    "DEFAULT_AUTOMATION_STATE_PATH",
    "DEFAULT_TELEGRAM_STATE_PATH",
    "TelegramClient",
    "TelegramConfig",
    "TelegramError",
    "build_approval_keyboard",
    "is_automation_paused",
    "process_telegram_updates",
    "push_daily_digest",
    "run_telegram_polling_loop",
    "set_automation_paused",
]
