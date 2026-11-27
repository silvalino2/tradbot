"""Autonomous trading orchestrator coordinating data, signals, risk, LLM veto, broker, and DB."""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import List, Optional

from victor_bot.config import Settings
from victor_bot.data.calendar import EconomicCalendar
from victor_bot.execution.broker_base import BrokerAdapter
from victor_bot.llm_advisor.advisor import VetoOnlyAdvisor
from victor_bot.models import BiasState, Candle, Direction, EntrySignal, OrderType, RiskState
from victor_bot.risk.controls import record_trade_close, roll_period_if_needed, validate_new_entry
from victor_bot.signals.bias import compute_daily_bias
from victor_bot.signals.entry import evaluate_entry
from victor_bot.signals.exits import (
    check_pyramid_add,
    check_reversal_exit,
    compute_initial_sl,
    compute_tp_levels,
)
from victor_bot.signals.indicators import compute_atr, is_high_volatility_atr
from victor_bot.signals.zones import detect_zones
from victor_bot.storage.db import TradeDatabase

logger = logging.getLogger(__name__)


class VictorTradingEngine:
    def __init__(
        self,
        settings: Settings,
        broker: BrokerAdapter,
        db: TradeDatabase,
        calendar: Optional[EconomicCalendar] = None,
        advisor: Optional[VetoOnlyAdvisor] = None,
    ) -> None:
        self.settings = settings
        self.broker = broker
        self.db = db
        self.calendar = calendar or EconomicCalendar()
        self.advisor = advisor or VetoOnlyAdvisor(settings)
        now = datetime.now(timezone.utc)
        self.risk_state = RiskState(
            trading_day=now.strftime("%Y-%m-%d"),
            week_id=f"{now.isocalendar()[0]}-W{now.isocalendar()[1]:02d}",
            week_starting_balance=settings.starting_balance,
        )
        self.current_bias = BiasState(
            direction=Direction.NONE,
            q1_structure=Direction.NONE,
            q2_position=Direction.NONE,
            q3_momentum=Direction.NONE,
        )
        self.paused = False

    def activate_kill_switch(self, close_price: Optional[float] = None) -> None:
        self.risk_state.kill_switch_active = True
        self.paused = True
        closed = self.broker.close_all_positions(close_price=close_price, reason="Kill switch")
        for pos in closed:
            note = self.advisor.write_trade_journal(pos, self.current_bias)
            self.db.log_trade(pos, journal_note=note)

    def on_h1_close(self, h1_candles: List[Candle], d1_candles: List[Candle], now_utc: Optional[datetime] = None) -> str:
        """Process a newly closed H1 candle. Never called on ticks or live incomplete bars."""
        now = now_utc or datetime.now(timezone.utc)
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)

        balance = self.broker.get_account_balance()
        self.risk_state = roll_period_if_needed(self.risk_state, now, balance)
        self.db.log_equity(balance, len(self.broker.get_open_positions()), now)

        if self.paused or self.risk_state.kill_switch_active:
            return "Engine paused or kill-switch active"

        if not h1_candles:
            return "No H1 candles"

        last_c = h1_candles[-1]
        atr_series = compute_atr(h1_candles, period=self.settings.atr_period)
        self.current_bias = compute_daily_bias(d1_candles, self.settings)

        # News flatting
        open_pos = self.broker.get_open_positions()
        if not self.calendar.is_empty and open_pos:
            flat_ev = self.calendar.should_flat_positions(now, self.settings)
            if flat_ev is not None:
                for pos in self.broker.close_all_positions(close_price=last_c.close, closed_at=now, reason=f"Pre-news flat ({flat_ev.category})"):
                    self.risk_state = record_trade_close(self.risk_state, pos.realized_pnl, now, self.settings)
                    self.db.log_trade(pos, journal_note=self.advisor.write_trade_journal(pos, self.current_bias))
                return f"Flattened all positions before {flat_ev.category}"

        # Reversal exit
        open_pos = self.broker.get_open_positions()
        if open_pos:
            rev_reason = check_reversal_exit(open_pos, h1_candles, atr_series, self.current_bias, self.settings)
            if rev_reason:
                for pos in self.broker.close_all_positions(close_price=last_c.close, closed_at=now, reason=f"Reversal: {rev_reason}"):
                    self.risk_state = record_trade_close(self.risk_state, pos.realized_pnl, now, self.settings)
                    self.db.log_trade(pos, journal_note=self.advisor.write_trade_journal(pos, self.current_bias))
                return f"Closed all on reversal: {rev_reason}"

        is_high_vol = is_high_volatility_atr(atr_series, len(atr_series) - 1, self.settings.high_vol_atr_percentile, self.settings.high_vol_atr_lookback_bars) or (
            not self.calendar.is_empty and self.calendar.is_post_news_high_vol(now, self.settings)
        )

        # Pyramid add
        open_pos = self.broker.get_open_positions()
        if open_pos:
            add_leg = check_pyramid_add(open_pos, h1_candles, self.current_bias, self.settings)
            if add_leg is not None:
                p1 = open_pos[0]
                sl_px = compute_initial_sl(p1.side, last_c.close, last_c, self.settings, is_high_vol=is_high_vol)
                tp1, tp2 = compute_tp_levels(p1.side, last_c.close, h1_candles, self.settings)
                sig = EntrySignal(
                    timestamp=now,
                    side=p1.side,
                    zone_id=f"PYRAMID_P{add_leg}",
                    entry_price=last_c.close,
                    sl_price=sl_px,
                    tp1_price=tp1,
                    tp2_price=tp2,
                    order_type=OrderType.MARKET,
                    lot_size=self.settings.standard_lot,
                    pyramid_leg=add_leg,
                )
                return self._execute_signal(sig, p1.trade_idea_id, now)
            return "Holding open positions"

        # New P1 entry
        news_block = self.calendar.is_entry_blocked(now, self.settings) if not self.calendar.is_empty else None
        latest_spike = self.calendar.latest_major_spike_time(now) if not self.calendar.is_empty else None
        zones = detect_zones(h1_candles[-120:], atr_series[-120:], self.settings, latest_news_spike_utc=latest_spike)
        sig, reason = evaluate_entry(h1_candles, self.current_bias, zones, self.settings, news_block_reason=news_block)
        if sig is None:
            return reason

        sig.sl_price = compute_initial_sl(sig.side, sig.entry_price, last_c, self.settings, is_high_vol=is_high_vol)
        tp1, tp2 = compute_tp_levels(sig.side, sig.entry_price, h1_candles, self.settings)
        sig.tp1_price = tp1
        sig.tp2_price = tp2
        return self._execute_signal(sig, f"IDEA-{uuid.uuid4().hex[:8]}", now)

    def _execute_signal(self, sig: EntrySignal, idea_id: str, now: datetime) -> str:
        allowed, risk_reason = validate_new_entry(sig, self.broker.get_open_positions(), self.risk_state, now, self.settings)
        if not allowed:
            return risk_reason

        decision = self.advisor.review_entry(sig, self.current_bias)
        if decision.veto:
            return f"LLM VETO: {decision.reason}"

        pos = self.broker.place_order(sig, trade_idea_id=idea_id)
        logger.info("Opened %s P%d @ %.2f SL=%.2f", pos.side.value, pos.pyramid_leg, pos.entry_price, pos.sl_price)
        return f"Opened {pos.position_id}"
