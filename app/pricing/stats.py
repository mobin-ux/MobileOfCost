"""Robust statistics (no numpy needed)."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass


def percentile(sorted_values: Sequence[float], p: float) -> float:
    """Linear-interpolated percentile (same as numpy's default). ``sorted_values`` must be sorted."""
    if not sorted_values:
        raise ValueError("empty sequence")
    if len(sorted_values) == 1:
        return float(sorted_values[0])
    k = (len(sorted_values) - 1) * (p / 100.0)
    lo = math.floor(k)
    hi = math.ceil(k)
    if lo == hi:
        return float(sorted_values[lo])
    return sorted_values[lo] + (sorted_values[hi] - sorted_values[lo]) * (k - lo)


def median(values: Sequence[float]) -> float:
    return percentile(sorted(values), 50)


def trimmed_mean(sorted_values: Sequence[float], proportion: float = 0.1) -> float:
    n = len(sorted_values)
    cut = int(n * proportion)
    core = sorted_values[cut : n - cut] if n - 2 * cut > 0 else sorted_values
    return sum(core) / len(core)


def mad_outlier_mask(values: Sequence[float], threshold: float = 3.5, zero_band: float = 0.12) -> list[bool]:
    """True = keep. Modified Z-score (Iglewicz & Hoaglin) on log prices.

    Log scale makes the test symmetric in *ratio* (x2 and /2 are equally far), which suits prices.
    """
    n = len(values)
    if n < 4:
        return [True] * n
    logs = [math.log(v) for v in values]
    med = median(logs)
    mad = median([abs(x - med) for x in logs])
    if mad == 0:
        band = math.log(1 + zero_band)
        return [abs(x - med) <= band for x in logs]
    return [abs(0.6745 * (x - med) / mad) <= threshold for x in logs]


@dataclass
class Summary:
    n: int
    min: int
    low: int
    median: int
    high: int
    max: int
    mean: int
    dispersion: float  # IQR / median


def summarize(values: Sequence[int], p_low: float, p_avg: float, p_high: float) -> Summary:
    s = sorted(values)
    med = percentile(s, p_avg)
    q1, q3 = percentile(s, 25), percentile(s, 75)
    return Summary(
        n=len(s),
        min=int(s[0]),
        low=int(round(percentile(s, p_low))),
        median=int(round(med)),
        high=int(round(percentile(s, p_high))),
        max=int(s[-1]),
        mean=int(round(trimmed_mean(s))),
        dispersion=round((q3 - q1) / med, 4) if med else 0.0,
    )


def round_to(value: float, step: int) -> int:
    if step <= 1:
        return int(round(value))
    return int(round(value / step) * step)
