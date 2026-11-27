"""Core domain models shared across data, signals, risk, execution, and backtesting."""

from datetime import datetime
from enum import Enum
from typing import Optional
from pydantic import BaseModel, Field


class Direction(str, Enum):
    BULLISH = "BULLISH"
    BEARISH = "BEARISH"
    NONE = "NONE"


class Side(str, Enum):
    BUY = "BUY"
    SELL = "SELL"


class ZoneType(str, Enum):
    DEMAND = "DEMAND"
    SUPPLY = "SUPPLY"


class OrderType(str, Enum):
    MARKET = "MARKET"
    LIMIT = "LIMIT"


class Candle(BaseModel):
    timestamp: datetime  # UTC close or open? Canonical: bar OPEN time in UTC.
    open: float
    high: float
    low: float
    close: float
    volume: float = 0.0
    spread: Optional[float] = None

    @property
    def range(self) -> float:
        return max(self.high - self.low, 0.0)

    @property
    def body(self) -> float:
        return abs(self.close - self.open)

    @property
    def body_ratio(self) -> float:
        return self.body / self.range if self.range > 0 else 0.0

    @property
    def upper_wick(self) -> float:
        return self.high - max(self.open, self.close)

    @property
    def lower_wick(self) -> float:
        return min(self.open, self.close) - self.low

    @property
    def is_bullish(self) -> bool:
        return self.close > self.open

    @property
    def is_bearish(self) -> bool:
        return self.close < self.open


class BiasState(BaseModel):
    direction: Direction
    q1_structure: Direction
    q2_position: Direction
    q3_momentum: Direction
    invalidated_by_reversal: bool = False
    key_support: Optional[float] = None
    key_resistance: Optional[float] = None
    reason: str = ""


class Zone(BaseModel):
    zone_id: str
    zone_type: ZoneType
    top: float
    bottom: float
    created_at: datetime
    is_post_news: bool = False
    invalidated: bool = False
    invalidation_reason: str = ""

    @property
    def width(self) -> float:
        return self.top - self.bottom


class SymbolSpec(BaseModel):
    symbol: str
    tick_size: float
    contract_size: float
    value_per_dollar_per_lot: float
    min_lot: float
    lot_step: float
    max_lot: float


class EconomicEvent(BaseModel):
    timestamp: datetime  # UTC
    name: str
    currency: str = "USD"
    impact: str = "HIGH"  # HIGH | MEDIUM | LOW
    category: str = ""    # FOMC | CPI | NFP | PPI | PCE | FED_CHAIR | JOLTS | PMI | GDP


class EntrySignal(BaseModel):
    timestamp: datetime
    side: Side
    zone_id: str
    entry_price: float
    sl_price: float
    tp1_price: Optional[float] = None
    tp2_price: Optional[float] = None
    order_type: OrderType = OrderType.MARKET
    lot_size: float
    pyramid_leg: int = 1  # 1, 2, or 3
    reason: str = ""


class Position(BaseModel):
    position_id: str
    trade_idea_id: str
    pyramid_leg: int
    side: Side
    lot_size: float
    entry_price: float
    sl_price: float
    tp1_price: Optional[float] = None
    tp2_price: Optional[float] = None
    opened_at: datetime
    breakeven_moved: bool = False
    tp1_hit: bool = False
    unrealized_pnl: float = 0.0
    realized_pnl: float = 0.0
    closed_at: Optional[datetime] = None
    close_price: Optional[float] = None
    close_reason: str = ""


class RiskState(BaseModel):
    trading_day: str  # YYYY-MM-DD UTC
    week_id: str      # YYYY-Www UTC
    daily_realized_pnl: float = 0.0
    weekly_realized_pnl: float = 0.0
    week_starting_balance: float = 10000.0
    consecutive_losses_today: int = 0
    last_loss_at: Optional[datetime] = None
    weekly_lockout_until: Optional[datetime] = None
    daily_halted: bool = False
    daily_halt_reason: str = ""
    kill_switch_active: bool = False


class AdvisorDecision(BaseModel):
    veto: bool = False
    reason: str = "LLM advisor disabled or approved"
