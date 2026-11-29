from datetime import datetime, timezone

from victor_bot.config import SessionMode, Settings
from victor_bot.signals.sessions import is_friday_cutoff, is_trading_window_open


def test_protocol_session_windows():
    s = Settings(VICTOR_SESSION_MODE=SessionMode.PROTOCOL)
    # Tuesday 08:15 UTC (09:15 WAT) -> inside first 30m London blackout
    ok, _ = is_trading_window_open(datetime(2026, 11, 24, 8, 15, tzinfo=timezone.utc), s)
    assert not ok

    # Tuesday 08:30 UTC (09:30 WAT) -> London open after 30m
    ok, _ = is_trading_window_open(datetime(2026, 11, 24, 8, 30, tzinfo=timezone.utc), s)
    assert ok

    # Tuesday 13:15 UTC (14:15 WAT) -> NY first 30m blackout
    ok, _ = is_trading_window_open(datetime(2026, 11, 24, 13, 15, tzinfo=timezone.utc), s)
    assert not ok

    # Tuesday 14:00 UTC (15:00 WAT) -> NY valid
    ok, _ = is_trading_window_open(datetime(2026, 11, 24, 14, 0, tzinfo=timezone.utc), s)
    assert ok

    # Tuesday 21:00 UTC (22:00 WAT) -> daily cutoff
    ok, _ = is_trading_window_open(datetime(2026, 11, 24, 21, 0, tzinfo=timezone.utc), s)
    assert not ok

    # Saturday -> blocked
    ok, _ = is_trading_window_open(datetime(2026, 11, 28, 15, 0, tzinfo=timezone.utc), s)
    assert not ok


def test_friday_cutoff_and_unrestricted_modes():
    s = Settings(VICTOR_SESSION_MODE=SessionMode.PROTOCOL)
    assert not is_friday_cutoff(datetime(2026, 11, 27, 14, 59, tzinfo=timezone.utc), s)
    assert is_friday_cutoff(datetime(2026, 11, 27, 15, 0, tzinfo=timezone.utc), s)

    s_247 = Settings(VICTOR_SESSION_MODE=SessionMode.UNRESTRICTED_24_7)
    ok, _ = is_trading_window_open(datetime(2026, 11, 28, 3, 0, tzinfo=timezone.utc), s_247)
    assert ok
