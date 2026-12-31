import shutil
import subprocess

import pytest

from scitex_cv import inspect_film

requires_ffmpeg = pytest.mark.skipif(
    not all(map(shutil.which, ("ffmpeg", "ffprobe"))),
    reason="FFmpeg and ffprobe are required",
)


@requires_ffmpeg
def test_inspection_reports_missing_stereo_channel(tmp_path):
    # Arrange
    movie = tmp_path / "input.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=white:s=160x80:d=1",
            "-f",
            "lavfi",
            "-i",
            "anullsrc=cl=mono",
            "-shortest",
            str(movie),
        ],
        check=True,
    )
    # Act
    findings = inspect_film(movie)
    # Assert
    assert "Expected two matching audio channels" in findings
