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
    classify_topic_pillar,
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
    PillowDynamicCarouselBackend,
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
    DaySlotKind,
    ExtractedReferences,
    FluxCarouselJob,
    LinkedInPostDraft,
    PaletteSpec,
    PillarId,
    PinAsset,
    PublishRecord,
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
    is_bundle_rendered_complete,
    load_publish_history,
    prepare_ahead_queue,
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
    write_queue_index,
)
from carousel_engine.linkedin.watchtower import DailyPrepBundle, _resolve_local_image_backend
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
from carousel_engine.pinterest.harvester import harvest_linkedin_carousels
from carousel_engine.pinterest.splitter import organize_carousel_library
from carousel_engine.pinterest.oauth import run_local_oauth_flow
from carousel_engine.prompt_engineer.engine import (
    GeminiPromptEngineerBackend,
    PromptEngineeringError,
    engineer_flux_carousel_job,
)
from carousel_engine.renderer.comparison import compare_flux_outputs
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


@app.command("harvest-carousels")
def harvest_carousels_cmd(
    out_dir: Path = typer.Option(Path("assets/carousel_library"), help="Output directory for curated carousel library"),
    target_count: int = typer.Option(210, min=10, max=500, help="Target number of unique high-res carousel images"),
    min_width: int = typer.Option(700, min=300, help="Minimum image width in pixels"),
    min_height: int = typer.Option(850, min=400, help="Minimum image height in pixels"),
    headed: bool = typer.Option(False, help="Run Chromium visibly while harvesting"),
) -> None:
    """Harvest 200+ high-res LinkedIn carousel slides across Pinterest and other platforms (excluding webdesigns)."""
    summary = harvest_linkedin_carousels(
        out_dir=out_dir,
        target_count=target_count,
        min_width=min_width,
        min_height=min_height,
        headed=headed,
    )
    typer.echo(
        f"Harvested {summary.total_saved}/{summary.target_count} high-res carousel images -> {summary.out_dir}\n"
        f"Platforms: {summary.platforms}\n"
        f"Index: {summary.index_path}"
    )


