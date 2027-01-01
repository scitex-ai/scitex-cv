#!/usr/bin/env python3
"""The ``scitex-cv`` CLI, driven through Click's runner (real commands)."""

from __future__ import annotations

import json

from click.testing import CliRunner

from scitex_cv._cli import main


def test_help_lists_the_noun_groups():
    # Arrange
    runner = CliRunner()
    # Act
    r = runner.invoke(main, ["--help"])
    # Assert
    assert all(noun in r.output for noun in ("tables", "models", "dev", "mcp"))


def test_help_recursive_reaches_the_leaf_commands():
    # Arrange
    runner = CliRunner()
    # Act
    r = runner.invoke(main, ["--help-recursive"])
    # Assert
    assert "scitex-cv tables read" in r.output


def test_tables_repair_opencv_is_available_from_the_cli():
    # Arrange
    runner = CliRunner()
    # Act
    result = runner.invoke(main, ["tables", "repair-opencv", "--help"])
    # Assert
    assert result.exit_code == 0


def test_models_list_exits_nonzero_when_files_are_missing(tmp_path):
    # Arrange
    runner = CliRunner()
    # Act
    r = runner.invoke(main, ["models", "list", "--dir", str(tmp_path)])
    # Assert
    assert (r.exit_code, r.output.count("MISSING")) == (1, 4)


def test_models_list_json(tmp_path):
    # Arrange
    runner = CliRunner()
    # Act
    r = runner.invoke(main, ["models", "list", "--dir", str(tmp_path), "--json"])
    # Assert
    assert [x["present"] for x in json.loads(r.output)] == [False] * 4


def test_tables_read_reports_missing_models_as_a_clean_error(tmp_path):
    # Arrange — without the extra this is an ImportError, without models a
    # missing-file error; either way a CLI error, never a traceback.
    from PIL import Image

    img = tmp_path / "blank.png"
    Image.new("RGB", (40, 20), "white").save(img)
    runner = CliRunner()
    # Act
    r = runner.invoke(
        main, ["tables", "read", str(img), "--no-detect", "--models-dir", str(tmp_path)]
    )
    # Assert
    assert (r.exit_code, r.output.startswith("Error:")) == (1, True)


def test_dev_list_python_apis_includes_read_tables():
    # Arrange
    runner = CliRunner()
    # Act
    r = runner.invoke(main, ["dev", "list-python-apis", "--json"])
    # Assert
    assert {"read_tables", "load"} <= {x["name"] for x in json.loads(r.output)}


def test_mcp_list_tools_is_empty():
    # Arrange
    runner = CliRunner()
    # Act
    r = runner.invoke(main, ["mcp", "list-tools", "--json"])
    # Assert
    assert json.loads(r.output) == []


def test_skills_list_includes_the_table_reader_page():
    # Arrange
    runner = CliRunner()
    # Act
    r = runner.invoke(main, ["skills", "list", "--json"])
    # Assert
    assert "05_read-tables" in json.loads(r.output)


def test_skills_install_copies_pages(tmp_path):
    # Arrange
    runner = CliRunner()
    # Act
    runner.invoke(main, ["skills", "install", "--dest", str(tmp_path)])
    # Assert
    assert (tmp_path / "05_read-tables.md").is_file()
