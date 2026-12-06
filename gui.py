#!/usr/bin/env python3
"""
gui.py - Desktop GUI for youtube_clipper.py

Windows: double-click "Launch Clipper.bat" to run this.
Manually: python gui.py
"""

import json
import os
import queue
import shutil
import subprocess
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import ttk, filedialog, messagebox

from youtube_clipper import (
    download_video, transcribe, find_highlights, build_srt, make_clip,
    has_yt_dlp, MIN_CLIP_SECONDS, MAX_CLIP_SECONDS,
)

CONFIG_PATH = Path(os.environ.get("APPDATA", str(Path.home()))) / "YouTubeHighlightClipper" / "config.json"


def load_config() -> dict:
    try:
        return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_config(data: dict):
    try:
        CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
        CONFIG_PATH.write_text(json.dumps(data), encoding="utf-8")
    except Exception:
        pass


class QueueWriter:
    """Redirects print() output into a thread-safe queue the GUI polls."""

    def __init__(self, q: queue.Queue):
        self.q = q

    def write(self, text):
        if text.strip():
            self.q.put(text.rstrip())

    def flush(self):
        pass


class ClipperApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("YouTube Highlight Clipper")
        self.root.geometry("640x560")
        self.root.minsize(580, 480)

        self.log_queue: queue.Queue = queue.Queue()
        self.worker_thread = None
        self.last_output_dir = None

        config = load_config()
        pad = {"padx": 12, "pady": 6}

        # --- URL ---
        frm_url = ttk.Frame(root)
        frm_url.pack(fill="x", **pad)
        ttk.Label(frm_url, text="YouTube URL").pack(anchor="w")
        self.url_var = tk.StringVar()
        ttk.Entry(frm_url, textvariable=self.url_var).pack(fill="x")

        # --- Options row ---
        frm_opts = ttk.Frame(root)
        frm_opts.pack(fill="x", **pad)

        col1 = ttk.Frame(frm_opts)
        col1.pack(side="left", padx=(0, 24))
        ttk.Label(col1, text="Number of clips").pack(anchor="w")
        self.clips_var = tk.IntVar(value=3)
        ttk.Spinbox(col1, from_=1, to=10, textvariable=self.clips_var, width=6).pack(anchor="w")

        col2 = ttk.Frame(frm_opts)
        col2.pack(side="left")
        ttk.Label(col2, text="Whisper model").pack(anchor="w")
        self.model_var = tk.StringVar(value="small")
        ttk.Combobox(
            col2, textvariable=self.model_var, width=12, state="readonly",
            values=["tiny", "base", "small", "medium", "large-v3"],
        ).pack(anchor="w")

        ttk.Label(
            frm_opts, text=f"(clips are {MIN_CLIP_SECONDS}-{MAX_CLIP_SECONDS}s each)", foreground="#666"
        ).pack(side="left", padx=(24, 0), anchor="s")

        # --- Output folder ---
        frm_out = ttk.Frame(root)
        frm_out.pack(fill="x", **pad)
        ttk.Label(frm_out, text="Output folder").pack(anchor="w")
        row = ttk.Frame(frm_out)
        row.pack(fill="x")
        self.output_var = tk.StringVar(value=str(Path.cwd() / "clips_output"))
        ttk.Entry(row, textvariable=self.output_var).pack(side="left", fill="x", expand=True)
        ttk.Button(row, text="Browse...", command=self.browse_output).pack(side="left", padx=(6, 0))

        # --- API key ---
        frm_key = ttk.Frame(root)
        frm_key.pack(fill="x", **pad)
        ttk.Label(frm_key, text="Anthropic API key  (optional - smarter highlight picking)").pack(anchor="w")
        row2 = ttk.Frame(frm_key)
        row2.pack(fill="x")
        self.key_var = tk.StringVar(value=config.get("api_key", os.environ.get("ANTHROPIC_API_KEY", "")))
        ttk.Entry(row2, textvariable=self.key_var, show="*").pack(side="left", fill="x", expand=True)
        self.remember_var = tk.BooleanVar(value=bool(config.get("api_key")))
        ttk.Checkbutton(row2, text="Remember on this PC", variable=self.remember_var).pack(side="left", padx=(6, 0))

        # --- Action row ---
        frm_action = ttk.Frame(root)
        frm_action.pack(fill="x", **pad)
        self.generate_btn = ttk.Button(frm_action, text="Generate Clips", command=self.on_generate)
        self.generate_btn.pack(side="left")
        self.open_folder_btn = ttk.Button(
            frm_action, text="Open Output Folder", command=self.open_output_folder, state="disabled"
        )
        self.open_folder_btn.pack(side="left", padx=(8, 0))
        self.status_var = tk.StringVar(value="Ready")
        ttk.Label(frm_action, textvariable=self.status_var).pack(side="left", padx=(16, 0))

        # --- Log box ---
        frm_log = ttk.Frame(root)
        frm_log.pack(fill="both", expand=True, **pad)
        self.log_text = tk.Text(frm_log, height=14, state="disabled", wrap="word")
        scrollbar = ttk.Scrollbar(frm_log, command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=scrollbar.set)
        self.log_text.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

        self.root.after(100, self.poll_log_queue)

    # ---- UI actions ----
    def browse_output(self):
        folder = filedialog.askdirectory()
        if folder:
            self.output_var.set(folder)

    def open_output_folder(self):
        if not (self.last_output_dir and self.last_output_dir.exists()):
            return
        if hasattr(os, "startfile"):
            os.startfile(self.last_output_dir)
        else:
            subprocess.run(["xdg-open", str(self.last_output_dir)])

    # ---- logging ----
    def append_log(self, text: str):
        self.log_text.configure(state="normal")
        self.log_text.insert("end", text + "\n")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def poll_log_queue(self):
        try:
            while True:
                self.append_log(self.log_queue.get_nowait())
        except queue.Empty:
            pass
        self.root.after(100, self.poll_log_queue)

    # ---- main action ----
    def on_generate(self):
        url = self.url_var.get().strip()
        if not url:
            messagebox.showerror("Missing URL", "Paste a YouTube URL first.")
            return
        try:
            num_clips = self.clips_var.get()
        except tk.TclError:
            messagebox.showerror("Invalid input", "Number of clips must be a whole number.")
            return
        if self.worker_thread and self.worker_thread.is_alive():
            return

        missing = []
        if shutil.which("ffmpeg") is None:
            missing.append("ffmpeg")
        if not has_yt_dlp():
            missing.append("yt-dlp")
        if missing:
            messagebox.showerror(
                "Missing dependencies",
                "Missing: " + ", ".join(missing) + "\n\nRun 'Setup (run once).bat' first, "
                "or see README.md for manual install steps.",
            )
            return

        api_key = self.key_var.get().strip()
        if self.remember_var.get() and api_key:
            save_config({"api_key": api_key})
        elif not self.remember_var.get():
            save_config({})

        self.generate_btn.config(state="disabled")
        self.open_folder_btn.config(state="disabled")
        self.status_var.set("Working...")
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.configure(state="disabled")

        self.worker_thread = threading.Thread(
            target=self.run_pipeline,
            args=(url, num_clips, self.model_var.get(), self.output_var.get(), api_key),
            daemon=True,
        )
        self.worker_thread.start()

    def run_pipeline(self, url, num_clips, whisper_model, output_dir, api_key):
        old_stdout = sys.stdout
        sys.stdout = QueueWriter(self.log_queue)
        try:
            if api_key:
                os.environ["ANTHROPIC_API_KEY"] = api_key

            workdir = Path(output_dir)
            workdir.mkdir(parents=True, exist_ok=True)

            video_path = download_video(url, workdir)
            segments = transcribe(video_path, whisper_model)

            if not segments:
                self.finish(error="No speech detected in this video.")
                return

            highlights = find_highlights(segments, num_clips)
            if not highlights:
                self.finish(error="Couldn't find any clip-length highlights (video may be too short).")
                return

            print(f"\nGenerating {len(highlights)} clip(s)...")
            for i, h in enumerate(highlights, 1):
                srt_text = build_srt(segments, h.start, h.end)
                out_name = f"clip_{i}.mp4"
                make_clip(video_path.name, h, srt_text, out_name, workdir)
                print(f"  -> {out_name}  [{h.start:.0f}s-{h.end:.0f}s]  {h.reason}")

            print(f"\nDone. Clips saved in: {workdir.resolve()}")
            self.finish(output_dir=workdir)
        except Exception as e:
            print(f"\nERROR: {e}")
            self.finish(error=str(e))
        finally:
            sys.stdout = old_stdout

    def finish(self, output_dir: Path = None, error: str = None):
        def _update():
            self.generate_btn.config(state="normal")
            if error:
                self.status_var.set("Error")
                messagebox.showerror("Something went wrong", error)
            else:
                self.status_var.set("Done!")
                self.last_output_dir = output_dir
                self.open_folder_btn.config(state="normal")
                messagebox.showinfo("Done", f"Clips saved in:\n{output_dir}")
        self.root.after(0, _update)


def main():
    root = tk.Tk()
    try:
        style = ttk.Style()
        if "vista" in style.theme_names():
            style.theme_use("vista")
    except Exception:
        pass
    ClipperApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
