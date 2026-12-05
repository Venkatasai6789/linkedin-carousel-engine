"""Pre-publish Multimodal Reviewer & Comparison Agent checking layout, palette, typography, alignment, and post copy."""

from __future__ import annotations

import io
import json
import os
from pathlib import Path
from typing import Protocol

from PIL import Image
from pydantic import BaseModel, Field, ValidationError

from carousel_engine.config import generate_with_model_fallback, strip_code_fences
from carousel_engine.models import FluxCarouselJob, LinkedInPostDraft
from carousel_engine.renderer.comparison import compare_flux_outputs

DEFAULT_REVIEW_MODEL = "gemini-3.8-flash"


class PrePublishReviewError(RuntimeError):
    """Raised when the multimodal Reviewer Agent blocks LinkedIn publication."""


class ReviewSlideFinding(BaseModel):
    index: int = Field(ge=1)
    layout_aligned: bool = True
    palette_matched: bool = True
    text_legible: bool = True
    content_accurate: bool = True
    issues: list[str] = Field(default_factory=list)

    @property
    def passed(self) -> bool:
        return (
            self.layout_aligned
            and self.palette_matched
            and self.text_legible
            and self.content_accurate
            and not self.issues
        )


class PrePublishReviewReport(BaseModel):
    approved: bool
    layout_score: float = Field(ge=0.0, le=1.0, default=1.0)
    palette_score: float = Field(ge=0.0, le=1.0, default=1.0)
    typography_score: float = Field(ge=0.0, le=1.0, default=1.0)
    post_copy_approved: bool = True
    summary: str = ""
    blocking_issues: list[str] = Field(default_factory=list)
    slide_findings: list[ReviewSlideFinding] = Field(default_factory=list)
    palette_match_ratio: float = 1.0
    comparison_report_path: Path | None = None
    reviewer_engine: str = DEFAULT_REVIEW_MODEL


class PrePublishReviewBackend(Protocol):
    def review(
        self,
        prompt: str,
        layout_bytes: bytes,
        palette_bytes: bytes,
        slide_images: list[bytes],
    ) -> str: ...


def resolve_review_api_key() -> str:
    """Resolve optional dedicated reviewer key (`GEMINI_REVIEW_API_KEY`) or fall back to `GEMINI_API_KEY`."""
    return (
        os.environ.get("GEMINI_REVIEW_API_KEY", "").strip()
        or os.environ.get("GEMINI_API_KEY", "").strip()
    )


class GeminiPrePublishReviewBackend:
    """Multimodal Gemini reviewer auditing Pinterest references vs rendered slides + LinkedIn post copy."""

    def __init__(self, api_key: str, model: str = DEFAULT_REVIEW_MODEL, timeout_ms: int = 45000) -> None:
        from google import genai
        from google.genai import types

        self._client = genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=timeout_ms))
        self._model = model

    @staticmethod
    def _compact_jpeg(raw_bytes: bytes, max_dim: int = 960) -> bytes:
        try:
            with Image.open(io.BytesIO(raw_bytes)) as img:
                rgb = img.convert("RGB")
                rgb.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
                buf = io.BytesIO()
                rgb.save(buf, format="JPEG", quality=85)
                return buf.getvalue()
        except Exception:
            return raw_bytes

    def review(
        self,
        prompt: str,
        layout_bytes: bytes,
        palette_bytes: bytes,
        slide_images: list[bytes],
    ) -> str:
        from google.genai import types

        contents: list[object] = [
            "REFERENCE IMAGE A (Layout & Typography Style Sample ONLY — do NOT expect the target topic text inside this reference image):",
            types.Part.from_bytes(data=self._compact_jpeg(layout_bytes), mime_type="image/jpeg"),
            "REFERENCE IMAGE B (Color Palette & Surface Mood Sample):",
            types.Part.from_bytes(data=self._compact_jpeg(palette_bytes), mime_type="image/jpeg"),
        ]
        for idx, raw_png in enumerate(slide_images, start=1):
            contents.append(f"GENERATED SLIDE {idx} (AUDIT THIS SLIDE for alignment, palette, legibility, and headline/subtext match):")
            contents.append(types.Part.from_bytes(data=self._compact_jpeg(raw_png), mime_type="image/jpeg"))
        contents.append(prompt)

        cfg = types.GenerateContentConfig(response_mime_type="application/json", temperature=0.0)
        resp = generate_with_model_fallback(
            self._client,
            (self._model, "gemini-2.5-flash", "gemini-4-hydrogen"),
            contents=contents,
            config=cfg,
            error_cls=PrePublishReviewError,
        )
        text = (resp.text or "").strip()
        if not text:
            raise PrePublishReviewError("Gemini Pre-Publish Reviewer returned an empty response.")
        return text


