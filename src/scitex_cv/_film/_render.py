"""Storyboard rendering, playback chapters and review images."""

import json
import math
import re
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from ._media import (
    BRIDGE,
    CUE,
    FPS,
    HEIGHT,
    LOGO_MARGIN,
    LOUDNESS,
    RATE,
    WIDTH,
    duration,
    ffmpeg,
    logo_image,
    run,
)
from ._story import read_story

TOP, BOTTOM, GAP = 100, 150, 18
ROOM = (WIDTH - 2 * GAP, HEIGHT - TOP - BOTTOM - 2 * GAP)
FIT = (
    f"scale={ROOM[0]}:{ROOM[1]}:force_original_aspect_ratio=decrease:"
    "force_divisible_by=2:flags=lanczos,setsar=1"
)
PLACE = f"overlay=(W-w)/2:{TOP + GAP}+({ROOM[1]}-h)/2"
INK = "#142f49"
ENCODE = (
    "-c:v",
    "libx264",
    "-preset",
    "fast",
    "-crf",
    20,
    "-pix_fmt",
    "yuv420p",
    "-threads:v",
    2,
    "-c:a",
    "pcm_s16le",
    "-ar",
    RATE,
    "-ac",
    2,
)
BEFORE, AFTER = 0.3, 0.5
SILENCE = ("-f", "lavfi", "-i", f"anullsrc=r={RATE}:cl=stereo")


def _label(draw, text, xy, size, font, *, anchor="mm", width=WIDTH - 80):
    if not text:
        return
    for size in range(size, 15, -1):
        try:
            face = ImageFont.truetype(str(font or "DejaVuSans.ttf"), size)
        except OSError:
            if font:
                raise
            face = ImageFont.load_default(size=size)
        left, top, right, bottom = draw.multiline_textbbox(
            (0, 0), text, font=face, align="center"
        )
        if right - left <= width and bottom - top <= size * 3:
            break
    else:
        raise ValueError(f"Text does not fit the film layout: {text!r}")
    draw.multiline_text(xy, text, font=face, fill=INK, anchor=anchor, align="center")


