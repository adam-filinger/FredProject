---
name: macroscope-project
description: >-
  Use this skill whenever working on the MacroScope project (FredProject).
  Contains the full architecture, module contracts, DB schema, design decisions,
  and file layout so the agent can immediately orient itself without re-exploring
  the codebase. Activate for any task involving: adding new modules, modifying
  the DB schema, understanding data flow, debugging the pipeline, or planning
  extensions.
---

# MacroScope Project – Architecture & Reference

## Project Overview

MacroScope is a stock analysis pipeline built in Python.
It downloads and stores watchlist stock data from yfinance, computes
technical signals (BUY/HOLD/SELL), and outputs a formatted console report.

- **Database**: SQLite (`macroscope.db` at project root)
- **Language**: Python 3.14 (`.venv`)
- **Entry point**: `python src/integration.py`
- **Notebook**: `yfin.ipynb` (exploration/prototyping — self-contained, parallel to modules)
- **Notebook setup cell**: prepends `src/` to `sys.path` so all modules can be imported directly

---

## Directory Layout

```
FredProject/
├── macroscope.db          ← SQLite database (all persistent state)
├── yfin.ipynb             ← Prototyping notebook (imports from src/)
├── pyproject.toml
├── requirements.txt
├── .env                   ← FRED_API_KEY (not for yfinance pipeline)
├── data/                  ← (reserved for future CSV/HTML exports)
├── src/
│   ├── db.py              ← Shared DB layer (get_conn, init_all_tables)
│   ├── watchlist.py       ← add/remove/get_all stocks
│   ├── price_data.py      ← Hourly price download & storage
│   ├── financials.py      ← .info fundamentals snapshots
│   ├── quant.py           ← Algorithm classes + legacy EMA/RSI signals
│   ├── signal_ensemble.py ← Weighted multi-algo ensemble pipeline
│   ├── output.py          ← Console report formatter (ensemble + legacy)
│   ├── integration.py     ← Pipeline orchestrator (run all)
│   ├── trades.py          ← Executed orders ledger & FIFO P&L calculator
│   ├── execution.py       ← Automated trade execution (fixed budget or self-funding)
│   ├── portfolio.py       ← Portfolio correlation, pairwise rankings & diversification
│   ├── risk_indicators.py ← Risk algorithms (currently: Beta vs benchmark)
│   └── _old/              ← Archived FRED/Streamlit files (not in use)
│       ├── app.py
│       ├── charts.py
│       ├── data_fetcher.py
│       └── database.py
└── .agents/
    └── skills/
        ├── macroscope-project/   ← This skill
        └── yfinance-pipeline/    ← yfinance patterns skill
```

---

## DB Schema

### `stock` (watchlist)
```sql
CREATE TABLE stock (
    ID           INTEGER PRIMARY KEY AUTOINCREMENT,
    name         TEXT,
    currency     TEXT,
    last_updated TEXT,
    ticker       TEXT       -- yfinance symbol, e.g. "AAPL" (added via migration)
);
```

### `price_data`
```sql
CREATE TABLE price_data (
    stock_id INTEGER NOT NULL,
    time     TEXT    NOT NULL,   -- UTC ISO-8601 timestamp
    price    INTEGER NOT NULL,   -- close price as integer CENTS (×100)
    FOREIGN KEY (stock_id) REFERENCES stock(ID),
    PRIMARY KEY (stock_id, time)
);
```
> **Important**: prices are stored as integer cents. Divide by 100 to get real price.
> Use `INSERT OR IGNORE` when inserting — the composite PK prevents duplicates.

### `executed_orders`
```sql
CREATE TABLE executed_orders (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    stock_id      INTEGER NOT NULL,
    ticker        TEXT    NOT NULL,
    side          TEXT    NOT NULL CHECK(side IN ('BUY', 'SELL')),
    executed_at   TEXT    NOT NULL,   -- UTC ISO-8601 timestamp
    quantity      REAL    NOT NULL,   -- shares (fractional allowed)
    price_cents   INTEGER NOT NULL,   -- execution price in integer cents (×100)
    fee_cents     INTEGER NOT NULL DEFAULT 0,  -- commission in integer cents
    notes         TEXT,
    FOREIGN KEY (stock_id) REFERENCES stock(ID)
);
```
> **Important**: prices stored as integer cents — divide by 100 for real price.
> No UNIQUE constraint — the same ticker can be traded multiple times.

