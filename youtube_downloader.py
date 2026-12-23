#!/usr/bin/env python3
"""
YouTube Video Downloader (GUI + CLI)
Requires: pip install -U yt-dlp
Optional (for MP3 conversion and merging 1080p+/4K video & audio): ffmpeg
"""

from __future__ import annotations

import argparse
import glob
import os
import re
import shutil
import sys
import threading
from pathlib import Path

try:
    import yt_dlp
except ImportError:
    yt_dlp = None

# Optional Tkinter import for GUI mode
try:
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk
    HAS_TK = True
except ImportError:
    HAS_TK = False


QUALITY_OPTIONS = {
    "Best (Video + Audio)": "best",
    "4K (2160p) MP4": "4k",
    "2K (1440p) MP4": "2k",
    "1080p MP4": "1080p",
    "720p MP4": "720p",
    "480p MP4": "480p",
    "Audio Only (MP3)": "audio",
}

HEIGHT_MAP = {
    "4k": 2160,
    "2k": 1440,
    "1080p": 1080,
    "720p": 720,
    "480p": 480,
}

ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


def strip_ansi(text: str) -> str:
    return ANSI_RE.sub("", text or "").strip()


def find_ffmpeg() -> str | None:
    """Locate ffmpeg on PATH or in common Windows install folders (including WinGet)."""
    found = shutil.which("ffmpeg")
    if found:
        return found

    candidates: list[str] = []
    if os.name == "nt":
        local_app_data = os.environ.get("LOCALAPPDATA", "")
        if local_app_data:
            candidates.extend(
                glob.glob(
                    os.path.join(
                        local_app_data,
                        "Microsoft",
                        "WinGet",
                        "Packages",
                        "*FFmpeg*",
                        "**",
                        "bin",
                        "ffmpeg.exe",
                    ),
                    recursive=True,
                )
            )
            candidates.append(
                os.path.join(local_app_data, "Microsoft", "WinGet", "Links", "ffmpeg.exe")
            )
        candidates.extend(
            [
                r"C:\ffmpeg\bin\ffmpeg.exe",
                r"C:\Program Files\ffmpeg\bin\ffmpeg.exe",
                r"C:\ProgramData\chocolatey\bin\ffmpeg.exe",
                os.path.join(os.path.expanduser("~"), "scoop", "shims", "ffmpeg.exe"),
            ]
        )

    for path in candidates:
        if path and os.path.isfile(path):
            return path
    return None


def has_ffmpeg() -> bool:
    return find_ffmpeg() is not None


def build_ydl_opts(
    output_dir: str,
    quality: str = "best",
    allow_playlist: bool = False,
    progress_hook=None,
) -> dict:
    """Build yt-dlp options dictionary based on quality and ffmpeg availability."""
    ffmpeg_path = find_ffmpeg()
    ffmpeg_available = ffmpeg_path is not None
    outtmpl = os.path.join(output_dir, "%(title)s [%(id)s].%(ext)s")

    opts = {
        "outtmpl": outtmpl,
        "noplaylist": not allow_playlist,
        "quiet": True,
        "no_warnings": True,
        "no_color": True,
        "retries": 3,
        "fragment_retries": 3,
        "windowsfilenames": True,
    }

    if ffmpeg_path:
        opts["ffmpeg_location"] = os.path.dirname(ffmpeg_path)

    if progress_hook:
        opts["progress_hooks"] = [progress_hook]

    if quality == "audio":
        opts["format"] = "bestaudio/best"
        if ffmpeg_available:
            opts["postprocessors"] = [
                {
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": "mp3",
                    "preferredquality": "192",
                }
            ]
    elif quality in HEIGHT_MAP:
        h = HEIGHT_MAP[quality]
        if ffmpeg_available:
            opts["format"] = (
                f"bestvideo[height<={h}][ext=mp4]+bestaudio[ext=m4a]"
                f"/bestvideo[height<={h}]+bestaudio"
                f"/b[height<={h}]/best/18"
            )
            opts["merge_output_format"] = "mp4"
        else:
            opts["format"] = f"b[height<={h}][ext=mp4]/b[height<={h}]/best/18"
    else:  # "best"
        if ffmpeg_available:
            opts["format"] = "bestvideo*+bestaudio/best/18"
            opts["merge_output_format"] = "mp4"
        else:
            opts["format"] = "b[ext=mp4]/best/18"

    return opts


