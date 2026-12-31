"""The repository holds files only: a pointer to another checkout stops a release."""

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.skipif(
    shutil.which("git") is None or not (ROOT / ".git").exists(),
    reason="needs a git checkout",
)
def test_no_pointer_to_another_checkout_is_tracked():
    # Arrange
    command = ["git", "-C", str(ROOT), "ls-files", "--stage"]
    # Act
    listing = subprocess.run(command, capture_output=True, text=True, check=True)
    pointers = [x for x in listing.stdout.splitlines() if x.startswith("160000 ")]
    # Assert
    assert pointers == []
