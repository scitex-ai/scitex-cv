"""``scitex-cv intake`` through Click's runner (real commands, real folders)."""

import json

import pytest
from click.testing import CliRunner

from scitex_cv._cli import main

yaml = pytest.importorskip("yaml")
pytest.importorskip("pymupdf")


@pytest.fixture
def invoke(tmp_path):
    (tmp_path / "inbox").mkdir()
    source = {"name": "local", "path": str(tmp_path / "inbox")}
    settings = {"intake": {"root": str(tmp_path / "scans"), "sources": [source]}}
    config = tmp_path / "config.yaml"
    config.write_text(yaml.safe_dump(settings))

    def call(*words):
        return CliRunner().invoke(main, ["intake", *words, "--config", str(config)])

    return call


def test_status_exits_nonzero_before_the_first_success(invoke):
    # Arrange
    words = ("status", "--json")
    # Act
    result = invoke(*words)
    # Assert
    assert (result.exit_code, json.loads(result.stdout)["healthy"]) == (1, False)


def test_status_exits_zero_after_a_run(invoke):
    # Arrange
    invoke("run")
    # Act
    result = invoke("status")
    # Assert
    assert (result.exit_code, "last success" in result.output) == (0, True)


def test_run_json_is_the_only_thing_on_stdout(invoke):
    # Arrange
    words = ("run", "--json")
    # Act
    result = invoke(*words)
    # Assert
    assert json.loads(result.stdout)["exit_code"] == 0


def test_sync_dry_run_makes_no_folder(invoke, tmp_path):
    # Arrange
    words = ("sync", "--dry-run")
    # Act
    result = invoke(*words)
    # Assert
    assert (result.exit_code, (tmp_path / "scans").exists()) == (0, False)


def test_run_dry_run_makes_no_folder(invoke, tmp_path):
    # Arrange
    words = ("run", "--dry-run")
    # Act
    result = invoke(*words)
    # Assert
    assert (result.exit_code, (tmp_path / "scans").exists()) == (0, False)


def test_install_timer_only_prints_without_yes(invoke):
    # Arrange
    words = ("install-timer",)
    # Act
    result = invoke(*words)
    # Assert
    assert (result.exit_code, "nothing written" in result.output) == (0, True)


def test_missing_settings_are_a_clean_error(tmp_path):
    # Arrange
    words = ["intake", "run", "--config", str(tmp_path / "none.yaml")]
    # Act
    result = CliRunner().invoke(main, words)
    # Assert
    assert (result.exit_code, "show-example" in result.output) == (1, True)


def test_show_example_prints_yaml():
    # Arrange
    words = ["intake", "show-example"]
    # Act
    result = CliRunner().invoke(main, words)
    # Assert
    assert "intake" in yaml.safe_load(result.output)
