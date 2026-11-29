"""CLI script to backtest all Victor Protocol variants on historical BTC H1 data."""

from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone

from victor_bot.backtest.engine import run_variant_matrix
from victor_bot.config import Settings
from victor_bot.data.calendar import EconomicCalendar
from victor_bot.data.feed import fetch_public_btc_h1, fetch_public_xauusd_h1, load_ohlcv_csv


def main() -> None:
    parser = argparse.ArgumentParser(description="Backtest Victor Protocol variants")
    parser.add_argument("--symbol", type=str, default="XAUUSD", help="XAUUSD (default) or BTCUSDT")
    parser.add_argument("--csv", type=str, default="", help="Path to local H1 OHLCV CSV (UTC)")
    parser.add_argument("--calendar", type=str, default="", help="Path to historical economic calendar CSV/JSON")
    parser.add_argument("--days", type=int, default=180, help="Days of public H1 data to fetch if --csv omitted")
    args = parser.parse_args()

    settings = Settings()
    if args.csv:
        h1_df = load_ohlcv_csv(args.csv)
    elif args.symbol.upper().startswith("XAU"):
        print(f"Fetching {args.days} days of public Gold H1 data (GC=F proxy for XAUUSD)...")
        h1_df = fetch_public_xauusd_h1(days=args.days)
    else:
        end_utc = datetime.now(timezone.utc)
        start_utc = end_utc - timedelta(days=args.days)
        print(f"Fetching {args.days} days of public BTCUSDT H1 data ({start_utc.date()} -> {end_utc.date()})...")
        h1_df = fetch_public_btc_h1(start_utc, end_utc)

    cal = EconomicCalendar.from_csv(args.calendar) if args.calendar else EconomicCalendar()
    if cal.is_empty:
        print("WARNING: No historical economic calendar provided; news blackout & post-news rules are NOT backtested.")

    reports = run_variant_matrix(h1_df, settings, calendar=cal)
    print(f"\n=== Victor Protocol {args.symbol.upper()} Backtest Matrix ===")
    header = f"{'Variant':<26} {'Trades':>6} {'Win%':>7} {'PF':>7} {'Net($)':>10} {'Ret%':>8} {'MaxDD%':>8} {'Sharpe':>7} {'Exp($)':>9}"
    print(header)
    print("-" * len(header))
    for r in reports:
        print(
            f"{r.variant_name:<26} {r.total_trades:>6} {r.win_rate:>7.2f} {r.profit_factor:>7.2f} "
            f"{r.net_pnl_usd:>10.2f} {r.return_pct:>8.2f} {r.max_drawdown_pct:>8.2f} "
            f"{r.sharpe_annualized:>7.2f} {r.expectancy_usd:>9.2f}"
        )


if __name__ == "__main__":
    main()
