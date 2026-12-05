"""Telegram Bot HTTP API client for interactive hands-free carousel Co-Pilot workflows."""

from __future__ import annotations

import json
import os
from pathlib import Path

import httpx
from pydantic import BaseModel


class TelegramError(RuntimeError):
    """Raised when Telegram Bot API returns an HTTP or API-level failure."""


class TelegramConfig(BaseModel):
    bot_token: str
    allowed_chat_id: str
    base_url: str = "https://api.telegram.org"

    @classmethod
    def from_env(cls) -> "TelegramConfig | None":
        token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
        chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
        if not token or not chat_id:
            return None
        return cls(bot_token=token, allowed_chat_id=chat_id)


class TelegramClient:
    """Thin typed client wrapping Telegram Bot API endpoints via httpx."""

    def __init__(self, config: TelegramConfig, timeout: float = 30.0) -> None:
        self.config = config
        self._timeout = timeout
        self._api_root = f"{config.base_url.rstrip('/')}/bot{config.bot_token}"

    def _request_json(self, method: str, payload: dict[str, object]) -> dict:
        with httpx.Client(timeout=self._timeout) as client:
            resp = client.post(f"{self._api_root}/{method}", json=payload)
        if resp.status_code >= 400:
            raise TelegramError(f"Telegram HTTP {resp.status_code} on {method}: {resp.text[:300]}")
        data = resp.json()
        if not data.get("ok"):
            raise TelegramError(f"Telegram API error on {method}: {data}")
        return data

    def send_message(
        self,
        text: str,
        reply_markup: dict[str, object] | None = None,
        parse_mode: str = "Markdown",
        chat_id: str | None = None,
    ) -> dict:
        payload: dict[str, object] = {
            "chat_id": str(chat_id or self.config.allowed_chat_id),
            "text": text[:4096],
            "parse_mode": parse_mode,
        }
        if reply_markup is not None:
            payload["reply_markup"] = reply_markup
        return self._request_json("sendMessage", payload)

    def send_photo(self, photo_path: Path, caption: str = "", chat_id: str | None = None) -> dict:
        target = str(chat_id or self.config.allowed_chat_id)
        with httpx.Client(timeout=self._timeout) as client, photo_path.open("rb") as fh:
            resp = client.post(
                f"{self._api_root}/sendPhoto",
                data={"chat_id": target, "caption": caption[:1024]},
                files={"photo": (photo_path.name, fh, "image/png")},
            )
        if resp.status_code >= 400:
            raise TelegramError(f"Telegram sendPhoto HTTP {resp.status_code}: {resp.text[:300]}")
        data = resp.json()
        if not data.get("ok"):
            raise TelegramError(f"Telegram sendPhoto error: {data}")
        return data

    def send_media_group(self, photo_paths: list[Path], caption: str = "", chat_id: str | None = None) -> dict:
        paths = [p for p in photo_paths if p.exists()][:10]
        if not paths:
            raise ValueError("send_media_group requires at least one existing photo path.")
        if len(paths) == 1:
            return self.send_photo(paths[0], caption=caption, chat_id=chat_id)

        target = str(chat_id or self.config.allowed_chat_id)
        media: list[dict[str, object]] = []
        files: dict[str, tuple[str, bytes, str]] = {}
        for idx, p in enumerate(paths):
            attach = f"slide_{idx}"
            entry: dict[str, object] = {"type": "photo", "media": f"attach://{attach}"}
            if idx == 0 and caption:
                entry["caption"] = caption[:1024]
            media.append(entry)
            files[attach] = (p.name, p.read_bytes(), "image/png")

        with httpx.Client(timeout=self._timeout) as client:
            resp = client.post(
                f"{self._api_root}/sendMediaGroup",
                data={"chat_id": target, "media": json.dumps(media)},
                files=files,
            )
        if resp.status_code >= 400:
            raise TelegramError(f"Telegram sendMediaGroup HTTP {resp.status_code}: {resp.text[:300]}")
        data = resp.json()
        if not data.get("ok"):
            raise TelegramError(f"Telegram sendMediaGroup error: {data}")
        return data

    def send_document(self, doc_path: Path, caption: str = "", chat_id: str | None = None) -> dict:
        target = str(chat_id or self.config.allowed_chat_id)
        with httpx.Client(timeout=self._timeout) as client, doc_path.open("rb") as fh:
            resp = client.post(
                f"{self._api_root}/sendDocument",
                data={"chat_id": target, "caption": caption[:1024]},
                files={"document": (doc_path.name, fh, "application/pdf")},
            )
        if resp.status_code >= 400:
            raise TelegramError(f"Telegram sendDocument HTTP {resp.status_code}: {resp.text[:300]}")
        data = resp.json()
        if not data.get("ok"):
            raise TelegramError(f"Telegram sendDocument error: {data}")
        return data

    def get_updates(self, offset: int | None = None, timeout: int = 0) -> list[dict]:
        payload: dict[str, object] = {
            "timeout": max(0, int(timeout)),
            "allowed_updates": ["message", "callback_query"],
        }
        if offset is not None:
            payload["offset"] = int(offset)
        data = self._request_json("getUpdates", payload)
        return list(data.get("result", []))

    def answer_callback_query(self, callback_query_id: str, text: str = "") -> dict:
        return self._request_json(
            "answerCallbackQuery",
            {"callback_query_id": callback_query_id, "text": text[:200]},
        )

    def edit_message_reply_markup(
        self,
        message_id: int,
        reply_markup: dict[str, object] | None = None,
        chat_id: str | None = None,
    ) -> dict:
        payload: dict[str, object] = {
            "chat_id": str(chat_id or self.config.allowed_chat_id),
            "message_id": int(message_id),
        }
        if reply_markup is not None:
            payload["reply_markup"] = reply_markup
        return self._request_json("editMessageReplyMarkup", payload)