### `stock_financials`
```sql
CREATE TABLE stock_financials (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    stock_id      INTEGER NOT NULL,
    snapshot_date TEXT    NOT NULL,   -- ISO date "YYYY-MM-DD"
    -- 53 REAL/TEXT columns covering valuation, profitability, growth,
    -- income, balance sheet, per-share, dividends, risk, analyst targets
    FOREIGN KEY (stock_id) REFERENCES stock(ID),
    UNIQUE (stock_id, snapshot_date)   -- one snapshot per stock per day
);
```
See `src/db.py` for the full column list grouped by category.

---

## Module Contracts

### `db.py`
| Function | Returns | Notes |
|----------|---------|-------|
| `get_conn()` | `sqlite3.Connection` | FK enforcement always on |
| `init_all_tables()` | `None` | Idempotent; runs ticker migration |

### `watchlist.py`
| Function | Signature | Notes |
|----------|-----------|-------|
| `add` | `(ticker, name=None, currency='USD')` | Auto-fetches name from yfinance |
| `remove` | `(ticker)` | Cascades — deletes price_data + stock_financials rows too |
| `get_all` | `() → pd.DataFrame` | Columns: ID, ticker, name, currency, last_updated |
| `correlation` | `(ticker=None, **kwargs) → pd.DataFrame` | Convenience wrapper for `portfolio.py` correlation |
| `print_correlation_report` | `(ticker=None, **kwargs)` | Convenience wrapper for `portfolio.print_correlation_report` |

### `price_data.py`
| Function | Signature | Notes |
|----------|-----------|-------|
| `update_all` | `()` | Incremental for all watchlist stocks |
| `download_and_save` | `(ticker, stock_id) → int` | Returns rows inserted |
| `ensure_fresh` | `(tickers=None, max_age_hours=2.0, force=False, verbose=False) → list` | Refreshes only stale tickers (last candle older than threshold); max 1 attempt/ticker/10 min per session; errors are warnings, never raised |
| `load` | `(ticker) → pd.DataFrame` | index=UTC datetime, col='close' (float dollars) |

**Auto-refresh**: `trades.pnl_all`/`print_pnl_report`/`daily_pnl_history`/`print_daily_pnl_report`, `portfolio.load_price_matrix` (and all correlation functions) and `risk_indicators.*` call `price_data.ensure_fresh()` first. Pass `refresh=False` to skip.

**Incremental strategy**: fetches from `MAX(time)` date onwards; uses `INSERT OR IGNORE` for overlap safety.

### `financials.py`
| Function | Signature | Notes |
|----------|-----------|-------|
| `update_all` | `()` | Today's snapshot for all stocks; skips if exists |
| `save_snapshot` | `(stock_id, ticker, date) → bool` | Returns True if inserted |
| `load_latest` | `() → pd.DataFrame` | Pivoted: index=metric, cols=tickers |
| `load_history` | `(ticker) → pd.DataFrame` | index=snapshot_date |

**Field map**: `INFO_FIELD_MAP` dict in `financials.py` maps 53 DB columns to yfinance `.info` keys.

### `quant.py`

**Legacy API** (preserved, no longer in the default pipeline path):

| Function | Signature | Notes |
|----------|-----------|-------|
| `compute_ema` | `(series, span) → pd.Series` | |
| `compute_rsi` | `(series, period=14) → pd.Series` | Wilder's RSI via ewm |
| `generate_signal` | `(close) → dict` | Returns signal, last_close, ema_fast, ema_slow, rsi, trend |
| `analyse_watchlist` | `() → pd.DataFrame` | All stocks × all signal fields |

**Quantitative algorithm classes** (spec §1.1–§3.2):

| Class | Category | `.run()` Inputs | Key Outputs |
|-------|----------|-----------------|-------------|
| `DualEMACrossover` | Momentum | `close_prices` | signal array (+1/-1/0), ema_short, ema_long |
| `DonchianBreakout` | Momentum | `high, low, close` | signal array, upper/lower channel |
| `PairsTradingZScore` | Mean-Reversion | `prices_a, prices_b` | spread, z_score, weight_a/b, beta, adf_pvalue |
| `BollingerBands` | Mean-Reversion | `close_prices` | signal array, middle/upper/lower band |
| `ARIMAGARCHModel` | Econometrics | `close_prices` | forecast_return, forecast_volatility, position_size |
| `RandomForestSignal` | ML | `ohlcv DataFrame` | probability_up, signal |

