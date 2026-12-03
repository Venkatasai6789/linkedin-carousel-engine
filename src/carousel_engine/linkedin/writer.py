"""Broad-reach, dwell-optimized LinkedIn post copywriter with FACTS hygiene."""

import json
from pathlib import Path
import re
from typing import Protocol

from pydantic import ValidationError

from carousel_engine.config import strip_code_fences
from carousel_engine.linkedin.planner import DailyPlannedSlot
from carousel_engine.models import (
    ExperimentalFormat,
    LinkedInPostDraft,
    TrendDomain,
    URL_RE,
    extract_clean_urls,
)

_MARKDOWN_LINK_RE = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", re.IGNORECASE)

_DOMAIN_HASHTAGS: dict[TrendDomain, list[str]] = {
    TrendDomain.AI_TOOLS: ["#AIEngineering", "#SoftwareEngineering", "#DeveloperTools"],
    TrendDomain.SOFTWARE_ENGINEERING: ["#SoftwareEngineering", "#SystemDesign", "#CleanArchitecture"],
    TrendDomain.FULL_STACK: ["#FullStackDevelopment", "#WebEngineering", "#BackendArchitecture"],
    TrendDomain.CYBERSECURITY: ["#Cybersecurity", "#AppSec", "#SoftwareEngineering"],
}

_EXPERIMENTAL_LENS: dict[ExperimentalFormat, str] = {
    ExperimentalFormat.TOOL_SHOWDOWN: "Compare two competing approaches objectively by latency, failure mode, and maintenance cost.",
    ExperimentalFormat.TEARDOWN_CASE_STUDY: "Walk through a realistic production bottleneck step-by-step: symptom -> root cause -> durable fix.",
    ExperimentalFormat.CONTRARIAN_TAKE: "Challenge a widespread engineering habit calmly with systems reasoning rather than clickbait.",
}


class LinkedInCopyError(RuntimeError):
    """Raised when LinkedIn post generation or schema normalization fails."""


class LinkedInCopyBackend(Protocol):
    def generate_post_json(self, prompt: str) -> str: ...


class GeminiLinkedInCopyBackend:
    """Official google-genai backend for dwell-optimized LinkedIn copy."""

    def __init__(self, api_key: str, model: str = "gemini-4-hydrogen") -> None:
        from google import genai

        self._client = genai.Client(api_key=api_key)
        self._model = model

    def generate_post_json(self, prompt: str) -> str:
        from google.genai import types

        cfg = types.GenerateContentConfig(response_mime_type="application/json")
        resp = self._client.models.generate_content(
            model=self._model,
            contents=prompt,
            config=cfg,
        )
        text = (resp.text or "").strip()
        if not text:
            raise LinkedInCopyError("Gemini copywriter returned an empty response")
        return text


def _sanitize_body_urls(raw_body: str) -> tuple[str, list[str]]:
    """Strip all external URLs out of post copy cleanly (including Markdown links)."""
    found = extract_clean_urls(raw_body)
    cleaned_lines: list[str] = []
    for line in raw_body.splitlines():
        scrubbed = _MARKDOWN_LINK_RE.sub(r"\1", line)
        scrubbed = URL_RE.sub("", scrubbed)
        scrubbed = re.sub(
            r"\b(?:read|see|check|source|link)\s*(?:the\s+\w+\s*)?(?:at|here)?\s*[:\-]?\s*$",
            "",
            scrubbed,
            flags=re.IGNORECASE,
        )
        scrubbed = re.sub(r"\s{2,}", " ", scrubbed).strip()
        scrubbed = re.sub(r"\s+([,.;!?])", r"\1", scrubbed)
        cleaned_lines.append(scrubbed)

    normalized_lines: list[str] = []
    prev_blank = False
    for line in cleaned_lines:
        is_blank = line == ""
        if is_blank and prev_blank:
            continue
        normalized_lines.append(line)
        prev_blank = is_blank

    return "\n".join(normalized_lines).strip(), found


def _clamp_hook(line: str, fallback: str = "Production Engineering Note", limit: int = 140) -> str:
    clean = " ".join((line or "").strip().split())
    if len(clean) < 8:
        clean = " ".join(f"{clean} — {fallback}".strip(" —").split())
    if len(clean) < 8:
        clean = "Practical engineering breakdown for builders."
    if len(clean) <= limit:
        return clean
    head = clean[: limit - 3]
    word_cut = head.rsplit(" ", 1)[0].rstrip(" ,;:-")
    chosen = word_cut if len(word_cut) >= 8 else head.rstrip(" ,;:-")
    return f"{chosen}..."


