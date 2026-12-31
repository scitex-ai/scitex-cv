"""Shared format and FFmpeg helpers for film rendering and inspection."""

import json
import subprocess

WIDTH, HEIGHT, FPS = 1920, 1080, 25
BRIDGE = 1
CUE = ((0.06, 659.26), (0.20, 880.0))
RATE = 48000
LOUDNESS = -18
LOGO_HEIGHT, LOGO_WIDTH = 76, 300
LOGO_MARGIN = 24


def run(*args):
    """Run a media command and retain diagnostics for callers."""
    try:
        return subprocess.run(list(map(str, args)), capture_output=True, check=True)
    except FileNotFoundError as exc:
        raise RuntimeError(f"{args[0]} is required for film operations") from exc
    except subprocess.CalledProcessError as exc:
        detail = exc.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"{args[0]} failed: {detail}") from exc


def ffmpeg(*args):
    """Render media with bounded filter threading."""
    return run(
        "ffmpeg",
        "-nostdin",
        "-loglevel",
        "error",
        "-y",
        "-filter_threads",
        1,
        "-filter_complex_threads",
        1,
        *args,
    ).stdout


def probe(path):
    """Read stream, format and chapter metadata."""
    return json.loads(
        run(
            "ffprobe",
            "-v",
            "error",
            "-show_streams",
            "-show_format",
            "-show_chapters",
            "-of",
            "json",
            path,
        ).stdout
    )


def duration(path, kind):
    """Return the selected stream duration, using container duration as fallback."""
    data = probe(path)
    stream = next((s for s in data["streams"] if s["codec_type"] == kind), None)
    if stream is None:
        raise ValueError(f"{path} has no {kind} stream")
    raw = stream.get("duration")
    if raw in (None, "N/A"):
        raw = data["format"].get("duration")
    if raw in (None, "N/A"):
        raise ValueError(f"{path} has no recorded duration")
    return float(raw)


def logo_image(path):
    """Load a caller's mark, preserving transparency and aspect ratio."""
    from PIL import Image

    with Image.open(path) as source:
        image = source.convert("RGBA")
    image.thumbnail((LOGO_WIDTH, LOGO_HEIGHT), Image.Resampling.LANCZOS)
    return image
