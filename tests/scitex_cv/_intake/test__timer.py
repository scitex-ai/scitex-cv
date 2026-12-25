"""The units, written to a real folder. systemctl is not called."""

import shutil
import subprocess
from contextlib import suppress

import pytest

from scitex_cv._intake._timer import (
    MARKER,
    UNIT,
    _executable,
    _quote,
    install_timer,
    plan_timer,
    remove_timer,
)


@pytest.fixture
def plan(tmp_path, configure):
    config = configure(timer={"every": "7min", "after": ["ocr-server.service"]})
    return plan_timer(config, tmp_path / "units")


def test_planning_writes_nothing(plan):
    # Arrange
    folder = plan.folder
    # Act
    exists = folder.exists()
    # Assert
    assert exists is False


def test_the_service_runs_the_intake_with_this_config(plan, tmp_path):
    # Arrange
    expected = f'"intake" "run" "--config" "{tmp_path}/config.yaml"'
    # Act
    service = plan.service
    # Assert
    assert expected in service


def test_the_settings_reach_the_units(plan):
    # Arrange
    expected = ("OnUnitActiveSec=7min", "Wants=ocr-server.service")
    # Act
    text = plan.timer + plan.service
    # Assert
    assert all(line in text for line in expected)


def _verify(*units) -> int:
    words = ["systemd-analyze", "--user", "verify", *map(str, units)]
    return subprocess.run(words, capture_output=True).returncode


@pytest.fixture
def verify(tmp_path):
    """``_verify``, once it has shown that it can tell good units from bad."""
    if shutil.which("systemd-analyze") is None:
        pytest.skip("needs systemd")
    for name, program in (("good", "/bin/true"), ("bad", "no/path")):
        text = f"[Service]\nExecStart={program}\n"
        (tmp_path / f"{name}.service").write_text(text)
    if _verify(tmp_path / "good.service") or not _verify(tmp_path / "bad.service"):
        pytest.skip("systemd-analyze cannot tell good units from bad ones here")
    yield _verify


def test_systemd_accepts_the_units(tmp_path, configure, verify):
    # Arrange -- the program is one that exists, whatever is installed here.
    plan = plan_timer(configure(timer={"every": "7min"}), tmp_path / "units")
    install_timer(plan, enable=False)
    line = f"ExecStart={_quote(_executable())}"
    service = plan.service.replace(line, 'ExecStart="/bin/true"')
    (plan.folder / f"{UNIT}.service").write_text(service)
    # Act
    code = verify(*plan.files)
    # Assert
    assert code == 0


def test_a_foreign_unit_is_not_overwritten(plan):
    # Arrange
    plan.folder.mkdir()
    foreign = next(iter(plan.files))
    foreign.write_text("[Unit]\n")
    # Act
    with suppress(FileExistsError):
        install_timer(plan, enable=False)
    # Assert
    assert [p.read_text() for p in plan.folder.iterdir()] == ["[Unit]\n"]


def test_remove_deletes_what_install_wrote(plan):
    # Arrange
    install_timer(plan, enable=False)
    # Act
    remove_timer(plan.folder, disable=False)
    # Assert
    assert list(plan.folder.iterdir()) == []


def test_every_unit_carries_the_marker(plan):
    # Arrange
    texts = plan.files.values()
    # Act
    marked = [text.startswith(MARKER) for text in texts]
    # Assert
    assert marked == [True, True]


def test_systemd_specifiers_in_a_path_are_escaped():
    # Arrange
    path = '/a%b $c"'
    # Act
    quoted = _quote(path)
    # Assert
    assert quoted == '"/a%%b $$c\\""'
