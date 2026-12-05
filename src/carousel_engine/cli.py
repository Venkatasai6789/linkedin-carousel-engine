"""Typer CLI for Pinterest-driven carousel extraction, palette grounding, and rendering."""

from datetime import date, datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
from typing import Optional

import typer

from carousel_engine.config import load_brand_config, load_palettes, save_palettes, validate_palette_accessibility
from carousel_engine.content.writer import (
    DeckGenerationError,
    GeminiTextBackend,
    classify_topic_pillar,
    generate_carousel_deck,
)
from carousel_engine.extraction.layout_extractor import (
    GeminiDesignAnalyzer,
    OfflineDesignAnalyzer,
    extract_references as run_extract_references,
)
from carousel_engine.generators.gemini_antigravity import (
    AntigravityAutomationError,
    AntigravityConversationClient,
    AntigravityIdeImageBackend,
    DEFAULT_GEMINI_IMAGE_MODEL,
    GeminiApiCliImageBackend,
    GeminiImageError,
    OfflineGeminiSpecimenBackend,
    PlaywrightDynamicCarouselBackend,
    detect_antigravity_cli,
    export_gemini_antigravity_manifest,
    generate_gemini_carousel,
)
from carousel_engine.generators.inference_sh import (
    BeltRunnerError,
    DEFAULT_MULTIREF_APP,
    export_belt_manifest,
    run_belt_carousel,
)
from carousel_engine.models import (
    BrandConfig,
    CarouselDeck,
    DaySlotKind,
    ExtractedReferences,
    FluxCarouselJob,
    LayoutBlueprint,
    LinkedInPostDraft,
    PaletteSpec,
    PillarId,
    PinAsset,
    Polarity,
    PublishRecord,
    SlideContent,
    SlideKind,
    TemplateEntry,
    TrendCandidate,
    VisualDesignAnalysis,
)
from carousel_engine.linkedin import (
    DEFAULT_MAX_DAILY_IMAGES,
    DEFAULT_QUEUE_ROOT,
    DEFAULT_WATCHTOWER_STATE,
    DuplicateDayPublishError,
    GeminiLinkedInCopyBackend,
    LinkedInAPIError,
    LinkedInAuthError,
    LinkedInClient,
    LinkedInCopyError,
    LinkedInOAuthError,
    LinkedInPartialPublishError,
    PrePublishReviewError,
    PublishGateError,
    WatchtowerQuotaError,
    build_linkedin_auth_url,
    build_weekly_plan,
    build_windows_powershell_task_commands,
    build_windows_schtasks_commands,
    capture_linkedin_callback,
    collect_used_pin_ids,
    enable_windows_wake_timers_commands,
    exchange_linkedin_code,
    generate_linkedin_post,
    git_sync_pull,
    load_publish_history,
    prepare_daily_bundle,
    record_published_post,
    resolve_day_slot,
    resolve_dynamic_pinterest_refs,
    resolve_dynamic_pinterest_refs_with_ids,
    resolve_review_api_key,
    review_before_publish,
    run_watchtower_bounded_window,
    run_watchtower_loop,
    run_watchtower_once,
    today_ist,
    verify_publish_readiness,
)
from carousel_engine.linkedin.planner import _WEEKDAY_NAMES, load_schedule
from carousel_engine.trends.sources import TrendScrapingError, fetch_all_trends
from carousel_engine.trends.vetter import vet_and_rank_trends
from carousel_engine.pinterest.client import PinterestClient, sync_local_inspirations
from carousel_engine.pinterest.downloader import (
    PinDownloadError,
    download_pin_from_url,
    download_pins_with_playwright,
    scrape_pinterest_search_pins,
)
from carousel_engine.pinterest.oauth import run_local_oauth_flow
from carousel_engine.prompt_engineer.engine import (
    GeminiPromptEngineerBackend,
    PromptEngineeringError,
    engineer_flux_carousel_job,
)
from carousel_engine.renderer.comparison import build_comparison_sheet, compare_flux_outputs
from carousel_engine.renderer.slide_renderer import render_carousel
from carousel_engine.renderer.visual_qa import run_visual_qa
from carousel_engine.templates.analyzer import (
    GeminiVisionBackend,
    OfflineFallbackVisionBackend,
    analyze_pin_to_blueprint,
)
from carousel_engine.templates.compiler import (
    compile_blueprint_to_template,
    load_verified_templates,
    register_verified_template,
    render_deck_html,
)
from carousel_engine.templates.palette_extractor import extract_palette_from_pin


def _load_dotenv(dotenv_path: Path = Path(".env")) -> None:
    """Load local `.env` variables for CLI sessions without overriding shell/CI env or pytest."""
    if "pytest" in sys.modules or not dotenv_path.exists():
        return
    for raw_line in dotenv_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        clean_key = key.strip()
        clean_val = val.strip().strip('"').strip("'")
        if clean_key and clean_val:
            os.environ.setdefault(clean_key, clean_val)


_load_dotenv()

app = typer.Typer(help="Pinterest-driven LinkedIn carousel design & comparison engine.")


def _pin_from_path(pin_path: Path, pin_id: str | None = None) -> PinAsset:
    if not pin_path.exists():
        raise typer.BadParameter(f"Pin image not found: {pin_path}")
    digest = hashlib.sha256(pin_path.read_bytes()).hexdigest()[:10]
    resolved_id = pin_id or f"{pin_path.stem}_{digest}"
    return PinAsset(
        pin_id=resolved_id,
        source="local",
        title=pin_path.stem.replace("_", " ").title(),
        local_path=pin_path,
    )


def _qa_test_palette(polarity: Polarity, source_pin_id: str) -> PaletteSpec:
    """Synthetic dual-polarity test palette used solely inside Playwright overflow QA."""
    if polarity == Polarity.LIGHT:
        return PaletteSpec(
            pillar=PillarId.FRONTEND,
            name="QA Light Fixture",
            polarity=Polarity.LIGHT,
            source_pin_id=source_pin_id,
            extracted_swatches=["#F8FAFC", "#FFFFFF", "#5B46F6", "#0F172A"],
            bg_canvas="#F8FAFC",
            bg_surface="#EEF2FF",
            bg_card="#FFFFFF",
            bg_glass="rgba(255,255,255,0.82)",
            text_primary="#0F172A",
            text_secondary="#475569",
            accent="#5B46F6",
            accent_glow="rgba(91,70,246,0.22)",
            border_subtle="#CBD5E1",
            code_theme="github-light",
        )
    return PaletteSpec(
        pillar=PillarId.BACKEND,
        name="QA Dark Fixture",
        polarity=Polarity.DARK,
        source_pin_id=source_pin_id,
        extracted_swatches=["#0D1117", "#161B22", "#B8FF2E", "#F8FAFC"],
        bg_canvas="#0D1117",
        bg_surface="#131922",
        bg_card="#161B22",
        bg_glass="rgba(22,27,34,0.82)",
        text_primary="#F8FAFC",
        text_secondary="#9CA3AF",
        accent="#B8FF2E",
        accent_glow="rgba(184,255,46,0.24)",
        border_subtle="#263042",
        code_theme="tokyo-night",
    )


def _qa_test_deck() -> CarouselDeck:
    return CarouselDeck(
        topic="Template QA Validation",
        pillar=PillarId.BACKEND,
        caption="QA check.",
        slides=[
            SlideContent(index=1, kind=SlideKind.COVER, badge="QA", headline="Full-Stack Architecture Blueprint", body="Layout and typography stress verification slide."),
            SlideContent(index=2, kind=SlideKind.BODY, badge="01", headline="Clear Structural Hierarchy", body="Checks padding, surface radius, contrast, and text wrapping."),
            SlideContent(index=3, kind=SlideKind.CODE, badge="02", headline="Syntax Highlight Block", body="Ensures monospace code snippets stay inside slide bounds.", code_snippet="SELECT id, status FROM jobs WHERE status = 'ready';", code_language="sql"),
            SlideContent(index=4, kind=SlideKind.COMPARISON, badge="03", headline="Balanced Grid Comparison", body="Side-by-side comparison block alignment verification.", comparison_left="Unbounded request burst", comparison_right="Token bucket rate guard"),
            SlideContent(index=5, kind=SlideKind.BODY, badge="04", headline="Consistent Slide Margins", body="Ensures footer progress bar never collides with content."),
            SlideContent(index=6, kind=SlideKind.CTA, badge="SAVE", headline="Author Footer Verification", body="Validates CTA profile card geometry."),
        ],
    )


