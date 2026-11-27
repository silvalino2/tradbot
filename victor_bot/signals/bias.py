"""Deterministic Daily (D1) Bias Engine: Q1 Structure, Q2 Position, Q3 Momentum + D1 Reversal."""

from __future__ import annotations

from typing import List

from victor_bot.config import Settings
from victor_bot.models import BiasState, Candle, Direction
from victor_bot.signals.indicators import find_swing_pivots


def compute_daily_bias(d1_candles: List[Candle], settings: Settings) -> BiasState:
    """Evaluate D1 bias from closed D1 candles. All three questions must agree, else NONE."""
    min_bars = settings.pivot_left_bars + settings.pivot_right_bars + 4
    if len(d1_candles) < min_bars:
        return BiasState(
            direction=Direction.NONE,
            q1_structure=Direction.NONE,
            q2_position=Direction.NONE,
            q3_momentum=Direction.NONE,
            reason=f"Insufficient D1 bars ({len(d1_candles)} < {min_bars})",
        )

    swing_highs, swing_lows = find_swing_pivots(
        d1_candles,
        left=settings.pivot_left_bars,
        right=settings.pivot_right_bars,
    )
    if len(swing_highs) < 2 or len(swing_lows) < 2:
        return BiasState(
            direction=Direction.NONE,
            q1_structure=Direction.NONE,
            q2_position=Direction.NONE,
            q3_momentum=Direction.NONE,
            reason="Fewer than 2 confirmed D1 swing highs/lows",
        )

    last_c = d1_candles[-1]
    prev_sh_idx, prev_sh = swing_highs[-2]
    last_sh_idx, last_sh = swing_highs[-1]
    prev_sl_idx, prev_sl = swing_lows[-2]
    last_sl_idx, last_sl = swing_lows[-1]

    # Q1: Market Structure (HH + HL = BULLISH; LH + LL = BEARISH)
    if last_sh > prev_sh and last_sl > prev_sl:
        q1 = Direction.BULLISH
    elif last_sh < prev_sh and last_sl < prev_sl:
        q1 = Direction.BEARISH
    else:
        q1 = Direction.NONE

    # Q2: Position relative to key support/resistance (most recent swing high/low)
    if last_c.close > last_sl and last_c.close >= prev_sh:
        q2 = Direction.BULLISH
    elif last_c.close < last_sh and last_c.close <= prev_sl:
        q2 = Direction.BEARISH
    else:
        q2 = Direction.NONE

    # Q3: Momentum — breaks level without immediate opposite close back inside within N bars
    q3 = Direction.NONE
    retrace_n = settings.d1_momentum_max_retrace_bars
    if q1 == Direction.BULLISH:
        # Check if price broke above prev_sh and held without closing back below within N bars
        broke_idx = next((i for i in range(prev_sh_idx + 1, len(d1_candles)) if d1_candles[i].close > prev_sh), None)
        if broke_idx is not None:
            window = d1_candles[broke_idx + 1 : broke_idx + 1 + retrace_n]
            bounced = not any(c.close < prev_sh for c in window)
            if bounced and last_c.close > last_sl:
                q3 = Direction.BULLISH
    elif q1 == Direction.BEARISH:
        broke_idx = next((i for i in range(prev_sl_idx + 1, len(d1_candles)) if d1_candles[i].close < prev_sl), None)
        if broke_idx is not None:
            window = d1_candles[broke_idx + 1 : broke_idx + 1 + retrace_n]
            held_below = not any(c.close > prev_sl for c in window)
            if held_below and last_c.close < last_sh:
                q3 = Direction.BEARISH

    # Daily-candle reversal invalidation check
    invalidated = False
    if q1 == Direction.BEARISH and last_c.is_bullish and last_c.close > last_sh and last_c.body_ratio >= settings.d1_reversal_body_ratio:
        invalidated = True
    elif q1 == Direction.BULLISH and last_c.is_bearish and last_c.close < last_sl and last_c.body_ratio >= settings.d1_reversal_body_ratio:
        invalidated = True

    if invalidated:
        return BiasState(
            direction=Direction.NONE,
            q1_structure=q1,
            q2_position=q2,
            q3_momentum=q3,
            invalidated_by_reversal=True,
            key_support=last_sl,
            key_resistance=last_sh,
            reason="D1 strong reversal candle invalidated prior bias",
        )

    if q1 != Direction.NONE and q1 == q2 == q3:
        final_dir = q1
        reason = f"All 3 D1 bias checks agree: {final_dir.value}"
    else:
        final_dir = Direction.NONE
        reason = f"D1 bias disagreement (Q1={q1.value}, Q2={q2.value}, Q3={q3.value})"

    return BiasState(
        direction=final_dir,
        q1_structure=q1,
        q2_position=q2,
        q3_momentum=q3,
        invalidated_by_reversal=False,
        key_support=last_sl,
        key_resistance=last_sh,
        reason=reason,
    )
