"""Checks measured on the finished film rather than on the storyboard."""

import math
import re
from fractions import Fraction

import numpy as np
from PIL import Image

from ._media import (
    BRIDGE,
    CUE,
    FPS,
    HEIGHT,
    LOGO_MARGIN,
    LOUDNESS,
    RATE,
    WIDTH,
    ffmpeg,
    logo_image,
    probe,
    run,
)


def _frame(path, at):
    data = ffmpeg(
        "-ss",
        f"{at:.3f}",
        "-i",
        path,
        "-map",
        "0:v:0",
        "-frames:v",
        1,
        "-vf",
        f"scale={WIDTH}:{HEIGHT}",
        "-threads:v",
        1,
        "-f",
        "rawvideo",
        "-pix_fmt",
        "gray",
        "-",
    )
    if data:
        return np.frombuffer(data, dtype=np.uint8).reshape(HEIGHT, WIDTH)
    return None


def _cue_matches(path, start):
    raw = ffmpeg(
        "-ss",
        start,
        "-i",
        path,
        "-t",
        BRIDGE,
        "-map",
        "0:a:0",
        "-ac",
        1,
        "-ar",
        RATE,
        "-f",
        "f32le",
        "-",
    )
    audio = np.frombuffer(raw, dtype="<f4")
    for i, (onset, pitch) in enumerate(CUE):
        stop = CUE[i + 1][0] if i + 1 < len(CUE) else onset + 0.2
        window = audio[round((onset + 0.015) * RATE) : round(stop * RATE)]
        if len(window) < RATE / 12 or np.abs(window).max() < 0.001:
            return False
        power = np.abs(np.fft.rfft(window * np.hanning(len(window)))) ** 2
        freqs = np.fft.rfftfreq(len(window), 1 / RATE)
        bands = [power[np.abs(freqs - freq) < 25].sum() for _, freq in CUE]
        if bands[i] < 0.2 * power.sum() or bands[i] <= bands[1 - i]:
            return False
    return True


def _logo_template(path):
    logo = logo_image(path)
    image = Image.new("RGB", logo.size, "white")
    image.paste(logo, mask=logo.getchannel("A"))
    template = np.asarray(image.convert("L"), dtype=np.float32)
    if float(template.std()) < 2:
        raise ValueError("Logo needs visible contrast against white")
    return template


def _matches_logo(frame, template):
    height, width = template.shape
    x, y = WIDTH - LOGO_MARGIN - width, (100 - height) // 2
    observed = frame[y : y + height, x : x + width].astype(np.float32)
    similarity = (
        np.corrcoef(observed.ravel(), template.ravel())[0, 1] if observed.std() else 0
    )
    return similarity >= 0.75


def _chapter_issues(path, chapters, has_audio, template):
    for chapter in chapters:
        start, end = float(chapter["start_time"]), float(chapter["end_time"])
        title = chapter.get("tags", {}).get("title", "")
        label = f"{start:.2f}s ({title})"
        if end < start + BRIDGE + 1 / FPS:
            yield f"{label}: chapter is too short for a bridge and scene"
            continue
        first, last = _frame(path, start + 0.08), _frame(path, start + BRIDGE - 0.12)
        if first is None or last is None:
            yield f"{label}: chapter bridge frames are missing"
            continue
        border = np.concatenate(
            (
                first[:50].ravel(),
                first[-50:].ravel(),
                first[:, :50].ravel(),
                first[:, -50:].ravel(),
            )
        )
        dark = (first < 100).sum()
        if np.percentile(border, 1) < 235 or dark < 200 or (first < 200).mean() > 0.12:
            yield f"{label}: expected a white bridge with a visible title"
        elif np.abs(first.astype(np.int16) - last).mean() > 1:
            yield f"{label}: chapter bridge changes before it ends"
        if has_audio and not _cue_matches(path, start):
            yield f"{label}: expected both bridge cue tones in order"
        if template is not None:
            if _matches_logo(first, template):
                yield f"{label}: logo is visible on the bridge"
            sample = min(start + BRIDGE + 0.4, (start + BRIDGE + end) / 2)
            frame = _frame(path, sample)
            if frame is None or not _matches_logo(frame, template):
                yield f"{label}: expected the supplied logo at the top right"


