"""The word list for the command-line audit is shipped, and is the one of the repository."""

from importlib.resources import files
from pathlib import Path


def test_the_shipped_word_list_is_that_of_the_repository():
    # Arrange
    ours = Path(__file__).parents[2] / ".scitex/dev/cli-audit-dict.yaml"
    # Act
    shipped = files("scitex_cv") / "_cli_audit_dict.yaml"
    # Assert
    assert shipped.read_text(encoding="utf-8") == ours.read_text(encoding="utf-8")
