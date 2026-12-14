"""
trades.py - Executed orders ledger and FIFO profit/loss calculator.

This module records buy and sell orders for watchlist stocks and
computes realised and unrealised profit/loss using FIFO matching.

Prices are stored internally as integer cents (× 100), consistent
with the price_data table convention.  All public-facing values
(DataFrames, print_pnl_report) use decimal dollars/currency units.

Public API
----------
record_order(ticker, side, quantity, price, executed_at, fee, notes)
    Insert one executed order into the database.

load(ticker)
    Return all orders for a single ticker as a DataFrame.

load_all()
    Return all orders for every ticker as a DataFrame.

pnl_by_ticker()
    FIFO P&L summary per ticker (realised P&L, realised %, open lots, avg cost).

pnl_all(use_live_prices=True)
    Full portfolio P&L: realised + unrealised (mark-to-market), in dollars and percent.

print_pnl_report(use_live_prices=True)
    Formatted console report with dollar and percentage P&L.

daily_pnl_history(horizon=None, days=None, start_date=None, end_date=None, ticker=None, trading_days_only=True)
    Return a daily historical P&L table (one row per day) using closing prices as reference.

print_daily_pnl_report(...)
    Formatted console report displaying the daily historical P&L table.
"""

import sys
import os
from datetime import datetime, timezone, date
from typing import Optional, Union, List, Dict, Any, Tuple

import pandas as pd

# Ensure src/ is importable when run as a script
_SRC = os.path.dirname(os.path.abspath(__file__))
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)

import db

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _now_utc() -> str:
    """Return the current UTC time as an ISO-8601 string."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _to_cents(price: float) -> int:
    """Convert a decimal price (dollars) to integer cents."""
    return round(price * 100)


def _to_dollars(cents: int) -> float:
    """Convert integer cents to decimal dollars."""
    return cents / 100.0


def _resolve_stock_id(cur, ticker: str) -> int:
    """
    Return the stock.ID for *ticker*.
    Raises ValueError if the ticker is not in the watchlist.
    """
    row = cur.execute(
        "SELECT ID FROM stock WHERE ticker = ?", (ticker.upper(),)
    ).fetchone()
    if row is None:
        raise ValueError(
            f"Ticker '{ticker}' not found in the watchlist. "
            "Add it first with watchlist.add() before recording orders."
        )
    return row[0]


# ---------------------------------------------------------------------------
# Write operations
# ---------------------------------------------------------------------------

def record_order(
    ticker: str,
    side: str,
    quantity: float,
    price: float,
    executed_at: Optional[str] = None,
    fee: float = 0.0,
    notes: Optional[str] = None,
) -> int:
    """
    Insert one executed order into the database.

    Parameters
    ----------
    ticker      : stock ticker, e.g. "AAPL"
    side        : "BUY" or "SELL" (case-insensitive)
    quantity    : number of shares (fractional shares are supported)
    price       : execution price per share in decimal dollars/currency
    executed_at : UTC ISO-8601 timestamp string; defaults to now if omitted
    fee         : total commission/fee in decimal dollars (default 0)
    notes       : optional free-text comment

    Returns
    -------
    int : the row id (executed_orders.id) of the newly inserted order
    """
    side = side.upper()
    if side not in ("BUY", "SELL"):
        raise ValueError(f"side must be 'BUY' or 'SELL', got '{side}'")
    if quantity <= 0:
        raise ValueError(f"quantity must be positive, got {quantity}")
    if price < 0:
        raise ValueError(f"price must be non-negative, got {price}")

    executed_at = executed_at or _now_utc()
    price_cents = _to_cents(price)
    fee_cents = _to_cents(fee)

    conn = db.get_conn()
    try:
        cur = conn.cursor()
        stock_id = _resolve_stock_id(cur, ticker)
        cur.execute(
            """
            INSERT INTO executed_orders
                (stock_id, ticker, side, executed_at, quantity, price_cents, fee_cents, notes)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (stock_id, ticker.upper(), side, executed_at,
             quantity, price_cents, fee_cents, notes),
        )
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Read operations
# ---------------------------------------------------------------------------

def load(ticker: str) -> pd.DataFrame:
    """
    Return all executed orders for *ticker* as a DataFrame.

    Columns
    -------
    id, stock_id, ticker, side, executed_at, quantity,
    price (dollars), fee (dollars), notes
    """
    conn = db.get_conn()
    try:
        df = pd.read_sql_query(
            """
            SELECT id, stock_id, ticker, side, executed_at, quantity,
                   price_cents, fee_cents, notes
            FROM executed_orders
            WHERE ticker = ?
            ORDER BY executed_at ASC
            """,
            conn,
            params=(ticker.upper(),),
        )
    finally:
        conn.close()

    if df.empty:
        return df

    df["price"] = df["price_cents"].apply(_to_dollars)
    df["fee"] = df["fee_cents"].apply(_to_dollars)
    df = df.drop(columns=["price_cents", "fee_cents"])
    df["executed_at"] = pd.to_datetime(df["executed_at"], utc=True)
    return df