@app.command("organize-carousels")
def organize_carousels_cmd(
    images_dir: Path = typer.Option(Path("assets/carousel_library/images"), help="Source images directory"),
    organized_root: Path = typer.Option(Path("assets/carousel_library/organized"), help="Organized output root"),
    library_index: Path = typer.Option(Path("assets/carousel_library/library_index.json"), help="Library index JSON to reconcile"),
    pace_seconds: float = typer.Option(1.0, min=0.0, help="Delay between Gemini Vision calls"),
    force: bool = typer.Option(False, help="Re-analyze cached images from scratch"),
) -> None:
    """Analyze each carousel image pixel-by-pixel + Vision, split multi-slide sheets, and organize into named folders."""
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        typer.echo("Set GEMINI_API_KEY first for Vision grid classification.", err=True)
        raise typer.Exit(code=1)
    summary = organize_carousel_library(
        images_dir=images_dir,
        organized_root=organized_root,
        library_index_path=library_index,
        api_key=api_key,
        pace_seconds=pace_seconds,
        force=force,
    )
    typer.echo(
        f"Organized {summary.total_source_images} source images (pruned {summary.reconciled_deleted} deleted):\n"
        f"  Multi-slide decks: {summary.multi_slide_decks} -> {summary.cropped_sub_slides} cropped slides\n"
        f"  Single slides: {summary.single_slides}\n"
        f"  Index: {summary.index_path}"
    )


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
        backend = PillowDynamicCarouselBackend(job=job)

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
        image_backend = PillowDynamicCarouselBackend(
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
    queue_root: Path = typer.Option(DEFAULT_QUEUE_ROOT, help="Pre-rendered queue root checked before fresh synthesis"),
    out_dir: Path = typer.Option(Path("output/autopost"), help="Output directory for draft and rendered assets"),
) -> None:
    """Execute daily fail-safe LinkedIn auto-post pipeline (Queued Bundle or Scrape -> Plan -> Visual -> QA -> Publish)."""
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

    queued_dir = queue_root / date_ist
    queued_bundle_file = queued_dir / "bundle.json"
    queued_draft_file = queued_dir / "draft.json"
    queued_job_file = queued_dir / "flux_job.json"
    active_bundle: DailyPrepBundle | None = None

    if queued_bundle_file.exists() and queued_draft_file.exists() and queued_job_file.exists():
        active_bundle = DailyPrepBundle.model_validate_json(queued_bundle_file.read_text(encoding="utf-8"))
        if active_bundle.status == "published" and not force:
            if skip_if_published:
                typer.echo(f"Skipped cleanly: queued bundle {queued_bundle_file} is already published.")
                return
            typer.echo(
                f"Aborted: queued bundle {queued_bundle_file} is already published. Pass --force to override.",
                err=True,
            )
            raise typer.Exit(code=1)

    if active_bundle is None and not dry_run and not offline and not gemini_key:
        typer.echo(
            "GEMINI_API_KEY is required for live LinkedIn copy/carousel generation "
            "(pass --dry-run or --offline for deterministic preview).",
            err=True,
        )
        raise typer.Exit(code=1)

    day_dir = queued_dir if active_bundle is not None else (out_dir / date_ist)
    day_dir.mkdir(parents=True, exist_ok=True)
    skills_dir = Path(".agents/skills") if Path(".agents/skills").exists() else None

    try:
        if active_bundle is not None:
            draft = LinkedInPostDraft.model_validate_json(queued_draft_file.read_text(encoding="utf-8"))
            raw_job = FluxCarouselJob.model_validate_json(queued_job_file.read_text(encoding="utf-8"))
            local_layout = queued_dir / "layout_ref.png"
            local_palette = queued_dir / "palette_ref.jpg"
            job_obj = raw_job.model_copy(
                update={
                    "layout_ref_path": local_layout if local_layout.exists() else raw_job.layout_ref_path,
                    "palette_ref_path": local_palette if local_palette.exists() else raw_job.palette_ref_path,
                }
            )
            if not skip_render:
                expected = max(1, min(active_bundle.expected_slides, DEFAULT_MAX_DAILY_IMAGES))
                is_carousel = expected > 1
                rendered_dir = day_dir / "rendered"
                if is_bundle_rendered_complete(day_dir, active_bundle):
                    slide_paths = [rendered_dir / f"slide_{i:02d}.png" for i in range(1, expected + 1)]
                    pdf_path = rendered_dir / "carousel.pdf"
                    typer.echo(f"Using pre-rendered queue bundle ({len(slide_paths)} slide(s)) from {rendered_dir}")
                else:
                    image_backend = _resolve_local_image_backend(job_obj, offline=offline, dry_run=dry_run)
                    slide_paths, pdf_path = generate_gemini_carousel(
                        job=job_obj,
                        out_dir=rendered_dir,
                        backend=image_backend,
                        model=DEFAULT_GEMINI_IMAGE_MODEL,
                        skills_dir=skills_dir,
                        max_slides=expected,
                    )
                draft = draft.model_copy(
                    update={
                        "pdf_path": pdf_path if is_carousel else None,
                        "image_path": slide_paths[0] if not is_carousel else None,
                    }
                )
        else:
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
            local_layout = day_dir / "layout_ref.png"
            local_palette = day_dir / "palette_ref.jpg"
            job_obj = job_obj.model_copy(
                update={
                    "layout_ref_path": local_layout
                    if local_layout.exists()
                    else Path(str(job_obj.layout_ref_path).replace("\\", "/")),
                    "palette_ref_path": local_palette
                    if local_palette.exists()
                    else Path(str(job_obj.palette_ref_path).replace("\\", "/")),
                }
            )
            use_offline_review = offline or (dry_run and not resolve_review_api_key())
            expected_count = (
                max(1, min(active_bundle.expected_slides, DEFAULT_MAX_DAILY_IMAGES))
                if active_bundle is not None
                else max(1, min(len(job_obj.slides), DEFAULT_MAX_DAILY_IMAGES))
            )
            report = review_before_publish(
                draft=draft,
                job=job_obj,
                slides_dir=day_dir / "rendered",
                out_dir=day_dir,
                expected_slides=expected_count,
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
                layout_ref_id=active_bundle.layout_ref_id if active_bundle else "",
                palette_ref_id=active_bundle.palette_ref_id if active_bundle else "",
                published_at_utc=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            ),
        )
        if active_bundle is not None:
            queued_bundle_file.write_text(
                active_bundle.model_copy(update={"status": "published", "post_urn": exc.post_urn}).model_dump_json(indent=2),
                encoding="utf-8",
            )
            write_queue_index(queue_root=queue_root, history_path=history_path)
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
            layout_ref_id=active_bundle.layout_ref_id if active_bundle else "",
            palette_ref_id=active_bundle.palette_ref_id if active_bundle else "",
            published_at_utc=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        ),
    )
    if active_bundle is not None:
        queued_bundle_file.write_text(
            active_bundle.model_copy(
                update={
                    "status": "published",
                    "post_urn": result.post_urn or "",
                    "comment_urn": result.comment_urn,
                }
            ).model_dump_json(indent=2),
            encoding="utf-8",
        )
        write_queue_index(queue_root=queue_root, history_path=history_path)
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
    dynamic_pinterest: bool = typer.Option(False, help="Legacy override: scrape Pinterest instead of curated Skill Design System"),
    send_telegram: bool = typer.Option(False, "--send-telegram/--no-telegram", help="Send Co-Pilot interactive digest to Telegram"),
    offline: bool = typer.Option(False, help="Skip network scraping and external LLM calls"),
) -> None:
    """Cloud/Prep step: scrape trends + select curated layout/palette + build copy & 3-input prompts into `queue/YYYY-MM-DD/`."""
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

    if not offline and not dynamic_pinterest and layout_ref is None and palette_ref is None:
        from carousel_engine.design_system.gdrive_assets import (
            download_gdrive_design_pack,
            has_local_organized_assets,
            prompt_source_choice,
        )

        if not has_local_organized_assets() and sys.stdin.isatty():
            chosen = prompt_source_choice()
            if chosen == "gdrive":
                count, _ = download_gdrive_design_pack()
                typer.echo(f"Downloaded and extracted {count} curated design-system files from Google Drive.")
            elif chosen == "pinterest":
                dynamic_pinterest = True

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
        use_curated_design_system=not dynamic_pinterest,
        send_telegram_digest=send_telegram,
    )
    typer.echo(
        f"Prepared 3-input bundle for {bundle.date_ist} ({bundle.slot_kind.value}, {bundle.expected_slides} slide(s)) -> {queue_root / bundle.date_ist}"
    )


