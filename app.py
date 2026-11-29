from __future__ import annotations

import ctypes
import os
import sys
import tempfile
import threading
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox

import customtkinter as ctk
from PIL import Image, ImageTk

from converter import (
    COMPRESSION_PRESETS,
    HIGH_QUALITY_PRESET,
    convert_to_gif,
    detect_local_media_type,
    find_ffmpeg,
    save_video_as_mp4,
)
from downloader import (
    download_media_item,
    extract_tweet_urls,
    fetch_tweet_media,
    format_size,
)
from updater import (
    ReleaseInfo,
    apply_downloaded_update,
    download_release_asset,
    fetch_latest_release,
    get_download_url_for_mode,
    get_runtime_mode,
    get_update_download_path,
    is_installed_dir,
    is_newer_version,
)
from version import APP_VERSION

TAB_DOWNLOAD = "Download from X / Twitter"
TAB_LOCAL = "Local Files (Compress / Convert)"


def _get_default_output_dir() -> Path:
    """Return a writable default output directory for source, portable, and installed runs."""
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        if is_installed_dir(exe_dir):
            return Path.home() / "Downloads" / "TwitterDownloader"
        return exe_dir / "downloads"
    return Path(__file__).resolve().parent / "downloads"


def _get_resource_path(filename: str) -> Path:
    """Return the path to a bundled resource file (PyInstaller or source tree)."""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidate = Path(meipass) / filename
        if candidate.exists():
            return candidate
    if getattr(sys, "frozen", False):
        candidate = Path(sys.executable).resolve().parent / filename
        if candidate.exists():
            return candidate
    return Path(__file__).resolve().parent / filename


def _set_windows_app_id() -> None:
    """Set explicit Windows AppUserModelID so the taskbar displays the app icon."""
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            "Gruskas.TwitterDownloader"
        )
    except Exception:
        pass


