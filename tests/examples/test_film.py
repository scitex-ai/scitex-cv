"""Exercise the synthetic film example's storyboard."""

import runpy
from pathlib import Path

from scitex_cv._film._story import read_story

EXAMPLE = Path(__file__).resolve().parents[2] / "examples" / "film.py"


def test_example_creates_two_chapters(tmp_path):
    # Arrange
    make_example = runpy.run_path(str(EXAMPLE))["make_example"]
    # Act
    story = read_story(make_example(tmp_path))
    # Assert
    assert [chapter.title for chapter in story.chapters] == ["Growth", "Summary"]
