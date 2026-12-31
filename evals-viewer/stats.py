"""Statistics of scores, and of paired differences between scores.

Intervals are 95% confidence intervals of a mean, from the normal
approximation.
"""

import math

from dataclasses import dataclass
from statistics import fmean, stdev

Z95 = 1.959964

# Differences of at most this size are equal: floating-point error.
EQUAL = 1e-9

# Bars on each side of zero in a histogram.
BARS = 10


@dataclass
class Mean:
    mean: float | None = None
    low: float | None = None
    high: float | None = None


def interval(values: list[float]) -> Mean:
    """Return the mean and its interval. No interval below two values."""
    if not values:
        return Mean()

    mean = fmean(values)
    if len(values) < 2:
        return Mean(mean)

    margin = Z95 * stdev(values) / math.sqrt(len(values))
    return Mean(mean, mean - margin, mean + margin)


def subtract(reference: dict[str, float], other: dict[str, float]) -> dict[str, float]:
    """Return other minus reference for the row ids present in both."""
    differences = {id: other[id] - value for id, value in reference.items() if id in other}
    return {id: 0.0 if abs(d) <= EQUAL else d for id, d in differences.items()}


def within(difference: float, low: float, high: float) -> bool:
    """Return True if the difference is in the bar from low to high.

    The edge closer to zero is excluded, and the other included.
    """
    if difference > 0:
        return low < difference <= high
    return low <= difference < high


def histogram(differences: list[float]) -> list[dict]:
    """Return bars of equal width on both sides of zero.

    Differences of zero are not included.
    """
    largest = max((abs(d) for d in differences), default=0)
    if not largest:
        return []

    edges = [largest * i / BARS for i in range(BARS + 1)]
    bars = [(-b, -a) for a, b in reversed(list(zip(edges, edges[1:])))] + list(zip(edges, edges[1:]))
    return [
        {"low": low, "high": high, "rows": sum(d != 0 and within(d, low, high) for d in differences)}
        for low, high in bars
    ]
