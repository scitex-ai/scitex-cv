"""Executable discovery tests in fresh Python processes."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

from scitex_cv._film import _media

_RESOLVE = (
    "import runpy, sys; print(runpy.run_path(sys.argv[1])['ffmpeg_executable']())"
)


def test_system_ffmpeg_takes_priority(tmp_path):
    # Arrange
    name = "ffmpeg.exe" if os.name == "nt" else "ffmpeg"
    executable = tmp_path / name
    shutil.copy2(sys.executable, executable)
    env = {**os.environ, "PATH": str(tmp_path)}
    # Act
    resolved = subprocess.check_output(
        [sys.executable, "-c", _RESOLVE, _media.__file__], env=env, text=True
    ).strip()
    # Assert
    assert Path(resolved) == executable


def test_bundled_ffmpeg_is_used_when_path_has_none(tmp_path):
    # Arrange
    env = {**os.environ, "PATH": str(tmp_path)}
    code = (
        "import runpy, sys; from imageio_ffmpeg import get_ffmpeg_exe;"
        "print(runpy.run_path(sys.argv[1])['ffmpeg_executable']() == get_ffmpeg_exe())"
    )
    # Act
    resolved = subprocess.check_output(
        [sys.executable, "-c", code, _media.__file__], env=env, text=True
    ).strip()
    # Assert
    assert resolved == "True"


def test_missing_ffmpeg_reports_install_command(tmp_path):
    # Arrange
    env = {**os.environ, "PATH": str(tmp_path), "PYTHONPATH": ""}
    env.pop("IMAGEIO_FFMPEG_EXE", None)
    # Act
    result = subprocess.run(
        [sys.executable, "-S", "-c", _RESOLVE, _media.__file__],
        env=env,
        text=True,
        capture_output=True,
    )
    # Assert
    assert result.stderr.splitlines()[-1] == (
        "RuntimeError: Install FFmpeg or run pip install 'scitex-cv[film]'."
    )
