from __future__ import annotations

import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from PIL import Image


@dataclass(frozen=True)
class CompressionPreset:
    name: str
    fps: int
    max_width: int
    max_colors: int
    dither: str
    bayer_scale: int | None
    description: str


HIGH_QUALITY_PRESET = CompressionPreset(
    name="High Quality",
    fps=20,
    max_width=720,
    max_colors=256,
    dither="sierra2_4a",
    bayer_scale=None,
    description="20 FPS · max 720px · 256 colors",
)

COMPRESSION_PRESETS: dict[str, CompressionPreset] = {
    "Light": CompressionPreset(
        name="Light",
        fps=15,
        max_width=540,
        max_colors=128,
        dither="bayer",
        bayer_scale=3,
        description="15 FPS · max 540px · 128 colors",
    ),
    "Medium": CompressionPreset(
        name="Medium",
        fps=12,
        max_width=420,
        max_colors=96,
        dither="bayer",
        bayer_scale=3,
        description="12 FPS · max 420px · 96 colors",
    ),
    "Strong": CompressionPreset(
        name="Strong",
        fps=10,
        max_width=320,
        max_colors=64,
        dither="bayer",
        bayer_scale=4,
        description="10 FPS · max 320px · 64 colors",
    ),
}


def find_ffmpeg() -> str:
    """Locate FFmpeg binary, checking bundled paths first before system PATH."""
    exe_name = "ffmpeg.exe" if os.name == "nt" else "ffmpeg"
    bundled_candidates: list[Path] = []

    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        bundled_candidates.append(Path(meipass) / exe_name)

    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        bundled_candidates.extend(
            [
                exe_dir / exe_name,
                exe_dir / "_internal" / exe_name,
                exe_dir / "bin" / exe_name,
            ]
        )
    else:
        app_dir = Path(__file__).resolve().parent
        bundled_candidates.extend([app_dir / exe_name, app_dir / "bin" / exe_name])

    for candidate in bundled_candidates:
        if candidate.is_file():
            return str(candidate)

    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg:
        return ffmpeg
    common_paths = [
        r"C:\Program Files\ffmpeg\bin\ffmpeg.exe",
        r"C:\ffmpeg\bin\ffmpeg.exe",
    ]
    for candidate in common_paths:
        if os.path.isfile(candidate):
            return candidate
    raise FileNotFoundError(
        "FFmpeg not found. Install FFmpeg and add it to PATH."
    )


def get_preset(compress: bool, preset_name: str) -> CompressionPreset:
    if not compress:
        return HIGH_QUALITY_PRESET
    return COMPRESSION_PRESETS.get(preset_name, COMPRESSION_PRESETS["Medium"])


def image_to_gif(
    src_path: Path,
    dst_path: Path,
    compress: bool = False,
    preset_name: str = "Medium",
) -> Path:
    preset = get_preset(compress, preset_name)
    dst_path.parent.mkdir(parents=True, exist_ok=True)

    with Image.open(src_path) as img:
        has_alpha = img.mode in ("RGBA", "LA") or (
            img.mode == "P" and "transparency" in img.info
        )

        if compress and img.width > preset.max_width:
            ratio = preset.max_width / img.width
            new_size = (preset.max_width, max(1, int(img.height * ratio)))
            img = img.resize(new_size, Image.Resampling.LANCZOS)

        if has_alpha:
            rgba = img.convert("RGBA")
            alpha = rgba.getchannel("A")
            rgb = rgba.convert("RGB")
            colors = max(2, preset.max_colors - 1)
            quantized = rgb.quantize(colors=colors, method=Image.Quantize.MEDIANCUT)
            mask = Image.eval(alpha, lambda a: 255 if a <= 128 else 0)
            quantized.paste(colors, mask)
            quantized.save(
                dst_path,
                format="GIF",
                optimize=True,
                transparency=colors,
                disposal=2,
            )
        else:
            rgb = img.convert("RGB")
            quantized = rgb.quantize(
                colors=preset.max_colors,
                method=Image.Quantize.MEDIANCUT,
            )
            quantized.save(dst_path, format="GIF", optimize=True)

    return dst_path


