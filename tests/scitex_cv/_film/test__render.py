"""Tests using only synthetic images, clips and signals."""

import json
import shutil
import subprocess
from functools import partial

import pytest
from PIL import Image, ImageDraw

from scitex_cv import build_film, film_stills, inspect_film

requires_ffmpeg = pytest.mark.skipif(
    not all(map(shutil.which, ("ffmpeg", "ffprobe"))),
    reason="FFmpeg and ffprobe are required",
)


def _manifest(path, scenes, **settings):
    path.write_text(
        json.dumps(dict(chapters=[dict(title="Stage #1", scenes=scenes)], **settings)),
        encoding="utf-8",
    )
    return path


@pytest.fixture
def rendered(tmp_path):
    folder = tmp_path
    image = Image.new("RGB", (160, 120), "#f2f4f6")
    draw = ImageDraw.Draw(image)
    draw.rectangle((20, 30, 140, 90), fill="#00788a")
    image.save(folder / "first.png")
    draw.rectangle((40, 40, 120, 80), fill="#ffffff")
    image.save(folder / "second.png")
    image = Image.new("RGBA", (64, 64))
    ImageDraw.Draw(image).polygon([(5, 58), (29, 2), (61, 52)], fill="#313d55")
    image.save(folder / "mark.png")
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=0.75",
            str(folder / "voice.wav"),
        ],
        check=True,
    )
    movie = build_film(
        _manifest(
            folder / "film.json",
            [
                {
                    "steps": ["first.png", "second.png"],
                    "say": "Watch the shape change.",
                    "audio": "voice.wav",
                },
            ],
            logo="mark.png",
            credits="Synthetic inputs",
        ),
        folder / "output",
    )
    return movie, folder / "mark.png"


@requires_ffmpeg
def test_rendered_film_passes_inspection(rendered):
    # Arrange
    movie, logo = rendered
    # Act
    findings = inspect_film(movie, logo=logo)
    # Assert
    assert findings == []


@requires_ffmpeg
def test_preview_preserves_full_video_frame(tmp_path):
    # Arrange
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=red:size=80x160:duration=1",
            "-c:v",
            "libx264",
            str(tmp_path / "clip.mp4"),
        ],
        check=True,
    )
    manifest = _manifest(
        tmp_path / "film.json",
        [{"video": "clip.mp4", "from": 0.2, "say": "Source clip"}],
    )
    # Act
    _, preview = film_stills(manifest, tmp_path / "preview")
    with Image.open(preview) as image:
        frame = image.convert("RGB")
        pixels = (frame.getpixel((250, 500)), frame.getpixel((960, 500))[0])
    # Assert
    assert (pixels[0], pixels[1] > 240) == ((255, 255, 255), True)


def test_manifest_rejects_multiple_visual_sources(tmp_path):
    # Arrange
    manifest = _manifest(
        tmp_path / "film.json",
        [{"card": "Example", "image": "test.png", "say": "Example"}],
    )
    # Act
    render = partial(build_film, manifest, tmp_path / "output")
    # Assert
    with pytest.raises(ValueError, match="Specify exactly one"):
        render()
