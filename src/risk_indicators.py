"""
risk_indicators.py - Portfolio risk algorithms.

Public API
----------
load_benchmark(benchmark='^GSPC', start_date=None, end_date=None) -> pd.Series
    Daily close prices of a benchmark (downloaded from yfinance).

beta(ticker, benchmark='^GSPC', start_date=None, end_date=None, window=None,
     method='simple', min_obs=30) -> dict
    Beta of a single stock vs a benchmark: Cov(r_s, r_b) / Var(r_b).

watchlist_betas(tickers=None, benchmark='^GSPC', ...) -> pd.DataFrame
    Beta of every watchlist stock (or a subset).

portfolio_beta(benchmark='^GSPC', ...) -> dict
    Market-value-weighted beta of the open positions in the trade ledger.

print_beta_report(benchmark='^GSPC', ...)
    Console report: per-position beta, weights and portfolio beta.

sharpe_ratio(ticker, risk_free_rate=0.035, start_date=None, end_date=None,
             window=None, method='simple', min_obs=30, periods_per_year=252) -> dict
    Annualised Sharpe ratio of a single stock: mean(r - rf) / std(r - rf) * sqrt(N).

watchlist_sharpe(tickers=None, risk_free_rate=0.035, ...) -> pd.DataFrame
    Sharpe ratio of every watchlist stock (or a subset).

portfolio_sharpe(risk_free_rate=0.035, horizon=None, start_date=None, end_date=None, ...) -> dict
    Sharpe ratio of the actual portfolio, from the time-weighted daily returns
    in trades.daily_pnl_history() (accounts for buys/sells over time).

print_sharpe_report(risk_free_rate=0.035, ...)
    Console report: per-stock Sharpe for open positions + portfolio Sharpe.

Notes
-----
* Stock prices come from the local DB (price_data); benchmark prices are
  downloaded from yfinance. Both are reduced to daily closes and aligned on
  calendar date, so different exchange timezones/holidays are handled by an
  inner join.
* Any yfinance symbol can be used as benchmark, e.g. '^GSPC' (S&P 500, default),
  '^IXIC' (Nasdaq), '^STOXX50E', 'URTH' (MSCI World ETF).
* ``risk_free_rate`` (Sharpe) accepts:
    - a float: constant ANNUAL rate, e.g. 0.04 for 4 %;
    - a str: yfinance yield symbol quoted in percent, e.g. '^IRX'
      (13-week US T-bill) -> time-varying daily rate;
    - a pd.Series of annual rates (decimal) indexed by date.
"""

import os
import sys
from typing import Optional, List, Union

import numpy as np
import pandas as pd

_SRC = os.path.dirname(os.path.abspath(__file__))
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)

import price_data
import portfolio
import trades

DEFAULT_BENCHMARK = "^GSPC"  # S&P 500
DEFAULT_RISK_FREE_RATE = 0.035  # 3.5 % p.a. (hardcoded base; pass "^IRX" etc. for dynamic)


# ── Data helpers ──────────────────────────────────────────────────────────────

def _daily_close(series: pd.Series) -> pd.Series:
    """Reduce a price series to one tz-naive close per calendar date."""
    s = series.dropna().copy()
    idx = pd.DatetimeIndex(s.index)
    if idx.tz is not None:
        idx = idx.tz_convert("UTC").tz_localize(None)
    s.index = idx.normalize()
    return s.groupby(level=0).last().sort_index()


def load_benchmark(
    benchmark: str = DEFAULT_BENCHMARK,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
) -> pd.Series:
    """Download daily benchmark closes from yfinance (tz-naive date index)."""
    import yfinance as yf

    kwargs = {"interval": "1d", "auto_adjust": True, "progress": False}
    if start_date:
        kwargs["start"] = start_date
    else:
        kwargs["period"] = "max"
    if end_date:
        kwargs["end"] = end_date
    df = yf.download(benchmark, **kwargs)
    if df is None or df.empty:
        raise ValueError(f"No data returned for benchmark '{benchmark}'.")
    close = df["Close"]
    if isinstance(close, pd.DataFrame):  # multi-level columns
        close = close.iloc[:, 0]
    close = _daily_close(close.astype(float))
    close.name = benchmark
    return close


