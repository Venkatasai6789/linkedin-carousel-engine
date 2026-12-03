"""Pinterest API v5 board sync and local inspiration folder ingestion."""

import hashlib
import json
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

from carousel_engine.models import PinAsset

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}


class PinterestAPIError(RuntimeError):
    """Base error for Pinterest API failures."""


class PinterestAuthError(PinterestAPIError):
    """Raised on 401/403 token expiration or Trial/Pinner access restriction."""


def _load_index(index_path: Path) -> dict[str, dict[str, Any]]:
    if not index_path.exists():
        return {}
    return json.loads(index_path.read_text(encoding="utf-8"))


def _save_index(index_path: Path, data: dict[str, dict[str, Any]]) -> None:
    index_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = index_path.with_suffix(".json.tmp")
    tmp_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    tmp_path.replace(index_path)


def _pick_highest_res_url(media: dict[str, Any]) -> str | None:
    images = media.get("images") if isinstance(media, dict) else None
    if not isinstance(images, dict) or not images:
        return None
    if isinstance(images.get("originals"), dict) and images["originals"].get("url"):
        return str(images["originals"]["url"])

    best_url: str | None = None
    best_width = -1
    for key, info in images.items():
        if not isinstance(info, dict) or not info.get("url"):
            continue
        width = info.get("width")
        if not isinstance(width, int):
            digits = "".join(ch for ch in str(key) if ch.isdigit())
            width = int(digits) if digits else 0
        if width >= best_width:
            best_width = width
            best_url = str(info["url"])
    return best_url


def _extension_for_url(url: str) -> str:
    suffix = Path(urlparse(url).path).suffix.lower()
    return suffix if suffix in IMAGE_EXTENSIONS else ".png"


class PinterestClient:
    """Client for documented Pinterest API v5 board and pin reading."""

    def __init__(
        self,
        access_token: str,
        base_url: str = "https://api.pinterest.com/v5",
        http_client: httpx.Client | None = None,
    ) -> None:
        self.access_token = access_token
        self.base_url = base_url.rstrip("/")
        self._external_client = http_client

    def _request(self, method: str, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        headers = {
            "Authorization": f"Bearer {self.access_token}",
            "Content-Type": "application/json",
        }
        client = self._external_client or httpx.Client(timeout=30.0)
        close_after = self._external_client is None
        try:
            resp = client.request(method, f"{self.base_url}{path}", headers=headers, params=params)
        finally:
            if close_after:
                client.close()

        if resp.status_code in {401, 403}:
            raise PinterestAuthError(
                f"Pinterest API rejected request ({resp.status_code}): {resp.text}. "
                "Re-run `carousel-engine pinterest-auth` or verify Trial/Business access."
            )
        if resp.status_code >= 400:
            raise PinterestAPIError(f"Pinterest API error ({resp.status_code}): {resp.text}")
        return resp.json()

    def list_boards(self, page_size: int = 25) -> list[dict[str, Any]]:
        payload = self._request("GET", "/boards", params={"page_size": page_size})
        return list(payload.get("items", []))

    def list_board_pins(self, board_id: str, max_pins: int = 50) -> list[dict[str, Any]]:
        pins: list[dict[str, Any]] = []
        bookmark: str | None = None
        while len(pins) < max_pins:
            params: dict[str, Any] = {"page_size": min(50, max_pins - len(pins))}
            if bookmark:
                params["bookmark"] = bookmark
            payload = self._request("GET", f"/boards/{board_id}/pins", params=params)
            items = payload.get("items", [])
            pins.extend(items)
            bookmark = payload.get("bookmark")
            if not bookmark or not items:
                break
        return pins[:max_pins]

    def _download_image(self, url: str, target_path: Path) -> None:
        client = self._external_client or httpx.Client(timeout=30.0, follow_redirects=True)
        close_after = self._external_client is None
        try:
            resp = client.get(url)
        finally:
            if close_after:
                client.close()
        if resp.status_code >= 400 or not resp.content:
            raise PinterestAPIError(f"Failed downloading pin image {url} ({resp.status_code})")
        target_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = target_path.with_suffix(target_path.suffix + ".tmp")
        tmp_path.write_bytes(resp.content)
        tmp_path.replace(target_path)

    def sync_board(
        self,
        board_id: str,
        dest_dir: Path,
        index_path: Path | None = None,
        max_pins: int = 50,
    ) -> list[PinAsset]:
        resolved_index = index_path or (dest_dir / "pins_index.json")
        index = _load_index(resolved_index)
        raw_pins = self.list_board_pins(board_id, max_pins=max_pins)
        synced: list[PinAsset] = []

        for raw in raw_pins:
            pin_id = str(raw.get("id", "")).strip()
            if not pin_id or pin_id in index:
                continue
            image_url = _pick_highest_res_url(raw.get("media") or {})
            if not image_url:
                continue
            ext = _extension_for_url(image_url)
            local_path = dest_dir / f"pin_{pin_id}{ext}"
            self._download_image(image_url, local_path)

            asset = PinAsset(
                pin_id=pin_id,
                source="pinterest_api",
                title=str(raw.get("title") or ""),
                description=str(raw.get("description") or ""),
                image_url=image_url,
                local_path=local_path,
                board_id=board_id,
            )
            index[pin_id] = asset.model_dump(mode="json")
            synced.append(asset)

        _save_index(resolved_index, index)
        return synced


def sync_local_inspirations(source_dir: Path, index_path: Path) -> list[PinAsset]:
    """Ingest locally dropped Pinterest screenshots idempotently."""
    if not source_dir.exists():
        return []
    index = _load_index(index_path)
    imported: list[PinAsset] = []

    for path in sorted(source_dir.iterdir()):
        if not path.is_file() or path.suffix.lower() not in IMAGE_EXTENSIONS:
            continue
        digest = hashlib.sha256(path.read_bytes()).hexdigest()[:12]
        pin_id = f"local_{digest}"
        if pin_id in index:
            continue
        asset = PinAsset(
            pin_id=pin_id,
            source="local",
            title=path.stem,
            description="",
            image_url=None,
            local_path=path,
        )
        index[pin_id] = asset.model_dump(mode="json")
        imported.append(asset)

    _save_index(index_path, index)
    return imported
