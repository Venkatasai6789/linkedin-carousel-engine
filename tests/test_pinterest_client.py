import io
from pathlib import Path
from PIL import Image
import httpx
import pytest
import respx

from carousel_engine.pinterest.client import (
    PinterestAuthError,
    PinterestClient,
    sync_local_inspirations,
)
from carousel_engine.pinterest.oauth import build_pinterest_auth_url, exchange_pinterest_code


def _png_bytes(color=(30, 40, 60)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), color).save(buf, format="PNG")
    return buf.getvalue()


@respx.mock
def test_sync_board_paginates_selects_highest_res_skips_missing_media_and_dedups(tmp_path: Path):
    respx.get("https://api.pinterest.com/v5/boards/board_1/pins").mock(
        side_effect=[
            httpx.Response(
                200,
                json={
                    "items": [
                        {
                            "id": "pin_100",
                            "title": "Minimal Dark Carousel",
                            "description": "Clean layout",
                            "media": {
                                "images": {
                                    "600x": {"url": "https://img.example/pin100_small.png", "width": 600},
                                    "1200x": {"url": "https://img.example/pin100_large.png", "width": 1200},
                                }
                            },
                        },
                        {
                            "id": "pin_no_img",
                            "title": "Video or empty",
                            "description": "",
                            "media": {"images": {}},
                        },
                    ],
                    "bookmark": "next_page_token",
                },
            ),
            httpx.Response(
                200,
                json={
                    "items": [
                        {
                            "id": "pin_200",
                            "title": "Soft Aura Glass",
                            "description": "Lavender gradient",
                            "media": {
                                "images": {
                                    "originals": {"url": "https://img.example/pin200_orig.png", "width": 1080}
                                }
                            },
                        }
                    ],
                    "bookmark": None,
                },
            ),
        ]
    )
    img1 = respx.get("https://img.example/pin100_large.png").mock(
        return_value=httpx.Response(200, content=_png_bytes((20, 20, 30)))
    )
    img2 = respx.get("https://img.example/pin200_orig.png").mock(
        return_value=httpx.Response(200, content=_png_bytes((240, 240, 250)))
    )

    client = PinterestClient(access_token="pt_test_123")
    dest_dir = tmp_path / "pins"
    first = client.sync_board("board_1", dest_dir=dest_dir)
    assert [p.pin_id for p in first] == ["pin_100", "pin_200"]
    assert first[0].image_url == "https://img.example/pin100_large.png"
    assert first[0].local_path.exists() and first[0].local_path.stat().st_size > 0
    assert img1.called and img2.called

    # Second run should skip already indexed pins without re-downloading images
    respx.get("https://api.pinterest.com/v5/boards/board_1/pins").mock(
        return_value=httpx.Response(
            200,
            json={
                "items": [
                    {
                        "id": "pin_100",
                        "title": "Minimal Dark Carousel",
                        "media": {"images": {"1200x": {"url": "https://img.example/pin100_large.png", "width": 1200}}},
                    }
                ],
                "bookmark": None,
            },
        )
    )
    second = client.sync_board("board_1", dest_dir=dest_dir)
    assert second == []


@respx.mock
@pytest.mark.parametrize("status_code,body", [(401, {"message": "Authentication failed"}), (403, {"code": 2, "message": "PINNER_DATA_ACCESS_DENIED"})])
def test_sync_board_raises_auth_error_on_401_or_403(tmp_path: Path, status_code: int, body: dict):
    respx.get("https://api.pinterest.com/v5/boards/board_1/pins").mock(
        return_value=httpx.Response(status_code, json=body)
    )
    client = PinterestClient(access_token="expired_tok")
    with pytest.raises(PinterestAuthError):
        client.sync_board("board_1", dest_dir=tmp_path / "pins")


def test_sync_local_inspirations_imports_new_images_only(tmp_path: Path):
    source_dir = tmp_path / "inspirations"
    source_dir.mkdir()
    Image.new("RGB", (400, 500), (15, 25, 45)).save(source_dir / "card_a.png")
    Image.new("RGB", (400, 500), (245, 245, 250)).save(source_dir / "card_b.jpg")
    (source_dir / "notes.txt").write_text("ignore", encoding="utf-8")

    index_path = tmp_path / "pins_index.json"
    first = sync_local_inspirations(source_dir, index_path=index_path)
    assert len(first) == 2
    assert all(p.source == "local" for p in first)

    second = sync_local_inspirations(source_dir, index_path=index_path)
    assert second == []


@respx.mock
def test_pinterest_oauth_url_and_code_exchange():
    url = build_pinterest_auth_url(
        client_id="app_123",
        redirect_uri="http://127.0.0.1:8765/callback",
        state="csrf_abc",
    )
    assert "boards%3Aread" in url or "boards:read" in url
    assert "pins%3Aread" in url or "pins:read" in url
    assert "state=csrf_abc" in url

    respx.post("https://api.pinterest.com/v5/oauth/token").mock(
        return_value=httpx.Response(
            200,
            json={
                "access_token": "pin_access_xyz",
                "refresh_token": "pin_refresh_xyz",
                "expires_in": 2592000,
                "refresh_token_expires_in": 5184000,
                "scope": "boards:read,pins:read",
            },
        )
    )
    token_data = exchange_pinterest_code(
        client_id="app_123",
        client_secret="sec_456",
        code="auth_code_9",
        redirect_uri="http://127.0.0.1:8765/callback",
    )
    assert token_data["access_token"] == "pin_access_xyz"
    assert "expires_at" in token_data
