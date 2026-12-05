import io
from pathlib import Path

from PIL import Image

from carousel_engine.pinterest.harvester import (
    classify_platform,
    harvest_linkedin_carousels,
    has_carousel_signal,
    is_webdesign_candidate,
    meets_carousel_geometry,
)


def test_webdesign_filter_and_geometry_gate():
    assert is_webdesign_candidate("SaaS Website Landing Page Design", "https://dribbble.com/shots/1") is True
    assert is_webdesign_candidate("Admin Dashboard UI UX Figma", "https://behance.net/gallery/1") is True
    assert is_webdesign_candidate("Mobile App Login Screen", "https://pinterest.com/pin/1") is True
    assert is_webdesign_candidate("LinkedIn Carousel Post Design Template", "https://behance.net/gallery/2") is False

    assert has_carousel_signal("LinkedIn Carousel Post Template", "https://behance.net/gallery/2") is True
    assert has_carousel_signal("Minimalist Living Room Ideas", "https://bhg.com/rooms", "minimalist carousel") is False

    assert meets_carousel_geometry(1080, 1350) is True
    assert meets_carousel_geometry(736, 920) is True
    assert meets_carousel_geometry(1440, 900) is False  # landscape webdesign rejected
    assert meets_carousel_geometry(600, 3000) is False  # multi-slide tall strip rejected
    assert meets_carousel_geometry(236, 295) is False   # tiny thumbnail rejected


def test_platform_classification_and_harvest_deduplication(tmp_path: Path, monkeypatch):
    assert classify_platform("https://i.pinimg.com/originals/a/b/c.jpg") == "pinterest"
    assert classify_platform("https://mir-s3-cdn-cf.behance.net/project_modules/1400/x.jpg") == "behance"
    assert classify_platform("https://cdn.dribbble.com/userupload/x.jpg") == "dribbble"
    assert classify_platform("https://postnitro.ai/images/templates/design/page-1.webp") == "postnitro"

    buf_a = io.BytesIO()
    Image.new("RGB", (1080, 1350), (15, 25, 35)).save(buf_a, format="PNG")
    bytes_a = buf_a.getvalue()

    buf_b = io.BytesIO()
    Image.new("RGB", (900, 1125), (245, 240, 232)).save(buf_b, format="JPEG")
    bytes_b = buf_b.getvalue()

    buf_web = io.BytesIO()
    Image.new("RGB", (1440, 900), (255, 255, 255)).save(buf_web, format="PNG")
    bytes_web = buf_web.getvalue()

    def fake_download(cand, min_width, min_height, min_ratio, max_ratio):
        url = cand["image_url"]
        if "dup" in url or "a.png" in url:
            return dict(cand), bytes_a, 1080, 1350, "png"
        if "b.jpg" in url:
            return dict(cand), bytes_b, 900, 1125, "jpeg"
        if "web.png" in url and meets_carousel_geometry(1440, 900):
            return dict(cand), bytes_web, 1440, 900, "png"
        return None

    monkeypatch.setattr("carousel_engine.pinterest.harvester._download_single_carousel_candidate", fake_download)

    cands = [
        {"image_url": "https://i.pinimg.com/originals/a.png", "title": "LinkedIn Carousel Cover", "source_page_url": "https://pinterest.com/pin/1", "query": "linkedin carousel", "platform": "pinterest"},
        {"image_url": "https://mir-s3-cdn-cf.behance.net/dup.png", "title": "LinkedIn Carousel Duplicate", "source_page_url": "https://behance.net/1", "query": "linkedin carousel", "platform": "behance"},
        {"image_url": "https://cdn.dribbble.com/b.jpg", "title": "B2B Carousel Slide", "source_page_url": "https://dribbble.com/1", "query": "linkedin carousel", "platform": "dribbble"},
        {"image_url": "https://example.com/web.png", "title": "SaaS Landing Page Website", "source_page_url": "https://example.com", "query": "linkedin carousel", "platform": "web"},
    ]

    summary = harvest_linkedin_carousels(
        out_dir=tmp_path / "lib",
        target_count=10,
        candidate_collector=lambda: cands,
    )
    assert summary.total_saved == 2
    assert sum(summary.platforms.values()) == 2
    assert "dribbble" in summary.platforms
    assert "web" not in summary.platforms
    assert (tmp_path / "lib" / "INDEX.md").exists()
    assert summary.index_path.exists()