@app.command("pinterest-auth")
def pinterest_auth(
    token_out: Path = typer.Option(Path("pinterest.token.json"), help="Where to save Pinterest OAuth token JSON"),
    port: int = typer.Option(8765, help="Local callback port"),
) -> None:
    """Authorize Pinterest API v5 (boards:read, pins:read) via local browser OAuth."""
    client_id = os.environ.get("PINTEREST_CLIENT_ID")
    client_secret = os.environ.get("PINTEREST_CLIENT_SECRET")
    if not client_id or not client_secret:
        typer.echo("Set PINTEREST_CLIENT_ID and PINTEREST_CLIENT_SECRET first.", err=True)
        raise typer.Exit(code=1)
    token_data = run_local_oauth_flow(client_id, client_secret, token_out, port=port)
    typer.echo(f"Pinterest OAuth connected. Token saved to {token_out} (expires {token_data.get('expires_at')}).")


@app.command("sync-pins")
def sync_pins(
    board_id: Optional[str] = typer.Option(None, help="Pinterest Board ID to sync via API v5"),
    inspirations_dir: Path = typer.Option(Path("assets/inspirations"), help="Directory for pin assets"),
) -> None:
    """Sync carousel pins from Pinterest API v5 board or local inspirations directory."""
    token = os.environ.get("PINTEREST_ACCESS_TOKEN")
    if board_id and token:
        client = PinterestClient(access_token=token)
        pins = client.sync_board(board_id, dest_dir=inspirations_dir)
        typer.echo(f"Synced {len(pins)} new pins from Pinterest board {board_id}.")
    else:
        pins = sync_local_inspirations(inspirations_dir, index_path=inspirations_dir / "pins_index.json")
        typer.echo(f"Synced {len(pins)} new local inspiration images from {inspirations_dir}.")


@app.command("download-pin")
def download_pin_cmd(
    pin_url: list[str] = typer.Option(..., help="Public Pinterest pin URL(s) (never screenshots; downloads original image)"),
    out_dir: Path = typer.Option(Path("assets/inspirations"), help="Directory to store downloaded full-res pins"),
    min_width: int = typer.Option(700, help="Minimum image width in pixels"),
    min_height: int = typer.Option(700, help="Minimum image height in pixels"),
    allow_banner: bool = typer.Option(False, help="Allow wide banner collages where height >= 250px and width >= min_width"),
    browser: bool = typer.Option(False, help="Use Chromium DOM original-image download instead of direct HTTP"),
    profile_dir: Optional[Path] = typer.Option(None, help="Persistent Chromium profile directory for signed-in sessions"),
    headless: bool = typer.Option(False, help="Run Chromium headless when --browser is set"),
) -> None:
    """Download high-resolution original images from Pinterest pin URLs without taking screenshots."""
    try:
        if browser:
            assets = download_pins_with_playwright(
                pin_urls=pin_url,
                dest_dir=out_dir,
                profile_dir=profile_dir,
                headed=not headless,
                min_width=min_width,
                min_height=min_height,
                allow_banner=allow_banner,
            )
        else:
            assets = [
                download_pin_from_url(
                    u,
                    dest_dir=out_dir,
                    min_width=min_width,
                    min_height=min_height,
                    allow_banner=allow_banner,
                )
                for u in pin_url
            ]
    except PinDownloadError as exc:
        typer.echo(f"Download failed: {exc}", err=True)
        raise typer.Exit(code=1) from exc

    from PIL import Image

    for asset in assets:
        with Image.open(asset.local_path) as im:
            w, h = im.size
        typer.echo(f"Downloaded pin {asset.pin_id} ({w}x{h}) -> {asset.local_path} [source={asset.image_url}]")


@app.command("scrape-pins")
def scrape_pins_cmd(
    query: list[str] = typer.Option(..., help="Public Pinterest search query (e.g. 'linkedin carousel ui design')"),
    out_dir: Path = typer.Option(Path("assets/inspirations_hires"), help="Directory for full-res scraped pins"),
    limit_per_query: int = typer.Option(8, help="Max high-res portrait pins saved per query"),
    portrait_only: bool = typer.Option(True, help="Keep portrait (height > width) pins only"),
    min_width: int = typer.Option(700, help="Minimum image width in pixels"),
    min_height: int = typer.Option(700, help="Minimum image height in pixels"),
    headed: bool = typer.Option(False, help="Run Chromium window visibly"),
    profile_dir: Optional[Path] = typer.Option(None, help="Optional persistent Chromium profile directory"),
) -> None:
    """Scrape public Pinterest search results in Chromium DOM and download full-resolution original pins."""
    try:
        assets = scrape_pinterest_search_pins(
            queries=query,
            dest_dir=out_dir,
            limit_per_query=limit_per_query,
            portrait_only=portrait_only,
            min_width=min_width,
            min_height=min_height,
            headed=headed,
            profile_dir=profile_dir,
        )
    except PinDownloadError as exc:
        typer.echo(f"Scrape failed: {exc}", err=True)
        raise typer.Exit(code=1) from exc

    from PIL import Image

    for asset in assets:
        with Image.open(asset.local_path) as im:
            w, h = im.size
        typer.echo(f"Scraped {asset.pin_id} ({w}x{h}) -> {asset.local_path} [source={asset.image_url}]")
    typer.echo(f"Total full-resolution pins saved: {len(assets)} -> {out_dir}")


@app.command("extract-palette")
def extract_palette(
    pin_path: Path = typer.Option(..., help="Path to Pinterest inspiration pin image"),
    pillar: PillarId = typer.Option(..., help="Full-Stack pillar to assign extracted palette"),
    palettes_file: Path = typer.Option(Path("config/topic_palettes.yaml"), help="YAML file storing grounded palettes"),
    name: Optional[str] = typer.Option(None, help="Optional display name for palette"),
) -> None:
    """Extract a zero-hallucination color palette directly from a Pinterest pin's pixels."""
    pin = _pin_from_path(pin_path)
    palette = extract_palette_from_pin(pin, pillar=pillar, name=name)
    validate_palette_accessibility(palette)
    existing = load_palettes(palettes_file) if palettes_file.exists() else {}
    existing[pillar] = palette
    save_palettes(existing, palettes_file)
    typer.echo(
        f"Extracted {palette.polarity.value} palette from {pin.pin_id} -> {pillar.value} "
        f"[canvas={palette.bg_canvas}, card={palette.bg_card}, accent={palette.accent}]"
    )


@app.command("compile-template")
def compile_template(
    pin_path: Path = typer.Option(..., help="Path to Pinterest layout pin image"),
    template_id: Optional[str] = typer.Option(None, help="Target template identifier"),
    templates_dir: Path = typer.Option(Path("templates"), help="Root templates directory"),
    brand_file: Path = typer.Option(Path("config/brand.yaml"), help="Brand config YAML"),
    offline: bool = typer.Option(False, help="Use Pillow structural fallback instead of Gemini Vision API"),
) -> None:
    """Compile a Pinterest layout pin into a verified dual-polarity HTML/CSS template."""
    pin = _pin_from_path(pin_path)
    resolved_id = template_id or f"tpl_{pin.pin_id}"

    if offline:
        backend = OfflineFallbackVisionBackend()
    else:
        api_key = os.environ.get("GEMINI_API_KEY")
        if not api_key:
            typer.echo("Set GEMINI_API_KEY or pass --offline.", err=True)
            raise typer.Exit(code=1)
        backend = GeminiVisionBackend(api_key=api_key)

    blueprint = analyze_pin_to_blueprint(pin, backend=backend, template_id=resolved_id)
    tpl_dir = compile_blueprint_to_template(blueprint, templates_dir / "verified" / resolved_id)
    brand = load_brand_config(brand_file)
    qa_deck = _qa_test_deck()

    for polarity in (Polarity.LIGHT, Polarity.DARK):
        qa_html = render_deck_html(tpl_dir, qa_deck, _qa_test_palette(polarity, pin.pin_id), brand)
        qa = run_visual_qa(qa_html, template_id=resolved_id, polarity=polarity, expected_slides=len(qa_deck.slides))
        if not qa.passed:
            typer.echo(f"Template {resolved_id} failed {polarity.value} QA: {qa.issues}", err=True)
            raise typer.Exit(code=1)

    entry = TemplateEntry(
        template_id=resolved_id,
        source_pin_id=pin.pin_id,
        template_dir=tpl_dir,
        verified_light=True,
        verified_dark=True,
        created_at=datetime.now(timezone.utc).isoformat(),
    )
    register_verified_template(entry, templates_dir / "verified" / "registry.json")
    typer.echo(f"Verified and registered template '{resolved_id}' (archetype={blueprint.archetype}).")


