import io
from pathlib import Path
from PIL import Image
import httpx
import pytest
import respx

from carousel_engine.pinterest.downloader import (
    LowResolutionPinError,
    PinDownloadError,
    download_pin_from_url,
    filter_portrait_seed_urls,
    scrape_pinterest_search_pins,
    upgrade_pinimg_url,
)


def _img_bytes(size=(1080, 1350), color=(24, 32, 56), fmt="PNG") -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format=fmt)
    return buf.getvalue()


def test_upgrade_pinimg_url_promotes_thumbnail_sizes_to_originals():
    assert upgrade_pinimg_url("https://i.pinimg.com/236x/3e/52/c6/abc.jpg") == (
        "https://i.pinimg.com/originals/3e/52/c6/abc.jpg"
    )
    assert upgrade_pinimg_url("https://i.pinimg.com/736x/ab/cd/ef/xyz.png") == (
        "https://i.pinimg.com/originals/ab/cd/ef/xyz.png"
    )


@respx.mock
def test_download_pin_from_url_prefers_originals_and_enforces_resolution_gate(tmp_path: Path):
    pin_url = "https://in.pinterest.com/pin/837669599484030297/"
    respx.get("https://www.pinterest.com/oembed.json").mock(
        return_value=httpx.Response(
            200,
            json={
                "title": "Clean Carousel Design",
                "thumbnail_url": "https://i.pinimg.com/236x/aa/bb/cc/hash123.jpg",
            },
        )
    )
    respx.get("https://www.pinterest.com/pin/837669599484030297/").mock(
        return_value=httpx.Response(
            200,
            text='<meta property="og:image" content="https://i.pinimg.com/736x/aa/bb/cc/hash123.jpg">',
        )
    )
    respx.get("https://i.pinimg.com/originals/aa/bb/cc/hash123.jpg").mock(
        return_value=httpx.Response(200, content=_img_bytes((1080, 1350)), headers={"content-type": "image/jpeg"})
    )

    asset = download_pin_from_url(pin_url, dest_dir=tmp_path / "pins", min_width=700, min_height=700)
    assert asset.pin_id == "837669599484030297"
    assert asset.image_url == "https://i.pinimg.com/originals/aa/bb/cc/hash123.jpg"
    assert asset.local_path.exists()
    with Image.open(asset.local_path) as im:
        assert im.size == (1080, 1350)


@respx.mock
def test_download_pin_falls_back_to_1200x_or_736x_when_originals_404s_and_rejects_tiny_images(tmp_path: Path):
    pin_url = "https://www.pinterest.com/pin/999111222/"
    respx.get("https://www.pinterest.com/oembed.json").mock(return_value=httpx.Response(404))
    respx.get("https://www.pinterest.com/pin/999111222/").mock(
        return_value=httpx.Response(
            200,
            text='<img src="https://i.pinimg.com/474x/11/22/33/tiny.png">',
        )
    )
    respx.get("https://i.pinimg.com/originals/11/22/33/tiny.png").mock(return_value=httpx.Response(404))
    respx.get("https://i.pinimg.com/1200x/11/22/33/tiny.png").mock(return_value=httpx.Response(404))
    respx.get("https://i.pinimg.com/736x/11/22/33/tiny.png").mock(
        return_value=httpx.Response(200, content=_img_bytes((300, 350)), headers={"content-type": "image/png"})
    )

    with pytest.raises(LowResolutionPinError):
        download_pin_from_url(pin_url, dest_dir=tmp_path / "pins", min_width=700, min_height=700)


def test_download_pin_rejects_invalid_url(tmp_path: Path):
    with pytest.raises(PinDownloadError):
        download_pin_from_url("https://example.com/not-pinterest", dest_dir=tmp_path)


def test_filter_portrait_seed_urls_drops_landscape_and_avatars():
    items = [
        {"src": "https://i.pinimg.com/75x75_RS/aa/bb/avatar.jpg", "w": 75, "h": 75},
        {"src": "https://i.pinimg.com/236x/11/22/banner.jpg", "w": 236, "h": 140},
        {"src": "https://i.pinimg.com/236x/33/44/portrait.jpg", "w": 236, "h": 295},
        {"src": "https://i.pinimg.com/236x/33/44/portrait.jpg", "w": 236, "h": 295},
    ]
    assert filter_portrait_seed_urls(items, portrait_only=True) == [
        "https://i.pinimg.com/236x/33/44/portrait.jpg"
    ]


@respx.mock
def test_scrape_pinterest_search_pins_upgrades_to_originals_and_enforces_portrait_gate(tmp_path: Path):
    respx.get("https://i.pinimg.com/originals/aa/11/slide_one.jpg").mock(
        return_value=httpx.Response(200, content=_img_bytes((1080, 1350)), headers={"content-type": "image/jpeg"})
    )
    respx.get("https://i.pinimg.com/originals/bb/22/too_small.jpg").mock(
        return_value=httpx.Response(200, content=_img_bytes((400, 500)), headers={"content-type": "image/jpeg"})
    )

    def _stub_collector(query: str) -> list[str]:
        return [
            "https://i.pinimg.com/236x/aa/11/slide_one.jpg",
            "https://i.pinimg.com/236x/bb/22/too_small.jpg",
        ]

    assets = scrape_pinterest_search_pins(
        queries=["tech carousel slide"],
        dest_dir=tmp_path / "scraped",
        limit_per_query=5,
        portrait_only=True,
        min_width=700,
        min_height=700,
        dom_collector=_stub_collector,
    )
    assert len(assets) == 1
    assert assets[0].image_url == "https://i.pinimg.com/originals/aa/11/slide_one.jpg"
    with Image.open(assets[0].local_path) as im:
        assert im.size == (1080, 1350)
