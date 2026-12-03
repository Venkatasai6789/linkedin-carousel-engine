"""Polarity-agnostic HTML/CSS carousel template compiler and verified registry."""

import json
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, select_autoescape
from markupsafe import Markup
from pygments import highlight
from pygments.formatters import HtmlFormatter
from pygments.lexers import get_lexer_by_name, TextLexer

from carousel_engine.models import (
    BrandConfig,
    CarouselDeck,
    LayoutBlueprint,
    PaletteSpec,
    Polarity,
    TemplateEntry,
)

BASE_CSS_PATH = Path(__file__).with_name("base_styles.css")

PYGMENTS_STYLE_MAP: dict[str, str] = {
    "github-light": "friendly",
    "catppuccin-latte": "gruvbox-light",
    "friendly": "friendly",
    "default": "default",
    "tokyo-night": "night-owl",
    "night-owl": "night-owl",
    "one-dark-pro": "one-dark",
    "monokai": "monokai",
    "native": "native",
    "dracula": "dracula",
}

DECK_TEMPLATE_SOURCE = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>{{ deck.topic }}</title>
  <style>
    :root {
      --bg-canvas: {{ palette.bg_canvas }};
      --bg-surface: {{ palette.bg_surface }};
      --bg-card: {{ palette.bg_card }};
      --bg-glass: {{ palette.bg_glass }};
      --text-primary: {{ palette.text_primary }};
      --text-secondary: {{ palette.text_secondary }};
      --accent: {{ palette.accent }};
      --accent-glow: {{ palette.accent_glow }};
      --border-subtle: {{ palette.border_subtle }};
      --slide-padding: {{ blueprint.padding_px }}px;
      --card-radius: {{ blueprint.card_radius_px }}px;
    }
    {{ css_text }}
  </style>
