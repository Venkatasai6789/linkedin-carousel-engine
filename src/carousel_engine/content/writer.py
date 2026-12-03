"""Topic pillar classification and structured LinkedIn carousel deck generation."""

import json
import re
from typing import Protocol

from pydantic import ValidationError

from carousel_engine.config import strip_code_fences
from carousel_engine.models import CarouselDeck, PillarId, SlideContent, SlideKind


class DeckGenerationError(ValueError):
    """Raised when LLM carousel script JSON cannot be parsed or fails schema validation."""


class TextLLMBackend(Protocol):
    def generate_text(self, prompt: str) -> str: ...


class GeminiTextBackend:
    def __init__(self, api_key: str, model: str = "gemini-4-hydrogen") -> None:
        from google import genai

        self._client = genai.Client(api_key=api_key)
        self._model = model

    def generate_text(self, prompt: str) -> str:
        from google.genai import types

        cfg = types.GenerateContentConfig(response_mime_type="application/json")
        resp = self._client.models.generate_content(
            model=self._model,
            contents=prompt,
            config=cfg,
        )
        return resp.text or ""


PILLAR_KEYWORDS: dict[PillarId, tuple[str, ...]] = {
    PillarId.FRONTEND: (
        "react", "next.js", "nextjs", "css", "tailwind", "typescript", "dom",
        "hydration", "ssr", "ui", "ux", "browser", "vite", "frontend", "accessibility",
    ),
    PillarId.BACKEND: (
        "postgres", "postgresql", "sql", "redis", "database", "index", "api", "rest",
        "graphql", "node", "python", "fastapi", "django", "pooling", "transaction", "backend",
    ),
    PillarId.SYSTEM_DESIGN: (
        "kubernetes", "k8s", "docker", "kafka", "load balancer", "rate limit", "caching",
        "microservice", "distributed", "queue", "scaling", "cdn", "aws", "cloud", "system design",
    ),
    PillarId.AI_ENGINEERING: (
        "llm", "rag", "vector", "embedding", "agent", "mcp", "prompt", "inference",
        "token", "quantization", "flux", "diffusion", "ai ", "chunking",
    ),
    PillarId.ENGINEERING_CRAFT: (
        "code review", "testing", "tdd", "refactor", "git", "ci/cd", "career",
        "architecture", "senior", "debug", "logging", "observability", "clean code",
    ),
}


def classify_topic_pillar(topic: str) -> PillarId:
    lowered = topic.lower()
    scores: dict[PillarId, int] = {pillar: 0 for pillar in PillarId}
    for pillar, terms in PILLAR_KEYWORDS.items():
        for term in terms:
            if term in lowered:
                scores[pillar] += 2 if " " in term else 1
    best_pillar = max(scores, key=lambda p: scores[p])
    return best_pillar if scores[best_pillar] > 0 else PillarId.ENGINEERING_CRAFT


