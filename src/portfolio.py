"""
portfolio.py - Portfolio correlation and multi-asset analytics.

Provides correlation matrices, pairwise relationship rankings, rolling
correlations, and diversification metrics across the watchlist or custom tickers.

Public API
----------
load_price_matrix(tickers=None, resample='1D', start_date=None, end_date=None)
    Align historical closing prices for multiple tickers into a single DataFrame.

compute_returns(price_df, method='simple')
    Calculate simple or log percentage returns for an aligned price matrix.

correlation_matrix(tickers=None, method='pearson', resample='1D', start_date=None, end_date=None)
    Compute NxN correlation matrix (Pearson, Spearman, or Kendall).

ticker_correlations(ticker, tickers=None, method='pearson', resample='1D')
    Rank all watchlist/universe assets by correlation to a single target ticker.

top_correlated_pairs(tickers=None, n=10, method='pearson', resample='1D')
    Find the highest correlated asset pairs (redundancy / cluster risk).

least_correlated_pairs(tickers=None, n=10, method='pearson', resample='1D')
    Find the lowest or most negatively correlated pairs (diversification / hedge).

rolling_correlation(ticker_a, ticker_b, window=60, resample='1D')
    Compute a rolling correlation time-series between two assets.

portfolio_diversification_metrics(tickers=None, resample='1D')
    Summary metrics: average pairwise correlation, dispersion, and diversification score.

print_correlation_report(tickers=None, target_ticker=None, top_n=5, resample='1D')
    Formatted console report for the entire watchlist or an individual ticker.
"""

import sys
import os
from typing import Optional, List, Dict, Any, Tuple
import numpy as np
import pandas as pd

# Ensure src/ is importable
_SRC = os.path.dirname(os.path.abspath(__file__))
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)

import watchlist
import price_data


def _resolve_tickers(tickers: Optional[List[str]] = None) -> List[str]:
    """Return provided tickers or fetch all active tickers from the watchlist."""
    if tickers is not None:
        return [t.upper().strip() for t in tickers if t.strip()]
    wl = watchlist.get_all()
    if wl.empty or "ticker" not in wl.columns:
        return []
    return wl["ticker"].dropna().str.upper().str.strip().tolist()


def load_price_matrix(
    tickers: Optional[List[str]] = None,
    resample: str = "1D",
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    min_obs: int = 10,
    refresh: bool = True,
) -> pd.DataFrame:
    """
    Build an aligned price DataFrame with UTC timestamps as index and tickers as columns.

    Parameters
    ----------
    tickers : list of str, optional
        Ticker symbols. Defaults to entire watchlist.
    resample : str
        Resample frequency (default '1D' daily). Crucial for multi-market alignment
        (e.g., US vs European/UK trading hours). Use None for raw hourly intersection.
    start_date : str, optional
        Filter start date 'YYYY-MM-DD'.
    end_date : str, optional
        Filter end date 'YYYY-MM-DD'.
    min_obs : int
        Minimum number of non-null observations required to include a ticker.
    refresh : bool
        If True (default), stale prices are updated from yfinance first.
    """
    resolved = _resolve_tickers(tickers)
    if not resolved:
        return pd.DataFrame()
    if refresh:
        price_data.ensure_fresh(resolved)

    series_dict = {}
    for ticker in resolved:
        try:
            df = price_data.load(ticker)
            if df.empty or "close" not in df.columns:
                continue
            series = df["close"]
            if resample:
                # Resample daily last close (aligns different trading timezones)
                series = series.resample(resample).last().dropna()
            series_dict[ticker] = series
        except Exception:
            continue

    if not series_dict:
        return pd.DataFrame()

    combined = pd.DataFrame(series_dict)

    if start_date:
        combined = combined[combined.index >= pd.to_datetime(start_date, utc=True)]
    if end_date:
        combined = combined[combined.index <= pd.to_datetime(end_date, utc=True)]

    # Filter out columns with too few observations
    valid_cols = [col for col in combined.columns if combined[col].count() >= min_obs]
    combined = combined[valid_cols]

    # Drop rows where all are NaN, forward-fill small exchange holiday gaps up to 3 days, then drop remaining NA
    combined = combined.dropna(how="all")
    combined = combined.ffill(limit=3).dropna()

    return combined