def load_all() -> pd.DataFrame:
    """
    Return all executed orders for every ticker as a DataFrame.
    Columns are the same as load().
    """
    conn = db.get_conn()
    try:
        df = pd.read_sql_query(
            """
            SELECT id, stock_id, ticker, side, executed_at, quantity,
                   price_cents, fee_cents, notes
            FROM executed_orders
            ORDER BY ticker ASC, executed_at ASC
            """,
            conn,
        )
    finally:
        conn.close()

    if df.empty:
        return df

    df["price"] = df["price_cents"].apply(_to_dollars)
    df["fee"] = df["fee_cents"].apply(_to_dollars)
    df = df.drop(columns=["price_cents", "fee_cents"])
    df["executed_at"] = pd.to_datetime(df["executed_at"], utc=True)
    return df


# ---------------------------------------------------------------------------
# FIFO P&L engine
# ---------------------------------------------------------------------------

def _fifo_pnl(orders: pd.DataFrame) -> dict:
    """
    Run FIFO matching on a single ticker's orders DataFrame.

    Parameters
    ----------
    orders : DataFrame with columns side, quantity, price, fee
             sorted by executed_at ASC (oldest first)

    Returns
    -------
    dict with keys:
        realised_pnl    : total realised P&L in dollars (after fees)
        realised_pnl_pct: percentage return on closed lots
        open_lots       : list of dicts {qty, cost_per_share}
                          representing remaining open BUY positions
        total_open_qty  : total shares still held
        avg_cost        : weighted-average cost per open share (incl. fees)
        total_fees      : all fees paid (both sides)
        realised_cost   : total cost basis of closed/matched lots
    """
    # Each open lot: {'qty': float, 'cost_per_share': float}
    open_lots: list = []
    realised_pnl = 0.0
    total_fees = 0.0
    realised_cost = 0.0

    for _, row in orders.iterrows():
        side = row["side"]
        qty = float(row["quantity"])
        price = float(row["price"])
        fee = float(row["fee"])
        total_fees += fee

        if side == "BUY":
            # Cost-per-share includes the buy-side fee spread across shares
            cost_per_share = price + (fee / qty if qty else 0)
            open_lots.append({"qty": qty, "cost_per_share": cost_per_share})

        elif side == "SELL":
            # Net proceeds per share after sell-side fee
            proceeds_per_share = price - (fee / qty if qty else 0)
            remaining_sell_qty = qty

            while remaining_sell_qty > 1e-9 and open_lots:
                lot = open_lots[0]
                matched_qty = min(lot["qty"], remaining_sell_qty)

                # Realised P&L for this matched portion
                realised_pnl += matched_qty * (proceeds_per_share - lot["cost_per_share"])
                realised_cost += matched_qty * lot["cost_per_share"]

                lot["qty"] -= matched_qty
                remaining_sell_qty -= matched_qty

                if lot["qty"] < 1e-9:
                    open_lots.pop(0)

            # If we sold more than we bought (short selling not modelled here),
            # warn and ignore the excess
            if remaining_sell_qty > 1e-9:
                print(
                    f"[trades] Warning: SELL quantity exceeds known open BUY lots "
                    f"by {remaining_sell_qty:.4f} shares. Excess ignored in P&L."
                )

    # Summarise open position
    total_open_qty = sum(lot["qty"] for lot in open_lots)
    if total_open_qty > 1e-9:
        avg_cost = (
            sum(lot["qty"] * lot["cost_per_share"] for lot in open_lots)
            / total_open_qty
        )
    else:
        avg_cost = 0.0

    realised_pnl_pct = (
        round((realised_pnl / realised_cost) * 100.0, 4)
        if realised_cost > 1e-9
        else 0.0
    )

    return {
        "realised_pnl": round(realised_pnl, 4),
        "realised_pnl_pct": realised_pnl_pct,
        "open_lots": open_lots,
        "total_open_qty": round(total_open_qty, 6),
        "avg_cost": round(avg_cost, 4),
        "total_fees": round(total_fees, 4),
        "realised_cost": round(realised_cost, 4),
    }


# ---------------------------------------------------------------------------
# Summary functions
# ---------------------------------------------------------------------------

