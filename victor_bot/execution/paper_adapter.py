"""Deterministic paper/dry-run broker adapter for backtesting and local validation."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Dict, List, Optional

from victor_bot.config import Settings
from victor_bot.execution.broker_base import BrokerAdapter
from victor_bot.models import EntrySignal, Position, Side, SymbolSpec
from victor_bot.risk.controls import validate_sl_modification


class PaperBrokerAdapter(BrokerAdapter):
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.balance = settings.starting_balance
        self.positions: Dict[str, Position] = {}
        self.closed_positions: List[Position] = []
        self.connected = False

    def connect(self) -> None:
        self.connected = True

    def get_symbol_spec(self, symbol: str) -> SymbolSpec:
        return SymbolSpec(
            symbol=symbol,
            tick_size=self.settings.tick_size,
            contract_size=self.settings.contract_size,
            value_per_dollar_per_lot=self.settings.value_per_dollar_per_lot,
            min_lot=self.settings.min_lot,
            lot_step=self.settings.lot_step,
            max_lot=self.settings.max_lot,
        )

    def get_account_balance(self) -> float:
        return self.balance

    def get_open_positions(self) -> List[Position]:
        return list(self.positions.values())

    def place_order(self, signal: EntrySignal, trade_idea_id: str, fill_price: Optional[float] = None) -> Position:
        if signal.sl_price <= 0:
            raise ValueError("Refusing to place order without SL")
        px = fill_price if fill_price is not None else signal.entry_price
        pos_id = f"PAPER-{uuid.uuid4().hex[:10]}"
        pos = Position(
            position_id=pos_id,
            trade_idea_id=trade_idea_id,
            pyramid_leg=signal.pyramid_leg,
            side=signal.side,
            lot_size=signal.lot_size,
            entry_price=px,
            sl_price=signal.sl_price,
            tp1_price=signal.tp1_price,
            tp2_price=signal.tp2_price,
            opened_at=signal.timestamp,
        )
        self.positions[pos_id] = pos
        return pos

    def modify_sl_tp(self, position_id: str, new_sl: float, new_tp: Optional[float] = None) -> Position:
        pos = self.positions[position_id]
        allowed, reason = validate_sl_modification(pos, new_sl)
        if not allowed:
            raise ValueError(reason)
        pos.sl_price = new_sl
        if new_tp is not None:
            pos.tp2_price = new_tp
        return pos

    def close_position(
        self,
        position_id: str,
        close_price: Optional[float] = None,
        closed_at: Optional[datetime] = None,
        reason: str = "",
        fraction: float = 1.0,
    ) -> Position:
        pos = self.positions[position_id]
        px = close_price if close_price is not None else pos.entry_price
        ts = closed_at or datetime.now(timezone.utc)
        close_lot = pos.lot_size * fraction
        price_diff = (px - pos.entry_price) if pos.side == Side.BUY else (pos.entry_price - px)
        pnl = price_diff * close_lot * self.settings.value_per_dollar_per_lot
        self.balance += pnl

        if fraction >= 0.999:
            pos.closed_at = ts
            pos.close_price = px
            pos.close_reason = reason
            pos.realized_pnl = pnl
            del self.positions[position_id]
            self.closed_positions.append(pos)
            return pos

        # Partial close
        pos.lot_size = round(pos.lot_size - close_lot, 4)
        pos.tp1_hit = True
        closed_slice = pos.model_copy(
            update={
                "position_id": f"{pos.position_id}-PART",
                "lot_size": close_lot,
                "closed_at": ts,
                "close_price": px,
                "close_reason": reason,
                "realized_pnl": pnl,
            }
        )
        self.closed_positions.append(closed_slice)
        return closed_slice

    def close_all_positions(
        self,
        close_price: Optional[float] = None,
        closed_at: Optional[datetime] = None,
        reason: str = "",
    ) -> List[Position]:
        closed: List[Position] = []
        for pid in list(self.positions.keys()):
            closed.append(self.close_position(pid, close_price=close_price, closed_at=closed_at, reason=reason, fraction=1.0))
        return closed
