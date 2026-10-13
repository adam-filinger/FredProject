"""
output.py - Format and print the watchlist signal report to the console.

Supports two report formats:
  1. Legacy: simple EMA/RSI signal table (from quant.analyse_watchlist)
  2. Ensemble: weighted multi-algorithm composite signals
     (from signal_ensemble.EnsembleSignalPipeline.analyse_watchlist)

The format is auto-detected from the DataFrame columns.

Public API
----------
print_report(signals_df, financials_df=None) -> None
"""

import pandas as pd
from datetime import datetime


# ═══════════════════════════════════════════════════════════════════════════
# SIGNAL LABEL FORMATTING
# ═══════════════════════════════════════════════════════════════════════════

_SIGNAL_EMOJI = {
    "BUY":               "BUY  [+]",
    "SELL":              "SELL [-]",
    "HOLD":              "HOLD [~]",
    "NO DATA":           "NO DATA",
    "INSUFFICIENT DATA": "INSUFFICIENT DATA",
}

# Key financial metrics to show alongside the signal (when financials_df is provided)
_FIN_COLS = [
    ("trailing_pe",    "P/E (TTM)"),
    ("forward_pe",     "P/E (Fwd)"),
    ("profit_margins", "Net Margin"),
    ("return_on_equity","ROE"),
    ("revenue_growth", "Rev Growth"),
    ("debt_to_equity", "D/E Ratio"),
    ("recommendation_key", "Analyst"),
    ("target_mean_price",  "Target $"),
]

# Per-algorithm score column names and human labels (for ensemble reports)
_ALGO_SCORE_COLS = [
    ("score_dual_ema",      "Dual EMA"),
    ("score_donchian",      "Donchian"),
    ("score_bollinger",     "Bollinger"),
    ("score_arima_garch",   "ARIMA-GARCH"),
    ("score_random_forest", "Random Forest"),
]


# ═══════════════════════════════════════════════════════════════════════════
# FORMATTING HELPERS
# ═══════════════════════════════════════════════════════════════════════════

def _fmt(val, pct: bool = False, dollars: bool = False) -> str:
    """Format a numeric value for display."""
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return "n/a"
    if isinstance(val, str):
        return val
    if pct:
        return f"{val * 100:.1f}%"
    if dollars:
        return f"${val:,.2f}"
    return f"{val:,.2f}"


def _score_bar(score: float | None, width: int = 10) -> str:
    """
    Render a score in [-1, +1] as a mini text bar chart.

    Examples:
        +0.75 →  "████████░░  +0.75"
        -0.40 →  "░░░░░░████  -0.40"
         0.00 →  "░░░░░█████   0.00"
         None →  "     n/a        "
    """
    if score is None:
        return f"{'n/a':>{width + 7}}"

    # Map score from [-1, +1] to [0, width]
    filled = int(round((score + 1.0) / 2.0 * width))
    filled = max(0, min(width, filled))
    bar = "█" * filled + "░" * (width - filled)
    return f"{bar}  {score:+.2f}"


# ═══════════════════════════════════════════════════════════════════════════
# MAIN REPORT
# ═══════════════════════════════════════════════════════════════════════════

def print_report(
    signals_df: pd.DataFrame,
    financials_df: pd.DataFrame | None = None,
) -> None:
    """
    Print a formatted signal report to the console.

    Auto-detects the report format:
      - If ``composite_score`` column is present → ensemble report
      - Otherwise → legacy EMA/RSI report

    Parameters
    ----------
    signals_df    : output of signal_ensemble.EnsembleSignalPipeline.analyse_watchlist()
                    or quant.analyse_watchlist()
    financials_df : output of financials.load_latest() (optional, adds key metrics)
    """
    if "composite_score" in signals_df.columns:
        _print_ensemble_report(signals_df, financials_df)
    else:
        _print_legacy_report(signals_df, financials_df)


# ═══════════════════════════════════════════════════════════════════════════
# ENSEMBLE REPORT
# ═══════════════════════════════════════════════════════════════════════════