def run_cli(args):
    if yt_dlp is None:
        print("Error: yt-dlp is not installed. Run: python -m pip install -U yt-dlp")
        sys.exit(1)

    output_dir = os.path.abspath(args.output)
    os.makedirs(output_dir, exist_ok=True)

    if not has_ffmpeg() and args.quality == "audio":
        print("Warning: ffmpeg not found. Saving raw audio instead of converting to MP3.")
    elif not has_ffmpeg() and args.quality in ("best", "4k", "2k", "1080p"):
        print("Note: ffmpeg not found. Falling back to single-file stream (usually up to 720p).")

    def cli_hook(d):
        if d["status"] == "downloading":
            pct = strip_ansi(d.get("_percent_str", ""))
            speed = strip_ansi(d.get("_speed_str", ""))
            eta = strip_ansi(d.get("_eta_str", ""))
            print(f"\rDownloading: {pct} | Speed: {speed} | ETA: {eta}   ", end="", flush=True)
        elif d["status"] == "finished":
            print(f"\nSaved: {d.get('filename', '')}")

    opts = build_ydl_opts(
        output_dir=output_dir,
        quality=args.quality,
        allow_playlist=args.playlist,
        progress_hook=cli_hook,
    )

    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(args.url, download=True)
            title = info.get("title", "Video") if isinstance(info, dict) else "Video"
            print(f"Done: {title}")
    except Exception as exc:
        print(f"\nDownload failed: {strip_ansi(str(exc))}")
        sys.exit(1)


class YouTubeDownloaderApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("YouTube Video Downloader")
        self.root.geometry("600x390")
        self.root.minsize(540, 360)
        self.root.configure(bg="#0f1115")

        self.is_downloading = False
        self.default_dir = str(Path.home() / "Downloads")
        if not os.path.isdir(self.default_dir):
            self.default_dir = os.getcwd()

        self._build_styles()
        self._build_ui()

    def _build_styles(self):
        style = ttk.Style()
        style.theme_use("clam")
        style.configure(
            "TProgressbar",
            troughcolor="#1e222b",
            background="#7c5cff",
            thickness=10,
            borderwidth=0,
        )

    def _build_ui(self):
        bg = "#0f1115"
        card = "#171a21"
        fg = "#f3f4f6"
        muted = "#9ca3af"
        accent = "#7c5cff"
        accent_hover = "#6746e5"

        container = tk.Frame(self.root, bg=bg, padx=22, pady=18)
        container.pack(fill="both", expand=True)

        tk.Label(
            container,
            text="YouTube Video Downloader",
            font=("Segoe UI", 16, "bold"),
            bg=bg,
            fg=fg,
        ).pack(anchor="w")

        ffmpeg_status = (
            "ffmpeg detected (full 4K / 1080p+ & MP3 ready)"
            if has_ffmpeg()
            else "ffmpeg not found (720p max / raw audio)"
        )
        tk.Label(
            container,
            text=f"Powered by yt-dlp  •  {ffmpeg_status}",
            font=("Segoe UI", 9),
            bg=bg,
            fg=muted,
        ).pack(anchor="w", pady=(2, 14))

        # URL Row
        tk.Label(container, text="YouTube URL", font=("Segoe UI", 10, "bold"), bg=bg, fg=fg).pack(anchor="w")
        url_frame = tk.Frame(container, bg=bg)
        url_frame.pack(fill="x", pady=(4, 12))

        self.url_var = tk.StringVar()
        self.url_entry = tk.Entry(
            url_frame,
            textvariable=self.url_var,
            font=("Segoe UI", 10),
            bg=card,
            fg=fg,
            insertbackground=fg,
            relief="flat",
            highlightthickness=1,
            highlightbackground="#2b303c",
            highlightcolor=accent,
        )
        self.url_entry.pack(side="left", fill="x", expand=True, ipady=7)

        tk.Button(
            url_frame,
            text="Paste",
            command=self._paste_url,
            font=("Segoe UI", 9, "bold"),
            bg="#262b36",
            fg=fg,
            activebackground="#343b4a",
            activeforeground=fg,
            relief="flat",
            padx=12,
            pady=6,
            cursor="hand2",
        ).pack(side="left", padx=(8, 0))

        # Options Row
        opt_frame = tk.Frame(container, bg=bg)
        opt_frame.pack(fill="x", pady=(0, 12))

        left_opt = tk.Frame(opt_frame, bg=bg)
        left_opt.pack(side="left", fill="x", expand=True)
        tk.Label(left_opt, text="Quality", font=("Segoe UI", 10, "bold"), bg=bg, fg=fg).pack(anchor="w")

        self.quality_var = tk.StringVar(value="Best (Video + Audio)")
        quality_menu = tk.OptionMenu(left_opt, self.quality_var, *QUALITY_OPTIONS.keys())
        quality_menu.config(
            font=("Segoe UI", 9),
            bg=card,
            fg=fg,
            activebackground="#262b36",
            activeforeground=fg,
            relief="flat",
            highlightthickness=1,
            highlightbackground="#2b303c",
        )
        quality_menu["menu"].config(bg=card, fg=fg, font=("Segoe UI", 9))
        quality_menu.pack(fill="x", pady=(4, 0))

        right_opt = tk.Frame(opt_frame, bg=bg)
        right_opt.pack(side="left", padx=(16, 0), pady=(20, 0))
        self.playlist_var = tk.BooleanVar(value=False)
        tk.Checkbutton(
            right_opt,
            text="Download full playlist",
            variable=self.playlist_var,
            bg=bg,
            fg=fg,
            selectcolor=card,
            activebackground=bg,
            activeforeground=fg,
            font=("Segoe UI", 9),
        ).pack(anchor="w")

        # Output Folder Row
        tk.Label(container, text="Save Folder", font=("Segoe UI", 10, "bold"), bg=bg, fg=fg).pack(anchor="w")
        dir_frame = tk.Frame(container, bg=bg)
        dir_frame.pack(fill="x", pady=(4, 14))

        self.dir_var = tk.StringVar(value=self.default_dir)
        tk.Entry(
            dir_frame,
            textvariable=self.dir_var,
            font=("Segoe UI", 9),
            bg=card,
            fg=muted,
            relief="flat",
            highlightthickness=1,
            highlightbackground="#2b303c",
        ).pack(side="left", fill="x", expand=True, ipady=6)

        tk.Button(
            dir_frame,
            text="Browse",
            command=self._choose_folder,
            font=("Segoe UI", 9),
            bg="#262b36",
            fg=fg,
            activebackground="#343b4a",
            activeforeground=fg,
            relief="flat",
            padx=12,
            pady=5,
            cursor="hand2",
        ).pack(side="left", padx=(8, 0))

        # Progress & Status
        self.progress = ttk.Progressbar(container, mode="determinate", maximum=100)
        self.progress.pack(fill="x", pady=(2, 6))

        self.status_var = tk.StringVar(value="Ready.")
        tk.Label(
            container,
            textvariable=self.status_var,
            font=("Segoe UI", 9),
            bg=bg,
            fg=muted,
            anchor="w",
        ).pack(fill="x", pady=(0, 14))

        # Download Button
        self.download_btn = tk.Button(
            container,
            text="Download Video",
            command=self._start_download,
            font=("Segoe UI", 11, "bold"),
            bg=accent,
            fg="#ffffff",
            activebackground=accent_hover,
            activeforeground="#ffffff",
            relief="flat",
            pady=9,
            cursor="hand2",
        )
        self.download_btn.pack(fill="x")

        if yt_dlp is None:
            self.status_var.set("Missing yt-dlp! Run: python -m pip install -U yt-dlp")
            self.download_btn.config(state="disabled", bg="#3f3f46")

    def _paste_url(self):
        try:
            text = self.root.clipboard_get().strip()
            self.url_var.set(text)
        except tk.TclError:
            pass

    def _choose_folder(self):
        selected = filedialog.askdirectory(initialdir=self.dir_var.get() or self.default_dir)
        if selected:
            self.dir_var.set(selected)

    def _start_download(self):
        if self.is_downloading:
            return
        url = self.url_var.get().strip()
        if not url:
            messagebox.showwarning("Missing URL", "Please paste a YouTube video or playlist URL.")
            return

        output_dir = self.dir_var.get().strip()
        if not output_dir:
            messagebox.showwarning("Missing Folder", "Please select a folder to save the download.")
            return

        os.makedirs(output_dir, exist_ok=True)
        quality_key = QUALITY_OPTIONS[self.quality_var.get()]
        allow_playlist = self.playlist_var.get()

        self.is_downloading = True
        self.progress["value"] = 0
        self.download_btn.config(state="disabled", text="Downloading...")
        self.status_var.set("Starting download...")

        thread = threading.Thread(
            target=self._download_worker,
            args=(url, output_dir, quality_key, allow_playlist),
            daemon=True,
        )
        thread.start()

    def _progress_hook(self, d):
        if d["status"] == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate")
            downloaded = d.get("downloaded_bytes", 0)
            speed = strip_ansi(d.get("_speed_str", ""))
            eta = strip_ansi(d.get("_eta_str", ""))

            if total:
                pct = (downloaded / total) * 100
                self.root.after(0, lambda p=pct: self.progress.configure(value=p))
                msg = f"Downloading: {pct:.1f}%  |  {speed}  |  ETA: {eta}"
            else:
                msg = f"Downloading...  {strip_ansi(d.get('_percent_str', ''))}  {speed}"

            self.root.after(0, lambda m=msg: self.status_var.set(m))
        elif d["status"] == "finished":
            self.root.after(0, lambda: self.progress.configure(value=100))
            self.root.after(0, lambda: self.status_var.set("Processing / merging file..."))

    def _download_worker(self, url: str, output_dir: str, quality: str, allow_playlist: bool):
        opts = build_ydl_opts(
            output_dir=output_dir,
            quality=quality,
            allow_playlist=allow_playlist,
            progress_hook=self._progress_hook,
        )
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=True)
                title = info.get("title", "Video") if isinstance(info, dict) else "Video"
            self.root.after(0, lambda: self._on_success(title, output_dir))
        except Exception as exc:
            clean_err = strip_ansi(str(exc))
            if "Requested format is not available" in clean_err and not has_ffmpeg():
                clean_err += (
                    "\n\nTip: Install ffmpeg with:\n  winget install Gyan.FFmpeg\n"
                    "then reopen this app. Also try updating yt-dlp:\n  python -m pip install -U yt-dlp"
                )
            self.root.after(0, lambda e=clean_err: self._on_error(e))

    def _on_success(self, title: str, output_dir: str):
        self.is_downloading = False
        self.download_btn.config(state="normal", text="Download Video")
        self.progress["value"] = 100
        self.status_var.set(f"Saved: {title}")
        messagebox.showinfo("Download Complete", f"Saved to:\n{output_dir}\n\n{title}")

    def _on_error(self, error_msg: str):
        self.is_downloading = False
        self.download_btn.config(state="normal", text="Download Video")
        self.status_var.set("Download failed.")
        messagebox.showerror("Error", f"Could not download video:\n\n{error_msg}")


def main():
    parser = argparse.ArgumentParser(description="Download videos or audio from YouTube.")
    parser.add_argument("url", nargs="?", help="YouTube video or playlist URL (omit to open GUI)")
    parser.add_argument(
        "-q",
        "--quality",
        choices=["best", "4k", "2k", "1080p", "720p", "480p", "audio"],
        default="best",
        help="Quality preset (default: best)",
    )
    parser.add_argument(
        "-o",
        "--output",
        default=str(Path.home() / "Downloads") if os.path.isdir(Path.home() / "Downloads") else ".",
        help="Output folder (default: Downloads)",
    )
    parser.add_argument(
        "--playlist",
        action="store_true",
        help="Download the entire playlist if the URL contains one",
    )
    args = parser.parse_args()

    if args.url:
        run_cli(args)
    else:
        if not HAS_TK:
            print("Tkinter is not available on this system. Use CLI mode instead:")
            print("  python youtube_downloader.py <YOUTUBE_URL> -q 4k -o ./downloads")
            sys.exit(1)
        root = tk.Tk()
        YouTubeDownloaderApp(root)
        root.mainloop()


if __name__ == "__main__":
    main()