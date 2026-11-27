"""Supply and Demand zone detection with consolidation & post-news rules."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import List, Optional

from victor_bot.config import Settings
from victor_bot.models import Candle, Zone, ZoneType


def _to_utc(ts: datetime) -> datetime:
    return ts.replace(tzinfo=timezone.utc) if ts.tzinfo is None else ts.astimezone(timezone.utc)


def detect_zones(
    h1_candles: List[Candle],
    atr_series: List[float],
    settings: Settings,
    latest_news_spike_utc: Optional[datetime] = None,
) -> List[Zone]:
    """Detect valid Supply/Demand zones from closed H1 candles.

    - Requires 2-3 consolidation candles before a directional break candle.
    - Rejects zones wider than `settings.max_zone_width`.
    - Post-news rule: if `latest_news_spike_utc` is set, pre-news zones are excluded
      and the closed H1 spike candle forms the active zone.
    """
    zones: List[Zone] = []
    n = len(h1_candles)
    min_cons = settings.consolidation_min_bars
    max_cons = settings.consolidation_max_bars
    if n < min_cons + 1:
        return zones

    news_ts = _to_utc(latest_news_spike_utc) if latest_news_spike_utc else None

    for break_idx in range(max_cons, n):
        break_c = h1_candles[break_idx]
        break_ts = _to_utc(break_c.timestamp)

        # Post-news rule: ignore zones formed before the latest high-impact news event
        if news_ts is not None and break_ts < news_ts:
            continue

        # If this is the post-news spike candle itself (first closed H1 at/after news_ts)
        if news_ts is not None and break_ts >= news_ts:
            prev_ts = _to_utc(h1_candles[break_idx - 1].timestamp)
            if prev_ts < news_ts and break_c.range <= settings.max_zone_width and break_c.body_ratio >= settings.breakout_min_body_ratio:
                z_type = ZoneType.DEMAND if break_c.is_bullish else ZoneType.SUPPLY
                zones.append(
                    Zone(
                        zone_id=f"NEWS_{z_type.value}_{break_ts.strftime('%Y%m%d%H')}",
                        zone_type=z_type,
                        top=break_c.high,
                        bottom=break_c.low,
                        created_at=break_ts,
                        is_post_news=True,
                    )
                )
                continue

        # Standard consolidation + break detection
        if break_c.body_ratio < settings.breakout_min_body_ratio:
            continue

        atr_val = atr_series[break_idx] if break_idx < len(atr_series) and atr_series[break_idx] > 0 else break_c.range
        for k in range(max_cons, min_cons - 1, -1):
            cons = h1_candles[break_idx - k : break_idx]
            box_high = max(c.high for c in cons)
            box_low = min(c.low for c in cons)
            box_width = box_high - box_low
            if box_width <= 0 or box_width > settings.max_zone_width:
                continue
            if box_width > settings.consolidation_max_atr_mult * atr_val:
                continue

            # Bullish break above consolidation -> Demand zone
            if break_c.is_bullish and break_c.close > box_high:
                zones.append(
                    Zone(
                        zone_id=f"DEMAND_{break_ts.strftime('%Y%m%d%H')}",
                        zone_type=ZoneType.DEMAND,
                        top=box_high,
                        bottom=box_low,
                        created_at=break_ts,
                    )
                )
                break
            # Bearish break below consolidation -> Supply zone
            if break_c.is_bearish and break_c.close < box_low:
                zones.append(
                    Zone(
                        zone_id=f"SUPPLY_{break_ts.strftime('%Y%m%d%H')}",
                        zone_type=ZoneType.SUPPLY,
                        top=box_high,
                        bottom=box_low,
                        created_at=break_ts,
                    )
                )
                break

    return zones
