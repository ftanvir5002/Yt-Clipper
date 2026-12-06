#!/usr/bin/env python3
"""
youtube_clipper.py

Downloads a YouTube video, transcribes it, auto-detects highlight-worthy
moments, and exports short clips with burned-in subtitles.

Setup:
    pip install -r requirements.txt
    # ffmpeg must also be installed and on your PATH: https://ffmpeg.org/download.html
    # Optional but recommended: set ANTHROPIC_API_KEY for much smarter highlight
    # picking. Without it, the script falls back to a free heuristic method.

Usage:
    python youtube_clipper.py "https://www.youtube.com/watch?v=XXXXXXXX"
    python youtube_clipper.py "<url>" --clips 5 --output-dir my_clips
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

# ---------------------------------------------------------------------------
# Config (safe to tweak)
# ---------------------------------------------------------------------------
MIN_CLIP_SECONDS = 20
MAX_CLIP_SECONDS = 75
WHISPER_MODEL_SIZE = "small"     # tiny/base/small/medium/large-v3: bigger = more accurate, slower
CLAUDE_MODEL = "claude-sonnet-5"
SEEK_BUFFER = 5                  # seconds of safety margin for accurate (non-jumpy) cuts
SUBTITLE_STYLE = (
    "FontName=Arial,FontSize=22,PrimaryColour=&H00FFFFFF,"
    "OutlineColour=&H00000000,BorderStyle=1,Outline=2,Shadow=0,"
    "Alignment=2,MarginV=40"
)


@dataclass
class TranscriptSegment:
    start: float
    end: float
    text: str


@dataclass
class Highlight:
    start: float
    end: float
    reason: str = ""


# ---------------------------------------------------------------------------
# Step 0: sanity checks
# ---------------------------------------------------------------------------
def has_yt_dlp() -> bool:
    """Check yt-dlp is importable in *this* Python environment.

    Deliberately not a shutil.which("yt-dlp") PATH check: pip installs the
    yt-dlp.exe launcher into Python's Scripts folder, which is frequently
    not on PATH on Windows even when the package installed correctly. We
    also always invoke it via `sys.executable -m yt_dlp` (see
    download_video), so checking importability is the accurate test.
    """
    try:
        import yt_dlp  # noqa: F401
        return True
    except ImportError:
        return False


def check_dependencies():
    missing = []
    if shutil.which("ffmpeg") is None:
        missing.append("ffmpeg  ->  https://ffmpeg.org/download.html")
    if not has_yt_dlp():
        missing.append("yt-dlp  ->  pip install yt-dlp")
    if missing:
        print("Missing dependencies:")
        for m in missing:
            print(f"  - {m}")
        sys.exit(1)


# ---------------------------------------------------------------------------
# Step 1: download
# ---------------------------------------------------------------------------
def download_video(url: str, workdir: Path) -> Path:
    for old in workdir.glob("source.*"):
        old.unlink()
    cmd = [
        sys.executable, "-m", "yt_dlp",
        "-f", "bv*[ext=mp4]+ba[ext=m4a]/b[ext=mp4]/b",
        "--merge-output-format", "mp4",
        "-o", "source.%(ext)s",
        url,
    ]
    print("Downloading video...")
    subprocess.run(cmd, check=True, cwd=workdir)
    matches = list(workdir.glob("source.*"))
    if not matches:
        raise RuntimeError("yt-dlp did not produce an output file")
    return matches[0]


# ---------------------------------------------------------------------------
# Step 2: transcribe
# ---------------------------------------------------------------------------
def transcribe(video_path: Path, model_size: str) -> list[TranscriptSegment]:
    from faster_whisper import WhisperModel

    print(f"Loading Whisper model '{model_size}' (first run downloads it, can take a bit)...")
    model = WhisperModel(model_size, device="cpu", compute_type="int8")

    print("Transcribing audio...")
    segments, info = model.transcribe(str(video_path), vad_filter=True)
    print(f"Detected language: {info.language}")

    result = [
        TranscriptSegment(start=s.start, end=s.end, text=s.text.strip())
        for s in segments
        if s.text.strip()
    ]
    return result


# ---------------------------------------------------------------------------
# Step 3a: highlight detection - Claude (smart, needs ANTHROPIC_API_KEY)
# ---------------------------------------------------------------------------
def find_highlights_claude(segments: list[TranscriptSegment], num_clips: int) -> list[Highlight]:
    import anthropic

    transcript_lines = "\n".join(f"[{s.start:.1f}-{s.end:.1f}] {s.text}" for s in segments)

    prompt = f"""Below is a timestamped transcript of a video (times in seconds).