@app.command("generate-carousel")
def generate_carousel(
    topic: str = typer.Option(..., help="Full-Stack / SWE carousel topic"),
    layout_pin_path: Path = typer.Option(..., help="Pinterest image providing layout inspiration"),
    palette_pin_path: Optional[Path] = typer.Option(None, help="Pinterest image providing color palette mood"),
    template_id: Optional[str] = typer.Option(None, help="Verified template ID to use"),
    pillar: Optional[PillarId] = typer.Option(None, help="Override automatic topic pillar classification"),
    templates_dir: Path = typer.Option(Path("templates"), help="Templates root directory"),
    palettes_file: Path = typer.Option(Path("config/topic_palettes.yaml"), help="Grounded topic palettes YAML"),
    brand_file: Path = typer.Option(Path("config/brand.yaml"), help="Brand config YAML"),
    out_dir: Path = typer.Option(Path("output/latest"), help="Output directory for slides, PDF, and comparison"),
    offline: bool = typer.Option(False, help="Run offline without Gemini API calls"),
) -> None:
    """Generate a Full-Stack carousel combining Pinterest layout + Pinterest color mood + side-by-side comparison."""
    resolved_pillar = pillar or classify_topic_pillar(topic)
    layout_pin = _pin_from_path(layout_pin_path)

    # Resolve palette from explicit Pinterest pin or pre-extracted topic_palettes.yaml (never LLM-invented)
    if palette_pin_path is not None:
        palette_pin = _pin_from_path(palette_pin_path)
        palette = extract_palette_from_pin(palette_pin, pillar=resolved_pillar)
    else:
        palettes = load_palettes(palettes_file) if palettes_file.exists() else {}
        if resolved_pillar not in palettes:
            typer.echo(
                f"No extracted palette found for {resolved_pillar.value}. Pass --palette-pin-path or run `extract-palette`.",
                err=True,
            )
            raise typer.Exit(code=1)
        palette = palettes[resolved_pillar]
        palette_pin = layout_pin
        index_path = layout_pin_path.parent / "pins_index.json"
        if index_path.exists():
            import json
            idx_data = json.loads(index_path.read_text(encoding="utf-8"))
            if palette.source_pin_id in idx_data:
                palette_pin = PinAsset.model_validate(idx_data[palette.source_pin_id])

    registry = load_verified_templates(templates_dir / "verified" / "registry.json")
    entry = next((e for e in registry if template_id and e.template_id == template_id), None)
    if entry is None:
        if template_id:
            typer.echo(f"Verified template '{template_id}' not found in registry; compiling from {layout_pin_path}...")
        compile_template(
            pin_path=layout_pin_path,
            template_id=template_id,
            templates_dir=templates_dir,
            brand_file=brand_file,
            offline=offline,
        )
        registry = load_verified_templates(templates_dir / "verified" / "registry.json")
        entry = registry[-1]

    blueprint = LayoutBlueprint.model_validate_json((entry.template_dir / "blueprint.json").read_text(encoding="utf-8"))
    brand: BrandConfig = load_brand_config(brand_file)

    if offline:
        text_backend = None
    else:
        api_key = os.environ.get("GEMINI_API_KEY")
        if not api_key:
            typer.echo("Set GEMINI_API_KEY or pass --offline.", err=True)
            raise typer.Exit(code=1)
        text_backend = GeminiTextBackend(api_key=api_key)
    deck = generate_carousel_deck(topic=topic, pillar=resolved_pillar, backend=text_backend, offline=offline)
    html = render_deck_html(entry.template_dir, deck, palette, brand)
    qa = run_visual_qa(html, template_id=entry.template_id, polarity=palette.polarity, expected_slides=len(deck.slides))
    if not qa.passed:
        typer.echo(f"Generated carousel failed Visual QA: {qa.issues}", err=True)
        raise typer.Exit(code=1)

    rendered = render_carousel(html, out_dir=out_dir)
    report = build_comparison_sheet(
        layout_pin=layout_pin,
        palette_pin=palette_pin,
        blueprint=blueprint,
        palette=palette,
        slide_paths=rendered.slide_paths,
        qa_passed=qa.passed,
        out_dir=out_dir,
    )
    (out_dir / "caption.txt").write_text(deck.caption, encoding="utf-8")
    typer.echo(
        f"Generated {len(rendered.slide_paths)} slides -> {out_dir}\n"
        f"PDF: {rendered.pdf_path}\n"
        f"Comparison Sheet: {report.comparison_image_path} (Palette Match: {report.palette_match_ratio * 100:.0f}%)"
    )


@app.command("extract-references")
def extract_references_cmd(
    layout_pin_path: Path = typer.Option(..., help="Pinterest image providing layout inspiration (Image 1)"),
    palette_pin_path: Path = typer.Option(..., help="Pinterest image providing color mood inspiration (Image 2)"),
    pillar: PillarId = typer.Option(PillarId.BACKEND, help="Target Full-Stack pillar"),
    out_dir: Path = typer.Option(Path("output/refs"), help="Directory for isolated 4:5 refs, Canny edges, and specs"),
    offline: bool = typer.Option(False, help="Use offline heuristic layout extractor instead of Gemini Vision"),
) -> None:
    """Isolate single-slide Layout Ref (896x1120) + Canny edges and extract pixel Palette Ref."""
    if offline:
        backend = OfflineDesignAnalyzer()
    else:
        api_key = os.environ.get("GEMINI_API_KEY")
        if not api_key:
            typer.echo("Set GEMINI_API_KEY or pass --offline.", err=True)
            raise typer.Exit(code=1)
        backend = GeminiDesignAnalyzer(api_key=api_key)

    refs = run_extract_references(
        layout_pin=_pin_from_path(layout_pin_path),
        palette_pin=_pin_from_path(palette_pin_path),
        pillar=pillar,
        out_dir=out_dir,
        backend=backend,
    )
    typer.echo(
        f"Extracted references -> {out_dir}\n"
        f"Layout Ref: {refs.layout_ref_path} (archetype={refs.design_analysis.design_archetype}, collage_isolated={refs.design_analysis.is_collage})\n"
        f"Canny Map: {refs.layout_canny_path}\n"
        f"Palette ({refs.palette.polarity.value}): canvas={refs.palette.bg_canvas}, card={refs.palette.bg_card}, accent={refs.palette.accent}"
    )


@app.command("engineer-prompts")
def engineer_prompts_cmd(
    topic: str = typer.Option(..., help="Full-Stack / SWE carousel topic"),
    refs_dir: Path = typer.Option(Path("output/refs"), help="Directory containing refs_manifest.json"),
    brand_file: Path = typer.Option(Path("config/brand.yaml"), help="Brand config YAML"),
    pillar: Optional[PillarId] = typer.Option(None, help="Override topic pillar classification"),
    out_file: Optional[Path] = typer.Option(None, help="Output flux_job.json path"),
    offline: bool = typer.Option(False, help="Use offline prompt builder instead of Gemini multimodal prompt engineer"),
) -> None:
    """Run experienced FLUX prompt engineer over Layout Ref + Palette Ref + Topic."""
    manifest_path = refs_dir / "refs_manifest.json"
    if not manifest_path.exists():
        typer.echo(f"Missing {manifest_path}. Run `extract-references` first.", err=True)
        raise typer.Exit(code=1)

    refs = ExtractedReferences.model_validate_json(manifest_path.read_text(encoding="utf-8"))
    brand = load_brand_config(brand_file)

    if offline:
        backend = None
    else:
        api_key = os.environ.get("GEMINI_API_KEY")
        if not api_key:
            typer.echo("Set GEMINI_API_KEY or pass --offline.", err=True)
            raise typer.Exit(code=1)
        backend = GeminiPromptEngineerBackend(api_key=api_key)

    job = engineer_flux_carousel_job(
        topic=topic,
        refs=refs,
        brand=brand,
        pillar=pillar,
        backend=backend,
        offline=offline,
        out_file=out_file,
    )
    resolved_out = out_file or (refs.layout_ref_path.parent / "flux_job.json")
    typer.echo(f"Engineered {len(job.slides)} FLUX slide prompts -> {resolved_out} (pillar={job.pillar.value}).")


