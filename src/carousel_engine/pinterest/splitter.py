"""Pixel-by-pixel + Gemini Vision splitter and organizer for multi-slide LinkedIn carousel images."""

from __future__ import annotations

import io
import json
from pathlib import Path
import re
import time
from typing import Literal, Protocol

from PIL import Image, ImageFilter
from pydantic import BaseModel, Field

from carousel_engine.config import generate_with_model_fallback, strip_code_fences

_SAFE_SLUG_RE = re.compile(r"[^a-z0-9-]+")


def _slugify(raw: str, fallback: str = "carousel-deck") -> str:
    cleaned = _SAFE_SLUG_RE.sub("-", (raw or "").strip().lower()).strip("-")
    return cleaned[:64] or fallback


class SplitAnalysis(BaseModel):
    is_multi_slide: bool = False
    slide_count: int = 1
    organizer_name: str = "linkedin-carousel"
    category: str = "general"
    layout_type: Literal["single_slide", "upright_grid", "tilted_collage"] = "single_slide"
    boxes_1000: list[list[int]] = Field(default_factory=list)


class OrganizedDeckRecord(BaseModel):
    source_id: str
    source_image: Path
    organizer_name: str
    category: str
    is_multi_slide: bool
    layout_type: str
    folder_path: Path
    slide_paths: list[Path] = Field(default_factory=list)
    sub_slide_count: int = 1


class OrganizeLibrarySummary(BaseModel):
    total_source_images: int
    reconciled_deleted: int = 0
    multi_slide_decks: int
    cropped_sub_slides: int
    single_slides: int
    organized_root: Path
    index_path: Path


class SplitVisionBackend(Protocol):
    def analyze_image(self, image_bytes: bytes, mime_type: str, prompt: str) -> str: ...


class GeminiSplitVisionBackend:
    """Free-tier Gemini Vision analyzer classifying single vs multi-slide carousel grids + sub-slide boxes."""

    def __init__(self, api_key: str, model: str = "gemini-2.5-flash") -> None:
        from google import genai

        self._client = genai.Client(api_key=api_key)
        self._model = model

    def analyze_image(self, image_bytes: bytes, mime_type: str, prompt: str) -> str:
        from google.genai import types

        cfg = types.GenerateContentConfig(response_mime_type="application/json")
        resp = generate_with_model_fallback(
            self._client,
            (self._model, "gemini-2.5-flash-lite", "gemini-3.8-flash"),
            contents=[
                types.Part.from_bytes(data=image_bytes, mime_type=mime_type),
                prompt,
            ],
            config=cfg,
            error_cls=RuntimeError,
            max_attempts=3,
            retry_delay_seconds=4.0,
        )
        return resp.text or ""


_SPLIT_PROMPT = """Inspect this LinkedIn / social carousel design image carefully.
Determine if it shows:
- ONE single carousel slide (`is_multi_slide: false`, `layout_type: "single_slide"`), OR
- MULTIPLE individual carousel slides arranged in one showcase/grid image (`is_multi_slide: true`, e.g., 2x2, 3x2, 2x3, 3x3, 3x4).

Important distinction:
- If it is ONE slide that happens to contain smaller UI bullets, metric tiles, or an inner preview mockup card, set `is_multi_slide: false` and `slide_count: 1`.
- Only set `is_multi_slide: true` when there are 2 or more separate full carousel slide cards arranged together.

Return ONLY valid JSON with:
{
  "is_multi_slide": bool,
  "slide_count": int,
  "organizer_name": "descriptive-kebab-case-topic-slug (from slide topic/headline, 2-5 words, avoid generic words like pin or image)",
  "category": "one of: b2b-marketing | personal-branding | tech-and-ai | ui-ux-design | business-growth | educational | editorial-typography",
  "layout_type": "single_slide | upright_grid | tilted_collage",
  "boxes_1000": [[ymin, xmin, ymax, xmax], ...]
}

Rules for `boxes_1000`:
- Coordinates are integers 0..1000 `[ymin, xmin, ymax, xmax]` in reading order (top-to-bottom rows, left-to-right columns).
- For `is_multi_slide: true`, return tight bounding boxes for EVERY individual slide card excluding showcase titles/headers/footers and inter-card gutters.
- For `is_multi_slide: false`, if the single slide has a large decorative outer border/frame around it, return 1 tight box `[ymin, xmin, ymax, xmax]` around the slide card; otherwise return `[[0, 0, 1000, 1000]]`.
"""


