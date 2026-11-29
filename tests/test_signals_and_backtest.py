from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd

from victor_bot.backtest.engine import run_variant_matrix
from victor_bot.config import Settings
from victor_bot.models import Candle, Side
from victor_bot.signals.exits import compute_initial_sl
from victor_bot.signals.indicators import compute_atr
from victor_bot.signals.zones import detect_zones


def test_sl_wick_and_round_number_buffer():
    s = Settings(
        VICTOR_STANDARD_SL_DISTANCE=400.0,
        VICTOR_WICK_BUFFER_DISTANCE=75.0,
        VICTOR_ROUND_NUMBER_GRID=1000.0,
        VICTOR_ROUND_NUMBER_BUFFER=150.0,
    )
    # Entry 90400 -> base SL 90000 (right on 90000 round number!) -> adds 150 buffer -> 89850
    c = Candle(
        timestamp=datetime(2026, 11, 24, 14, 0, tzinfo=timezone.utc),
        open=90200,
        high=90450,
        low=90100,
        close=90400,
    )
    sl = compute_initial_sl(Side.BUY, 90400.0, c, s)
    assert sl == 89850.0


def test_zone_detection_requires_consolidation():
    s = Settings(VICTOR_MAX_ZONE_WIDTH=700.0, VICTOR_CONSOLIDATION_MAX_ATR_MULT=1.5)
    t0 = datetime(2026, 11, 24, 8, 0, tzinfo=timezone.utc)
    candles = [
        Candle(timestamp=t0, open=90000, high=90150, low=89950, close=90100),
        Candle(timestamp=t0 + timedelta(hours=1), open=90100, high=90200, low=90000, close=90050),
        Candle(timestamp=t0 + timedelta(hours=2), open=90050, high=90180, low=90020, close=90120),
        # Strong bullish breakout above 90200
        Candle(timestamp=t0 + timedelta(hours=3), open=90120, high=90700, low=90100, close=90650),
    ]
    atr = compute_atr(candles, period=14)
    zones = detect_zones(candles, atr, s)
    assert len(zones) >= 1
    assert zones[-1].zone_type.value == "DEMAND"


def test_backtest_variant_matrix_runs_cleanly():
    rng = np.random.default_rng(42)
    n = 400
    t0 = datetime(2026, 10, 1, 0, 0, tzinfo=timezone.utc)
    prices = 90000.0 + np.cumsum(rng.normal(0, 220, size=n))
    rows = []
    for i in range(n):
        o = prices[i - 1] if i > 0 else prices[i]
        c = prices[i]
        h = max(o, c) + abs(rng.normal(80, 50))
        l = min(o, c) - abs(rng.normal(80, 50))
        rows.append({"timestamp": t0 + timedelta(hours=i), "open": o, "high": h, "low": l, "close": c, "volume": 100.0})
    df = pd.DataFrame(rows)
    s = Settings(VICTOR_STARTING_BALANCE=10000.0, VICTOR_STANDARD_LOT=0.01)
    reports = run_variant_matrix(df, s)
    assert len(reports) == 6
    assert all(r.news_rules_backtested is False for r in reports)
