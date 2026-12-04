"""Broad-reach, dwell-optimized LinkedIn post copywriter with humanized STYLE & FACTS hygiene."""

import hashlib
import json
from pathlib import Path
import re
from typing import Protocol

from pydantic import ValidationError

from carousel_engine.config import generate_with_model_fallback, strip_code_fences
from carousel_engine.linkedin.planner import DailyPlannedSlot
from carousel_engine.models import (
    ExperimentalFormat,
    LinkedInPostDraft,
    TrendDomain,
    URL_RE,
    extract_clean_urls,
)

_MARKDOWN_LINK_RE = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", re.IGNORECASE)
_AI_CLICHE_PATTERNS = (
    re.compile(r"in today'?s fast[- ]paced (?:ai|tech|digital)? ?(?:world|landscape)[,:]?\s*", re.IGNORECASE),
    re.compile(r"i'?m excited to (?:share|announce)(?: that)?[:,]?\s*", re.IGNORECASE),
    re.compile(r"let'?s (?:delve|dive) (?:deep )?into(?: this)?[!.:]?\s*", re.IGNORECASE),
    re.compile(r"\bhere is why this is a game[- ]changer[:,]?\s*", re.IGNORECASE),
)

_COPYWRITING_SKILL_ORDER = (
    "linkedin-humanized-minimal",
    "writing-style-and-tone",
    "linkedin-post-writer",
    "hook-writer",
    "trend-jacking",
    "hashtag-strategy",
    "contrarian-and-opinion",
)

