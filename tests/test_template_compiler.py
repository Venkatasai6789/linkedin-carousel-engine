from pathlib import Path
from carousel_engine.models import (
    BrandConfig,
    CarouselDeck,
    LayoutBlueprint,
    PaletteSpec,
    PillarId,
    Polarity,
    SlideContent,
    SlideKind,
    TemplateEntry,
)
from carousel_engine.templates.compiler import (
    compile_blueprint_to_template,
    load_verified_templates,
    register_verified_template,
    render_deck_html,
)


def _sample_blueprint() -> LayoutBlueprint:
    return LayoutBlueprint(
        template_id="tpl_soft_aura",
        archetype="soft_aura_glass",
        source_pin_id="pin_1",
        was_collage_isolated=True,
        header_alignment="left",
        padding_px=68,
        card_radius_px=24,
        border_style="hairline",
        background_effect="aura_glow",
        headline_scale="xl",
        badge_style="pill",
        artwork_slot="bottom",
        footer_style="avatar_cta",
    )


def _sample_palette(polarity: Polarity) -> PaletteSpec:
    if polarity == Polarity.LIGHT:
        return PaletteSpec(
            pillar=PillarId.FRONTEND,
            name="Pin Light Frost",
            polarity=Polarity.LIGHT,
            source_pin_id="pin_light",
            extracted_swatches=["#F4F4FB", "#FFFFFF", "#5B46F6", "#0F172A"],
            bg_canvas="#F4F4FB",
            bg_surface="#EBEBF8",
            bg_card="#FFFFFF",
            bg_glass="rgba(255,255,255,0.82)",
            text_primary="#0F172A",
            text_secondary="#475569",
            accent="#5B46F6",
            accent_glow="rgba(91,70,246,0.25)",
            border_subtle="#D4D4EA",
            code_theme="github-light",
        )
    return PaletteSpec(
        pillar=PillarId.BACKEND,
        name="Pin Dark Obsidian",
        polarity=Polarity.DARK,
        source_pin_id="pin_dark",
        extracted_swatches=["#0D1117", "#161B22", "#B8FF2E", "#F8FAFC"],
        bg_canvas="#0D1117",
        bg_surface="#131922",
        bg_card="#161B22",
        bg_glass="rgba(22,27,34,0.80)",
        text_primary="#F8FAFC",
        text_secondary="#9CA3AF",
        accent="#B8FF2E",
        accent_glow="rgba(184,255,46,0.24)",
        border_subtle="#263042",
        code_theme="tokyo-night",
    )


def _sample_deck() -> CarouselDeck:
    return CarouselDeck(
        topic="Postgres Index Internals",
        pillar=PillarId.BACKEND,
        caption="Stop full-table scans.\n\nSave this guide.\n\nWhich index tripped you up?",
        slides=[
            SlideContent(index=1, kind=SlideKind.COVER, badge="SYSTEMS", headline="Why Your SQL Query Still Scans Everything", body="How B-Tree indexes actually work under the hood."),
            SlideContent(index=2, kind=SlideKind.BODY, badge="01", headline="Sequential Scans Hurt at 10M Rows", body="Without an index, Postgres reads every 8KB heap page from disk."),
            SlideContent(index=3, kind=SlideKind.CODE, badge="02", headline="Composite Index Order Matters", body="Put equality columns first, range columns second.", code_snippet="CREATE INDEX idx_orders_user_date\nON orders (user_id, created_at DESC);", code_language="sql"),
            SlideContent(index=4, kind=SlideKind.COMPARISON, badge="03", headline="Heap Lookup vs Covering Index", body="INCLUDE lets Postgres answer directly from the index.", comparison_left="Index -> Random Heap I/O", comparison_right="Index-Only Scan -> Zero Heap Reads"),
            SlideContent(index=5, kind=SlideKind.BODY, badge="04", headline="Check Your Plan Before Shipping", body="Run EXPLAIN (ANALYZE, BUFFERS) on realistic cardinality."),
            SlideContent(index=6, kind=SlideKind.CTA, badge="SAVE", headline="Follow for Daily Full-Stack Notes", body="Bookmark this carousel for your next query review."),
        ],
    )


def test_compile_blueprint_emits_polarity_agnostic_css_variables(tmp_path: Path):
    tpl_dir = compile_blueprint_to_template(_sample_blueprint(), tmp_path / "tpl_soft_aura")
    css_text = (tpl_dir / "style.css").read_text(encoding="utf-8")
    assert "var(--bg-canvas)" in css_text
    assert "var(--bg-card)" in css_text
    assert "var(--text-primary)" in css_text
    assert "var(--accent)" in css_text
    assert (tpl_dir / "blueprint.json").exists()
    assert (tpl_dir / "deck.html.j2").exists()


def test_render_deck_html_applies_light_and_dark_palettes_and_pygments(tmp_path: Path):
    tpl_dir = compile_blueprint_to_template(_sample_blueprint(), tmp_path / "tpl_soft_aura")
    brand = BrandConfig(author_name="Priya Dev", author_title="Principal Full-Stack", linkedin_handle="@priyadev", cta_text="Follow for more!")
    deck = _sample_deck()

    light_html = render_deck_html(tpl_dir, deck, _sample_palette(Polarity.LIGHT), brand)
    dark_html = render_deck_html(tpl_dir, deck, _sample_palette(Polarity.DARK), brand)

    assert "#F4F4FB" in light_html and "#5B46F6" in light_html
    assert "#0D1117" in dark_html and "#B8FF2E" in dark_html
    assert "highlight" in light_html and "CREATE" in light_html
    assert "@priyadev" in dark_html
    assert "Index-Only Scan" in dark_html


def test_registry_persists_verified_templates_idempotently(tmp_path: Path):
    reg_path = tmp_path / "registry.json"
    entry = TemplateEntry(
        template_id="tpl_soft_aura",
        source_pin_id="pin_1",
        template_dir=tmp_path / "tpl_soft_aura",
        verified_light=True,
        verified_dark=True,
        created_at="2026-12-03T15:00:00Z",
    )
    register_verified_template(entry, reg_path)
    register_verified_template(entry, reg_path)
    loaded = load_verified_templates(reg_path)
    assert len(loaded) == 1
    assert loaded[0].template_id == "tpl_soft_aura"