@app.command("compare-outputs")
def compare_outputs_cmd(
    flux_job: Path = typer.Option(Path("output/refs/flux_job.json"), help="Path to flux_job.json"),
    slides_dir: Path = typer.Option(Path("output/flux_run"), help="Directory containing FLUX-generated slide_01.png.."),
    out_dir: Path = typer.Option(Path("output/flux_run"), help="Directory to write comparison_sheet.png and report"),
) -> None:
    """Compare Pinterest Layout Ref + Palette Ref side-by-side against FLUX-generated slides."""
    job = FluxCarouselJob.model_validate_json(flux_job.read_text(encoding="utf-8"))
    report = compare_flux_outputs(job, slides_dir=slides_dir, out_dir=out_dir)
    typer.echo(
        f"Comparison Sheet: {report.comparison_image_path}\n"
        f"Palette Match: {report.palette_match_ratio * 100:.0f}% | Missing Swatches: {report.missing_swatches}"
    )


@app.command("generate-belt")
def generate_belt_cmd(
    flux_job: Path = typer.Option(Path("output/refs/flux_job.json"), help="Path to flux_job.json"),
    out_dir: Path = typer.Option(Path("output/belt_run"), help="Directory to write belt_manifest.json and slides"),
    app_id: str = typer.Option(DEFAULT_MULTIREF_APP, help="/ai-image-generation app ID supporting multi-image inputs"),
    manifest_only: bool = typer.Option(False, help="Only write belt_manifest.json without invoking belt CLI"),
) -> None:
    """Run 3-input (/ai-image-generation belt CLI) generation: [Layout Ref, Palette Ref] + prompt."""
    job = FluxCarouselJob.model_validate_json(flux_job.read_text(encoding="utf-8"))
    if manifest_only:
        manifest_path = export_belt_manifest(job, out_dir=out_dir, app_id=app_id)
        typer.echo(f"Exported 3-input belt manifest ({app_id}) -> {manifest_path}")
        return

    try:
        slide_paths = run_belt_carousel(job, out_dir=out_dir, app_id=app_id)
    except BeltRunnerError as exc:
        typer.echo(f"{exc}", err=True)
        raise typer.Exit(code=1) from exc

    typer.echo(f"Generated {len(slide_paths)} slides via {app_id} -> {out_dir}")


@app.command("generate-gemini")
def generate_gemini_cmd(
    flux_job: Path = typer.Option(Path("output/flux_refs_hires/flux_job.json"), help="Path to flux_job.json"),
    out_dir: Path = typer.Option(Path("output/gemini_run"), help="Directory for 1080x1350 slides, PDF, and manifest"),
    model: str = typer.Option(DEFAULT_GEMINI_IMAGE_MODEL, help="Gemini multimodal image model ID"),
    skills_dir: Optional[Path] = typer.Option(Path(".agents/skills"), help="Workspace skills directory to load into prompts"),
    manifest_only: bool = typer.Option(False, help="Export skill-loaded gemini_manifest.json without calling API"),
) -> None:
    """Generate 1080x1350 carousel slides + PDF using Gemini multimodal 3-input image generation."""
    job = FluxCarouselJob.model_validate_json(flux_job.read_text(encoding="utf-8"))
    resolved_skills = skills_dir if (skills_dir and skills_dir.exists()) else None
    if manifest_only:
        manifest_path = export_gemini_antigravity_manifest(job, out_dir=out_dir, model=model, skills_dir=resolved_skills)
        typer.echo(f"Exported skill-loaded Gemini manifest ({model}) -> {manifest_path}")
        return

    cli_bin = shutil.which("gemini-api")
    has_antigravity = bool(
        os.environ.get("ANTIGRAVITY_LS_ADDRESS", "").strip()
        and os.environ.get("ANTIGRAVITY_CSRF_TOKEN", "").strip()
    )
    if has_antigravity:
        backend = AntigravityIdeImageBackend(
            layout_ref_path=job.layout_ref_path,
            palette_ref_path=job.palette_ref_path,
            model="pro",
        )
    elif cli_bin:
        backend = GeminiApiCliImageBackend(
            layout_ref_path=job.layout_ref_path,
            palette_ref_path=job.palette_ref_path,
            model=model,
            cli_bin=cli_bin,
        )
    else:
        backend = PlaywrightDynamicCarouselBackend(job=job)

    try:
        slide_paths, pdf_path = generate_gemini_carousel(
            job,
            out_dir=out_dir,
            backend=backend,
            model=model,
            skills_dir=resolved_skills,
        )
    except GeminiImageError as exc:
        typer.echo(f"Gemini image generation failed: {exc}", err=True)
        raise typer.Exit(code=1) from exc

    typer.echo(f"Generated {len(slide_paths)} Gemini slides + PDF -> {pdf_path}")


@app.command("antigravity-automate")
def antigravity_automate_cmd(
    flux_job: Path = typer.Option(Path("output/flux_refs_hires/flux_job.json"), help="Path to flux_job.json"),
    out_dir: Path = typer.Option(Path("output/gemini_run"), help="Directory for 3-input manifest and outputs"),
    skills_dir: Optional[Path] = typer.Option(Path(".agents/skills"), help="Workspace skills directory to load into prompts"),
    model: str = typer.Option("pro", help="Antigravity conversation model tier (flash, pro)"),
    manifest_only: bool = typer.Option(False, help="Only write gemini_manifest.json without calling ConversationService"),
) -> None:
    """Automate Antigravity 3-input carousel generation via ConversationService or `agy` CLI."""
    job = FluxCarouselJob.model_validate_json(flux_job.read_text(encoding="utf-8"))
    resolved_skills = skills_dir if (skills_dir and skills_dir.exists()) else None
    manifest_path = export_gemini_antigravity_manifest(job, out_dir=out_dir, skills_dir=resolved_skills)
    if manifest_only:
        typer.echo(f"Exported Antigravity automation manifest -> {manifest_path}")
        return

    try:
        client = AntigravityConversationClient.from_env()
        res = client.create_carousel_task(job, manifest_path=manifest_path, model=model)
        conv_id = res.get("conversation", {}).get("id", "unknown")
        typer.echo(f"Started Antigravity automation conversation {conv_id} -> {manifest_path}")
        return
    except AntigravityAutomationError as exc:
        agy_bin = detect_antigravity_cli()
        typer.echo(f"{exc} (`agy` on PATH: {agy_bin or 'not installed'}). Manifest ready at {manifest_path}.", err=True)
        raise typer.Exit(code=1) from exc


def _load_history_filters(history_path: Path) -> tuple[list[PublishRecord], set[str], set[str]]:
    history = load_publish_history(history_path)
    used_urls = {url.rstrip("/") for rec in history for url in rec.source_urls if url.strip()}
    used_topics = {rec.topic for rec in history}
    return history, used_urls, used_topics


def _load_autopost_references(
    date_ist: str,
    domain,
    layout_ref_path: Path | None,
    palette_ref_path: Path | None,
    pillar: PillarId,
    day_dir: Path,
    gemini_key: str,
    offline: bool,
    history_path: Path = Path("data/published_history.json"),
) -> ExtractedReferences:
    used_layouts, used_palettes = collect_used_pin_ids(
        history_path=history_path,
        queue_root=Path("queue"),
        exclude_date_ist=date_ist,
    )
    resolved_layout, resolved_palette, _, _ = resolve_dynamic_pinterest_refs_with_ids(
        date_ist=date_ist,
        domain=domain,
        work_dir=day_dir,
        explicit_layout=layout_ref_path,
        explicit_palette=palette_ref_path,
        offline=offline,
        used_layout_ids=used_layouts,
        used_palette_ids=used_palettes,
    )
    analyzer = (
        GeminiDesignAnalyzer(api_key=gemini_key)
        if (gemini_key and not offline)
        else OfflineDesignAnalyzer()
    )
    return run_extract_references(
        layout_pin=_pin_from_path(resolved_layout),
        palette_pin=_pin_from_path(resolved_palette),
        pillar=pillar,
        out_dir=day_dir / "refs",
        backend=analyzer,
    )


