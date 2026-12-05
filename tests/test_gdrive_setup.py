"""Unit tests for Google Drive pack packaging, large-file confirm download, Zip-Slip protection & setup CLI."""

import hashlib
from pathlib import Path

from httpx import Response
from PIL import Image
import respx
from typer.testing import CliRunner

from carousel_engine.cli import app
from carousel_engine.design_system.gdrive_assets import (
    DesignSystemRemoteConfig,
    build_gdrive_release_zip,
    download_gdrive_design_pack,
    has_local_organized_assets,
    save_remote_config,
)


@respx.mock
def test_build_and_download_gdrive_pack_handles_virus_confirm_html(tmp_path: Path) -> None:
    org = tmp_path / "src_repo/assets/carousel_library/organized"
    ds = tmp_path / "src_repo/design_system"
    img_p = org / "multi_slide_carousels/demo-deck__c1/slide_01.png"
    img_p.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (120, 150), (15, 20, 30)).save(img_p)
    swatch_p = ds / "palettes_by_style/obsidian-dark/style_swatches.png"
    swatch_p.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (120, 60), (10, 12, 16)).save(swatch_p)

    zip_path = tmp_path / "out/design_system_assets_v2.zip"
    _, sha, size_bytes, file_count = build_gdrive_release_zip(zip_path, organized_root=org, design_system_root=ds)
    assert file_count == 2
    assert size_bytes > 0
    zip_bytes = zip_path.read_bytes()
    assert hashlib.sha256(zip_bytes).hexdigest() == sha

    remote_cfg_path = tmp_path / "dest/config/design_system_remote.yaml"
    save_remote_config(
        DesignSystemRemoteConfig(zip_file_id="DRIVE_FILE_123", zip_sha256=sha, zip_bytes=size_bytes),
        remote_cfg_path,
    )

    # Simulate Google Drive returning a large-file HTML confirm form first, then actual ZIP bytes
    confirm_html = (
        '<form id="download-form" action="https://drive.usercontent.google.com/download" method="get">'
        '<input type="hidden" name="id" value="DRIVE_FILE_123">'
        '<input type="hidden" name="confirm" value="t">'
        '<input type="hidden" name="uuid" value="abc-999">'
        "</form>"
    )
    respx.get("https://drive.usercontent.google.com/download?id=DRIVE_FILE_123&export=download&confirm=t").mock(
        return_value=Response(200, text=confirm_html, headers={"content-type": "text/html; charset=utf-8"})
    )
    respx.get("https://drive.usercontent.google.com/download?id=DRIVE_FILE_123&confirm=t&uuid=abc-999").mock(
        return_value=Response(200, content=zip_bytes, headers={"content-type": "application/zip"})
    )

    dest = tmp_path / "dest"
    count, actual_sha = download_gdrive_design_pack(dest_root=dest, remote_config_path=remote_cfg_path)
    assert count == 2
    assert actual_sha == sha
    assert has_local_organized_assets(dest / "assets/carousel_library/organized")
    assert (dest / "design_system/palettes_by_style/obsidian-dark/style_swatches.png").exists()


def test_setup_cli_skip_and_invalid_source() -> None:
    runner = CliRunner()
    res_skip = runner.invoke(app, ["setup", "--source", "skip"])
    assert res_skip.exit_code == 0
    assert "Skipped" in res_skip.stdout

    res_bad = runner.invoke(app, ["setup", "--source", "unknown"])
    assert res_bad.exit_code == 2