</head>
<body class="polarity-{{ palette.polarity.value }}">
{% for slide in slides %}
  <section class="slide-page effect-{{ blueprint.background_effect }} align-{{ blueprint.header_alignment }} scale-{{ blueprint.headline_scale }} border-{{ blueprint.border_style }} kind-{{ slide.kind.value }}">
    <header class="slide-header">
      {% if slide.badge and blueprint.badge_style != 'none' %}
        <span class="badge badge-{{ blueprint.badge_style }}">{{ slide.badge }}</span>
      {% else %}
        <span></span>
      {% endif %}
      {% if not single_visual %}
        <span class="slide-counter">{{ "%02d" % slide.index }} / {{ "%02d" % total_slides }}</span>
      {% else %}
        <span></span>
      {% endif %}
    </header>

    <main class="slide-content {% if slide.kind.value == 'cover' and blueprint.artwork_slot == 'right_split' %}split-layout{% endif %}">
      {% if slide.kind.value == 'cover' and blueprint.artwork_slot == 'top' %}
        <div class="artwork-frame">{{ slide.artwork_svg }}</div>
      {% endif %}

      <div class="slide-main">
        <h1 class="slide-headline">{{ slide.headline }}</h1>
        {% if slide.kind.value == 'cover' %}
          <p class="slide-body">{{ slide.body }}</p>
        {% elif slide.kind.value == 'code' and slide.code_html %}
          <div class="surface-card">
            <p class="slide-body">{{ slide.body }}</p>
          </div>
          <div class="code-window">
            <div class="code-titlebar">
              <div class="code-dots"><span></span><span></span><span></span></div>
              <span class="code-lang">{{ slide.code_language or 'code' }}</span>
            </div>
            <div class="code-body">{{ slide.code_html }}</div>
          </div>
        {% elif slide.kind.value == 'comparison' %}
          <div class="surface-card">
            <p class="slide-body">{{ slide.body }}</p>
          </div>
          <div class="comparison-grid">
            <div class="comp-card">
              <span class="comp-label">Avoid</span>
              <p class="comp-text">{{ slide.comparison_left }}</p>
            </div>
            <div class="comp-card comp-highlight">
              <span class="comp-label">Recommended</span>
              <p class="comp-text">{{ slide.comparison_right }}</p>
            </div>
          </div>
        {% elif slide.kind.value == 'cta' %}
          <div class="surface-card">
            <p class="slide-body">{{ slide.body }}</p>
          </div>
          <div class="cta-card">
            <div class="author-avatar">{{ author_initials }}</div>
            <div class="author-meta">
              <div class="author-name">{{ brand.author_name }}</div>
              <div class="author-title">{{ brand.author_title }} &middot; {{ brand.linkedin_handle }}</div>
              <p class="slide-body" style="font-size: 24px; margin-top: 6px;">{{ brand.cta_text }}</p>
            </div>
          </div>
        {% else %}
          <div class="surface-card">
            <p class="slide-body">{{ slide.body }}</p>
          </div>
        {% endif %}
      </div>

      {% if slide.kind.value == 'cover' and blueprint.artwork_slot in ('bottom', 'right_split', 'background_subtle') %}
        <div class="artwork-frame">{{ slide.artwork_svg }}</div>
      {% endif %}
    </main>

    <footer class="slide-footer">
      <span class="footer-handle">{{ brand.linkedin_handle }} &middot; {{ deck.pillar.value.replace('_', ' ').title() }}</span>
      {% if blueprint.footer_style == 'progress_dots' %}
        <div class="progress-dots">
          {% for i in range(1, total_slides + 1) %}
            <span class="progress-dot {% if i == slide.index %}active{% endif %}"></span>
          {% endfor %}
        </div>
      {% elif single_visual %}
        <span class="swipe-pill">Brief &darr;</span>
      {% elif slide.kind.value == 'cover' %}
        <span class="swipe-pill">Swipe &rarr;</span>
      {% else %}
        <div class="progress-dots">
          {% for i in range(1, total_slides + 1) %}
            <span class="progress-dot {% if i == slide.index %}active{% endif %}"></span>
          {% endfor %}
        </div>
      {% endif %}
    </footer>
  </section>
{% endfor %}
</body>
</html>
"""


def _resolve_pygments_style(code_theme: str, polarity: Polarity) -> str:
    if code_theme in PYGMENTS_STYLE_MAP:
        return PYGMENTS_STYLE_MAP[code_theme]
    return "friendly" if polarity == Polarity.LIGHT else "night-owl"


def _highlight_code(code: str, language: str | None, code_theme: str, polarity: Polarity) -> Markup:
    try:
        lexer = get_lexer_by_name((language or "text").lower())
    except Exception:
        lexer = TextLexer()
    style_name = _resolve_pygments_style(code_theme, polarity)
    formatter = HtmlFormatter(noclasses=True, style=style_name)
    return Markup(highlight(code, lexer, formatter))


def _procedural_svg_artwork(palette: PaletteSpec, seed: int = 1) -> Markup:
    """Clean geometric node-diagram SVG matched to extracted palette tokens."""
    offset = (seed * 17) % 60
    svg = f"""
    <svg viewBox="0 0 860 280" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Architecture graphic">
      <rect x="2" y="2" width="856" height="276" rx="18" fill="{palette.bg_card}" stroke="{palette.border_subtle}" stroke-width="2"/>
      <line x1="180" y1="140" x2="430" y2="140" stroke="{palette.accent}" stroke-width="3" stroke-dasharray="8 8"/>
      <line x1="430" y1="140" x2="680" y2="95" stroke="{palette.border_subtle}" stroke-width="3"/>
      <line x1="430" y1="140" x2="680" y2="185" stroke="{palette.accent}" stroke-width="3"/>
      <rect x="70" y="94" width="160" height="92" rx="14" fill="{palette.bg_surface}" stroke="{palette.border_subtle}" stroke-width="2"/>
      <circle cx="150" cy="140" r="18" fill="{palette.accent}" opacity="0.9"/>
      <rect x="350" y="88" width="160" height="104" rx="16" fill="{palette.bg_surface}" stroke="{palette.accent}" stroke-width="2.5"/>
      <rect x="382" y="122" width="96" height="14" rx="7" fill="{palette.text_primary}" opacity="0.85"/>
      <rect x="382" y="146" width="64" height="10" rx="5" fill="{palette.text_secondary}" opacity="0.65"/>
      <rect x="630" y="54" width="160" height="74" rx="14" fill="{palette.bg_surface}" stroke="{palette.border_subtle}" stroke-width="2"/>
      <rect x="630" y="152" width="160" height="74" rx="14" fill="{palette.bg_surface}" stroke="{palette.accent}" stroke-width="2"/>
      <circle cx="{665 + offset // 6}" cy="189" r="10" fill="{palette.accent}"/>
      <rect x="690" y="182" width="76" height="14" rx="7" fill="{palette.text_primary}" opacity="0.85"/>
    </svg>
    """
    return Markup(svg.strip())


def compile_blueprint_to_template(blueprint: LayoutBlueprint, output_dir: Path) -> Path:
    """Compile a LayoutBlueprint into a self-contained polarity-agnostic HTML/CSS template."""
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "blueprint.json").write_text(
        blueprint.model_dump_json(indent=2), encoding="utf-8"
    )
    (output_dir / "style.css").write_text(
        BASE_CSS_PATH.read_text(encoding="utf-8"), encoding="utf-8"
    )
    (output_dir / "deck.html.j2").write_text(DECK_TEMPLATE_SOURCE, encoding="utf-8")
    return output_dir


def render_deck_html(
    template_dir: Path,
    deck: CarouselDeck,
    palette: PaletteSpec,
    brand: BrandConfig,
    single_visual: bool = False,
) -> str:
    blueprint = LayoutBlueprint.model_validate_json(
        (template_dir / "blueprint.json").read_text(encoding="utf-8")
    )
    css_text = (template_dir / "style.css").read_text(encoding="utf-8")
    env = Environment(
        loader=FileSystemLoader(str(template_dir)),
        autoescape=select_autoescape(["html", "j2"]),
    )
    template = env.get_template("deck.html.j2")

    initials = "".join(part[0].upper() for part in brand.author_name.split()[:2]) or "DB"
    selected_slides = deck.slides[:1] if single_visual else deck.slides
    enriched_slides: list[dict[str, Any]] = []
    for s in selected_slides:
        item = s.model_dump()
        item["kind"] = s.kind
        item["code_html"] = (
            _highlight_code(s.code_snippet, s.code_language, palette.code_theme, palette.polarity)
            if s.code_snippet
            else None
        )
        item["artwork_svg"] = _procedural_svg_artwork(palette, seed=s.index)
        enriched_slides.append(item)

    return template.render(
        deck=deck,
        slides=enriched_slides,
        total_slides=len(selected_slides),
        palette=palette,
        blueprint=blueprint,
        brand=brand,
        author_initials=initials,
        single_visual=single_visual,
        css_text=Markup(css_text),
    )


def load_verified_templates(registry_path: Path) -> list[TemplateEntry]:
    if not registry_path.exists():
        return []
    raw = json.loads(registry_path.read_text(encoding="utf-8"))
    return [TemplateEntry.model_validate(item) for item in raw]


def register_verified_template(entry: TemplateEntry, registry_path: Path) -> None:
    entries = load_verified_templates(registry_path)
    filtered = [item for item in entries if item.template_id != entry.template_id]
    filtered.append(entry)
    registry_path.parent.mkdir(parents=True, exist_ok=True)
    registry_path.write_text(
        json.dumps([item.model_dump(mode="json") for item in filtered], indent=2),
        encoding="utf-8",
    )