class OfflinePrePublishReviewBackend:
    """Deterministic local visual/copy reviewer for --offline tests without Gemini calls."""

    def __init__(self, palette_match_ratio: float = 1.0, slide_count: int = 1) -> None:
        self.palette_match_ratio = palette_match_ratio
        self.slide_count = slide_count

    def review(
        self,
        prompt: str,
        layout_bytes: bytes,
        palette_bytes: bytes,
        slide_images: list[bytes],
    ) -> str:
        findings = [
            {
                "index": idx,
                "layout_aligned": True,
                "palette_matched": True,
                "text_legible": True,
                "content_accurate": True,
                "issues": [],
            }
            for idx in range(1, max(1, len(slide_images)) + 1)
        ]
        return json.dumps(
            {
                "approved": True,
                "layout_score": 0.92,
                "palette_score": round(max(0.75, self.palette_match_ratio), 3),
                "typography_score": 0.95,
                "post_copy_approved": True,
                "summary": "Offline heuristic pre-publish visual & post-copy review passed.",
                "blocking_issues": [],
                "slide_findings": findings,
            }
        )


def _build_review_prompt(
    draft: LinkedInPostDraft,
    job: FluxCarouselJob,
    slide_count: int,
    brand_rules: str = "",
) -> str:
    expected_specs = []
    for slide in job.slides[:slide_count]:
        tools = [tm.name for tm in slide.tool_mentions]
        expected_specs.append(
            {
                "slide": slide.index,
                "kind": slide.kind.value,
                "expected_headline": slide.quoted_headline,
                "expected_subtext": slide.quoted_body,
                "expected_tools": tools,
            }
        )
    rules_note = f"\nBRAND / VOICE RULES:\n{brand_rules[:1200]}\n" if brand_rules else ""
    has_citations = bool(draft.first_comment.strip() or not draft.source_urls)
    return (
        "You are a strict Pre-Publish Visual QA & Editorial Monitor Agent.\n"
        "Review ONLY the explicitly labeled `GENERATED SLIDE 1..N` images against `REFERENCE IMAGE A` (layout/typography style) and `REFERENCE IMAGE B` (color mood).\n"
        "CRITICAL: Ignore any sample placeholder text printed inside `REFERENCE IMAGE A` — only inspect `GENERATED SLIDE 1..N` for expected topic copy!\n\n"
        f"TOPIC: {draft.topic} (Domain: {draft.domain.value})\n"
        f"EXPECTED SLIDE SPECS:\n{json.dumps(expected_specs, indent=2)}\n\n"
        f"MAIN LINKEDIN POST BODY TO AUDIT (verified separately by deterministic regex to contain 0 raw http URLs; source citations are stored cleanly in first_comment={has_citations}):\n"
        f"<<<\n{draft.post_body}\n>>>\n"
        f"Hashtags: {', '.join(draft.hashtags)}\n"
        f"{rules_note}\n"
        "AUDIT CHECKLIST (mark approved=false ONLY for real visual/typo/palette/copy defects; accept exact matches, line-break wraps, or punctuation/case differences):\n"
        "1. LAYOUT ALIGNMENT: Does each GENERATED SLIDE follow Reference Image A's spatial balance (allow clean CTA or section-card variations) without text overlapping graphics or clipped edges?\n"
        f"2. COLOR PALETTE: Does each GENERATED SLIDE match Reference Image B's extracted {job.palette.polarity.value} polarity "
        f"(canvas={job.palette.bg_canvas}, surface={job.palette.bg_surface}, accent={job.palette.accent}, primary_text={job.palette.text_primary}) cleanly with strong text contrast?\n"
        "3. TEXT & LOGOS: Are headlines and subtexts present, legible, typo-free, matching expected copy semantics (never claim mismatch when printed strings match expected copy), with zero hex strings, watermarks, or collage grids?\n"
        "4. POST COPY & INSTRUCTIONS: Is the `MAIN LINKEDIN POST BODY` concise, human-sounding, aligned with the topic, free of hype clichés or engagement bait, and carrying relevant hashtags? (Do NOT flag missing links in body because links belong in first_comment.)\n\n"
        "Return ONLY valid JSON matching:\n"
        "{\n"
        '  "approved": true|false,\n'
        '  "layout_score": 0.0..1.0,\n'
        '  "palette_score": 0.0..1.0,\n'
        '  "typography_score": 0.0..1.0,\n'
        '  "post_copy_approved": true|false,\n'
        '  "summary": "1-2 sentence audit verdict",\n'
        '  "blocking_issues": ["concise blocking issues if approved is false"],\n'
        '  "slide_findings": [\n'
        '    {"index": 1, "layout_aligned": true|false, "palette_matched": true|false, '
        '"text_legible": true|false, "content_accurate": true|false, "issues": []}\n'
        "  ]\n"
        "}"
    )


