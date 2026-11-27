"""Historical & live OHLCV feed handling, UTC normalization, gap detection, and spread modeling."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

import httpx
import pandas as pd

from victor_bot.config import Settings
from victor_bot.models import Candle


def normalize_utc_df(df: pd.DataFrame) -> pd.DataFrame:
    """Normalize OHLCV DataFrame timestamps to UTC, sorted ascending, deduplicated."""
    out = df.copy()
    if "timestamp" not in out.columns:
        raise ValueError("OHLCV DataFrame must contain a 'timestamp' column")

    out["timestamp"] = pd.to_datetime(out["timestamp"], utc=True)
    out = out.sort_values("timestamp").drop_duplicates(subset=["timestamp"], keep="last").reset_index(drop=True)
    for col in ("open", "high", "low", "close"):
        out[col] = out[col].astype(float)
    if "volume" not in out.columns:
        out["volume"] = 0.0
    else:
        out["volume"] = out["volume"].astype(float)
    return out


def load_ohlcv_csv(path: str | Path) -> pd.DataFrame:
    """Load historical OHLCV data from CSV with UTC normalization."""
    df = pd.read_csv(path)
    return normalize_utc_df(df)


def df_to_candles(df: pd.DataFrame) -> List[Candle]:
    """Convert normalized OHLCV DataFrame to list of Candle models."""
    candles: List[Candle] = []
    for row in df.itertuples(index=False):
        ts = row.timestamp.to_pydatetime() if hasattr(row.timestamp, "to_pydatetime") else row.timestamp
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        spread = float(row.spread) if hasattr(row, "spread") and pd.notna(row.spread) else None
        candles.append(
            Candle(
                timestamp=ts,
                open=float(row.open),
                high=float(row.high),
                low=float(row.low),
                close=float(row.close),
                volume=float(getattr(row, "volume", 0.0)),
                spread=spread,
            )
        )
    return candles


def resample_h1_to_d1(h1_df: pd.DataFrame, d1_close_hour_utc: int = 0) -> pd.DataFrame:
    """Resample H1 candles to D1 candles aligned to d1_close_hour_utc (default 00:00 UTC)."""
    df = normalize_utc_df(h1_df).set_index("timestamp")
    offset = f"{d1_close_hour_utc}h" if d1_close_hour_utc else None
    agg = df.resample("1D", offset=offset).agg(
        {
            "open": "first",
            "high": "max",
            "low": "min",
            "close": "last",
            "volume": "sum",
        }
    ).dropna(subset=["open", "high", "low", "close"])
    return agg.reset_index()


def detect_h1_gaps(h1_df: pd.DataFrame) -> List[datetime]:
    """Return list of missing H1 bar timestamps in UTC."""
    df = normalize_utc_df(h1_df)
    if len(df) < 2:
        return []
    full_range = pd.date_range(df["timestamp"].iloc[0], df["timestamp"].iloc[-1], freq="1h", tz=timezone.utc)
    existing = set(df["timestamp"])
    return [ts.to_pydatetime() for ts in full_range if ts not in existing]


def estimate_spread_usd(ts_utc: datetime, settings: Settings, observed_spread: Optional[float] = None) -> float:
    """Return observed spread if available, else weekday/weekend configured estimate."""
    if observed_spread is not None and observed_spread >= 0:
        return observed_spread
    if ts_utc.tzinfo is None:
        ts_utc = ts_utc.replace(tzinfo=timezone.utc)
    # Weekend: Saturday (5) or Sunday (6), or Friday after 21:00 UTC
    if ts_utc.weekday() in (5, 6) or (ts_utc.weekday() == 4 and ts_utc.hour >= 21):
        return settings.weekend_spread_usd
    return settings.weekday_spread_usd


def fetch_public_btc_h1(
    start_utc: datetime,
    end_utc: datetime,
    symbol: str = "BTCUSDT",
    timeout: float = 15.0,
) -> pd.DataFrame:
    """Fetch public historical H1 BTC candles from Binance spot REST API for backtesting.

    Note: Uses Binance public market data (`/api/v3/klines`) solely as a historical
    OHLCV benchmark feed when broker historical data is not yet connected.
    """
    if start_utc.tzinfo is None:
        start_utc = start_utc.replace(tzinfo=timezone.utc)
    if end_utc.tzinfo is None:
        end_utc = end_utc.replace(tzinfo=timezone.utc)

    url = "https://api.binance.com/api/v3/klines"
    rows = []
    cur_ms = int(start_utc.timestamp() * 1000)
    end_ms = int(end_utc.timestamp() * 1000)

    with httpx.Client(timeout=timeout) as client:
        while cur_ms < end_ms:
            resp = client.get(
                url,
                params={
                    "symbol": symbol,
                    "interval": "1h",
                    "startTime": cur_ms,
                    "endTime": end_ms,
                    "limit": 1000,
                },
            )
            resp.raise_for_status()
            data = resp.json()
            if not data:
                break
            for k in data:
                rows.append(
                    {
                        "timestamp": datetime.fromtimestamp(k[0] / 1000, tz=timezone.utc),
                        "open": float(k[1]),
                        "high": float(k[2]),
                        "low": float(k[3]),
                        "close": float(k[4]),
                        "volume": float(k[5]),
                    }
                )
            last_open_ms = int(data[-1][0])
            if last_open_ms <= cur_ms:
                break
            cur_ms = last_open_ms + 3600_000
            if len(data) < 1000:
                break

    if not rows:
        return pd.DataFrame(columns=["timestamp", "open", "high", "low", "close", "volume"])
    return normalize_utc_df(pd.DataFrame(rows))


def fetch_public_xauusd_h1(days: int = 180, timeout: float = 15.0) -> pd.DataFrame:
    """Fetch public historical H1 Gold (GC=F) candles from Yahoo Finance for backtesting."""
    url = "https://query1.finance.yahoo.com/v8/finance/chart/GC=F"
    with httpx.Client(timeout=timeout, headers={"User-Agent": "Mozilla/5.0"}) as client:
        resp = client.get(url, params={"interval": "1h", "range": f"{days}d"})
        resp.raise_for_status()
        payload = resp.json()["chart"]["result"][0]

    timestamps = payload.get("timestamp", [])
    quote = payload["indicators"]["quote"][0]
    opens = quote["open"]
    highs = quote["high"]
    lows = quote["low"]
    closes = quote["close"]
    volumes = quote.get("volume", [0.0] * len(timestamps))

    rows = []
    for ts, o, h, l, c, v in zip(timestamps, opens, highs, lows, closes, volumes):
        if None in (o, h, l, c):
            continue
        rows.append(
            {
                "timestamp": datetime.fromtimestamp(int(ts), tz=timezone.utc),
                "open": float(o),
                "high": float(h),
                "low": float(l),
                "close": float(c),
                "volume": float(v or 0.0),
            }
        )
    if not rows:
        return pd.DataFrame(columns=["timestamp", "open", "high", "low", "close", "volume"])
    return normalize_utc_df(pd.DataFrame(rows))