def _audio_issues(path, channels):
    args = ["-hide_banner", "-nostats", "-i", path, "-map", "0:a:0", "-af"]
    report = run("ffmpeg", *args, "ebur128", "-f", "null", "-").stderr.decode()
    values = re.findall(r"I:\s+(-?[\d.]+|-[Ii]nf) LUFS", report)
    if values and abs(float(values[-1]) - LOUDNESS) > 2:
        yield f"Audio measures {values[-1]} LUFS, expected about {LOUDNESS} LUFS"
    if channels != 2:
        yield "Expected two matching audio channels"
        return
    report = run(
        "ffmpeg",
        *args,
        "pan=mono|c0=c0-c1,volumedetect",
        "-f",
        "null",
        "-",
    ).stderr.decode()
    values = re.findall(r"max_volume: (-?[\d.]+) dB", report)
    if values and float(values[-1]) > -40:
        yield "Left and right audio channels differ"


def _picture_issues(path, end):
    report = run(
        "ffmpeg",
        "-hide_banner",
        "-nostats",
        "-i",
        path,
        "-map",
        "0:v:0",
        "-filter_threads",
        1,
        "-vf",
        "fps=5,scale=320:-2,freezedetect=n=-60dB:d=7,signalstats,"
        "metadata=print:key=lavfi.signalstats.YAVG:file=-",
        "-f",
        "null",
        "-",
    )
    events = re.findall(r"freeze_(start|duration): ([\d.]+)", report.stderr.decode())
    start = None
    for event, value in events:
        if event == "start":
            start = float(value)
        elif start is not None:
            yield f"{start:.1f}–{start + float(value):.1f}s: picture stays still"
            start = None
    if start is not None:
        yield f"{start:.1f}–{end:.1f}s: picture stays still"
    values = re.findall(
        r"pts_time:([\d.]+)\s+lavfi\.signalstats\.YAVG=([\d.]+)",
        report.stdout.decode(),
    )
    start = None
    for at, brightness in [(float(a), float(b)) for a, b in values] + [(end, 255)]:
        if brightness < 150:
            start = at if start is None else start
        elif start is not None:
            if at - start >= 2:
                yield f"{start:.1f}–{at:.1f}s: picture remains dark"
            start = None


def inspect_film(path, *, logo=None):
    """Return quality findings for an MP4, optionally verifying a supplied logo.

    Checks picture size and rate, chapter bridges, sound cues, loudness,
    matching stereo, and prolonged dark or still stretches. An empty list
    means the measured checks passed. FFmpeg and ffprobe must be on PATH.
    """
    data = probe(path)
    video = next((s for s in data["streams"] if s["codec_type"] == "video"), None)
    audio = next((s for s in data["streams"] if s["codec_type"] == "audio"), None)
    findings = []
    if video is None:
        findings.append("Video stream is missing")
    else:
        if (video.get("width"), video.get("height")) != (WIDTH, HEIGHT):
            findings.append(f"Expected a {WIDTH}×{HEIGHT} frame")
        rate = video.get("avg_frame_rate", "0/0")
        if rate == "0/0" or not math.isclose(float(Fraction(rate)), FPS, abs_tol=0.01):
            findings.append(f"Expected {FPS} frames per second, found {rate}")
    if audio is None:
        findings.append("Audio stream is missing")
    else:
        findings.extend(_audio_issues(path, audio["channels"]))
    chapters = data.get("chapters", [])
    if not chapters:
        findings.append("Chapter markers are missing")
    if video is not None:
        template = _logo_template(logo) if logo is not None else None
        findings.extend(_chapter_issues(path, chapters, audio is not None, template))
        end = float(data["format"]["duration"])
        findings.extend(_picture_issues(path, end))
    return findings