def _normalize_hashtags(raw_tags: object, domain: TrendDomain) -> list[str]:
    tag_candidates = raw_tags if isinstance(raw_tags, list) else []
    cleaned: list[str] = []
    seen: set[str] = set()
    for tag in [*tag_candidates, *_DOMAIN_HASHTAGS.get(domain, ["#SoftwareEngineering"])]:
        token = str(tag).strip().lstrip("#")
        token = re.sub(r"[^A-Za-z0-9_]", "", token)
        if not token:
            continue
        formatted = f"#{token}"
        if formatted.lower() not in seen:
            seen.add(formatted.lower())
            cleaned.append(formatted)
        if len(cleaned) >= 4:
            break
    return cleaned


def _ensure_first_comment(comment: str, source_urls: list[str]) -> str:
    base = comment.strip()
    missing = [url for url in source_urls if url not in base]
    if missing:
        refs = " | ".join(missing)
        base = f"{base}\nPrimary source: {refs}".strip() if base else f"Primary source: {refs}"
    return base


def _build_prompt(planned: DailyPlannedSlot, brand_profile: str, voice_guide: str) -> str:
    trend_context = ""
    if planned.trend is not None:
        trend_context = (
            f"Verified Source Title: {planned.trend.title}\n"
            f"Source Publication: {planned.trend.source}\n"
            f"Verified Fact Summary: {planned.trend.summary or 'Technical release / advisory noted by primary source.'}\n"
            f"Primary URL (MUST go ONLY in first_comment, NEVER in post_body): {planned.trend.url}\n"
        )
    elif planned.curriculum_topic is not None:
        trend_context = (
            f"Curriculum Topic: {planned.curriculum_topic.get('topic', planned.topic)}\n"
            f"Seed Hook: {planned.curriculum_topic.get('hook', '')}\n"
            f"Reference URL (MUST go ONLY in first_comment, NEVER in post_body): {planned.curriculum_topic.get('reference_source', '')}\n"
        )

    exp_guidance = ""
    if planned.experimental_format is not None:
        exp_guidance = f"Experimental Format ({planned.experimental_format.value}): {_EXPERIMENTAL_LENS[planned.experimental_format]}\n"

    return (
        "You are an expert technical writer producing a broad-reach LinkedIn post for developers, architects, and tech leads.\n\n"
        f"BRAND PROFILE:\n{brand_profile}\n\n"
        f"VOICE GUIDE:\n{voice_guide}\n\n"
        f"DAY SLOT:\n"
        f"- Date (IST): {planned.date_ist}\n"
        f"- Series: {planned.slot.series_title} ({planned.slot.slot_kind.value})\n"
        f"- Topic: {planned.topic}\n"
        f"- Domain: {planned.domain.value}\n"
        f"{exp_guidance}"
        f"{trend_context}\n"
        "STRICT RULES:\n"
        "1. Line 1 of post_body is the mobile hook and MUST be <= 140 characters, concrete and tension-driven.\n"
        "2. Explain WHY this matters to everyday full-stack builders and decision-makers (broad reach framing, zero jargon gatekeeping).\n"
        "3. NEVER invent metrics, studies, or quotes. Only cite facts provided above.\n"
        "4. ZERO URLs (no http:// or https://) anywhere inside post_body.\n"
        "5. Put primary reference URL(s) in first_comment.\n"
        "6. Use 3-4 clean hashtags.\n"
        "7. Return strictly valid JSON object with keys: hook_line, post_body, first_comment, hashtags.\n"
    )


