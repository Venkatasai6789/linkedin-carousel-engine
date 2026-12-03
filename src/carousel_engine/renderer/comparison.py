"""Side-by-side comparison board generator and palette fidelity verifier."""

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

from carousel_engine.config import hex_to_rgb, relative_luminance
from carousel_engine.models import ComparisonReport, FluxCarouselJob, LayoutBlueprint, PaletteSpec, PinAsset


def _load_font(size: int) -> ImageFont.ImageFont | ImageFont.FreeTypeFont:
    for candidate in ("arialbd.ttf", "arial.ttf", "DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(candidate, size=size)
        except OSError:
            continue
    return ImageFont.load_default()


def _rgb_distance(a: tuple[int, int, int], b: tuple[int, int, int]) -> float:
    return sum((x - y) ** 2 for x, y in zip(a, b)) ** 0.5


def _verify_swatches_in_slides(slide_paths: list[Path], palette: PaletteSpec, tol: float = 28.0) -> tuple[float, list[str]]:
    targets = {
        "bg_canvas": hex_to_rgb(palette.bg_canvas),
        "accent": hex_to_rgb(palette.accent),
        "text_primary": hex_to_rgb(palette.text_primary),
    }
    sampled_pixels: set[tuple[int, int, int]] = set()
    for path in slide_paths[:3]:
        with Image.open(path) as raw:
            thumb = raw.convert("RGB")
            thumb.thumbnail((180, 225), Image.Resampling.NEAREST)
            sampled_pixels.update(thumb.getdata())

    missing: list[str] = []
    for role, rgb in targets.items():
        if not any(_rgb_distance(px, rgb) <= tol for px in sampled_pixels):
            missing.append(f"{role}:{getattr(palette, role)}")

    matched = len(targets) - len(missing)
    return matched / len(targets), missing


def _paste_framed(canvas: Image.Image, img_path: Path, box: tuple[int, int, int, int], border_color: tuple[int, int, int]) -> None:
    x0, y0, w, h = box
    with Image.open(img_path) as raw:
        contained = ImageOps.contain(raw.convert("RGB"), (w - 12, h - 12), method=Image.Resampling.LANCZOS)
    draw = ImageDraw.Draw(canvas)
    draw.rounded_rectangle([x0, y0, x0 + w, y0 + h], radius=14, fill=(24, 28, 38), outline=border_color, width=2)
    ox = x0 + (w - contained.width) // 2
    oy = y0 + (h - contained.height) // 2
    canvas.paste(contained, (ox, oy))


def build_comparison_sheet(
    layout_pin: PinAsset,
    palette_pin: PinAsset,
    blueprint: LayoutBlueprint,
    palette: PaletteSpec,
    slide_paths: list[Path],
    qa_passed: bool,
    out_dir: Path,
) -> ComparisonReport:
    out_dir.mkdir(parents=True, exist_ok=True)
    match_ratio, missing = _verify_swatches_in_slides(slide_paths, palette)

    sheet_w, sheet_h = 1920, 1020
    canvas = Image.new("RGB", (sheet_w, sheet_h), (14, 17, 24))
    draw = ImageDraw.Draw(canvas)
    title_font = _load_font(24)
    label_font = _load_font(19)
    small_font = _load_font(15)

    qa_tag = "QA PASS" if qa_passed else "QA FAIL"
    header = (
        f"INSPIRATION -> GENERATED COMPARISON  |  Topic Pillar: {palette.pillar.value}  "
        f"|  Archetype: {blueprint.archetype}  |  Palette Match: {match_ratio * 100:.0f}%  |  {qa_tag}"
    )
    draw.text((40, 28), header, fill=(241, 245, 249), font=title_font)
    draw.line([(40, 72), (sheet_w - 40, 72)], fill=(45, 55, 72), width=2)

    # 5 columns across 1920px: Layout Pin | Palette Pin | Slide 1 | Slide 3 | Final Slide
    col_w = 344
    gap = 28
    top_y = 135
    card_h = 460
    start_x = 40

    draw.text((start_x, 96), "1. LAYOUT INSPIRATION", fill=(148, 163, 184), font=label_font)
    _paste_framed(canvas, layout_pin.local_path, (start_x, top_y, col_w, card_h), (71, 85, 105))
    bp_lines = [
        f"Pin: {layout_pin.pin_id[:26]}",
        f"Archetype: {blueprint.archetype}",
        f"Effect: {blueprint.background_effect}",
        f"Align: {blueprint.header_alignment} | Pad: {blueprint.padding_px}px",
        f"Badge: {blueprint.badge_style} | Slot: {blueprint.artwork_slot}",
        f"Collage Isolated: {blueprint.was_collage_isolated}",
    ]
    for idx, line in enumerate(bp_lines):
        draw.text((start_x, top_y + card_h + 18 + idx * 28), line, fill=(203, 213, 225), font=small_font)

    col2_x = start_x + col_w + gap
    draw.text((col2_x, 96), "2. COLOR MOOD INSPIRATION", fill=(148, 163, 184), font=label_font)
    _paste_framed(canvas, palette_pin.local_path, (col2_x, top_y, col_w, card_h), (71, 85, 105))

    swatch_items = [
        ("Canvas", palette.bg_canvas),
        ("Card", palette.bg_card),
        ("Accent", palette.accent),
        ("Text", palette.text_primary),
        ("Subtle", palette.text_secondary),
    ]
    draw.text((col2_x, top_y + card_h + 16), f"Swatches ({palette.polarity.value.upper()}) · {palette_pin.pin_id[:16]}", fill=(241, 245, 249), font=small_font)
    for idx, (role, hx) in enumerate(swatch_items):
        sy = top_y + card_h + 48 + idx * 44
        draw.rounded_rectangle([col2_x, sy, col2_x + 48, sy + 32], radius=6, fill=hex_to_rgb(hx), outline=(100, 116, 139), width=1)
        draw.text((col2_x + 60, sy + 7), f"{role}: {hx}", fill=(226, 232, 240), font=small_font)

    # Pick up to 3 representative generated slides: cover, mid/code, final CTA
    picked: list[tuple[str, Path]] = []
    if slide_paths:
        picked.append(("3. GENERATED COVER", slide_paths[0]))
        mid_idx = min(2, len(slide_paths) - 1) if len(slide_paths) > 2 else 0
        if len(slide_paths) > 1:
            picked.append((f"4. GENERATED SLIDE {mid_idx + 1}", slide_paths[mid_idx]))
        if len(slide_paths) > 2:
            picked.append((f"5. GENERATED CTA ({len(slide_paths)})", slide_paths[-1]))

    accent_rgb = hex_to_rgb(palette.accent)
    header_accent_rgb = accent_rgb if relative_luminance(palette.accent) >= 0.25 else (226, 232, 240)
    border_rgb = accent_rgb if relative_luminance(palette.accent) >= 0.15 else (148, 163, 184)
    for idx, (label, spath) in enumerate(picked):
        cx = start_x + (idx + 2) * (col_w + gap)
        draw.text((cx, 96), label, fill=header_accent_rgb, font=label_font)
        _paste_framed(canvas, spath, (cx, top_y, col_w, 560), border_rgb)

    sheet_path = out_dir / "comparison_sheet.png"
    canvas.save(sheet_path)

    report = ComparisonReport(
        layout_pin_id=layout_pin.pin_id,
        palette_pin_id=palette_pin.pin_id,
        template_id=blueprint.template_id,
        pillar=palette.pillar,
        layout_archetype=blueprint.archetype,
        palette_match_ratio=round(match_ratio, 3),
        missing_swatches=missing,
        comparison_image_path=sheet_path,
        visual_qa_passed=qa_passed,
    )
    (out_dir / "comparison_report.json").write_text(report.model_dump_json(indent=2), encoding="utf-8")
    return report


def compare_flux_outputs(
    job: FluxCarouselJob,
    slides_dir: Path,
    out_dir: Path,
) -> ComparisonReport:
    """Compare Image 1 (Layout Ref) + Image 2 (Palette Ref) against generated FLUX slides."""
    slide_paths = sorted(slides_dir.glob("slide_*.png"))
    if not slide_paths:
        raise FileNotFoundError(f"No FLUX slide PNGs (slide_*.png) found in {slides_dir}")

    out_dir.mkdir(parents=True, exist_ok=True)
    match_ratio, missing = _verify_swatches_in_slides(slide_paths, job.palette)

    sheet_w, sheet_h = 1920, 1020
    canvas = Image.new("RGB", (sheet_w, sheet_h), (14, 17, 24))
    draw = ImageDraw.Draw(canvas)
    title_font = _load_font(24)
    label_font = _load_font(19)
    small_font = _load_font(15)

    da = job.design_analysis
    pal = job.palette
    header = (
        f"FLUX INSPIRATION COMPARISON  |  Topic: {job.topic[:32]}  "
        f"|  Style: {da.design_archetype}  |  Palette Match: {match_ratio * 100:.0f}%"
    )
    draw.text((40, 28), header, fill=(241, 245, 249), font=title_font)
    draw.line([(40, 72), (sheet_w - 40, 72)], fill=(45, 55, 72), width=2)

    col_w = 344
    gap = 28
    top_y = 135
    card_h = 460
    start_x = 40

    draw.text((start_x, 96), "1. LAYOUT REF (ISOLATED)", fill=(148, 163, 184), font=label_font)
    _paste_framed(canvas, job.layout_ref_path, (start_x, top_y, col_w, card_h), (71, 85, 105))
    da_lines = [
        f"Pin: {da.source_pin_id[:26]}",
        f"Archetype: {da.design_archetype[:28]}",
        f"Collage Isolated: {da.is_collage}",
        f"UI: {', '.join(da.ui_elements[:2])[:34]}",
        f"Texture: {da.surface_texture[:34]}",
    ]
    for idx, line in enumerate(da_lines):
        draw.text((start_x, top_y + card_h + 18 + idx * 28), line, fill=(203, 213, 225), font=small_font)

    col2_x = start_x + col_w + gap
    draw.text((col2_x, 96), "2. COLOR MOOD REF", fill=(148, 163, 184), font=label_font)
    _paste_framed(canvas, job.palette_ref_path, (col2_x, top_y, col_w, card_h), (71, 85, 105))
    swatch_items = [
        ("Canvas", pal.bg_canvas),
        ("Card", pal.bg_card),
        ("Accent", pal.accent),
        ("Text", pal.text_primary),
        ("Subtle", pal.text_secondary),
    ]
    draw.text((col2_x, top_y + card_h + 16), f"Swatches ({pal.polarity.value.upper()}) · {pal.source_pin_id[:16]}", fill=(241, 245, 249), font=small_font)
    for idx, (role, hx) in enumerate(swatch_items):
        sy = top_y + card_h + 48 + idx * 44
        draw.rounded_rectangle([col2_x, sy, col2_x + 48, sy + 32], radius=6, fill=hex_to_rgb(hx), outline=(100, 116, 139), width=1)
        draw.text((col2_x + 60, sy + 7), f"{role}: {hx}", fill=(226, 232, 240), font=small_font)

    picked: list[tuple[str, Path]] = [("3. FLUX COVER", slide_paths[0])]
    if len(slide_paths) > 1:
        mid_idx = min(2, len(slide_paths) - 1)
        picked.append((f"4. FLUX SLIDE {mid_idx + 1}", slide_paths[mid_idx]))
    if len(slide_paths) > 2:
        picked.append((f"5. FLUX CTA ({len(slide_paths)})", slide_paths[-1]))

    accent_rgb = hex_to_rgb(pal.accent)
    header_accent_rgb = accent_rgb if relative_luminance(pal.accent) >= 0.25 else (226, 232, 240)
    border_rgb = accent_rgb if relative_luminance(pal.accent) >= 0.15 else (148, 163, 184)
    for idx, (label, spath) in enumerate(picked):
        cx = start_x + (idx + 2) * (col_w + gap)
        draw.text((cx, 96), label, fill=header_accent_rgb, font=label_font)
        _paste_framed(canvas, spath, (cx, top_y, col_w, 560), border_rgb)

    sheet_path = out_dir / "comparison_sheet.png"
    canvas.save(sheet_path)

    report = ComparisonReport(
        layout_pin_id=da.source_pin_id,
        palette_pin_id=pal.source_pin_id,
        template_id=da.design_archetype,
        pillar=pal.pillar,
        layout_archetype=da.design_archetype,
        palette_match_ratio=round(match_ratio, 3),
        missing_swatches=missing,
        comparison_image_path=sheet_path,
        visual_qa_passed=len(missing) == 0,
    )
    (out_dir / "comparison_report.json").write_text(report.model_dump_json(indent=2), encoding="utf-8")
    return report