def _render_autopost_media(
    planned,
    draft: LinkedInPostDraft,
    day_dir: Path,
    brand_config_path: Path,
    layout_ref_path: Path | None,
    palette_ref_path: Path | None,
    offline: bool,
    dry_run: bool,
    history_path: Path = Path("data/published_history.json"),
    dynamic_pinterest: bool = False,
) -> LinkedInPostDraft:
    brand = (
        load_brand_config(brand_config_path)
        if brand_config_path.exists()
        else BrandConfig(
            author_name="P Venkata Sai",
            author_title="Full-Stack & AI Systems Builder",
            linkedin_handle="P Venkata Sai",
            cta_text="Save this breakdown & follow P Venkata Sai for daily architecture notes.",
        )
    )
    pinned_layout = (
        brand.pinned_layout_ref
        if (not dynamic_pinterest and brand.pinned_layout_ref and brand.pinned_layout_ref.exists())
        else None
    )
    pinned_palette = (
        brand.pinned_palette_ref
        if (not dynamic_pinterest and brand.pinned_palette_ref and brand.pinned_palette_ref.exists())
        else None
    )
    gemini_key = os.environ.get("GEMINI_API_KEY", "").strip()
    refs = _load_autopost_references(
        date_ist=planned.date_ist,
        domain=planned.domain,
        layout_ref_path=layout_ref_path or pinned_layout,
        palette_ref_path=palette_ref_path or pinned_palette,
        pillar=planned.pillar,
        day_dir=day_dir,
        gemini_key=gemini_key,
        offline=offline,
        history_path=history_path,
    )
    prompt_backend = (
        GeminiPromptEngineerBackend(
            api_key=gemini_key,
            model=os.environ.get("GEMINI_TEXT_MODEL", "gemini-4-hydrogen"),
        )
        if (gemini_key and not offline)
        else None
    )
    summary_hint = planned.trend.summary if planned.trend is not None else str((planned.curriculum_topic or {}).get("hook", ""))
    job = engineer_flux_carousel_job(
        topic=planned.topic,
        refs=refs,
        brand=brand,
        pillar=planned.pillar,
        backend=prompt_backend,
        offline=(prompt_backend is None),
        out_file=day_dir / "flux_job.json",
        tool_mentions=planned.tool_mentions,
        slot_kind=planned.slot.slot_kind,
        domain=planned.domain,
        experimental_format=planned.experimental_format,
        summary=summary_hint,
    )

    cli_bin = shutil.which("gemini-api")
    has_antigravity = bool(
        os.environ.get("ANTIGRAVITY_LS_ADDRESS", "").strip()
        and os.environ.get("ANTIGRAVITY_CSRF_TOKEN", "").strip()
    )
    if not offline and not dry_run and has_antigravity:
        image_backend = AntigravityIdeImageBackend(
            layout_ref_path=job.layout_ref_path,
            palette_ref_path=job.palette_ref_path,
            model="pro",
        )
    elif cli_bin and not offline and not dry_run:
        image_backend = GeminiApiCliImageBackend(
            layout_ref_path=job.layout_ref_path,
            palette_ref_path=job.palette_ref_path,
            model=DEFAULT_GEMINI_IMAGE_MODEL,
            cli_bin=cli_bin,
        )
    elif offline:
        image_backend = OfflineGeminiSpecimenBackend(author_name=brand.linkedin_handle)
    else:
        image_backend = PlaywrightDynamicCarouselBackend(
            job=job,
            author_name=brand.linkedin_handle,
            author_title=brand.author_title,
        )

    dynamic_slides = max(1, min(len(job.slides), DEFAULT_MAX_DAILY_IMAGES))
    is_carousel = dynamic_slides > 1
    skills_dir = Path(".agents/skills") if Path(".agents/skills").exists() else None
    slide_paths, pdf_path = generate_gemini_carousel(
        job=job,
        out_dir=day_dir / "rendered",
        backend=image_backend,
        model=DEFAULT_GEMINI_IMAGE_MODEL,
        skills_dir=skills_dir,
        max_slides=dynamic_slides,
    )
    if is_carousel:
        return draft.model_copy(update={"pdf_path": pdf_path})
    return draft.model_copy(update={"image_path": slide_paths[0]})


@app.command("scrape-trends")
def scrape_trends_cmd(
    out_file: Path = typer.Option(Path("output/trends_latest.json"), help="JSON output path for vetted trends"),
    limit: int = typer.Option(25, min=1, max=100, help="Maximum vetted trends to keep"),
    verify_links: bool = typer.Option(True, "--verify-links/--no-verify-links", help="Run live HTTP link verification"),
    offline: bool = typer.Option(False, help="Skip network scraping and emit empty vetted list"),
) -> None:
    """Scrape AI, software engineering, full-stack, and cybersecurity trends and vet through 3 gates."""
    try:
        if offline:
            vetted: list[TrendCandidate] = []
        else:
            raw = fetch_all_trends()
            vetted = vet_and_rank_trends(raw, verify_links=verify_links)[:limit]
    except TrendScrapingError as exc:
        typer.echo(f"Trend scraping failed: {exc}", err=True)
        raise typer.Exit(code=1) from exc

    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(
        json.dumps([item.model_dump(mode="json") for item in vetted], indent=2),
        encoding="utf-8",
    )
    typer.echo(f"Vetted {len(vetted)} trends -> {out_file}")


@app.command("plan-week")
def plan_week_cmd(
    start_date: Optional[str] = typer.Option(None, help="Start YYYY-MM-DD in Asia/Kolkata; defaults to today IST"),
    trends_file: Optional[Path] = typer.Option(None, help="Optional pre-scraped trends JSON file"),
    schedule: Path = typer.Option(Path("config/linkedin_schedule.yaml"), help="7-day cadence YAML"),
    curriculum: Path = typer.Option(Path("config/curriculum.yaml"), help="Evergreen curriculum topics YAML"),
    history_path: Path = typer.Option(Path("data/published_history.json"), help="Published ledger JSON to prevent repeats"),
    out_file: Path = typer.Option(Path("output/weekly_plan.json"), help="Output path for the 7-day plan JSON"),
    offline: bool = typer.Option(False, help="Skip network trend fetching when trends_file is absent"),
) -> None:
    """Build a 7-day 3-rich / 3-knowledge / 1-experimental LinkedIn editorial plan."""
    resolved_start = date.fromisoformat(start_date) if start_date else today_ist()
    _, used_urls, used_topics = _load_history_filters(history_path)

    if trends_file is not None and trends_file.exists():
        raw_items = json.loads(trends_file.read_text(encoding="utf-8"))
        trends = [TrendCandidate.model_validate(item) for item in raw_items]
    elif offline:
        trends = []
    else:
        try:
            trends = vet_and_rank_trends(fetch_all_trends(), seen_urls=used_urls, verify_links=True)
        except TrendScrapingError as exc:
            typer.echo(f"Trend scraping failed during plan-week: {exc}", err=True)
            raise typer.Exit(code=1) from exc

    plan = build_weekly_plan(
        start_date=resolved_start,
        schedule_path=schedule,
        curriculum_path=curriculum,
        trends=trends,
        used_urls=used_urls,
        used_topics=used_topics,
    )
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(
        json.dumps([slot.model_dump(mode="json") for slot in plan], indent=2),
        encoding="utf-8",
    )
    for item in plan:
        typer.echo(f"{item.date_ist} ({item.slot.day_of_week[:3].upper()}) [{item.slot.slot_kind.value}] {item.topic}")
    typer.echo(f"Saved 7-day plan -> {out_file}")