def pnl_by_ticker() -> pd.DataFrame:
    """
    Compute FIFO P&L for every ticker that has executed orders.

    Returns
    -------
    DataFrame indexed by ticker with columns:
        realised_pnl    : realised gain/loss in dollars (after fees)
        realised_pnl_pct: percentage return on closed lots
        open_qty        : shares currently held
        avg_cost        : average cost per open share (incl. buy-side fees)
        total_fees      : all fees paid (buy + sell side)
        total_invested  : avg_cost x open_qty  (current book value of position)
        realised_cost   : total cost basis of closed lots
    """
    all_orders = load_all()
    if all_orders.empty:
        return pd.DataFrame(
            columns=["ticker", "realised_pnl", "realised_pnl_pct", "open_qty",
                     "avg_cost", "total_fees", "total_invested", "realised_cost"]
        ).set_index("ticker")

    records = []
    for ticker, group in all_orders.groupby("ticker"):
        result = _fifo_pnl(group.reset_index(drop=True))
        invested = result["avg_cost"] * result["total_open_qty"]
        records.append({
            "ticker": ticker,
            "realised_pnl": result["realised_pnl"],
            "realised_pnl_pct": result["realised_pnl_pct"],
            "open_qty": result["total_open_qty"],
            "avg_cost": result["avg_cost"],
            "total_fees": result["total_fees"],
            "total_invested": round(invested, 4),
            "realised_cost": result["realised_cost"],
        })

    df = pd.DataFrame(records).set_index("ticker")
    return df


def pnl_all(use_live_prices: bool = True, refresh: bool = True) -> pd.DataFrame:
    """
    Full portfolio P&L: realised + unrealised (mark-to-market).

    Parameters
    ----------
    use_live_prices : if True, fetch the most recent close from price_data
                      for mark-to-market unrealised P&L.
                      If False, unrealised_pnl, unrealised_pnl_pct,
                      and current_price columns will be NaN.

    Returns
    -------
    DataFrame indexed by ticker with columns:
        realised_pnl       : realised gain/loss in dollars
        realised_pnl_pct   : percentage return on closed lots
        open_qty           : shares still held
        avg_cost           : average cost per open share
        total_fees         : all fees paid
        total_invested     : book value of open position
        current_price      : most recent close price (if use_live_prices=True)
        market_value       : open_qty x current_price
        unrealised_pnl     : market_value - total_invested
        unrealised_pnl_pct : percentage unrealised gain/loss on open position
        total_pnl          : realised_pnl + unrealised_pnl
        total_pnl_pct      : percentage return on total capital deployed
        realised_cost      : total cost basis of closed lots
    """
    summary = pnl_by_ticker()
    if summary.empty:
        return summary

    if not use_live_prices:
        summary["current_price"] = float("nan")
        summary["market_value"] = float("nan")
        summary["unrealised_pnl"] = float("nan")
        summary["unrealised_pnl_pct"] = float("nan")
        summary["total_pnl"] = summary["realised_pnl"]
        summary["total_pnl_pct"] = summary.apply(
            lambda r: round((r["realised_pnl"] / r["realised_cost"] * 100.0), 4)
            if r.get("realised_cost", 0.0) > 1e-9 else 0.0,
            axis=1,
        )
        return summary

    # Lazily import price_data to avoid circular imports
    import price_data as pd_module

    if refresh:
        pd_module.ensure_fresh(list(summary.index))

    current_prices = {}
    for ticker in summary.index:
        try:
            closes = pd_module.load(ticker)
            if not closes.empty:
                current_prices[ticker] = float(closes["close"].iloc[-1])
        except Exception:
            current_prices[ticker] = float("nan")

    summary["current_price"] = summary.index.map(
        lambda t: current_prices.get(t, float("nan"))
    )
    summary["market_value"] = summary["open_qty"] * summary["current_price"]
    summary["unrealised_pnl"] = (
        summary["market_value"] - summary["total_invested"]
    )
    summary["unrealised_pnl_pct"] = summary.apply(
        lambda r: round((r["unrealised_pnl"] / r["total_invested"] * 100.0), 4)
        if pd.notna(r["unrealised_pnl"]) and r["total_invested"] > 1e-9
        else (0.0 if r["open_qty"] == 0 else float("nan")),
        axis=1,
    )
    summary["total_pnl"] = summary["realised_pnl"] + summary["unrealised_pnl"]
    summary["total_pnl_pct"] = summary.apply(
        lambda r: round((r["total_pnl"] / (r["realised_cost"] + r["total_invested"]) * 100.0), 4)
        if pd.notna(r["total_pnl"]) and (r["realised_cost"] + r["total_invested"]) > 1e-9
        else 0.0,
        axis=1,
    )

    # Round monetary and percentage columns
    for col in ["market_value", "unrealised_pnl", "unrealised_pnl_pct", "total_pnl", "total_pnl_pct"]:
        summary[col] = summary[col].round(4)

    return summary


# ---------------------------------------------------------------------------
# Console report
# ---------------------------------------------------------------------------