def _offline_deck(topic: str, pillar: PillarId) -> CarouselDeck:
    samples: dict[PillarId, tuple[str, str, str, str, str]] = {
        PillarId.FRONTEND: (
            "FRONTEND",
            "Why hydration waterfalls slow your React app down",
            "async function UserPanel() {\n  const profile = await fetchProfile();\n  return <ProfileCard data={profile} />;\n}",
            "tsx",
            "Client fetches cascade on mount vs. Streamed Server Components",
        ),
        PillarId.BACKEND: (
            "BACKEND",
            "How connection pooling and smart indexes cut p99 latency",
            "CREATE INDEX CONCURRENTLY idx_orders_tenant_time\nON orders (tenant_id, created_at DESC)\nINCLUDE (status, total_cents);",
            "sql",
            "Opening raw DB connections per request vs. Bounded PgBouncer pool",
        ),
        PillarId.SYSTEM_DESIGN: (
            "SYSTEM DESIGN",
            "Backpressure patterns that save distributed queues under load",
            "func allowRequest(bucket *TokenBucket) bool {\n  return bucket.Take(1) == nil\n}",
            "go",
            "Unbounded retries storming downstream vs. Token bucket + jitter",
        ),
        PillarId.AI_ENGINEERING: (
            "AI SYSTEMS",
            "Why semantic chunking beats naive fixed-size RAG splits",
            "chunks = split_by_heading_and_tokens(\n    doc_markdown, max_tokens=380, overlap=48\n)",
            "python",
            "Blind 500-char splits cutting tables vs. Structure-aware boundaries",
        ),
        PillarId.ENGINEERING_CRAFT: (
            "CRAFT",
            "Four signals that separate high-leverage PRs from noisy diffs",
            "def apply_discount(total_cents: int, rate: float) -> int:\n    assert 0.0 <= rate <= 1.0\n    return round(total_cents * (1.0 - rate))",
            "python",
            "Massive unreviewed monolith diffs vs. Small typed vertical slices",
        ),
    }
    badge, sub, snippet, lang, comp = samples[pillar]
    left, right = comp.split(" vs. ")
    return CarouselDeck(
        topic=topic,
        pillar=pillar,
        caption=(
            f"Most teams miss the real bottleneck in {topic}.\n\n"
            f"Here is the practical breakdown:\n"
            f"- Isolate the hot path before rewriting\n"
            f"- Measure p95/p99 behavior under realistic load\n"
            f"- Keep boundaries typed and observable\n\n"
            f"What changed your approach to {topic}?"
        ),
        slides=[
            SlideContent(index=1, kind=SlideKind.COVER, badge=badge, headline=topic, body=sub),
            SlideContent(index=2, kind=SlideKind.BODY, badge="01", headline="Where Teams Lose Time First", body=f"Default settings around {topic} optimize for toy demos rather than production concurrency."),
            SlideContent(index=3, kind=SlideKind.CODE, badge="02", headline="Production-Safe Pattern", body="Make constraints explicit right at the boundary layer.", code_snippet=snippet, code_language=lang),
            SlideContent(index=4, kind=SlideKind.COMPARISON, badge="03", headline="Pattern Trade-Off", body="Small architectural shifts eliminate cascading bottlenecks.", comparison_left=left, comparison_right=right),
            SlideContent(index=5, kind=SlideKind.BODY, badge="04", headline="Verify Before You Ship", body="Benchmark cold starts, memory pressure, and error budgets before rolling out."),
            SlideContent(index=6, kind=SlideKind.CTA, badge="SAVE", headline="Follow for Daily Full-Stack Notes", body=f"Save this {badge.lower()} checklist for your next engineering review."),
        ],
    )


def _build_deck_prompt(topic: str, pillar: PillarId) -> str:
    return (
        f"Create a sharp, practitioner-level 6-slide LinkedIn carousel on: '{topic}' (Pillar: {pillar.value}).\n"
        "Constraints:\n"
        "- Short punchy copy so nothing overflows 1080x1350 slides: headline <= 56 chars, body <= 155 chars.\n"
        "- Include Slide 1 (cover), Slide 2 (body), Slide 3 (code, <= 6 lines), Slide 4 (comparison), Slide 5 (body), Slide 6 (cta).\n"
        "- Caption must have a hook <140 chars before the first line break, 3 concise bullets, 1 question, and ZERO URLs.\n"
        "Return ONLY valid JSON matching this exact shape:\n"
        '{"topic": str, "pillar": "'
        + pillar.value
        + '", "caption": str, "slides": ['
        '{"index": 1..6, "kind": "cover|body|code|comparison|cta", "badge": str, "headline": str, "body": str, '
        '"code_snippet": str|null, "code_language": str|null, "comparison_left": str|null, "comparison_right": str|null}]}\n'
    )


def generate_carousel_deck(
    topic: str,
    pillar: PillarId | None = None,
    backend: TextLLMBackend | None = None,
    offline: bool = False,
) -> CarouselDeck:
    resolved_pillar = pillar or classify_topic_pillar(topic)
    if offline or backend is None:
        return _offline_deck(topic, resolved_pillar)

    raw = backend.generate_text(_build_deck_prompt(topic, resolved_pillar))
    cleaned = strip_code_fences(raw)
    try:
        data = json.loads(cleaned)
        if not isinstance(data, dict):
            raise DeckGenerationError("LLM deck JSON must be an object")
        return CarouselDeck.model_validate(data)
    except (json.JSONDecodeError, ValidationError) as exc:
        raise DeckGenerationError(f"Invalid CarouselDeck JSON: {exc}") from exc