def _returns(prices: pd.Series, method: str) -> pd.Series:
    if method == "log":
        return np.log(prices / prices.shift(1)).dropna()
    if method == "simple":
        return prices.pct_change().dropna()
    raise ValueError("method must be 'simple' or 'log'")


# ── Beta ──────────────────────────────────────────────────────────────────────

def beta(
    ticker: str,
    benchmark: str = DEFAULT_BENCHMARK,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    window: Optional[int] = None,
    method: str = "simple",
    min_obs: int = 30,
    benchmark_prices: Optional[pd.Series] = None,
    refresh: bool = True,
) -> dict:
    """
    Compute the beta of ``ticker`` relative to ``benchmark``.

    beta = Cov(r_stock, r_benchmark) / Var(r_benchmark), on daily returns.

    Parameters
    ----------
    ticker : str
        Watchlist ticker (must have prices in the DB).
    benchmark : str
        yfinance symbol of the benchmark. Default '^GSPC' (S&P 500).
    start_date, end_date : str, optional
        'YYYY-MM-DD' bounds of the estimation sample.
    window : int, optional
        If given, use only the last ``window`` overlapping daily returns.
    method : {'simple', 'log'}
        Return definition.
    min_obs : int
        Minimum overlapping observations required.
    benchmark_prices : pd.Series, optional
        Pre-loaded benchmark closes (avoids re-downloading in batch calls).
    refresh : bool
        If True (default), stale stored prices are updated first.

    Returns
    -------
    dict with keys: ticker, benchmark, beta,
    correlation, n_obs, start, end.
    """
    ticker = ticker.upper().strip()
    if refresh:
        price_data.ensure_fresh([ticker])
    df = price_data.load(ticker)
    if df.empty or "close" not in df.columns:
        raise ValueError(f"No price data for '{ticker}'.")
    stock_px = _daily_close(df["close"])

    bench_px = (
        _daily_close(benchmark_prices)
        if benchmark_prices is not None
        else load_benchmark(benchmark, start_date, end_date)
    )

    # Align on common dates *before* computing returns so both series cover
    # identical periods.
    prices = pd.concat([stock_px.rename("s"), bench_px.rename("b")], axis=1, join="inner")
    if start_date:
        prices = prices[prices.index >= pd.to_datetime(start_date)]
    if end_date:
        prices = prices[prices.index <= pd.to_datetime(end_date)]

    rets = pd.concat(
        [_returns(prices["s"], method), _returns(prices["b"], method)], axis=1
    ).dropna()
    rets.columns = ["s", "b"]
    if window:
        rets = rets.tail(window)

    if len(rets) < min_obs:
        raise ValueError(
            f"Only {len(rets)} overlapping observations for '{ticker}' vs "
            f"'{benchmark}' (min_obs={min_obs})."
        )

    var_b = rets["b"].var(ddof=1)
    if var_b == 0 or np.isnan(var_b):
        raise ValueError("Benchmark variance is zero; beta undefined.")

    cov = rets["s"].cov(rets["b"])
    b = cov / var_b
    corr = rets["s"].corr(rets["b"])

    return {
        "ticker": ticker,
        "benchmark": benchmark,
        "beta": float(b),
        "correlation": float(corr),
        "n_obs": int(len(rets)),
        "start": rets.index[0].date().isoformat(),
        "end": rets.index[-1].date().isoformat(),
    }


def watchlist_betas(
    tickers: Optional[List[str]] = None,
    benchmark: str = DEFAULT_BENCHMARK,
    **kwargs,
) -> pd.DataFrame:
    """Beta for each ticker (default: whole watchlist). Failures are skipped."""
    resolved = portfolio._resolve_tickers(tickers)
    if not resolved:
        return pd.DataFrame()
    price_data.ensure_fresh(resolved)
    bench_px = load_benchmark(benchmark, kwargs.get("start_date"), kwargs.get("end_date"))
    rows = []
    for t in resolved:
        try:
            rows.append(beta(t, benchmark, benchmark_prices=bench_px, refresh=False, **kwargs))
        except Exception as exc:
            print(f"  [risk_indicators] skipping {t}: {exc}")
    if not rows:
        return pd.DataFrame()
    return pd.DataFrame(rows).set_index("ticker").sort_values("beta", ascending=False)


