"""Check and repair the OpenCV wheels that share the cv2 namespace."""

import subprocess
import sys
import warnings
from importlib import metadata
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory

HEADLESS_CONTRIB = "opencv-contrib-python-headless"
OPENCV_WHEELS = (
    "opencv-python",
    "opencv-python-headless",
    "opencv-contrib-python",
    HEADLESS_CONTRIB,
)
REPAIR_COMMAND = "scitex-cv tables repair-opencv"
REPAIR_HINT = f"In a dedicated table-reading virtual environment, run: {REPAIR_COMMAND}"


def _installed_opencv():
    installed = {}
    for wheel in OPENCV_WHEELS:
        try:
            installed[wheel] = metadata.distribution(wheel)
        except metadata.PackageNotFoundError:
            continue
    return installed


def _opencv_conflict() -> str | None:
    installed = _installed_opencv()
    if len(installed) > 1:
        names = ", ".join(installed)
        return f"Multiple OpenCV wheels are installed: {names}. {REPAIR_HINT}"
    return None


def warn_opencv_conflict() -> None:
    """Warn about overlapping wheels using package metadata alone."""
    conflict = _opencv_conflict()
    if conflict:
        warnings.warn(conflict, RuntimeWarning, stacklevel=2)


def check_opencv() -> None:
    """Require working contrib support and reject overlapping pip wheels."""
    conflict = _opencv_conflict()
    if conflict:
        raise ImportError(conflict)

    try:
        import cv2

        cv2.ximgproc.niBlackThreshold
    except (ImportError, AttributeError) as error:
        raise ImportError(
            f"Table detection needs cv2.ximgproc.niBlackThreshold. {REPAIR_HINT}"
        ) from error


def repair_opencv(*, system: bool = False) -> None:
    """Keep one working contrib-headless wheel in the current Python prefix."""
    outside_venv = sys.prefix == sys.base_prefix
    if outside_venv and not system:
        raise ValueError(
            "Run this command inside a dedicated virtual environment. "
            "For a disposable image, pass --system explicitly."
        )

    prefix = Path(sys.prefix).resolve()
    installed = _installed_opencv()
    if any(
        not Path(dist.locate_file("")).resolve().is_relative_to(prefix)
        for dist in installed.values()
    ):
        raise ValueError("OpenCV wheels were found outside the current Python prefix.")

    python = [sys.executable, "-I"]
    pip = [*python, "-m", "pip"]
    if not outside_venv:
        pip.append("--require-virtualenv")
    if find_spec("pip") is None:
        if outside_venv:
            raise ValueError(
                "Install pip in the image's Python before running --system."
            )
        subprocess.run([*python, "-m", "ensurepip"], check=True)

    requirement = HEADLESS_CONTRIB
    if HEADLESS_CONTRIB in installed:
        requirement += f"=={installed[HEADLESS_CONTRIB].version}"

    # Get a compatible replacement before touching any installed wheels.
    with TemporaryDirectory(prefix="scitex-cv-opencv-") as folder:
        subprocess.run(
            [
                *pip,
                "download",
                "--only-binary=:all:",
                "--no-deps",
                "--dest",
                folder,
                requirement,
            ],
            check=True,
        )
        (replacement,) = Path(folder).glob("*.whl")
        if installed:
            subprocess.run([*pip, "uninstall", "-y", *installed], check=True)
        subprocess.run(
            [*pip, "install", "--no-user", "--no-deps", str(replacement)], check=True
        )

    # Check in a new interpreter so cv2 cannot come from a cached import.
    subprocess.run(
        [
            *python,
            "-c",
            "from scitex_cv._opencv import check_opencv; check_opencv()",
        ],
        check=True,
    )
