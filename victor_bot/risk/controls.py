"""Hard-coded, non-overridable risk controls (nothing in strategy or LLM can bypass these)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import List, Tuple

from victor_bot.config import Settings
from victor_bot.models import EntrySignal, Position, RiskState, Side


def _to_utc(ts: datetime) -> datetime:
    return ts.replace(tzinfo=timezone.utc) if ts.tzinfo is None else ts.astimezone(timezone.utc)


def _add_trading_days(start_utc: datetime, trading_days: int) -> datetime:
    """Advance `trading_days` weekdays (Mon-Fri) from `start_utc`."""
    cur = _to_utc(start_utc)
    added = 0
    while added < trading_days:
        cur += timedelta(days=1)
        if cur.weekday() < 5:
            added += 1
    return cur


def roll_period_if_needed(risk_state: RiskState, now_utc: datetime, current_balance: float) -> RiskState:
    """Reset daily/weekly counters when UTC day or ISO week rolls over."""
    now = _to_utc(now_utc)
    day_str = now.strftime("%Y-%m-%d")
    iso_year, iso_week, _ = now.isocalendar()
    week_str = f"{iso_year}-W{iso_week:02d}"

    if risk_state.week_id != week_str:
        risk_state.week_id = week_str
        risk_state.weekly_realized_pnl = 0.0
        risk_state.week_starting_balance = current_balance

    if risk_state.trading_day != day_str:
        risk_state.trading_day = day_str
        risk_state.daily_realized_pnl = 0.0
        risk_state.consecutive_losses_today = 0
        risk_state.daily_halted = False
        risk_state.daily_halt_reason = ""

    return risk_state


def validate_new_entry(
    signal: EntrySignal,
    open_positions: List[Position],
    risk_state: RiskState,
    now_utc: datetime,
    settings: Settings,
) -> Tuple[bool, str]:
    """Enforce all hard-coded pre-trade risk invariants."""
    now = _to_utc(now_utc)

    if risk_state.kill_switch_active:
        return False, "RISK BLOCK: Kill switch is active"

    # Never trade without SL, and SL must be on protective side
    if signal.sl_price <= 0:
        return False, "RISK BLOCK: Missing stop loss (SL <= 0)"
    if signal.side == Side.BUY and signal.sl_price >= signal.entry_price:
        return False, f"RISK BLOCK: BUY SL ({signal.sl_price}) >= entry ({signal.entry_price})"
    if signal.side == Side.SELL and signal.sl_price <= signal.entry_price:
        return False, f"RISK BLOCK: SELL SL ({signal.sl_price}) <= entry ({signal.entry_price})"

    # Never escalate lot size
    if signal.lot_size > settings.standard_lot + 1e-9:
        return False, f"RISK BLOCK: Lot escalation forbidden ({signal.lot_size} > {settings.standard_lot})"

    # Max 3 positions per trade idea
    if len(open_positions) >= settings.max_pyramid_positions:
        return False, f"RISK BLOCK: Max pyramid positions ({settings.max_pyramid_positions}) reached"

    # Weekly 5% loss lockout (3 trading days off)
    if risk_state.weekly_lockout_until is not None and now < _to_utc(risk_state.weekly_lockout_until):
        return False, f"RISK BLOCK: Weekly >5% loss lockout until {risk_state.weekly_lockout_until.isoformat()}"

    # Daily halt (2 consecutive losses or daily profit target)
    if risk_state.daily_halted:
        return False, f"RISK BLOCK: Daily halt ({risk_state.daily_halt_reason})"

    # 30-min cooldown after ANY loss
    if risk_state.last_loss_at is not None:
        cooldown_end = _to_utc(risk_state.last_loss_at) + timedelta(minutes=settings.loss_cooldown_minutes)
        if now < cooldown_end:
            return False, f"RISK BLOCK: Post-loss cooldown until {cooldown_end.isoformat()}"

    return True, "Risk checks passed"


def validate_sl_modification(pos: Position, new_sl: float) -> Tuple[bool, str]:
    """ABSOLUTE: Never move SL further from price after entry."""
    if new_sl <= 0:
        return False, "RISK BLOCK: Invalid SL <= 0"
    if pos.side == Side.BUY and new_sl < pos.sl_price - 1e-9:
        return False, f"RISK BLOCK: Cannot widen BUY SL from {pos.sl_price} to {new_sl}"
    if pos.side == Side.SELL and new_sl > pos.sl_price + 1e-9:
        return False, f"RISK BLOCK: Cannot widen SELL SL from {pos.sl_price} to {new_sl}"
    return True, "SL tightening/BE valid"


def record_trade_close(
    risk_state: RiskState,
    pnl_usd: float,
    closed_at_utc: datetime,
    settings: Settings,
) -> RiskState:
    """Update daily/weekly PnL, consecutive losses, cooldowns, and halt/lockout flags."""
    closed_at = _to_utc(closed_at_utc)
    risk_state.daily_realized_pnl += pnl_usd
    risk_state.weekly_realized_pnl += pnl_usd

    if pnl_usd < 0:
        risk_state.consecutive_losses_today += 1
        risk_state.last_loss_at = closed_at
        if risk_state.consecutive_losses_today >= settings.max_consecutive_losses_per_day:
            risk_state.daily_halted = True
            risk_state.daily_halt_reason = f"{risk_state.consecutive_losses_today} consecutive losses"
    elif pnl_usd > 0:
        risk_state.consecutive_losses_today = 0

    # Daily profit target: 3 * standard risk
    standard_risk_usd = settings.standard_sl_distance * settings.standard_lot * settings.value_per_dollar_per_lot
    daily_target_usd = settings.daily_profit_target_sl_mult * standard_risk_usd
    if standard_risk_usd > 0 and risk_state.daily_realized_pnl >= daily_target_usd:
        risk_state.daily_halted = True
        risk_state.daily_halt_reason = f"Daily profit target reached ({risk_state.daily_realized_pnl:.2f} >= {daily_target_usd:.2f})"

    # Weekly loss limit: >5% of week starting balance -> 3 trading days off
    if risk_state.week_starting_balance > 0:
        weekly_loss_pct = -risk_state.weekly_realized_pnl / risk_state.week_starting_balance
        if weekly_loss_pct > settings.weekly_loss_limit_pct:
            risk_state.weekly_lockout_until = _add_trading_days(closed_at, settings.weekly_loss_lockout_trading_days)

    return risk_state
