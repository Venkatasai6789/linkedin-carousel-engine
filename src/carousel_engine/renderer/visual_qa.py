"""Automated Playwright DOM overflow and readability QA gate."""

from playwright.sync_api import sync_playwright

from carousel_engine.models import Polarity, VisualQAReport

_QA_SCRIPT = """
() => {
  const issues = [];
  const slides = Array.from(document.querySelectorAll('.slide-page'));
  for (let i = 0; i < slides.length; i++) {
    const slide = slides[i];
    const num = i + 1;
    if (slide.scrollHeight > slide.clientHeight + 2 || slide.scrollWidth > slide.clientWidth + 2) {
      issues.push(`Slide ${num}: page overflow (${slide.scrollWidth}x${slide.scrollHeight} > ${slide.clientWidth}x${slide.clientHeight})`);
    }
    const content = slide.querySelector('.slide-content');
    if (content && (content.scrollHeight > content.clientHeight + 2 || content.scrollWidth > content.clientWidth + 2)) {
      issues.push(`Slide ${num}: content overflow (${content.scrollWidth}x${content.scrollHeight} > ${content.clientWidth}x${content.clientHeight})`);
    }
    const footer = slide.querySelector('.slide-footer');
    if (content && footer) {
      const cRect = content.getBoundingClientRect();
      const fRect = footer.getBoundingClientRect();
      if (cRect.bottom > fRect.top + 1) {
        issues.push(`Slide ${num}: content overlaps footer`);
      }
    }
    const headline = slide.querySelector('.slide-headline');
    if (headline) {
      const fs = parseFloat(getComputedStyle(headline).fontSize);
      if (fs < 42) issues.push(`Slide ${num}: headline font ${fs}px < 42px`);
    }
    const body = slide.querySelector('.slide-body');
    if (body) {
      const bfs = parseFloat(getComputedStyle(body).fontSize);
      if (bfs < 20) issues.push(`Slide ${num}: body font ${bfs}px < 20px`);
    }
  }
  return { count: slides.length, issues };
}
"""


def run_visual_qa(
    html: str,
    template_id: str,
    polarity: Polarity,
    expected_slides: int,
) -> VisualQAReport:
    with sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            page = browser.new_page(viewport={"width": 1080, "height": 1350}, device_scale_factor=1)
            page.set_content(html, wait_until="load")
            page.evaluate("() => document.fonts ? document.fonts.ready : Promise.resolve()")
            result = page.evaluate(_QA_SCRIPT)
        finally:
            browser.close()

    count = int(result["count"])
    issues = list(result["issues"])
    if count != expected_slides:
        issues.append(f"Expected {expected_slides} slides, rendered {count}")

    return VisualQAReport(
        template_id=template_id,
        polarity=polarity,
        passed=len(issues) == 0,
        checked_slides=count,
        issues=issues,
    )