{transcript_lines}

Pick the {num_clips} best self-contained moments to turn into standalone short
clips for social media (like YouTube Shorts / TikTok / Reels). Each clip should:
- Be between {MIN_CLIP_SECONDS} and {MAX_CLIP_SECONDS} seconds long
- Start and end on a natural sentence/thought boundary
- Make sense on its own, without needing earlier context
- Be genuinely interesting, surprising, funny, or useful - not just any segment

Respond with ONLY a JSON array, nothing else, in exactly this format:
[{{"start": 12.3, "end": 45.6, "reason": "short reason this moment works"}}]
"""

    client = anthropic.Anthropic()
    response = client.messages.create(
        model=CLAUDE_MODEL,
        max_tokens=1500,
        messages=[{"role": "user", "content": prompt}],
    )
    raw = "".join(b.text for b in response.content if getattr(b, "type", "") == "text").strip()
    raw = re.sub(r"^```(json)?|```$", "", raw, flags=re.MULTILINE).strip()
    match = re.search(r"\[.*\]", raw, re.DOTALL)
    if match:
        raw = match.group(0)
    data = json.loads(raw)

    return [
        Highlight(start=float(d["start"]), end=float(d["end"]), reason=d.get("reason", ""))
        for d in data
    ]


# ---------------------------------------------------------------------------
# Step 3b: highlight detection - free heuristic fallback (no API key needed)
# ---------------------------------------------------------------------------
HOOK_PATTERNS = [
    r"\bthe (biggest|craziest|best|worst|only)\b",
    r"\bnobody (tells|talks about)\b",
    r"\bhere'?s the thing\b",
    r"\bthe (secret|truth|mistake|key) (is|to)\b",
    r"\bi (realized|learned|discovered)\b",
    r"\bthis (changed|is why)\b",
    r"\bhonestly\b",
    r"\bthe problem is\b",
    r"\bturns out\b",
]
HOOK_RE = re.compile("|".join(HOOK_PATTERNS), re.IGNORECASE)


def _score_window(segs: list[TranscriptSegment]) -> float:
    text = " ".join(s.text for s in segs)
    duration = segs[-1].end - segs[0].start
    if duration <= 0:
        return -1.0
    words = len(text.split())
    score = words / duration
    score += text.count("!") * 2
    score += text.count("?") * 1.5
    score += len(HOOK_RE.findall(text)) * 4
    return score


def find_highlights_heuristic(segments: list[TranscriptSegment], num_clips: int) -> list[Highlight]:
    n = len(segments)
    candidates = []
    for i in range(n):
        duration = 0.0
        j = i
        while j < n and duration < MAX_CLIP_SECONDS:
            duration = segments[j].end - segments[i].start
            if MIN_CLIP_SECONDS <= duration <= MAX_CLIP_SECONDS:
                window = segments[i:j + 1]
                candidates.append((_score_window(window), segments[i].start, segments[j].end))
            j += 1

    candidates.sort(key=lambda c: c[0], reverse=True)

    chosen: list[Highlight] = []
    for score, start, end in candidates:
        overlaps = any(not (end <= h.start or start >= h.end) for h in chosen)
        if overlaps:
            continue
        chosen.append(Highlight(start=start, end=end, reason="auto-detected (pacing + keyword heuristics)"))
        if len(chosen) >= num_clips:
            break

    chosen.sort(key=lambda h: h.start)
    return chosen


def find_highlights(segments: list[TranscriptSegment], num_clips: int) -> list[Highlight]:
    if os.environ.get("ANTHROPIC_API_KEY"):
        try:
            print("Finding highlights with Claude...")
            return find_highlights_claude(segments, num_clips)
        except Exception as e:
            print(f"Claude-based detection failed ({e}); falling back to heuristic method.")
    else:
        print("No ANTHROPIC_API_KEY set; using free heuristic highlight detection.")
    return find_highlights_heuristic(segments, num_clips)


# ---------------------------------------------------------------------------
# Step 4: subtitles
# ---------------------------------------------------------------------------
def _format_srt_time(t: float) -> str:
    t = max(t, 0.0)
    hours = int(t // 3600)
    minutes = int((t % 3600) // 60)
    secs = int(t % 60)
    millis = int(round((t - int(t)) * 1000))
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"


def _wrap_text(text: str, max_chars: int = 42) -> list[str]:
    words = text.split()
    chunks, current, length = [], [], 0
    for w in words:
        if length + len(w) + 1 > max_chars and current:
            chunks.append(" ".join(current))
            current, length = [], 0
        current.append(w)
        length += len(w) + 1
    if current:
        chunks.append(" ".join(current))
    return chunks or [text]


def build_srt(segments: list[TranscriptSegment], clip_start: float, clip_end: float) -> str:
    lines = []
    idx = 1
    for seg in segments:
        if seg.end <= clip_start or seg.start >= clip_end:
            continue
        start = max(seg.start, clip_start) - clip_start
        end = min(seg.end, clip_end) - clip_start
        chunks = _wrap_text(seg.text.strip())
        chunk_dur = (end - start) / max(len(chunks), 1)
        for k, chunk in enumerate(chunks):
            c_start = start + k * chunk_dur
            c_end = c_start + chunk_dur
            lines += [str(idx), f"{_format_srt_time(c_start)} --> {_format_srt_time(c_end)}", chunk, ""]
            idx += 1
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Step 5: cut clip + burn subtitles
# ---------------------------------------------------------------------------
def make_clip(video_name: str, highlight: Highlight, srt_text: str, out_name: str, workdir: Path):
    srt_name = out_name.replace(".mp4", ".srt")
    (workdir / srt_name).write_text(srt_text, encoding="utf-8")

    coarse_start = max(0.0, highlight.start - SEEK_BUFFER)
    precise_offset = highlight.start - coarse_start
    duration = highlight.end - highlight.start

    cmd = [
        "ffmpeg", "-y",
        "-ss", f"{coarse_start:.3f}",       # fast approximate seek (before -i)
        "-i", video_name,
        "-ss", f"{precise_offset:.3f}",     # frame-accurate seek (after -i)
        "-t", f"{duration:.3f}",
        "-vf", f"subtitles={srt_name}:force_style='{SUBTITLE_STYLE}'",
        "-c:v", "libx264", "-preset", "fast", "-crf", "20",
        "-c:a", "aac", "-b:a", "128k",
        out_name,
    ]
    subprocess.run(cmd, check=True, cwd=workdir)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main():
    parser = argparse.ArgumentParser(
        description="Download a YouTube video and auto-generate highlight clips with burned-in subtitles."
    )
    parser.add_argument("url", help="YouTube video URL")
    parser.add_argument("--clips", type=int, default=3, help="Number of highlight clips (default: 3)")
    parser.add_argument("--output-dir", default="clips_output", help="Where everything is saved (default: ./clips_output)")
    parser.add_argument("--whisper-model", default=WHISPER_MODEL_SIZE, help="tiny/base/small/medium/large-v3 (default: small)")
    args = parser.parse_args()

    if args.clips < 1:
        parser.error("--clips must be at least 1")

    check_dependencies()

    workdir = Path(args.output_dir)
    workdir.mkdir(parents=True, exist_ok=True)

    video_path = download_video(args.url, workdir)
    segments = transcribe(video_path, args.whisper_model)

    if not segments:
        print("No speech detected in this video - can't find highlights.")
        sys.exit(1)

    highlights = find_highlights(segments, args.clips)
    if not highlights:
        print("Couldn't find any clip-length highlights (video may be too short). Try --clips with a longer source.")
        sys.exit(1)

    print(f"\nGenerating {len(highlights)} clip(s)...")
    for i, h in enumerate(highlights, 1):
        srt_text = build_srt(segments, h.start, h.end)
        out_name = f"clip_{i}.mp4"
        make_clip(video_path.name, h, srt_text, out_name, workdir)
        print(f"  -> {out_name}  [{h.start:.0f}s-{h.end:.0f}s]  {h.reason}")

    print(f"\nDone. Clips saved in: {workdir.resolve()}")


if __name__ == "__main__":
    main()