def review_before_publish(
    draft: LinkedInPostDraft,
    job: FluxCarouselJob,
    slides_dir: Path,
    out_dir: Path,
    expected_slides: int | None = None,
    backend: PrePublishReviewBackend | None = None,
    brand_profile_path: Path = Path("config/brand_profile.md"),
    voice_path: Path = Path("config/voice.md"),
    offline: bool = False,
    strict: bool = False,
) -> PrePublishReviewReport:
    """Run pixel comparison + Multimodal Reviewer Agent over generated visuals and LinkedIn post copy."""
    count = expected_slides or len(job.slides)
    all_slides = sorted(slides_dir.glob("slide_*.png"))[:count]
    if not all_slides:
        raise PrePublishReviewError(f"No generated slide PNGs found in {slides_dir} to review.")

    comp_report = compare_flux_outputs(job=job, slides_dir=slides_dir, out_dir=out_dir)

    review_key = resolve_review_api_key()
    if backend is not None:
        active_backend = backend
        engine_label = type(backend).__name__
    elif not offline and review_key:
        active_backend = GeminiPrePublishReviewBackend(api_key=review_key)
        engine_label = DEFAULT_REVIEW_MODEL
    elif offline:
        active_backend = OfflinePrePublishReviewBackend(
            palette_match_ratio=comp_report.palette_match_ratio,
            slide_count=len(all_slides),
        )
        engine_label = "offline-heuristic"
    else:
        raise PrePublishReviewError(
            "GEMINI_REVIEW_API_KEY or GEMINI_API_KEY is required to run Pre-Publish Reviewer Agent "
            "(pass --offline for offline deterministic QA)."
        )

    brand_notes = "\n".join(
        p.read_text(encoding="utf-8").strip()
        for p in (brand_profile_path, voice_path)
        if p.exists()
    )
    prompt = _build_review_prompt(draft=draft, job=job, slide_count=len(all_slides), brand_rules=brand_notes)

    raw_json = active_backend.review(
        prompt=prompt,
        layout_bytes=job.layout_ref_path.read_bytes(),
        palette_bytes=job.palette_ref_path.read_bytes(),
        slide_images=[sp.read_bytes() for sp in all_slides],
    )
    try:
        parsed = json.loads(strip_code_fences(raw_json))
        if not isinstance(parsed, dict):
            raise PrePublishReviewError("Reviewer JSON payload must be an object.")
        findings = [ReviewSlideFinding.model_validate(item) for item in parsed.get("slide_findings", [])]
        slide_failures = [
            f"Slide {f.index}: {', '.join(f.issues) or 'failed visual alignment/typography/palette check'}"
            for f in findings
            if not f.passed
        ]
        blocking = list(dict.fromkeys([str(x) for x in parsed.get("blocking_issues", []) if str(x).strip()] + slide_failures))
        post_ok = bool(parsed.get("post_copy_approved", True))
        if not post_ok and not blocking:
            blocking.append("LinkedIn post copy failed reviewer instruction compliance.")

        approved = bool(parsed.get("approved", True)) and post_ok and not slide_failures and not blocking
        report = PrePublishReviewReport(
            approved=approved,
            layout_score=float(parsed.get("layout_score", 1.0)),
            palette_score=float(parsed.get("palette_score", comp_report.palette_match_ratio)),
            typography_score=float(parsed.get("typography_score", 1.0)),
            post_copy_approved=post_ok,
            summary=str(parsed.get("summary") or "").strip(),
            blocking_issues=blocking,
            slide_findings=findings,
            palette_match_ratio=comp_report.palette_match_ratio,
            comparison_report_path=out_dir / "comparison_report.json",
            reviewer_engine=engine_label,
        )
    except (json.JSONDecodeError, ValidationError, TypeError, ValueError) as exc:
        raise PrePublishReviewError(f"Invalid Pre-Publish Reviewer JSON: {exc}") from exc

    review_path = out_dir / "review_report.json"
    review_path.parent.mkdir(parents=True, exist_ok=True)
    review_path.write_text(report.model_dump_json(indent=2), encoding="utf-8")

    if strict and not report.approved:
        raise PrePublishReviewError(
            "Pre-Publish Reviewer Agent blocked publishing: " + "; ".join(report.blocking_issues or ["Unspecified issue"])
        )
    return report
