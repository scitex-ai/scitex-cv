from scitex_cv import inspect_film
from scitex_cv._film._media import ffmpeg


def test_inspection_reports_missing_stereo_channel(tmp_path):
    # Arrange
    movie = tmp_path / "input.mp4"
    ffmpeg(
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
    )
    # Act
    findings = inspect_film(movie)
    # Assert
    assert "Expected two matching audio channels" in findings
