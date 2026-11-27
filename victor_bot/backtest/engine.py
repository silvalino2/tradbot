"""Deterministic H1 bar-by-bar backtester for all Victor Protocol variants."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional

import numpy as np
import pandas as pd

from victor_bot.config import EntryMode, FridayCutoffMode, SessionMode, Settings, TP1Mode
from victor_bot.data.calendar import EconomicCalendar
from victor_bot.data.feed import df_to_candles, estimate_spread_usd, resample_h1_to_d1
from victor_bot.execution.paper_adapter import PaperBrokerAdapter
from victor_bot.models import BiasState, Candle, Direction, EntrySignal, OrderType, Position, RiskState, Side
from victor_bot.risk.controls import record_trade_close, roll_period_if_needed, validate_new_entry
from victor_bot.signals.bias import compute_daily_bias
from victor_bot.signals.entry import evaluate_entry
from victor_bot.signals.exits import (
    check_pyramid_add,
    check_reversal_exit,
    compute_initial_sl,
    compute_tp_levels,
    should_move_to_breakeven,
)
from victor_bot.signals.indicators import compute_atr, is_high_volatility_atr
from victor_bot.signals.sessions import is_friday_cutoff
from victor_bot.signals.zones import detect_zones


@dataclass
class BacktestReport:
    variant_name: str
    total_trades: int
    win_rate: float
    profit_factor: float
    net_pnl_usd: float
    return_pct: float
    max_drawdown_pct: float
    sharpe_annualized: float
    expectancy_usd: float
    news_rules_backtested: bool
    closed_positions: List[Position]


def _apply_entry_friction(raw_price: float, side: Side, spread: float, slippage: float) -> float:
    half_spread = spread / 2.0
    if side == Side.BUY:
        return raw_price + half_spread + slippage
    return raw_price - half_spread - slippage


def _apply_exit_friction(raw_price: float, side: Side, spread: float, slippage: float) -> float:
    half_spread = spread / 2.0
    if side == Side.BUY:
        return raw_price - half_spread - slippage
    return raw_price + half_spread + slippage


def run_backtest(
    h1_df: pd.DataFrame,
    settings: Settings,
    calendar: Optional[EconomicCalendar] = None,
    variant_name: str = "default",
) -> BacktestReport:
    """Run deterministic H1 bar-by-bar backtest with no lookahead."""
    cal = calendar or EconomicCalendar()
    h1_candles = df_to_candles(h1_df)
    if len(h1_candles) < 60:
        return BacktestReport(
            variant_name=variant_name,
            total_trades=0,
            win_rate=0.0,
            profit_factor=0.0,
            net_pnl_usd=0.0,
            return_pct=0.0,
            max_drawdown_pct=0.0,
            sharpe_annualized=0.0,
            expectancy_usd=0.0,
            news_rules_backtested=not cal.is_empty,
            closed_positions=[],
        )

    d1_df = resample_h1_to_d1(h1_df, d1_close_hour_utc=settings.d1_close_hour_utc)
    d1_candles = df_to_candles(d1_df)
    atr_series = compute_atr(h1_candles, period=settings.atr_period)

    broker = PaperBrokerAdapter(settings)
    broker.connect()

    first_ts = h1_candles[0].timestamp
    risk_state = RiskState(
        trading_day=first_ts.strftime("%Y-%m-%d"),
        week_id=f"{first_ts.isocalendar()[0]}-W{first_ts.isocalendar()[1]:02d}",
        week_starting_balance=settings.starting_balance,
    )

    pending_signal: Optional[EntrySignal] = None
    pending_idea_id: str = ""
    equity_curve: List[float] = [settings.starting_balance]
    current_bias = BiasState(
        direction=Direction.NONE,
        q1_structure=Direction.NONE,
        q2_position=Direction.NONE,
        q3_momentum=Direction.NONE,
    )
    last_d1_count = 0

    for i in range(48, len(h1_candles)):
        bar = h1_candles[i]
        bar_open_ts = bar.timestamp
        bar_close_ts = bar_open_ts + timedelta(hours=1)
        spread = estimate_spread_usd(bar_open_ts, settings, bar.spread)
        risk_state = roll_period_if_needed(risk_state, bar_open_ts, broker.get_account_balance())

        # 1. Execute pending signal from previous H1 close at THIS bar's open (no lookahead)
        if pending_signal is not None:
            if pending_signal.order_type == OrderType.MARKET:
                fill_px = _apply_entry_friction(bar.open, pending_signal.side, spread, settings.slippage_usd)
                # Re-anchor SL distance if needed & validate
                allowed, _ = validate_new_entry(pending_signal, broker.get_open_positions(), risk_state, bar_open_ts, settings)
                if allowed:
                    broker.place_order(pending_signal, trade_idea_id=pending_idea_id, fill_price=fill_px)
                pending_signal = None
            elif pending_signal.order_type == OrderType.LIMIT:
                # Cancel pending limit at Friday cutoff or daily cutoff
                if is_friday_cutoff(bar_open_ts, settings):
                    pending_signal = None
                else:
                    touched = bar.low <= pending_signal.entry_price <= bar.high
                    if touched:
                        allowed, _ = validate_new_entry(pending_signal, broker.get_open_positions(), risk_state, bar_open_ts, settings)
                        if allowed:
                            broker.place_order(pending_signal, trade_idea_id=pending_idea_id, fill_price=pending_signal.entry_price)
                        pending_signal = None

        # 2. Intra-bar SL / TP / Breakeven management on open positions
        for pos in list(broker.get_open_positions()):
            if pos.side == Side.BUY:
                if bar.low <= pos.sl_price:
                    exit_px = _apply_exit_friction(pos.sl_price, pos.side, spread, settings.slippage_usd)
                    closed = broker.close_position(pos.position_id, close_price=exit_px, closed_at=bar_open_ts, reason="Stop Loss")
                    risk_state = record_trade_close(risk_state, closed.realized_pnl, bar_open_ts, settings)
                    continue
                if pos.tp1_price is not None and not pos.tp1_hit and bar.high >= pos.tp1_price:
                    if settings.tp1_mode == TP1Mode.PARTIAL_CLOSE:
                        closed = broker.close_position(
                            pos.position_id,
                            close_price=_apply_exit_friction(pos.tp1_price, pos.side, spread, 0.0),
                            closed_at=bar_open_ts,
                            reason="TP1 Partial",
                            fraction=settings.tp1_partial_close_fraction,
                        )
                        risk_state = record_trade_close(risk_state, closed.realized_pnl, bar_open_ts, settings)
                    else:
                        for p_open in broker.get_open_positions():
                            if not p_open.breakeven_moved and p_open.entry_price > p_open.sl_price:
                                broker.modify_sl_tp(p_open.position_id, new_sl=p_open.entry_price)
                                p_open.breakeven_moved = True
                        pos.tp1_hit = True
                if pos.tp2_price is not None and bar.high >= pos.tp2_price:
                    closed = broker.close_position(
                        pos.position_id,
                        close_price=_apply_exit_friction(pos.tp2_price, pos.side, spread, 0.0),
                        closed_at=bar_open_ts,
                        reason="TP2",
                    )
                    risk_state = record_trade_close(risk_state, closed.realized_pnl, bar_open_ts, settings)
                    continue
                if should_move_to_breakeven(pos, bar.high, settings) and pos.entry_price > pos.sl_price:
                    broker.modify_sl_tp(pos.position_id, new_sl=pos.entry_price)
                    pos.breakeven_moved = True
            else:
                if bar.high >= pos.sl_price:
                    exit_px = _apply_exit_friction(pos.sl_price, pos.side, spread, settings.slippage_usd)
                    closed = broker.close_position(pos.position_id, close_price=exit_px, closed_at=bar_open_ts, reason="Stop Loss")
                    risk_state = record_trade_close(risk_state, closed.realized_pnl, bar_open_ts, settings)
                    continue
                if pos.tp1_price is not None and not pos.tp1_hit and bar.low <= pos.tp1_price:
                    if settings.tp1_mode == TP1Mode.PARTIAL_CLOSE:
                        closed = broker.close_position(
                            pos.position_id,
                            close_price=_apply_exit_friction(pos.tp1_price, pos.side, spread, 0.0),
                            closed_at=bar_open_ts,
                            reason="TP1 Partial",
                            fraction=settings.tp1_partial_close_fraction,
                        )
                        risk_state = record_trade_close(risk_state, closed.realized_pnl, bar_open_ts, settings)
                    else:
                        for p_open in broker.get_open_positions():
                            if not p_open.breakeven_moved and p_open.entry_price < p_open.sl_price:
                                broker.modify_sl_tp(p_open.position_id, new_sl=p_open.entry_price)
                                p_open.breakeven_moved = True
                        pos.tp1_hit = True
                if pos.tp2_price is not None and bar.low <= pos.tp2_price:
                    closed = broker.close_position(
                        pos.position_id,
                        close_price=_apply_exit_friction(pos.tp2_price, pos.side, spread, 0.0),
                        closed_at=bar_open_ts,
                        reason="TP2",
                    )
                    risk_state = record_trade_close(risk_state, closed.realized_pnl, bar_open_ts, settings)
                    continue
                if should_move_to_breakeven(pos, bar.low, settings) and pos.entry_price < pos.sl_price:
                    broker.modify_sl_tp(pos.position_id, new_sl=pos.entry_price)
                    pos.breakeven_moved = True

        # 3. News flatting (30 min before FOMC, CPI, NFP)
        if not cal.is_empty and broker.get_open_positions():
            flat_ev = cal.should_flat_positions(bar_close_ts, settings)
            if flat_ev is not None:
                for closed in broker.close_all_positions(
                    close_price=_apply_exit_friction(bar.close, broker.get_open_positions()[0].side, spread, settings.slippage_usd),
                    closed_at=bar_close_ts,
                    reason=f"Pre-news flat ({flat_ev.category})",
                ):
                    risk_state = record_trade_close(risk_state, closed.realized_pnl, bar_close_ts, settings)

        # 4. Friday cutoff variant: close before Friday 15:00 UTC or hold unchanged
        if settings.friday_cutoff_mode == FridayCutoffMode.CLOSE_BEFORE_CUTOFF and broker.get_open_positions():
            if is_friday_cutoff(bar_close_ts, settings):
                for p_open in list(broker.get_open_positions()):
                    exit_px = _apply_exit_friction(bar.close, p_open.side, spread, settings.slippage_usd)
                    closed = broker.close_position(p_open.position_id, close_price=exit_px, closed_at=bar_close_ts, reason="Friday cutoff")
                    risk_state = record_trade_close(risk_state, closed.realized_pnl, bar_close_ts, settings)

        # 5. Update Daily Bias on closed D1 candles (or Fed Chair speech)
        closed_d1 = [d for d in d1_candles if d.timestamp + timedelta(days=1) <= bar_close_ts]
        if len(closed_d1) != last_d1_count or cal.fed_chair_speech_in_window(bar_open_ts, bar_close_ts):
            last_d1_count = len(closed_d1)
            current_bias = compute_daily_bias(closed_d1, settings)

        # 6. Closed-H1 Reversal Exit check
        hist_h1 = h1_candles[: i + 1]
        if broker.get_open_positions():
            rev_reason = check_reversal_exit(broker.get_open_positions(), hist_h1, atr_series[: i + 1], current_bias, settings)
            if rev_reason:
                for p_open in list(broker.get_open_positions()):
                    exit_px = _apply_exit_friction(bar.close, p_open.side, spread, settings.slippage_usd)
                    closed = broker.close_position(p_open.position_id, close_price=exit_px, closed_at=bar_close_ts, reason=f"Reversal: {rev_reason}")
                    risk_state = record_trade_close(risk_state, closed.realized_pnl, bar_close_ts, settings)

        # 7. Closed-H1 Pyramid Add (P2 / P3) or New Entry (P1)
        is_high_vol = is_high_volatility_atr(atr_series, i, settings.high_vol_atr_percentile, settings.high_vol_atr_lookback_bars) or (
            not cal.is_empty and cal.is_post_news_high_vol(bar_close_ts, settings)
        )
        open_pos = broker.get_open_positions()

        if open_pos:
            add_leg = check_pyramid_add(open_pos, hist_h1, current_bias, settings)
            if add_leg is not None:
                p1 = open_pos[0]
                sl_px = compute_initial_sl(p1.side, bar.close, bar, settings, is_high_vol=is_high_vol)
                tp1, tp2 = compute_tp_levels(p1.side, bar.close, hist_h1, settings)
                pending_signal = EntrySignal(
                    timestamp=bar_close_ts,
                    side=p1.side,
                    zone_id=f"PYRAMID_P{add_leg}",
                    entry_price=bar.close,
                    sl_price=sl_px,
                    tp1_price=tp1,
                    tp2_price=tp2,
                    order_type=OrderType.MARKET,
                    lot_size=settings.standard_lot,
                    pyramid_leg=add_leg,
                    reason=f"Pyramid leg P{add_leg}",
                )
                pending_idea_id = p1.trade_idea_id
        else:
            news_block = cal.is_entry_blocked(bar_close_ts, settings) if not cal.is_empty else None
            latest_spike = cal.latest_major_spike_time(bar_close_ts) if not cal.is_empty else None
            zones = detect_zones(hist_h1[-120:], atr_series[max(0, i + 1 - 120) : i + 1], settings, latest_news_spike_utc=latest_spike)
            sig, _ = evaluate_entry(hist_h1, current_bias, zones, settings, news_block_reason=news_block)
            if sig is not None:
                sig.sl_price = compute_initial_sl(sig.side, sig.entry_price, bar, settings, is_high_vol=is_high_vol)
                tp1, tp2 = compute_tp_levels(sig.side, sig.entry_price, hist_h1, settings)
                sig.tp1_price = tp1
                sig.tp2_price = tp2
                pending_signal = sig
                pending_idea_id = f"IDEA-{uuid.uuid4().hex[:8]}"

        equity_curve.append(broker.get_account_balance())

    # Compute metrics
    closed_all = broker.closed_positions
    total = len(closed_all)
    pnls = [p.realized_pnl for p in closed_all]
    wins = [x for x in pnls if x > 0]
    losses = [x for x in pnls if x < 0]
    win_rate = (len(wins) / total) if total > 0 else 0.0
    gross_win = sum(wins)
    gross_loss = abs(sum(losses))
    profit_factor = (gross_win / gross_loss) if gross_loss > 0 else (float("inf") if gross_win > 0 else 0.0)
    net_pnl = broker.get_account_balance() - settings.starting_balance
    return_pct = (net_pnl / settings.starting_balance) * 100.0 if settings.starting_balance > 0 else 0.0

    eq = np.array(equity_curve, dtype=float)
    peaks = np.maximum.accumulate(eq)
    dds = (peaks - eq) / np.where(peaks > 0, peaks, 1.0)
    max_dd_pct = float(np.max(dds) * 100.0) if len(dds) > 0 else 0.0

    bar_rets = np.diff(eq) / np.where(eq[:-1] > 0, eq[:-1], 1.0)
    sharpe = 0.0
    if len(bar_rets) > 1 and np.std(bar_rets) > 0:
        sharpe = float((np.mean(bar_rets) / np.std(bar_rets)) * np.sqrt(24 * 365))

    expectancy = (net_pnl / total) if total > 0 else 0.0

    return BacktestReport(
        variant_name=variant_name,
        total_trades=total,
        win_rate=round(win_rate * 100.0, 2),
        profit_factor=round(profit_factor, 3) if profit_factor != float("inf") else 999.0,
        net_pnl_usd=round(net_pnl, 2),
        return_pct=round(return_pct, 2),
        max_drawdown_pct=round(max_dd_pct, 2),
        sharpe_annualized=round(sharpe, 2),
        expectancy_usd=round(expectancy, 2),
        news_rules_backtested=not cal.is_empty,
        closed_positions=closed_all,
    )


def run_variant_matrix(h1_df: pd.DataFrame, base_settings: Settings, calendar: Optional[EconomicCalendar] = None) -> List[BacktestReport]:
    """Run all required Protocol backtest variants and return comparison reports."""
    variants: List[tuple[str, Dict]] = [
        ("1_protocol_sessions", {"session_mode": SessionMode.PROTOCOL}),
        ("2_unrestricted_24_5", {"session_mode": SessionMode.UNRESTRICTED_24_5}),
        ("3_unrestricted_24_7", {"session_mode": SessionMode.UNRESTRICTED_24_7}),
        ("4_friday_hold_unchanged", {"session_mode": SessionMode.PROTOCOL, "friday_cutoff_mode": FridayCutoffMode.HOLD_UNCHANGED}),
        ("5_tp1_move_all_be", {"session_mode": SessionMode.PROTOCOL, "tp1_mode": TP1Mode.MOVE_ALL_TO_BE}),
        ("6_limit_order_entry", {"session_mode": SessionMode.PROTOCOL, "entry_mode": EntryMode.LIMIT_ORDER_AT_ZONE}),
    ]
    reports: List[BacktestReport] = []
    for name, overrides in variants:
        s = base_settings.model_copy(update=overrides)
        reports.append(run_backtest(h1_df, s, calendar=calendar, variant_name=name))
    return reports