def compute_returns(price_df: pd.DataFrame, method: str = "simple") -> pd.DataFrame:
    """
    Compute asset returns from a price matrix.

    Parameters
    ----------
    price_df : pd.DataFrame
        Aligned price matrix with tickers as columns.
    method : str
        'simple' (pct_change) or 'log' (np.log(P_t / P_{t-1})).
    """
    if price_df.empty or len(price_df) < 2:
        return pd.DataFrame()

    if method == "log":
        returns = np.log(price_df / price_df.shift(1))
    else:
        returns = price_df.pct_change()

    return returns.dropna(how="all")


def correlation_matrix(
    tickers: Optional[List[str]] = None,
    method: str = "pearson",
    resample: str = "1D",
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
) -> pd.DataFrame:
    """
    Compute NxN return correlation matrix for the specified tickers or full watchlist.

    Parameters
    ----------
    tickers : list of str, optional
        Ticker list. Defaults to watchlist.
    method : str
        'pearson' (linear), 'spearman' (rank), or 'kendall'.
    resample : str
        Frequency to resample ('1D' recommended).
    start_date, end_date : str, optional
        Date bounds.
    """
    prices = load_price_matrix(tickers, resample=resample, start_date=start_date, end_date=end_date)
    if prices.empty:
        return pd.DataFrame()

    returns = compute_returns(prices)
    if returns.empty:
        return pd.DataFrame()

    return returns.corr(method=method)


def _categorise_correlation(corr: float) -> str:
    """Return descriptive classification of correlation strength."""
    if np.isnan(corr):
        return "N/A"
    if corr >= 0.75:
        return "Very Strong (+)"
    elif corr >= 0.50:
        return "Strong (+)"
    elif corr >= 0.25:
        return "Moderate (+)"
    elif corr >= -0.10 and corr < 0.25:
        return "Uncorrelated (~)"
    elif corr >= -0.40 and corr < -0.10:
        return "Moderate (-)"
    else:
        return "Strong Inverse (-)"


def ticker_correlations(
    ticker: str,
    tickers: Optional[List[str]] = None,
    method: str = "pearson",
    resample: str = "1D",
) -> pd.DataFrame:
    """
    Compute correlations between a single target ticker and all other universe tickers.

    Returns DataFrame sorted by correlation descending:
    - ticker: target peer ticker
    - correlation: correlation coefficient (-1.0 to +1.0)
    - strength: categorical strength description
    """
    target = ticker.upper().strip()
    corr_mat = correlation_matrix(tickers=tickers, method=method, resample=resample)
    if corr_mat.empty or target not in corr_mat.columns:
        return pd.DataFrame(columns=["ticker", "correlation", "strength"])

    series = corr_mat[target].drop(labels=[target], errors="ignore")
    df = series.reset_index()
    df.columns = ["ticker", "correlation"]
    df = df.sort_values(by="correlation", ascending=False).reset_index(drop=True)
    df["strength"] = df["correlation"].apply(_categorise_correlation)
    return df


def _extract_unique_pairs(corr_mat: pd.DataFrame) -> pd.DataFrame:
    """Extract upper-triangle unique pairs from a symmetric correlation matrix."""
    if corr_mat.empty:
        return pd.DataFrame(columns=["ticker_a", "ticker_b", "correlation"])

    tickers = list(corr_mat.columns)
    pairs = []
    for i in range(len(tickers)):
        for j in range(i + 1, len(tickers)):
            t1, t2 = tickers[i], tickers[j]
            c = corr_mat.iloc[i, j]
            if not np.isnan(c):
                pairs.append({"ticker_a": t1, "ticker_b": t2, "correlation": c})

    df = pd.DataFrame(pairs)
    if not df.empty:
        df["strength"] = df["correlation"].apply(_categorise_correlation)
    return df


