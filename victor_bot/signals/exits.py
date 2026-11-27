"""Stop loss, take profit, breakeven, pyramid adds, and reversal exit logic."""

from __future__ import annotations

from typing import List, Optional, Tuple

from victor_bot.config import Settings
from victor_bot.models import BiasState, Candle, Direction, Position, Side
from victor_bot.signals.indicators import find_swing_pivots, is_near_round_number, nearest_round_number


def compute_initial_sl(
    side: Side,
    entry_price: float,
    rejection_candle: Candle,
    settings: Settings,
    is_high_vol: bool = False,
) -> float:
    """Compute initial SL using standard/high-vol distance, wick rule, and round-number buffer."""
    base_dist = settings.high_vol_sl_distance if is_high_vol else settings.standard_sl_distance

    if side == Side.BUY:
        sl = entry_price - base_dist
        # Wick rule: clear full rejection wick + buffer
        wick_sl = rejection_candle.low - settings.wick_buffer_distance
        sl = min(sl, wick_sl)
        # Round-number buffer
        if is_near_round_number(sl, settings.round_number_grid, settings.wick_buffer_distance):
            sl -= settings.round_number_buffer
        return round(sl, 2)
    else:
        sl = entry_price + base_dist
        wick_sl = rejection_candle.high + settings.wick_buffer_distance
        sl = max(sl, wick_sl)
        if is_near_round_number(sl, settings.round_number_grid, settings.wick_buffer_distance):
            sl += settings.round_number_buffer
        return round(sl, 2)


def compute_tp_levels(
    side: Side,
    entry_price: float,
    h1_candles: List[Candle],
    settings: Settings,
) -> Tuple[Optional[float], Optional[float]]:
    """Compute TP1 and TP2 from structural swing levels, offset before round numbers."""
    highs, lows = find_swing_pivots(h1_candles, left=settings.pivot_left_bars, right=settings.pivot_right_bars)
    offset = settings.tp_round_number_offset

    if side == Side.BUY:
        candidates = sorted({p for _, p in highs if p > entry_price + settings.standard_sl_distance * 0.5})
        tp1 = (candidates[0] - offset) if len(candidates) >= 1 else None
        tp2 = (candidates[1] - offset) if len(candidates) >= 2 else None
    else:
        candidates = sorted({p for _, p in lows if p < entry_price - settings.standard_sl_distance * 0.5}, reverse=True)
        tp1 = (candidates[0] + offset) if len(candidates) >= 1 else None
        tp2 = (candidates[1] + offset) if len(candidates) >= 2 else None

    # Never place TP exactly on a round number
    for tp_val in (tp1, tp2):
        pass
    if tp1 is not None and is_near_round_number(tp1, settings.round_number_grid, 1.0):
        tp1 = tp1 - offset if side == Side.BUY else tp1 + offset
    if tp2 is not None and is_near_round_number(tp2, settings.round_number_grid, 1.0):
        tp2 = tp2 - offset if side == Side.BUY else tp2 + offset

    return (round(tp1, 2) if tp1 else None), (round(tp2, 2) if tp2 else None)


def should_move_to_breakeven(pos: Position, current_price: float, settings: Settings) -> bool:
    """True when profit reaches exactly BREAKEVEN_TRIGGER_DISTANCE and BE not yet set."""
    if pos.breakeven_moved:
        return False
    profit_dist = (current_price - pos.entry_price) if pos.side == Side.BUY else (pos.entry_price - current_price)
    return profit_dist >= settings.breakeven_trigger_distance


