"""Validate the app registration with the SciTeX SDK."""

import pytest


def test_film_notes_app_manifest_is_accepted_by_sdk():
    # Arrange
    pytest.importorskip("scitex_sdk")
    import scitex_cv._django
    from scitex_cv._django.apps import FilmNotesAppConfig

    config = FilmNotesAppConfig("scitex_cv._django", scitex_cv._django)

    # Act
    findings = config.validate_manifest()

    # Assert
    assert findings == []
