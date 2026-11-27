"""Pure deterministic indicator and geometry helpers."""

from __future__ import annotations

from typing import List, Tuple

import numpy as np
import pandas as pd

from victor_bot.models import Candle


def compute_atr(candles: List[Candle], period: int = 14) -> List[float]:
    """Compute Wilder/SMA ATR series aligned to `candles` length."""
    n = len(candles)
    if n == 0:
        return []
    trs = np.zeros(n, dtype=float)
    for i, c in enumerate(candles):
        if i == 0:
            trs[i] = c.high - c.low
        else:
            prev_close = candles[i - 1].close
            trs[i] = max(c.high - c.low, abs(c.high - prev_close), abs(c.low - prev_close))
    s = pd.Series(trs)
    atr = s.rolling(window=period, min_periods=1).mean()
    return atr.tolist()


def is_high_volatility_atr(
    atr_series: List[float],
    idx: int,
    percentile: float = 80.0,
    lookback: int = 2160,
) -> bool:
    """True if current ATR exceeds the configured percentile over trailing lookback bars."""
    if idx < 20 or idx >= len(atr_series):
        return False
    start = max(0, idx - lookback)
    window = atr_series[start : idx + 1]
    threshold = float(np.percentile(window, percentile))
    return atr_series[idx] >= threshold


def find_swing_pivots(
    candles: List[Candle],
    left: int = 3,
    right: int = 3,
) -> Tuple[List[Tuple[int, float]], List[Tuple[int, float]]]:
    """Return confirmed swing highs and swing lows as (index, price) tuples.

    Note: A pivot at index `i` is only confirmed at `i + right`, preventing lookahead.
    """
    highs: List[Tuple[int, float]] = []
    lows: List[Tuple[int, float]] = []
    n = len(candles)
    if n < left + right + 1:
        return highs, lows

    for i in range(left, n - right):
        window = candles[i - left : i + right + 1]
        if candles[i].high == max(c.high for c in window):
            highs.append((i, candles[i].high))
        if candles[i].low == min(c.low for c in window):
            lows.append((i, candles[i].low))
    return highs, lows


def nearest_round_number(price: float, grid: float) -> float:
    """Return nearest multiple of `grid` to `price`."""
    if grid <= 0:
        return price
    return round(price / grid) * grid


def is_near_round_number(price: float, grid: float, buffer: float) -> bool:
    """True if `price` sits within `buffer` of any level on `grid`."""
    if grid <= 0:
        return False
    nearest = nearest_round_number(price, grid)
    return abs(price - nearest) <= buffer
