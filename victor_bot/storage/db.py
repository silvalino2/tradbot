"""SQLite / Postgres persistence for trade logs, journal entries, and equity snapshots."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import List, Optional

from sqlalchemy import DateTime, Float, Integer, String, Text, create_engine, func
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from victor_bot.models import Position


class Base(DeclarativeBase):
    pass


class TradeRecord(Base):
    __tablename__ = "trades"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    position_id: Mapped[str] = mapped_column(String(64), index=True)
    trade_idea_id: Mapped[str] = mapped_column(String(64), index=True)
    pyramid_leg: Mapped[int] = mapped_column(Integer)
    side: Mapped[str] = mapped_column(String(8))
    lot_size: Mapped[float] = mapped_column(Float)
    entry_price: Mapped[float] = mapped_column(Float)
    sl_price: Mapped[float] = mapped_column(Float)
    tp1_price: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    tp2_price: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    closed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    close_price: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    realized_pnl: Mapped[float] = mapped_column(Float, default=0.0)
    close_reason: Mapped[str] = mapped_column(String(256), default="")
    journal_note: Mapped[str] = mapped_column(Text, default="")


class EquitySnapshot(Base):
    __tablename__ = "equity_snapshots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    balance: Mapped[float] = mapped_column(Float)
    open_positions: Mapped[int] = mapped_column(Integer)


class TradeDatabase:
    def __init__(self, database_url: str) -> None:
        connect_args = {"check_same_thread": False} if database_url.startswith("sqlite") else {}
        self.engine = create_engine(database_url, connect_args=connect_args, future=True)
        Base.metadata.create_all(self.engine)
        self.SessionLocal = sessionmaker(bind=self.engine, expire_on_commit=False)

    def log_trade(self, pos: Position, journal_note: str = "") -> None:
        with self.SessionLocal() as session:
            rec = TradeRecord(
                position_id=pos.position_id,
                trade_idea_id=pos.trade_idea_id,
                pyramid_leg=pos.pyramid_leg,
                side=pos.side.value,
                lot_size=pos.lot_size,
                entry_price=pos.entry_price,
                sl_price=pos.sl_price,
                tp1_price=pos.tp1_price,
                tp2_price=pos.tp2_price,
                opened_at=pos.opened_at,
                closed_at=pos.closed_at,
                close_price=pos.close_price,
                realized_pnl=pos.realized_pnl,
                close_reason=pos.close_reason,
                journal_note=journal_note,
            )
            session.add(rec)
            session.commit()

    def log_equity(self, balance: float, open_positions: int, ts: Optional[datetime] = None) -> None:
        with self.SessionLocal() as session:
            session.add(
                EquitySnapshot(
                    timestamp=ts or datetime.now(timezone.utc),
                    balance=balance,
                    open_positions=open_positions,
                )
            )
            session.commit()

    def list_trades(self, limit: int = 100) -> List[dict]:
        with self.SessionLocal() as session:
            rows = session.query(TradeRecord).order_by(TradeRecord.id.desc()).limit(limit).all()
            return [
                {
                    "position_id": r.position_id,
                    "trade_idea_id": r.trade_idea_id,
                    "pyramid_leg": r.pyramid_leg,
                    "side": r.side,
                    "lot_size": r.lot_size,
                    "entry_price": r.entry_price,
                    "sl_price": r.sl_price,
                    "close_price": r.close_price,
                    "realized_pnl": r.realized_pnl,
                    "close_reason": r.close_reason,
                    "opened_at": r.opened_at.isoformat() if r.opened_at else None,
                    "closed_at": r.closed_at.isoformat() if r.closed_at else None,
                    "journal_note": r.journal_note,
                }
                for r in rows
            ]

    def get_summary(self) -> dict:
        """Return simple performance summary for dashboard."""
        from sqlalchemy import func
        with self.SessionLocal() as session:
            total = session.query(TradeRecord).count()
            if total == 0:
                return {"trades": 0, "win_percent": 0, "net_pnl": 0, "profit_factor": None}
            wins = session.query(TradeRecord).filter(TradeRecord.realized_pnl > 0).count()
            loss_sum = session.query(TradeRecord).filter(TradeRecord.realized_pnl < 0).with_entities(func.sum(TradeRecord.realized_pnl)).scalar() or 0
            profit_sum = session.query(TradeRecord).filter(TradeRecord.realized_pnl > 0).with_entities(func.sum(TradeRecord.realized_pnl)).scalar() or 0
            profit_factor = (profit_sum / -loss_sum) if loss_sum != 0 else None
            return {
                "trades": total,
                "win_percent": round(wins / total * 100, 2),
                "net_pnl": round(profit_sum + loss_sum, 2),
                "profit_factor": round(profit_factor, 2) if profit_factor is not None else None,
            }
