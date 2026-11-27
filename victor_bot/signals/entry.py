"""Deterministic 4-condition entry confirmation and do-not-enter filters."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import List, Optional, Tuple

from victor_bot.config import EntryMode, Settings
from victor_bot.models import BiasState, Candle, Direction, EntrySignal, OrderType, Side, Zone, ZoneType
from victor_bot.signals.sessions import is_trading_window_open


def _has_three_indecision_candles(recent: List[Candle], settings: Settings) -> bool:
    """True if last N candles are dojis/indecision OR alternating colors inside the zone."""
    n = settings.indecision_consecutive_bars
    if len(recent) < n:
        return False
    tail = recent[-n:]
    if all(c.body_ratio <= settings.indecision_max_body_ratio for c in tail):
        return True
    # Alternating colors (e.g., bull-bear-bull or bear-bull-bear)
    signs = [1 if c.is_bullish else (-1 if c.is_bearish else 0) for c in tail]
    if all(s != 0 for s in signs) and all(signs[i] != signs[i - 1] for i in range(1, len(signs))):
        return True
    return False


def _candle_inside_zone(c: Candle, z: Zone) -> bool:
    """True if candle physically enters the zone box."""
    return c.low <= z.top and c.high >= z.bottom


def _blow_through(c: Candle, z: Zone, side: Side) -> bool:
    """True if price blows straight through the zone without stalling/closing inside."""
    if side == Side.BUY:
        return c.high >= z.bottom and c.close < z.bottom
    return c.low <= z.top and c.close > z.top


def evaluate_entry(
    h1_candles: List[Candle],
    bias: BiasState,
    zones: List[Zone],
    settings: Settings,
    news_block_reason: Optional[str] = None,
) -> Tuple[Optional[EntrySignal], str]:
    """Evaluate the latest CLOSED H1 candle for an entry signal.

    Entry price = open of the NEXT H1 candle (approximated at close of confirmation bar
    in live/backtest handoff, filled at next bar open).
    """
    if len(h1_candles) < 3:
        return None, "Insufficient H1 history"

    if bias.direction == Direction.NONE:
        return None, f"No daily bias: {bias.reason}"

    if news_block_reason:
        return None, news_block_reason

    last_c = h1_candles[-1]
    # H1 candle closes at timestamp + 1h
    close_ts = last_c.timestamp + timedelta(hours=1)
    win_open, win_reason = is_trading_window_open(close_ts, settings)
    if not win_open:
        return None, win_reason

    intended_side = Side.BUY if bias.direction == Direction.BULLISH else Side.SELL
    target_z_type = ZoneType.DEMAND if intended_side == Side.BUY else ZoneType.SUPPLY

    # Check active zones matching bias, newest first
    matching_zones = [z for z in reversed(zones) if not z.invalidated and z.zone_type == target_z_type]
    if not matching_zones:
        return None, "No active matching zone"

    for z in matching_zones:
        # Filter: Candle closes against bias inside/beyond the zone -> invalidate zone
        if intended_side == Side.BUY and last_c.is_bearish and last_c.close < z.bottom:
            z.invalidated = True
            z.invalidation_reason = "Bearish H1 close below demand zone"
            continue
        if intended_side == Side.SELL and last_c.is_bullish and last_c.close > z.top:
            z.invalidated = True
            z.invalidation_reason = "Bullish H1 close above supply zone"
            continue

        # Optional Limit-Order variant (does NOT require condition 2)
        if settings.entry_mode == EntryMode.LIMIT_ORDER_AT_ZONE:
            limit_px = z.top if intended_side == Side.BUY else z.bottom
            return (
                EntrySignal(
                    timestamp=close_ts,
                    side=intended_side,
                    zone_id=z.zone_id,
                    entry_price=limit_px,
                    sl_price=0.0,  # Populated by exits.compute_initial_sl
                    order_type=OrderType.LIMIT,
                    lot_size=settings.standard_lot,
                    pyramid_leg=1,
                    reason=f"Limit order variant at {z.zone_id}",
                ),
                "Limit order signal generated",
            )

        # Condition 1: Price enters the zone
        if not _candle_inside_zone(last_c, z):
            continue

        # Filter: Blow through without stalling
        if _blow_through(last_c, z, intended_side):
            continue

        # Filter: 3 consecutive indecision candles inside the zone
        recent_in_zone = [c for c in h1_candles[-settings.indecision_consecutive_bars :] if _candle_inside_zone(c, z)]
        if len(recent_in_zone) >= settings.indecision_consecutive_bars and _has_three_indecision_candles(recent_in_zone, settings):
            continue

        # Condition 2: H1 candle closes inside the zone in bias direction
        closed_inside = z.bottom <= last_c.close <= z.top
        if intended_side == Side.BUY and not (closed_inside and last_c.is_bullish):
            continue
        if intended_side == Side.SELL and not (closed_inside and last_c.is_bearish):
            continue

        # Condition 3: Strong directional body OR long rejection wick
        has_strong_body = last_c.body_ratio >= settings.entry_min_body_ratio
        if intended_side == Side.BUY:
            wick_ratio = last_c.lower_wick / last_c.range if last_c.range > 0 else 0.0
            favorable_close = last_c.close >= (last_c.low + 0.5 * last_c.range)
        else:
            wick_ratio = last_c.upper_wick / last_c.range if last_c.range > 0 else 0.0
            favorable_close = last_c.close <= (last_c.high - 0.5 * last_c.range)
        has_rejection_wick = wick_ratio >= settings.entry_min_wick_ratio and favorable_close

        if not (has_strong_body or has_rejection_wick):
            continue

        # Filter: No-chase distance past zone entry boundary
        zone_entry_ref = z.top if intended_side == Side.BUY else z.bottom
        if intended_side == Side.BUY and last_c.close - zone_entry_ref > settings.no_chase_distance:
            continue
        if intended_side == Side.SELL and zone_entry_ref - last_c.close > settings.no_chase_distance:
            continue

        return (
            EntrySignal(
                timestamp=close_ts,
                side=intended_side,
                zone_id=z.zone_id,
                entry_price=last_c.close,
                sl_price=0.0,  # Populated by exits.compute_initial_sl
                order_type=OrderType.MARKET,
                lot_size=settings.standard_lot,
                pyramid_leg=1,
                reason=f"4/4 conditions met at {z.zone_id} (body_ratio={last_c.body_ratio:.2f}, wick_ratio={wick_ratio:.2f})",
            ),
            "Entry confirmed",
        )

    return None, "No zone met all 4 entry conditions"
