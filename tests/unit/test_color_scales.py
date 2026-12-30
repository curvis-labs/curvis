"""The colour scales of heat maps, also as people with colour blindness see them."""

from __future__ import annotations

import numpy as np
import pytest

from curvis.charts.color_scales import (
    SCALES,
    STEPS,
    FloatArray,
    colors_at,
    luminance,
    shares,
    table,
)

SEQUENTIAL = [s.id for s in SCALES.values() if not s.diverging]
DIVERGING = [s.id for s in SCALES.values() if s.diverging]

# Machado, Oliveira & Fernandes 2009, severity 1.0 (for linear RGB).
SEEN = {
    "normal": np.eye(3),
    "protanopia": np.array(
        [
            [0.152286, 1.052583, -0.204868],
            [0.114503, 0.786281, 0.099216],
            [-0.003882, -0.048116, 1.051998],
        ]
    ),
    "deuteranopia": np.array(
        [
            [0.367322, 0.860646, -0.227968],
            [0.280085, 0.672501, 0.047413],
            [-0.011820, 0.042940, 0.968881],
        ]
    ),
    "tritanopia": np.array(
        [
            [1.255528, -0.076749, -0.178779],
            [-0.078411, 0.930809, 0.147602],
            [0.004733, 0.691367, 0.303900],
        ]
    ),
}


def lab(rgb: np.ndarray, seen: str) -> FloatArray:
    """CIE L*a*b* (D65) of 8-bit colours as seen with a type of colour blindness."""
    c = rgb.astype(np.float64) / 255.0
    linear = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    linear = np.clip(linear @ SEEN[seen].T, 0, 1)
    to_xyz = np.array(
        [
            [0.4124564, 0.3575761, 0.1804375],
            [0.2126729, 0.7151522, 0.0721750],
            [0.0193339, 0.1191920, 0.9503041],
        ]
    )
    xyz = linear @ to_xyz.T / np.array([0.95047, 1.0, 1.08883])
    f = np.where(xyz > (6 / 29) ** 3, np.cbrt(xyz), xyz / (3 * (6 / 29) ** 2) + 4 / 29)
    return np.column_stack(
        [116 * f[:, 1] - 16, 500 * (f[:, 0] - f[:, 1]), 200 * (f[:, 1] - f[:, 2])]
    )


@pytest.mark.parametrize("seen", SEEN)
@pytest.mark.parametrize("scale", SEQUENTIAL)
def test_a_sequential_scale_gets_steadily_lighter_or_darker(scale: str, seen: str) -> None:
    light = lab(table(scale), seen)[:, 0]
    steps = np.diff(light[::16]) * np.sign(light[-1] - light[0])
    assert np.all(steps > 1.0), steps
    assert abs(light[-1] - light[0]) > 60


@pytest.mark.parametrize("seen", SEEN)
@pytest.mark.parametrize("scale", DIVERGING)
def test_the_two_sides_of_a_diverging_scale_stay_apart(scale: str, seen: str) -> None:
    found = lab(table(scale), seen)
    middle = STEPS // 2
    for side in (found[: middle + 1][::-1], found[middle:]):
        assert np.all(np.diff(side[::16, 0]) < 0)  # darker away from the middle
    low, high = found[:middle], found[middle + 1 :][::-1]
    apart = np.linalg.norm(low - high, axis=1)
    assert np.all(apart[: middle * 3 // 4] > 15), apart.min()


@pytest.mark.parametrize("scale", SCALES)
def test_reversed_has_the_same_colors(scale: str) -> None:
    assert np.array_equal(table(scale, True), table(scale)[::-1])


def test_shares_are_equally_strong_on_both_sides_of_the_middle() -> None:
    values = np.array([-2.0, -1.0, 0.0, 1.0, 2.0, 8.0])
    found = shares(values, -2.0, 8.0, 0.0)
    assert found[2] == 0.5 and found[-1] == 1.0
    assert np.allclose(0.5 - found[1], found[3] - 0.5)


def test_values_beyond_the_range_get_the_end_colors() -> None:
    found = shares(np.array([-10.0, 0.0, 1.0, 10.0, -np.inf, np.inf]), 0.0, 1.0, None)
    colors = colors_at(found, "viridis", False)
    first, last = table("viridis")[0], table("viridis")[-1]
    for i, end in ((0, first), (1, first), (2, last), (3, last), (4, first), (5, last)):
        assert np.array_equal(colors[i], end)


def test_luminance_of_black_and_white() -> None:
    assert np.allclose(luminance(np.array([[0, 0, 0], [255, 255, 255]], np.uint8)), [0, 1])
