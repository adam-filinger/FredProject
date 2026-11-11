"""
execution.py - Automated trade execution from trading signals.

This module executes BUY and SELL orders based on watchlist signals:
- SELL signals: liquidates a fraction (default 50%) of open positions.
- BUY signals: allocates available budget equally across all BUY candidates.
- Zero-budget / self-funding mode:
    If budget == 0: executes all SELL signals FIRST, calculates the total
    freed funds from sold positions, and redistributes those freed funds
    equally across all BUY signals.

Public API
----------
execute_trades(signals=None, budget=10_000.0, sell_fraction=0.5, fee=0.0, verbose=True)
    Execute orders for the provided or current signals.
"""

import os
import sys
from typing import Optional, Tuple, Dict, Any, List

import pandas as pd
import yfinance as yf

# Ensure src/ is importable
_SRC = os.path.dirname(os.path.abspath(__file__))
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)

import db
import trades
import price_data


def _fetch_live_price(ticker: str) -> Optional[float]:
    """
    Fetch the latest market price for a ticker using yfinance.
    Falls back to regularMarketPrice, previousClose, or the latest price in DB.
    """
    try:
        t = yf.Ticker(ticker)
        price = t.info.get("currentPrice")
        if price is None or price <= 0:
            info = t.info
            price = info.get("regularMarketPrice") or info.get("previousClose")
        if price and price > 0:
            return float(price)
    except Exception:
        pass

    # Fallback: check price_data table
    try:
        closes = price_data.load(ticker)
        if not closes.empty:
            return float(closes["close"].iloc[-1])
    except Exception:
        pass

    return None


