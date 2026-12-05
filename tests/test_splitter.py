import io
import json
from pathlib import Path

from PIL import Image, ImageDraw

from carousel_engine.pinterest.splitter import (
    organize_carousel_library,
    refine_boxes_pixel_by_pixel,
)


def _make_2x2_grid_image(path: Path) -> None:
    # 1000x1200 canvas with neutral gutter (240, 240, 240) and 4 high-contrast colored cards inside
    img = Image.new("RGB", (1000, 1200), (240, 240, 240))
    draw = ImageDraw.Draw(img)
    # Showcase title bar at top
    draw.rectangle([120, 40, 880, 110], fill=(20, 20, 20))
    cards = [
        (60, 160, 480, 640, (12, 24, 48)),
        (520, 160, 940, 640, (30, 60, 40)),
        (60, 680, 480, 1160, (55, 25, 45)),
        (520, 680, 940, 1160, (25, 45, 70)),
    ]
    for x0, y0, x1, y1, col in cards:
        draw.rectangle([x0, y0, x1, y1], fill=col)
        draw.rectangle([x0 + 30, y0 + 40, x1 - 30, y0 + 120], fill=(245, 245, 245))
    img.save(path, format="PNG")


def test_pixel_refiner_snaps_slightly_noisy_vision_boxes(tmp_path: Path):
    grid_path = tmp_path / "grid.png"
    _make_2x2_grid_image(grid_path)
    with Image.open(grid_path) as im:
        # Slightly sloppy 0..1000 boxes (~10px off on edges)
        noisy = [
            [128, 52, 542, 490],
            [128, 510, 542, 950],
            [560, 52, 974, 490],
            [560, 510, 974, 950],
        ]
        refined = refine_boxes_pixel_by_pixel(im, noisy)
    assert len(refined) == 4
    # First card should snap tightly near (60, 160, 480, 640) inside the gutter
    x0, y0, x1, y1 = refined[0]
    assert 55 <= x0 <= 65
    assert 155 <= y0 <= 165
    assert 475 <= x1 <= 485
    assert 635 <= y1 <= 645


def test_organize_carousel_library_splits_multi_and_organizes_single_and_reconciles(tmp_path: Path):
    images_dir = tmp_path / "images"
    images_dir.mkdir(parents=True)
    multi_path = images_dir / "carousel_001_pinterest_aaa.png"
    single_path = images_dir / "carousel_002_postnitro_bbb.png"
    _make_2x2_grid_image(multi_path)
    Image.new("RGB", (800, 1000), (15, 20, 28)).save(single_path)

    lib_idx = tmp_path / "library_index.json"
    lib_idx.write_text(
        json.dumps(
            {
                "total": 3,
                "platforms": {"pinterest": 2, "postnitro": 1},
                "items": [
                    {"item_id": "carousel_001", "platform": "pinterest", "local_path": str(multi_path)},
                    {"item_id": "carousel_002", "platform": "postnitro", "local_path": str(single_path)},
                    {"item_id": "carousel_999", "platform": "pinterest", "local_path": str(images_dir / "deleted.png")},
                ],
            }
        ),
        encoding="utf-8",
    )

    class _StubSplitBackend:
        def analyze_image(self, image_bytes: bytes, mime_type: str, prompt: str) -> str:
            with Image.open(io.BytesIO(image_bytes)) as im:
                w, _h = im.size
            if w > 820:  # 1000x1200 multi grid (preview resized to <=1024; 800x1000 stays 800)
                return json.dumps(
                    {
                        "is_multi_slide": True,
                        "slide_count": 4,
                        "organizer_name": "saas-growth-grid",
                        "category": "b2b-marketing",
                        "layout_type": "upright_grid",
                        "boxes_1000": [
                            [133, 60, 533, 480],
                            [133, 520, 533, 940],
                            [566, 60, 966, 480],
                            [566, 520, 966, 940],
                        ],
                    }
                )
            return json.dumps(
                {
                    "is_multi_slide": False,
                    "slide_count": 1,
                    "organizer_name": "dark-tech-hook",
                    "category": "tech-and-ai",
                    "layout_type": "single_slide",
                    "boxes_1000": [[0, 0, 1000, 1000]],
                }
            )

    org_root = tmp_path / "organized"
    summary = organize_carousel_library(
        images_dir=images_dir,
        organized_root=org_root,
        library_index_path=lib_idx,
        backend=_StubSplitBackend(),
        pace_seconds=0.0,
    )
    assert summary.total_source_images == 2
    assert summary.reconciled_deleted == 1
    assert summary.multi_slide_decks == 1
    assert summary.cropped_sub_slides == 4
    assert summary.single_slides == 1

    deck_dir = org_root / "multi_slide_carousels" / "saas-growth-grid__carousel_001_pinterest"
    assert (deck_dir / "slide_01.png").exists()
    assert (deck_dir / "slide_04.png").exists()
    assert (deck_dir / "deck_meta.json").exists()
    assert (org_root / "single_slides" / "tech-and-ai" / "dark-tech-hook__carousel_002_postnitro.png").exists()
    assert (org_root / "INDEX.md").exists()