def portfolio_beta(
    benchmark: str = DEFAULT_BENCHMARK,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    window: Optional[int] = None,
    method: str = "simple",
    min_obs: int = 30,
) -> dict:
    """
    Market-value-weighted beta of currently open positions (from trades ledger).

    Weights = open_qty * latest close, normalised over positions whose beta
    could be computed.

    Returns dict: portfolio_beta, benchmark, positions (DataFrame with
    open_qty, last_price, market_value, weight, beta, contribution).
    """
    pnl = trades.pnl_by_ticker()
    if pnl.empty:
        raise ValueError("No trades recorded; cannot compute portfolio beta.")
    if "ticker" in pnl.columns:
        pnl = pnl.set_index("ticker")
    open_pos = pnl[pnl["open_qty"] > 1e-9]
    if open_pos.empty:
        raise ValueError("No open positions.")

    price_data.ensure_fresh(list(open_pos.index))
    bench_px = load_benchmark(benchmark, start_date, end_date)
    rows = []
    for t, r in open_pos.iterrows():
        try:
            res = beta(t, benchmark, start_date, end_date, window, method, min_obs,
                       benchmark_prices=bench_px, refresh=False)
            last = float(price_data.load(t)["close"].iloc[-1])
        except Exception as exc:
            print(f"  [risk_indicators] skipping {t}: {exc}")
            continue
        rows.append({
            "ticker": t,
            "open_qty": float(r["open_qty"]),
            "last_price": last,
            "market_value": float(r["open_qty"]) * last,
            "beta": res["beta"],
        })
    if not rows:
        raise ValueError("Beta could not be computed for any open position.")

    pos = pd.DataFrame(rows).set_index("ticker")
    pos["weight"] = pos["market_value"] / pos["market_value"].sum()
    pos["contribution"] = pos["weight"] * pos["beta"]
    return {
        "portfolio_beta": float(pos["contribution"].sum()),
        "benchmark": benchmark,
        "positions": pos.sort_values("weight", ascending=False),
    }


def print_beta_report(benchmark: str = DEFAULT_BENCHMARK, **kwargs) -> None:
    """Console report of per-position betas and the portfolio beta."""
    res = portfolio_beta(benchmark, **kwargs)
    pos = res["positions"]
    print(f"\n=== Beta report (benchmark: {benchmark}) ===")
    print(f"{'Ticker':<10}{'Weight':>9}{'Beta':>8}{'Contrib':>9}")
    for t, r in pos.iterrows():
        print(f"{t:<10}{r['weight']*100:>8.1f}%{r['beta']:>8.2f}"
              f"{r['contribution']:>9.2f}")
    print("-" * 36)
    print(f"{'Portfolio beta':<19}{res['portfolio_beta']:>17.2f}\n")


# ── Sharpe ratio ──────────────────────────────────────────────────────────────

def load_risk_free(
    symbol: str = "^IRX",
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
) -> pd.Series:
    """Download an annual yield series (yfinance, quoted in %) as decimals."""
    return load_benchmark(symbol, start_date, end_date) / 100.0


def _risk_free_daily(
    risk_free_rate: Union[float, str, pd.Series],
    index: pd.DatetimeIndex,
    periods_per_year: int,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
) -> pd.Series:
    """Per-period risk-free return aligned to ``index``."""
    if isinstance(risk_free_rate, str):
        risk_free_rate = load_risk_free(risk_free_rate, start_date, end_date)
    if isinstance(risk_free_rate, pd.Series):
        annual = _daily_close(risk_free_rate).reindex(index, method="ffill")
        annual = annual.bfill().fillna(0.0)
    else:
        annual = pd.Series(float(risk_free_rate), index=index)
    # Geometric de-annualisation: (1 + R)^(1/N) - 1
    return (1.0 + annual) ** (1.0 / periods_per_year) - 1.0