**Dependencies**: scikit-learn, statsmodels, arch (in requirements.txt).
**Helper**: `fetch_ohlcv(ticker)` downloads OHLCV from yfinance for algorithms needing H/L/V.

### `signal_ensemble.py`

**Purpose**: Weighted multi-algorithm ensemble that replaces the legacy single-algorithm pipeline.

| Class / Object | Signature | Notes |
|----------------|-----------|-------|
| `HorizonProfile` | dataclass | Holds weights, thresholds, algo params, OHLCV fetch config |
| `DEFAULT_PROFILES` | dict | Pre-defined profiles for "short", "mid", "long" horizons |
| `EnsembleSignalPipeline` | `(horizon="mid")` | Main orchestrator |
| `.analyse_stock` | `(ticker) → dict` | Runs all 5 algos on one stock |
| `.analyse_watchlist` | `() → pd.DataFrame` | Runs ensemble for entire watchlist |

**Algorithms used** (5 single-stock; PairsTradingZScore excluded — requires two tickers):
DualEMACrossover, DonchianBreakout, BollingerBands, ARIMAGARCHModel, RandomForestSignal.

**Normalisation**: Each algo's output is mapped to [-1, +1]. Signal arrays use last value directly;
ARIMA-GARCH divides position_size by max_leverage; RF maps probability_up linearly.

**Weight renormalisation**: If an algo fails (insufficient data, convergence), its weight is
redistributed proportionally to the remaining successful algos.

### `trades.py`
| Function | Signature | Notes |
|----------|-----------|-------|
| `record_order` | `(ticker, side, quantity, price, executed_at=None, fee=0.0, notes=None) → int` | Inserts one BUY/SELL order; returns new row id |
| `load` | `(ticker) → pd.DataFrame` | All orders for one ticker; prices in dollars |
| `load_all` | `() → pd.DataFrame` | All orders for all tickers |
| `pnl_by_ticker` | `() → pd.DataFrame` | FIFO P&L per ticker: realised_pnl, realised_pnl_pct, open_qty, avg_cost, total_fees, total_invested, realised_cost |
| `pnl_all` | `(use_live_prices=True) → pd.DataFrame` | Full portfolio P&L in $ and % (realised_pnl_pct, unrealised_pnl_pct, total_pnl_pct) |
| `print_pnl_report` | `(use_live_prices=True)` | Formatted console P&L report (with $ and % returns) |
| `daily_pnl_history` | `(horizon=None, days=None, start_date=None, end_date=None, ticker=None, trading_days_only=True) → pd.DataFrame` | Daily historical P&L table (one row per day) using daily closing prices |
| `print_daily_pnl_report` | `(...)` | Formatted daily historical P&L console table |

**P&L method**: FIFO — oldest BUY lots matched first against SELL orders.  
**Percentage P&L**: Tracks `realised_pnl_pct` on closed lots, `unrealised_pnl_pct` on open positions, and `total_pnl_pct` on total capital deployed.  
**Fee allocation**: buy-side fee added to cost/share; sell-side fee deducted from proceeds/share.

### `output.py`
| Function | Signature | Notes |
|----------|-----------|-------|
| `print_report` | `(signals_df, financials_df=None)` | Auto-detects ensemble vs legacy format |

Auto-detection: if `composite_score` column exists → ensemble report; otherwise → legacy report.

### `integration.py`
| Function | Signature | Notes |
|----------|-----------|-------|
| `update_all` | `(skip_prices=False, skip_financials=False, horizon="mid")` | Full pipeline: init → prices → financials → ensemble signals → report |

### `execution.py`
| Function | Signature | Notes |
|----------|-----------|-------|
| `execute_trades` | `(signals=None, budget=10_000.0, sell_fraction=0.5, fee=0.0, verbose=True) → dict` | Executes trades from signals. If `budget=0`, sells first and redistributes freed funds to BUYs. |

