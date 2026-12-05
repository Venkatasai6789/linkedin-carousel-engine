"""Hybrid Cloud-to-Local Watchtower runner with zero-drain Windows scheduling and quota caps."""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import time
from typing import Callable, Literal

from pydantic import BaseModel, Field

from carousel_engine.config import load_brand_config
from carousel_engine.extraction.layout_extractor import (
    GeminiDesignAnalyzer,
    OfflineDesignAnalyzer,
    extract_references,
)
from carousel_engine.generators.gemini_antigravity import (
    AntigravityIdeImageBackend,
    DEFAULT_GEMINI_IMAGE_MODEL,
    GeminiApiCliImageBackend,
    GeminiImageBackend,
    GeminiImageError,
    OfflineGeminiSpecimenBackend,
    PillowDynamicCarouselBackend,
    generate_gemini_carousel,
)
from carousel_engine.linkedin.client import (
    LinkedInClient,
    LinkedInPartialPublishError,
)
from carousel_engine.linkedin.planner import DailyPlannedSlot, ist_zone, resolve_day_slot, today_ist
from carousel_engine.linkedin.qa_gate import (
    load_publish_history,
    record_published_post,
    verify_publish_readiness,
)
from carousel_engine.linkedin.reviewer import (
    OfflinePrePublishReviewBackend,
    PrePublishReviewBackend,
    PrePublishReviewError,
    resolve_review_api_key,
    review_before_publish,
)
from carousel_engine.linkedin.writer import GeminiLinkedInCopyBackend, generate_linkedin_post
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
    TrendDomain,
    VisualDesignAnalysis,
)
from carousel_engine.pinterest.downloader import PinDownloadError, scrape_pinterest_search_pins
from carousel_engine.prompt_engineer.engine import (
    GeminiPromptEngineerBackend,
    engineer_flux_carousel_job,
)

DEFAULT_QUEUE_ROOT = Path("queue")
DEFAULT_WATCHTOWER_STATE = Path("data/watchtower_state.json")
DEFAULT_MAX_DAILY_IMAGES = 7


class WatchtowerQuotaError(RuntimeError):
    """Raised when local daily Antigravity/Gemini image budget would be exceeded."""


class WatchtowerPowerError(RuntimeError):
    """Raised when strict AC power check blocks battery operation."""


class PowerStatus(BaseModel):
    ac_online: bool = True
    battery_percent: int = 100


class DailyPrepBundle(BaseModel):
    date_ist: str
    slot_kind: DaySlotKind
    topic: str
    status: Literal["pending", "rendered", "published", "failed", "skipped"] = "pending"
    approval_status: Literal["pending", "approved", "skipped"] = "approved"
    layout_offset: int = 0
    palette_offset: int = 0
    draft_path: Path
    flux_job_path: Path
    manifest_path: Path
    layout_ref_path: Path
    palette_ref_path: Path
    layout_ref_id: str = ""
    palette_ref_id: str = ""
    expected_slides: int = 1
    post_urn: str | None = None
    comment_urn: str | None = None


PowerAction = Literal["none", "hibernate", "sleep", "shutdown"]


class WatchtowerOutcome(BaseModel):
    date_ist: str
    action: Literal[
        "published",
        "dry_run",
        "already_done",
        "no_bundle",
        "paused_battery",
        "paused_telegram",
        "awaiting_approval",
        "skipped",
        "window_expired",
    ]
    post_urn: str | None = None
    comment_urn: str | None = None
    asset_urn: str | None = None
    images_generated: int = 0
    message: str = ""


class BatchPrepOutcome(BaseModel):
    prepared_dates: list[str] = Field(default_factory=list)
    rendered_dates: list[str] = Field(default_factory=list)
    skipped_dates: list[str] = Field(default_factory=list)
    waiting_antigravity_dates: list[str] = Field(default_factory=list)
    deferred_dates: list[str] = Field(default_factory=list)
    pushed_to_git: bool = False
    index_path: Path | None = None
    message: str = ""


class WifiStatus(BaseModel):
    connected: bool
    ssid: str | None = None
    internet_reachable: bool = False
    profile_tried: str | None = None
    message: str = ""


def parse_saved_wifi_profiles(raw_output: str) -> list[str]:
    """Extract saved Windows Wi-Fi profile names from `netsh wlan show profiles` output."""
    profiles: list[str] = []
    for line in raw_output.splitlines():
        m = re.match(r"^\s*All User Profile\s*:\s*(.+?)\s*$", line, flags=re.IGNORECASE)
        if m and m.group(1):
            profiles.append(m.group(1).strip())
    return profiles


