import json

from click.testing import CliRunner

from scitex_cv._cli import main


def test_cli_can_validate_without_rendering(tmp_path):
    # Arrange
    manifest = tmp_path / "film.json"
    manifest.write_text(
        json.dumps(
            {
                "chapters": [
                    {"title": "Stage", "scenes": [{"card": "Sample", "say": "Sample"}]}
                ]
            }
        ),
        encoding="utf-8",
    )
    # Act
    result = CliRunner().invoke(
        main, ["film", "build", str(manifest), str(tmp_path / "out"), "--dry-run"]
    )
    # Assert
    assert result.output == "1 chapters ready to render\n"
