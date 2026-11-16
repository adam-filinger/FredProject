"""
signal_ensemble.py - Weighted multi-algorithm ensemble signal pipeline.

Runs all applicable quantitative trading algorithms per stock, normalises
their outputs to a unified [-1, +1] score, applies horizon-specific weights,
and produces a composite BUY / HOLD / SELL signal.

Architecture
------------
- HorizonProfile          : dataclass holding weights, thresholds, algo params
- EnsembleSignalPipeline  : main orchestrator
    - analyse_stock(ticker) → dict          (one stock)
    - analyse_watchlist()   → pd.DataFrame  (all watchlist stocks)

Algorithms used (single-stock only):
  1. DualEMACrossover     (Momentum / Trend-Following)
  2. DonchianBreakout     (Momentum / Volatility Breakout)
  3. BollingerBands       (Mean-Reversion)
  4. ARIMAGARCHModel      (Econometrics)
  5. RandomForestSignal   (Machine Learning)

PairsTradingZScore is excluded from the single-stock pipeline because it
requires two correlated tickers.  It remains available as a standalone tool
via quant.PairsTradingZScore.

Extending
---------
To add a new trading horizon:
  1. Create a HorizonProfile instance (weights, thresholds, algo params).
  2. Add it to DEFAULT_PROFILES.
  3. Pass the horizon name to EnsembleSignalPipeline(horizon=...).

To add a new algorithm:
  1. Add its name to ALGO_NAMES.
  2. Add a normaliser to _NORMALISERS.
  3. Add a branch to EnsembleSignalPipeline._run_algo().
  4. Add default weights to every HorizonProfile.
"""

from dataclasses import dataclass, field
import warnings
import traceback
import numpy as np
import pandas as pd

import db
import quant


# ═══════════════════════════════════════════════════════════════════════════
# ALGO REGISTRY — names used as keys throughout the pipeline
# ═══════════════════════════════════════════════════════════════════════════

ALGO_NAMES: list[str] = [
    "dual_ema",
    "donchian",
    "bollinger",
    "arima_garch",
    "random_forest",
]

# Human-readable labels for console/report output
ALGO_LABELS: dict[str, str] = {
    "dual_ema":      "Dual EMA",
    "donchian":      "Donchian",
    "bollinger":     "Bollinger",
    "arima_garch":   "ARIMA-GARCH",
    "random_forest": "Random Forest",
}


# ═══════════════════════════════════════════════════════════════════════════
# HORIZON PROFILE
# ═══════════════════════════════════════════════════════════════════════════

@dataclass
class HorizonProfile:
    """
    Configuration for a specific trading horizon.

    Parameters
    ----------
    horizon         : human-readable label ("short", "mid", "long", or custom)
    ohlcv_period    : yfinance period string for data fetch (e.g. "730d")
    ohlcv_interval  : yfinance interval string (e.g. "1h", "1d")
    weights         : algo_name → weight (should sum to 1.0)
    buy_threshold   : composite score >= this → BUY
    sell_threshold  : composite score <= this → SELL
    algo_params     : algo_name → dict of constructor kwargs (override defaults)
    """

    horizon: str
    ohlcv_period: str
    ohlcv_interval: str
    weights: dict[str, float]
    buy_threshold: float
    sell_threshold: float
    algo_params: dict[str, dict] = field(default_factory=dict)

    def __post_init__(self):
        wsum = sum(self.weights.values())
        if abs(wsum - 1.0) > 0.01:
            warnings.warn(
                f"HorizonProfile '{self.horizon}': weights sum to {wsum:.3f}, "
                f"expected ≈ 1.0.  They will be renormalised at aggregation time."
            )


# ═══════════════════════════════════════════════════════════════════════════
# DEFAULT HORIZON PROFILES
# ═══════════════════════════════════════════════════════════════════════════

