"""The settings, read from real files."""

import pytest
import yaml

from scitex_cv._intake._config import EXAMPLE, ConfigError, config_path, load_config


def _refusal(path) -> str:
    """What the user is told, "" when the settings are accepted."""
    try:
        load_config(path)
    except ConfigError as exc:
        return str(exc)
    return ""


def _write(tmp_path, text):
    path = tmp_path / "config.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def test_the_shipped_example_is_valid(tmp_path):
    # Arrange
    path = _write(tmp_path, EXAMPLE)
    # Act
    config = load_config(path)
    # Assert
    assert [source.name for source in config.sources] == ["nas", "laptop", "local"]


def test_a_missing_file_is_named(tmp_path):
    # Arrange
    path = tmp_path / "none.yaml"
    # Act
    told = _refusal(path)
    # Assert
    assert str(path) in told


@pytest.mark.parametrize(
    "change",
    [
        {"sources": []},
        {"sources": [{"name": "a/b", "path": "/x"}]},
        {"sources": [{"name": "a", "path": "relative"}]},
        {"sources": [{"name": "a", "path": "/x"}, {"name": "a", "path": "/y"}]},
        {"sources": [{"name": "a", "path": "/x", "host": "-oProxyCommand=x"}]},
        {"root": "relative"},
        {"sorces": []},
        {"publish": {"path": "/x"}},
        {"publish": {"host": "h", "path": "/x", "folder_mode": 750}},
        {"publish": {"host": "h", "path": "/x", "folder_mode": "0500"}},
        {"timer": {"every": "often"}},
        {"max_age_hours": 0},
    ],
)
def test_wrong_settings_are_refused(tmp_path, change):
    # Arrange
    intake = {"root": "/r", "sources": [{"name": "a", "path": "/x"}], **change}
    path = _write(tmp_path, yaml.safe_dump({"intake": intake}))
    # Act
    told = _refusal(path)
    # Assert
    assert told


def test_an_explicit_path_is_made_absolute():
    # Arrange
    relative = "some/config.yaml"
    # Act
    path = config_path(relative)
    # Assert
    assert path.is_absolute()


SHORT = "intake:\n  root: /r\n  sources: [{name: a, path: /x}]\n"


@pytest.mark.parametrize(
    "text, doubled",
    [
        (SHORT + EXAMPLE, "`intake`"),
        (SHORT + "  root: /other\n", "`intake.root`"),
        (SHORT.replace("path: /x", "path: /x, path: /y"), "`intake.sources.path`"),
    ],
    ids=["example added", "key", "key of a source"],
)
def test_a_key_that_is_there_twice_is_refused(tmp_path, text, doubled):
    # Arrange -- YAML would take the last one without a word.
    path = _write(tmp_path, text)
    # Act
    told = _refusal(path)
    # Assert
    assert f"{doubled} is there twice" in told


def test_sections_of_others_are_not_judged(tmp_path):
    # Arrange
    path = _write(tmp_path, "models: 1\nmodels: 2\n" + SHORT)
    # Act
    told = _refusal(path)
    # Assert
    assert told == ""