_DOMAIN_HASHTAGS: dict[TrendDomain, list[str]] = {
    TrendDomain.AI_TOOLS: [
        "#AIEngineering",
        "#DeveloperTools",
        "#SoftwareEngineering",
        "#LLMArchitecture",
        "#AgenticAI",
        "#TechTrends",
    ],
    TrendDomain.UI_UX: [
        "#UIUX",
        "#DesignSystems",
        "#FrontendDesign",
        "#TailwindCSS",
        "#WebDesign",
        "#ProductDesign",
    ],
    TrendDomain.SOFTWARE_ENGINEERING: [
        "#SoftwareEngineering",
        "#SystemDesign",
        "#CleanArchitecture",
        "#EngineeringCraft",
        "#DevOps",
        "#BackendEngineering",
    ],
    TrendDomain.FULL_STACK: [
        "#FullStackDevelopment",
        "#WebEngineering",
        "#BackendArchitecture",
        "#PostgreSQL",
        "#TypeScript",
        "#CloudArchitecture",
    ],
    TrendDomain.CYBERSECURITY: [
        "#Cybersecurity",
        "#AppSec",
        "#SoftwareEngineering",
        "#CloudSecurity",
        "#DevSecOps",
        "#InfoSec",
    ],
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
        resp = generate_with_model_fallback(
            self._client,
            (self._model, "gemini-3.8-flash", "gemini-2.5-flash"),
            contents=prompt,
            config=cfg,
            error_cls=LinkedInCopyError,
        )
        text = (resp.text or "").strip()
        if not text:
            raise LinkedInCopyError("Gemini copywriter returned an empty response")
        return text


def load_copywriting_skills(skills_root: Path | None, max_chars: int = 3200) -> str:
    """Load activated LinkedIn copy, voice, humanizing, and hashtag skills from `.agents/skills`."""
    if skills_root is None or not skills_root.exists():
        return ""
    sections: list[str] = []
    total_len = 0
    for name in _COPYWRITING_SKILL_ORDER:
        skill_md = skills_root / name / "SKILL.md"
        if not skill_md.exists():
            continue
        snippet = skill_md.read_text(encoding="utf-8").strip()[:650]
        entry = f"### Skill: {name}\n{snippet}"
        if total_len + len(entry) > max_chars:
            break
        sections.append(entry)
        total_len += len(entry)
    return "\n\n".join(sections)


def _scrub_ai_cliches(text: str) -> str:
    """Remove common robotic AI opening clichés while preserving natural punctuation."""
    cleaned = text
    for pat in _AI_CLICHE_PATTERNS:
        cleaned = pat.sub("", cleaned)
    return re.sub(r"[ \t]{2,}", " ", cleaned).strip()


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


def _normalize_hashtags(raw_tags: object, domain: TrendDomain, topic_seed: str = "") -> list[str]:
    tag_candidates = raw_tags if isinstance(raw_tags, list) else []
    domain_pool = list(_DOMAIN_HASHTAGS.get(domain, ["#SoftwareEngineering"]))
    if topic_seed and len(domain_pool) > 1:
        offset = int(hashlib.sha256(topic_seed.encode("utf-8")).hexdigest(), 16) % len(domain_pool)
        domain_pool = domain_pool[offset:] + domain_pool[:offset]

    cleaned: list[str] = []
    seen: set[str] = set()
    for tag in [*tag_candidates, *domain_pool]:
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


def _format_bare_tools_line(planned: DailyPlannedSlot) -> str:
    """Format clean tool names + bare domains (zero http(s)://) when tools/domains are present."""
    parts: list[str] = []
    seen: set[str] = set()
    for tm in planned.tool_mentions[:4]:
        domain = (tm.domain or "").strip()
        if not domain or "://" in domain:
            continue
        label = f"{tm.name} ({domain})"
        if label.lower() not in seen:
            seen.add(label.lower())
            parts.append(label)
    if not parts:
        return ""
    return f"Tools featured: {' • '.join(parts)}"


def _ensure_first_comment(comment: str, source_urls: list[str], planned: DailyPlannedSlot | None = None) -> str:
    base = comment.strip()
    tool_lines = []
    if planned and planned.tool_mentions:
        for tm in planned.tool_mentions[:5]:
            if tm.url and tm.url not in base:
                tool_lines.append(f"- {tm.name}: {tm.url}")
    if tool_lines:
        links_block = "Tool links:\n" + "\n".join(tool_lines)
        base = f"{base}\n\n{links_block}".strip() if base else links_block
    missing = [url for url in source_urls if url not in base]
    if missing:
        refs = " | ".join(missing)
        base = f"{base}\nPrimary source: {refs}".strip() if base else f"Primary source: {refs}"
    return base


def _build_prompt(
    planned: DailyPlannedSlot,
    brand_profile: str,
    voice_guide: str,
    skills_context: str = "",
) -> str:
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

    skills_block = f"\nACTIVATED COPY & HUMANIZER SKILLS:\n{skills_context}\n" if skills_context else ""

    return (
        "You are a human practitioner writing a sharp, minimalistic LinkedIn post for builders and tech leads.\n\n"
        f"BRAND PROFILE:\n{brand_profile}\n\n"
        f"VOICE GUIDE:\n{voice_guide}\n"
        f"{skills_block}\n"
        f"DAY SLOT:\n"
        f"- Date (IST): {planned.date_ist}\n"
        f"- Series: {planned.slot.series_title} ({planned.slot.slot_kind.value})\n"
        f"- Topic: {planned.topic}\n"
        f"- Domain: {planned.domain.value}\n"
        f"{exp_guidance}"
        f"{trend_context}\n"
        "STRICT RULES:\n"
        "1. Minimalistic scope (NEVER a full article summary): 90–170 words total (~500–1,050 chars) with clean whitespace.\n"
        "2. Humanized STYLE cadence: vary sentence lengths naturally, active verbs, zero AI clichés ('delve', 'game-changer', 'I'm excited to share').\n"
        "3. Line 1 of post_body is the mobile hook (<= 140 characters) framing why everyday builders care.\n"
        "4. NEVER invent metrics, studies, or quotes. Only cite facts provided above.\n"
        "5. ZERO URLs (no http:// or https://) anywhere inside post_body or hook_line.\n"
        "6. Put primary reference URL(s) inside first_comment.\n"
        "7. Include 3–4 relevant, niche-first hashtags.\n"
        "8. Return strictly a valid JSON object with keys: hook_line, post_body, first_comment, hashtags.\n"
    )


def _offline_copy(planned: DailyPlannedSlot) -> dict:
    if planned.trend is not None:
        hook = _clamp_hook(planned.trend.title, fallback=planned.topic, limit=138)
        raw_summary = planned.trend.summary.strip()
        summary_in_hook = raw_summary and raw_summary.lower() in hook.lower()
        if not raw_summary or summary_in_hook:
            domain_label = planned.domain.value.replace("_", " ")
            summary = (
                f"Spotted via {planned.trend.source.replace('_', ' ')}: practical engineering signal "
                f"worth keeping on your radar across {domain_label} builds."
            )
        else:
            summary = raw_summary
        takeaway = (
            "What shifts in practice:\n"
            "- Tighter defaults before traffic spikes hit.\n"
            "- Clearer security and latency boundaries."
        )
        question = "Does this change anything in what your team is shipping this sprint?"
        body = f"{hook}\n\n{summary}\n\n{takeaway}\n\n{question}"
        comment = f"Primary source ({planned.trend.source}): {planned.trend.url}"
    else:
        raw_hook = (planned.curriculum_topic or {}).get("hook") or f"Most teams hit scaling limits earlier on {planned.topic}."
        hook = _clamp_hook(str(raw_hook), fallback=planned.topic, limit=138)
        if planned.domain == TrendDomain.UI_UX:
            lead = f"{planned.topic} shapes how fast users understand and trust a product interface."
            checklist = (
                "Three quick checks before shipping UI:\n"
                "- Keep semantic contrast and focus rings intact.\n"
                "- Own component primitives instead of fighting overrides.\n"
                "- Test responsive spacing and keyboard navigation early."
            )
            question = "Which UI component or tool elevated your workflow most recently?"
        else:
            lead = f"{planned.topic} decides whether peak load stays boring or wakes up on-call."
            checklist = (
                "Three quick checks before shipping:\n"
                "- Measure real p95 tail latency.\n"
                "- Bound retries, pools, and timeouts explicitly.\n"
                "- Keep logs clean enough to debug in two minutes."
            )
            question = f"Which edge case in {planned.topic} bit your team recently?"
        body = f"{hook}\n\n{lead}\n\n{checklist}\n\n{question}"
        ref = ", ".join(planned.source_urls)
        comment = f"Reference documentation: {ref}" if ref else "Save this breakdown for your next architecture review."

    if planned.experimental_format == ExperimentalFormat.TOOL_SHOWDOWN:
        body = f"{hook}\n\nQuick side-by-side take on {planned.topic}: latency vs maintenance cost.\n\n{body.split(chr(10) * 2, 1)[-1]}"
    elif planned.experimental_format == ExperimentalFormat.TEARDOWN_CASE_STUDY:
        body = f"{hook}\n\nSunday teardown on {planned.topic}: symptom -> root cause -> guardrail.\n\n{body.split(chr(10) * 2, 1)[-1]}"
    elif planned.experimental_format == ExperimentalFormat.CONTRARIAN_TAKE:
        body = f"{hook}\n\nQuiet take on {planned.topic}: simple constraints usually outlast complex rewrites.\n\n{body.split(chr(10) * 2, 1)[-1]}"

    return {
        "hook_line": hook,
        "post_body": body,
        "first_comment": comment,
        "hashtags": _normalize_hashtags([], planned.domain, topic_seed=planned.topic)[:4],
    }


def generate_linkedin_post(
    planned: DailyPlannedSlot,
    brand_profile_path: Path,
    voice_path: Path,
    backend: LinkedInCopyBackend | None = None,
    offline: bool = False,
    skills_dir: Path | None = None,
) -> LinkedInPostDraft:
    """Generate a FACTS-safe, minimalistic, humanized LinkedInPostDraft with zero body URLs."""
    brand_profile = brand_profile_path.read_text(encoding="utf-8") if brand_profile_path.exists() else ""
    voice_guide = voice_path.read_text(encoding="utf-8") if voice_path.exists() else ""
    skills_context = load_copywriting_skills(skills_dir)

    if offline:
        payload = _offline_copy(planned)
    else:
        if backend is None:
            raise LinkedInCopyError("Live copy generation requires a configured LinkedInCopyBackend or offline=True")
        prompt = _build_prompt(planned, brand_profile, voice_guide, skills_context=skills_context)
        raw = backend.generate_post_json(prompt)
        try:
            payload = json.loads(strip_code_fences(raw))
        except json.JSONDecodeError as exc:
            raise LinkedInCopyError(f"Failed to parse LinkedIn copy JSON: {exc}") from exc
        if not isinstance(payload, dict):
            raise LinkedInCopyError("LinkedIn copy JSON payload must be a JSON object")

    raw_body = _scrub_ai_cliches(str(payload.get("post_body", "")).strip())
    cleaned_body, leaked_body_urls = _sanitize_body_urls(raw_body)
    if not cleaned_body:
        raise LinkedInCopyError("Generated LinkedIn post_body is empty after sanitization")

    lines = cleaned_body.splitlines()
    lines[0] = _clamp_hook(lines[0], fallback=planned.topic, limit=140)
    normalized_body = "\n".join(lines).strip()

    raw_hook = _scrub_ai_cliches(str(payload.get("hook_line") or lines[0]))
    sanitized_hook, leaked_hook_urls = _sanitize_body_urls(raw_hook)
    hook_line = _clamp_hook(sanitized_hook or lines[0], fallback=planned.topic, limit=140)

    merged_urls = list(dict.fromkeys([*planned.source_urls, *leaked_body_urls, *leaked_hook_urls]))
    tools_line = _format_bare_tools_line(planned)
    if tools_line and all(tm.name.lower() not in normalized_body.lower() for tm in planned.tool_mentions[:2]):
        candidate_body = f"{normalized_body}\n\n{tools_line}"
        if len(candidate_body) <= 3000:
            normalized_body = candidate_body
    elif tools_line and planned.tool_mentions and (planned.tool_mentions[0].domain or "") not in normalized_body:
        candidate_body = f"{normalized_body}\n\n{tools_line}"
        if len(candidate_body) <= 3000:
            normalized_body = candidate_body

    first_comment = _ensure_first_comment(str(payload.get("first_comment", "")), merged_urls, planned=planned)
    hashtags = _normalize_hashtags(payload.get("hashtags"), planned.domain, topic_seed=planned.topic)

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
            tool_mentions=planned.tool_mentions,
            hashtags=hashtags,
        )
    except ValidationError as exc:
        raise LinkedInCopyError(f"LinkedInPostDraft validation failed: {exc}") from exc