def _print_ensemble_report(
    signals_df: pd.DataFrame,
    financials_df: pd.DataFrame | None = None,
) -> None:
    """Render the multi-algorithm ensemble report."""
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    width = 72

    # Determine horizon from data (all rows share the same horizon)
    horizon = "—"
    if not signals_df.empty and "horizon" in signals_df.columns:
        horizon = signals_df["horizon"].iloc[0] or "—"

    print("=" * width)
    print(f"  MacroScope Ensemble Signal Report")
    print(f"  {now}  ·  horizon: {horizon}")
    print("=" * width)

    if signals_df.empty:
        print("  No watchlist data available.")
        print("=" * width)
        return

    # Build financials lookup
    fin_lookup: dict = {}
    if financials_df is not None and not financials_df.empty:
        for ticker in financials_df.columns:
            fin_lookup[ticker] = financials_df[ticker].to_dict()

    for _, row in signals_df.iterrows():
        ticker = row["ticker"]
        name   = row.get("name", "")
        signal = row.get("signal", "n/a")
        label  = _SIGNAL_EMOJI.get(signal, signal)
        comp   = row.get("composite_score", 0.0)

        print(f"\n  {ticker:<8} {name}")
        print(f"  {'Signal':<18} {label}")
        print(f"  {'Composite Score':<18} {comp:+.4f}")

        if row.get("last_close") is not None:
            print(f"  {'Last Close':<18} {_fmt(row['last_close'], dollars=True)}")

        # Per-algorithm breakdown
        has_scores = any(
            row.get(col) is not None and not (isinstance(row.get(col), float) and pd.isna(row.get(col)))
            for col, _ in _ALGO_SCORE_COLS
        )
        if has_scores:
            print(f"  {'-- Algorithm Scores --'}")
            for col, algo_label in _ALGO_SCORE_COLS:
                score = row.get(col)
                if isinstance(score, float) and pd.isna(score):
                    score = None
                bar = _score_bar(score)
                print(f"    {algo_label:<15} {bar}")

        # Notes (failed algos)
        notes = row.get("algo_notes", "")
        if notes:
            print(f"  {'Note':<18} {notes}")

        # Optional: key fundamentals
        if ticker in fin_lookup:
            fin = fin_lookup[ticker]
            print(f"  {'-- Fundamentals --'}")
            pct_fields = {"profit_margins", "return_on_equity", "revenue_growth"}
            dollar_fields = {"target_mean_price"}
            for col, label_fin in _FIN_COLS:
                val = fin.get(col)
                is_pct    = col in pct_fields
                is_dollar = col in dollar_fields
                print(f"  {label_fin:<18} {_fmt(val, pct=is_pct, dollars=is_dollar)}")

        print(f"  {'-' * (width - 2)}")

    print("=" * width)
    print()


# ═══════════════════════════════════════════════════════════════════════════
# LEGACY REPORT (preserved for backward compatibility)
# ═══════════════════════════════════════════════════════════════════════════

def _print_legacy_report(
    signals_df: pd.DataFrame,
    financials_df: pd.DataFrame | None = None,
) -> None:
    """Render the original EMA/RSI signal report."""
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    width = 72

    print("=" * width)
    print(f"  MacroScope Signal Report -- {now}")
    print("=" * width)

    if signals_df.empty:
        print("  No watchlist data available.")
        print("=" * width)
        return

    # If financials pivot is provided, flatten it (columns = tickers) -> lookup by ticker
    fin_lookup: dict = {}
    if financials_df is not None and not financials_df.empty:
        # load_latest() returns a pivot: index=metric, cols=ticker
        # Transpose back so we can look up by ticker
        for ticker in financials_df.columns:
            fin_lookup[ticker] = financials_df[ticker].to_dict()

    for _, row in signals_df.iterrows():
        ticker = row["ticker"]
        name   = row.get("name", "")
        signal = row.get("signal", "n/a")
        label  = _SIGNAL_EMOJI.get(signal, signal)

        print(f"\n  {ticker:<8} {name}")
        print(f"  {'Signal':<18} {label}")

        if row.get("last_close") is not None:
            print(f"  {'Last Close':<18} {_fmt(row['last_close'], dollars=True)}")
            print(f"  {'EMA(20)':<18} {_fmt(row['ema_fast'], dollars=True)}")
            print(f"  {'EMA(50)':<18} {_fmt(row['ema_slow'], dollars=True)}")
            print(f"  {'RSI(14)':<18} {_fmt(row['rsi'])}")
            print(f"  {'Trend':<18} {row.get('trend', 'n/a')}")

        # Optional: key fundamentals
        if ticker in fin_lookup:
            fin = fin_lookup[ticker]
            print(f"  {'-- Fundamentals --'}")
            pct_fields = {"profit_margins", "return_on_equity", "revenue_growth"}
            dollar_fields = {"target_mean_price"}
            for col, label_fin in _FIN_COLS:
                val = fin.get(col)
                is_pct    = col in pct_fields
                is_dollar = col in dollar_fields
                print(f"  {label_fin:<18} {_fmt(val, pct=is_pct, dollars=is_dollar)}")

        print(f"  {'-' * (width - 2)}")

    print("=" * width)
    print()