DEFAULT_PROFILES: dict[str, HorizonProfile] = {

    # ── Short: swing trading on hourly bars ─────────────────────────────
    "short": HorizonProfile(
        horizon="short",
        ohlcv_period="730d",
        ohlcv_interval="1h",
        weights={
            "dual_ema":      0.30,
            "donchian":      0.25,
            "bollinger":     0.25,
            "arima_garch":   0.10,
            "random_forest": 0.10,
        },
        buy_threshold=0.30,
        sell_threshold=-0.30,
        algo_params={
            "dual_ema":      {"short_period": 12, "long_period": 26},
            "donchian":      {"entry_period": 20, "exit_period": 10},
            "bollinger":     {"period": 20, "num_std": 2.0},
            "arima_garch":   {"fit_window": 500, "risk_aversion": 1.0},
            "random_forest": {"n_trees": 500, "forecast_horizon": 5,
                              "train_window": 1000},
        },
    ),

    # ── Mid: position trading on daily bars ─────────────────────────────
    "mid": HorizonProfile(
        horizon="mid",
        ohlcv_period="5y",
        ohlcv_interval="1d",
        weights={
            "dual_ema":      0.25,
            "donchian":      0.20,
            "bollinger":     0.20,
            "arima_garch":   0.20,
            "random_forest": 0.15,
        },
        buy_threshold=0.25,
        sell_threshold=-0.25,
        algo_params={
            "dual_ema":      {"short_period": 20, "long_period": 50},
            "donchian":      {"entry_period": 55, "exit_period": 20},
            "bollinger":     {"period": 20, "num_std": 2.0},
            "arima_garch":   {"fit_window": 252, "risk_aversion": 1.0},
            "random_forest": {"n_trees": 500, "forecast_horizon": 10,
                              "train_window": 500},
        },
    ),

    # ── Long: investment-grade on daily bars ────────────────────────────
    "long": HorizonProfile(
        horizon="long",
        ohlcv_period="10y",
        ohlcv_interval="1d",
        weights={
            "dual_ema":      0.15,
            "donchian":      0.10,
            "bollinger":     0.15,
            "arima_garch":   0.30,
            "random_forest": 0.30,
        },
        buy_threshold=0.20,
        sell_threshold=-0.20,
        algo_params={
            "dual_ema":      {"short_period": 50, "long_period": 200},
            "donchian":      {"entry_period": 100, "exit_period": 50},
            "bollinger":     {"period": 50, "num_std": 2.0},
            "arima_garch":   {"fit_window": 500, "risk_aversion": 1.0},
            "random_forest": {"n_trees": 500, "forecast_horizon": 20,
                              "train_window": 750},
        },
    ),
}


# ═══════════════════════════════════════════════════════════════════════════
# NORMALISATION — algo-specific raw output → score in [-1, +1]
# ═══════════════════════════════════════════════════════════════════════════

def _normalise_signal_array(result: dict) -> float:
    """
    Normalise algos that output a signal array of {-1, 0, +1}.
    Uses the last element of the signal array.
    Works for: DualEMACrossover, DonchianBreakout, BollingerBands.
    """
    sig = result.get("signal")
    if sig is None:
        return 0.0
    if hasattr(sig, "__len__"):
        return float(sig[-1])
    return float(sig)


def _normalise_arima(result: dict) -> float:
    """
    Normalise ARIMA-GARCH: target_position_size ∈ [-max_lev, +max_lev].
    Divides by max_leverage (2.0 default) and clips to [-1, +1].
    """
    size = result.get("target_position_size", 0.0)
    max_lev = 2.0  # matches ARIMAGARCHModel default
    return float(np.clip(size / max_lev, -1.0, 1.0))


def _normalise_random_forest(result: dict) -> float:
    """
    Normalise RF: probability_up ∈ [0, 1] → linearly mapped to [-1, +1].
    prob=0.5 → 0.0 (neutral), prob=1.0 → +1.0, prob=0.0 → -1.0.
    """
    prob = result.get("probability_up", 0.5)
    return float(np.clip((prob - 0.5) * 2.0, -1.0, 1.0))


_NORMALISERS: dict[str, callable] = {
    "dual_ema":      _normalise_signal_array,
    "donchian":      _normalise_signal_array,
    "bollinger":     _normalise_signal_array,
    "arima_garch":   _normalise_arima,
    "random_forest": _normalise_random_forest,
}