@app.command("linkedin-auth")
def linkedin_auth_cmd(
    client_id: Optional[str] = typer.Option(None, envvar="LINKEDIN_CLIENT_ID", help="LinkedIn OAuth Client ID"),
    client_secret: Optional[str] = typer.Option(None, envvar="LINKEDIN_CLIENT_SECRET", help="LinkedIn OAuth Client Secret"),
    redirect_uri: str = typer.Option("http://127.0.0.1:8765/callback", help="Registered OAuth callback URI"),
    port: int = typer.Option(8765, help="Localhost callback listener port"),
    code: Optional[str] = typer.Option(None, help="Authorization code if pasting manually"),
    listen: bool = typer.Option(True, help="Wait on local HTTP callback server for redirect"),
    token_out: Path = typer.Option(Path("linkedin.token.json"), help="Gitignored file to save OAuth token JSON"),
) -> None:
    """Authenticate a LinkedIn developer app via OAuth 2.0 + OpenID Connect."""
    if not client_id or not client_secret:
        typer.echo("Set LINKEDIN_CLIENT_ID and LINKEDIN_CLIENT_SECRET before running linkedin-auth.", err=True)
        raise typer.Exit(code=1)

    state = secrets.token_urlsafe(16)
    auth_url = build_linkedin_auth_url(client_id=client_id, redirect_uri=redirect_uri, state=state)
    typer.echo(f"Open in browser to authorize LinkedIn (openid profile w_member_social):\n{auth_url}")

    resolved_code = code
    try:
        if not resolved_code and listen:
            typer.echo(f"Listening on http://127.0.0.1:{port}/callback ...")
            resolved_code = capture_linkedin_callback(port=port, expected_state=state)
        if not resolved_code:
            resolved_code = typer.prompt("Paste LinkedIn authorization code")

        token_payload = exchange_linkedin_code(
            client_id=client_id,
            client_secret=client_secret,
            code=resolved_code.strip(),
            redirect_uri=redirect_uri,
        )
    except LinkedInOAuthError as exc:
        typer.echo(f"LinkedIn OAuth failed: {exc}", err=True)
        raise typer.Exit(code=1) from exc

    token_out.parent.mkdir(parents=True, exist_ok=True)
    token_out.write_text(json.dumps(token_payload, indent=2), encoding="utf-8")
    try:
        os.chmod(token_out, 0o600)
    except OSError:
        pass
    typer.echo(
        f"Saved OAuth token payload -> {token_out} (expires_in={token_payload.get('expires_in', 'unknown')}s). "
        "Copy `access_token` into GitHub Secrets as LINKEDIN_ACCESS_TOKEN."
    )


@app.command("linkedin-autopost")
def linkedin_autopost_cmd(
    date_str: Optional[str] = typer.Option(None, "--date", help="Target date YYYY-MM-DD in Asia/Kolkata; defaults to today IST"),
    dry_run: bool = typer.Option(False, help="Run scrape, copy, render, and FACTS/Visual QA without calling LinkedIn publish endpoints"),
    offline: bool = typer.Option(False, help="Use offline copy/deck synthesis and skip network calls"),
    force: bool = typer.Option(False, help="Allow overriding same-day Asia/Kolkata duplicate protection"),
    skip_if_published: bool = typer.Option(
        False,
        help="Exit 0 cleanly when target IST date is already recorded in history (used by fallback Cloud cron)",
    ),
    skip_render: bool = typer.Option(False, help="Skip Playwright PDF/PNG slide rendering (text-only mode)"),
    trends_file: Optional[Path] = typer.Option(None, help="Optional pre-scraped vetted trends JSON"),
    schedule: Path = typer.Option(Path("config/linkedin_schedule.yaml"), help="7-day cadence config"),
    curriculum: Path = typer.Option(Path("config/curriculum.yaml"), help="Evergreen curriculum YAML"),
    brand_profile: Path = typer.Option(Path("config/brand_profile.md"), help="Brand profile markdown"),
    voice_guide: Path = typer.Option(Path("config/voice.md"), help="Brand voice guide markdown"),
    brand_config: Path = typer.Option(Path("config/brand.yaml"), help="Visual footer brand config YAML"),
    layout_ref: Optional[Path] = typer.Option(None, help="Optional explicit 4:5 Layout Reference image (scrapes live Pinterest if omitted)"),
    palette_ref: Optional[Path] = typer.Option(None, help="Optional explicit Color Palette Reference image (scrapes live Pinterest if omitted)"),
    history_path: Path = typer.Option(Path("data/published_history.json"), help="IST idempotency ledger JSON"),
    out_dir: Path = typer.Option(Path("output/autopost"), help="Output directory for draft and rendered assets"),
) -> None:
    """Execute daily fail-safe LinkedIn auto-post pipeline (Scrape -> Plan -> Gemini 3-Input Visual -> QA -> Publish)."""
    target_date = date.fromisoformat(date_str) if date_str else today_ist()
    date_ist = target_date.isoformat()

    history, used_urls, used_topics = _load_history_filters(history_path)
    if not force and any(rec.date_ist == date_ist for rec in history):
        if skip_if_published:
            typer.echo(f"Skipped cleanly: IST date {date_ist} is already published in {history_path}.")
            return
        typer.echo(
            f"Aborted: IST date {date_ist} already recorded in {history_path}. Pass --force to override.",
            err=True,
        )
        raise typer.Exit(code=1)

    token = os.environ.get("LINKEDIN_ACCESS_TOKEN", "").strip()
    gemini_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not dry_run and not token:
        typer.echo("LINKEDIN_ACCESS_TOKEN is required for live publishing (or pass --dry-run).", err=True)
        raise typer.Exit(code=1)
    if not dry_run and not offline and not gemini_key:
        typer.echo(
            "GEMINI_API_KEY is required for live LinkedIn copy/carousel generation "
            "(pass --dry-run or --offline for deterministic preview).",
            err=True,
        )
        raise typer.Exit(code=1)

    day_dir = out_dir / date_ist
    day_dir.mkdir(parents=True, exist_ok=True)

    schedule_slots = load_schedule(schedule)
    today_slot = schedule_slots[_WEEKDAY_NAMES[target_date.weekday()]]

    if trends_file is not None and trends_file.exists():
        raw_items = json.loads(trends_file.read_text(encoding="utf-8"))
        trends = [TrendCandidate.model_validate(item) for item in raw_items]
    elif offline or today_slot.slot_kind == DaySlotKind.KNOWLEDGE_CAROUSEL:
        trends = []
    else:
        try:
            trends = vet_and_rank_trends(fetch_all_trends(), seen_urls=used_urls, verify_links=True)
        except TrendScrapingError as exc:
            typer.echo(f"Trend scraping failed for {date_ist}: {exc}", err=True)
            raise typer.Exit(code=1) from exc

    planned = resolve_day_slot(
        target_date=target_date,
        schedule_path=schedule,
        curriculum_path=curriculum,
        trends=trends,
        used_urls=used_urls,
        used_topics=used_topics,
    )

    use_offline_copy = offline or not gemini_key
    copy_backend = (
        GeminiLinkedInCopyBackend(
            api_key=gemini_key,
            model=os.environ.get("GEMINI_TEXT_MODEL", "gemini-4-hydrogen"),
        )
        if not use_offline_copy
        else None
    )

    try:
        skills_dir = Path(".agents/skills") if Path(".agents/skills").exists() else None
        draft = generate_linkedin_post(
            planned=planned,
            brand_profile_path=brand_profile,
            voice_path=voice_guide,
            backend=copy_backend,
            offline=use_offline_copy,
            skills_dir=skills_dir,
        )
        if not skip_render:
            draft = _render_autopost_media(
                planned=planned,
                draft=draft,
                day_dir=day_dir,
                brand_config_path=brand_config,
                layout_ref_path=layout_ref,
                palette_ref_path=palette_ref,
                offline=offline,
                dry_run=dry_run,
            )

        draft_path = day_dir / "draft.json"
        draft_path.write_text(draft.model_dump_json(indent=2), encoding="utf-8")

        verify_publish_readiness(
            draft=draft,
            history_path=history_path,
            verify_links=not offline,
            force=force,
        )
        if not skip_render and (day_dir / "flux_job.json").exists():
            job_obj = FluxCarouselJob.model_validate_json((day_dir / "flux_job.json").read_text(encoding="utf-8"))
            use_offline_review = offline or (dry_run and not resolve_review_api_key())
            report = review_before_publish(
                draft=draft,
                job=job_obj,
                slides_dir=day_dir / "rendered",
                out_dir=day_dir,
                expected_slides=len(job_obj.slides),
                brand_profile_path=brand_profile,
                voice_path=voice_guide,
                offline=use_offline_review,
                strict=True,
            )
            typer.echo(
                f"Reviewer Agent ({report.reviewer_engine}): approved={report.approved} "
                f"(layout={report.layout_score:.2f}, palette={report.palette_score:.2f}, typography={report.typography_score:.2f})"
            )
    except (
        LinkedInCopyError,
        DeckGenerationError,
        PromptEngineeringError,
        GeminiImageError,
        DuplicateDayPublishError,
        PrePublishReviewError,
        PublishGateError,
    ) as exc:
        typer.echo(f"Pre-publish gate aborted for {date_ist}: {exc}", err=True)
        raise typer.Exit(code=1) from exc

    if dry_run:
        typer.echo(
            f"[DRY RUN] Passed QA for {date_ist} ({draft.slot_kind.value}): {draft.topic} -> {day_dir / 'draft.json'}"
        )
        return

    try:
        with LinkedInClient(access_token=token, poll_media_status=True) as client:
            result = client.publish_bundle(draft, dry_run=False)
    except LinkedInPartialPublishError as exc:
        # Main post is LIVE on LinkedIn; lock the date immediately so retries never double-post.
        record_published_post(
            history_path,
            PublishRecord(
                date_ist=date_ist,
                slot_kind=draft.slot_kind,
                topic=draft.topic,
                post_urn=exc.post_urn,
                comment_urn=None,
                source_urls=draft.source_urls,
                published_at_utc=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            ),
        )
        typer.echo(f"WARNING: {exc} (ledger recorded to prevent duplicate posts)", err=True)
        return
    except (LinkedInAuthError, LinkedInAPIError) as exc:
        typer.echo(f"LinkedIn publish failed for {date_ist}: {exc}", err=True)
        raise typer.Exit(code=1) from exc

    record_published_post(
        history_path,
        PublishRecord(
            date_ist=date_ist,
            slot_kind=draft.slot_kind,
            topic=draft.topic,
            post_urn=result.post_urn or "",
            comment_urn=result.comment_urn,
            source_urls=draft.source_urls,
            published_at_utc=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        ),
    )
    typer.echo(
        f"Published {date_ist} ({draft.slot_kind.value}): post={result.post_urn} comment={result.comment_urn or 'none'}"
    )