def print_pnl_report(use_live_prices: bool = True, refresh: bool = True) -> None:
    """
    Print a formatted P&L report to the console.

    Parameters
    ----------
    use_live_prices : mark-to-market unrealised P&L if True
    """
    df = pnl_all(use_live_prices=use_live_prices, refresh=refresh)

    header = "=" * 70
    print(f"\n{header}")
    print(f"  MacroScope -- Portfolio P&L Report")
    print(f"  Generated: {_now_utc()}")
    print(f"{header}")

    if df.empty:
        print("  No executed orders recorded yet.")
        print(header)
        return

    for ticker, row in df.iterrows():
        pnl_symbol = "+" if row["realised_pnl"] >= 0 else "-"
        r_pct = row.get("realised_pnl_pct", 0.0)
        if pd.isna(r_pct):
            r_str = "N/A"
        else:
            r_pct_sym = "+" if r_pct >= 0 else "-"
            r_str = f"{r_pct_sym}{abs(r_pct):.2f}%"

        print(f"\n  {ticker}")
        print(f"    Open position : {row['open_qty']:.4f} shares @ avg cost ${row['avg_cost']:.2f}")
        print(f"    Total invested: ${row['total_invested']:.2f}")
        print(f"    Total fees    : ${row['total_fees']:.2f}")
        print(f"    Realised P&L  : {pnl_symbol} ${abs(row['realised_pnl']):.2f} ({r_str})")

        if use_live_prices and not pd.isna(row.get("current_price")):
            upnl_sym = "+" if row["unrealised_pnl"] >= 0 else "-"
            tpnl_sym = "+" if row["total_pnl"] >= 0 else "-"

            u_pct = row.get("unrealised_pnl_pct")
            if pd.isna(u_pct):
                u_str = "N/A"
            else:
                u_pct_sym = "+" if u_pct >= 0 else "-"
                u_str = f"{u_pct_sym}{abs(u_pct):.2f}%"

            t_pct = row.get("total_pnl_pct")
            if pd.isna(t_pct):
                t_str = "N/A"
            else:
                t_pct_sym = "+" if t_pct >= 0 else "-"
                t_str = f"{t_pct_sym}{abs(t_pct):.2f}%"

            print(f"    Current price : ${row['current_price']:.2f}")
            print(f"    Market value  : ${row['market_value']:.2f}")
            print(f"    Unrealised P&L: {upnl_sym} ${abs(row['unrealised_pnl']):.2f} ({u_str})")
            print(f"    Total P&L     : {tpnl_sym} ${abs(row['total_pnl']):.2f} ({t_str})")

    # Portfolio totals
    print(f"\n{'-' * 70}")
    print(f"  PORTFOLIO TOTALS")
    print(f"    Total fees paid : ${df['total_fees'].sum():.2f}")
    total_real = df['realised_pnl'].sum()
    total_real_cost = df['realised_cost'].sum() if 'realised_cost' in df.columns else 0.0
    total_real_pct = (total_real / total_real_cost * 100.0) if total_real_cost > 1e-9 else 0.0
    tr_sym = "+" if total_real >= 0 else "-"
    tr_pct_sym = "+" if total_real_pct >= 0 else "-"
    print(f"    Total realised  : {tr_sym} ${abs(total_real):.2f} ({tr_pct_sym}{abs(total_real_pct):.2f}%)")

    if use_live_prices:
        total_inv = df["total_invested"].sum()
        total_unr = df["unrealised_pnl"].sum()
        total_pnl = df["total_pnl"].sum()
        total_unr_pct = (total_unr / total_inv * 100.0) if total_inv > 1e-9 else 0.0
        tot_cost = total_real_cost + total_inv
        total_pnl_pct = (total_pnl / tot_cost * 100.0) if tot_cost > 1e-9 else 0.0

        tu_sym = "+" if total_unr >= 0 else "-"
        tu_pct_sym = "+" if total_unr_pct >= 0 else "-"
        tp_sym = "+" if total_pnl >= 0 else "-"
        tp_pct_sym = "+" if total_pnl_pct >= 0 else "-"
        print(f"    Total unrealised: {tu_sym} ${abs(total_unr):.2f} ({tu_pct_sym}{abs(total_unr_pct):.2f}%)")
        print(f"    Grand total P&L : {tp_sym} ${abs(total_pnl):.2f} ({tp_pct_sym}{abs(total_pnl_pct):.2f}%)")
    print(header)


# ---------------------------------------------------------------------------
# Historical Daily P&L (Mark-to-Market by Closing Prices)
# ---------------------------------------------------------------------------

