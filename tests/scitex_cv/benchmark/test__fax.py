#!/usr/bin/env python3
"""Tests for scitex_cv.benchmark._fax (degradation is seeded and recorded)."""

import numpy as np
import pytest

from scitex_cv.benchmark._fax import (
    LEVELS,
    band_shifts,
    binarize,
    degrade,
    line_errors,
    sample_params,
    skew,
    speckle,
    standard_mode,
)


@pytest.fixture
def page():
    img = np.full((400, 300, 3), 255, np.uint8)
    img[100:110, 50:250] = 0  # a black bar
    return img


def _degrade(page, level, seed=7):
    rng = np.random.default_rng(seed)
    return degrade(page, sample_params(level, rng), rng)


@pytest.mark.parametrize("level", LEVELS)
def test_degrade_same_seed_gives_identical_page(page, level):
    # Arrange
    first, _ = _degrade(page, level)
    # Act
    second, _ = _degrade(page, level)
    # Assert
    assert np.array_equal(first, second)


@pytest.mark.parametrize("level", LEVELS)
def test_degrade_keeps_page_size_as_grayscale(page, level):
    # Arrange
    expected = page.shape[:2]
    # Act
    out, _ = _degrade(page, level)
    # Assert
    assert out.shape == expected


@pytest.mark.parametrize("level", LEVELS[1:])
def test_fax_levels_produce_bilevel_pages(page, level):
    # Arrange
    allowed = {0, 255}
    # Act
    out, _ = _degrade(page, level, seed=0)
    # Assert
    assert set(np.unique(out).tolist()) <= allowed


def test_sample_params_unknown_level_raises_value_error():
    # Arrange
    rng = np.random.default_rng(0)
    # Act
    call = lambda: sample_params("telex", rng)  # noqa: E731
    # Assert
    with pytest.raises(ValueError):
        call()


def test_standard_mode_doubles_every_other_scan_line():
    # Arrange
    img = np.arange(8, dtype=np.uint8).reshape(8, 1)
    # Act
    out = standard_mode(img)
    # Assert
    assert out.ravel().tolist() == [0, 0, 2, 2, 4, 4, 6, 6]


def test_skew_affine_keeps_page_centre_fixed():
    # Arrange
    img = np.full((100, 200), 255, np.uint8)
    # Act
    _, m = skew(img, 2.0)
    # Assert
    assert np.allclose(m @ np.array([100.0, 50.0, 1.0]), [100.0, 50.0], atol=1e-6)


def test_binarize_maps_dark_to_black_and_light_to_white():
    # Arrange
    img = np.array([[10, 200]], np.uint8)
    # Act
    out = binarize(img, 128)
    # Assert
    assert out.tolist() == [[0, 255]]


def test_speckle_adds_dark_pixels_to_white_page():
    # Arrange
    img = np.full((200, 200), 255, np.uint8)
    # Act
    out = speckle(img, 0.01, np.random.default_rng(1))
    # Assert
    assert out.min() == 0


def test_speckle_with_zero_fraction_leaves_page_unchanged():
    # Arrange
    img = np.full((50, 50), 255, np.uint8)
    # Act
    out = speckle(img, 0.0, np.random.default_rng(1))
    # Assert
    assert np.array_equal(out, img)


def test_line_errors_change_whole_scan_lines():
    # Arrange
    img = np.full((200, 100), 128, np.uint8)
    # Act
    out = line_errors(img, 3, np.random.default_rng(2))
    # Assert
    assert any(set(np.unique(row).tolist()) <= {0, 255} for row in out)


def test_band_shifts_preserve_page_shape():
    # Arrange
    img = np.random.default_rng(3).integers(0, 255, (200, 100)).astype(np.uint8)
    # Act
    out = band_shifts(img, 2, np.random.default_rng(3))
    # Assert
    assert out.shape == img.shape
