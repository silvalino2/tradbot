"""Session window and UTC cutoff enforcement (WAT = UTC+1, no DST)."""

from __future__ import annotations

from datetime import datetime, time, timezone
from typing import Tuple

from victor_bot.config import SessionMode, Settings


def _to_utc(ts: datetime) -> datetime:
    return ts.replace(tzinfo=timezone.utc) if ts.tzinfo is None else ts.astimezone(timezone.utc)


def is_weekend(ts_utc: datetime) -> bool:
    ts = _to_utc(ts_utc)
    return ts.weekday() in (5, 6)  # Saturday=5, Sunday=6


def is_friday_cutoff(ts_utc: datetime, settings: Settings) -> bool:
    """True on Friday at/after 16:00 WAT (15:00 UTC) or on weekend."""
    ts = _to_utc(ts_utc)
    if ts.weekday() in (5, 6):
        return True
    if ts.weekday() == 4:
        cutoff = time(settings.friday_cutoff_utc_hour, settings.friday_cutoff_utc_minute)
        return ts.time() >= cutoff
    return False


def is_trading_window_open(ts_utc: datetime, settings: Settings) -> Tuple[bool, str]:
    """Check if new entries are permitted at `ts_utc` under the configured SessionMode.

    For H1-close entries, `ts_utc` is the close timestamp of the H1 candle (i.e. next bar open).
    """
    ts = _to_utc(ts_utc)

    if settings.session_mode == SessionMode.UNRESTRICTED_24_7:
        return True, "24/7 mode"

    if is_weekend(ts):
        return False, "Weekend blackout (Sat/Sun)"

    if settings.session_mode == SessionMode.UNRESTRICTED_24_5:
        if is_friday_cutoff(ts, settings):
            return False, "Friday post-15:00 UTC cutoff"
        return True, "24/5 mode"

    # Protocol sessions only
    if is_friday_cutoff(ts, settings):
        return False, "Friday post-15:00 UTC cutoff"

    t = ts.time()
    daily_cutoff = time(settings.daily_cutoff_utc_hour, settings.daily_cutoff_utc_minute)
    if t >= daily_cutoff:
        return False, "Post-21:00 UTC (22:00 WAT) daily cutoff"

    # London: 08:00 UTC open, +30m blackout -> 08:30 to london_end
    london_open = time(settings.london_open_utc_hour, settings.london_open_utc_minute)
    london_start_min = settings.london_open_utc_hour * 60 + settings.london_open_utc_minute + settings.session_open_blackout_minutes
    london_start = time(london_start_min // 60, london_start_min % 60)
    london_end = time(settings.london_end_utc_hour, settings.london_end_utc_minute)

    # NY: 13:00 UTC open, +30m blackout -> 13:30 to 21:00 UTC
    ny_open = time(settings.ny_open_utc_hour, settings.ny_open_utc_minute)
    ny_start_min = settings.ny_open_utc_hour * 60 + settings.ny_open_utc_minute + settings.session_open_blackout_minutes
    ny_start = time(ny_start_min // 60, ny_start_min % 60)

    if london_open <= t < london_start:
        return False, "First 30 min after London open (blackout)"
    if ny_open <= t < ny_start:
        return False, "First 30 min after NY open (blackout)"

    in_london = london_start <= t < london_end
    in_ny = ny_start <= t < daily_cutoff

    if in_london or in_ny:
        return True, "Inside London/NY trading window"
    return False, "Outside London/NY sessions (Asian/inter-session blackout)"
