# Twitter / X → GIF & Video Downloader

A lightweight Windows desktop GUI app (Python + CustomTkinter) for downloading **GIFs, images, and videos** from X / Twitter — saving videos either as **`.gif`** or as **original `.mp4` video files (with audio)** — with optional GIF compression and a standalone local-file compression mode.

## Features

- **Bulk X / Twitter Download** — paste one or dozens of post links at once (separated by newlines, spaces, commas, or mixed text); links are automatically extracted and deduplicated.
- **GIF or MP4 Output for Videos** — choose whether X/Twitter videos are converted to `.gif` or saved directly as `.mp4` video files (preserving original resolution and audio), while Twitter GIFs and photos are saved as `.gif`.
- **Local Files Mode** — compress or convert local `.gif`, `.mp4`, `.mov`, `.webm`, `.png`, `.jpg`, and `.webp` files directly to `.gif` without needing a link.
- **Compression Presets** — optional GIF compression powered by FFmpeg two-pass palette generation (`Light`, `Medium`, `Strong`) plus a `High Quality` mode.
- **Optional Video Duration Limit** — cap how many seconds of long videos are saved (applies to both GIF conversion and MP4 trimming).

## Requirements

- **Python 3.10+**
- **FFmpeg** available in `PATH` (e.g., via `winget install Gyan.FFmpeg`)

## Setup

```powershell
git clone git@github.com:Gruskas/twitter-downloader.git
cd twitter-downloader
python -m venv .venv
.\.venv\Scripts\pip.exe install -r requirements.txt
```

## Usage

Double-click **`run.bat`** or run:

```powershell
.\.venv\Scripts\python.exe app.py
```

1. **Download from X / Twitter tab**: paste one or more links, choose an output folder (defaults to `downloads/`), choose **Save X videos as: `GIF` or `MP4 (video)`**, optionally toggle **Compress GIFs**, and click **Download & Save as GIF** (or **Download Media (MP4 / GIF)**).
2. **Local Files tab**: click **Add Files...** to load local GIFs, images, or videos, pick a compression preset, and click **Compress & Save as GIF**.

## Compression Presets

| Preset | FPS | Max Width | Colors | Dithering |
| :--- | :---: | :---: | :---: | :--- |
| **High Quality** (off) | 20 | 720 px | 256 | `sierra2_4a` |
| **Light** | 15 | 540 px | 128 | `bayer` |
| **Medium** | 12 | 420 px | 96 | `bayer` |
| **Strong** | 10 | 320 px | 64 | `bayer` |

## Packaging (Portable & Windows Installer)

You can package the app as a standalone **Portable `.exe`** (single executable) and/or a **Windows Installer (`Setup.exe`)** with FFmpeg bundled inside:

1. **Install build dependencies** (adds PyInstaller):

   ```powershell
   .\.venv\Scripts\pip.exe install -r requirements-build.txt
   ```

2. **Install Inno Setup 6** (only needed for the Windows installer):

   ```powershell
   winget install JRSoftware.InnoSetup
   ```

3. **Run the build script**:

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\build.ps1
   ```

   Build outputs are written to `dist/`:
   - `dist\TwitterDownloader-Portable.exe` — single-file portable executable (saves outputs to `downloads\` next to the `.exe`).
   - `dist\TwitterDownloader-Setup.exe` — Windows installer with Start Menu / optional Desktop shortcuts and uninstaller (defaults output folder to `%USERPROFILE%\Downloads\TwitterDownloader`).

   Optional flags for `build.ps1`:
   - `-Mode portable` or `-Mode installer` — build only one target (`all` by default).
   - `-FfmpegPath "C:\path\to\ffmpeg.exe"` — specify a custom `ffmpeg.exe` to bundle.
   - `-SkipFfmpeg` — omit `ffmpeg.exe` from the package for a smaller file (requires FFmpeg installed in system `PATH`).

## Auto-Updates (GitHub Releases)

The app checks `https://api.github.com/repos/Gruskas/twitter-downloader/releases/latest` at startup (and via the **Check updates** button) against `APP_VERSION` in `version.py`:

- **Installed build** downloads `TwitterDownloader-Setup.exe`, runs it silently (`/SILENT`), and restarts the app.
- **Portable build** downloads `TwitterDownloader-Portable.exe`, swaps the executable after closing, and restarts.
- **Source run** opens the GitHub Release page in your browser.

To publish a new release automatically via GitHub Actions (`.github/workflows/release.yml`), push a version tag:

```powershell
git tag v1.0.1
git push origin v1.0.1
```

## Project Structure

- `app.py` — CustomTkinter GUI application
- `downloader.py` — X / Twitter URL parser and media downloader (FxTwitter API + `yt-dlp` fallback)
- `converter.py` — Image/video/GIF conversion, MP4 trimming/saving, and compression (`Pillow` + `FFmpeg`)
- `updater.py` — GitHub Releases update checker, downloader, and self-updater
- `version.py` — Current `APP_VERSION` and `GITHUB_REPO`
- `run.bat` — Windows launcher (no console window)
- `build.ps1` — PowerShell build script for Portable `.exe` and Inno Setup installer
- `installer.iss` — Inno Setup 6 installer script
- `.github/workflows/release.yml` — Automated Windows release workflow on `v*` tags
- `requirements.txt` — Python runtime dependencies
- `requirements-build.txt` — Runtime + PyInstaller build dependencies