@app.command("batch-prepare")
def batch_prepare_cmd(
    days: int = typer.Option(2, min=1, max=7, help="Number of upcoming IST days to pre-generate and organize"),
    start_date: Optional[str] = typer.Option(None, help="Optional start YYYY-MM-DD in Asia/Kolkata (defaults to tomorrow IST)"),
    include_today: bool = typer.Option(False, help="Start from today IST (if unpublished) instead of tomorrow"),
    trends_file: Optional[Path] = typer.Option(None, help="Optional pre-scraped trends JSON"),
    queue_root: Path = typer.Option(DEFAULT_QUEUE_ROOT, help="Organized queue output root"),
    schedule: Path = typer.Option(Path("config/linkedin_schedule.yaml"), help="7-day cadence YAML"),
    curriculum: Path = typer.Option(Path("config/curriculum.yaml"), help="Curriculum YAML"),
    brand_profile: Path = typer.Option(Path("config/brand_profile.md"), help="Brand profile markdown"),
    voice_guide: Path = typer.Option(Path("config/voice.md"), help="Brand voice guide markdown"),
    brand_config: Path = typer.Option(Path("config/brand.yaml"), help="Visual footer brand config YAML"),
    history_path: Path = typer.Option(Path("data/published_history.json"), help="IST idempotency ledger JSON"),
    dynamic_pinterest: bool = typer.Option(False, "--dynamic-pinterest/--curated", help="Legacy override: scrape Pinterest instead of curated Design System"),
    require_antigravity: bool = typer.Option(True, "--require-antigravity/--allow-fallback", help="Require active Antigravity Pro session to render slides"),
    push: bool = typer.Option(False, "--push/--no-push", help="Automatically commit & push organized queue/ to GitHub"),
    offline: bool = typer.Option(False, help="Skip network APIs and use offline specimen backend"),
    force: bool = typer.Option(False, help="Re-generate already prepared/rendered future dates"),
) -> None:
    """Pre-generate upcoming carousels (Pinterest refs + content + images + QA) into organized `queue/` and optionally push to GitHub."""
    loaded_trends: list[TrendCandidate] | None = None
    if trends_file is not None and trends_file.exists():
        raw_items = json.loads(trends_file.read_text(encoding="utf-8"))
        loaded_trends = [TrendCandidate.model_validate(item) for item in raw_items]

    outcome = prepare_ahead_queue(
        days=days,
        start_date_str=start_date,
        include_today=include_today,
        queue_root=queue_root,
        schedule_path=schedule,
        curriculum_path=curriculum,
        brand_profile_path=brand_profile,
        voice_path=voice_guide,
        brand_config_path=brand_config,
        history_path=history_path,
        trends=loaded_trends,
        dynamic_pinterest=dynamic_pinterest,
        require_antigravity=require_antigravity,
        push_to_git=push,
        offline=offline,
        force=force,
    )
    typer.echo(
        f"Batch Queue Summary -> {outcome.message}"
        + (f" | Index: {outcome.index_path}" if outcome.index_path else "")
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
    raw_job = FluxCarouselJob.model_validate_json((day_q / "flux_job.json").read_text(encoding="utf-8"))
    local_layout = day_q / "layout_ref.png"
    local_palette = day_q / "palette_ref.jpg"
    job = raw_job.model_copy(
        update={
            "layout_ref_path": local_layout
            if local_layout.exists()
            else Path(str(raw_job.layout_ref_path).replace("\\", "/")),
            "palette_ref_path": local_palette
            if local_palette.exists()
            else Path(str(raw_job.palette_ref_path).replace("\\", "/")),
        }
    )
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


@app.command("build-design-system")
def build_design_system_cmd(
    organized_root: Path = typer.Option(Path("assets/carousel_library/organized"), help="Curated organized carousel folder"),
    design_system_root: Path = typer.Option(Path("design_system"), help="Output design_system JSON & diagnostic root"),
    skills_root: Path = typer.Option(Path(".agents/skills"), help="Output Skills markdown directory"),
    render_visuals: bool = typer.Option(True, "--visuals/--no-visuals", help="Render local diagnostic pixel-zone & swatch PNGs"),
) -> None:
    """Reconcile organized/ carousels, run pixel-by-pixel layout + palette analysis, and generate Skills."""
    from carousel_engine.design_system import build_design_system, generate_design_system_skills

    summary = build_design_system(
        organized_root=organized_root,
        design_system_root=design_system_root,
        render_visual_diagnostics=render_visuals,
    )
    created = generate_design_system_skills(
        design_system_root=design_system_root,
        skills_root=skills_root,
    )
    typer.echo(
        f"Design System built from {summary['total_analyzed_images']} images "
        f"({summary['multi_slide_decks']} multi-slide decks / {summary['multi_slide_total_images']} slides + "
        f"{summary['single_slides']} single slides, pruned {summary['reconciled_removed']}).\n"
        f"Generated {len(created)} skill markdown files under {skills_root}."
    )


@app.command("telegram-digest")
def telegram_digest_cmd(
    date_str: Optional[str] = typer.Option(None, "--date", help="Target date YYYY-MM-DD in Asia/Kolkata; defaults to today IST"),
    queue_root: Path = typer.Option(DEFAULT_QUEUE_ROOT, help="Queue directory"),
) -> None:
    """Push interactive Telegram Co-Pilot preview + inline buttons for a queued carousel."""
    from carousel_engine.telegram import TelegramClient, TelegramConfig, push_daily_digest

    cfg = TelegramConfig.from_env()
    if cfg is None:
        typer.echo("Set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID in environment or .env.", err=True)
        raise typer.Exit(code=1)
    date_ist = date_str or today_ist().isoformat()
    client = TelegramClient(cfg)
    push_daily_digest(client, date_ist=date_ist, queue_root=queue_root)
    typer.echo(f"Sent Telegram Co-Pilot digest for {date_ist} -> chat {cfg.allowed_chat_id}.")


@app.command("telegram-bot")
def telegram_bot_cmd(
    once: bool = typer.Option(True, "--once/--poll", help="Process pending Telegram updates once or run bounded poll loop"),
    poll_seconds: int = typer.Option(120, min=5, help="Bounded poll duration seconds when using --poll"),
    queue_root: Path = typer.Option(DEFAULT_QUEUE_ROOT, help="Queue directory"),
    design_system_root: Path = typer.Option(Path("design_system"), help="Design system root for swaps"),
) -> None:
    """Process Telegram Co-Pilot button callbacks & slash commands (/approve, /swap_layout, /swap_palette, /skip, /pause)."""
    from carousel_engine.telegram import (
        TelegramClient,
        TelegramConfig,
        process_telegram_updates,
        run_telegram_polling_loop,
    )

    cfg = TelegramConfig.from_env()
    if cfg is None:
        typer.echo("Set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID in environment or .env.", err=True)
        raise typer.Exit(code=1)
    client = TelegramClient(cfg)
    if once:
        res = process_telegram_updates(client, queue_root=queue_root, design_system_root=design_system_root)
    else:
        res = run_telegram_polling_loop(
            client,
            queue_root=queue_root,
            design_system_root=design_system_root,
            poll_seconds=poll_seconds,
        )
    typer.echo(json.dumps(res, indent=2))


@app.command("setup")
def setup_cmd(
    source: Optional[str] = typer.Option(
        None,
        "--source",
        help="Asset source choice: gdrive | pinterest | skip (interactive prompt if omitted)",
    ),
    file_id: Optional[str] = typer.Option(None, help="Optional Google Drive file ID or URL override"),
    target_count: int = typer.Option(220, min=10, max=400, help="Target count when choosing Pinterest scraping"),
    yes: bool = typer.Option(False, "--yes", "-y", help="Accept recommended default without waiting on prompt"),
    force: bool = typer.Option(False, help="Re-download Google Drive pack even if organized/ already exists"),
) -> None:
    """Interactive setup: download curated pixel-verified layouts from Google Drive OR scrape fresh Pinterest slides."""
    from carousel_engine.design_system import build_design_system, generate_design_system_skills
    from carousel_engine.design_system.gdrive_assets import (
        download_gdrive_design_pack,
        has_local_organized_assets,
        prompt_source_choice,
    )

    normalized: Optional[str] = source.strip().lower() if source else ("gdrive" if yes else None)
    if normalized not in {None, "gdrive", "pinterest", "skip"}:
        typer.echo("Invalid --source. Choose gdrive, pinterest, or skip.", err=True)
        raise typer.Exit(code=2)

    chosen = prompt_source_choice(non_interactive_source=normalized)  # type: ignore[arg-type]
    if chosen == "gdrive":
        if has_local_organized_assets() and not force:
            typer.echo("Curated organized/ layouts already present locally (pass --force to re-download from Google Drive).")
            return
        extracted, sha = download_gdrive_design_pack(file_id=file_id)
        typer.echo(f"Downloaded and extracted {extracted} files from Google Drive (sha256={sha[:12]}...).")
    elif chosen == "pinterest":
        from carousel_engine.pinterest.harvester import harvest_linkedin_carousels
        from carousel_engine.pinterest.splitter import organize_carousel_library

        typer.echo(f"Harvesting {target_count} high-res carousel references from Pinterest & multi-platform sources...")
        harvest_linkedin_carousels(target_count=target_count)
        api_key = os.environ.get("GEMINI_API_KEY", "").strip()
        if api_key:
            organize_carousel_library(api_key=api_key)
            build_design_system()
            generate_design_system_skills()
        typer.echo("Pinterest harvest setup completed.")
    else:
        typer.echo("Skipped binary asset download; using tracked git design_system/ JSON & Skill .md files.")


if __name__ == "__main__":
    app()