### `portfolio.py`
| Function | Signature | Notes |
|----------|-----------|-------|
| `load_price_matrix` | `(tickers=None, resample='1D', start_date=None, end_date=None) → pd.DataFrame` | Aligns prices across tickers and exchanges; resamples to daily |
| `compute_returns` | `(price_df, method='simple') → pd.DataFrame` | Computes simple or log percentage returns |
| `correlation_matrix` | `(tickers=None, method='pearson', resample='1D', ...) → pd.DataFrame` | NxN return correlation matrix for watchlist or subset |
| `ticker_correlations` | `(ticker, tickers=None, method='pearson', resample='1D') → pd.DataFrame` | Ranked correlations of one target ticker vs all universe assets |
| `top_correlated_pairs` | `(tickers=None, n=10, method='pearson', resample='1D') → pd.DataFrame` | Highest correlated pairs (cluster/redundancy risk) |
| `least_correlated_pairs` | `(tickers=None, n=10, method='pearson', resample='1D') → pd.DataFrame` | Lowest/negative correlated pairs (diversification/hedging) |
| `rolling_correlation` | `(ticker_a, ticker_b, window=60, resample='1D') → pd.Series` | Rolling correlation time series between two assets |
| `portfolio_diversification_metrics` | `(tickers=None, resample='1D') → dict` | Mean/median correlation, min/max pairs, diversification score |
| `print_correlation_report` | `(tickers=None, target_ticker=None, top_n=5, resample='1D')` | Formatted console report for portfolio or single ticker |

### `risk_indicators.py`
| Function | Signature | Notes |
|----------|-----------|-------|
| `load_benchmark` | `(benchmark='^GSPC', start_date=None, end_date=None) → pd.Series` | Daily closes from yfinance (network) |
| `beta` | `(ticker, benchmark='^GSPC', start_date=None, end_date=None, window=None, method='simple', min_obs=30) → dict` | Cov(r_s, r_b)/Var(r_b); also correlation, n_obs |
| `watchlist_betas` | `(tickers=None, benchmark='^GSPC', **kw) → pd.DataFrame` | Beta per watchlist stock |
| `portfolio_beta` | `(benchmark='^GSPC', ...) → dict` | Market-value-weighted beta of open positions in `trades` |
| `print_beta_report` | `(benchmark='^GSPC', ...)` | Console report |

| `sharpe_ratio` | `(ticker, risk_free_rate=0.035, start_date=None, end_date=None, window=None, method='simple', min_obs=30, periods_per_year=252) → dict` | mean(r−rf)/std(r−rf)·√N; also ann_return, ann_volatility, ann_risk_free, n_obs |
| `watchlist_sharpe` | `(tickers=None, risk_free_rate=0.035, **kw) → pd.DataFrame` | Sharpe per watchlist stock |
| `portfolio_sharpe` | `(risk_free_rate=0.035, horizon=None, start_date=None, end_date=None, min_obs=30, ...) → dict` | Uses time-weighted `daily_return_pct` from `trades.daily_pnl_history` |
| `print_sharpe_report` | `(risk_free_rate=0.035, horizon=None, ...)` | Open positions + portfolio |
| `load_risk_free` | `(symbol='^IRX', ...) → pd.Series` | Annual yield (decimal) from yfinance |

`risk_free_rate` defaults to the hardcoded `DEFAULT_RISK_FREE_RATE = 0.035` (3.5% p.a.); it also accepts a float (annual, 0.04 = 4%), a yfinance yield symbol (e.g. `'^IRX'`), or a Series of annual rates.

Benchmark is any yfinance symbol (default S&P 500 `^GSPC`). Stock and benchmark closes are aligned on calendar date.

---

## Data Flow

```
watchlist.add("AAPL")
        │
        ▼
   stock table
        │
   ┌────┴──────┐
   ▼           ▼
price_data  financials
(hourly)    (.info snap)
   │           │
   │     ┌─────┘
   │     │
   ▼     ▼
signal_ensemble.EnsembleSignalPipeline(horizon)
   │  ├─ DualEMACrossover     ─┐
   │  ├─ DonchianBreakout     ─┤
   │  ├─ BollingerBands       ─┤─ normalise → weight → aggregate
   │  ├─ ARIMAGARCHModel      ─┤
   │  └─ RandomForestSignal   ─┘
   │    (also fetches OHLCV from yfinance)
   │
   ▼
 output.print_report()
 (ensemble or legacy format)
        ▲
 integration.update_all(horizon="mid")

trades.record_order("AAPL", "BUY", ...)
        │
        ▼
  executed_orders table
        │
  trades.pnl_all()  ← also reads price_data for mark-to-market
        │
  trades.print_pnl_report()
```

---

