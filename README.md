# tradbot

Victor Protocol autonomous trading bot for XAUUSD (Gold) using cTrader (Headway).

- FastAPI monitoring & dashboard (`/dashboard`)
- Configurable via environment variables (`VICTOR_*`)
- Live/live‑paper mode, risk controls, TP‑move‑all‑to‑BE variant
- SQLite/ Postgres persistence

## Quick start
```bash
uvicorn victor_bot.api.app:app --host 0.0.0.0 --port 8000
```
Visit `http://localhost:8000/dashboard` for a live view.