@app.command("prepare-bundle")
def prepare_bundle_cmd(
    date_str: Optional[str] = typer.Option(None, "--date", help="Target date YYYY-MM-DD in Asia/Kolkata; defaults to today IST"),
    trends_file: Optional[Path] = typer.Option(None, help="Optional pre-scraped vetted trends JSON"),
    queue_root: Path = typer.Option(DEFAULT_QUEUE_ROOT, help="Directory to store portable cloud-prepped queue bundles"),
    schedule: Path = typer.Option(Path("config/linkedin_schedule.yaml"), help="7-day cadence YAML"),
    curriculum: Path = typer.Option(Path("config/curriculum.yaml"), help="Curriculum YAML"),
    brand_profile: Path = typer.Option(Path("config/brand_profile.md"), help="Brand profile markdown"),
    voice_guide: Path = typer.Option(Path("config/voice.md"), help="Brand voice guide markdown"),
    brand_config: Path = typer.Option(Path("config/brand.yaml"), help="Visual footer brand config YAML"),
    history_path: Path = typer.Option(Path("data/published_history.json"), help="IST idempotency ledger JSON"),
    layout_ref: Optional[Path] = typer.Option(None, help="Optional explicit 4:5 layout reference image"),
    palette_ref: Optional[Path] = typer.Option(None, help="Optional explicit color palette reference image"),
    dynamic_pinterest: bool = typer.Option(False, help="Force cross-day Pinterest scraping instead of brand pinned signature layout"),
    offline: bool = typer.Option(False, help="Skip network scraping and external LLM calls"),
) -> None:
    """Cloud/Prep step: scrape trends + Pinterest specs + build humanized copy & 3-input prompts into `queue/YYYY-MM-DD/`."""
    target_date = date.fromisoformat(date_str) if date_str else today_ist()
    _, used_urls, _ = _load_history_filters(history_path)
    schedule_slots = load_schedule(schedule)
    today_slot = schedule_slots[_WEEKDAY_NAMES[target_date.weekday()]]

    if trends_file is not None and trends_file.exists():
        raw_items = json.loads(trends_file.read_text(encoding="utf-8"))
        trends = [TrendCandidate.model_validate(item) for item in raw_items]
    elif offline or today_slot.slot_kind == DaySlotKind.KNOWLEDGE_CAROUSEL:
        trends = []
    else:
        try:
            trends = vet_and_rank_trends(fetch_all_trends(), seen_urls=used_urls, verify_links=True)
        except TrendScrapingError as exc:
            typer.echo(f"Trend scraping failed during prepare-bundle: {exc}", err=True)
            raise typer.Exit(code=1) from exc

    bundle = prepare_daily_bundle(
        target_date_str=target_date.isoformat(),
        queue_root=queue_root,
        schedule_path=schedule,
        curriculum_path=curriculum,
        brand_profile_path=brand_profile,
        voice_path=voice_guide,
        brand_config_path=brand_config,
        history_path=history_path,
        trends=trends,
        layout_ref_path=layout_ref,
        palette_ref_path=palette_ref,
        offline=offline,
        dynamic_pinterest=dynamic_pinterest,
    )
    typer.echo(
        f"Prepared 3-input bundle for {bundle.date_ist} ({bundle.slot_kind.value}, {bundle.expected_slides} slide(s)) -> {queue_root / bundle.date_ist}"
    )


@app.command("watchtower-run")
def watchtower_run_cmd(
    date_str: Optional[str] = typer.Option(None, "--date", help="Target date YYYY-MM-DD in Asia/Kolkata; defaults to today IST"),
    once: bool = typer.Option(True, "--once/--loop", help="Run a bounded wake window (Task Scheduler mode) or continuous loop"),
    watch_window_minutes: int = typer.Option(
        0,
        min=0,
        max=60,
        help="Active GitHub queue watch window in minutes before auto power-off (0 = single immediate pass)",
    ),
    poll_interval: int = typer.Option(60, min=10, help="Seconds between GitHub `git pull` checks inside watch window"),
    interval: int = typer.Option(900, min=60, help="Sleep interval seconds when running in --loop mode"),
    git_pull: bool = typer.Option(True, "--git-pull/--no-git-pull", help="Pull latest queue/ from origin before checking"),
    git_push: bool = typer.Option(True, "--git-push/--no-git-push", help="Push updated ledger/bundle state back to origin after publishing"),
    wifi_wait: bool = typer.Option(True, "--wifi-wait/--no-wifi-wait", help="Connect/wait for saved Windows Wi-Fi before polling GitHub"),
    wifi_profile: Optional[str] = typer.Option(None, help="Optional saved Wi-Fi SSID profile name to prefer"),
    power_after: str = typer.Option(
        "none",
        help="Auto power action after watch window finishes: none | hibernate | sleep | shutdown",
    ),
    allow_on_battery: bool = typer.Option(False, help="Allow image generation when unplugged (still guards <15% critical battery)"),
    max_daily_images: int = typer.Option(DEFAULT_MAX_DAILY_IMAGES, min=1, max=50, help="Maximum local Antigravity/Gemini images per IST day"),
    dry_run: bool = typer.Option(False, help="Render & run QA without publishing to LinkedIn or shutting down"),
    offline: bool = typer.Option(False, help="Use offline specimen backend without external APIs"),
    force: bool = typer.Option(False, help="Override existing published ledger entry"),
    queue_root: Path = typer.Option(DEFAULT_QUEUE_ROOT, help="Queued bundles root"),
    history_path: Path = typer.Option(Path("data/published_history.json"), help="IST idempotency ledger JSON"),
    state_path: Path = typer.Option(DEFAULT_WATCHTOWER_STATE, help="Daily quota ledger JSON"),
) -> None:
    """Wake-ready local Watchtower: connects saved Wi-Fi -> watches GitHub queue up to 15m -> generates visuals -> publishes -> sleeps/hibernates."""
    if power_after not in {"none", "hibernate", "sleep", "shutdown"}:
        typer.echo("Invalid --power-after; choose none, hibernate, sleep, or shutdown.", err=True)
        raise typer.Exit(code=2)

    if not once:
        typer.echo(f"Starting low-power Watchtower loop (interval={interval}s, ac_only={not allow_on_battery})...")
        run_watchtower_loop(
            interval_seconds=interval,
            do_git_pull=git_pull,
            queue_root=queue_root,
            history_path=history_path,
            state_path=state_path,
            target_date_str=date_str,
            max_daily_images=max_daily_images,
            verify_links=not offline,
            dry_run=dry_run,
            offline=offline,
            force=force,
            ac_only=not allow_on_battery,
        )
        return

    try:
        outcome = run_watchtower_bounded_window(
            watch_window_minutes=watch_window_minutes,
            poll_interval_seconds=poll_interval,
            do_git_pull=git_pull,
            do_git_push=git_push,
            wait_for_wifi=wifi_wait,
            wifi_profile=wifi_profile,
            power_after=power_after,  # type: ignore[arg-type]
            queue_root=queue_root,
            history_path=history_path,
            state_path=state_path,
            target_date_str=date_str,
            max_daily_images=max_daily_images,
            verify_links=not offline,
            dry_run=dry_run,
            offline=offline,
            force=force,
            ac_only=not allow_on_battery,
        )
    except (
        WatchtowerQuotaError,
        PrePublishReviewError,
        PublishGateError,
        LinkedInAuthError,
        LinkedInAPIError,
        RuntimeError,
    ) as exc:
        typer.echo(f"Watchtower aborted: {exc}", err=True)
        raise typer.Exit(code=1) from exc

    typer.echo(f"[{outcome.action.upper()}] {outcome.message}")