def check_pyramid_add(
    positions: List[Position],
    h1_candles: List[Candle],
    bias: BiasState,
    settings: Settings,
) -> Optional[int]:
    """Return pyramid leg (2 or 3) if an add is triggered on closed H1 candle, else None."""
    if not positions or len(positions) >= settings.max_pyramid_positions:
        return None
    if len(h1_candles) < settings.pivot_left_bars + settings.pivot_right_bars + 2:
        return None

    last_c = h1_candles[-1]
    side = positions[0].side
    if (side == Side.BUY and bias.direction != Direction.BULLISH) or (side == Side.SELL and bias.direction != Direction.BEARISH):
        return None

    # Never add before previous position is at breakeven
    prev_pos = positions[-1]
    if not prev_pos.breakeven_moved:
        return None

    # Never add to a losing position
    for p in positions:
        pnl_dist = (last_c.close - p.entry_price) if side == Side.BUY else (p.entry_price - last_c.close)
        if pnl_dist <= 0:
            return None

    highs, lows = find_swing_pivots(h1_candles[:-1], left=settings.pivot_left_bars, right=settings.pivot_right_bars)
    if side == Side.BUY and highs:
        last_swing_high = highs[-1][1]
        if last_c.is_bullish and last_c.close > last_swing_high:
            if len(positions) == 1:
                return 2
            if len(positions) == 2 and last_c.body_ratio >= settings.breakout_min_body_ratio:
                return 3
    elif side == Side.SELL and lows:
        last_swing_low = lows[-1][1]
        if last_c.is_bearish and last_c.close < last_swing_low:
            if len(positions) == 1:
                return 2
            if len(positions) == 2 and last_c.body_ratio >= settings.breakout_min_body_ratio:
                return 3

    return None


def check_reversal_exit(
    positions: List[Position],
    h1_candles: List[Candle],
    atr_series: List[float],
    bias: BiasState,
    settings: Settings,
) -> Optional[str]:
    """Return reversal exit reason if ALL positions should close immediately, else None."""
    if not positions or len(h1_candles) < 4:
        return None

    side = positions[0].side
    last_c = h1_candles[-1]
    atr_val = atr_series[-1] if atr_series else last_c.range

    # 1. Daily candle reversal
    if bias.invalidated_by_reversal or (side == Side.BUY and bias.direction == Direction.BEARISH) or (side == Side.SELL and bias.direction == Direction.BULLISH):
        return "Daily bias reversal"

    # 2. Massive wick rejection from key / round number level
    if side == Side.BUY:
        opp_wick = last_c.upper_wick
        wick_tip = last_c.high
    else:
        opp_wick = last_c.lower_wick
        wick_tip = last_c.low

    wick_ratio = opp_wick / last_c.range if last_c.range > 0 else 0.0
    if (
        opp_wick >= settings.massive_wick_atr_mult * atr_val
        and wick_ratio >= settings.massive_wick_ratio
        and is_near_round_number(wick_tip, settings.round_number_grid, settings.round_number_buffer)
    ):
        return f"Massive wick rejection at round number ({nearest_round_number(wick_tip, settings.round_number_grid):.0f})"

    # 3. Sweep & snap-back within 1-2 candles
    highs, lows = find_swing_pivots(h1_candles[:-2], left=settings.pivot_left_bars, right=settings.pivot_right_bars)
    recent_window = h1_candles[-settings.sweep_snapback_max_bars :]
    if side == Side.BUY and highs:
        key_high = highs[-1][1]
        swept = any(c.high > key_high for c in recent_window)
        snapped_back = last_c.close < key_high and last_c.is_bearish
        if swept and snapped_back:
            return f"Sweep & snap-back below swing high {key_high:.2f}"
    elif side == Side.SELL and lows:
        key_low = lows[-1][1]
        swept = any(c.low < key_low for c in recent_window)
        snapped_back = last_c.close > key_low and last_c.is_bullish
        if swept and snapped_back:
            return f"Sweep & snap-back above swing low {key_low:.2f}"

    # 4. 3+ consecutive strong counter-candles after being significantly in profit
    p1 = positions[0]
    profit_dist = (last_c.close - p1.entry_price) if side == Side.BUY else (p1.entry_price - last_c.close)
    sig_profit = settings.significant_profit_sl_mult * settings.standard_sl_distance
    if profit_dist >= sig_profit:
        tail = h1_candles[-settings.counter_candle_count :]
        if side == Side.BUY and all(c.is_bearish and c.body_ratio >= settings.counter_candle_min_body_ratio for c in tail):
            return f"{settings.counter_candle_count} consecutive strong bearish candles while in profit"
        if side == Side.SELL and all(c.is_bullish and c.body_ratio >= settings.counter_candle_min_body_ratio for c in tail):
            return f"{settings.counter_candle_count} consecutive strong bullish candles while in profit"

    return None