def top_correlated_pairs(
    tickers: Optional[List[str]] = None,
    n: int = 10,
    method: str = "pearson",
    resample: str = "1D",
) -> pd.DataFrame:
    """
    Find top N most positively correlated pairs in the universe (redundancy risk).
    """
    corr_mat = correlation_matrix(tickers=tickers, method=method, resample=resample)
    pairs = _extract_unique_pairs(corr_mat)
    if pairs.empty:
        return pairs
    return pairs.sort_values(by="correlation", ascending=False).head(n).reset_index(drop=True)


def least_correlated_pairs(
    tickers: Optional[List[str]] = None,
    n: int = 10,
    method: str = "pearson",
    resample: str = "1D",
) -> pd.DataFrame:
    """
    Find top N lowest or most negatively correlated pairs (diversification / hedge).
    """
    corr_mat = correlation_matrix(tickers=tickers, method=method, resample=resample)
    pairs = _extract_unique_pairs(corr_mat)
    if pairs.empty:
        return pairs
    return pairs.sort_values(by="correlation", ascending=True).head(n).reset_index(drop=True)


def rolling_correlation(
    ticker_a: str,
    ticker_b: str,
    window: int = 60,
    resample: str = "1D",
) -> pd.Series:
    """
    Calculate rolling return correlation between two tickers over time.

    Parameters
    ----------
    ticker_a, ticker_b : str
        Pair tickers.
    window : int
        Rolling window size in resampled periods (e.g. 60 days).
    resample : str
        Resample frequency.
    """
    prices = load_price_matrix([ticker_a, ticker_b], resample=resample)
    if prices.empty or ticker_a not in prices or ticker_b not in prices:
        return pd.Series(dtype=float)

    returns = compute_returns(prices)
    if len(returns) < window:
        return pd.Series(dtype=float)

    rolling = returns[ticker_a].rolling(window=window).corr(returns[ticker_b])
    return rolling.dropna()


def portfolio_diversification_metrics(
    tickers: Optional[List[str]] = None,
    resample: str = "1D",
) -> Dict[str, Any]:
    """
    Compute high-level diversification and risk metrics for the portfolio.

    Returns dict with:
    - asset_count: number of active assets analyzed
    - mean_correlation: average pairwise correlation
    - median_correlation: median pairwise correlation
    - min_correlation: lowest correlation (and the pair)
    - max_correlation: highest correlation (and the pair)
    - diversification_ratio: approximate portfolio diversification benefit (1 - mean_corr)
    """
    corr_mat = correlation_matrix(tickers=tickers, resample=resample)
    pairs = _extract_unique_pairs(corr_mat)

    if pairs.empty:
        return {
            "asset_count": len(corr_mat.columns),
            "mean_correlation": np.nan,
            "median_correlation": np.nan,
            "min_correlation": None,
            "max_correlation": None,
            "diversification_score": np.nan,
        }

    corrs = pairs["correlation"]
    min_row = pairs.loc[corrs.idxmin()]
    max_row = pairs.loc[corrs.idxmax()]
    mean_corr = float(corrs.mean())

    # Diversification score between 0 (all perfectly correlated) and 100 (fully decorrelated/hedged)
    # Scaled from mean correlation: corr 1.0 -> 0 score, corr 0.0 -> 100 score, corr -1.0 -> 100 score
    div_score = max(0.0, min(100.0, (1.0 - max(0.0, mean_corr)) * 100.0))

    return {
        "asset_count": len(corr_mat.columns),
        "total_pairs": len(pairs),
        "mean_correlation": mean_corr,
        "median_correlation": float(corrs.median()),
        "min_pair": f"{min_row['ticker_a']} / {min_row['ticker_b']}",
        "min_correlation": float(min_row["correlation"]),
        "max_pair": f"{max_row['ticker_a']} / {max_row['ticker_b']}",
        "max_correlation": float(max_row["correlation"]),
        "diversification_score": div_score,
    }