def list_saved_wifi_profiles() -> list[str]:
    """List saved Wi-Fi profiles configured on this Windows machine."""
    if sys.platform != "win32":
        return []
    proc = subprocess.run(
        ["netsh", "wlan", "show", "profiles"],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        return []
    return parse_saved_wifi_profiles(proc.stdout)


def get_active_wifi_ssid() -> str | None:
    """Return currently connected Wi-Fi SSID on Windows, if any."""
    if sys.platform != "win32":
        return None
    proc = subprocess.run(
        ["netsh", "wlan", "show", "interfaces"],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        return None
    connected = False
    ssid: str | None = None
    for line in proc.stdout.splitlines():
        if re.match(r"^\s*State\s*:\s*connected\s*$", line, flags=re.IGNORECASE):
            connected = True
        m_ssid = re.match(r"^\s*SSID\s*:\s*(.+?)\s*$", line, flags=re.IGNORECASE)
        if m_ssid:
            ssid = m_ssid.group(1).strip()
    return ssid if connected else None


def check_internet_reachable(host: str = "github.com", port: int = 443, timeout: float = 5.0) -> bool:
    """Lightweight TCP reachability check before pulling GitHub workflows."""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def ensure_wifi_connected(
    timeout_seconds: int = 90,
    profile_name: str | None = None,
    poll_interval: float = 3.0,
    reachability_fn: Callable[[], bool] | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> WifiStatus:
    """Ensure Windows connects to a saved Wi-Fi profile and reaches GitHub after waking."""
    probe = reachability_fn or check_internet_reachable
    if probe():
        ssid = get_active_wifi_ssid()
        return WifiStatus(
            connected=True,
            ssid=ssid,
            internet_reachable=True,
            message=f"Network online (SSID={ssid or 'active-interface'}).",
        )

    if sys.platform != "win32":
        return WifiStatus(connected=False, internet_reachable=False, message="Offline on non-Windows host.")

    profiles = list_saved_wifi_profiles()
    ordered = ([profile_name] if profile_name else []) + [p for p in profiles if p != profile_name]
    tried: str | None = None
    deadline = time.monotonic() + max(timeout_seconds, 1)

    for idx, candidate in enumerate(ordered or [None]):
        if candidate:
            tried = candidate
            subprocess.run(
                ["netsh", "wlan", "connect", f"name={candidate}"],
                capture_output=True,
                text=True,
                check=False,
            )
        attempt_end = min(deadline, time.monotonic() + (15.0 if idx < len(ordered) - 1 else timeout_seconds))
        while time.monotonic() <= attempt_end:
            if probe():
                ssid = get_active_wifi_ssid() or candidate
                return WifiStatus(
                    connected=True,
                    ssid=ssid,
                    internet_reachable=True,
                    profile_tried=tried,
                    message=f"Connected to saved Wi-Fi profile `{ssid or 'network'}`.",
                )
            sleep_fn(poll_interval)
        if time.monotonic() >= deadline:
            break

    return WifiStatus(
        connected=bool(get_active_wifi_ssid()),
        ssid=get_active_wifi_ssid(),
        internet_reachable=False,
        profile_tried=tried,
        message=f"Timed out waiting {timeout_seconds}s for saved Wi-Fi network connectivity.",
    )


def trigger_windows_power_action(action: PowerAction, delay_seconds: int = 5) -> bool:
    """Transition Windows into zero-drain Hibernate/Sleep or Shutdown after Watchtower finishes."""
    if action == "none" or sys.platform != "win32":
        return False
    if action == "hibernate":
        proc = subprocess.run(["shutdown", "/h"], capture_output=True, text=True, check=False)
        if proc.returncode == 0:
            return True
        # Fallback via Win32 SetSuspendState(Hibernate=True, Force=True, WakeupEventsDisabled=False)
        try:
            return bool(ctypes.windll.powrprof.SetSuspendState(True, True, False))
        except Exception:
            return False
    if action == "sleep":
        try:
            if ctypes.windll.powrprof.SetSuspendState(False, True, False):
                return True
        except Exception:
            pass
        proc = subprocess.run(
            ["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"],
            capture_output=True,
            text=True,
            check=False,
        )
        return proc.returncode == 0
    if action == "shutdown":
        proc = subprocess.run(
            [
                "shutdown",
                "/s",
                "/t",
                str(max(delay_seconds, 0)),
                "/c",
                "LinkedIn Watchtower 15-minute window completed.",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        return proc.returncode == 0
    return False


class _SystemPowerStatusStruct(ctypes.Structure):
    _fields_ = [
        ("ACLineStatus", ctypes.c_ubyte),
        ("BatteryFlag", ctypes.c_ubyte),
        ("BatteryLifePercent", ctypes.c_ubyte),
        ("SystemStatusFlag", ctypes.c_ubyte),
        ("BatteryLifeTime", ctypes.c_ulong),
        ("BatteryFullLifeTime", ctypes.c_ulong),
    ]


def get_windows_user_idle_seconds() -> float | None:
    """Return seconds since last keyboard/mouse activity on Windows, or None off-Windows."""
    if sys.platform != "win32":
        return None
    try:
        class _LastInputInfo(ctypes.Structure):
            _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]

        lii = _LastInputInfo()
        lii.cbSize = ctypes.sizeof(_LastInputInfo)
        if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(lii)):
            return None
        now_ms = int(ctypes.windll.kernel32.GetTickCount()) & 0xFFFFFFFF
        elapsed_ms = (now_ms - int(lii.dwTime)) & 0xFFFFFFFF
        return elapsed_ms / 1000.0
    except Exception:
        return None


def get_windows_power_status() -> PowerStatus:
    """Query Windows AC/battery state without waking GPU or polling subprocesses."""
    if sys.platform != "win32":
        return PowerStatus(ac_online=True, battery_percent=100)
    try:
        status = _SystemPowerStatusStruct()
        ok = ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(status))
        if not ok:
            return PowerStatus(ac_online=True, battery_percent=100)
        ac_online = status.ACLineStatus != 0
        pct = 100 if status.BatteryLifePercent == 255 else int(status.BatteryLifePercent)
        return PowerStatus(ac_online=ac_online, battery_percent=pct)
    except Exception:
        return PowerStatus(ac_online=True, battery_percent=100)


def _atomic_write_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(".json.tmp")
    text = json.dumps(payload, indent=2)
    with tmp_path.open("w", encoding="utf-8") as handle:
        handle.write(text)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp_path, path)


_LAYOUT_QUERIES = (
    "linkedin carousel design layout typography 4:5",
    "linkedin carousel post template editorial vertical",
    "linkedin carousel cover slide design minimalist",
    "b2b linkedin carousel layout design clean",
    "educational linkedin carousel slide template",
    "tech linkedin carousel typography grid vertical",
    "personal brand linkedin carousel cover layout",
    "dark editorial linkedin carousel slide design",
)

_PALETTE_QUERIES: dict[TrendDomain, tuple[str, ...]] = {
    TrendDomain.AI_TOOLS: (
        "dark neon lime obsidian tech UI color palette",
        "cyber obsidian electric cyan violet UI color palette",
        "dark carbon emerald glowing accent UI palette",
    ),
    TrendDomain.UI_UX: (
        "clean minimal bento UI UX design system color palette",
        "dark mode glassmorphism indigo neon UI color palette",
        "warm editorial minimalist UI pastel cream slate palette",
    ),
    TrendDomain.CYBERSECURITY: (
        "dark emerald charcoal cyber security UI color palette",
        "obsidian crimson amber security dashboard palette",
        "deep slate teal dark mode technical palette",
    ),
    TrendDomain.FULL_STACK: (
        "modern deep navy crisp minimal UI color palette",
        "midnight slate cobalt neon glow UI color palette",
        "charcoal coral sky minimal developer UI palette",
    ),
    TrendDomain.SOFTWARE_ENGINEERING: (
        "minimalist dark slate amber editorial color palette",
        "nordic dark charcoal ice blue technical UI palette",
        "deep graphite mint green clean engineering palette",
    ),
}


def _file_sha16(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


def _pin_candidate_tokens(pin: PinAsset) -> set[str]:
    tokens = {pin.pin_id}
    if pin.image_url:
        stem = Path(pin.image_url.split("?")[0]).stem
        if stem:
            tokens.add(stem)
    if pin.local_path.exists():
        tokens.add(f"sha:{_file_sha16(pin.local_path)}")
    return tokens


def _parse_ref_tokens(raw_id: str) -> set[str]:
    return {part.strip() for part in (raw_id or "").split("|") if part.strip()}


def collect_used_pin_ids(
    history_path: Path = Path("data/published_history.json"),
    queue_root: Path = DEFAULT_QUEUE_ROOT,
    exclude_date_ist: str | None = None,
) -> tuple[set[str], set[str]]:
    """Collect previously used Pinterest layout & palette pin IDs and SHA-256 digests across past days."""
    used_layouts: set[str] = set()
    used_palettes: set[str] = set()

    for rec in load_publish_history(history_path):
        if exclude_date_ist and rec.date_ist == exclude_date_ist:
            continue
        used_layouts.update(_parse_ref_tokens(rec.layout_ref_id))
        used_palettes.update(_parse_ref_tokens(rec.palette_ref_id))

    if queue_root.exists():
        for day_dir in sorted(queue_root.iterdir()):
            if not day_dir.is_dir():
                continue
            if exclude_date_ist and day_dir.name == exclude_date_ist:
                continue
            bpath = day_dir / "bundle.json"
            if bpath.exists():
                try:
                    b = DailyPrepBundle.model_validate_json(bpath.read_text(encoding="utf-8"))
                    used_layouts.update(_parse_ref_tokens(b.layout_ref_id))
                    used_palettes.update(_parse_ref_tokens(b.palette_ref_id))
                except Exception:
                    pass
            mpath = day_dir / "refs" / "refs_manifest.json"
            if mpath.exists():
                try:
                    m = json.loads(mpath.read_text(encoding="utf-8"))
                    if m.get("layout_pin_id"):
                        used_layouts.add(str(m["layout_pin_id"]))
                    if m.get("palette_pin_id"):
                        used_palettes.add(str(m["palette_pin_id"]))
                except Exception:
                    pass
            lfile = day_dir / "layout_ref.png"
            pfile = day_dir / "palette_ref.jpg"
            if lfile.exists():
                used_layouts.add(f"sha:{_file_sha16(lfile)}")
            if pfile.exists():
                used_palettes.add(f"sha:{_file_sha16(pfile)}")
    return used_layouts, used_palettes


def _synthesize_fallback_pin(path: Path, bg_rgb: tuple[int, int, int], accent_rgb: tuple[int, int, int]) -> Path:
    from PIL import Image, ImageDraw

    path.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", (896, 1120), bg_rgb)
    draw = ImageDraw.Draw(img)
    draw.rectangle([72, 110, 320, 126], fill=accent_rgb)
    draw.rounded_rectangle([72, 580, 824, 980], radius=24, outline=accent_rgb, width=4)
    img.save(path, format="PNG")
    return path


def _pin_resolution_score(path: Path) -> int:
    """Return pixel area (w * h) for ranking scraped pins highest-resolution first while keeping equal sizes stable."""
    try:
        from PIL import Image as PILImage

        with PILImage.open(path) as im:
            w, h = im.size
        return int(w) * int(h)
    except Exception:
        return 0


def _select_highest_res_pin(
    queries: list[str],
    dest_dir: Path,
    portrait_only: bool,
    resolution_tiers: tuple[tuple[int, int], ...],
    blocked_ids: set[str],
    scrape_fn,
    exclude_path: Path | None = None,
) -> tuple[Path | None, str]:
    """Scrape across HD quality tiers first, returning the highest-resolution non-blocked pin cleanly."""
    fallback_candidate: PinAsset | None = None
    for min_w, min_h in resolution_tiers:
        for q in queries:
            try:
                pins = scrape_fn(
                    queries=[q],
                    dest_dir=dest_dir,
                    limit_per_query=10,
                    portrait_only=portrait_only,
                    min_width=min_w,
                    min_height=min_h,
                )
            except Exception:
                continue
            valid = [
                cand
                for cand in pins
                if exclude_path is None or cand.local_path.resolve() != exclude_path.resolve()
            ]
            if not valid:
                continue
            valid.sort(key=lambda item: _pin_resolution_score(item.local_path), reverse=True)
            if fallback_candidate is None or _pin_resolution_score(valid[0].local_path) > _pin_resolution_score(
                fallback_candidate.local_path
            ):
                fallback_candidate = valid[0]
            for cand in valid:
                tokens = _pin_candidate_tokens(cand)
                if not (tokens & blocked_ids):
                    return cand.local_path, "|".join(sorted(tokens))
        if fallback_candidate is not None:
            return fallback_candidate.local_path, "|".join(sorted(_pin_candidate_tokens(fallback_candidate)))
    return None, ""


def resolve_dynamic_pinterest_refs_with_ids(
    date_ist: str,
    domain: TrendDomain,
    work_dir: Path,
    explicit_layout: Path | None = None,
    explicit_palette: Path | None = None,
    offline: bool = False,
    used_layout_ids: set[str] | None = None,
    used_palette_ids: set[str] | None = None,
    scrape_fn=scrape_pinterest_search_pins,
) -> tuple[Path, Path, str, str]:
    """Scrape fresh Pinterest layout + palette pins dynamically while skipping any previously used pins."""
    if explicit_layout and explicit_layout.exists() and explicit_palette and explicit_palette.exists():
        return (
            explicit_layout,
            explicit_palette,
            f"{explicit_layout.stem}|sha:{_file_sha16(explicit_layout)}",
            f"{explicit_palette.stem}|sha:{_file_sha16(explicit_palette)}",
        )

    layout_path = explicit_layout if (explicit_layout and explicit_layout.exists()) else None
    palette_path = explicit_palette if (explicit_palette and explicit_palette.exists()) else None
    layout_ref_id = f"{layout_path.stem}|sha:{_file_sha16(layout_path)}" if layout_path else ""
    palette_ref_id = f"{palette_path.stem}|sha:{_file_sha16(palette_path)}" if palette_path else ""
    blocked_layouts = set(used_layout_ids or set())
    blocked_palettes = set(used_palette_ids or set())

    if not offline and (layout_path is None or palette_path is None):
        pins_dir = work_dir / "scraped_pins"
        date_seed = int(hashlib.sha256(date_ist.encode("utf-8")).hexdigest(), 16)
        layout_offset = date_seed % len(_LAYOUT_QUERIES)
        rotated_layout_queries = list(_LAYOUT_QUERIES[layout_offset:] + _LAYOUT_QUERIES[:layout_offset])

        palette_pool = _PALETTE_QUERIES.get(domain, _PALETTE_QUERIES[TrendDomain.AI_TOOLS])
        pal_offset = date_seed % len(palette_pool)
        rotated_palette_queries = list(palette_pool[pal_offset:] + palette_pool[:pal_offset])

        if layout_path is None:
            layout_path, layout_ref_id = _select_highest_res_pin(
                queries=rotated_layout_queries[:3],
                dest_dir=pins_dir / "layout",
                portrait_only=True,
                resolution_tiers=((900, 1100), (720, 900)),
                blocked_ids=blocked_layouts,
                scrape_fn=scrape_fn,
            )

        if palette_path is None:
            palette_path, palette_ref_id = _select_highest_res_pin(
                queries=rotated_palette_queries,
                dest_dir=pins_dir / "palette",
                portrait_only=False,
                resolution_tiers=((800, 800), (600, 600)),
                blocked_ids=blocked_palettes,
                scrape_fn=scrape_fn,
                exclude_path=layout_path,
            )

    fallback_dir = work_dir / "offline_refs"
    starter_pins = sorted(Path("assets/inspirations").glob("pin_*.png")) if not offline else []
    seed_idx = int(hashlib.sha256(date_ist.encode("utf-8")).hexdigest(), 16)
    if layout_path is None:
        if starter_pins:
            layout_path = starter_pins[seed_idx % len(starter_pins)]
        else:
            layout_path = _synthesize_fallback_pin(fallback_dir / "layout_ref.png", (24, 30, 44), (96, 165, 250))
        layout_ref_id = f"{layout_path.stem}|sha:{_file_sha16(layout_path)}"
    if palette_path is None:
        distinct_pins = [p for p in starter_pins if p.resolve() != layout_path.resolve()] if starter_pins else []
        if distinct_pins:
            palette_path = distinct_pins[(seed_idx + 1) % len(distinct_pins)]
        else:
            palette_path = _synthesize_fallback_pin(fallback_dir / "palette_ref.png", (18, 24, 36), (125, 211, 252))
        palette_ref_id = f"{palette_path.stem}|sha:{_file_sha16(palette_path)}"
    return layout_path, palette_path, layout_ref_id, palette_ref_id


def resolve_dynamic_pinterest_refs(
    date_ist: str,
    domain: TrendDomain,
    work_dir: Path,
    explicit_layout: Path | None = None,
    explicit_palette: Path | None = None,
    offline: bool = False,
    used_layout_ids: set[str] | None = None,
    used_palette_ids: set[str] | None = None,
) -> tuple[Path, Path]:
    """Scrape fresh Pinterest layout + color palette pins dynamically (no consecutive duplicates)."""
    lp, pp, _, _ = resolve_dynamic_pinterest_refs_with_ids(
        date_ist=date_ist,
        domain=domain,
        work_dir=work_dir,
        explicit_layout=explicit_layout,
        explicit_palette=explicit_palette,
        offline=offline,
        used_layout_ids=used_layout_ids,
        used_palette_ids=used_palette_ids,
    )
    return lp, pp


def _local_pin(path: Path) -> PinAsset:
    digest = hashlib.sha256(path.read_bytes()).hexdigest()[:10]
    return PinAsset(
        pin_id=f"{path.stem}_{digest}",
        source="local",
        title=path.stem.replace("_", " ").title(),
        local_path=path,
    )


def collect_queue_used_history(
    queue_root: Path = DEFAULT_QUEUE_ROOT,
    exclude_date_ist: str | None = None,
) -> tuple[set[str], set[str]]:
    """Collect URLs and topics already allocated in queued bundles so multi-day pre-gen never repeats."""
    used_urls: set[str] = set()
    used_topics: set[str] = set()
    if not queue_root.exists():
        return used_urls, used_topics
    for day_dir in sorted(queue_root.iterdir()):
        if not day_dir.is_dir():
            continue
        if exclude_date_ist and day_dir.name == exclude_date_ist:
            continue
        bpath = day_dir / "bundle.json"
        if bpath.exists():
            try:
                bundle = DailyPrepBundle.model_validate_json(bpath.read_text(encoding="utf-8"))
                if bundle.topic.strip():
                    used_topics.add(bundle.topic.strip())
            except Exception:
                pass
        dpath = day_dir / "draft.json"
        if dpath.exists():
            try:
                draft = LinkedInPostDraft.model_validate_json(dpath.read_text(encoding="utf-8"))
                if draft.topic.strip():
                    used_topics.add(draft.topic.strip())
                for url in draft.source_urls:
                    cleaned = url.strip().rstrip("/")
                    if cleaned:
                        used_urls.add(cleaned)
            except Exception:
                pass
    return used_urls, used_topics


def is_bundle_rendered_complete(
    day_q: Path,
    bundle: DailyPrepBundle,
    max_daily_images: int = DEFAULT_MAX_DAILY_IMAGES,
) -> bool:
    """Return True when every expected PNG slide (and carousel.pdf for multi-slide decks) exists in rendered/."""
    expected = max(1, min(bundle.expected_slides, max_daily_images))
    rendered_dir = day_q / "rendered"
    slides_ok = all((rendered_dir / f"slide_{i:02d}.png").exists() for i in range(1, expected + 1))
    if not slides_ok:
        return False
    if expected > 1 and not (rendered_dir / "carousel.pdf").exists():
        return False
    return True


def write_queue_index(
    queue_root: Path = DEFAULT_QUEUE_ROOT,
    history_path: Path = Path("data/published_history.json"),
) -> Path:
    """Write organized `queue/queue_index.json` and `queue/INDEX.md` reflecting all queued dates."""
    from datetime import date as date_cls

    queue_root.mkdir(parents=True, exist_ok=True)
    history = load_publish_history(history_path)
    hist_by_date = {rec.date_ist: rec for rec in history}

    entries: list[dict] = []
    for day_dir in sorted(queue_root.iterdir()):
        if not day_dir.is_dir():
            continue
        bpath = day_dir / "bundle.json"
        if not bpath.exists():
            continue
        try:
            bundle = DailyPrepBundle.model_validate_json(bpath.read_text(encoding="utf-8"))
        except Exception:
            continue
        expected = max(1, min(bundle.expected_slides, DEFAULT_MAX_DAILY_IMAGES))
        rendered_dir = day_dir / "rendered"
        rendered_count = sum(
            1 for i in range(1, expected + 1) if (rendered_dir / f"slide_{i:02d}.png").exists()
        )
        has_pdf = (rendered_dir / "carousel.pdf").exists()
        review_approved: bool | None = None
        rpath = day_dir / "review_report.json"
        if rpath.exists():
            try:
                review_approved = bool(json.loads(rpath.read_text(encoding="utf-8")).get("approved"))
            except Exception:
                review_approved = None
        hist_rec = hist_by_date.get(bundle.date_ist)
        effective_status = "published" if hist_rec is not None else bundle.status
        post_urn = hist_rec.post_urn if hist_rec is not None else bundle.post_urn
        try:
            weekday = date_cls.fromisoformat(bundle.date_ist).strftime("%a")
        except ValueError:
            weekday = ""
        entries.append(
            {
                "date_ist": bundle.date_ist,
                "weekday": weekday,
                "slot_kind": bundle.slot_kind.value,
                "topic": bundle.topic,
                "status": effective_status,
                "expected_slides": expected,
                "slides_rendered": rendered_count,
                "has_pdf": has_pdf,
                "review_approved": review_approved,
                "layout_ref_id": bundle.layout_ref_id,
                "palette_ref_id": bundle.palette_ref_id,
                "post_urn": post_urn,
                "draft_path": f"{bundle.date_ist}/draft.json",
                "rendered_dir": f"{bundle.date_ist}/rendered",
            }
        )

    json_path = queue_root / "queue_index.json"
    _atomic_write_json(json_path, {"total": len(entries), "items": entries})

    lines = [
        "# Organized LinkedIn Carousel Queue",
        "",
        "| Date (IST) | Day | Slot | Topic | Media | QA Review | Status | LinkedIn URN |",
        "| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
    ]
    for item in entries:
        media = f"{item['slides_rendered']}/{item['expected_slides']} PNG" + (" + PDF" if item["has_pdf"] else "")
        qa_str = "PASS" if item["review_approved"] is True else ("FAIL" if item["review_approved"] is False else "pending")
        urn = item["post_urn"] or "-"
        topic_cell = str(item["topic"]).replace("|", "/").replace("\n", " ")[:68]
        lines.append(
            f"| `{item['date_ist']}` | {item['weekday']} | `{item['slot_kind']}` | {topic_cell} | "
            f"{media} | {qa_str} | `{item['status']}` | `{urn}` |"
        )
    if not entries:
        lines.append("| - | - | - | *(empty queue)* | - | - | - | - |")
    md_path = queue_root / "INDEX.md"
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return md_path


def prepare_daily_bundle(
    target_date_str: str | None = None,
    queue_root: Path = DEFAULT_QUEUE_ROOT,
    schedule_path: Path = Path("config/linkedin_schedule.yaml"),
    curriculum_path: Path = Path("config/curriculum.yaml"),
    brand_profile_path: Path = Path("config/brand_profile.md"),
    voice_path: Path = Path("config/voice.md"),
    brand_config_path: Path = Path("config/brand.yaml"),
    history_path: Path = Path("data/published_history.json"),
    trends: list[TrendCandidate] | None = None,
    layout_ref_path: Path | None = None,
    palette_ref_path: Path | None = None,
    skills_dir: Path | None = Path(".agents/skills"),
    offline: bool = False,
    dynamic_pinterest: bool = False,
    use_curated_design_system: bool = True,
    design_system_root: Path = Path("design_system"),
    require_telegram_approval: bool | None = None,
    send_telegram_digest: bool = False,
    telegram_client: object | None = None,
    force: bool = False,
) -> DailyPrepBundle:
    """Prepare a portable cloud-built queue bundle (`queue/YYYY-MM-DD/`) ready for local Watchtower."""
    from datetime import date as date_cls

    target_date = date_cls.fromisoformat(target_date_str) if target_date_str else today_ist()
    date_ist = target_date.isoformat()
    day_q = queue_root / date_ist
    bundle_file = day_q / "bundle.json"

    history = load_publish_history(history_path)
    already_published_in_history = any(rec.date_ist == date_ist for rec in history)
    if not force and bundle_file.exists():
        existing = DailyPrepBundle.model_validate_json(bundle_file.read_text(encoding="utf-8"))
        if existing.status == "published" or already_published_in_history:
            write_queue_index(queue_root=queue_root, history_path=history_path)
            return existing
        if (
            existing.status in {"pending", "rendered"}
            and (day_q / "draft.json").exists()
            and (day_q / "flux_job.json").exists()
            and is_bundle_rendered_complete(day_q, existing)
        ):
            write_queue_index(queue_root=queue_root, history_path=history_path)
            return existing
    if not force and already_published_in_history:
        raise RuntimeError(f"Refusing to prepare bundle for {date_ist}: already published in {history_path}.")

    day_q.mkdir(parents=True, exist_ok=True)
    # Clear stale generated assets/reviews whenever preparing a fresh pending bundle.
    for stale_dir in (day_q / "rendered", day_q / "refs"):
        if stale_dir.exists():
            shutil.rmtree(stale_dir, ignore_errors=True)
    for stale_file in (day_q / "review_report.json", day_q / "comparison_report.json", day_q / "comparison_sheet.png"):
        if stale_file.exists():
            stale_file.unlink(missing_ok=True)
    used_urls = {url.rstrip("/") for rec in history for url in rec.source_urls if url.strip()}
    used_topics = {rec.topic for rec in history}
    q_urls, q_topics = collect_queue_used_history(queue_root=queue_root, exclude_date_ist=date_ist)
    used_urls |= q_urls
    used_topics |= q_topics

    planned: DailyPlannedSlot = resolve_day_slot(
        target_date=target_date,
        schedule_path=schedule_path,
        curriculum_path=curriculum_path,
        trends=trends or [],
        used_urls=used_urls,
        used_topics=used_topics,
    )

    brand = (
        load_brand_config(brand_config_path)
        if brand_config_path.exists()
        else BrandConfig(
            author_name="P Venkata Sai",
            author_title="Full-Stack & AI Systems Builder",
            linkedin_handle="P Venkata Sai",
            cta_text="Save & follow P Venkata Sai for daily engineering notes.",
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
    effective_layout = layout_ref_path or pinned_layout
    effective_palette = palette_ref_path or pinned_palette

    gemini_key = os.environ.get("GEMINI_API_KEY", "").strip()
    text_model = os.environ.get("GEMINI_TEXT_MODEL", "gemini-4-hydrogen")
    resolved_skills = skills_dir if (skills_dir and skills_dir.exists()) else None

    # Step 1 (Content & Voice First): author today's LinkedIn post before choosing matching layout & palette
    copy_backend = GeminiLinkedInCopyBackend(api_key=gemini_key, model=text_model) if (gemini_key and not offline) else None
    draft = generate_linkedin_post(
        planned=planned,
        brand_profile_path=brand_profile_path,
        voice_path=voice_path,
        backend=copy_backend,
        offline=(copy_backend is None),
        skills_dir=resolved_skills,
    )
    draft_path = day_q / "draft.json"
    draft_path.write_text(draft.model_dump_json(indent=2), encoding="utf-8")
    voice_excerpt = voice_path.read_text(encoding="utf-8")[:600] if voice_path.exists() else ""

    used_layout_ids, used_palette_ids = collect_used_pin_ids(
        history_path=history_path,
        queue_root=queue_root,
        exclude_date_ist=date_ist,
    )
    if (
        use_curated_design_system
        and not dynamic_pinterest
        and effective_layout is None
        and effective_palette is None
        and (design_system_root / "design_system_index.json").exists()
    ):
        from carousel_engine.design_system.selector import select_curated_design_refs

        curated = select_curated_design_refs(
            date_ist=date_ist,
            domain=draft.domain,
            work_dir=day_q,
            design_system_root=design_system_root,
            used_layout_ids=used_layout_ids,
            used_palette_ids=used_palette_ids,
            topic=draft.topic,
            post_body=draft.post_body,
            slot_kind=draft.slot_kind.value,
            experimental_format=draft.experimental_format.value if draft.experimental_format else None,
            voice_tone=voice_excerpt,
        )
        src_layout = curated.layout_path
        src_palette = curated.palette_path
        layout_ref_id = curated.layout_ref_id
        palette_ref_id = curated.palette_ref_id
    else:
        src_layout, src_palette, layout_ref_id, palette_ref_id = resolve_dynamic_pinterest_refs_with_ids(
            date_ist=date_ist,
            domain=planned.domain,
            work_dir=day_q,
            explicit_layout=effective_layout,
            explicit_palette=effective_palette,
            offline=offline,
            used_layout_ids=used_layout_ids,
            used_palette_ids=used_palette_ids,
        )
    local_layout = day_q / "layout_ref.png"
    local_palette = day_q / "palette_ref.jpg"
    shutil.copy2(src_layout, local_layout)
    shutil.copy2(src_palette, local_palette)

    spec_dir = src_layout.parent if (src_layout.parent / "layout_spec.json").exists() else day_q
    pal_spec_dir = src_palette.parent if (src_palette.parent / "palette_spec.json").exists() else day_q
    if (spec_dir / "layout_spec.json").exists() and (pal_spec_dir / "palette_spec.json").exists():
        da = VisualDesignAnalysis.model_validate_json((spec_dir / "layout_spec.json").read_text(encoding="utf-8"))
        palette = PaletteSpec.model_validate_json(
            (pal_spec_dir / "palette_spec.json").read_text(encoding="utf-8")
        ).model_copy(update={"pillar": planned.pillar})
        refs = ExtractedReferences(
            layout_pin_id=da.source_pin_id,
            palette_pin_id=palette.source_pin_id,
            layout_ref_path=local_layout,
            layout_canny_path=local_layout,
            palette_ref_path=local_palette,
            design_analysis=da,
            palette=palette,
        )
    else:
        from PIL import Image as PILImage

        with PILImage.open(local_layout) as l_im:
            lw, lh = l_im.size
        hd_target = (1080, 1350) if (lw >= 1000 or lh >= 1250) else (896, 1120)
        analyzer = GeminiDesignAnalyzer(api_key=gemini_key) if (gemini_key and not offline) else OfflineDesignAnalyzer()
        refs = extract_references(
            layout_pin=_local_pin(local_layout),
            palette_pin=_local_pin(local_palette),
            pillar=planned.pillar,
            out_dir=day_q / "refs",
            backend=analyzer,
            target_size=hd_target,
        )
        if refs.layout_ref_path.exists() and refs.layout_ref_path.resolve() != local_layout.resolve():
            shutil.copy2(refs.layout_ref_path, local_layout)
            refs = refs.model_copy(update={"layout_ref_path": local_layout})

    prompt_backend = GeminiPromptEngineerBackend(api_key=gemini_key, model=text_model) if (gemini_key and not offline) else None
    flux_job_path = day_q / "flux_job.json"
    summary_hint = planned.trend.summary if planned.trend is not None else str((planned.curriculum_topic or {}).get("hook", ""))
    job = engineer_flux_carousel_job(
        topic=planned.topic,
        refs=refs,
        brand=brand,
        pillar=planned.pillar,
        backend=prompt_backend,
        offline=(prompt_backend is None),
        out_file=flux_job_path,
        tool_mentions=planned.tool_mentions,
        slot_kind=planned.slot.slot_kind,
        domain=planned.domain,
        experimental_format=planned.experimental_format,
        summary=summary_hint,
    )

    expected_slides = max(1, min(len(job.slides), DEFAULT_MAX_DAILY_IMAGES))

    from carousel_engine.generators.gemini_antigravity import export_gemini_antigravity_manifest

    manifest_path = export_gemini_antigravity_manifest(
        job=job,
        out_dir=day_q,
        model=DEFAULT_GEMINI_IMAGE_MODEL,
        skills_dir=resolved_skills,
        max_slides=expected_slides,
    )

    from carousel_engine.telegram import TelegramClient, TelegramConfig, push_daily_digest

    effective_tg = telegram_client
    if effective_tg is None and send_telegram_digest:
        tg_cfg = TelegramConfig.from_env()
        effective_tg = TelegramClient(tg_cfg) if tg_cfg is not None else None

    needs_approval = (
        require_telegram_approval
        if require_telegram_approval is not None
        else (effective_tg is not None and not offline)
    )
    bundle = DailyPrepBundle(
        date_ist=date_ist,
        slot_kind=planned.slot.slot_kind,
        topic=planned.topic,
        status="pending",
        approval_status="pending" if needs_approval else "approved",
        draft_path=draft_path,
        flux_job_path=flux_job_path,
        manifest_path=manifest_path,
        layout_ref_path=local_layout,
        palette_ref_path=local_palette,
        layout_ref_id=layout_ref_id,
        palette_ref_id=palette_ref_id,
        expected_slides=expected_slides,
    )
    (day_q / "bundle.json").write_text(bundle.model_dump_json(indent=2), encoding="utf-8")
    write_queue_index(queue_root=queue_root, history_path=history_path)
    if effective_tg is not None and not offline:
        try:
            push_daily_digest(effective_tg, date_ist, queue_root=queue_root)  # type: ignore[arg-type]
        except Exception:
            pass
    return bundle


def has_antigravity_session() -> bool:
    """Return True when active Antigravity IDE ConversationService credentials exist in env."""
    return bool(
        os.environ.get("ANTIGRAVITY_LS_ADDRESS", "").strip()
        and os.environ.get("ANTIGRAVITY_CSRF_TOKEN", "").strip()
    )


def _load_daily_image_count(state_path: Path, date_ist: str) -> tuple[dict, int]:
    if not state_path.exists():
        return {}, 0
    raw = json.loads(state_path.read_text(encoding="utf-8") or "{}")
    day_entry = raw.get(date_ist, {})
    return raw, int(day_entry.get("images_generated", 0))


def _increment_daily_image_count(state_path: Path, date_ist: str, count: int) -> None:
    raw, current = _load_daily_image_count(state_path, date_ist)
    raw[date_ist] = {"images_generated": current + count}
    _atomic_write_json(state_path, raw)


def _regenerate_failed_slides(
    job: FluxCarouselJob,
    rendered_dir: Path,
    failed_indices: list[int],
    expected: int,
    backend: GeminiImageBackend,
    skills_dir: Path | None,
    pdf_path: Path,
) -> int:
    """Regenerate only Reviewer-rejected slide indices and rebuild carousel.pdf if multi-slide."""
    import io
    from PIL import Image as PILImage
    from carousel_engine.generators.gemini_antigravity import (
        DEFAULT_IMAGE_SKILLS_DIR,
        LINKEDIN_SLIDE_SIZE,
        _export_pdf,
        build_gemini_3input_prompt,
        load_image_generation_skills,
    )

    effective_skills_dir = skills_dir or (DEFAULT_IMAGE_SKILLS_DIR if DEFAULT_IMAGE_SKILLS_DIR.exists() else None)
    skills_text = load_image_generation_skills(effective_skills_dir) if effective_skills_dir else ""
    l_bytes = job.layout_ref_path.read_bytes()
    p_bytes = job.palette_ref_path.read_bytes()
    regenerated = 0
    for slide in job.slides[:expected]:
        if slide.index not in failed_indices:
            continue
        prompt = build_gemini_3input_prompt(slide, job=job, skills_context=skills_text)
        raw_png = backend.generate_slide_image(prompt=prompt, layout_bytes=l_bytes, palette_bytes=p_bytes)
        with PILImage.open(io.BytesIO(raw_png)) as im:
            rgb = im.convert("RGB")
            if rgb.size != LINKEDIN_SLIDE_SIZE:
                rgb = rgb.resize(LINKEDIN_SLIDE_SIZE, PILImage.Resampling.LANCZOS)
            rgb.save(rendered_dir / f"slide_{slide.index:02d}.png")
        regenerated += 1
    if expected > 1:
        _export_pdf([rendered_dir / f"slide_{i:02d}.png" for i in range(1, expected + 1)], pdf_path)
    return regenerated


def _resolve_local_image_backend(
    job: FluxCarouselJob,
    offline: bool,
    dry_run: bool,
) -> GeminiImageBackend:
    if offline:
        return OfflineGeminiSpecimenBackend()
    if not dry_run and has_antigravity_session():
        return AntigravityIdeImageBackend(
            layout_ref_path=job.layout_ref_path,
            palette_ref_path=job.palette_ref_path,
            model="pro",
        )
    cli_bin = shutil.which("gemini-api")
    if cli_bin and not dry_run:
        return GeminiApiCliImageBackend(
            layout_ref_path=job.layout_ref_path,
            palette_ref_path=job.palette_ref_path,
            model=DEFAULT_GEMINI_IMAGE_MODEL,
            cli_bin=cli_bin,
        )
    # Strictly $0 free-tier headless fallback: pure-Pillow renderer driven by extracted layout_spec + palette_spec (never GEMINI_API_KEY image API).
    return PillowDynamicCarouselBackend(job=job)


def run_watchtower_once(
    queue_root: Path = DEFAULT_QUEUE_ROOT,
    history_path: Path = Path("data/published_history.json"),
    state_path: Path = DEFAULT_WATCHTOWER_STATE,
    target_date_str: str | None = None,
    image_backend: GeminiImageBackend | None = None,
    review_backend: PrePublishReviewBackend | None = None,
    linkedin_access_token: str | None = None,
    skills_dir: Path | None = Path(".agents/skills"),
    max_daily_images: int = DEFAULT_MAX_DAILY_IMAGES,
    verify_links: bool = True,
    dry_run: bool = False,
    offline: bool = False,
    force: bool = False,
    ac_only: bool = True,
    min_battery_percent: int = 15,
    power_status: PowerStatus | None = None,
    skip_visual_review: bool = False,
    max_review_retries: int = 1,
    telegram_client: object | None = None,
    design_system_root: Path = Path("design_system"),
) -> WatchtowerOutcome:
    """Process one pending queued bundle locally, honoring Telegram Co-Pilot gates, battery, and image quota."""
    date_ist = target_date_str or today_ist().isoformat()

    history = load_publish_history(history_path)
    if not force and any(rec.date_ist == date_ist for rec in history):
        return WatchtowerOutcome(
            date_ist=date_ist,
            action="already_done",
            message=f"IST date {date_ist} already published in {history_path}.",
        )

    from carousel_engine.telegram import (
        TelegramClient,
        TelegramConfig,
        is_automation_paused,
        process_telegram_updates,
    )

    effective_tg = telegram_client
    if effective_tg is None and not offline:
        tg_cfg = TelegramConfig.from_env()
        effective_tg = TelegramClient(tg_cfg) if tg_cfg is not None else None
    if effective_tg is not None:
        try:
            process_telegram_updates(
                client=effective_tg,  # type: ignore[arg-type]
                queue_root=queue_root,
                design_system_root=design_system_root,
            )
        except Exception:
            pass

    if is_automation_paused():
        return WatchtowerOutcome(
            date_ist=date_ist,
            action="paused_telegram",
            message="Automation paused via Telegram /pause command.",
        )

    pwr = power_status or get_windows_power_status()
    if ac_only and (not pwr.ac_online or pwr.battery_percent < 20):
        return WatchtowerOutcome(
            date_ist=date_ist,
            action="paused_battery",
            message=f"Paused on battery ({pwr.battery_percent}%) to protect battery life.",
        )
    if not ac_only and not pwr.ac_online and pwr.battery_percent < min_battery_percent:
        return WatchtowerOutcome(
            date_ist=date_ist,
            action="paused_battery",
            message=f"Critical battery ({pwr.battery_percent}% < {min_battery_percent}%); skipping run safely.",
        )

    day_q = queue_root / date_ist
    bundle_file = day_q / "bundle.json"
    if not bundle_file.exists():
        return WatchtowerOutcome(
            date_ist=date_ist,
            action="no_bundle",
            message=f"No queued bundle found at {bundle_file}.",
        )

    bundle = DailyPrepBundle.model_validate_json(bundle_file.read_text(encoding="utf-8"))
    if bundle.status == "published" and not force:
        return WatchtowerOutcome(
            date_ist=date_ist,
            action="already_done",
            post_urn=bundle.post_urn,
            comment_urn=bundle.comment_urn,
            message=f"Bundle {bundle_file} already marked published.",
        )
    if bundle.status == "skipped" or bundle.approval_status == "skipped":
        return WatchtowerOutcome(
            date_ist=date_ist,
            action="skipped",
            message=f"Bundle {date_ist} skipped via Telegram Co-Pilot.",
        )
    if not dry_run and bundle.approval_status == "pending":
        return WatchtowerOutcome(
            date_ist=date_ist,
            action="awaiting_approval",
            message=f"Bundle {date_ist} is awaiting Telegram Co-Pilot approval before posting.",
        )

    draft = LinkedInPostDraft.model_validate_json((day_q / "draft.json").read_text(encoding="utf-8"))
    raw_job = FluxCarouselJob.model_validate_json((day_q / "flux_job.json").read_text(encoding="utf-8"))
    # Rebind paths relative to the local queue directory across cloud -> Windows sync.
    local_layout = day_q / "layout_ref.png"
    local_palette = day_q / "palette_ref.jpg"
    job = raw_job.model_copy(
        update={
            "layout_ref_path": local_layout if local_layout.exists() else raw_job.layout_ref_path,
            "palette_ref_path": local_palette if local_palette.exists() else raw_job.palette_ref_path,
        }
    )

    expected = max(1, min(bundle.expected_slides, max_daily_images))
    is_carousel = expected > 1
    rendered_dir = day_q / "rendered"

    already_rendered_slides = [
        rendered_dir / f"slide_{i:02d}.png"
        for i in range(1, expected + 1)
        if (rendered_dir / f"slide_{i:02d}.png").exists()
    ]
    needs_generation = len(already_rendered_slides) < expected or (is_carousel and not (rendered_dir / "carousel.pdf").exists())

    images_count = 0
    if needs_generation:
        _, used_today = _load_daily_image_count(state_path, date_ist)
        if used_today + expected > max_daily_images:
            raise WatchtowerQuotaError(
                f"Daily image cap exceeded for {date_ist}: used={used_today}, needed={expected}, max={max_daily_images}."
            )
        backend = image_backend or _resolve_local_image_backend(job, offline=offline, dry_run=dry_run)
        resolved_skills = skills_dir if (skills_dir and skills_dir.exists()) else None
        slide_paths, pdf_path = generate_gemini_carousel(
            job=job,
            out_dir=rendered_dir,
            backend=backend,
            model=DEFAULT_GEMINI_IMAGE_MODEL,
            skills_dir=resolved_skills,
            max_slides=expected,
        )
        images_count = len(slide_paths)
        _increment_daily_image_count(state_path, date_ist, images_count)
    else:
        slide_paths = already_rendered_slides
        pdf_path = rendered_dir / "carousel.pdf"

    draft = draft.model_copy(
        update={
            "pdf_path": pdf_path if is_carousel else None,
            "image_path": slide_paths[0] if not is_carousel else None,
        }
    )
    (day_q / "draft.json").write_text(draft.model_dump_json(indent=2), encoding="utf-8")

    verify_publish_readiness(
        draft=draft,
        history_path=history_path,
        verify_links=verify_links,
        force=force,
    )

    if not skip_visual_review:
        effective_review_backend = review_backend
        use_offline_review = offline or (dry_run and effective_review_backend is None and not resolve_review_api_key())
        review_report = review_before_publish(
            draft=draft,
            job=job,
            slides_dir=rendered_dir,
            out_dir=day_q,
            expected_slides=expected,
            backend=effective_review_backend,
            offline=use_offline_review,
            strict=False,
        )
        retry_num = 0
        while not review_report.approved and retry_num < max_review_retries:
            retry_num += 1
            failed_indices = [f.index for f in review_report.slide_findings if not f.passed]
            if not failed_indices:
                break
            _, used_today = _load_daily_image_count(state_path, date_ist)
            if used_today + len(failed_indices) > max_daily_images:
                break
            regen_backend = image_backend or _resolve_local_image_backend(job, offline=offline, dry_run=dry_run)
            resolved_skills = skills_dir if (skills_dir and skills_dir.exists()) else None
            regenerated = _regenerate_failed_slides(
                job=job,
                rendered_dir=rendered_dir,
                failed_indices=failed_indices,
                expected=expected,
                backend=regen_backend,
                skills_dir=resolved_skills,
                pdf_path=pdf_path,
            )
            images_count += regenerated
            _increment_daily_image_count(state_path, date_ist, regenerated)

            review_report = review_before_publish(
                draft=draft,
                job=job,
                slides_dir=rendered_dir,
                out_dir=day_q,
                expected_slides=expected,
                backend=effective_review_backend,
                offline=use_offline_review,
                strict=False,
            )

        if not review_report.approved:
            raise PrePublishReviewError(
                "Pre-Publish Reviewer Agent blocked publishing: "
                + "; ".join(review_report.blocking_issues or [review_report.summary or "Visual/copy QA rejected"])
            )

    if dry_run:
        updated = bundle.model_copy(update={"status": "rendered"})
        bundle_file.write_text(updated.model_dump_json(indent=2), encoding="utf-8")
        return WatchtowerOutcome(
            date_ist=date_ist,
            action="dry_run",
            images_generated=images_count,
            message=f"Dry run rendered ({images_count} images) and passed QA for {date_ist}.",
        )

    token = (linkedin_access_token or os.environ.get("LINKEDIN_ACCESS_TOKEN", "")).strip()
    if not token:
        raise RuntimeError("LINKEDIN_ACCESS_TOKEN is required to publish from Watchtower.")

    from datetime import datetime, timezone

    try:
        with LinkedInClient(access_token=token, poll_media_status=True) as client:
            result = client.publish_bundle(draft, dry_run=False)
        post_urn = result.post_urn or ""
        comment_urn = result.comment_urn
        asset_urn = result.asset_urn
    except LinkedInPartialPublishError as exc:
        post_urn = exc.post_urn
        comment_urn = None
        asset_urn = exc.asset_urn

    record_published_post(
        history_path,
        PublishRecord(
            date_ist=date_ist,
            slot_kind=draft.slot_kind,
            topic=draft.topic,
            post_urn=post_urn,
            comment_urn=comment_urn,
            source_urls=draft.source_urls,
            layout_ref_id=bundle.layout_ref_id,
            palette_ref_id=bundle.palette_ref_id,
            published_at_utc=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        ),
    )
    updated = bundle.model_copy(
        update={"status": "published", "post_urn": post_urn, "comment_urn": comment_urn}
    )
    bundle_file.write_text(updated.model_dump_json(indent=2), encoding="utf-8")
    write_queue_index(queue_root=queue_root, history_path=history_path)
    return WatchtowerOutcome(
        date_ist=date_ist,
        action="published",
        post_urn=post_urn,
        comment_urn=comment_urn,
        asset_urn=asset_urn,
        images_generated=images_count,
        message=f"Watchtower published {date_ist}: {post_urn}",
    )


def git_sync_pull(repo_dir: Path = Path(".")) -> None:
    """Pull queued bundles cleanly from origin without overwriting local working files."""
    subprocess.run(
        ["git", "-C", str(repo_dir), "pull", "--rebase", "--autostash"],
        check=False,
        capture_output=True,
        text=True,
    )


def _git_commit_and_push_paths(
    repo_dir: Path,
    paths_to_stage: list[Path],
    commit_message: str,
) -> bool:
    """Stage paths cleanly, pull --rebase --autostash, and push to origin."""
    repo_root = repo_dir.resolve()
    remote_check = subprocess.run(
        ["git", "-C", str(repo_root), "remote", "get-url", "origin"],
        check=False,
        capture_output=True,
        text=True,
    )
    if remote_check.returncode != 0 or not remote_check.stdout.strip():
        return False

    rel_paths: list[str] = []
    for p in paths_to_stage:
        p_abs = p.resolve()
        if not p_abs.exists():
            continue
        try:
            rel_paths.append(str(p_abs.relative_to(repo_root)))
        except ValueError:
            continue
    if not rel_paths:
        return False

    subprocess.run(
        ["git", "-C", str(repo_root), "add", *rel_paths],
        check=False,
        capture_output=True,
        text=True,
    )
    diff_proc = subprocess.run(
        ["git", "-C", str(repo_root), "diff", "--cached", "--quiet"],
        check=False,
    )
    if diff_proc.returncode == 0:
        return False

    subprocess.run(
        ["git", "-C", str(repo_root), "commit", "-m", commit_message],
        check=False,
        capture_output=True,
        text=True,
    )
    subprocess.run(
        ["git", "-C", str(repo_root), "pull", "--rebase", "--autostash"],
        check=False,
        capture_output=True,
        text=True,
    )
    push_proc = subprocess.run(
        ["git", "-C", str(repo_root), "push"],
        check=False,
        capture_output=True,
        text=True,
    )
    return push_proc.returncode == 0


def git_sync_push_state(
    repo_dir: Path = Path("."),
    date_ist: str | None = None,
    history_path: Path = Path("data/published_history.json"),
    queue_root: Path = DEFAULT_QUEUE_ROOT,
) -> bool:
    """Commit and push updated publish ledger / bundle state back to origin so Cloud cron skips duplicate runs."""
    paths: list[Path] = [history_path, queue_root / "INDEX.md", queue_root / "queue_index.json"]
    if date_ist:
        paths.extend([queue_root / date_ist / "bundle.json", queue_root / date_ist / "draft.json"])
    msg_date = date_ist or today_ist().isoformat()
    return _git_commit_and_push_paths(
        repo_dir=repo_dir,
        paths_to_stage=paths,
        commit_message=f"chore(watchtower): sync published state {msg_date} [skip ci]",
    )


def git_sync_push_queue(
    repo_dir: Path = Path("."),
    queue_root: Path = DEFAULT_QUEUE_ROOT,
    history_path: Path = Path("data/published_history.json"),
    label: str = "batch-prepare",
) -> bool:
    """Commit and push pre-generated organized queue bundles + index to GitHub."""
    return _git_commit_and_push_paths(
        repo_dir=repo_dir,
        paths_to_stage=[queue_root, history_path],
        commit_message=f"chore(queue): {label} pre-rendered LinkedIn queue [skip ci]",
    )


def prepare_ahead_queue(
    days: int = 2,
    start_date_str: str | None = None,
    include_today: bool = False,
    queue_root: Path = DEFAULT_QUEUE_ROOT,
    schedule_path: Path = Path("config/linkedin_schedule.yaml"),
    curriculum_path: Path = Path("config/curriculum.yaml"),
    brand_profile_path: Path = Path("config/brand_profile.md"),
    voice_path: Path = Path("config/voice.md"),
    brand_config_path: Path = Path("config/brand.yaml"),
    history_path: Path = Path("data/published_history.json"),
    trends: list[TrendCandidate] | None = None,
    image_backend: GeminiImageBackend | None = None,
    review_backend: PrePublishReviewBackend | None = None,
    skills_dir: Path | None = Path(".agents/skills"),
    max_daily_images: int = DEFAULT_MAX_DAILY_IMAGES,
    dynamic_pinterest: bool = False,
    use_curated_design_system: bool = True,
    require_antigravity: bool = True,
    push_to_git: bool = False,
    repo_dir: Path = Path("."),
    offline: bool = False,
    force: bool = False,
    max_review_retries: int = 1,
) -> BatchPrepOutcome:
    """Prepare + image-generate + QA-review + organize `queue/YYYY-MM-DD/` for upcoming days before they run."""
    from datetime import date as date_cls, timedelta

    base_day = date_cls.fromisoformat(start_date_str) if start_date_str else (
        today_ist() if include_today else (today_ist() + timedelta(days=1))
    )
    history = load_publish_history(history_path)
    published_dates = {rec.date_ist for rec in history}

    resolved_trends = trends
    if resolved_trends is None and not offline:
        try:
            from carousel_engine.trends.sources import fetch_all_trends
            from carousel_engine.trends.vetter import vet_and_rank_trends

            used_urls = {url.rstrip("/") for rec in history for url in rec.source_urls if url.strip()}
            q_urls, _ = collect_queue_used_history(queue_root=queue_root)
            resolved_trends = vet_and_rank_trends(
                fetch_all_trends(),
                seen_urls=used_urls | q_urls,
                verify_links=True,
            )
        except Exception:
            resolved_trends = []

    prepared_dates: list[str] = []
    rendered_dates: list[str] = []
    skipped_dates: list[str] = []
    waiting_dates: list[str] = []
    deferred_dates: list[str] = []

    for offset in range(max(days, 1)):
        target_date = base_day + timedelta(days=offset)
        date_ist = target_date.isoformat()
        day_q = queue_root / date_ist
        bfile = day_q / "bundle.json"

        if not force and date_ist in published_dates:
            skipped_dates.append(date_ist)
            continue
        if not force and bfile.exists():
            try:
                existing_b = DailyPrepBundle.model_validate_json(bfile.read_text(encoding="utf-8"))
                if existing_b.status == "published":
                    skipped_dates.append(date_ist)
                    continue
            except Exception:
                pass

        if (
            not force
            and bfile.exists()
            and (day_q / "draft.json").exists()
            and (day_q / "flux_job.json").exists()
        ):
            bundle = DailyPrepBundle.model_validate_json(bfile.read_text(encoding="utf-8"))
        else:
            bundle = prepare_daily_bundle(
                target_date_str=date_ist,
                queue_root=queue_root,
                schedule_path=schedule_path,
                curriculum_path=curriculum_path,
                brand_profile_path=brand_profile_path,
                voice_path=voice_path,
                brand_config_path=brand_config_path,
                history_path=history_path,
                trends=resolved_trends or [],
                skills_dir=skills_dir,
                offline=offline,
                dynamic_pinterest=dynamic_pinterest,
                use_curated_design_system=use_curated_design_system,
                force=force,
            )
            prepared_dates.append(date_ist)

        review_file = day_q / "review_report.json"
        review_ok = False
        if review_file.exists():
            try:
                review_ok = bool(json.loads(review_file.read_text(encoding="utf-8")).get("approved"))
            except Exception:
                review_ok = False

        if not force and is_bundle_rendered_complete(day_q, bundle, max_daily_images) and review_ok:
            skipped_dates.append(date_ist)
            continue

        if require_antigravity and not offline and image_backend is None and not has_antigravity_session():
            waiting_dates.append(date_ist)
            continue

        draft = LinkedInPostDraft.model_validate_json((day_q / "draft.json").read_text(encoding="utf-8"))
        raw_job = FluxCarouselJob.model_validate_json((day_q / "flux_job.json").read_text(encoding="utf-8"))
        local_layout = day_q / "layout_ref.png"
        local_palette = day_q / "palette_ref.jpg"
        job = raw_job.model_copy(
            update={
                "layout_ref_path": local_layout if local_layout.exists() else raw_job.layout_ref_path,
                "palette_ref_path": local_palette if local_palette.exists() else raw_job.palette_ref_path,
            }
        )
        expected = max(1, min(bundle.expected_slides, max_daily_images))
        is_carousel = expected > 1
        rendered_dir = day_q / "rendered"

        backend = image_backend or _resolve_local_image_backend(job, offline=offline, dry_run=False)
        resolved_skills = skills_dir if (skills_dir and skills_dir.exists()) else None
        try:
            if not force and is_bundle_rendered_complete(day_q, bundle, max_daily_images):
                slide_paths = [rendered_dir / f"slide_{i:02d}.png" for i in range(1, expected + 1)]
                pdf_path = rendered_dir / "carousel.pdf"
            else:
                slide_paths, pdf_path = generate_gemini_carousel(
                    job=job,
                    out_dir=rendered_dir,
                    backend=backend,
                    model=DEFAULT_GEMINI_IMAGE_MODEL,
                    skills_dir=resolved_skills,
                    max_slides=expected,
                    skip_existing=not force,
                )

            draft = draft.model_copy(
                update={
                    "pdf_path": pdf_path if is_carousel else None,
                    "image_path": slide_paths[0] if not is_carousel else None,
                }
            )
            (day_q / "draft.json").write_text(draft.model_dump_json(indent=2), encoding="utf-8")

            verify_publish_readiness(
                draft=draft,
                history_path=history_path,
                verify_links=not offline,
                force=force,
            )
            use_offline_review = offline or (review_backend is None and not resolve_review_api_key())
            review_report = review_before_publish(
                draft=draft,
                job=job,
                slides_dir=rendered_dir,
                out_dir=day_q,
                expected_slides=expected,
                brand_profile_path=brand_profile_path,
                voice_path=voice_path,
                backend=review_backend,
                offline=use_offline_review,
                strict=False,
            )
            retry_num = 0
            while not review_report.approved and retry_num < max_review_retries:
                retry_num += 1
                failed_indices = [f.index for f in review_report.slide_findings if not f.passed]
                if not failed_indices:
                    break
                _regenerate_failed_slides(
                    job=job,
                    rendered_dir=rendered_dir,
                    failed_indices=failed_indices,
                    expected=expected,
                    backend=backend,
                    skills_dir=resolved_skills,
                    pdf_path=pdf_path,
                )
                review_report = review_before_publish(
                    draft=draft,
                    job=job,
                    slides_dir=rendered_dir,
                    out_dir=day_q,
                    expected_slides=expected,
                    brand_profile_path=brand_profile_path,
                    voice_path=voice_path,
                    backend=review_backend,
                    offline=use_offline_review,
                    strict=False,
                )
            if not review_report.approved:
                raise PrePublishReviewError(
                    f"Batch pre-render QA blocked {date_ist}: "
                    + "; ".join(review_report.blocking_issues or [review_report.summary or "QA rejected"])
                )
        except (GeminiImageError, WatchtowerQuotaError, PrePublishReviewError):
            deferred_dates.append(date_ist)
            continue

        updated = bundle.model_copy(update={"status": "rendered"})
        bfile.write_text(updated.model_dump_json(indent=2), encoding="utf-8")
        rendered_dates.append(date_ist)

    index_path = write_queue_index(queue_root=queue_root, history_path=history_path)
    pushed = False
    if push_to_git and (rendered_dates or prepared_dates or deferred_dates):
        pushed = git_sync_push_queue(
            repo_dir=repo_dir,
            queue_root=queue_root,
            history_path=history_path,
            label=",".join(rendered_dates or prepared_dates or deferred_dates),
        )

    return BatchPrepOutcome(
        prepared_dates=prepared_dates,
        rendered_dates=rendered_dates,
        skipped_dates=skipped_dates,
        waiting_antigravity_dates=waiting_dates,
        deferred_dates=deferred_dates,
        pushed_to_git=pushed,
        index_path=index_path,
        message=(
            f"Rendered={rendered_dates}, Skipped={skipped_dates}, "
            f"WaitingAntigravity={waiting_dates}, Deferred={deferred_dates}, Pushed={pushed}"
        ),
    )


def _set_windows_keep_awake(active: bool) -> None:
    """Request Windows to stay awake during unattended Watchtower execution (releases before hibernate)."""
    if sys.platform != "win32":
        return
    try:
        flags = 0x80000001 if active else 0x80000000  # ES_CONTINUOUS | ES_SYSTEM_REQUIRED
        ctypes.windll.kernel32.SetThreadExecutionState(flags)
    except Exception:
        pass


def run_watchtower_bounded_window(
    watch_window_minutes: int = 15,
    poll_interval_seconds: int = 60,
    do_git_pull: bool = True,
    do_git_push: bool = True,
    wait_for_wifi: bool = True,
    wifi_timeout_seconds: int = 90,
    wifi_profile: str | None = None,
    power_after: PowerAction = "none",
    repo_dir: Path = Path("."),
    wifi_fn: Callable[..., WifiStatus] = ensure_wifi_connected,
    pull_fn: Callable[[Path], None] = git_sync_pull,
    push_fn: Callable[..., bool] = git_sync_push_state,
    sleep_fn: Callable[[float], None] = time.sleep,
    power_fn: Callable[[PowerAction, int], bool] = trigger_windows_power_action,
    monotonic_fn: Callable[[], float] = time.monotonic,
    user_idle_seconds_fn: Callable[[], float | None] | None = None,
    active_user_idle_threshold_seconds: float = 120.0,
    **once_kwargs,
) -> WatchtowerOutcome:
    """Wake-ready bounded Watchtower: connects saved Wi-Fi, watches GitHub queue up to N min, publishes, then safely sleeps/hibernates only on clean non-interactive runs."""
    offline = bool(once_kwargs.get("offline", False))
    dry_run = bool(once_kwargs.get("dry_run", False))
    date_str: str | None = once_kwargs.get("target_date_str")
    date_ist = date_str or today_ist().isoformat()

    completed_cleanly = False
    if not dry_run and not offline:
        _set_windows_keep_awake(True)
    try:
        if wait_for_wifi and not offline:
            wifi_fn(
                timeout_seconds=wifi_timeout_seconds,
                profile_name=wifi_profile,
                sleep_fn=sleep_fn,
            )

        deadline = monotonic_fn() + max(watch_window_minutes, 0) * 60.0
        last_outcome: WatchtowerOutcome | None = None
        while True:
            if do_git_pull and not offline:
                pull_fn(repo_dir)

            outcome = run_watchtower_once(**once_kwargs)
            last_outcome = outcome

            if outcome.action == "published":
                if do_git_push and not offline:
                    push_fn(
                        repo_dir=repo_dir,
                        date_ist=outcome.date_ist,
                        history_path=once_kwargs.get("history_path", Path("data/published_history.json")),
                        queue_root=once_kwargs.get("queue_root", DEFAULT_QUEUE_ROOT),
                    )
                completed_cleanly = True
                return outcome

            if outcome.action in {"dry_run", "already_done", "paused_battery"}:
                completed_cleanly = True
                return outcome

            if watch_window_minutes <= 0:
                completed_cleanly = True
                return outcome

            remaining = deadline - monotonic_fn()
            if remaining <= 0:
                completed_cleanly = True
                return WatchtowerOutcome(
                    date_ist=last_outcome.date_ist if last_outcome else date_ist,
                    action="window_expired",
                    message=(
                        f"Watched GitHub queue for {watch_window_minutes}m without a pending bundle; "
                        f"power action `{power_after}` may run if machine is unattended."
                    ),
                )
            sleep_fn(min(float(max(poll_interval_seconds, 1)), remaining))
    finally:
        if not dry_run and not offline:
            _set_windows_keep_awake(False)
        if completed_cleanly and power_after != "none" and not dry_run:
            idle_reader = user_idle_seconds_fn or get_windows_user_idle_seconds
            idle_sec = idle_reader()
            if idle_sec is None or idle_sec >= active_user_idle_threshold_seconds:
                power_fn(power_after, 5)


def run_watchtower_loop(
    interval_seconds: int = 900,
    max_ticks: int | None = None,
    do_git_pull: bool = True,
    **once_kwargs,
) -> None:
    """Zero-CPU adaptive sleep loop respecting AC power and daily quotas."""
    tick = 0
    while max_ticks is None or tick < max_ticks:
        tick += 1
        if do_git_pull:
            git_sync_pull()
        outcome = run_watchtower_once(**once_kwargs)
        if outcome.action in {"published", "already_done", "paused_battery"}:
            time.sleep(interval_seconds)
            continue
        time.sleep(interval_seconds)


def enable_windows_wake_timers_commands() -> list[list[str]]:
    """Build `powercfg` commands allowing Task Scheduler WakeToRun timers on AC and battery across all power schemes."""
    all_schemes_ps = (
        "powercfg /list | ForEach-Object { "
        "if ($_ -match '([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})') { "
        "$g = $matches[1]; powercfg /SETACVALUEINDEX $g SUB_SLEEP RTCWAKE 1; powercfg /SETDCVALUEINDEX $g SUB_SLEEP RTCWAKE 1 "
        "} }; powercfg /SETACTIVE SCHEME_CURRENT"
    )
    return [
        ["powercfg", "/SETACVALUEINDEX", "SCHEME_CURRENT", "SUB_SLEEP", "RTCWAKE", "1"],
        ["powercfg", "/SETDCVALUEINDEX", "SCHEME_CURRENT", "SUB_SLEEP", "RTCWAKE", "1"],
        ["powercfg", "/SETACTIVE", "SCHEME_CURRENT"],
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", all_schemes_ps],
    ]


def build_windows_schtasks_commands(
    repo_dir: Path,
    uv_bin: str = "uv",
    times: tuple[str, ...] = ("08:45", "09:05"),
    watch_window_minutes: int = 15,
    poll_interval_seconds: int = 60,
    power_after: PowerAction = "hibernate",
    allow_on_battery: bool = True,
) -> list[list[str]]:
    """Build fallback Windows Task Scheduler `schtasks` commands with bounded 15m wake window."""
    repo_str = str(repo_dir.resolve())
    uv_quoted = f'"{uv_bin}"' if (" " in uv_bin or "\\" in uv_bin or "/" in uv_bin) else uv_bin
    battery_flag = " --allow-on-battery" if allow_on_battery else ""
    tr_cmd = (
        f'cmd /c "cd /d {repo_str} && {uv_quoted} run carousel-engine watchtower-run '
        f'--once --watch-window-minutes {watch_window_minutes} --poll-interval {poll_interval_seconds} '
        f'--power-after {power_after}{battery_flag}"'
    )
    cmds: list[list[str]] = []
    for idx, hhmm in enumerate(times, start=1):
        cmds.append(
            [
                "schtasks",
                "/Create",
                "/F",
                "/SC",
                "DAILY",
                "/ST",
                hhmm,
                "/TN",
                f"LinkedInAutopostWatchtower_{idx}",
                "/TR",
                tr_cmd,
            ]
        )
    return cmds


def build_windows_powershell_task_commands(
    repo_dir: Path,
    uv_bin: str = "uv",
    times: tuple[str, ...] = ("08:45",),
    watch_window_minutes: int = 15,
    poll_interval_seconds: int = 60,
    power_after: PowerAction = "hibernate",
    allow_on_battery: bool = True,
) -> list[list[str]]:
    """Build PowerShell `Register-ScheduledTask` commands: hidden logged execution, WakeToRun, NO catch-up ambush."""
    repo_str = str(repo_dir.resolve()).replace("'", "''")
    uv_escaped = str(uv_bin).replace("'", "''")
    battery_flag = " --allow-on-battery" if allow_on_battery else ""
    hidden_runner = (
        f"Set-Location '{repo_str}'; "
        "New-Item -ItemType Directory -Force -Path 'logs' | Out-Null; "
        "Add-Content -Path 'logs\\watchtower.log' -Value ('=== Watchtower ' + (Get-Date -Format 'o') + ' ==='); "
        f"& '{uv_escaped}' run carousel-engine watchtower-run "
        f"--once --watch-window-minutes {watch_window_minutes} --poll-interval {poll_interval_seconds} "
        f"--power-after {power_after}{battery_flag} *>> 'logs\\watchtower.log'"
    )
    hidden_arg = f'-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -Command "{hidden_runner}"'
    hidden_arg_ps = hidden_arg.replace("'", "''")
    exec_limit_mins = max(watch_window_minutes + 2, 16)

    cmds: list[list[str]] = []
    for idx, hhmm in enumerate(times, start=1):
        task_name = f"LinkedInAutopostWatchtower_{idx}"
        ps_script = (
            f"$action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument '{hidden_arg_ps}'; "
            f"$trigger = New-ScheduledTaskTrigger -Daily -At '{hhmm}'; "
            "$settings = New-ScheduledTaskSettingsSet "
            "-WakeToRun "
            "-AllowStartIfOnBatteries "
            "-DontStopIfGoingOnBatteries "
            f"-ExecutionTimeLimit (New-TimeSpan -Minutes {exec_limit_mins}) "
            "-MultipleInstances IgnoreNew; "
            f"Register-ScheduledTask -TaskName '{task_name}' -Action $action -Trigger $trigger -Settings $settings -Force"
        )
        cmds.append(
            [
                "powershell",
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-Command",
                ps_script,
            ]
        )
    return cmds


def diagnose_windows_wake_readiness(task_name: str = "LinkedInAutopostWatchtower_1") -> dict[str, object]:
    """Read-only diagnostic checking Task Scheduler wake state, Hibernate/S0 support, and AC-vs-DC BIOS risk."""
    if sys.platform != "win32":
        return {"platform": sys.platform, "ready": True, "notes": ["Non-Windows host; Task Scheduler checks skipped."]}

    pwr = get_windows_power_status()
    sched = subprocess.run(
        ["powershell", "-NoProfile", "-Command", f"$t=Get-ScheduledTask -TaskName '{task_name}' -ErrorAction SilentlyContinue; if ($t) {{ $i=$t|Get-ScheduledTaskInfo; [pscustomobject]@{{State=[string]$t.State; WakeToRun=$t.Settings.WakeToRun; StartWhenAvailable=$t.Settings.StartWhenAvailable; Execute=$t.Actions[0].Execute; NextRunTime=[string]$i.NextRunTime; MissedRuns=$i.NumberOfMissedRuns}} | ConvertTo-Json -Compress }}"],
        capture_output=True,
        text=True,
        check=False,
    )
    pcfg = subprocess.run(["powercfg", "/a"], capture_output=True, text=True, check=False)
    rtcwake = subprocess.run(
        ["powercfg", "/qh", "SCHEME_CURRENT", "SUB_SLEEP", "RTCWAKE"],
        capture_output=True,
        text=True,
        check=False,
    )
    sleep_caps = pcfg.stdout or ""
    modern_standby_only = "Standby (S0 Low Power Idle)" in sleep_caps and "The system firmware does not support this standby state" in sleep_caps
    notes: list[str] = []
    if modern_standby_only and not pwr.ac_online:
        notes.append(
            "Modern Standby (S0, classic S3 disabled) detected on DC battery: many OEM firmwares suppress RTC Hibernate wake when unplugged. Plug AC in overnight for guaranteed hardware wake."
        )
    return {
        "platform": sys.platform,
        "ac_online": pwr.ac_online,
        "battery_percent": pwr.battery_percent,
        "hibernate_available": "Hibernate" in sleep_caps,
        "modern_standby_only": modern_standby_only,
        "rtcwake_enabled": rtcwake.stdout.count("0x00000001") >= 2,
        "task_info_raw": sched.stdout.strip(),
        "notes": notes,
    }