def _parse_horizon(
    horizon: Optional[Union[int, str]] = None,
    days: Optional[int] = None,
    start_date: Optional[Union[str, date, datetime, pd.Timestamp]] = None,
    end_date: Optional[Union[str, date, datetime, pd.Timestamp]] = None,
    max_date: Optional[date] = None,
) -> Tuple[Optional[date], date]:
    """
    Resolve start_date and end_date from flexible horizon parameters.

    Supported horizon formats:
    - int or integer string: number of days lookback (e.g. 30, "30")
    - string with suffix: "7d", "14d", "30d", "60d", "90d", "180d", "365d"
    - string weeks/months/years: "1w", "2w", "1m", "3m", "6m", "1y"
    - named presets: "short" (30d), "mid" (90d), "long" (365d), "ytd", "all", "max"
    """
    if max_date is None:
        max_date = datetime.now(timezone.utc).date()
    elif isinstance(max_date, str):
        max_date = datetime.strptime(max_date, "%Y-%m-%d").date()
    elif isinstance(max_date, (datetime, pd.Timestamp)):
        max_date = max_date.date()

    if end_date is not None:
        if isinstance(end_date, str):
            resolved_end = datetime.strptime(end_date, "%Y-%m-%d").date()
        elif isinstance(end_date, (datetime, pd.Timestamp)):
            resolved_end = end_date.date()
        elif isinstance(end_date, date):
            resolved_end = end_date
        else:
            resolved_end = max_date
    else:
        resolved_end = max_date

    resolved_start = None

    if start_date is not None:
        if isinstance(start_date, str):
            resolved_start = datetime.strptime(start_date, "%Y-%m-%d").date()
        elif isinstance(start_date, (datetime, pd.Timestamp)):
            resolved_start = start_date.date()
        elif isinstance(start_date, date):
            resolved_start = start_date
    elif days is not None:
        resolved_start = resolved_end - pd.Timedelta(days=days).to_pytimedelta()
    elif horizon is not None:
        if isinstance(horizon, int):
            resolved_start = resolved_end - pd.Timedelta(days=horizon).to_pytimedelta()
        elif isinstance(horizon, str):
            h = horizon.strip().lower()
            if h in ("all", "max"):
                resolved_start = None
            elif h == "ytd":
                resolved_start = date(resolved_end.year, 1, 1)
            elif h == "short":
                resolved_start = resolved_end - pd.Timedelta(days=30).to_pytimedelta()
            elif h == "mid":
                resolved_start = resolved_end - pd.Timedelta(days=90).to_pytimedelta()
            elif h == "long":
                resolved_start = resolved_end - pd.Timedelta(days=365).to_pytimedelta()
            elif h.endswith("d") and h[:-1].isdigit():
                resolved_start = resolved_end - pd.Timedelta(days=int(h[:-1])).to_pytimedelta()
            elif h.endswith("w") and h[:-1].isdigit():
                resolved_start = resolved_end - pd.Timedelta(days=int(h[:-1]) * 7).to_pytimedelta()
            elif h.endswith("m") and h[:-1].isdigit():
                resolved_start = resolved_end - pd.Timedelta(days=int(h[:-1]) * 30).to_pytimedelta()
            elif h.endswith("y") and h[:-1].isdigit():
                resolved_start = resolved_end - pd.Timedelta(days=int(h[:-1]) * 365).to_pytimedelta()
            elif h.isdigit():
                resolved_start = resolved_end - pd.Timedelta(days=int(h)).to_pytimedelta()
            else:
                raise ValueError(
                    f"Invalid horizon '{horizon}'. Expected int days or string such as "
                    "'7d', '14d', '30d', '90d', '1m', '3m', '1y', 'ytd', 'short', 'mid', 'long', 'all'."
                )

    return resolved_start, resolved_end


