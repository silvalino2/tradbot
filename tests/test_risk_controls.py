from datetime import datetime, timedelta, timezone

from victor_bot.config import Settings
from victor_bot.models import EntrySignal, Position, RiskState, Side
from victor_bot.risk.controls import record_trade_close, validate_new_entry, validate_sl_modification


def _base_risk() -> RiskState:
    return RiskState(trading_day="2026-11-24", week_id="2026-W48", week_starting_balance=10000.0)


def _buy_signal(sl: float = 89600.0, lot: float = 0.01) -> EntrySignal:
    return EntrySignal(
        timestamp=datetime(2026, 11, 24, 14, 0, tzinfo=timezone.utc),
        side=Side.BUY,
        zone_id="Z1",
        entry_price=90000.0,
        sl_price=sl,
        lot_size=lot,
    )


def test_never_trade_without_sl_or_escalate_lot():
    s = Settings(VICTOR_STANDARD_LOT=0.01)
    rs = _base_risk()
    now = datetime(2026, 11, 24, 14, 0, tzinfo=timezone.utc)

    ok, _ = validate_new_entry(_buy_signal(sl=0.0), [], rs, now, s)
    assert not ok

    ok, _ = validate_new_entry(_buy_signal(lot=0.02), [], rs, now, s)
    assert not ok

    ok, _ = validate_new_entry(_buy_signal(), [], rs, now, s)
    assert ok


def test_never_widen_sl():
    pos = Position(
        position_id="P1",
        trade_idea_id="I1",
        pyramid_leg=1,
        side=Side.BUY,
        lot_size=0.01,
        entry_price=90000.0,
        sl_price=89600.0,
        opened_at=datetime(2026, 11, 24, 14, 0, tzinfo=timezone.utc),
    )
    ok, _ = validate_sl_modification(pos, 89500.0)  # widening
    assert not ok
    ok, _ = validate_sl_modification(pos, 90000.0)  # breakeven
    assert ok


def test_loss_cooldown_daily_halt_and_weekly_lockout():
    s = Settings(VICTOR_STANDARD_LOT=0.01, VICTOR_STARTING_BALANCE=10000.0)
    rs = _base_risk()
    t0 = datetime(2026, 11, 24, 14, 0, tzinfo=timezone.utc)

    # First loss triggers 30-min cooldown
    rs = record_trade_close(rs, -100.0, t0, s)
    ok, _ = validate_new_entry(_buy_signal(), [], rs, t0 + timedelta(minutes=15), s)
    assert not ok
    ok, _ = validate_new_entry(_buy_signal(), [], rs, t0 + timedelta(minutes=30), s)
    assert ok

    # Second consecutive loss halts the day
    rs = record_trade_close(rs, -100.0, t0 + timedelta(minutes=45), s)
    assert rs.daily_halted
    ok, _ = validate_new_entry(_buy_signal(), [], rs, t0 + timedelta(hours=3), s)
    assert not ok

    # >5% weekly loss triggers 3 trading days off
    rs = record_trade_close(rs, -400.0, t0 + timedelta(hours=4), s)  # total -600 = -6%
    assert rs.weekly_lockout_until is not None
    assert rs.weekly_lockout_until > t0 + timedelta(days=2)
