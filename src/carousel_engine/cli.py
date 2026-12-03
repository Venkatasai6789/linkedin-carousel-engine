"""Typer CLI for Pinterest-driven carousel extraction, palette grounding, and rendering."""

from datetime import datetime, timezone
import hashlib
import os
from pathlib import Path
import shutil
from typing import Optional

import typer

from carousel_engine.config import load_brand_config, load_palettes, save_palettes, validate_palette_accessibility
from carousel_engine.content.writer import GeminiTextBackend, classify_topic_pillar, generate_carousel_deck
from carousel_engine.extraction.layout_extractor import (
    GeminiDesignAnalyzer,
    OfflineDesignAnalyzer,
    extract_references as run_extract_references,
)
from carousel_engine.generators.gemini_antigravity import (
    AntigravityAutomationError,
    AntigravityConversationClient,
    DEFAULT_GEMINI_IMAGE_MODEL,
    GeminiApiCliImageBackend,
    GeminiImageError,
    GoogleGenAIImageBackend,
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
    ExtractedReferences,
    FluxCarouselJob,
    LayoutBlueprint,
    PaletteSpec,
    PillarId,
    PinAsset,
    Polarity,
    SlideContent,
    SlideKind,
    TemplateEntry,
)
from carousel_engine.pinterest.client import PinterestClient, sync_local_inspirations
from carousel_engine.pinterest.downloader import (
    PinDownloadError,
    download_pin_from_url,
    download_pins_with_playwright,
    scrape_pinterest_search_pins,
)
from carousel_engine.pinterest.oauth import run_local_oauth_flow
from carousel_engine.prompt_engineer.engine import GeminiPromptEngineerBackend, engineer_flux_carousel_job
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

    api_key = os.environ.get("GEMINI_API_KEY")
    cli_bin = shutil.which("gemini-api")
    if cli_bin and not api_key:
        backend = GeminiApiCliImageBackend(
            layout_ref_path=job.layout_ref_path,
            palette_ref_path=job.palette_ref_path,
            model=model,
            cli_bin=cli_bin,
        )
    elif api_key:
        backend = GoogleGenAIImageBackend(api_key=api_key, model=model)
    else:
        manifest_path = export_gemini_antigravity_manifest(job, out_dir=out_dir, model=model, skills_dir=resolved_skills)
        typer.echo(
            f"Neither `gemini-api` CLI nor GEMINI_API_KEY is configured. Exported manifest -> {manifest_path}. "
            "Configure the Gemini API CLI (`gemini-api configure --api-key ...`), set GEMINI_API_KEY, or run inside Antigravity.",
            err=True,
        )
        raise typer.Exit(code=1)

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


if __name__ == "__main__":
    app()
