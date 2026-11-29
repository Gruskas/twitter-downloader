from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Literal
from urllib.parse import urlparse

import requests

TWEET_URL_RE = re.compile(
    r"(?:https?://)?(?:www\.|mobile\.)?"
    r"(?:twitter\.com|x\.com|fxtwitter\.com|vxtwitter\.com|fixupx\.com|fixvx\.com)"
    r"/(?:[^/\s]+/status|i/status|i/web/status)/(\d+)",
    re.IGNORECASE,
)

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36"
)


@dataclass
class MediaItem:
    url: str
    media_type: Literal["photo", "gif", "video"]
    index: int
    author: str
    tweet_id: str
    ext: str


def extract_tweet_id(url: str) -> str | None:
    match = TWEET_URL_RE.search(url.strip())
    return match.group(1) if match else None


def extract_tweet_urls(raw_text: str) -> list[str]:
    """Extract and deduplicate all X/Twitter status URLs from arbitrary text."""
    seen_ids: set[str] = set()
    urls: list[str] = []
    for match in TWEET_URL_RE.finditer(raw_text):
        tweet_id = match.group(1)
        if tweet_id in seen_ids:
            continue
        seen_ids.add(tweet_id)
        matched = match.group(0)
        if not matched.lower().startswith(("http://", "https://")):
            matched = "https://" + matched
        urls.append(matched)
    return urls


def _safe_name(text: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "_", text).strip("_")
    return cleaned or "twitter"


def _pick_best_mp4(item: dict) -> str | None:
    variants = item.get("variants") or []
    mp4s = [
        v
        for v in variants
        if isinstance(v, dict)
        and v.get("url")
        and ("mp4" in (v.get("content_type") or "") or ".mp4" in v.get("url", ""))
    ]
    if mp4s:
        mp4s.sort(key=lambda v: v.get("bitrate") or 0, reverse=True)
        return mp4s[0]["url"]
    return item.get("url")


def _extract_media_from_fx_block(
    media_block: dict, author: str, tweet_id: str
) -> list[MediaItem]:
    items: list[MediaItem] = []
    all_entries = media_block.get("all") or []

    if not all_entries:
        for photo in media_block.get("photos") or []:
            all_entries.append({**photo, "type": "photo"})
        for video in media_block.get("videos") or []:
            vtype = "gif" if video.get("type") == "gif" else "video"
            all_entries.append({**video, "type": vtype})

    for idx, entry in enumerate(all_entries, start=1):
        raw_type = (entry.get("type") or "").lower()
        if raw_type == "photo":
            url = entry.get("url")
            if not url:
                continue
            path_ext = Path(urlparse(url).path).suffix.lower()
            ext = path_ext if path_ext in {".jpg", ".jpeg", ".png", ".webp", ".gif"} else ".jpg"
            items.append(MediaItem(url, "photo", idx, author, tweet_id, ext))
        elif raw_type in {"gif", "animated_gif", "video"}:
            url = _pick_best_mp4(entry)
            if not url:
                continue
            mtype: Literal["gif", "video"] = "gif" if "gif" in raw_type else "video"
            items.append(MediaItem(url, mtype, idx, author, tweet_id, ".mp4"))

    return items


def _fetch_via_fxtwitter(tweet_id: str) -> list[MediaItem]:
    api_url = f"https://api.fxtwitter.com/status/{tweet_id}"
    resp = requests.get(api_url, headers={"User-Agent": USER_AGENT}, timeout=15)
    resp.raise_for_status()
    payload = resp.json()

    tweet = payload.get("tweet")
    if not isinstance(tweet, dict):
        raise ValueError("Tweet data not found in API response.")

    author = _safe_name((tweet.get("author") or {}).get("screen_name") or "twitter")
    media_block = tweet.get("media") or {}
    items = _extract_media_from_fx_block(media_block, author, tweet_id)

    if not items and isinstance(tweet.get("quote"), dict):
        quote = tweet["quote"]
        q_author = _safe_name((quote.get("author") or {}).get("screen_name") or author)
        q_id = str(quote.get("id") or tweet_id)
        items = _extract_media_from_fx_block(quote.get("media") or {}, q_author, q_id)

    return items


def _ytdlp_format_score(fmt: dict) -> tuple[bool, bool, bool, int, float]:
    proto = (fmt.get("protocol") or "").lower()
    is_direct_http = proto in ("http", "https", "")
    is_mp4 = fmt.get("ext") == "mp4"
    has_audio = fmt.get("acodec") not in (None, "none")
    return (
        is_direct_http,
        is_mp4,
        has_audio,
        int(fmt.get("height") or 0),
        float(fmt.get("tbr") or 0),
    )


def _fetch_via_ytdlp(url: str, tweet_id: str) -> list[MediaItem]:
    import yt_dlp

    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
    }
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=False)

    entries = info.get("entries") if isinstance(info, dict) and "entries" in info else [info]
    items: list[MediaItem] = []

    for idx, entry in enumerate(entries, start=1):
        if not isinstance(entry, dict):
            continue
        author = _safe_name(entry.get("uploader_id") or entry.get("uploader") or "twitter")
        formats = entry.get("formats") or []
        mp4s = [
            f
            for f in formats
            if f.get("url") and (f.get("ext") == "mp4" or f.get("vcodec") not in (None, "none"))
        ]
        if mp4s:
            mp4s.sort(key=_ytdlp_format_score, reverse=True)
            media_url = mp4s[0]["url"]
        else:
            media_url = entry.get("url")

        if media_url:
            items.append(MediaItem(media_url, "video", idx, author, tweet_id, ".mp4"))

    return items


def fetch_tweet_media(url: str) -> list[MediaItem]:
    tweet_id = extract_tweet_id(url)
    if not tweet_id:
        raise ValueError(f"Invalid X/Twitter post URL: {url}")

    fx_error: Exception | None = None
    try:
        items = _fetch_via_fxtwitter(tweet_id)
        if items:
            return items
    except Exception as exc:
        fx_error = exc

    try:
        items = _fetch_via_ytdlp(url, tweet_id)
        if items:
            return items
    except Exception as ytdlp_exc:
        if fx_error:
            raise RuntimeError(
                f"Failed to fetch post metadata ({fx_error}; yt-dlp fallback: {ytdlp_exc})"
            ) from ytdlp_exc
        raise RuntimeError(f"Failed to fetch media from post: {ytdlp_exc}") from ytdlp_exc

    raise ValueError("This post does not contain any images, GIFs, or videos.")


def download_media_item(
    item: MediaItem,
    temp_dir: Path,
    progress_cb: Callable[[float], None] | None = None,
) -> Path:
    dest = temp_dir / f"{item.author}_{item.tweet_id}_{item.index}{item.ext}"
    with requests.get(
        item.url,
        headers={"User-Agent": USER_AGENT},
        stream=True,
        timeout=30,
    ) as resp:
        resp.raise_for_status()
        total = int(resp.headers.get("content-length") or 0)
        downloaded = 0
        with open(dest, "wb") as f:
            for chunk in resp.iter_content(chunk_size=65536):
                if not chunk:
                    continue
                f.write(chunk)
                downloaded += len(chunk)
                if progress_cb and total > 0:
                    progress_cb(min(downloaded / total, 1.0))

    if progress_cb:
        progress_cb(1.0)
    return dest


def format_size(path: Path) -> str:
    size = os.path.getsize(path)
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} KB"
    return f"{size / (1024 * 1024):.2f} MB"