def daily_pnl_history(
    horizon: Optional[Union[int, str]] = None,
    days: Optional[int] = None,
    start_date: Optional[Union[str, date, datetime, pd.Timestamp]] = None,
    end_date: Optional[Union[str, date, datetime, pd.Timestamp]] = None,
    ticker: Optional[str] = None,
    trading_days_only: bool = True,
    refresh: bool = True,
) -> pd.DataFrame:
    """
    Compute daily historical portfolio or single-stock P&L using closing prices as reference.

    Each row in the returned table represents exactly one day in historical P&L,
    including cumulative mark-to-market valuation, realised/unrealised gains,
    daily P&L changes, and return percentages.

    Parameters
    ----------
    horizon           : Lookback window preset. Examples:
                        - Integer days: 7, 30, 90, 365
                        - String with unit: '7d', '14d', '30d', '90d', '1m', '3m', '6m', '1y'
                        - Named presets: 'short' (30d), 'mid' (90d), 'long' (365d), 'ytd', 'all'
    days              : Alternative explicit lookback in days (e.g. days=30).
    start_date        : Explicit start date ('YYYY-MM-DD', date, or Timestamp).
    end_date          : Explicit end date (defaults to latest available date).
    ticker            : Optional ticker symbol (e.g. 'NVDA').
                        If None (default), returns total portfolio-level daily P&L.
                        If provided, returns daily P&L specifically for that ticker.
    trading_days_only : If True (default), includes trading days with price data
                        or trade execution events. If False, includes every calendar day.

    Returns
    -------
    pd.DataFrame indexed by date ('YYYY-MM-DD') with columns:
        Portfolio-level (ticker=None):
            market_value     : Total mark-to-market value of open positions at daily close
            cost_basis       : Cumulative cost basis of open positions
            realised_pnl     : Cumulative realised P&L from closed lots
            unrealised_pnl   : Mark-to-market P&L on open positions (market_value - cost_basis)
            total_pnl        : Cumulative total P&L (realised_pnl + unrealised_pnl)
            daily_pnl        : Day-over-day change in total P&L
            daily_return_pct : Day-over-day percentage return (Modified Dietz)
            total_pnl_pct    : Total cumulative percentage return on capital deployed
            total_fees       : Cumulative transaction fees paid
            open_positions   : Count of distinct stocks currently held

        Single-ticker (ticker='XYZ'):
            ticker           : Ticker symbol
            close            : Daily reference closing price in dollars
            open_qty         : Shares held at end of day
            avg_cost         : Average cost per share of open position
            cost_basis       : Book value of open position
            market_value     : Current market value (open_qty * close)
            realised_pnl     : Cumulative realised P&L from sold shares
            unrealised_pnl   : Mark-to-market P&L (market_value - cost_basis)
            total_pnl        : Total P&L (realised_pnl + unrealised_pnl)
            daily_pnl        : Day-over-day change in P&L
            total_pnl_pct    : Cumulative percentage return
    """
    is_single_ticker = ticker is not None
    if is_single_ticker:
        ticker = ticker.upper().strip()
        all_orders = load(ticker)
    else:
        all_orders = load_all()

    # Define empty schemas
    portfolio_cols = [
        "market_value", "cost_basis", "realised_pnl", "unrealised_pnl",
        "total_pnl", "daily_pnl", "daily_return_pct", "total_pnl_pct",
        "total_fees", "open_positions",
    ]
    ticker_cols = [
        "ticker", "close", "open_qty", "avg_cost", "cost_basis",
        "market_value", "realised_pnl", "unrealised_pnl", "total_pnl",
        "daily_pnl", "total_pnl_pct",
    ]

    if all_orders.empty:
        cols = ticker_cols if is_single_ticker else portfolio_cols
        empty_df = pd.DataFrame(columns=cols)
        empty_df.index.name = "date"
        return empty_df

    # Load daily closing prices from price_data
    import price_data as pd_module

    if refresh:
        pd_module.ensure_fresh(list(all_orders["ticker"].unique()))

    daily_closes: Dict[str, pd.Series] = {}
    unique_tickers = all_orders["ticker"].unique()
    for t in unique_tickers:
        try:
            df_p = pd_module.load(t)
            if not df_p.empty:
                daily_closes[t] = df_p.groupby(df_p.index.date)["close"].last()
            else:
                daily_closes[t] = pd.Series(dtype=float)
        except Exception:
            daily_closes[t] = pd.Series(dtype=float)

    # Determine date universe
    order_dates = set(all_orders["executed_at"].dt.date)
    price_dates = set()
    for s in daily_closes.values():
        if not s.empty:
            price_dates.update(s.index)

    first_order_date = min(order_dates)
    all_dates_set = order_dates | price_dates
    max_available_date = max(all_dates_set) if all_dates_set else first_order_date

    # Resolve horizon window
    start_cutoff, end_cutoff = _parse_horizon(
        horizon=horizon,
        days=days,
        start_date=start_date,
        end_date=end_date,
        max_date=max_available_date,
    )

    # Determine which dates to compute
    if trading_days_only:
        candidate_dates = sorted([
            d for d in all_dates_set
            if d >= first_order_date and d <= end_cutoff
        ])
    else:
        full_range = pd.date_range(first_order_date, end_cutoff, freq="D")
        candidate_dates = [ts.date() for ts in full_range]

    if not candidate_dates:
        cols = ticker_cols if is_single_ticker else portfolio_cols
        empty_df = pd.DataFrame(columns=cols)
        empty_df.index.name = "date"
        return empty_df

    records: List[Dict[str, Any]] = []

    for d in candidate_dates:
        # Include all orders executed on or before the end of date d (UTC)
        end_of_day = (
            pd.Timestamp(d).tz_localize("UTC")
            + pd.Timedelta(days=1)
            - pd.Timedelta(nanoseconds=1)
        )
        sub_orders = all_orders[all_orders["executed_at"] <= end_of_day]
        if sub_orders.empty:
            continue

        if is_single_ticker:
            res = _fifo_pnl(sub_orders.reset_index(drop=True))
            s = daily_closes.get(ticker)
            valid = s[s.index <= d] if s is not None and not s.empty else pd.Series(dtype=float)
            close_p = float(valid.iloc[-1]) if not valid.empty else float(res["avg_cost"])

            qty = res["total_open_qty"]
            invested = res["avg_cost"] * qty
            mkt_val = qty * close_p
            unrealised = mkt_val - invested
            total_pnl = res["realised_pnl"] + unrealised
            tot_cost = res["realised_cost"] + invested
            total_pnl_pct = (
                round((total_pnl / tot_cost * 100.0), 4) if tot_cost > 1e-6 else 0.0
            )

            records.append({
                "date": d.strftime("%Y-%m-%d"),
                "ticker": ticker,
                "close": round(close_p, 2),
                "open_qty": round(qty, 4),
                "avg_cost": round(res["avg_cost"], 2),
                "cost_basis": round(invested, 2),
                "market_value": round(mkt_val, 2),
                "realised_pnl": round(res["realised_pnl"], 2),
                "unrealised_pnl": round(unrealised, 2),
                "total_pnl": round(total_pnl, 2),
                "total_pnl_pct": round(total_pnl_pct, 2),
            })

        else:
            day_mkt_val = 0.0
            day_cost_basis = 0.0
            day_realised_pnl = 0.0
            day_realised_cost = 0.0
            day_fees = 0.0
            open_positions_count = 0

            for t, group in sub_orders.groupby("ticker"):
                res = trades_res = _fifo_pnl(group.reset_index(drop=True))
                s = daily_closes.get(t)
                valid = s[s.index <= d] if s is not None and not s.empty else pd.Series(dtype=float)
                close_p = float(valid.iloc[-1]) if not valid.empty else float(trades_res["avg_cost"])

                qty = trades_res["total_open_qty"]
                invested = trades_res["avg_cost"] * qty
                mkt_val = qty * close_p

                day_mkt_val += mkt_val
                day_cost_basis += invested
                day_realised_pnl += trades_res["realised_pnl"]
                day_realised_cost += trades_res["realised_cost"]
                day_fees += trades_res["total_fees"]
                if qty > 1e-6:
                    open_positions_count += 1

            unrealised_pnl = day_mkt_val - day_cost_basis
            total_pnl = day_realised_pnl + unrealised_pnl
            tot_cost = day_realised_cost + day_cost_basis
            total_pnl_pct = (
                round((total_pnl / tot_cost * 100.0), 4) if tot_cost > 1e-6 else 0.0
            )

            records.append({
                "date": d.strftime("%Y-%m-%d"),
                "market_value": round(day_mkt_val, 2),
                "cost_basis": round(day_cost_basis, 2),
                "realised_pnl": round(day_realised_pnl, 2),
                "unrealised_pnl": round(unrealised_pnl, 2),
                "total_pnl": round(total_pnl, 2),
                "total_pnl_pct": round(total_pnl_pct, 2),
                "total_fees": round(day_fees, 2),
                "open_positions": open_positions_count,
            })

    if not records:
        cols = ticker_cols if is_single_ticker else portfolio_cols
        empty_df = pd.DataFrame(columns=cols)
        empty_df.index.name = "date"
        return empty_df

    df = pd.DataFrame(records).set_index("date")

    # Compute daily day-over-day P&L
    df["daily_pnl"] = df["total_pnl"].diff().fillna(df["total_pnl"].iloc[0]).round(2)

    if not is_single_ticker:
        # Time-weighted daily return percentage
        daily_ret = []
        for i in range(len(df)):
            if i == 0:
                cb = df["cost_basis"].iloc[0]
                ret = (df["daily_pnl"].iloc[0] / cb * 100.0) if cb > 1e-6 else 0.0
            else:
                prev_mv = df["market_value"].iloc[i - 1]
                cost_delta = max(0.0, df["cost_basis"].iloc[i] - df["cost_basis"].iloc[i - 1])
                base = prev_mv + cost_delta
                ret = (df["daily_pnl"].iloc[i] / base * 100.0) if base > 1e-6 else 0.0
            daily_ret.append(round(ret, 2))
        df["daily_return_pct"] = daily_ret

        # Reorder portfolio columns
        df = df[portfolio_cols]
    else:
        # Reorder single-ticker columns
        df = df[ticker_cols]

    # Apply start_cutoff filter after computing day-over-day metrics
    if start_cutoff is not None:
        start_str = start_cutoff.strftime("%Y-%m-%d")
        df = df[df.index >= start_str]

    return df