# ═══════════════════════════════════════════════════════════════════════════
# ENSEMBLE SIGNAL PIPELINE
# ═══════════════════════════════════════════════════════════════════════════

class EnsembleSignalPipeline:
    """
    Weighted multi-algorithm ensemble for generating composite trading signals.

    Parameters
    ----------
    horizon : str
        One of "short", "mid", "long" — selects the HorizonProfile.
        Custom profiles can be passed via the ``profile`` parameter instead.
    profile : HorizonProfile | None
        Override: supply a fully custom profile.  If given, ``horizon`` is
        ignored.
    """

    def __init__(
        self,
        horizon: str = "mid",
        profile: HorizonProfile | None = None,
    ):
        if profile is not None:
            self.profile = profile
        elif horizon in DEFAULT_PROFILES:
            self.profile = DEFAULT_PROFILES[horizon]
        else:
            raise ValueError(
                f"Unknown horizon '{horizon}'.  "
                f"Choose from {list(DEFAULT_PROFILES.keys())} "
                f"or pass a custom HorizonProfile."
            )

    # ── Public API ──────────────────────────────────────────────────────

    def analyse_stock(self, ticker: str) -> dict:
        """
        Run the full ensemble on a single ticker.

        Returns
        -------
        dict with keys:
            ticker           : str
            signal           : str ("BUY", "HOLD", "SELL", "NO DATA")
            composite_score  : float in [-1, +1]
            horizon          : str
            last_close       : float | None
            algo_scores      : dict[algo_name, float | None]
            algo_weights     : dict[algo_name, float]  (effective, post-renorm)
            algo_errors      : dict[algo_name, str]    (only for failed algos)
        """
        profile = self.profile

        # ── Fetch OHLCV data from yfinance ──────────────────────────────
        try:
            ohlcv = quant.fetch_ohlcv(
                ticker,
                period=profile.ohlcv_period,
                interval=profile.ohlcv_interval,
            )
        except Exception as e:
            return self._no_data_result(ticker, error=str(e))

        if ohlcv.empty or len(ohlcv) < 30:
            return self._no_data_result(ticker, error="Insufficient OHLCV data")

        close = ohlcv.get("Close")
        high = ohlcv.get("High")
        low = ohlcv.get("Low")

        # ── Run each algorithm, collect normalised scores ───────────────
        algo_scores: dict[str, float | None] = {}
        algo_errors: dict[str, str] = {}

        for algo_name in ALGO_NAMES:
            try:
                raw_result = self._run_algo(algo_name, close, high, low, ohlcv)
                score = _NORMALISERS[algo_name](raw_result)
                algo_scores[algo_name] = score
            except Exception as e:
                algo_scores[algo_name] = None
                algo_errors[algo_name] = str(e)

        # ── Aggregate weighted scores ───────────────────────────────────
        composite, effective_weights = self._aggregate(algo_scores)

        # ── Classify to BUY / HOLD / SELL ───────────────────────────────
        signal = self._classify(composite)

        return {
            "ticker": ticker,
            "signal": signal,
            "composite_score": round(composite, 4),
            "horizon": profile.horizon,
            "last_close": round(float(close.iloc[-1]), 2),
            "algo_scores": algo_scores,
            "algo_weights": effective_weights,
            "algo_errors": algo_errors,
        }

    def analyse_watchlist(self) -> pd.DataFrame:
        """
        Run the ensemble for every stock in the watchlist.

        Returns a DataFrame with columns:
            ticker, name, signal, composite_score, horizon, last_close,
            score_dual_ema, score_donchian, score_bollinger,
            score_arima_garch, score_random_forest, algo_notes
        """
        conn = db.get_conn()
        watchlist = pd.read_sql_query(
            "SELECT ID, ticker, name FROM stock ORDER BY ticker", conn,
        )
        conn.close()

        if watchlist.empty:
            return pd.DataFrame()

        records: list[dict] = []
        total = len(watchlist)

        for i, (_, row) in enumerate(watchlist.iterrows(), 1):
            ticker = row["ticker"]
            name = row.get("name", "")
            print(f"  [{i}/{total}] {ticker}...", end=" ", flush=True)

            result = self.analyse_stock(ticker)

            record = {
                "ticker": ticker,
                "name": name,
                "signal": result["signal"],
                "composite_score": result["composite_score"],
                "horizon": result["horizon"],
                "last_close": result.get("last_close"),
            }

            # Flatten per-algo scores into separate columns
            for algo_name in ALGO_NAMES:
                score = result["algo_scores"].get(algo_name)
                record[f"score_{algo_name}"] = (
                    round(score, 4) if score is not None else None
                )

            # Note any errors
            if result["algo_errors"]:
                parts = [
                    f"{ALGO_LABELS.get(k, k)}: {v}"
                    for k, v in result["algo_errors"].items()
                ]
                record["algo_notes"] = "; ".join(parts)
            else:
                record["algo_notes"] = ""

            records.append(record)
            print(result["signal"])

        return pd.DataFrame(records)

    # ── Internal helpers ────────────────────────────────────────────────

    def _run_algo(
        self,
        algo_name: str,
        close: pd.Series,
        high: pd.Series | None,
        low: pd.Series | None,
        ohlcv: pd.DataFrame,
    ) -> dict:
        """Instantiate and run a single algorithm, returning its raw result."""
        params = self.profile.algo_params.get(algo_name, {})

        if algo_name == "dual_ema":
            return quant.DualEMACrossover(**params).run(close)

        if algo_name == "donchian":
            if high is None or low is None:
                raise ValueError("Donchian requires High and Low price columns")
            return quant.DonchianBreakout(**params).run(high, low, close)

        if algo_name == "bollinger":
            return quant.BollingerBands(**params).run(close)

        if algo_name == "arima_garch":
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                return quant.ARIMAGARCHModel(**params).run(close)

        if algo_name == "random_forest":
            return quant.RandomForestSignal(**params).run(ohlcv)

        raise ValueError(f"Unknown algorithm: {algo_name}")

    def _aggregate(
        self,
        algo_scores: dict[str, float | None],
    ) -> tuple[float, dict[str, float]]:
        """
        Compute weighted average of successful algo scores.

        Failed algos (score is None) are excluded and remaining weights are
        renormalised to sum to 1.0.

        Returns
        -------
        (composite_score, effective_weights)
        """
        raw_weights = self.profile.weights

        # Separate successful from failed
        active = {
            name: score
            for name, score in algo_scores.items()
            if score is not None
        }

        if not active:
            return 0.0, {name: 0.0 for name in ALGO_NAMES}

        # Renormalise weights for active algos only
        active_weight_sum = sum(raw_weights.get(name, 0.0) for name in active)

        if active_weight_sum < 1e-12:
            # All active algos have zero weight — equal-weight fallback
            n = len(active)
            effective = {name: 1.0 / n for name in active}
        else:
            effective = {
                name: raw_weights.get(name, 0.0) / active_weight_sum
                for name in active
            }

        # Build full weight dict (zeros for failed algos)
        all_weights: dict[str, float] = {}
        for name in ALGO_NAMES:
            all_weights[name] = round(effective.get(name, 0.0), 4)

        # Weighted sum
        composite = sum(effective[name] * active[name] for name in active)

        return float(np.clip(composite, -1.0, 1.0)), all_weights

    def _classify(self, composite_score: float) -> str:
        """Map composite score to BUY / HOLD / SELL."""
        if composite_score >= self.profile.buy_threshold:
            return "BUY"
        elif composite_score <= self.profile.sell_threshold:
            return "SELL"
        return "HOLD"

    @staticmethod
    def _no_data_result(ticker: str, error: str = "") -> dict:
        """Return a neutral result when no data is available."""
        return {
            "ticker": ticker,
            "signal": "NO DATA",
            "composite_score": 0.0,
            "horizon": "",
            "last_close": None,
            "algo_scores": {name: None for name in ALGO_NAMES},
            "algo_weights": {name: 0.0 for name in ALGO_NAMES},
            "algo_errors": {"data_fetch": error} if error else {},
        }