def _box_iou(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> float:
    ax0, ay0, ax1, ay1 = a
    bx0, by0, bx1, by1 = b
    ix0, iy0 = max(ax0, bx0), max(ay0, by0)
    ix1, iy1 = min(ax1, bx1), min(ay1, by1)
    if ix1 <= ix0 or iy1 <= iy0:
        return 0.0
    inter = (ix1 - ix0) * (iy1 - iy0)
    area_a = max(1, (ax1 - ax0) * (ay1 - ay0))
    area_b = max(1, (bx1 - bx0) * (by1 - by0))
    return inter / float(area_a + area_b - inter)


def _row_matches_gutter(rgb: Image.Image, y: int, x0: int, x1: int, gutter_rgb: tuple[int, int, int]) -> bool:
    """Return True if row slice matches uniform outer gutter color and has low internal spread."""
    step = max(1, (x1 - x0) // 60)
    xs = list(range(x0, x1, step))
    if not xs:
        return False
    pixels = [rgb.getpixel((x, y)) for x in xs]
    rs = sorted(p[0] for p in pixels)
    gs = sorted(p[1] for p in pixels)
    bs = sorted(p[2] for p in pixels)
    n = len(xs)
    lo, hi = max(0, n // 10), min(n - 1, (9 * n) // 10)
    robust_spread = (rs[hi] - rs[lo]) + (gs[hi] - gs[lo]) + (bs[hi] - bs[lo])
    med = (rs[n // 2], gs[n // 2], bs[n // 2])
    dist = abs(med[0] - gutter_rgb[0]) + abs(med[1] - gutter_rgb[1]) + abs(med[2] - gutter_rgb[2])
    return robust_spread <= 28 and dist <= 42


def _col_matches_gutter(rgb: Image.Image, x: int, y0: int, y1: int, gutter_rgb: tuple[int, int, int]) -> bool:
    """Return True if column slice matches uniform outer gutter color and has low internal spread."""
    step = max(1, (y1 - y0) // 60)
    ys = list(range(y0, y1, step))
    if not ys:
        return False
    pixels = [rgb.getpixel((x, y)) for y in ys]
    rs = sorted(p[0] for p in pixels)
    gs = sorted(p[1] for p in pixels)
    bs = sorted(p[2] for p in pixels)
    n = len(ys)
    lo, hi = max(0, n // 10), min(n - 1, (9 * n) // 10)
    robust_spread = (rs[hi] - rs[lo]) + (gs[hi] - gs[lo]) + (bs[hi] - bs[lo])
    med = (rs[n // 2], gs[n // 2], bs[n // 2])
    dist = abs(med[0] - gutter_rgb[0]) + abs(med[1] - gutter_rgb[1]) + abs(med[2] - gutter_rgb[2])
    return robust_spread <= 28 and dist <= 42


def refine_boxes_pixel_by_pixel(
    img: Image.Image,
    boxes_1000: list[list[int]],
    min_box_w: int = 90,
    min_box_h: int = 110,
) -> list[tuple[int, int, int, int]]:
    """Snap Vision-proposed sub-slide boxes pixel-by-pixel onto exact card gutter boundaries."""
    rgb = img.convert("RGB")
    w, h = rgb.size

    raw_boxes: list[tuple[int, int, int, int]] = []
    for box in boxes_1000:
        if len(box) != 4:
            continue
        ymin, xmin, ymax, xmax = [int(v) for v in box]
        x0 = max(0, min(w - 1, round(xmin * w / 1000.0)))
        y0 = max(0, min(h - 1, round(ymin * h / 1000.0)))
        x1 = max(x0 + 1, min(w, round(xmax * w / 1000.0)))
        y1 = max(y0 + 1, min(h, round(ymax * h / 1000.0)))
        if (x1 - x0) >= min_box_w and (y1 - y0) >= min_box_h:
            raw_boxes.append((x0, y0, x1, y1))

    if not raw_boxes:
        return []

    refined: list[tuple[int, int, int, int]] = []
    margin_search = max(8, min(28, int(min(w, h) * 0.022)))

    # Estimate global showcase gutter color from outer image perimeter medians
    border_samples = (
        [rgb.getpixel((x, 2)) for x in range(0, w, max(1, w // 25))]
        + [rgb.getpixel((x, h - 3)) for x in range(0, w, max(1, w // 25))]
        + [rgb.getpixel((2, y)) for y in range(0, h, max(1, h // 25))]
        + [rgb.getpixel((w - 3, y)) for y in range(0, h, max(1, h // 25))]
    )
    gutter_rgb = (
        sorted(p[0] for p in border_samples)[len(border_samples) // 2],
        sorted(p[1] for p in border_samples)[len(border_samples) // 2],
        sorted(p[2] for p in border_samples)[len(border_samples) // 2],
    )

    for x0, y0, x1, y1 in raw_boxes:
        best_y0 = y0
        top_gutter_rows = [
            yy
            for yy in range(max(0, y0 - margin_search), min(y1 - min_box_h, y0 + margin_search + 1))
            if _row_matches_gutter(rgb, yy, x0 + 6, max(x0 + 12, x1 - 6), gutter_rgb)
        ]
        if top_gutter_rows:
            near_gutter = [yy for yy in top_gutter_rows if yy <= y0 + margin_search // 2]
            if near_gutter:
                best_y0 = min(y1 - min_box_h, max(near_gutter) + 1)

        best_y1 = y1
        bot_gutter_rows = [
            yy
            for yy in range(max(best_y0 + min_box_h, y1 - margin_search), min(h, y1 + margin_search + 1))
            if yy < h and _row_matches_gutter(rgb, yy, x0 + 6, max(x0 + 12, x1 - 6), gutter_rgb)
        ]
        if bot_gutter_rows:
            near_gutter = [yy for yy in bot_gutter_rows if yy >= y1 - margin_search // 2]
            if near_gutter:
                best_y1 = max(best_y0 + min_box_h, min(near_gutter))

        best_x0 = x0
        left_gutter_cols = [
            xx
            for xx in range(max(0, x0 - margin_search), min(x1 - min_box_w, x0 + margin_search + 1))
            if _col_matches_gutter(rgb, xx, best_y0 + 6, max(best_y0 + 12, best_y1 - 6), gutter_rgb)
        ]
        if left_gutter_cols:
            near_gutter = [xx for xx in left_gutter_cols if xx <= x0 + margin_search // 2]
            if near_gutter:
                best_x0 = min(x1 - min_box_w, max(near_gutter) + 1)

        best_x1 = x1
        right_gutter_cols = [
            xx
            for xx in range(max(best_x0 + min_box_w, x1 - margin_search), min(w, x1 + margin_search + 1))
            if xx < w and _col_matches_gutter(rgb, xx, best_y0 + 6, max(best_y0 + 12, best_y1 - 6), gutter_rgb)
        ]
        if right_gutter_cols:
            near_gutter = [xx for xx in right_gutter_cols if xx >= x1 - margin_search // 2]
            if near_gutter:
                best_x1 = max(best_x0 + min_box_w, min(near_gutter))

        cand_box = (best_x0, best_y0, best_x1, best_y1)
        if (cand_box[2] - cand_box[0]) >= min_box_w and (cand_box[3] - cand_box[1]) >= min_box_h:
            if not any(_box_iou(cand_box, kept) > 0.45 for kept in refined):
                refined.append(cand_box)

    if refined:
        avg_h = sum(b[3] - b[1] for b in refined) / len(refined)
        row_tol = max(20, int(avg_h * 0.45))
        refined.sort(key=lambda b: (b[1] // row_tol, b[0]))
    return refined


def _encode_preview_jpeg(img: Image.Image, max_dim: int = 1024) -> bytes:
    rgb = img.convert("RGB")
    if max(rgb.size) > max_dim:
        rgb.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    rgb.save(buf, format="JPEG", quality=85)
    return buf.getvalue()


def analyze_image_for_splitting(
    image_path: Path,
    backend: SplitVisionBackend,
) -> SplitAnalysis:
    """Classify single vs multi-slide carousel image and propose organizer name + bounding boxes."""
    with Image.open(image_path) as im:
        preview_bytes = _encode_preview_jpeg(im, max_dim=1024)
    raw = backend.analyze_image(preview_bytes, "image/jpeg", _SPLIT_PROMPT)
    data = json.loads(strip_code_fences(raw))
    parsed = SplitAnalysis.model_validate(data)
    parsed = parsed.model_copy(
        update={
            "organizer_name": _slugify(parsed.organizer_name, fallback=_slugify(image_path.stem)),
            "category": _slugify(parsed.category, fallback="general"),
        }
    )
    return parsed


def reconcile_library_index(
    images_dir: Path,
    library_index_path: Path,
) -> int:
    """Sync library_index.json with remaining files in images_dir after manual deletion."""
    if not library_index_path.exists():
        return 0
    raw = json.loads(library_index_path.read_text(encoding="utf-8"))
    old_items = raw.get("items", [])
    kept = [it for it in old_items if Path(it["local_path"]).exists()]
    removed = len(old_items) - len(kept)
    if removed > 0:
        plats: dict[str, int] = {}
        for it in kept:
            p = str(it.get("platform", "web"))
            plats[p] = plats.get(p, 0) + 1
        library_index_path.write_text(
            json.dumps({"total": len(kept), "platforms": plats, "items": kept}, indent=2),
            encoding="utf-8",
        )
    return removed


def organize_carousel_library(
    images_dir: Path = Path("assets/carousel_library/images"),
    organized_root: Path = Path("assets/carousel_library/organized"),
    library_index_path: Path = Path("assets/carousel_library/library_index.json"),
    backend: SplitVisionBackend | None = None,
    api_key: str | None = None,
    pace_seconds: float = 1.2,
    force: bool = False,
) -> OrganizeLibrarySummary:
    """Analyze every image pixel-by-pixel + via Vision, split multi-slide decks into organized folders, and index all slides."""
    reconciled_deleted = reconcile_library_index(images_dir, library_index_path)

    valid_exts = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
    source_files = sorted(
        p for p in images_dir.iterdir() if p.is_file() and p.suffix.lower() in valid_exts
    )
    organized_root.mkdir(parents=True, exist_ok=True)
    multi_root = organized_root / "multi_slide_carousels"
    single_root = organized_root / "single_slides"
    multi_root.mkdir(parents=True, exist_ok=True)
    single_root.mkdir(parents=True, exist_ok=True)

    cache_path = organized_root / "_analysis_cache.json"
    cache: dict[str, dict] = {}
    if not force and cache_path.exists():
        try:
            cache = json.loads(cache_path.read_text(encoding="utf-8"))
        except Exception:
            cache = {}

    if backend is None:
        resolved_key = (api_key or "").strip()
        if not resolved_key:
            raise RuntimeError("GEMINI_API_KEY or SplitVisionBackend is required for organize_carousel_library.")
        backend = GeminiSplitVisionBackend(api_key=resolved_key)

    records: list[OrganizedDeckRecord] = []
    used_multi_folders: set[str] = set()
    used_single_names: set[str] = set()
    cropped_sub_slides = 0
    multi_count = 0
    single_count = 0

    for idx, src_path in enumerate(source_files):
        source_id = "_".join(src_path.stem.split("_")[:3]) or src_path.stem
        cached_row = cache.get(src_path.name)
        if cached_row is not None and not force:
            analysis = SplitAnalysis.model_validate(cached_row)
        else:
            analysis = analyze_image_for_splitting(src_path, backend=backend)
            cache[src_path.name] = json.loads(analysis.model_dump_json())
            cache_path.write_text(json.dumps(cache, indent=2), encoding="utf-8")
            if pace_seconds > 0 and idx + 1 < len(source_files):
                time.sleep(pace_seconds)

        with Image.open(src_path) as im:
            rgb = im.convert("RGB")
            orig_w, orig_h = rgb.size
            refined_boxes = refine_boxes_pixel_by_pixel(rgb, analysis.boxes_1000)

            is_multi = analysis.is_multi_slide and len(refined_boxes) >= 2
            if is_multi:
                base_folder = f"{analysis.organizer_name}__{source_id}"
                folder_name = base_folder
                if folder_name in used_multi_folders:
                    folder_name = f"{base_folder}_{idx + 1}"
                used_multi_folders.add(folder_name)
                deck_dir = multi_root / folder_name
                deck_dir.mkdir(parents=True, exist_ok=True)

                slide_paths: list[Path] = []
                for s_idx, (x0, y0, x1, y1) in enumerate(refined_boxes, start=1):
                    crop = rgb.crop((x0, y0, x1, y1))
                    out_slide = deck_dir / f"slide_{s_idx:02d}.png"
                    crop.save(out_slide, format="PNG")
                    slide_paths.append(out_slide)

                (deck_dir / "deck_meta.json").write_text(
                    json.dumps(
                        {
                            "source_id": source_id,
                            "source_image": str(src_path),
                            "organizer_name": analysis.organizer_name,
                            "category": analysis.category,
                            "layout_type": analysis.layout_type,
                            "slide_count": len(slide_paths),
                            "boxes_px": refined_boxes,
                        },
                        indent=2,
                    ),
                    encoding="utf-8",
                )
                multi_count += 1
                cropped_sub_slides += len(slide_paths)
                records.append(
                    OrganizedDeckRecord(
                        source_id=source_id,
                        source_image=src_path,
                        organizer_name=analysis.organizer_name,
                        category=analysis.category,
                        is_multi_slide=True,
                        layout_type=analysis.layout_type,
                        folder_path=deck_dir,
                        slide_paths=slide_paths,
                        sub_slide_count=len(slide_paths),
                    )
                )
            else:
                cat_dir = single_root / (analysis.category or "general")
                cat_dir.mkdir(parents=True, exist_ok=True)
                base_name = f"{analysis.organizer_name}__{source_id}"
                fname = f"{base_name}.png"
                if fname in used_single_names:
                    fname = f"{base_name}_{idx + 1}.png"
                used_single_names.add(fname)
                out_single = cat_dir / fname

                if len(refined_boxes) == 1:
                    bx0, by0, bx1, by1 = refined_boxes[0]
                    # Only crop single-slide showcase margins if crop keeps >= 65% of each axis
                    if (bx1 - bx0) >= orig_w * 0.65 and (by1 - by0) >= orig_h * 0.65:
                        out_img = rgb.crop((bx0, by0, bx1, by1))
                    else:
                        out_img = rgb
                else:
                    out_img = rgb
                out_img.save(out_single, format="PNG")
                single_count += 1
                records.append(
                    OrganizedDeckRecord(
                        source_id=source_id,
                        source_image=src_path,
                        organizer_name=analysis.organizer_name,
                        category=analysis.category,
                        is_multi_slide=False,
                        layout_type="single_slide",
                        folder_path=cat_dir,
                        slide_paths=[out_single],
                        sub_slide_count=1,
                    )
                )

    index_json = organized_root / "organized_index.json"
    index_json.write_text(
        json.dumps(
            {
                "total_source_images": len(source_files),
                "reconciled_deleted": reconciled_deleted,
                "multi_slide_decks": multi_count,
                "cropped_sub_slides": cropped_sub_slides,
                "single_slides": single_count,
                "total_usable_slides": cropped_sub_slides + single_count,
                "items": [json.loads(r.model_dump_json()) for r in records],
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    md_lines = [
        "# Organized LinkedIn Carousel Library",
        "",
        f"- **Source images analyzed:** {len(source_files)} (removed {reconciled_deleted} deleted entries from index)",
        f"- **Multi-slide carousel decks split:** {multi_count} decks → **{cropped_sub_slides} cropped individual slides**",
        f"- **Standalone single-slide designs:** {single_count}",
        f"- **Total organized individual slides ready for design reference:** **{cropped_sub_slides + single_count}**",
        "",
        "## Split Multi-Slide Carousel Decks (`multi_slide_carousels/<organizer_name>/`)",
        "",
        "| Deck Folder | Category | Slides | Source Image |",
        "| :--- | :--- | ---: | :--- |",
    ]
    for r in records:
        if r.is_multi_slide:
            md_lines.append(
                f"| `{r.folder_path.name}` | `{r.category}` | {r.sub_slide_count} | `{r.source_image.name}` |"
            )
    md_lines.extend(
        [
            "",
            "## Standalone Single Slides (`single_slides/<category>/`)",
            "",
            "| Category | Count |",
            "| :--- | ---: |",
        ]
    )
    cat_counts: dict[str, int] = {}
    for r in records:
        if not r.is_multi_slide:
            cat_counts[r.category] = cat_counts.get(r.category, 0) + 1
    for cat, cnt in sorted(cat_counts.items(), key=lambda kv: (-kv[1], kv[0])):
        md_lines.append(f"| `{cat}` | {cnt} |")

    (organized_root / "INDEX.md").write_text("\n".join(md_lines) + "\n", encoding="utf-8")

    return OrganizeLibrarySummary(
        total_source_images=len(source_files),
        reconciled_deleted=reconciled_deleted,
        multi_slide_decks=multi_count,
        cropped_sub_slides=cropped_sub_slides,
        single_slides=single_count,
        organized_root=organized_root,
        index_path=index_json,
    )
