from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Literal

import requests

from version import APP_VERSION, GITHUB_REPO

RuntimeMode = Literal["source", "portable", "installed"]

GITHUB_API_LATEST = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
RELEASES_PAGE_URL = f"https://github.com/{GITHUB_REPO}/releases"
USER_AGENT = f"TwitterDownloader/{APP_VERSION}"

PORTABLE_ASSET_NAME = "TwitterDownloader-Portable.exe"
INSTALLER_ASSET_NAME = "TwitterDownloader-Setup.exe"


@dataclass(frozen=True)
class ReleaseInfo:
    version: str
    tag_name: str
    html_url: str
    notes: str
    portable_url: str | None
    installer_url: str | None


def is_installed_dir(exe_dir: Path) -> bool:
    """Return True if exe_dir looks like an installed application directory."""
    if (exe_dir / ".installed").is_file():
        return True
    exe_str = str(exe_dir).lower()
    for env_var in ("ProgramFiles", "ProgramFiles(x86)", "ProgramW6432"):
        pf = os.environ.get(env_var)
        if pf and exe_str.startswith(pf.lower()):
            return True
    return False


def get_runtime_mode() -> RuntimeMode:
    if not getattr(sys, "frozen", False):
        return "source"
    exe_dir = Path(sys.executable).resolve().parent
    return "installed" if is_installed_dir(exe_dir) else "portable"


def parse_version(raw: str) -> tuple[int, ...]:
    """Parse version/tag strings like 'v1.2.3' or '1.2.3' into numeric tuples."""
    cleaned = raw.strip().lstrip("vV")
    nums = [int(part) for part in re.findall(r"\d+", cleaned)]
    return tuple(nums) if nums else (0,)


def is_newer_version(latest: str, current: str = APP_VERSION) -> bool:
    latest_parts = parse_version(latest)
    current_parts = parse_version(current)
    max_len = max(len(latest_parts), len(current_parts))
    padded_latest = latest_parts + (0,) * (max_len - len(latest_parts))
    padded_current = current_parts + (0,) * (max_len - len(current_parts))
    return padded_latest > padded_current


def _pick_asset_url(assets: list[dict], expected_name: str, keyword: str) -> str | None:
    for asset in assets:
        if (asset.get("name") or "").lower() == expected_name.lower():
            return asset.get("browser_download_url")
    for asset in assets:
        name = (asset.get("name") or "").lower()
        if name.endswith(".exe") and keyword in name:
            return asset.get("browser_download_url")
    return None


def fetch_latest_release(timeout: int = 10) -> ReleaseInfo | None:
    """Fetch the latest GitHub release metadata. Returns None if no releases are published yet."""
    resp = requests.get(
        GITHUB_API_LATEST,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": USER_AGENT,
        },
        timeout=timeout,
    )
    if resp.status_code == 404:
        return None
    resp.raise_for_status()
    data = resp.json()

    tag_name = (data.get("tag_name") or "").strip()
    if not tag_name:
        return None

    assets = data.get("assets") or []
    return ReleaseInfo(
        version=tag_name.lstrip("vV"),
        tag_name=tag_name,
        html_url=data.get("html_url") or RELEASES_PAGE_URL,
        notes=(data.get("body") or "").strip(),
        portable_url=_pick_asset_url(assets, PORTABLE_ASSET_NAME, "portable"),
        installer_url=_pick_asset_url(assets, INSTALLER_ASSET_NAME, "setup"),
    )


def get_download_url_for_mode(release: ReleaseInfo, mode: RuntimeMode | None = None) -> str | None:
    active_mode = mode or get_runtime_mode()
    if active_mode == "installed":
        return release.installer_url
    if active_mode == "portable":
        return release.portable_url
    return None


def download_release_asset(
    url: str,
    dst_path: Path,
    progress_cb: Callable[[float], None] | None = None,
) -> Path:
    """Stream-download a release asset to dst_path."""
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_part = dst_path.with_suffix(dst_path.suffix + ".part")

    with requests.get(
        url,
        headers={"User-Agent": USER_AGENT},
        stream=True,
        timeout=60,
    ) as resp:
        resp.raise_for_status()
        total = int(resp.headers.get("content-length") or 0)
        downloaded = 0

        with open(tmp_part, "wb") as fh:
            for chunk in resp.iter_content(chunk_size=65536):
                if not chunk:
                    continue
                fh.write(chunk)
                downloaded += len(chunk)
                if progress_cb and total > 0:
                    progress_cb(min(1.0, downloaded / total))

    if progress_cb:
        progress_cb(1.0)
    tmp_part.replace(dst_path)
    return dst_path


def _launch_detached_batch(script_lines: list[str], script_name: str) -> None:
    script_path = Path(tempfile.gettempdir()) / script_name
    script_path.write_text("\r\n".join(script_lines) + "\r\n", encoding="utf-8")

    creationflags = 0
    if os.name == "nt":
        creationflags = (
            subprocess.CREATE_NEW_PROCESS_GROUP
            | subprocess.DETACHED_PROCESS
            | subprocess.CREATE_NO_WINDOW
        )

    subprocess.Popen(
        ["cmd.exe", "/c", str(script_path)],
        close_fds=True,
        creationflags=creationflags,
    )


def get_update_download_path(mode: RuntimeMode | None = None) -> Path:
    """Return a writable destination path for the downloaded update binary."""
    active_mode = mode or get_runtime_mode()
    if active_mode == "portable":
        current_exe = Path(sys.executable).resolve()
        candidate = current_exe.with_name(f"{current_exe.name}.new")
        try:
            candidate.parent.mkdir(parents=True, exist_ok=True)
            with open(candidate, "wb"):
                pass
            candidate.unlink(missing_ok=True)
            return candidate
        except OSError:
            pass
        return Path(tempfile.gettempdir()) / PORTABLE_ASSET_NAME
    return Path(tempfile.gettempdir()) / INSTALLER_ASSET_NAME


def apply_downloaded_update(downloaded_file: Path, mode: RuntimeMode | None = None) -> None:
    """Schedule replacement/installation of the downloaded update and return so the caller can exit."""
    active_mode = mode or get_runtime_mode()
    if os.name != "nt":
        raise RuntimeError("Automatic self-update is only supported on Windows builds.")

    current_exe = Path(sys.executable).resolve()

    if active_mode == "installed":
        script_lines = [
            "@echo off",
            "timeout /t 2 /nobreak >nul",
            f'start /wait "" "{downloaded_file}" /SILENT',
            f'del /f /q "{downloaded_file}" >nul 2>&1',
            f'if exist "{current_exe}" start "" "{current_exe}"',
            'del /f /q "%~f0" >nul 2>&1',
        ]
        _launch_detached_batch(script_lines, "twitter_downloader_install_update.bat")
        return

    if active_mode == "portable":
        script_lines = [
            "@echo off",
            "set /a tries=0",
            ":wait_loop",
            "set /a tries+=1",
            "if %tries% gtr 30 goto cleanup",
            "timeout /t 1 /nobreak >nul",
            f'move /y "{downloaded_file}" "{current_exe}" >nul 2>&1',
            "if errorlevel 1 goto wait_loop",
            f'start "" "{current_exe}"',
            ":cleanup",
            'del /f /q "%~f0" >nul 2>&1',
        ]
        _launch_detached_batch(script_lines, "twitter_downloader_portable_update.bat")
        return

    raise RuntimeError("Self-update is only supported in packaged portable or installed builds.")