def _page(story, output, chapter=None, scene=None, index=0, prior=None):
    canvas = Image.new("RGB", (WIDTH, HEIGHT), "white")
    draw = ImageDraw.Draw(canvas)
    if scene is not None:
        mark = logo_image(story.logo) if story.logo else None
        if mark:
            canvas.paste(
                mark, (WIDTH - LOGO_MARGIN - mark.width, (TOP - mark.height) // 2), mark
            )
        title = f"{chapter.title}  {chapter.ref}".strip()
        _label(draw, title, (28, TOP // 2), 36, story.font, anchor="lm", width=750)
        note = scene.note
        if scene.speed > 1:
            note = f"{note}\n{scene.speed:g}× playback".strip()
        if (
            prior
            and scene.kind == prior.kind == "video"
            and scene.sources == prior.sources
        ):
            gap = scene.start - (prior.stop if prior.stop is not None else scene.start)
            if gap >= 2:
                note = f"{note}\n{gap:.0f} seconds skipped".strip()
        right = WIDTH - (mark.width + LOGO_MARGIN + 22 if mark else 28)
        _label(
            draw,
            note,
            (right, TOP // 2),
            24,
            story.font,
            anchor="rm",
            width=right - 800,
        )
        draw.line((0, TOP, WIDTH, TOP), fill="#d5dde5", width=2)
        draw.line((0, HEIGHT - BOTTOM, WIDTH, HEIGHT - BOTTOM), fill="#d5dde5", width=2)
        _label(draw, scene.caption, (WIDTH // 2, HEIGHT - 95), 40, story.font)
        if scene.card:
            _label(draw, scene.card, (WIDTH // 2, HEIGHT // 2), 70, story.font)
        y = HEIGHT - 32
    elif chapter is not None:
        _label(draw, chapter.title, (WIDTH // 2, HEIGHT // 2), 76, story.font)
        _label(draw, chapter.ref, (WIDTH // 2, HEIGHT // 2 + 100), 36, story.font)
        y = HEIGHT // 2 + 160
    else:
        _label(draw, story.credits, (WIDTH // 2, HEIGHT // 2), 44, story.font)
        canvas.save(output)
        return
    count = len(story.chapters)
    for n in range(count):
        left = 120 + n * (WIDTH - 240) // count
        right = 120 + (n + 1) * (WIDTH - 240) // count - min(8, (WIDTH - 240) // count)
        draw.rectangle((left, y, right, y + 8), fill=INK if n == index else "#d5dde5")
    canvas.save(output)


def _loop(path):
    return ("-loop", 1, "-framerate", FPS, "-i", path)


def _visual(scene, first, *, still=False, seconds=0, clip_time=0):
    """Return input arguments and the graph for one composited scene."""
    if scene.kind == "card":
        return [], "[0:v]null[v]"
    if scene.kind == "video":
        args = ["-ss", scene.start]
        if not still:
            args.extend(("-t", f"{clip_time:.6f}"))
        args.extend(("-i", scene.sources[0]))
        timing = "" if still else f"setpts=(PTS-STARTPTS)/{scene.speed},fps={FPS},"
        hold = "" if still else "tpad=stop=-1:stop_mode=clone,"
        return args, f"[{first}:v]{timing}{hold}{FIT}[s];[0:v][s]{PLACE}[v]"

    sources = scene.sources[-1:] if still else scene.sources
    args, graph, base = [], [], "0:v"
    for i, path in enumerate(sources):
        args.extend(_loop(path))
        fade = (
            f",format=yuva420p,fade=t=in:st={seconds * i / len(sources):.3f}:d=0.4:alpha=1"
            if i
            else ""
        )
        graph.extend(
            (
                f"[{first + i}:v]{FIT},format=rgba{fade}[s{i}]",
                f"[{base}][s{i}]{PLACE}[v{i}]",
            )
        )
        base = f"v{i}"
    return args, ";".join([*graph, f"[{base}]null[v]"])


def _write_segment(
    page, target, seconds, audio=SILENCE, visual=(), graph="[0:v]null[v]"
):
    filters = (
        graph
        + ";[1:a:0]aformat=sample_fmts=fltp:channel_layouts=mono,adelay=300,apad[a]"
    )
    # The chapter cue is already timed within the bridge.
    if audio[0] == "-f":
        filters = graph + ";[1:a:0]anull[a]"
    ffmpeg(
        *_loop(page),
        *audio,
        *visual,
        "-filter_complex",
        filters,
        "-map",
        "[v]",
        "-map",
        "[a]",
        "-r",
        FPS,
        "-t",
        seconds,
        *ENCODE,
        target,
    )


def _cue():
    wave = "+".join(
        f"0.05*sin(2*PI*{pitch}*t)*exp(-7*max(t-{start},0))*"
        f"min(1,max(t-{start},0)/0.008)"
        for start, pitch in CUE
    )
    return ("-f", "lavfi", "-i", f"aevalsrc=exprs='{wave}|{wave}':s={RATE}")


def _stamp(ms):
    return (
        f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02},{ms % 1000:03}"
    )


def _metadata_text(text):
    return re.sub(r"([=;#\\\n])", r"\\\1", text)


def _review_sheet(segments, folder):
    thumb = (480, 270)
    sheet = Image.new(
        "RGB", (2 * thumb[0] + 8, (thumb[1] + 8) * len(segments)), "white"
    )
    path = folder / "edge.png"
    for row, (segment, frames) in enumerate(segments):
        for column, index in enumerate((0, frames - 1)):
            ffmpeg(
                "-ss",
                index / FPS,
                "-i",
                segment,
                "-frames:v",
                1,
                "-vf",
                f"scale={thumb[0]}:{thumb[1]}",
                "-threads:v",
                1,
                path,
            )
            with Image.open(path) as frame:
                sheet.paste(
                    frame.convert("RGB"),
                    (column * (thumb[0] + 8), row * (thumb[1] + 8)),
                )
            path.unlink()
    sheet.save(folder / "edges.png")


def _loudnorm_stats(report):
    """Read FFmpeg's loudnorm measurements from its diagnostic output."""
    stats, _ = json.JSONDecoder().raw_decode(report[report.rindex("{") :])
    return stats


def _assemble(story, folder):
    frame_ms = 1000 // FPS
    cursor, files, scenes, subtitles, chapters = 0, [], [], [], []
    for i, chapter in enumerate(story.chapters):
        page = folder / "page.png"
        _page(story, page, chapter, index=i)
        clip = folder / f"chapter-{i}.mkv"
        _write_segment(page, clip, BRIDGE, _cue())
        files.append(clip)
        start = cursor
        cursor += BRIDGE * 1000
        prior = None
        for j, scene in enumerate(chapter.scenes):
            _page(story, page, chapter, scene, i, prior)
            prior = scene
            audio = SILENCE
            seconds = scene.seconds
            if scene.audio:
                audio = ("-i", scene.audio)
                seconds = max(seconds, BEFORE + duration(scene.audio, "audio") + AFTER)
            clip_time = 0
            if scene.kind == "video":
                source_duration = duration(scene.sources[0], "video")
                stop = source_duration if scene.stop is None else scene.stop
                if stop > source_duration + 1 / FPS or stop - scene.start < 1 / FPS:
                    raise ValueError(
                        f"Chapter {i + 1}, scene {j + 1} video trim is out of range"
                    )
                clip_time = stop - scene.start
                seconds = max(seconds, clip_time / scene.speed)
            frames = math.ceil(seconds * FPS)
            args, graph = _visual(scene, 2, seconds=frames / FPS, clip_time=clip_time)
            clip = folder / f"scene-{i}-{j}.mkv"
            _write_segment(page, clip, frames / FPS, audio, args, graph)
            files.append(clip)
            scenes.append((clip, frames))
            end = cursor + frames * frame_ms
            caption = re.sub(
                r"\n[ \t]*\n+", "\n", scene.caption.strip().replace("\r", "")
            )
            subtitles.append(
                f"{len(subtitles) + 1}\n{_stamp(cursor)} --> {_stamp(end)}\n{caption}\n\n"
            )
            cursor = end
        chapters.append(
            {"title": chapter.title, "start": start / 1000, "end": cursor / 1000}
        )

    if story.credits:
        _page(story, page)
        clip = folder / "credits.mkv"
        _write_segment(page, clip, 4)
        files.append(clip)
        chapters[-1]["end"] += 4

    _review_sheet(scenes, folder)
    concat = folder / "segments.txt"
    concat.write_text("".join(f"file '{p.name}'\n" for p in files), encoding="utf-8")
    meta = folder / "metadata.txt"
    header = ";FFMETADATA1\n"
    if story.credits:
        header += f"comment={_metadata_text(story.credits)}\n"
    meta.write_text(
        header
        + "".join(
            f"[CHAPTER]\nTIMEBASE=1/1000\nSTART={round(ch['start'] * 1000)}\n"
            f"END={round(ch['end'] * 1000)}\ntitle={_metadata_text(ch['title'])}\n"
            for ch in chapters
        ),
        encoding="utf-8",
    )
    normalizer = f"loudnorm=I={LOUDNESS}:TP=-2"
    analysis = run(
        "-hide_banner",
        "-nostats",
        "-f",
        "concat",
        "-i",
        concat,
        "-map",
        "0:a:0",
        "-af",
        f"{normalizer}:print_format=json",
        "-f",
        "null",
        "-",
    ).stderr.decode()
    stats = _loudnorm_stats(analysis)
    normalizer += (
        f":measured_I={stats['input_i']}:measured_TP={stats['input_tp']}"
        f":measured_LRA={stats['input_lra']}:measured_thresh={stats['input_thresh']}"
        f":offset={stats['target_offset']}"
    )
    ffmpeg(
        "-f",
        "concat",
        "-i",
        concat,
        "-f",
        "ffmetadata",
        "-i",
        meta,
        "-map",
        "0:v:0",
        "-map",
        "0:a:0",
        "-map_metadata",
        1,
        "-map_chapters",
        1,
        "-c:v",
        "copy",
        "-af",
        normalizer,
        "-ar",
        RATE,
        "-c:a",
        "aac",
        "-b:a",
        "160k",
        "-aac_pns",
        0,
        "-aac_is",
        0,
        "-movflags",
        "+faststart",
        folder / "film.mp4",
    )
    (folder / "film.srt").write_text("".join(subtitles), encoding="utf-8")
    (folder / "chapters.json").write_text(
        json.dumps(chapters, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def build_film(manifest, output_dir):
    """Build a 1080p MP4 from a JSON storyboard and return the movie path.

    The storyboard contains chapters with title and scenes. Each scene has say
    and one of image, video, steps (image paths), or card (display text).
    Optional audio is read from a local file. Video scenes may set from, to and
    speed. seconds sets a minimum scene length. All asset paths are relative
    to the manifest, including the optional top-level logo and font.
    The output directory also receives SRT, chapter JSON and a review sheet.
    """
    story = read_story(manifest)
    output = Path(output_dir).resolve()
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output) as temp:
        folder = Path(temp)
        _assemble(story, folder)
        for name in ("film.srt", "chapters.json", "edges.png", "film.mp4"):
            (folder / name).replace(output / name)
    return output / "film.mp4"


def film_stills(manifest, output_dir):
    """Render storyboard preview PNGs and return their paths in playback order."""
    story = read_story(manifest)
    output = Path(output_dir).resolve()
    output.mkdir(parents=True, exist_ok=True)
    result = []
    with tempfile.TemporaryDirectory(dir=output) as temp:
        page = Path(temp) / "page.png"
        rendered = Path(temp) / "preview.png"
        for i, chapter in enumerate(story.chapters):
            path = output / f"{i + 1:02d}-bridge.png"
            _page(story, path, chapter, index=i)
            result.append(path)
            prior = None
            for j, scene in enumerate(chapter.scenes):
                path = output / f"{i + 1:02d}-{j + 1:02d}.png"
                _page(story, page, chapter, scene, i, prior)
                prior = scene
                args, graph = _visual(scene, 1, still=True)
                ffmpeg(
                    *_loop(page),
                    *args,
                    "-filter_complex",
                    graph,
                    "-map",
                    "[v]",
                    "-frames:v",
                    1,
                    "-threads:v",
                    1,
                    rendered,
                )
                if not rendered.exists():
                    raise ValueError(
                        f"No preview frame at chapter {i + 1}, scene {j + 1}"
                    )
                rendered.replace(path)
                result.append(path)
        if story.credits:
            path = output / "credits.png"
            _page(story, path)
            result.append(path)
    return result