def print_correlation_report(
    tickers: Optional[List[str]] = None,
    target_ticker: Optional[str] = None,
    top_n: int = 5,
    resample: str = "1D",
) -> None:
    """
    Format and print a correlation and diversification analysis report to the console.

    Parameters
    ----------
    tickers : list of str, optional
        Universe of tickers (defaults to all watchlist stocks).
    target_ticker : str, optional
        If provided, focuses the report specifically on this ticker's relationship
        with every other stock in the universe.
    top_n : int
        Number of top/least correlated pairs to display.
    resample : str
        Return sampling interval ('1D' default).
    """
    W = 76
    print()
    print("╔" + "═" * W + "╗")
    if target_ticker:
        t_clean = target_ticker.upper().strip()
        print(f"║ {'MACROSCOPE — TICKER CORRELATION PROFILE (' + t_clean + ')':<{W}} ║")
    else:
        print(f"║ {'MACROSCOPE — PORTFOLIO CORRELATION & DIVERSIFICATION REPORT':<{W}} ║")
    print("╚" + "═" * W + "╝")

    if target_ticker:
        t_clean = target_ticker.upper().strip()
        df = ticker_correlations(t_clean, tickers=tickers, resample=resample)
        if df.empty:
            print(f"\n  No correlation data available for {t_clean}.")
            print("  Check that prices exist in macroscope.db or run integration.update_all().\n")
            return

        print(f"\n  Analyzed against {len(df)} assets in universe (resampled: {resample}):\n")
        print(f"  {'TICKER':<10} {'CORRELATION':>14}   {'RELATIONSHIP':<22}")
        print("  " + "─" * 50)

        # Highlight top 3 most correlated and top 3 least correlated
        for _, row in df.iterrows():
            corr_val = row["correlation"]
            bar = "+" if corr_val > 0 else "-"
            print(f"  {row['ticker']:<10} {corr_val:>+14.3f}   {row['strength']:<22}")

        print("  " + "─" * 50)
        top_corr = df.iloc[0]
        least_corr = df.iloc[-1]
        print(f"\n  Highest correlation with: {top_corr['ticker']} ({top_corr['correlation']:+.3f})")
        print(f"  Best hedge / diversifier: {least_corr['ticker']} ({least_corr['correlation']:+.3f})\n")
        return

    # Full Portfolio Overview
    metrics = portfolio_diversification_metrics(tickers=tickers, resample=resample)
    if np.isnan(metrics.get("mean_correlation", np.nan)):
        print("\n  Insufficient price data to compute portfolio correlations.")
        print("  Ensure stocks have historical data in macroscope.db.\n")
        return

    print(f"\n  Universe: {metrics['asset_count']} assets  |  {metrics['total_pairs']} unique pairs  |  Interval: {resample}")
    print("  " + "─" * 70)
    print(f"  Avg Pairwise Correlation:   {metrics['mean_correlation']:+.3f}")
    print(f"  Median Correlation:         {metrics['median_correlation']:+.3f}")
    print(f"  Diversification Score:      {metrics['diversification_score']:.1f} / 100")
    print(f"  Most Correlated Pair:       {metrics['max_pair']} ({metrics['max_correlation']:+.3f})")
    print(f"  Most Decorrelated / Hedge:  {metrics['min_pair']} ({metrics['min_correlation']:+.3f})")
    print("  " + "─" * 70)

    # Top Redundant Pairs
    top_p = top_correlated_pairs(tickers=tickers, n=top_n, resample=resample)
    print(f"\n  TOP {top_n} HIGHEST CORRELATED PAIRS (Cluster / Redundancy Risk):")
    print(f"  {'PAIR':<20} {'CORRELATION':>14}   {'STRENGTH':<20}")
    print("  " + "─" * 56)
    for _, r in top_p.iterrows():
        pair_name = f"{r['ticker_a']} / {r['ticker_b']}"
        print(f"  {pair_name:<20} {r['correlation']:>+14.3f}   {r['strength']:<20}")

    # Top Diversifying Pairs
    least_p = least_correlated_pairs(tickers=tickers, n=top_n, resample=resample)
    print(f"\n  TOP {top_n} DIVERSIFYING / DECORRELATED PAIRS (Hedging Benefit):")
    print(f"  {'PAIR':<20} {'CORRELATION':>14}   {'STRENGTH':<20}")
    print("  " + "─" * 56)
    for _, r in least_p.iterrows():
        pair_name = f"{r['ticker_a']} / {r['ticker_b']}"
        print(f"  {pair_name:<20} {r['correlation']:>+14.3f}   {r['strength']:<20}")

    print()