@app.command("review-bundle")
def review_bundle_cmd(
    date_str: Optional[str] = typer.Option(None, "--date", help="Target date YYYY-MM-DD in Asia/Kolkata; defaults to today IST"),
    queue_root: Path = typer.Option(DEFAULT_QUEUE_ROOT, help="Queued bundles root"),
    brand_profile: Path = typer.Option(Path("config/brand_profile.md"), help="Brand profile markdown"),
    voice_guide: Path = typer.Option(Path("config/voice.md"), help="Brand voice guide markdown"),
    offline: bool = typer.Option(False, help="Use offline heuristic reviewer instead of Gemini Multimodal API"),
) -> None:
    """Run Pre-Publish Reviewer Agent over rendered slides + Pinterest references + post copy."""
    date_ist = date_str or today_ist().isoformat()
    day_q = queue_root / date_ist
    if not (day_q / "draft.json").exists() or not (day_q / "flux_job.json").exists():
        typer.echo(f"Missing draft.json or flux_job.json in {day_q}", err=True)
        raise typer.Exit(code=1)
    draft = LinkedInPostDraft.model_validate_json((day_q / "draft.json").read_text(encoding="utf-8"))
    job = FluxCarouselJob.model_validate_json((day_q / "flux_job.json").read_text(encoding="utf-8"))
    try:
        report = review_before_publish(
            draft=draft,
            job=job,
            slides_dir=day_q / "rendered",
            out_dir=day_q,
            brand_profile_path=brand_profile,
            voice_path=voice_guide,
            offline=offline,
            strict=False,
        )
    except PrePublishReviewError as exc:
        typer.echo(f"Review aborted: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    typer.echo(
        f"Review ({report.reviewer_engine}): approved={report.approved} | "
        f"layout={report.layout_score:.2f} | palette={report.palette_score:.2f} | "
        f"typography={report.typography_score:.2f} | copy_ok={report.post_copy_approved}\n"
        f"Summary: {report.summary}\n"
        f"Report: {day_q / 'review_report.json'}"
    )
    if not report.approved:
        typer.echo(f"Blocking issues: {report.blocking_issues}", err=True)
        raise typer.Exit(code=1)


@app.command("watchtower-install")
def watchtower_install_cmd(
    repo_dir: Path = typer.Option(Path("."), help="Local git repository directory"),
    uv_bin: Optional[str] = typer.Option(None, help="Path or binary name for uv (auto-detected if omitted)"),
    times: str = typer.Option("08:45", help="Comma-separated HH:MM local Windows schedule times"),
    watch_window_minutes: int = typer.Option(15, min=1, max=60, help="Active GitHub queue watch window (minutes) before auto power-off"),
    poll_interval: int = typer.Option(60, min=10, help="Seconds between GitHub checks inside active window"),
    power_after: str = typer.Option("hibernate", help="Auto power action after 15m window: hibernate | sleep | shutdown | none"),
    allow_on_battery: bool = typer.Option(True, "--allow-on-battery/--ac-only", help="Allow scheduled 15m wake window on battery"),
    use_powershell: bool = typer.Option(True, "--powershell/--schtasks", help="Use Register-ScheduledTask (enables WakeToRun + PT16M ceiling)"),
    apply: bool = typer.Option(False, help="Register daily Windows Task Scheduler jobs & wake timers now; otherwise preview commands"),
) -> None:
    """Configure wake-from-hibernate Windows Task Scheduler triggers (15m max active window -> auto-hibernate) for Watchtower."""
    if power_after not in {"none", "hibernate", "sleep", "shutdown"}:
        typer.echo("Invalid --power-after; choose none, hibernate, sleep, or shutdown.", err=True)
        raise typer.Exit(code=2)

    resolved_uv = uv_bin or shutil.which("uv") or "uv"
    slot_times = tuple(t.strip() for t in times.split(",") if t.strip())
    if use_powershell:
        cmds = build_windows_powershell_task_commands(
            repo_dir=repo_dir,
            uv_bin=resolved_uv,
            times=slot_times,
            watch_window_minutes=watch_window_minutes,
            poll_interval_seconds=poll_interval,
            power_after=power_after,  # type: ignore[arg-type]
            allow_on_battery=allow_on_battery,
        )
    else:
        cmds = build_windows_schtasks_commands(
            repo_dir=repo_dir,
            uv_bin=resolved_uv,
            times=slot_times,
            watch_window_minutes=watch_window_minutes,
            poll_interval_seconds=poll_interval,
            power_after=power_after,  # type: ignore[arg-type]
            allow_on_battery=allow_on_battery,
        )

    wake_cmds = enable_windows_wake_timers_commands()
    if apply:
        # Remove stale secondary task if user consolidated to single bounded 15m window.
        if len(slot_times) == 1:
            subprocess.run(
                ["schtasks", "/Delete", "/TN", "LinkedInAutopostWatchtower_2", "/F"],
                capture_output=True,
                text=True,
                check=False,
            )
        for pcmd in wake_cmds:
            subprocess.run(pcmd, capture_output=True, text=True, check=False)

    for cmd in cmds:
        typer.echo(subprocess.list2cmdline(cmd))
        if apply:
            proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
            if proc.returncode != 0:
                typer.echo(f"Scheduler registration failed: {proc.stderr or proc.stdout}", err=True)
                raise typer.Exit(code=1)
    if not apply:
        typer.echo("Preview only. Pass `--apply` to register WakeToRun Windows Scheduled Tasks.")
        return

    from carousel_engine.linkedin.watchtower import diagnose_windows_wake_readiness

    diag = diagnose_windows_wake_readiness()
    for note in diag.get("notes", []):
        typer.echo(f"NOTE: {note}")


@app.command("watchtower-doctor")
def watchtower_doctor_cmd(
    task_name: str = typer.Option("LinkedInAutopostWatchtower_1", help="Scheduled task name to inspect"),
) -> None:
    """Inspect Windows Hibernate, WakeToRun, RTCWAKE, and Modern Standby AC/battery readiness."""
    from carousel_engine.linkedin.watchtower import diagnose_windows_wake_readiness

    diag = diagnose_windows_wake_readiness(task_name=task_name)
    typer.echo(json.dumps(diag, indent=2))


if __name__ == "__main__":
    app()