def _offline_copy(planned: DailyPlannedSlot) -> dict:
    if planned.trend is not None:
        hook = _clamp_hook(planned.trend.title, fallback=planned.topic, limit=138)
        raw_summary = planned.trend.summary.strip()
        summary_in_hook = raw_summary and raw_summary.lower() in hook.lower()
        if not raw_summary or summary_in_hook:
            domain_label = planned.domain.value.replace("_", " ")
            summary = (
                f"Published on {planned.trend.source.replace('_', ' ')}: engineers shipping across "
                f"{domain_label} workflows are paying close attention to what this shifts in day-to-day stacks."
            )
        else:
            summary = raw_summary
        takeaway = (
            "Why this reaches beyond one niche:\n"
            "- Reliability, latency, and security boundaries now intersect in everyday web services.\n"
            "- Teams that tighten architecture and verification early avoid costly rework later."
        )
        question = "Where does this change what your team reviews before deploying this week?"
        body = f"{hook}\n\n{summary}\n\n{takeaway}\n\n{question}"
        comment = f"Primary source from {planned.trend.source}: {planned.trend.url}"
    else:
        raw_hook = (planned.curriculum_topic or {}).get("hook") or f"Most teams hit scaling limits earlier on {planned.topic}."
        hook = _clamp_hook(str(raw_hook), fallback=planned.topic, limit=138)
        lead = f"{planned.topic} decides whether traffic spikes stay boring or page everyone on call."
        checklist = (
            "What separates resilient production setups from fragile ones:\n"
            "1. Measure real tail latency before tuning isolated micro-benchmarks.\n"
            "2. Bound retries, queues, and timeouts so one dependency cannot cascade.\n"
            "3. Pair automation with clear observability you can inspect under load."
        )
        question = f"Which failure mode around {planned.topic} surprised your team most recently?"
        body = f"{hook}\n\n{lead}\n\n{checklist}\n\n{question}"
        ref = ", ".join(planned.source_urls)
        comment = f"Reference documentation: {ref}" if ref else "Save this breakdown for your next architecture review."

    if planned.experimental_format == ExperimentalFormat.TOOL_SHOWDOWN:
        body = f"{hook}\n\nHere is a practical engineering showdown on {planned.topic} focusing on latency, ergonomics, and maintenance risk.\n\n{body.split(chr(10) * 2, 1)[-1]}"
    elif planned.experimental_format == ExperimentalFormat.TEARDOWN_CASE_STUDY:
        body = f"{hook}\n\nSunday teardown on {planned.topic}: symptom -> root cause -> safeguard.\n\n{body.split(chr(10) * 2, 1)[-1]}"
    elif planned.experimental_format == ExperimentalFormat.CONTRARIAN_TAKE:
        body = f"{hook}\n\nQuiet take on {planned.topic}: simpler guardrails usually outlast flashy rewrites.\n\n{body.split(chr(10) * 2, 1)[-1]}"

    return {
        "hook_line": hook,
        "post_body": body,
        "first_comment": comment,
        "hashtags": _DOMAIN_HASHTAGS.get(planned.domain, ["#SoftwareEngineering", "#FullStack"]),
    }


def generate_linkedin_post(
    planned: DailyPlannedSlot,
    brand_profile_path: Path,
    voice_path: Path,
    backend: LinkedInCopyBackend | None = None,
    offline: bool = False,
) -> LinkedInPostDraft:
    """Generate a FACTS-safe, dwell-optimized LinkedInPostDraft with zero body URLs."""
    brand_profile = brand_profile_path.read_text(encoding="utf-8") if brand_profile_path.exists() else ""
    voice_guide = voice_path.read_text(encoding="utf-8") if voice_path.exists() else ""

    if offline:
        payload = _offline_copy(planned)
    else:
        if backend is None:
            raise LinkedInCopyError("Live copy generation requires a configured LinkedInCopyBackend or offline=True")
        prompt = _build_prompt(planned, brand_profile, voice_guide)
        raw = backend.generate_post_json(prompt)
        try:
            payload = json.loads(strip_code_fences(raw))
        except json.JSONDecodeError as exc:
            raise LinkedInCopyError(f"Failed to parse LinkedIn copy JSON: {exc}") from exc
        if not isinstance(payload, dict):
            raise LinkedInCopyError("LinkedIn copy JSON payload must be a JSON object")

    raw_body = str(payload.get("post_body", "")).strip()
    cleaned_body, leaked_body_urls = _sanitize_body_urls(raw_body)
    if not cleaned_body:
        raise LinkedInCopyError("Generated LinkedIn post_body is empty after sanitization")

    lines = cleaned_body.splitlines()
    lines[0] = _clamp_hook(lines[0], fallback=planned.topic, limit=140)
    normalized_body = "\n".join(lines).strip()

    raw_hook = str(payload.get("hook_line") or lines[0])
    sanitized_hook, leaked_hook_urls = _sanitize_body_urls(raw_hook)
    hook_line = _clamp_hook(sanitized_hook or lines[0], fallback=planned.topic, limit=140)

    merged_urls = list(dict.fromkeys([*planned.source_urls, *leaked_body_urls, *leaked_hook_urls]))
    first_comment = _ensure_first_comment(str(payload.get("first_comment", "")), merged_urls)
    hashtags = _normalize_hashtags(payload.get("hashtags"), planned.domain)

    try:
        return LinkedInPostDraft(
            date_ist=planned.date_ist,
            slot_kind=planned.slot.slot_kind,
            topic=planned.topic,
            pillar=planned.pillar,
            domain=planned.domain,
            experimental_format=planned.experimental_format,
            hook_line=hook_line,
            post_body=normalized_body,
            first_comment=first_comment,
            source_urls=merged_urls,
            hashtags=hashtags,
        )
    except ValidationError as exc:
        raise LinkedInCopyError(f"LinkedInPostDraft validation failed: {exc}") from exc
