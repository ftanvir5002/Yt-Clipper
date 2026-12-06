# YouTube Highlight Clipper

Paste in a YouTube URL, get back a few short clips of the best moments,
with subtitles burned in — ready to post.

Runs entirely on your own computer (it needs real internet access to reach
YouTube, which a hosted chat AI doesn't have).

## What it does

1. Downloads the video (`yt-dlp`)
2. Transcribes the audio locally and for free (`faster-whisper`)
3. Picks the best standalone moments to clip:
   - **With an Anthropic API key set:** Claude reads the transcript and picks
     genuinely interesting, self-contained moments.
   - **Without one:** falls back to a free heuristic (speaking pace, hook
     phrases like "here's the thing" / "turns out", question marks, etc).
4. Cuts each clip and burns the subtitles directly into the video (`ffmpeg`)

## Windows quick start (recommended)

1. **Double-click `Setup (run once).bat`** — installs the Python packages
   and, if needed, ffmpeg. Only needed once.
2. **Double-click `Launch Clipper.bat`** — opens the app window. Paste a
   URL, click **Generate Clips**, done. Use this every time after setup.

That's the whole workflow — no command line needed after step 1. The app
window has fields for number of clips, whisper model, output folder, and
an optional Anthropic API key (there's a "Remember on this PC" checkbox so
you only enter it once — if checked, it's saved in plain text at
`%APPDATA%\YouTubeHighlightClipper\config.json` on your own machine only).

**Requirement:** Python 3.9+ must already be installed
([python.org/downloads](https://www.python.org/downloads/) — tick **"Add
python.exe to PATH"** during install). Setup.bat needs this to install
everything else.

### Want a real standalone .exe (no visible Python at all)?

Optional, and only needs to be done once: double-click
**`Build Standalone EXE (optional).bat`**. It produces
`dist\YouTube Highlight Clipper.exe` — a single file you can pin to your
Start Menu or Taskbar. Note ffmpeg/yt-dlp still need to be installed
separately either way (that's what Setup.bat does) — the .exe packages the
app itself, not those external tools.

*(I built and tested the app logic and the ffmpeg/subtitle pipeline directly,
but couldn't compile or click through an actual .exe myself — I don't have
a Windows machine to run PyInstaller on. If something in the .exe build
doesn't behave as expected, running `python gui.py` directly will show any
error messages in a console.)*

## Command-line version (for scripting / automation)

The GUI is `gui.py`; the same logic is also available as a CLI via
`youtube_clipper.py`, useful if you want to script this or run it on
Linux/macOS:

```bash
pip install -r requirements.txt
python youtube_clipper.py "https://www.youtube.com/watch?v=XXXXXXXX"
python youtube_clipper.py "<url>" --clips 5 --output-dir my_clips --whisper-model medium
```

| Flag | Default | What it does |
|---|---|---|
| `--clips` | `3` | Number of highlight clips to generate |
| `--output-dir` | `clips_output` | Folder where the video, transcript, and clips are saved |
| `--whisper-model` | `small` | `tiny` → `large-v3`. Bigger = more accurate, slower |

On macOS/Linux, install ffmpeg via `brew install ffmpeg` or
`sudo apt install ffmpeg`, and set the API key with
`export ANTHROPIC_API_KEY="your-key-here"`.

Output either way: `clip_1.mp4`, `clip_2.mp4`, ... subtitles already burned in.

## Customizing

Near the top of `youtube_clipper.py`:
- `MIN_CLIP_SECONDS` / `MAX_CLIP_SECONDS` — target clip length (default 20–75s)
- `SUBTITLE_STYLE` — font, size, color, position (uses standard ASS/libass style syntax)
- `CLAUDE_MODEL` — which Claude model picks highlights (default `claude-sonnet-5`)

## A note on rights

This works best on videos you actually have the rights to clip — your own
uploads, Creative Commons content, or anything you have permission to reuse.
Re-downloading and redistributing clipped-up copies of other people's videos
can run into copyright and YouTube Terms of Service issues.

## Troubleshooting

- **"Missing dependencies" error/popup** — re-run `Setup (run once).bat`, or install ffmpeg and `pip install yt-dlp` manually
- **"'python' is not recognized"** — Python isn't on PATH; reinstall from python.org and tick "Add python.exe to PATH"
- **Whisper is slow** — pick `tiny` or `base` in the Whisper model dropdown (or `--whisper-model tiny` on the CLI), or run on a machine with a GPU (`device="cuda"` in `youtube_clipper.py`)
- **yt-dlp fails to download** — run `python -m pip install -U yt-dlp`; YouTube changes things often and yt-dlp ships frequent fixes
- **Launch Clipper.bat flashes and nothing opens** — run `python gui.py` from a command prompt in this folder instead, so you can see the actual error message