def _sharpe_from_returns(
    rets: pd.Series,
    rf: pd.Series,
    periods_per_year: int,
) -> dict:
    """Core Sharpe computation on aligned per-period returns."""
    excess = rets - rf
    sd = excess.std(ddof=1)
    if sd == 0 or np.isnan(sd):
        raise ValueError("Return volatility is zero; Sharpe ratio undefined.")
    ann = np.sqrt(periods_per_year)
    return {
        "sharpe": float(excess.mean() / sd * ann),
        "ann_return": float((1.0 + rets).prod() ** (periods_per_year / len(rets)) - 1.0),
        "ann_volatility": float(rets.std(ddof=1) * ann),
        "ann_risk_free": float((1.0 + rf.mean()) ** periods_per_year - 1.0),
        "n_obs": int(len(rets)),
        "start": rets.index[0].date().isoformat(),
        "end": rets.index[-1].date().isoformat(),
    }


def sharpe_ratio(
    ticker: str,
    risk_free_rate: Union[float, str, pd.Series] = DEFAULT_RISK_FREE_RATE,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    window: Optional[int] = None,
    method: str = "simple",
    min_obs: int = 30,
    periods_per_year: int = 252,
    refresh: bool = True,
) -> dict:
    """
    Annualised Sharpe ratio of a single stock.

    Sharpe = mean(r - rf) / std(r - rf) * sqrt(periods_per_year), on daily returns.

    Parameters
    ----------
    ticker : str
        Watchlist ticker (must have prices in the DB).
    risk_free_rate : float | str | pd.Series
        Annual risk-free rate (0.04 = 4 %), a yfinance yield symbol such as
        '^IRX', or a Series of annual rates. Default DEFAULT_RISK_FREE_RATE (3.5 %).
    start_date, end_date : str, optional
        'YYYY-MM-DD' bounds of the sample.
    window : int, optional
        Use only the last ``window`` daily returns.
    method : {'simple', 'log'}
        Return definition.
    min_obs : int
        Minimum number of returns required.
    periods_per_year : int
        Annualisation factor (252 trading days).
    refresh : bool
        If True (default), stale stored prices are updated first.

    Returns
    -------
    dict with keys: ticker, sharpe, ann_return, ann_volatility, ann_risk_free,
    n_obs, start, end.
    """
    ticker = ticker.upper().strip()
    if refresh:
        price_data.ensure_fresh([ticker])
    df = price_data.load(ticker)
    if df.empty or "close" not in df.columns:
        raise ValueError(f"No price data for '{ticker}'.")
    px = _daily_close(df["close"])
    if start_date:
        px = px[px.index >= pd.to_datetime(start_date)]
    if end_date:
        px = px[px.index <= pd.to_datetime(end_date)]

    rets = _returns(px, method)
    if window:
        rets = rets.tail(window)
    if len(rets) < min_obs:
        raise ValueError(
            f"Only {len(rets)} returns for '{ticker}' (min_obs={min_obs})."
        )

    rf = _risk_free_daily(risk_free_rate, rets.index, periods_per_year,
                          start_date, end_date)
    if method == "log":
        rf = np.log1p(rf)
    return {"ticker": ticker, **_sharpe_from_returns(rets, rf, periods_per_year)}


def watchlist_sharpe(
    tickers: Optional[List[str]] = None,
    risk_free_rate: Union[float, str, pd.Series] = DEFAULT_RISK_FREE_RATE,
    **kwargs,
) -> pd.DataFrame:
    """Sharpe ratio for each ticker (default: whole watchlist). Failures are skipped."""
    resolved = portfolio._resolve_tickers(tickers)
    if not resolved:
        return pd.DataFrame()
    price_data.ensure_fresh(resolved)
    if isinstance(risk_free_rate, str):  # download once for the whole batch
        risk_free_rate = load_risk_free(risk_free_rate)
    rows = []
    for t in resolved:
        try:
            rows.append(sharpe_ratio(t, risk_free_rate, refresh=False, **kwargs))
        except Exception as exc:
            print(f"  [risk_indicators] skipping {t}: {exc}")
    if not rows:
        return pd.DataFrame()
    return pd.DataFrame(rows).set_index("ticker").sort_values("sharpe", ascending=False)


