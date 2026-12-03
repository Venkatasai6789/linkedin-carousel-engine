"""Playwright Chromium exporter for 1080x1350 slide PNGs and multi-page PDF."""

from dataclasses import dataclass
from pathlib import Path

from playwright.sync_api import sync_playwright


@dataclass(slots=True)
class RenderedOutputs:
    slide_paths: list[Path]
    pdf_path: Path


def render_carousel(html: str, out_dir: Path) -> RenderedOutputs:
    """Render HTML carousel slides into 1080x1350 PNG files and carousel.pdf."""
    out_dir.mkdir(parents=True, exist_ok=True)
    slide_paths: list[Path] = []
    pdf_path = out_dir / "carousel.pdf"

    with sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            page = browser.new_page(viewport={"width": 1080, "height": 1350}, device_scale_factor=1)
            page.set_content(html, wait_until="load")
            page.evaluate("() => document.fonts ? document.fonts.ready : Promise.resolve()")

            slides = page.locator(".slide-page")
            count = slides.count()
            for idx in range(count):
                out_file = out_dir / f"slide_{idx + 1:02d}.png"
                slides.nth(idx).screenshot(path=str(out_file), type="png")
                slide_paths.append(out_file)

            page.pdf(
                path=str(pdf_path),
                width="1080px",
                height="1350px",
                print_background=True,
                margin={"top": "0px", "right": "0px", "bottom": "0px", "left": "0px"},
            )
        finally:
            browser.close()

    return RenderedOutputs(slide_paths=slide_paths, pdf_path=pdf_path)
