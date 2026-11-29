"""FastAPI control & monitoring API for the Victor Protocol XAUUSD trading bot."""

from __future__ import annotations

import json
from typing import Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from victor_bot.config import Settings
from victor_bot.engine import VictorTradingEngine

# Attempt to import the cTrader adapter; if unavailable (e.g., in paper mode), fall back to None
try:
    from victor_bot.execution.ctrader_adapter import CTraderBrokerAdapter
except Exception:  # pragma: no cover
    CTraderBrokerAdapter = None

# Paper mode adapter (always available)
from victor_bot.execution.paper_adapter import PaperBrokerAdapter

from victor_bot.storage.db import TradeDatabase

app = FastAPI(title="Victor Protocol XAUUSD Bot", version="1.0.0")
settings = Settings()

db = TradeDatabase(settings.database_url)

# Choose broker based on mode
if settings.victor_mode == "live":
    if CTraderBrokerAdapter is None:
        raise ImportError("cTrader adapter not available in live mode")
    broker = CTraderBrokerAdapter(settings)
else:
    broker = PaperBrokerAdapter(settings)

# In paper mode we need to start the mock broker connection
if settings.victor_mode != "live":
    broker.connect()

engine = VictorTradingEngine(settings=settings, broker=broker, db=db)


def verify_api_key(x_api_key: Optional[str] = Header(default=None)) -> None:
    if settings.victor_api_key and x_api_key != settings.victor_api_key:
        raise HTTPException(status_code=401, detail="Invalid or missing X-API-Key")


# ---------------------------------------------------------------------------
# API endpoints (declared BEFORE the static-file mount so they take priority)
# ---------------------------------------------------------------------------

@app.get("/health")
def health() -> dict:
    return {"status": "ok", "mode": settings.victor_mode, "symbol": settings.victor_symbol}


@app.get("/api/status", dependencies=[Depends(verify_api_key)])
def api_status() -> dict:
    summary = db.get_summary()
    try:
        balance = float(settings.starting_balance) + float(summary.get("net_pnl", 0))
    except Exception:
        balance = settings.starting_balance
    return {
        "mode": settings.victor_mode,
        "symbol": settings.victor_symbol,
        "paused": engine.paused,
        "balance": round(balance, 2),
        "bias": engine.current_bias.model_dump(),
        "risk_state": engine.risk_state.model_dump(),
        "open_positions_count": len(broker.get_open_positions()) if settings.victor_mode != "live" else None,
    }


@app.get("/api/summary", dependencies=[Depends(verify_api_key)])
def api_summary() -> dict:
    """Return a compact performance summary for monitoring dashboards."""
    return db.get_summary()


@app.get("/api/positions", dependencies=[Depends(verify_api_key)])
def api_positions() -> list:
    return [p.model_dump() for p in broker.get_open_positions()]


@app.get("/api/trades", dependencies=[Depends(verify_api_key)])
def api_trades(limit: int = 100) -> list:
    return db.list_trades(limit=limit)


@app.post("/api/pause", dependencies=[Depends(verify_api_key)])
def api_pause() -> dict:
    engine.paused = True
    return {"paused": True}


@app.post("/api/resume", dependencies=[Depends(verify_api_key)])
def api_resume() -> dict:
    if engine.risk_state.kill_switch_active:
        raise HTTPException(status_code=409, detail="Cannot resume while kill_switch_active=True")
    engine.paused = False
    return {"paused": False}


@app.post("/api/kill-switch", dependencies=[Depends(verify_api_key)])
def api_kill_switch() -> dict:
    engine.activate_kill_switch()
    return {"kill_switch_active": True, "paused": True}


# Keep old routes as aliases so nothing breaks
@app.get("/status", dependencies=[Depends(verify_api_key)])
def status() -> dict:
    return api_status()

@app.get("/summary", dependencies=[Depends(verify_api_key)])
def summary() -> dict:
    return api_summary()

@app.get("/positions", dependencies=[Depends(verify_api_key)])
def positions() -> list:
    return api_positions()

@app.get("/trades", dependencies=[Depends(verify_api_key)])
def trades(limit: int = 100) -> list:
    return api_trades(limit=limit)

@app.post("/pause", dependencies=[Depends(verify_api_key)])
def pause() -> dict:
    return api_pause()

@app.post("/resume", dependencies=[Depends(verify_api_key)])
def resume() -> dict:
    return api_resume()

@app.post("/kill-switch", dependencies=[Depends(verify_api_key)])
def kill_switch() -> dict:
    return api_kill_switch()


# ---------------------------------------------------------------------------
# Serve the front-end at "/" — MUST be last so API routes take priority
# ---------------------------------------------------------------------------
app.mount("/", StaticFiles(directory="frontend", html=True), name="frontend")