class TwitterGifApp(ctk.CTk):
    def __init__(self) -> None:
        _set_windows_app_id()
        super().__init__()

        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")

        self.title(f"Twitter / X → GIF & Video Downloader & Compressor  v{APP_VERSION}")
        self.geometry("690x700")
        self.minsize(600, 620)
        self._apply_window_icon()

        self.default_output_dir = _get_default_output_dir()
        self.default_output_dir.mkdir(parents=True, exist_ok=True)
        self.local_files: list[Path] = []
        self.is_running = False
        self.is_checking_update = False
        self.available_release: ReleaseInfo | None = None

        self._build_ui()
        self._check_ffmpeg_on_start()
        self.after(1500, lambda: self._check_for_updates(silent=True))

    def _apply_window_icon(self) -> None:
        """Apply icon.ico / icon.png to the main window and child dialogs."""
        ico_path = _get_resource_path("icon.ico")
        png_path = _get_resource_path("icon.png")

        if not ico_path.is_file() and png_path.is_file():
            try:
                cached_ico = Path(tempfile.gettempdir()) / "twitter_downloader_icon.ico"
                if (
                    not cached_ico.is_file()
                    or cached_ico.stat().st_mtime < png_path.stat().st_mtime
                ):
                    with Image.open(png_path) as img:
                        img.convert("RGBA").save(
                            cached_ico,
                            format="ICO",
                            sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
                        )
                ico_path = cached_ico
            except Exception:
                pass

        if ico_path.is_file():
            try:
                self.iconbitmap(str(ico_path))
            except Exception:
                pass

        if png_path.is_file():
            try:
                with Image.open(png_path) as img:
                    resized = img.convert("RGBA").resize((64, 64), Image.Resampling.LANCZOS)
                    self._window_icon_photo = ImageTk.PhotoImage(resized)
                self.iconphoto(True, self._window_icon_photo)
            except Exception:
                pass

    def _build_ui(self) -> None:
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(5, weight=1)

        # Header
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.grid(row=0, column=0, sticky="ew", padx=20, pady=(14, 6))
        header.grid_columnconfigure(0, weight=1)

        title_col = ctk.CTkFrame(header, fg_color="transparent")
        title_col.grid(row=0, column=0, sticky="w")
        ctk.CTkLabel(
            title_col,
            text="Twitter / X → GIF & Video Downloader",
            font=ctk.CTkFont(size=21, weight="bold"),
        ).pack(anchor="w")
        ctk.CTkLabel(
            title_col,
            text="Download GIFs, images, and videos (GIF or MP4) from X/Twitter or compress local files as .gif",
            font=ctk.CTkFont(size=13),
            text_color="gray70",
        ).pack(anchor="w", pady=(2, 0))

        update_col = ctk.CTkFrame(header, fg_color="transparent")
        update_col.grid(row=0, column=1, sticky="ne", padx=(10, 0))
        self.version_label = ctk.CTkLabel(
            update_col,
            text=f"v{APP_VERSION}",
            font=ctk.CTkFont(size=11),
            text_color="gray65",
        )
        self.version_label.pack(anchor="e")
        self.update_btn = ctk.CTkButton(
            update_col,
            text="Check updates",
            width=120,
            height=26,
            font=ctk.CTkFont(size=12),
            fg_color="gray30",
            hover_color="gray22",
            command=self._on_update_button_click,
        )
        self.update_btn.pack(anchor="e", pady=(3, 0))

        # Mode tabs (Links vs Local Files)
        self.tabs = ctk.CTkTabview(self, height=185, command=self._on_tab_change)
        self.tabs.grid(row=1, column=0, sticky="ew", padx=20, pady=(4, 6))
        self.tabs.add(TAB_DOWNLOAD)
        self.tabs.add(TAB_LOCAL)

        self._build_download_tab()
        self._build_local_tab()

        # Output folder section
        out_frame = ctk.CTkFrame(self)
        out_frame.grid(row=2, column=0, sticky="ew", padx=20, pady=6)
        out_frame.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            out_frame,
            text="Output folder:",
            font=ctk.CTkFont(size=13, weight="bold"),
        ).grid(row=0, column=0, padx=(12, 8), pady=10, sticky="w")

        self.out_dir_var = ctk.StringVar(value=str(self.default_output_dir))
        self.out_entry = ctk.CTkEntry(out_frame, textvariable=self.out_dir_var)
        self.out_entry.grid(row=0, column=1, sticky="ew", pady=10)

        ctk.CTkButton(
            out_frame,
            text="Browse...",
            width=80,
            command=self._choose_folder,
        ).grid(row=0, column=2, padx=(8, 4), pady=10)

        ctk.CTkButton(
            out_frame,
            text="Open",
            width=74,
            fg_color="gray35",
            hover_color="gray25",
            command=self._open_folder,
        ).grid(row=0, column=3, padx=(0, 12), pady=10)

        # Options section (video output + compression + max duration)
        opt_frame = ctk.CTkFrame(self)
        opt_frame.grid(row=3, column=0, sticky="ew", padx=20, pady=6)
        opt_frame.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            opt_frame,
            text="Save X videos as:",
            font=ctk.CTkFont(size=13, weight="bold"),
        ).grid(row=0, column=0, padx=12, pady=(10, 4), sticky="w")

        self.video_format_var = ctk.StringVar(value="GIF")
        self.video_format_seg = ctk.CTkSegmentedButton(
            opt_frame,
            values=["GIF", "MP4 (video)"],
            variable=self.video_format_var,
            command=self._on_video_format_change,
        )
        self.video_format_seg.grid(row=0, column=1, padx=12, pady=(10, 4), sticky="e")

        self.gif_options_frame = ctk.CTkFrame(opt_frame, fg_color="transparent")
        self.gif_options_frame.grid(row=1, column=0, columnspan=2, sticky="ew")
        self.gif_options_frame.grid_columnconfigure(1, weight=1)

        self.compress_var = ctk.BooleanVar(value=False)
        self.compress_switch = ctk.CTkSwitch(
            self.gif_options_frame,
            text="Compress GIFs",
            variable=self.compress_var,
            font=ctk.CTkFont(size=13, weight="bold"),
            command=self._on_compress_toggle,
        )
        self.compress_switch.grid(row=0, column=0, padx=12, pady=(6, 6), sticky="w")

        self.preset_var = ctk.StringVar(value="Medium")
        self.preset_seg = ctk.CTkSegmentedButton(
            self.gif_options_frame,
            values=["Light", "Medium", "Strong"],
            variable=self.preset_var,
            command=self._update_preset_hint,
        )
        self.preset_seg.grid(row=0, column=1, padx=12, pady=(6, 6), sticky="e")

        self.preset_hint = ctk.CTkLabel(
            self.gif_options_frame,
            text=f"Mode: {HIGH_QUALITY_PRESET.name} ({HIGH_QUALITY_PRESET.description})",
            font=ctk.CTkFont(size=12),
            text_color="gray70",
        )
        self.preset_hint.grid(row=1, column=0, columnspan=2, padx=12, pady=(0, 6), sticky="w")

        dur_row = ctk.CTkFrame(opt_frame, fg_color="transparent")
        dur_row.grid(row=2, column=0, columnspan=2, sticky="ew", padx=12, pady=(4, 10))
        ctk.CTkLabel(
            dur_row,
            text="Max video duration (sec, 0 = full video):",
            font=ctk.CTkFont(size=12),
        ).pack(side="left")

        self.duration_var = ctk.StringVar(value="0")
        self.duration_entry = ctk.CTkEntry(dur_row, textvariable=self.duration_var, width=64)
        self.duration_entry.pack(side="left", padx=(8, 0))

        # Action button + progress
        action_frame = ctk.CTkFrame(self, fg_color="transparent")
        action_frame.grid(row=4, column=0, sticky="ew", padx=20, pady=(6, 4))
        action_frame.grid_columnconfigure(0, weight=1)

        self.action_btn = ctk.CTkButton(
            action_frame,
            text="Download & Save as GIF",
            height=42,
            font=ctk.CTkFont(size=15, weight="bold"),
            command=self._start_action,
        )
        self.action_btn.grid(row=0, column=0, sticky="ew")

        self.progress_bar = ctk.CTkProgressBar(action_frame)
        self.progress_bar.grid(row=1, column=0, sticky="ew", pady=(10, 2))
        self.progress_bar.set(0)

        self.status_label = ctk.CTkLabel(
            action_frame,
            text="Ready. Paste one or many X/Twitter links, or switch to Local Files.",
            font=ctk.CTkFont(size=12),
            text_color="gray75",
        )
        self.status_label.grid(row=2, column=0, sticky="w", pady=(2, 0))

        # Log output
        self.log_box = ctk.CTkTextbox(self, font=ctk.CTkFont(family="Consolas", size=12))
        self.log_box.grid(row=5, column=0, sticky="nsew", padx=20, pady=(4, 14))
        self.log_box.configure(state="disabled")

        self._on_compress_toggle()

    def _build_download_tab(self) -> None:
        tab = self.tabs.tab(TAB_DOWNLOAD)
        tab.grid_columnconfigure(0, weight=1)
        tab.grid_rowconfigure(1, weight=1)

        top = ctk.CTkFrame(tab, fg_color="transparent")
        top.grid(row=0, column=0, sticky="ew", padx=4, pady=(2, 6))
        top.grid_columnconfigure(0, weight=1)

        self.link_count_label = ctk.CTkLabel(
            top,
            text="Paste 1 or many X / Twitter links (0 detected):",
            font=ctk.CTkFont(size=13, weight="bold"),
        )
        self.link_count_label.grid(row=0, column=0, sticky="w")

        ctk.CTkButton(
            top,
            text="Paste",
            width=70,
            height=26,
            command=self._paste_clipboard,
        ).grid(row=0, column=1, padx=(6, 0))

        ctk.CTkButton(
            top,
            text="Clear",
            width=70,
            height=26,
            fg_color="gray35",
            hover_color="gray25",
            command=self._clear_urls,
        ).grid(row=0, column=2, padx=(6, 0))

        self.url_box = ctk.CTkTextbox(tab, height=110, font=ctk.CTkFont(size=13))
        self.url_box.grid(row=1, column=0, sticky="nsew", padx=4, pady=(0, 4))
        self.url_box.bind("<KeyRelease>", lambda _e: self._update_link_count())

    def _build_local_tab(self) -> None:
        tab = self.tabs.tab(TAB_LOCAL)
        tab.grid_columnconfigure(0, weight=1)
        tab.grid_rowconfigure(1, weight=1)

        top = ctk.CTkFrame(tab, fg_color="transparent")
        top.grid(row=0, column=0, sticky="ew", padx=4, pady=(2, 6))
        top.grid_columnconfigure(0, weight=1)

        self.file_count_label = ctk.CTkLabel(
            top,
            text="Load local GIF, image, or video files (0 selected):",
            font=ctk.CTkFont(size=13, weight="bold"),
        )
        self.file_count_label.grid(row=0, column=0, sticky="w")

        ctk.CTkButton(
            top,
            text="Add Files...",
            width=95,
            height=26,
            command=self._add_local_files,
        ).grid(row=0, column=1, padx=(6, 0))

        ctk.CTkButton(
            top,
            text="Clear",
            width=70,
            height=26,
            fg_color="gray35",
            hover_color="gray25",
            command=self._clear_local_files,
        ).grid(row=0, column=2, padx=(6, 0))

        self.files_box = ctk.CTkTextbox(tab, height=110, font=ctk.CTkFont(size=12))
        self.files_box.grid(row=1, column=0, sticky="nsew", padx=4, pady=(0, 4))
        self.files_box.insert("1.0", "No files loaded yet. Click 'Add Files...' to pick GIFs, images, or videos.")
        self.files_box.configure(state="disabled")

    def _check_ffmpeg_on_start(self) -> None:
        try:
            ffmpeg_path = find_ffmpeg()
            self._log(f"FFmpeg detected: {ffmpeg_path}")
        except FileNotFoundError as exc:
            self._log(f"WARNING: {exc}")

    def _on_update_button_click(self) -> None:
        if self.is_running or self.is_checking_update:
            return
        if self.available_release is not None:
            self._prompt_and_install_update(self.available_release)
        else:
            self._check_for_updates(silent=False)

    def _check_for_updates(self, silent: bool = False) -> None:
        if self.is_checking_update:
            return
        self.is_checking_update = True
        if not silent:
            self.update_btn.configure(state="disabled", text="Checking...")
            self._set_status("Checking GitHub Releases for updates...")

        def worker() -> None:
            try:
                release = fetch_latest_release()
            except Exception as exc:
                self.after(0, lambda: self._handle_update_check_error(exc, silent))
                return
            self.after(0, lambda: self._handle_update_check_result(release, silent))

        threading.Thread(target=worker, daemon=True).start()

    def _handle_update_check_error(self, exc: Exception, silent: bool) -> None:
        self.is_checking_update = False
        self.update_btn.configure(state="normal", text="Check updates")
        if not silent:
            self._log(f"Update check failed: {exc}")
            self._set_status("Could not check for updates.")

    def _handle_update_check_result(self, release: ReleaseInfo | None, silent: bool) -> None:
        self.is_checking_update = False
        if release is None:
            self.update_btn.configure(state="normal", text="Check updates")
            if not silent:
                self._log("No GitHub releases published yet.")
                self._set_status(f"Up to date (v{APP_VERSION}).")
            return

        if is_newer_version(release.version, APP_VERSION):
            self.available_release = release
            self.update_btn.configure(
                state="normal",
                text=f"Update → v{release.version}",
                fg_color="#1f6aa5",
                hover_color="#144870",
            )
            self._log(f"Update available: v{release.version} (current: v{APP_VERSION})")
            self._set_status(f"New version v{release.version} is available!")
            if not silent:
                self._prompt_and_install_update(release)
        else:
            self.available_release = None
            self.update_btn.configure(state="normal", text="Check updates")
            if not silent:
                self._log(f"You are on the latest version (v{APP_VERSION}).")
                self._set_status(f"Up to date (v{APP_VERSION}).")

    def _prompt_and_install_update(self, release: ReleaseInfo) -> None:
        mode = get_runtime_mode()
        download_url = get_download_url_for_mode(release, mode)

        if mode == "source" or not download_url:
            open_browser = messagebox.askyesno(
                "Update Available",
                f"Version v{release.version} is available (you have v{APP_VERSION}).\n\n"
                "Open the GitHub Release page to download it?",
            )
            if open_browser:
                webbrowser.open(release.html_url)
            return

        mode_label = "installer" if mode == "installed" else "portable executable"
        confirm = messagebox.askyesno(
            "Update Available",
            f"Version v{release.version} is available (current: v{APP_VERSION}).\n\n"
            f"Download the {mode_label} and restart the app to update?",
        )
        if not confirm:
            return

        self._set_busy(True)
        self.update_btn.configure(state="disabled", text="Updating...")
        self._set_status(f"Downloading v{release.version}...", 0.0)
        self._log(f"\nDownloading update v{release.version} ({mode})...")

        def worker() -> None:
            try:
                dst_path = get_update_download_path(mode)
                download_release_asset(
                    download_url,
                    dst_path,
                    progress_cb=lambda p: self._set_status(
                        f"Downloading update v{release.version} ({int(p * 100)}%)...",
                        p,
                    ),
                )
                self.after(0, lambda: self._finish_update_install(dst_path, mode))
            except Exception as exc:
                self.after(0, lambda: self._handle_update_download_error(exc, release))

        threading.Thread(target=worker, daemon=True).start()

    def _handle_update_download_error(self, exc: Exception, release: ReleaseInfo) -> None:
        self._set_busy(False)
        self.update_btn.configure(state="normal", text=f"Update → v{release.version}")
        self._log(f"Update download failed: {exc}")
        self._set_status("Update download failed.")
        messagebox.showerror("Update Failed", f"Could not download update:\n{exc}")

    def _finish_update_install(self, downloaded_file: Path, mode: str) -> None:
        try:
            apply_downloaded_update(downloaded_file, mode)
            self._log("Applying update and restarting...")
            self.after(200, self.destroy)
        except Exception as exc:
            self._set_busy(False)
            self.update_btn.configure(state="normal", text="Check updates")
            self._log(f"Failed to launch updater: {exc}")
            messagebox.showerror("Update Failed", str(exc))

    def _update_gif_options_visibility(self) -> None:
        hide_gif_options = (
            self.tabs.get() == TAB_DOWNLOAD
            and self.video_format_var.get() == "MP4 (video)"
        )
        if hide_gif_options:
            self.gif_options_frame.grid_remove()
        else:
            self.gif_options_frame.grid(row=1, column=0, columnspan=2, sticky="ew")

    def _on_tab_change(self) -> None:
        is_local = self.tabs.get() == TAB_LOCAL
        self.video_format_seg.configure(state="disabled" if is_local else "normal")
        self._update_gif_options_visibility()
        if is_local and not self.compress_var.get():
            self.compress_var.set(True)
            self._on_compress_toggle()
        else:
            self._update_preset_hint()
            self._refresh_action_button_label()

    def _on_video_format_change(self, _value: str | None = None) -> None:
        self._update_gif_options_visibility()
        self._update_preset_hint()
        self._refresh_action_button_label()

    def _refresh_action_button_label(self) -> None:
        if self.is_running:
            return
        if self.tabs.get() == TAB_LOCAL:
            label = (
                "Compress & Save as GIF"
                if self.compress_var.get()
                else "Convert & Save as GIF"
            )
        elif self.video_format_var.get() == "MP4 (video)":
            label = "Download Media (MP4 / GIF)"
        else:
            label = "Download & Save as GIF"
        self.action_btn.configure(text=label)

    def _on_compress_toggle(self) -> None:
        enabled = self.compress_var.get()
        self.preset_seg.configure(state="normal" if enabled else "disabled")
        self._update_preset_hint()
        self._refresh_action_button_label()

    def _update_preset_hint(self, _value: str | None = None) -> None:
        if self.compress_var.get():
            preset = COMPRESSION_PRESETS[self.preset_var.get()]
            gif_text = f"Compression: {preset.name} ({preset.description})"
        else:
            gif_text = f"Mode: {HIGH_QUALITY_PRESET.name} ({HIGH_QUALITY_PRESET.description})"

        if self.tabs.get() == TAB_DOWNLOAD and self.video_format_var.get() == "MP4 (video)":
            self.preset_hint.configure(
                text=f"Videos → original .mp4 (with audio) · GIFs/images → {gif_text}"
            )
        else:
            self.preset_hint.configure(text=gif_text)

    def _update_link_count(self) -> None:
        urls = extract_tweet_urls(self.url_box.get("1.0", "end"))
        self.link_count_label.configure(
            text=f"Paste 1 or many X / Twitter links ({len(urls)} detected):"
        )

    def _paste_clipboard(self) -> None:
        try:
            text = self.clipboard_get().strip()
        except Exception:
            return
        if not text:
            return
        current = self.url_box.get("1.0", "end").strip()
        if current:
            self.url_box.insert("end", "\n" + text)
        else:
            self.url_box.insert("1.0", text)
        self._update_link_count()

    def _clear_urls(self) -> None:
        self.url_box.delete("1.0", "end")
        self._update_link_count()

    def _add_local_files(self) -> None:
        paths = filedialog.askopenfilenames(
            title="Select GIF, image, or video files",
            filetypes=[
                (
                    "Supported media",
                    "*.gif *.mp4 *.mov *.webm *.mkv *.avi *.m4v *.png *.jpg *.jpeg *.webp *.bmp",
                ),
                ("GIF files", "*.gif"),
                ("Video files", "*.mp4 *.mov *.webm *.mkv *.avi *.m4v"),
                ("Image files", "*.png *.jpg *.jpeg *.webp *.bmp"),
                ("All files", "*.*"),
            ],
        )
        if not paths:
            return

        existing = set(self.local_files)
        for raw_path in paths:
            p = Path(raw_path)
            if p not in existing:
                self.local_files.append(p)
                existing.add(p)

        self._render_local_files()

    def _clear_local_files(self) -> None:
        self.local_files.clear()
        self._render_local_files()

    def _render_local_files(self) -> None:
        self.file_count_label.configure(
            text=f"Load local GIF, image, or video files ({len(self.local_files)} selected):"
        )
        self.files_box.configure(state="normal")
        self.files_box.delete("1.0", "end")
        if not self.local_files:
            self.files_box.insert(
                "1.0",
                "No files loaded yet. Click 'Add Files...' to pick GIFs, images, or videos.",
            )
        else:
            lines = [f"{idx}. {p.name} ({format_size(p)})" for idx, p in enumerate(self.local_files, 1)]
            self.files_box.insert("1.0", "\n".join(lines))
        self.files_box.configure(state="disabled")

    def _choose_folder(self) -> None:
        chosen = filedialog.askdirectory(initialdir=self.out_dir_var.get())
        if chosen:
            self.out_dir_var.set(chosen)

    def _open_folder(self) -> None:
        folder = Path(self.out_dir_var.get().strip() or self.default_output_dir)
        folder.mkdir(parents=True, exist_ok=True)
        os.startfile(folder)

    def _log(self, message: str) -> None:
        def append() -> None:
            self.log_box.configure(state="normal")
            self.log_box.insert("end", message + "\n")
            self.log_box.see("end")
            self.log_box.configure(state="disabled")

        self.after(0, append)

    def _set_status(self, text: str, progress: float | None = None) -> None:
        def update() -> None:
            self.status_label.configure(text=text)
            if progress is not None:
                self.progress_bar.set(max(0.0, min(1.0, progress)))

        self.after(0, update)

    def _set_busy(self, busy: bool) -> None:
        def update() -> None:
            self.is_running = busy
            self.action_btn.configure(state="disabled" if busy else "normal")
            if busy:
                self.action_btn.configure(text="Processing...")
            else:
                self._refresh_action_button_label()

        self.after(0, update)

    def _parse_max_duration(self) -> float | None:
        max_dur = float(self.duration_var.get().strip().replace(",", ".") or "0")
        if max_dur < 0:
            max_dur = 0.0
        return max_dur if max_dur > 0 else None

    def _start_action(self) -> None:
        if self.is_running:
            return

        out_dir = Path(self.out_dir_var.get().strip() or self.default_output_dir)
        out_dir.mkdir(parents=True, exist_ok=True)

        compress = self.compress_var.get()
        preset_name = self.preset_var.get()

        try:
            max_dur = self._parse_max_duration()
        except ValueError:
            self._set_status("Max video duration must be a number (e.g. 0 or 15).", 0.0)
            return

        if self.tabs.get() == TAB_LOCAL:
            if not self.local_files:
                self._set_status("Add at least one local file first.", 0.0)
                return
            files_snapshot = list(self.local_files)
            self._set_busy(True)
            self._set_status("Starting local conversion...", 0.0)
            threading.Thread(
                target=self._process_local_files,
                args=(files_snapshot, out_dir, compress, preset_name, max_dur),
                daemon=True,
            ).start()
            return

        raw_text = self.url_box.get("1.0", "end")
        urls = extract_tweet_urls(raw_text)
        if not urls:
            self._set_status("No valid X/Twitter post links found.", 0.0)
            return

        save_videos_as_mp4 = self.video_format_var.get() == "MP4 (video)"
        self._set_busy(True)
        self._set_status(f"Starting download for {len(urls)} link(s)...", 0.0)
        threading.Thread(
            target=self._process_urls,
            args=(
                urls,
                out_dir,
                False if save_videos_as_mp4 else compress,
                preset_name,
                max_dur,
                save_videos_as_mp4,
            ),
            daemon=True,
        ).start()

    def _unique_output_path(self, out_dir: Path, base_name: str, ext: str = ".gif") -> Path:
        normalized_ext = ext if ext.startswith(".") else f".{ext}"
        candidate = out_dir / f"{base_name}{normalized_ext}"
        counter = 1
        while candidate.exists():
            candidate = out_dir / f"{base_name}_{counter}{normalized_ext}"
            counter += 1
        return candidate

    def _process_local_files(
        self,
        files: list[Path],
        out_dir: Path,
        compress: bool,
        preset_name: str,
        max_duration: float | None,
    ) -> None:
        saved_count = 0
        error_count = 0
        total = len(files)

        try:
            for idx, src_file in enumerate(files, start=1):
                self._log(f"\n[{idx}/{total}] Processing local file: {src_file.name}")
                self._set_status(
                    f"Processing {src_file.name} ({idx}/{total})...",
                    (idx - 1) / total,
                )

                try:
                    if not src_file.is_file():
                        raise FileNotFoundError(f"File not found: {src_file}")

                    media_type = detect_local_media_type(src_file)
                    src_size = format_size(src_file)
                    suffix = f"_{preset_name.lower()}" if compress else "_gif"
                    dst_file = self._unique_output_path(out_dir, f"{src_file.stem}{suffix}", ".gif")

                    convert_to_gif(
                        src_file,
                        dst_file,
                        media_type=media_type,
                        compress=compress,
                        preset_name=preset_name,
                        max_duration=max_duration,
                    )

                    dst_size = format_size(dst_file)
                    saved_count += 1
                    self._log(f"  OK [{media_type}] {src_size} → {dst_file.name} ({dst_size})")
                except Exception as exc:
                    error_count += 1
                    self._log(f"  ERROR: {exc}")

            summary = f"Done! Saved GIFs: {saved_count}"
            if error_count:
                summary += f" (errors: {error_count})"
            self._set_status(summary, 1.0)
            self._log(f"\n=== {summary} ===")
        finally:
            self._set_busy(False)

    def _process_urls(
        self,
        urls: list[str],
        out_dir: Path,
        compress: bool,
        preset_name: str,
        max_duration: float | None,
        save_videos_as_mp4: bool = False,
    ) -> None:
        saved_count = 0
        error_count = 0
        total_urls = len(urls)

        try:
            with tempfile.TemporaryDirectory(prefix="twitter_gif_") as tmp:
                tmp_path = Path(tmp)

                for url_idx, url in enumerate(urls, start=1):
                    self._log(f"\n[{url_idx}/{total_urls}] Analyzing: {url}")
                    self._set_status(
                        f"Fetching metadata ({url_idx}/{total_urls})...",
                        (url_idx - 1) / total_urls,
                    )

                    try:
                        media_items = fetch_tweet_media(url)
                    except Exception as exc:
                        error_count += 1
                        self._log(f"  ERROR: {exc}")
                        continue

                    self._log(f"  Media found: {len(media_items)}")

                    for m_idx, item in enumerate(media_items, start=1):
                        base_progress = (url_idx - 1 + (m_idx - 1) / len(media_items)) / total_urls
                        step_weight = 1.0 / (total_urls * len(media_items))

                        label_map = {"photo": "image", "gif": "GIF", "video": "video"}
                        kind = label_map.get(item.media_type, item.media_type)
                        self._set_status(
                            f"Downloading {kind} {m_idx}/{len(media_items)}...",
                            base_progress,
                        )

                        try:
                            src_file = download_media_item(
                                item,
                                tmp_path,
                                progress_cb=lambda p: self._set_status(
                                    f"Downloading {kind} {m_idx}/{len(media_items)} ({int(p * 100)}%)...",
                                    base_progress + p * step_weight * 0.5,
                                ),
                            )
                            src_size = format_size(src_file)

                            save_as_mp4 = save_videos_as_mp4 and item.media_type == "video"
                            if save_as_mp4:
                                self._set_status(
                                    f"Saving {kind} {m_idx}/{len(media_items)} as MP4...",
                                    base_progress + step_weight * 0.6,
                                )
                                base_name = f"{item.author}_{item.tweet_id}_{item.index}"
                                dst_file = self._unique_output_path(out_dir, base_name, ".mp4")
                                save_video_as_mp4(
                                    src_file,
                                    dst_file,
                                    max_duration=max_duration,
                                )
                            else:
                                self._set_status(
                                    f"Converting {kind} {m_idx}/{len(media_items)} to GIF...",
                                    base_progress + step_weight * 0.6,
                                )

                                suffix = f"_{preset_name.lower()}" if compress else ""
                                base_name = f"{item.author}_{item.tweet_id}_{item.index}{suffix}"
                                dst_file = self._unique_output_path(out_dir, base_name, ".gif")

                                convert_to_gif(
                                    src_file,
                                    dst_file,
                                    media_type=item.media_type,
                                    compress=compress,
                                    preset_name=preset_name,
                                    max_duration=max_duration,
                                )

                            dst_size = format_size(dst_file)
                            saved_count += 1
                            self._log(
                                f"  OK [{kind}] {src_size} → {dst_file.name} ({dst_size})"
                            )
                        except Exception as exc:
                            error_count += 1
                            self._log(f"  ERROR on item #{m_idx}: {exc}")

            noun = "files" if save_videos_as_mp4 else "GIFs"
            summary = f"Done! Saved {noun}: {saved_count}"
            if error_count:
                summary += f" (errors: {error_count})"
            self._set_status(summary, 1.0)
            self._log(f"\n=== {summary} ===")
        finally:
            self._set_busy(False)


if __name__ == "__main__":
    app = TwitterGifApp()
    app.mainloop()
