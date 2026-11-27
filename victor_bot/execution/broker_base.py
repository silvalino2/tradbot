"""Abstract BrokerAdapter interface for live, demo, and paper execution."""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime
from typing import List, Optional

from victor_bot.models import EntrySignal, Position, SymbolSpec


class BrokerAdapter(ABC):
    @abstractmethod
    def connect(self) -> None:
        """Authenticate and establish broker connection."""

    @abstractmethod
    def get_symbol_spec(self, symbol: str) -> SymbolSpec:
        """Fetch contract/tick/lot specifications from the broker."""

    @abstractmethod
    def get_account_balance(self) -> float:
        """Return current account balance in account currency."""

    @abstractmethod
    def get_open_positions(self) -> List[Position]:
        """Return currently open positions."""

    @abstractmethod
    def place_order(self, signal: EntrySignal, trade_idea_id: str, fill_price: Optional[float] = None) -> Position:
        """Place a market or limit order with mandatory SL (and optional TP)."""

    @abstractmethod
    def modify_sl_tp(self, position_id: str, new_sl: float, new_tp: Optional[float] = None) -> Position:
        """Modify SL/TP on an open position."""

    @abstractmethod
    def close_position(
        self,
        position_id: str,
        close_price: Optional[float] = None,
        closed_at: Optional[datetime] = None,
        reason: str = "",
        fraction: float = 1.0,
    ) -> Position:
        """Close full or partial position."""

    @abstractmethod
    def close_all_positions(
        self,
        close_price: Optional[float] = None,
        closed_at: Optional[datetime] = None,
        reason: str = "",
    ) -> List[Position]:
        """Close all open positions immediately."""