def video_to_gif(
    src_path: Path,
    dst_path: Path,
    compress: bool = False,
    preset_name: str = "Medium",
    max_duration: float | None = None,
) -> Path:
    ffmpeg = find_ffmpeg()
    preset = get_preset(compress, preset_name)
    dst_path.parent.mkdir(parents=True, exist_ok=True)

    dither_part = f"dither={preset.dither}"
    if preset.dither == "bayer" and preset.bayer_scale is not None:
        dither_part += f":bayer_scale={preset.bayer_scale}"

    filter_complex = (
        f"fps={preset.fps},"
        f"scale='min(iw,{preset.max_width})':-1:flags=lanczos,"
        f"split[s0][s1];"
        f"[s0]palettegen=max_colors={preset.max_colors}:stats_mode=diff[p];"
        f"[s1][p]paletteuse={dither_part}"
    )

    cmd = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error"]
    if max_duration is not None and max_duration > 0:
        cmd.extend(["-t", str(max_duration)])
    cmd.extend(
        [
            "-i",
            str(src_path),
            "-vf",
            filter_complex,
            "-loop",
            "0",
            str(dst_path),
        ]
    )

    creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    result = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        creationflags=creationflags,
    )
    if result.returncode != 0:
        err = (result.stderr or "").strip()
        raise RuntimeError(f"FFmpeg error while converting to GIF: {err or 'unknown error'}")

    return dst_path


VIDEO_EXTENSIONS = {".mp4", ".mov", ".webm", ".mkv", ".avi", ".m4v"}
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tiff", ".tif", ".gif"}


def detect_local_media_type(path: Path) -> str:
    ext = path.suffix.lower()
    if ext in VIDEO_EXTENSIONS:
        return "video"
    if ext in {".gif", ".webp"}:
        try:
            with Image.open(path) as img:
                if getattr(img, "n_frames", 1) > 1:
                    return "gif"
        except Exception:
            return "gif"
    if ext in IMAGE_EXTENSIONS:
        return "photo"
    return "video"


def convert_to_gif(
    src_path: Path,
    dst_path: Path,
    media_type: str,
    compress: bool = False,
    preset_name: str = "Medium",
    max_duration: float | None = None,
) -> Path:
    if media_type == "photo":
        return image_to_gif(src_path, dst_path, compress=compress, preset_name=preset_name)
    return video_to_gif(
        src_path,
        dst_path,
        compress=compress,
        preset_name=preset_name,
        max_duration=max_duration,
    )


def save_video_as_mp4(
    src_path: Path,
    dst_path: Path,
    max_duration: float | None = None,
) -> Path:
    """Save a downloaded video as .mp4, optionally trimming to max_duration seconds."""
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    has_duration_limit = max_duration is not None and max_duration > 0

    if not has_duration_limit and src_path.suffix.lower() == ".mp4":
        shutil.copy2(src_path, dst_path)
        return dst_path

    ffmpeg = find_ffmpeg()
    creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    duration_args = ["-t", str(max_duration)] if has_duration_limit else []

    if has_duration_limit:
        copy_cmd = [
            ffmpeg,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            *duration_args,
            "-i",
            str(src_path),
            "-c",
            "copy",
            "-movflags",
            "+faststart",
            str(dst_path),
        ]
        copy_res = subprocess.run(
            copy_cmd,
            capture_output=True,
            text=True,
            creationflags=creationflags,
        )
        if copy_res.returncode == 0:
            return dst_path

    encode_cmd = [
        ffmpeg,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        *duration_args,
        "-i",
        str(src_path),
        "-c:v",
        "libx264",
        "-c:a",
        "aac",
        "-movflags",
        "+faststart",
        str(dst_path),
    ]
    result = subprocess.run(
        encode_cmd,
        capture_output=True,
        text=True,
        creationflags=creationflags,
    )
    if result.returncode != 0:
        err = (result.stderr or "").strip()
        raise RuntimeError(f"FFmpeg error while saving MP4: {err or 'unknown error'}")

    return dst_path
