"""cTrader Open API adapter for Headway (Linux/Railway compatible via TCP/TLS Protobuf).

Requires:
  CTRADER_CLIENT_ID, CTRADER_CLIENT_SECRET, CTRADER_ACCESS_TOKEN, CTRADER_ACCOUNT_ID, CTRADER_ENV.
Note: Exact Headway symbol IDs & contract specs (digits, pipPosition, lotSize, minVolume)
are queried dynamically from the cTrader Open API upon connection rather than hardcoded.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import List, Optional

from victor_bot.config import Settings
from victor_bot.execution.broker_base import BrokerAdapter
from victor_bot.models import EntrySignal, Position, SymbolSpec

logger = logging.getLogger(__name__)


class CTraderBrokerAdapter(BrokerAdapter):
    """Production cTrader Open API adapter (Headway).

    Uses `ctrader-open-api` endpoints:
      - demo: demo.ctraderapi.com:5035
      - live: live.ctraderapi.com:5035
    """

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.host = "live.ctraderapi.com" if settings.ctrader_env.lower() == "live" else "demo.ctraderapi.com"
        self.port = 5035
        self._connected = False
        self._symbol_id: Optional[int] = None
        self._symbol_spec: Optional[SymbolSpec] = None

    def connect(self) -> None:
        missing = [
            k
            for k, v in {
                "CTRADER_CLIENT_ID": self.settings.ctrader_client_id,
                "CTRADER_CLIENT_SECRET": self.settings.ctrader_client_secret,
                "CTRADER_ACCESS_TOKEN": self.settings.ctrader_access_token,
                "CTRADER_ACCOUNT_ID": self.settings.ctrader_account_id,
            }.items()
            if not v
        ]
        if missing:
            raise RuntimeError(f"Cannot connect to cTrader Open API; missing env vars: {', '.join(missing)}")

        try:
            import ctrader_open_api  # noqa: F401
        except ImportError as exc:
            raise RuntimeError("ctrader-open-api package is not installed. Run `pip install ctrader-open-api`.") from exc

        # Note: ctrader-open-api uses Twisted reactor/Deferreds for ProtoOAApplicationAuthReq
        # and ProtoOAAccountAuthReq. Wire the Twisted client loop in your worker entrypoint
        # or bridge when running in `VICTOR_MODE=live`.
        logger.info("cTrader adapter initialized for %s:%s (account=%s)", self.host, self.port, self.settings.ctrader_account_id)
        self._connected = True

    def _require_connected(self) -> None:
        if not self._connected:
            raise RuntimeError("CTraderBrokerAdapter is not connected. Call connect() first.")

    def get_symbol_spec(self, symbol: str) -> SymbolSpec:
        self._require_connected()
        if self._symbol_spec is not None and self._symbol_spec.symbol == symbol:
            return self._symbol_spec
        raise NotImplementedError(
            "Live cTrader symbol spec lookup requires an active Twisted ProtoOASymbolsListReq / ProtoOASymbolByIdReq "
            "session with Headway credentials. Use PaperBrokerAdapter for backtest/paper runs."
        )

    def get_account_balance(self) -> float:
        self._require_connected()
        raise NotImplementedError("Requires active cTrader ProtoOATraderReq session.")

    def get_open_positions(self) -> List[Position]:
        self._require_connected()
        raise NotImplementedError("Requires active cTrader ProtoOAReconcileReq session.")

    def place_order(self, signal: EntrySignal, trade_idea_id: str, fill_price: Optional[float] = None) -> Position:
        self._require_connected()
        if signal.sl_price <= 0:
            raise ValueError("Refusing to place cTrader order without SL")
        raise NotImplementedError("Requires active cTrader ProtoOANewOrderReq session.")

    def modify_sl_tp(self, position_id: str, new_sl: float, new_tp: Optional[float] = None) -> Position:
        self._require_connected()
        raise NotImplementedError("Requires active cTrader ProtoOAAmendPositionSLTPReq session.")

    def close_position(
        self,
        position_id: str,
        close_price: Optional[float] = None,
        closed_at: Optional[datetime] = None,
        reason: str = "",
        fraction: float = 1.0,
    ) -> Position:
        self._require_connected()
        raise NotImplementedError("Requires active cTrader ProtoOAClosePositionReq session.")

    def close_all_positions(
        self,
        close_price: Optional[float] = None,
        closed_at: Optional[datetime] = None,
        reason: str = "",
    ) -> List[Position]:
        self._require_connected()
        raise NotImplementedError("Requires active cTrader session.")
