"""Timestamps and ffmpeg helpers."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

_TS = re.compile(r"^\s*(?:(\d+):)?(\d{1,2}):(\d{1,2}(?:\.\d+)?)\s*$")


def parse_ts(value: str | float | int | None) -> float:
    """'MM:SS', 'HH:MM:SS', 'M:SS.s' or plain seconds -> seconds. Bad input -> 0."""
    if value is None:
        return 0.0
    if isinstance(value, (int, float)):
        return max(0.0, float(value))
    m = _TS.match(value)
    if m:
        h, mnt, s = m.groups()
        return int(h or 0) * 3600 + int(mnt) * 60 + float(s)
    try:
        return max(0.0, float(value.strip().rstrip("s")))
    except ValueError:
        return 0.0


def fmt_ts(seconds: float) -> str:
    seconds = max(0, int(round(seconds)))
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def probe_duration(video: Path) -> float | None:
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(video)],
            capture_output=True, text=True, timeout=30, check=True,
        ).stdout.strip()
        return float(out)
    except Exception:
        return None


def extract_frame(video: Path, seconds: float, out: Path, width: int = 1280) -> bool:
    """Save one JPEG frame at `seconds` (clamped to the video length). Returns True on success."""
    duration = probe_duration(video)
    if duration is not None:
        seconds = min(max(0.0, seconds), max(0.0, duration - 0.1))
    out.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg", "-loglevel", "error", "-y", "-ss", f"{seconds:.2f}", "-i", str(video),
        "-frames:v", "1", "-vf", f"scale='min({width},iw)':-2", "-q:v", "3", str(out),
    ]
    try:
        subprocess.run(cmd, capture_output=True, timeout=60, check=True)
    except Exception:
        return False
    return out.exists() and out.stat().st_size > 0
