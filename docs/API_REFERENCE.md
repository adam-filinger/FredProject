# MacroScope Public API Reference 📖

This document provides a comprehensive reference for all public functions, classes, and modules in `src/`.

---

## 🗃️ Module Index
- [`db.py`](#dbpy--database-access-layer)
- [`watchlist.py`](#watchlistpy--watchlist-management)
- [`price_data.py`](#price_datapy--hourly-price-ingestion)
- [`financials.py`](#financialspy--fundamental-snapshots)
- [`quant.py`](#quantpy--mathematical-models)
- [`signal_ensemble.py`](#signal_ensemblepy--multi-algorithm-ensemble)
- [`output.py`](#outputpy--console-report-formatter)
- [`integration.py`](#integrationpy--pipeline-orchestrator)
- [`trades.py`](#tradespy--order-ledger--fifo-pl)
- [`execution.py`](#executionpy--automated-trade-execution)

---

## `db.py` — Database Access Layer

Core SQLite persistence layer. All modules must access the database through these utilities.

### `get_conn() -> sqlite3.Connection`
Opens and returns a connection to `macroscope.db`.

- **Returns**: `sqlite3.Connection` with standard row access.
- **Example**:
  ```python
  import db
  conn = db.get_conn()
  cur = conn.cursor()
  cur.execute("SELECT COUNT(*) FROM stock")
  count = cur.fetchone()[0]
  conn.close()
  ```

### `init_all_tables() -> None`
Ensures all four database tables exist (`stock`, `price_data`, `stock_financials`, `executed_orders`), running any necessary schema migrations. Safe to run multiple times.

---

## `watchlist.py` — Watchlist Management

Manages the universe of tracked assets stored in the `stock` SQLite table.

### `add(ticker: str) -> None`
Adds a ticker to the watchlist. Automatically fetches the official company name and currency from Yahoo Finance.

- **Parameters**: `ticker` (*str*): Ticker symbol (e.g. `"AAPL"`, `"BP.L"`, `"URW.AS"`).
- **Example**:
  ```python
  import watchlist
  watchlist.add("NVDA")
  ```

### `remove(ticker: str) -> None`
Removes a ticker from the watchlist and cascades removal of associated records in `price_data` and `stock_financials`.

- **Parameters**: `ticker` (*str*): Ticker symbol to remove.

### `get_all() -> pd.DataFrame`
Retrieves all tracked stocks from the database.

- **Returns**: `pd.DataFrame` with columns `['ID', 'ticker', 'name', 'currency', 'last_updated']`.

---

## `price_data.py` — Hourly Price Ingestion

Downloads and loads hourly price candle data from Yahoo Finance.

### `update_all() -> None`
Iterates over all watchlist stocks and incrementally downloads missing hourly price candles since each stock's `MAX(time)`. Prices are converted to integer cents and written with `INSERT OR IGNORE`.

### `load(ticker: str) -> pd.DataFrame`
Loads stored hourly price history for a single ticker.

- **Parameters**: `ticker` (*str*): Stock ticker.
- **Returns**: `pd.DataFrame` indexed by UTC timestamp with float column `'close'`.

---

## `financials.py` — Fundamental Snapshots

Captures daily fundamental health and valuation snapshots from Yahoo Finance `.info`.

### `update_all() -> None`
Fetches today's snapshot of 53 fundamental metrics for all watchlist stocks. Enforces `UNIQUE(stock_id, snapshot_date)`.

### `load_latest() -> pd.DataFrame`
Loads the latest snapshot per stock, pivoted so rows represent metrics and columns represent tickers.

- **Returns**: `pd.DataFrame` with metrics as index and tickers as columns.

### `load_history(ticker: str) -> pd.DataFrame`
Loads historical fundamental snapshots for a specific stock over time.

---

## `quant.py` — Mathematical Models

Implements quantitative trading algorithms and statistical models.

### Algorithm Classes

#### `DualEMACrossover(short_period: int = 20, long_period: int = 50)`
- **`run(close: pd.Series) -> dict`**: Evaluates fast vs slow exponential moving averages.
- **Returns**: `{'signal': np.ndarray, 'ema_fast': pd.Series, 'ema_slow': pd.Series}`.

#### `DonchianBreakout(entry_period: int = 55, exit_period: int = 20)`
- **`run(high: pd.Series, low: pd.Series, close: pd.Series) -> dict`**: Evaluates channel high/low breakouts with trailing channel exits.
- **Returns**: `{'signal': np.ndarray, 'upper_band': pd.Series, 'lower_band': pd.Series}`.

#### `BollingerBands(period: int = 20, num_std: float = 2.0)`
- **`run(close: pd.Series) -> dict`**: Statistical mean-reversion based on rolling standard deviation envelopes.
- **Returns**: `{'signal': np.ndarray, 'upper': pd.Series, 'middle': pd.Series, 'lower': pd.Series}`.

#### `ARIMAGARCHModel(fit_window: int = 252, p: int = 1, d: int = 1, q: int = 1, risk_aversion: float = 1.0)`
- **`run(close: pd.Series) -> dict`**: Time-series econometrics fitting an ARIMA(p,d,q) model for conditional mean and GARCH(1,1) for conditional volatility.
- **Returns**: `{'forecast_mean': float, 'forecast_volatility': float, 'position_size': float}`.

#### `RandomForestSignal(n_trees: int = 500, forecast_horizon: int = 10, train_window: int = 500)`
- **`run(ohlcv: pd.DataFrame) -> dict`**: Trains a Random Forest classifier on rolling technical features (RSI, ATR, Momentum, Volatility) to predict forward direction.
- **Returns**: `{'predicted_class': int, 'probabilities': np.ndarray, 'feature_importances': pd.Series}`.

#### `PairsTradingZScore(window: int = 60, entry_z: float = 2.0, exit_z: float = 0.5)`
- **`run(series_a: pd.Series, series_b: pd.Series) -> dict`**: Statistical arbitrage calculating cointegration hedge ratio and rolling spread Z-scores.

---

## `signal_ensemble.py` — Multi-Algorithm Ensemble

Coordinates algorithm execution, normalises scores, and generates weighted composite signals.

### `EnsembleSignalPipeline(horizon: str = "mid")`

- **Parameters**: `horizon` (*str*): Trading horizon (`"short"`, `"mid"`, or `"long"`).
- **Methods**:
  - **`analyse_stock(ticker: str) -> dict`**: Evaluates all 5 algorithms for a single stock and returns composite scores and weights.
  - **`analyse_watchlist() -> pd.DataFrame`**: Runs the ensemble across all watchlist stocks, returning a DataFrame with columns:
    `['ticker', 'name', 'signal', 'composite_score', 'horizon', 'last_close', 'score_dual_ema', 'score_donchian', 'score_bollinger', 'score_arima_garch', 'score_random_forest', 'algo_notes']`.

---

## `output.py` — Console Report Formatter

Formats and renders signal analysis and fundamental overlays.

### `print_report(signals_df: pd.DataFrame, financials_df: Optional[pd.DataFrame] = None) -> None`
Renders a terminal dashboard with ASCII score bars for each constituent algorithm and key financial ratios.

---

## `integration.py` — Pipeline Orchestrator

Chains all modules into an automated end-to-end execution.

### `update_all(skip_prices: bool = False, skip_financials: bool = False, horizon: str = "mid") -> None`
Executes database init, price update, fundamentals update, ensemble signal analysis, and output report rendering.

---

## `trades.py` — Order Ledger & FIFO P&L

Records executions and calculates portfolio returns.

### `record_order(ticker: str, side: str, quantity: float, price: float, fee: float = 0.0, notes: str = "", executed_at: Optional[str] = None) -> int`
Records an order in `executed_orders`. Prices and fees are converted to integer cents.

### `pnl_by_ticker() -> pd.DataFrame`
Aggregates open positions and cost basis grouped by ticker.

### `pnl_all() -> pd.DataFrame`
Computes complete FIFO accounting, matching closed lots to calculate realised profit/loss and marking open lots to market.

### `print_pnl_report() -> None`
Prints formatted portfolio totals, position breakdowns, and total realised/unrealised returns to the console.

### `daily_pnl_history(horizon: Optional[Union[int, str]] = None, days: Optional[int] = None, start_date: Optional[Union[str, date, datetime, pd.Timestamp]] = None, end_date: Optional[Union[str, date, datetime, pd.Timestamp]] = None, ticker: Optional[str] = None, trading_days_only: bool = True) -> pd.DataFrame`
Calculates daily historical P&L where each row represents one day in historical portfolio or single-stock returns:
- **Reference Price**: Uses historical daily closing prices from `price_data`.
- **Horizon Selection**: Accepts lookback presets (`'7d'`, `'14d'`, `'30d'`, `'90d'`, `'1m'`, `'3m'`, `'1y'`, `'short'`, `'mid'`, `'long'`, `'ytd'`, `'all'`), `days=N`, or explicit `start_date` / `end_date`.
- **Metrics Computed**: Returns DataFrame indexed by date (`'YYYY-MM-DD'`) with `market_value`, `cost_basis`, `realised_pnl`, `unrealised_pnl`, `total_pnl`, `daily_pnl` (day-over-day P&L change), `daily_return_pct`, `total_pnl_pct`, `total_fees`, and `open_positions`.
- **Aliases**: `daily_pnl`, `historical_pnl`.

### `print_daily_pnl_report(...) -> None`
Renders a structured ASCII daily historical P&L report to the console for the portfolio or a specific ticker.

---

## `execution.py` — Automated Trade Execution

Executes orders from signals in both external-budget and zero-budget modes.

### `execute_trades(signals: Optional[pd.DataFrame] = None, budget: float = 0.0, sell_fraction: float = 0.5, fee: float = 0.0, verbose: bool = True) -> Dict[str, Any]`

- **Parameters**:
  - `signals` (*pd.DataFrame, optional*): DataFrame with columns `'ticker'` and `'signal'`. If `None`, runs `signal_ensemble`.
  - `budget` (*float*): Cash budget in dollars. If `0.0`, operates in self-funding mode (liquidates SELL signals first, then uses proceeds to buy BUY signals).
  - `sell_fraction` (*float*): Fraction of open position to sell (default `0.5` = 50%).
  - `fee` (*float*): Commission fee per order.
  - `verbose` (*bool*): Whether to print progress to console.
- **Returns**: Summary dictionary:
  ```python
  {
      "budget": 0.0,
      "freed_funds": 450.25,
      "executed_sells": [{"ticker": "NVDA", "order_id": 14, "proceeds": 225.10}, ...],
      "executed_buys": [{"ticker": "MSFT", "order_id": 15, "allocated": 225.12}, ...],
  }
  ```
