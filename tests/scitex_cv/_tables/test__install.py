"""``rapid_table`` is imported from a place that cannot be written to."""

import os
import subprocess
import sys

import pytest

#: As the real package does it: a folder beside its code, made while it is imported.
PACKAGE = (
    "from pathlib import Path\n"
    "Path(__file__).resolve().parent.joinpath({folder!r}).mkdir(parents=True, exist_ok=True)\n"
    "READY = True\n"
)
TRY = "from scitex_cv._tables._install import import_rapid_table; print(import_rapid_table().READY)"


def _run(tmp_path, folder, mode, code=TRY):
    """Run *code* in a new process that finds a ``rapid_table`` whose folder has *mode*."""
    package = tmp_path / "rapid_table"
    package.mkdir()
    (package / "__init__.py").write_text(PACKAGE.format(folder=folder))
    package.chmod(mode)
    path = os.pathsep.join([str(tmp_path), *(p for p in sys.path if p)])
    env = {**os.environ, "PYTHONPATH": path, "PYTHONDONTWRITEBYTECODE": "1"}
    try:
        return subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True)
    finally:
        package.chmod(0o755)


needs_permissions = pytest.mark.skipif(
    os.geteuid() == 0, reason="root may write everywhere"
)


@needs_permissions
def test_plain_import_fails_from_a_read_only_place(tmp_path):
    # Arrange
    code = "import rapid_table"
    # Act
    result = _run(tmp_path, "models", 0o555, code)
    # Assert
    assert "PermissionError" in result.stderr


@needs_permissions
def test_our_import_works_from_a_read_only_place(tmp_path):
    # Arrange
    folder = "models"
    # Act
    result = _run(tmp_path, folder, 0o555)
    # Assert
    assert (result.returncode, result.stdout.strip()) == (0, "True")


@needs_permissions
def test_any_other_folder_that_cannot_be_made_is_still_an_error(tmp_path):
    # Arrange
    folder = "cache"
    # Act
    result = _run(tmp_path, folder, 0o555)
    # Assert
    assert "PermissionError" in result.stderr


def test_a_writable_place_gets_its_folder_as_before(tmp_path):
    # Arrange
    folder = "models"
    # Act
    _run(tmp_path, folder, 0o755)
    # Assert
    assert (tmp_path / "rapid_table" / "models").is_dir()


def test_creating_folders_is_as_before_after_the_import(tmp_path):
    # Arrange
    code = "from pathlib import Path; before = Path.mkdir; " + TRY + "; print(Path.mkdir is before)"
    # Act
    result = _run(tmp_path, "models", 0o755, code)
    # Assert
    assert result.stdout.split() == ["True", "True"]


@pytest.mark.parametrize("given, seen", [(None, "1"), ("0", "0")])
def test_usage_events_are_off_before_the_import_unless_the_caller_decides(tmp_path, given, seen):
    # Arrange
    (tmp_path / "rapid_table").mkdir()
    (tmp_path / "rapid_table" / "__init__.py").write_text(
        "import os\nSEEN = os.environ.get('ORT_DISABLE_TELEMETRY')\n"
    )
    env = {k: v for k, v in os.environ.items() if k != "ORT_DISABLE_TELEMETRY"}
    env["PYTHONPATH"] = os.pathsep.join([str(tmp_path), *(p for p in sys.path if p)])
    env.update({} if given is None else {"ORT_DISABLE_TELEMETRY": given})
    # Act
    result = subprocess.run(
        [sys.executable, "-c", TRY.replace("READY", "SEEN")],
        env=env, capture_output=True, text=True,
    )
    # Assert
    assert result.stdout.strip() == seen
