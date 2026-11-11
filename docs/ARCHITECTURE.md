# System Architecture & Design Blueprints 🏗️

This document details the architectural principles, data flow models, database schema, and design patterns underpinning **MacroScope**.

---

## 🏛️ High-Level System Architecture

MacroScope is structured around a decoupled pipeline architecture with a centralized, ACID-compliant SQLite persistence layer (`macroscope.db`):

```text
┌─────────────────────────────────────────────────────────────────────────────┐
│                             EXTERNAL DATA LAYER                             │
│                     Yahoo Finance API (via yfinance)                        │
└──────────────────────────────────────┬──────────────────────────────────────┘
                                       │
                 ┌─────────────────────┴─────────────────────┐
                 │ 1-Hour OHLCV Data                         │ Daily Fundamentals
                 ▼                                           ▼
┌──────────────────────────────────────┐   ┌──────────────────────────────────┐
│          PRICE DATA ENGINE           │   │       FINANCIALS ENGINE          │
│         (src/price_data.py)          │   │       (src/financials.py)        │
│  - Incremental fetch from MAX(time)  │   │  - 53 balance sheet metrics      │
│  - Integer-cents conversion          │   │  - Daily snapshot deduplication  │
└──────────────────┬───────────────────┘   └──────────────────┬───────────────┘
                   │                                          │
                   └───────────────────┬──────────────────────┘
                                       ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│                          LOCAL PERSISTENCE LAYER                            │
│                       SQLite Database (macroscope.db)                       │
│  Tables: stock | price_data | stock_financials | executed_orders            │
└──────────────────────────────────────┬──────────────────────────────────────┘
                                       │
                                       ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│                         QUANTITATIVE SIGNAL CORE                            │
│               EnsembleSignalPipeline (src/signal_ensemble.py)               │
│                                                                             │
│   ┌──────────────────┐  ┌──────────────────┐  ┌──────────────────┐          │
│   │ DualEMACrossover │  │ DonchianBreakout │  │  BollingerBands  │          │
│   │ (Trend/Momentum) │  │   (Breakouts)    │  │ (Mean-Reversion) │          │
│   └────────┬─────────┘  └────────┬─────────┘  └────────┬─────────┘          │
│            │                     │                     │                    │
│            ├─────────────────────┴─────────────────────┤                    │
│            ▼                                           ▼                    │
│   ┌──────────────────┐                        ┌──────────────────┐          │
│   │  ARIMAGARCHModel │                        │RandomForestSignal│          │
│   │  (Econometrics)  │                        │ (Machine Learn.) │          │
│   └────────┬─────────┘                        └────────┬─────────┘          │
│            │                                           │                    │
│            └─────────────────────┬─────────────────────┘                    │
│                                  ▼                                          │
│             Score Normalisation: [-1.0, +1.0]                               │
│             Horizon Weighting: short | mid | long                           │
│             Composite Signal: BUY / HOLD / SELL                             │
└──────────────────────────────────────┬──────────────────────────────────────┘
                                       │
                 ┌─────────────────────┴─────────────────────┐
                 ▼                                           ▼
┌──────────────────────────────────────┐   ┌──────────────────────────────────┐
│         REPORTING DASHBOARD          │   │     EXECUTION & REBALANCING      │
│           (src/output.py)            │   │        (src/execution.py)        │
│  - ASCII visual score bars           │   │  - Zero-budget self-funding mode │
│  - Fundamental metrics overlay       │   │  - Fixed external budget mode    │
└──────────────────────────────────────┘   └──────────────────┬───────────────┘
                                                              │
                                                              ▼
                                           ┌──────────────────────────────────┐
                                           │       PORTFOLIO & FIFO P&L       │
                                           │         (src/trades.py)          │
                                           │  - Order ledger persistence      │
                                           │  - Realised FIFO lot matching    │
                                           │  - Mark-to-market unrealised P&L │
                                           └──────────────────────────────────┘
```

---

## 🗄️ Database Schema & Storage Contracts