## Key Design Decisions

| Decision | Choice | Rationale |
|----------|--------|-----------|
| Price storage | Integer cents (`price * 100`) | Avoids float precision drift; matches `INTEGER` column |
| Financials cadence | One snapshot per stock per day | `UNIQUE(stock_id, snapshot_date)` — safe to re-run |
| Incremental updates | Fetch from `MAX(time)` date | Avoids re-downloading all history every run |
| Shared DB layer | `db.py` (separate from old `database.py`) | Single connection pattern; old file left untouched |
| Notebook role | Self-contained exploration | No coupling; `sys.path.insert(0, 'src/')` in first cell |
| FRED/Streamlit files | Archived to `src/_old/` | Not in use; preserved for reference |
| Entry point | `python src/integration.py` | Simple; no CLI framework; `skip_*` flags for partial runs |

---

## Common Patterns

### Adding a new watchlist stock
```python
import sys; sys.path.insert(0, "src")
import watchlist, integration
watchlist.add("TSLA")
integration.update_all()   # download prices + financials + ensemble signals
```

### Running ensemble signals only (no network for prices/financials)
```python
import signal_ensemble, financials, output
pipeline = signal_ensemble.EnsembleSignalPipeline(horizon="mid")
signals = pipeline.analyse_watchlist()  # fetches OHLCV from yfinance
output.print_report(signals, financials_df=financials.load_latest())
```

### Running legacy signals (backward compatible)
```python
import quant, financials, output
signals = quant.analyse_watchlist()
output.print_report(signals, financials_df=financials.load_latest())
```

### Analysing a single stock with ensemble
```python
import signal_ensemble
pipeline = signal_ensemble.EnsembleSignalPipeline(horizon="short")
result = pipeline.analyse_stock("AAPL")
print(result["signal"], result["composite_score"], result["algo_scores"])
```

### Prices only update
```python
integration.update_all(skip_financials=True)
```

### Loading data for analysis
```python
import price_data, financials
df = price_data.load("NVDA")          # hourly closes
hist = financials.load_history("NVDA") # all fundamental snapshots
```

### Executing trades (self-funding / zero budget)
```python
import execution
# Budget=0: executes SELLs first, then redistributes freed cash to BUY signals
execution.execute_trades(budget=0)
```

### Running portfolio correlation & diversification analysis
```python
import portfolio
# Full watchlist correlation report & diversification metrics
portfolio.print_correlation_report()

# Single-ticker correlation profile (e.g. NVDA vs all watchlist stocks)
portfolio.print_correlation_report(target_ticker="NVDA")

# Programmatic access:
corr_matrix = portfolio.correlation_matrix()
top_hedges  = portfolio.least_correlated_pairs(n=5)
nvda_peers  = portfolio.ticker_correlations("NVDA")
```

### Quick access via watchlist
```python
import watchlist
# Convenience delegation to portfolio.py
watchlist.print_correlation_report()
watchlist.print_correlation_report(ticker="NVDA")
```


---

## Extending the Project

When adding a **new module** (`src/new_module.py`):
1. Import `db` (not `database`) for DB access.
2. Call `db.get_conn()` for connections — never open `sqlite3.connect()` directly.
3. If you need a new table: add `CREATE TABLE IF NOT EXISTS` to `db.init_all_tables()`.
4. Wire the new module into `integration.update_all()` as a new numbered step.
5. Export `load()` or `load_latest()` functions so `output.py` can consume data.

When adding a **new financial field** to `stock_financials`:
1. Add the column to `db.init_all_tables()` (use `ALTER TABLE` migration pattern for live DBs).
2. Add the mapping to `INFO_FIELD_MAP` in `financials.py`.
3. Re-run `financials.update_all()` — new snapshots will include the field.

---

## Maintenance

This skill must be kept up to date whenever the project structure changes.
The rule in `.agents/rules/skill-maintenance.md` defines exactly when and what
to update — read it for the full trigger list.

**Quick checklist after any change:**
- [ ] Directory layout reflects the actual `src/` structure
- [ ] Module contracts table matches current public function signatures
- [ ] DB schema matches `db.init_all_tables()` and the live `macroscope.db`
- [ ] Data flow diagram reflects any new modules added to `integration.py`
- [ ] Key design decisions table is updated if a decision was reversed or extended
- [ ] Common patterns section has copy-pasteable examples for any new workflow
