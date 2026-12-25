#!/usr/bin/env python3
"""The local model store: resolution, status, and fetch without network.

No monkeypatch (PA-306): environment-variable resolution is exercised in a
real child interpreter with its own environment.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys

import pytest

from scitex_cv._tables import (
    ENV_MODELS_DIR,
    MODEL_FILES,
    ModelsMissingError,
    fetch_models,
    list_models,
    models_dir,
)
from scitex_cv._tables._models import model_paths

_PROBE = "from scitex_cv._tables import models_dir; print(models_dir())"


def _models_dir_in_child(**env) -> str:
    child_env = {k: v for k, v in os.environ.items() if k != ENV_MODELS_DIR}
    child_env.update(env)
    out = subprocess.run(
        [sys.executable, "-c", _PROBE], env=child_env, capture_output=True,
        text=True, check=True,
    )
    return out.stdout.strip()


def test_explicit_dir_argument_is_used_as_given(tmp_path):
    # Arrange
    wanted = tmp_path / "arg"
    # Act
    got = models_dir(wanted)
    # Assert
    assert got == wanted


def test_env_var_selects_the_dir(tmp_path):
    # Arrange
    env = {ENV_MODELS_DIR: str(tmp_path / "env")}
    # Act
    got = _models_dir_in_child(**env)
    # Assert
    assert got == str(tmp_path / "env")


def test_default_is_under_scitex_dir(tmp_path):
    # Arrange
    env = {"SCITEX_DIR": str(tmp_path)}
    # Act
    got = _models_dir_in_child(**env)
    # Assert
    assert got == str(tmp_path / "cv" / "models")


def test_list_models_reports_every_file_missing_in_an_empty_dir(tmp_path):
    # Arrange
    empty = tmp_path
    # Act
    rows = list_models(empty)
    # Assert
    assert sorted((r["role"], r["present"]) for r in rows) == [
        ("cls", False), ("det", False), ("rec", False), ("table", False)
    ]


def test_every_model_is_apache_licensed(tmp_path):
    # Arrange
    rows = list_models(tmp_path)
    # Act
    licences = {r["licence"].split()[0] for r in rows}
    # Assert
    assert licences == {"Apache-2.0"}


def test_model_paths_names_the_fetch_command(tmp_path):
    # Arrange
    empty = tmp_path
    # Act
    try:
        model_paths(empty)
        err = None
    except ModelsMissingError as e:
        err = e
    # Assert
    assert "scitex-cv models fetch" in str(err)


@pytest.mark.skipif(
    not all(m["present"] for m in list_models()),
    reason="models not fetched into the default dir: run `scitex-cv models fetch`",
)
def test_fetch_keeps_valid_files_without_network(tmp_path):
    # Arrange
    src = models_dir()
    for m in MODEL_FILES.values():
        shutil.copyfile(src / m.filename, tmp_path / m.filename)
    # Act
    report = fetch_models(tmp_path)
    # Assert
    assert [r["action"] for r in report] == ["kept"] * len(MODEL_FILES)