All application state is stored locally in SQLite (`macroscope.db`), initialized via [`db.init_all_tables()`](file:///Users/adamfilinger/FredProject/src/db.py#L38-L100).

### 1. `stock` (Watchlist Registry)
Stores all tracked assets and company metadata.

```sql
CREATE TABLE stock (
    ID           INTEGER PRIMARY KEY AUTOINCREMENT,
    name         TEXT,
    currency     TEXT,
    last_updated TEXT,
    ticker       TEXT UNIQUE NOT NULL
);
```

### 2. `price_data` (Hourly Candlestick Storage)
Stores historical 1-hour OHLCV close prices.

```sql
CREATE TABLE price_data (
    stock_id INTEGER NOT NULL,
    time     TEXT    NOT NULL,   -- UTC ISO-8601 string (e.g. "2026-10-28T14:00:00Z")
    price    INTEGER NOT NULL,   -- Close price as INTEGER CENTS (actual_price * 100)
    FOREIGN KEY (stock_id) REFERENCES stock(ID),
    PRIMARY KEY (stock_id, time)
);
```

> **Design Rule — Integer Cents**: Floating-point values (e.g. `19.99`) incur IEEE-754 precision inaccuracies when stored. MacroScope stores all database prices as integers representing cents (`$185.50` $\to$ `18550`). The load helpers automatically divide by `100.0` when reading into Pandas.

### 3. `stock_financials` (Daily Fundamental Snapshots)
Stores 53 fundamental indicators per snapshot date.

```sql
CREATE TABLE stock_financials (
    id                      INTEGER PRIMARY KEY AUTOINCREMENT,
    stock_id                INTEGER NOT NULL,
    snapshot_date           TEXT    NOT NULL,   -- YYYY-MM-DD
    market_cap              REAL,
    enterprise_value        REAL,
    trailing_pe             REAL,
    forward_pe              REAL,
    peg_ratio               REAL,
    price_to_book           REAL,
    profit_margins          REAL,
    return_on_equity        REAL,
    revenue_growth          REAL,
    debt_to_equity          REAL,
    recommendation_key      TEXT,
    target_mean_price       REAL,
    -- ... total 53 metrics
    FOREIGN KEY (stock_id) REFERENCES stock(ID),
    UNIQUE (stock_id, snapshot_date)
);
```

### 4. `executed_orders` (Trade Ledger)
Stores recorded trade executions for portfolio and P&L tracking.

```sql
CREATE TABLE executed_orders (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    stock_id      INTEGER NOT NULL,
    ticker        TEXT    NOT NULL,
    side          TEXT    NOT NULL CHECK(side IN ('BUY', 'SELL')),
    executed_at   TEXT    NOT NULL,   -- UTC ISO-8601 string
    quantity      REAL    NOT NULL,   -- Shares (fractional shares allowed)
    price_cents   INTEGER NOT NULL,   -- Execution price in integer cents
    fee_cents     INTEGER NOT NULL DEFAULT 0,  -- Brokerage commission in integer cents
    notes         TEXT,
    FOREIGN KEY (stock_id) REFERENCES stock(ID)
);
```

---

## ⚡ Core Design Principles

### 1. Incremental Ingestion Strategy
Yahoo Finance imposes rate limits and bandwidth overhead. `price_data.py` inspects the maximum timestamp stored per stock:
```sql
SELECT MAX(time) FROM price_data WHERE stock_id = ?
```
If a timestamp exists, it fetches only new data from that date forward. The composite primary key `(stock_id, time)` combined with `INSERT OR IGNORE` ensures that re-running updates never inserts duplicate candles.

### 2. Multi-Algorithm Continuous Normalisation
Instead of voting with discrete labels (which creates deadlocks when models disagree), MacroScope maps each algorithm's raw output to a continuous score space in $[-1.0, +1.0]$:
- Continuous score allows weighting based on the user's trading horizon (`short`, `mid`, `long`).
- When an algorithm fails (e.g., insufficient data for ARIMA-GARCH), the pipeline dynamically renormalises the remaining active weights so the sum always equals `1.0`.

### 3. Self-Funding Capital Recycling (Zero-Budget Mode)
In institutional portfolio management, rebalancing often operates under a fixed or zero-cash mandate. When `budget = 0.0`:
1. The engine checks `pnl_by_ticker()` to find open positions on `SELL` signals.
2. It executes all `SELL` orders first (liquidating 50% of the position by default).
3. It sums the net cash proceeds (`proceeds = quantity * price - fee`) into `freed_funds`.
4. It divides `freed_funds` equally among all `BUY` candidates and executes purchases.
5. If no positions were sold, no new buys are executed.

### 4. FIFO Cost-Basis Matching
When computing realised returns in [`src/trades.py`](file:///Users/adamfilinger/FredProject/src/trades.py):
- The algorithm processes each ticker's order stream chronologically.
- A SELL order is matched against the oldest open BUY lot (First-In, First-Out).
- If a BUY lot is partially sold, its remaining quantity stays open for subsequent sells.
- Realised P&L is calculated as:
  $$\text{Realised P\&L} = (\text{Sell Price} - \text{Buy Cost}) \times \text{Matched Qty} - \text{Fees}$$
- Unrealised P&L marks remaining open quantities against the latest market price.
