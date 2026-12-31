"""Shared format and FFmpeg helpers for film rendering and inspection."""

import re
import shutil
import subprocess
from dataclasses import dataclass
from fractions import Fraction

WIDTH, HEIGHT, FPS = 1920, 1080, 25
BRIDGE = 1
CUE = ((0.06, 659.26), (0.20, 880.0))
RATE = 48000
LOUDNESS = -18
LOGO_HEIGHT, LOGO_WIDTH = 76, 300
LOGO_MARGIN = 24
_INSTALL_FFMPEG = "Install FFmpeg or run pip install 'scitex-cv[film]'."
_STREAM_HEADER = re.compile(
    r"^#(tb|media_type|dimensions|channel_layout_name) (\d+): (.+)$"
)


def ffmpeg_executable():
    """Find FFmpeg on PATH or use the executable supplied by imageio-ffmpeg."""
    executable = shutil.which("ffmpeg")
    if executable:
        return executable
    try:
        from imageio_ffmpeg import get_ffmpeg_exe

        return get_ffmpeg_exe()
    except (ImportError, OSError, RuntimeError) as exc:
        raise RuntimeError(_INSTALL_FFMPEG) from exc


def run(*args):
    """Run FFmpeg and retain diagnostics for callers."""
    command = [ffmpeg_executable(), "-nostdin", *map(str, args)]
    try:
        return subprocess.run(command, capture_output=True, check=True)
    except FileNotFoundError as exc:
        raise RuntimeError(_INSTALL_FFMPEG) from exc
    except subprocess.CalledProcessError as exc:
        detail = exc.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"ffmpeg failed: {detail}") from exc


def ffmpeg(*args):
    """Render media with bounded filter threading."""
    return run(
        "-loglevel",
        "error",
        "-y",
        "-filter_threads",
        1,
        "-filter_complex_threads",
        1,
        *args,
    ).stdout


@dataclass
class _Stream:
    duration: float
    packets: int
    dimensions: str
    layout: str


@dataclass
class _PacketSpan:
    first: int
    end: int
    count: int = 1

    def add(self, pts, length):
        self.first = min(self.first, pts)
        self.end = max(self.end, pts + length)
        self.count += 1


def streams(path):
    """Read the first video and audio streams using FFmpeg's framecrc muxer."""
    report = run(
        "-v",
        "error",
        "-i",
        path,
        "-map",
        "0:v:0?",
        "-map",
        "0:a:0?",
        "-c",
        "copy",
        "-f",
        "framecrc",
        "-",
    ).stdout.decode("utf-8", errors="replace")
    headers, spans = {}, {}
    for line in report.splitlines():
        if line.startswith("#"):
            match = _STREAM_HEADER.match(line)
            if match:
                key, index, value = match.groups()
                headers.setdefault(index, {})[key] = value
        elif line:
            index, _, pts, length, _ = line.split(",", 4)
            pts, length = int(pts), int(length)
            if index in spans:
                spans[index].add(pts, length)
            else:
                spans[index] = _PacketSpan(pts, pts + length)
    result = {}
    for index, fields in headers.items():
        span = spans.get(index, _PacketSpan(0, 0, 0))
        # Negative presentation times can be encoder preroll, such as AAC priming.
        seconds = max(0, span.end - max(0, span.first)) * Fraction(fields["tb"])
        result[fields["media_type"]] = _Stream(
            float(seconds),
            span.count,
            fields.get("dimensions", ""),
            fields.get("channel_layout_name", ""),
        )
    return result


def duration(path, kind):
    """Return the selected stream's duration in seconds."""
    stream = streams(path).get(kind)
    if stream is None:
        raise ValueError(f"{path} has no {kind} stream")
    if stream.duration <= 0:
        raise ValueError(f"{path} has no recorded {kind} duration")
    return stream.duration


def _chapter(fields):
    scale = Fraction(fields.get("TIMEBASE", "1/1000000000"))
    return (
        float(int(fields["START"]) * scale),
        float(int(fields["END"]) * scale),
        fields.get("title", ""),
    )


def chapters(path):
    """Read chapter times and titles from FFmpeg's metadata export."""
    report = run(
        "-v",
        "error",
        "-i",
        path,
        "-map_metadata",
        0,
        "-map_chapters",
        0,
        "-f",
        "ffmetadata",
        "-",
    ).stdout.decode("utf-8", errors="replace")
    result = []
    fields = None
    for line in re.findall(r"(?:\\[\s\S]|[^\\\n])+", report):
        if line.startswith("["):
            if fields is not None:
                result.append(_chapter(fields))
            fields = {} if line == "[CHAPTER]" else None
        elif fields is not None and "=" in line:
            key, value = line.split("=", 1)
            fields[key] = re.sub(r"\\([\s\S])", r"\1", value)
    if fields is not None:
        result.append(_chapter(fields))
    return result


def logo_image(path):
    """Load a caller's mark, preserving transparency and aspect ratio."""
    from PIL import Image

    with Image.open(path) as source:
        image = source.convert("RGBA")
    image.thumbnail((LOGO_WIDTH, LOGO_HEIGHT), Image.Resampling.LANCZOS)
    return image
