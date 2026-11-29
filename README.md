# Twitter / X → GIF Downloader & Compressor

A lightweight Windows desktop GUI app (Python + CustomTkinter) for downloading **GIFs, images, and videos** from X / Twitter and saving everything as `.gif`, with optional compression and a standalone local-file compression mode.

## Features

- **Bulk X / Twitter Download** — paste one or dozens of post links at once (separated by newlines, spaces, commas, or mixed text); links are automatically extracted and deduplicated.
- **All Media Saved as `.gif`** — downloads Twitter GIFs, photos, and videos (via FxTwitter API with `yt-dlp` fallback) and converts everything to `.gif`.
- **Local Files Mode** — compress or convert local `.gif`, `.mp4`, `.mov`, `.webm`, `.png`, `.jpg`, and `.webp` files directly without needing a link.
- **Compression Presets** — optional compression powered by FFmpeg two-pass palette generation (`Light`, `Medium`, `Strong`) plus a `High Quality` mode.
- **Optional Video Duration Limit** — cap how many seconds of long videos are converted to GIF.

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

1. **Download from X / Twitter tab**: paste one or more links, choose an output folder (defaults to `downloads/`), optionally toggle **Compress GIFs**, and click **Download & Save as GIF**.
2. **Local Files tab**: click **Add Files...** to load local GIFs, images, or videos, pick a compression preset, and click **Compress & Save as GIF**.

## Compression Presets

| Preset | FPS | Max Width | Colors | Dithering |
| :--- | :---: | :---: | :---: | :--- |
| **High Quality** (off) | 20 | 720 px | 256 | `sierra2_4a` |
| **Light** | 15 | 540 px | 128 | `bayer` |
| **Medium** | 12 | 420 px | 96 | `bayer` |
| **Strong** | 10 | 320 px | 64 | `bayer` |

## Project Structure

- `app.py` — CustomTkinter GUI application
- `downloader.py` — X / Twitter URL parser and media downloader (FxTwitter API + `yt-dlp` fallback)
- `converter.py` — Image/video/GIF conversion and compression (`Pillow` + `FFmpeg`)
- `run.bat` — Windows launcher (no console window)
- `requirements.txt` — Python dependencies