def execute_trades(
    signals: Optional[pd.DataFrame] = None,
    budget: float = 0.0,
    sell_fraction: float = 0.5,
    fee: float = 0.0,
    verbose: bool = True,
) -> Dict[str, Any]:
    """
    Execute BUY and SELL orders from signals.

    Parameters
    ----------
    signals       : DataFrame with columns 'ticker' and 'signal' ('BUY', 'SELL', 'HOLD').
                    If None, runs the quant signal analysis on the watchlist.
    budget        : Total dollars to allocate across BUY signals.
                    If 0: executes all SELL signals first, then redistributes the
                    total freed funds from the sold positions across BUY signals.
    sell_fraction : Fraction of the open position to sell (default 0.5 = 50%).
    fee           : Commission / fee per order in dollars (default 0.0).
    verbose       : Whether to print progress to the console (default True).

    Returns
    -------
    dict with summary:
        budget         : input budget
        freed_funds    : total cash generated from SELL orders
        executed_sells : list of dicts with sell trade details
        executed_buys  : list of dicts with buy trade details
    """
    db.init_all_tables()

    if signals is None:
        try:
            import signal_ensemble
            pipeline = signal_ensemble.EnsembleSignalPipeline()
            signals = pipeline.analyse_watchlist()
        except Exception:
            import quant
            signals = quant.analyse_watchlist()

    buy_tickers: List[str] = signals.loc[signals["signal"] == "BUY", "ticker"].tolist()
    sell_tickers: List[str] = signals.loc[signals["signal"] == "SELL", "ticker"].tolist()

    if verbose:
        print(f"BUY signals:  {buy_tickers}")
        print(f"SELL signals: {sell_tickers}\n")

    pnl = trades.pnl_by_ticker()

    executed_sells = []
    executed_buys = []
    total_freed_funds = 0.0

    def _do_sell(ticker: str) -> Tuple[Optional[int], float]:
        open_qty = float(pnl.loc[ticker, "open_qty"]) if ticker in pnl.index else 0.0
        if open_qty <= 0:
            if verbose:
                print(f"  ⏭️  {ticker}: no open position — skipping SELL.")
            return None, 0.0

        sell_qty = round(open_qty * sell_fraction, 4)
        if sell_qty <= 0:
            if verbose:
                print(f"  ⏭️  {ticker}: position too small to halve — skipping.")
            return None, 0.0

        live_price = _fetch_live_price(ticker)
        if live_price is None or live_price <= 0:
            if verbose:
                print(f"  ⚠️  {ticker}: could not fetch live price — skipping.")
            return None, 0.0

        order_id = trades.record_order(
            ticker, "SELL", quantity=sell_qty, price=live_price, fee=fee
        )
        proceeds = round(sell_qty * live_price - fee, 2)
        if verbose:
            print(
                f"  🔴 SELL {ticker:8s}  {sell_qty:>10.4f} shares @ ${live_price:>10.2f}  "
                f"freed ${proceeds:>10.2f}  (order #{order_id})"
            )
        return order_id, proceeds

    def _do_buy(ticker: str, alloc_amount: float) -> Optional[int]:
        live_price = _fetch_live_price(ticker)
        if live_price is None or live_price <= 0:
            if verbose:
                print(f"  ⚠️  {ticker}: could not fetch live price — skipping.")
            return None

        qty = round(alloc_amount / live_price, 4)
        if qty <= 0:
            if verbose:
                print(f"  ⚠️  {ticker}: computed qty is 0 — skipping.")
            return None

        order_id = trades.record_order(
            ticker, "BUY", quantity=qty, price=live_price, fee=fee
        )
        if verbose:
            print(
                f"  🟢 BUY  {ticker:8s}  {qty:>10.4f} shares @ ${live_price:>10.2f}  "
                f"(${alloc_amount:>10.2f})  (order #{order_id})"
            )
        return order_id

    # ── CASE 1: BUDGET == 0 (Self-funding / Rebalancing Mode) ────────────────
    if budget == 0:
        if verbose:
            print("Budget is $0.00: executing SELL signals first to free capital...\n")

        # 1. Execute all SELL signals first
        if sell_tickers:
            for ticker in sell_tickers:
                try:
                    oid, proceeds = _do_sell(ticker)
                    if oid is not None:
                        executed_sells.append({
                            "ticker": ticker,
                            "order_id": oid,
                            "proceeds": proceeds,
                        })
                        total_freed_funds += proceeds
                except Exception as e:
                    if verbose:
                        print(f"  ❌ {ticker}: {e}")
        else:
            if verbose:
                print("No SELL signals — nothing to sell.")

        if verbose:
            print(f"\nTotal funds freed from sales: ${total_freed_funds:,.2f}\n")

        # 2. Redistribute freed funds to BUY signals
        if total_freed_funds > 0 and buy_tickers:
            per_stock = total_freed_funds / len(buy_tickers)
            if verbose:
                print(f"Redistributing ${per_stock:,.2f} per BUY signal ({len(buy_tickers)} stocks)\n")
            for ticker in buy_tickers:
                try:
                    oid = _do_buy(ticker, per_stock)
                    if oid is not None:
                        executed_buys.append({
                            "ticker": ticker,
                            "order_id": oid,
                            "allocated": per_stock,
                        })
                except Exception as e:
                    if verbose:
                        print(f"  ❌ {ticker}: {e}")
        elif not buy_tickers:
            if verbose:
                print("No BUY signals — freed funds remain in cash.")
        else:
            if verbose:
                print("⚠️  No funds were freed from SELL orders — skipping BUY execution.")

    # ── CASE 2: BUDGET > 0 (Fixed External Budget Mode) ──────────────────────
    else:
        # BUY first with specified budget
        if buy_tickers:
            per_stock = budget / len(buy_tickers)
            if verbose:
                print(f"Allocating ${per_stock:,.2f} per BUY signal ({len(buy_tickers)} stocks)\n")
            for ticker in buy_tickers:
                try:
                    oid = _do_buy(ticker, per_stock)
                    if oid is not None:
                        executed_buys.append({
                            "ticker": ticker,
                            "order_id": oid,
                            "allocated": per_stock,
                        })
                except Exception as e:
                    if verbose:
                        print(f"  ❌ {ticker}: {e}")
        else:
            if verbose:
                print("No BUY signals — nothing to buy.")

        if verbose:
            print()

        # SELL
        if sell_tickers:
            for ticker in sell_tickers:
                try:
                    oid, proceeds = _do_sell(ticker)
                    if oid is not None:
                        executed_sells.append({
                            "ticker": ticker,
                            "order_id": oid,
                            "proceeds": proceeds,
                        })
                        total_freed_funds += proceeds
                except Exception as e:
                    if verbose:
                        print(f"  ❌ {ticker}: {e}")
        else:
            if verbose:
                print("No SELL signals — nothing to sell.")

    if verbose:
        print("\n✅ Trade execution complete.")

    return {
        "budget": budget,
        "freed_funds": round(total_freed_funds, 2),
        "executed_sells": executed_sells,
        "executed_buys": executed_buys,
    }


if __name__ == "__main__":
    execute_trades()