# Aliases for convenience
daily_pnl = daily_pnl_history
historical_pnl = daily_pnl_history


def print_daily_pnl_report(
    horizon: Optional[Union[int, str]] = None,
    days: Optional[int] = None,
    start_date: Optional[Union[str, date, datetime, pd.Timestamp]] = None,
    end_date: Optional[Union[str, date, datetime, pd.Timestamp]] = None,
    ticker: Optional[str] = None,
    trading_days_only: bool = True,
    refresh: bool = True,
) -> None:
    """
    Print a formatted daily historical P&L report to the console.
    """
    df = daily_pnl_history(
        horizon=horizon,
        days=days,
        start_date=start_date,
        end_date=end_date,
        ticker=ticker,
        trading_days_only=trading_days_only,
        refresh=refresh,
    )

    is_single_ticker = ticker is not None
    scope_name = f"Ticker: {ticker.upper()}" if is_single_ticker else "PORTFOLIO"

    if df.empty:
        header = "=" * 80
        print(f"\n{header}")
        print(f"  MacroScope -- Historical Daily P&L Report ({scope_name})")
        print(f"  Generated: {_now_utc()}")
        print(header)
        print("  No executed orders or historical P&L records for this selection.")
        print(header)
        return

    start_lbl = df.index[0]
    end_lbl = df.index[-1]
    count_days = len(df)
    day_type = "trading days" if trading_days_only else "calendar days"

    header = "=" * 116 if not is_single_ticker else "=" * 118
    print(f"\n{header}")
    print(f"  MacroScope -- Historical Daily P&L Report")
    print(f"  Scope: {scope_name} | Horizon: {start_lbl} to {end_lbl} ({count_days} {day_type}) | Reference: Daily Close Prices")
    print(f"  Generated: {_now_utc()}")
    print(header)

    if not is_single_ticker:
        # Portfolio table header
        print(
            f"{'Date':<10}  "
            f"{'Market Val ($)':>14}  "
            f"{'Cost Basis ($)':>14}  "
            f"{'Realised ($)':>12}  "
            f"{'Unrealised ($)':>14}  "
            f"{'Total P&L ($)':>13}  "
            f"{'Daily P&L ($)':>13}  "
            f"{'Daily %':>8}  "
            f"{'Total %':>8}  "
            f"{'Pos':>3}"
        )
        print("-" * len(header))

        for dt_idx, row in df.iterrows():
            r_sym = "+" if row["realised_pnl"] >= 0 else "-"
            u_sym = "+" if row["unrealised_pnl"] >= 0 else "-"
            t_sym = "+" if row["total_pnl"] >= 0 else "-"
            d_sym = "+" if row["daily_pnl"] >= 0 else "-"
            d_pct_sym = "+" if row["daily_return_pct"] >= 0 else "-"
            t_pct_sym = "+" if row["total_pnl_pct"] >= 0 else "-"

            print(
                f"{dt_idx:<10}  "
                f"{row['market_value']:>14,.2f}  "
                f"{row['cost_basis']:>14,.2f}  "
                f"{r_sym} {abs(row['realised_pnl']):>9,.2f}  "
                f"{u_sym} {abs(row['unrealised_pnl']):>11,.2f}  "
                f"{t_sym} {abs(row['total_pnl']):>10,.2f}  "
                f"{d_sym} {abs(row['daily_pnl']):>10,.2f}  "
                f"{d_pct_sym}{abs(row['daily_return_pct']):>6.2f}%  "
                f"{t_pct_sym}{abs(row['total_pnl_pct']):>6.2f}%  "
                f"{int(row['open_positions']):>3d}"
            )

    else:
        # Single-ticker table header
        print(
            f"{'Date':<10}  "
            f"{'Close ($)':>10}  "
            f"{'Open Qty':>10}  "
            f"{'Avg Cost ($)':>12}  "
            f"{'Cost Basis ($)':>14}  "
            f"{'Market Val ($)':>14}  "
            f"{'Realised ($)':>12}  "
            f"{'Unrealised ($)':>14}  "
            f"{'Total P&L ($)':>13}  "
            f"{'Daily P&L ($)':>13}  "
            f"{'Total %':>8}"
        )
        print("-" * len(header))

        for dt_idx, row in df.iterrows():
            r_sym = "+" if row["realised_pnl"] >= 0 else "-"
            u_sym = "+" if row["unrealised_pnl"] >= 0 else "-"
            t_sym = "+" if row["total_pnl"] >= 0 else "-"
            d_sym = "+" if row["daily_pnl"] >= 0 else "-"
            t_pct_sym = "+" if row["total_pnl_pct"] >= 0 else "-"

            print(
                f"{dt_idx:<10}  "
                f"{row['close']:>10,.2f}  "
                f"{row['open_qty']:>10.4f}  "
                f"{row['avg_cost']:>12,.2f}  "
                f"{row['cost_basis']:>14,.2f}  "
                f"{row['market_value']:>14,.2f}  "
                f"{r_sym} {abs(row['realised_pnl']):>9,.2f}  "
                f"{u_sym} {abs(row['unrealised_pnl']):>11,.2f}  "
                f"{t_sym} {abs(row['total_pnl']):>10,.2f}  "
                f"{d_sym} {abs(row['daily_pnl']):>10,.2f}  "
                f"{t_pct_sym}{abs(row['total_pnl_pct']):>6.2f}%"
            )

    print(header)


# ---------------------------------------------------------------------------
# Script entry point (quick smoke test / demo)
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    db.init_all_tables()
    print_pnl_report()
    print_daily_pnl_report(horizon="30d")