def portfolio_sharpe(
    risk_free_rate: Union[float, str, pd.Series] = DEFAULT_RISK_FREE_RATE,
    horizon=None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    min_obs: int = 30,
    periods_per_year: int = 252,
    refresh: bool = True,
) -> dict:
    """
    Sharpe ratio of the real portfolio, based on the time-weighted daily
    returns (``daily_return_pct``) of ``trades.daily_pnl_history()``.

    Unlike a weights-based estimate, this reflects the actual history of
    buys/sells. ``horizon``/``start_date``/``end_date`` are passed through to
    daily_pnl_history (e.g. horizon='90d', '1y', 'ytd').

    Returns dict: sharpe, ann_return, ann_volatility, ann_risk_free, n_obs,
    start, end.
    """
    hist = trades.daily_pnl_history(
        horizon=horizon, start_date=start_date, end_date=end_date, refresh=refresh
    )
    if hist.empty:
        raise ValueError("No portfolio history; cannot compute Sharpe ratio.")
    hist.index = pd.to_datetime(hist.index)
    # Drop days on which nothing was held yet (return is trivially 0).
    held = hist["market_value"].shift(1).fillna(0.0) > 1e-6
    rets = (hist.loc[held, "daily_return_pct"] / 100.0).astype(float)
    if len(rets) < min_obs:
        raise ValueError(
            f"Only {len(rets)} portfolio returns available (min_obs={min_obs})."
        )
    rf = _risk_free_daily(risk_free_rate, rets.index, periods_per_year,
                          start_date, end_date)
    return _sharpe_from_returns(rets, rf, periods_per_year)


def print_sharpe_report(
    risk_free_rate: Union[float, str, pd.Series] = DEFAULT_RISK_FREE_RATE,
    horizon=None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    min_obs: int = 30,
) -> None:
    """Console report: Sharpe of each open position and of the whole portfolio."""
    if isinstance(risk_free_rate, str):
        risk_free_rate = load_risk_free(risk_free_rate)

    pnl = trades.pnl_by_ticker()
    if "ticker" in pnl.columns:
        pnl = pnl.set_index("ticker")
    held = list(pnl[pnl["open_qty"] > 1e-9].index) if not pnl.empty else []

    if horizon is not None and start_date is None:
        start_date = trades._parse_horizon(horizon, None, None, None)[0]
        start_date = None if start_date is None else pd.Timestamp(start_date).strftime("%Y-%m-%d")

    print("\n=== Sharpe ratio report ===")
    if held:
        per = watchlist_sharpe(held, risk_free_rate, start_date=start_date,
                               end_date=end_date, min_obs=min_obs)
        if not per.empty:
            print(f"{'Ticker':<10}{'Sharpe':>8}{'Ann.Ret':>10}{'Ann.Vol':>10}{'Obs':>6}")
            for t, r in per.iterrows():
                print(f"{t:<10}{r['sharpe']:>8.2f}{r['ann_return']*100:>9.1f}%"
                      f"{r['ann_volatility']*100:>9.1f}%{int(r['n_obs']):>6}")
            print("-" * 44)
    try:
        p = portfolio_sharpe(risk_free_rate, start_date=start_date,
                             end_date=end_date, min_obs=min_obs, refresh=False)
        print(f"{'PORTFOLIO':<10}{p['sharpe']:>8.2f}{p['ann_return']*100:>9.1f}%"
              f"{p['ann_volatility']*100:>9.1f}%{p['n_obs']:>6}")
        print(f"  period {p['start']} -> {p['end']}, "
              f"risk-free {p['ann_risk_free']*100:.2f}% p.a.\n")
    except ValueError as exc:
        print(f"  Portfolio Sharpe unavailable: {exc}\n")


if __name__ == "__main__":
    print_beta_report()
    print_sharpe_report()
