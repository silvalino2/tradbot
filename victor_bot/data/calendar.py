"""Economic calendar loader and news-window rule queries (all times UTC)."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import List, Optional

import pandas as pd

from victor_bot.config import Settings
from victor_bot.models import EconomicEvent

MAJOR_FLAT_CATEGORIES = {"FOMC", "CPI", "NFP"}
NO_ENTRY_BEFORE_CATEGORIES = {"FOMC", "CPI", "NFP", "PPI", "PCE"}
JOLTS_AVOID_CATEGORIES = {"JOLTS", "PMI", "GDP"}
HIGH_VOL_CATEGORIES = {"FOMC", "CPI"}


def _infer_category(name: str, explicit: str = "") -> str:
    if explicit:
        return explicit.strip().upper()
    upper = name.upper()
    if "FOMC" in upper or "FED INTEREST RATE" in upper or "FEDERAL FUNDS" in upper:
        return "FOMC"
    if "CPI" in upper or "CONSUMER PRICE" in upper:
        return "CPI"
    if "NFP" in upper or "NON-FARM" in upper or "NONFARM" in upper:
        return "NFP"
    if "PPI" in upper or "PRODUCER PRICE" in upper:
        return "PPI"
    if "PCE" in upper:
        return "PCE"
    if "POWELL" in upper or "FED CHAIR" in upper:
        return "FED_CHAIR"
    if "JOLTS" in upper:
        return "JOLTS"
    if "PMI" in upper:
        return "PMI"
    if "GDP" in upper:
        return "GDP"
    return "OTHER"


class EconomicCalendar:
    """In-memory economic calendar supporting CSV/JSON loading and UTC window checks."""

    def __init__(self, events: Optional[List[EconomicEvent]] = None) -> None:
        self.events: List[EconomicEvent] = sorted(events or [], key=lambda e: e.timestamp)

    @property
    def is_empty(self) -> bool:
        return len(self.events) == 0

    @classmethod
    def from_csv(cls, path: str | Path) -> "EconomicCalendar":
        df = pd.read_csv(path)
        events: List[EconomicEvent] = []
        for row in df.itertuples(index=False):
            ts = pd.to_datetime(row.timestamp, utc=True).to_pydatetime()
            name = str(row.name)
            cat = _infer_category(name, str(getattr(row, "category", "") or ""))
            events.append(
                EconomicEvent(
                    timestamp=ts,
                    name=name,
                    currency=str(getattr(row, "currency", "USD") or "USD"),
                    impact=str(getattr(row, "impact", "HIGH") or "HIGH").upper(),
                    category=cat,
                )
            )
        return cls(events)

    @classmethod
    def from_json(cls, path: str | Path) -> "EconomicCalendar":
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        events: List[EconomicEvent] = []
        for item in raw:
            ts = pd.to_datetime(item["timestamp"], utc=True).to_pydatetime()
            name = str(item["name"])
            cat = _infer_category(name, str(item.get("category", "")))
            events.append(
                EconomicEvent(
                    timestamp=ts,
                    name=name,
                    currency=str(item.get("currency", "USD")),
                    impact=str(item.get("impact", "HIGH")).upper(),
                    category=cat,
                )
            )
        return cls(events)

    @staticmethod
    def _ensure_utc(ts: datetime) -> datetime:
        return ts.replace(tzinfo=timezone.utc) if ts.tzinfo is None else ts.astimezone(timezone.utc)

    def should_flat_positions(self, now_utc: datetime, settings: Settings) -> Optional[EconomicEvent]:
        """Return matching event if within 30 min before FOMC, CPI, or NFP."""
        now = self._ensure_utc(now_utc)
        delta = timedelta(minutes=settings.news_flat_before_minutes)
        for ev in self.events:
            if ev.category in MAJOR_FLAT_CATEGORIES and ev.timestamp - delta <= now <= ev.timestamp:
                return ev
        return None

    def is_entry_blocked(self, now_utc: datetime, settings: Settings, has_open_near_sl: bool = False) -> Optional[str]:
        """Return blocking reason if within pre-news or post-news settle window."""
        now = self._ensure_utc(now_utc)
        before_delta = timedelta(minutes=settings.news_flat_before_minutes)
        after_delta = timedelta(minutes=settings.news_reenter_after_minutes)
        jolts_delta = timedelta(minutes=settings.jolts_avoid_before_minutes)

        for ev in self.events:
            if ev.category in NO_ENTRY_BEFORE_CATEGORIES:
                if ev.timestamp - before_delta <= now < ev.timestamp + after_delta:
                    return f"News blackout ({ev.category}: {ev.name} at {ev.timestamp.isoformat()})"
            if has_open_near_sl and ev.category in JOLTS_AVOID_CATEGORIES:
                if ev.timestamp - jolts_delta <= now <= ev.timestamp:
                    return f"JOLTS/PMI/GDP proximity ({ev.category}: {ev.name})"
        return None

    def is_post_news_high_vol(self, now_utc: datetime, settings: Settings) -> bool:
        """True if within high_vol_post_news_hours after FOMC or CPI."""
        now = self._ensure_utc(now_utc)
        window = timedelta(hours=settings.high_vol_post_news_hours)
        for ev in self.events:
            if ev.category in HIGH_VOL_CATEGORIES and ev.timestamp <= now <= ev.timestamp + window:
                return True
        return False

    def fed_chair_speech_in_window(self, start_utc: datetime, end_utc: datetime) -> bool:
        """True if a Fed Chair speech occurred inside [start_utc, end_utc]."""
        s = self._ensure_utc(start_utc)
        e = self._ensure_utc(end_utc)
        return any(ev.category == "FED_CHAIR" and s <= ev.timestamp <= e for ev in self.events)

    def latest_major_spike_time(self, now_utc: datetime) -> Optional[datetime]:
        """Return most recent FOMC/CPI/NFP/PPI/PCE event timestamp <= now_utc."""
        now = self._ensure_utc(now_utc)
        latest: Optional[datetime] = None
        for ev in self.events:
            if ev.category in NO_ENTRY_BEFORE_CATEGORIES and ev.timestamp <= now:
                latest = ev.timestamp
        return latest
