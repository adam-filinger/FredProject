# MacroScope 📈

[![Python Version](https://img.shields.io/badge/python-3.10%20%7C%203.14-blue.svg)](https://www.python.org/)
[![Database](https://img.shields.io/badge/database-SQLite-blue.svg)](https://www.sqlite.org/)
[![License](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Tests](https://img.shields.io/badge/tests-7%20passed-success.svg)](tests/)

**MacroScope** is a modular, production-ready quantitative stock research, multi-algorithm signal generation, and automated trade execution pipeline in Python.

It ingests market data from Yahoo Finance into a local SQLite database, computes signals from a weighted multi-model ensemble (Momentum, Breakout, Mean-Reversion, Econometric ARIMA-GARCH, and Machine Learning Random Forest), executes orders in both external-budget and self-funding zero-budget modes, and tracks portfolio P&L using FIFO accounting.

---

## 🚀 Key Features

- **🌐 Global Watchlist Management**: Track equities across global exchanges (US, London Stock Exchange `.L`, Euronext `.AS`, ETFs) with automatic company metadata and currency ingestion.
- **⚡ Incremental Data Ingestion**: Intelligently fetches only missing hourly price candles (`MAX(time)`) and stores prices in integer cents (`price * 100`) to completely eliminate floating-point rounding errors.
- **📊 Daily Fundamental Snapshots**: Captures 53 fundamental health, valuation, and balance-sheet metrics from Yahoo Finance per stock, automatically deduplicating daily snapshots.
- **🧠 Multi-Algorithm Signal Ensemble**:
  - **Dual EMA Crossover (`DualEMACrossover`)**: Trend-following momentum.
  - **Donchian Breakout (`DonchianBreakout`)**: Volatility channel expansion.
  - **Bollinger Bands (`BollingerBands`)**: Statistical mean-reversion ($\pm 2\sigma$).
  - **ARIMA-GARCH (`ARIMAGARCHModel`)**: Econometric conditional mean and volatility clustering.
  - **Random Forest (`RandomForestSignal`)**: Machine learning classifier trained on technical OHLCV features.
  - Continuous $[-1.0, +1.0]$ score normalisation with horizon weighting (`short`, `mid`, `long`).
- **💰 Zero-Budget / Self-Funding Trade Execution**:
  - Liquidates open positions on `SELL` signals first (default 50%).
  - Pools cash proceeds into `freed_funds`.
  - Reallocates freed cash equally across `BUY` candidates with zero net capital injection.
  - Also supports fixed external cash budgets (`BUDGET > 0`).
- **📖 FIFO Trade Ledger & P&L**:
  - Records executions in SQLite `executed_orders` table.
  - Matches lots using First-In, First-Out (FIFO) cost-basis accounting.
  - Computes realised gains/losses, unrealised mark-to-market valuations, and percentual returns.
- **🖥️ Dual Interfaces**: Run unattended via CLI pipeline (`src/integration.py`) or interactively inspect models in Jupyter (`yfin.ipynb`).

---

## 📐 Architecture Overview

```
                        Yahoo Finance API (yfinance)
                                     │
                 ┌───────────────────┴───────────────────┐
                 ▼                                       ▼
        Hourly Prices (1h OHLCV)              Daily Fundamentals (.info)
                 │                                       │
                 ▼                                       ▼
       price_data.update_all()                 financials.update_all()
                 │                                       │
                 └───────────────────┬───────────────────┘
                                     ▼
                          SQLite (macroscope.db)
                     ┌───────────────┴───────────────┐
                     ▼                               ▼
                 stock / price_data         stock_financials
                     │                               │
                     └───────────────┬───────────────┘
                                     ▼
                    signal_ensemble.EnsembleSignalPipeline
                                     │
         ┌───────────────┬───────────┼───────────┬───────────────┐
         ▼               ▼           ▼           ▼               ▼
      Dual EMA       Donchian    Bollinger   ARIMA-GARCH   Random Forest
      (Trend)       (Breakout)  (Reversion) (Econometric)      (ML)
         │               │           │           │               │
         └───────────────┴───────────┼───────────┴───────────────┘
                                     ▼
                      Weighted Normalised Aggregation
                                     ▼
                        Composite Signal (BUY/HOLD/SELL)
                                     │
                 ┌───────────────────┴───────────────────┐
                 ▼                                       ▼
       output.print_report()                  execution.execute_trades()
         (Terminal Dashboard)                (Zero-Budget / Self-Funding)
                                                         │
                                                         ▼
                                                executed_orders table
                                                         │
                                                         ▼
                                                trades.pnl_all()
                                                 (FIFO P&L Ledger)
```

---

## ⚡ Quick Start

### 1. Prerequisites & Virtual Environment

MacroScope requires **Python 3.10+** (tested up to Python 3.14).

```bash
# Clone repository
git clone https://github.com/adam-filinger/FredProject.git
cd FredProject

# Create and activate virtual environment
python3 -m venv .venv
source .venv/bin/activate  # On Windows: .venv\Scripts\activate

# Install dependencies
pip install -r requirements.txt
```

### 2. Run the Full Pipeline

Execute the end-to-end pipeline (database initialisation, data download, ensemble signal generation, and formatted console report):

```bash
python src/integration.py
```

### 3. Interactive Prototyping

Open and run the self-contained analysis notebook in Jupyter or your IDE:

```bash
jupyter lab yfin.ipynb
# or
jupyter notebook yfin.ipynb
```

---

## 📁 Project Directory Structure

```text
FredProject/
├── macroscope.db               # SQLite database (persistent storage)
├── pyproject.toml              # Project packaging & metadata (PEP 518/621)
├── requirements.txt            # Dependency manifest
├── README.md                   # Project overview & quickstart (this file)
├── CONTRIBUTING.md             # Developer guidelines & contribution standards
├── yfin.ipynb                  # Prototyping and exploration notebook
│
├── src/                        # Modular pipeline source code
│   ├── db.py                   # Shared SQLite DB connection & schema initialisation
│   ├── watchlist.py            # Watchlist CRUD operations & metadata fetcher
│   ├── price_data.py           # Incremental hourly candle downloader & loader
│   ├── financials.py           # Daily fundamental snapshot downloader & loader
│   ├── quant.py                # Mathematical quantitative models & algorithms
│   ├── signal_ensemble.py      # Multi-algorithm weighted ensemble pipeline
│   ├── output.py               # ASCII dashboard formatter with score bars
│   ├── integration.py          # Orchestrator running end-to-end scheduled jobs
│   ├── trades.py               # Executed orders ledger & FIFO P&L calculator
│   └── execution.py            # Order executor (zero-budget & fixed-budget)
│
├── tests/                      # Automated test suite
│   ├── test_execution.py       # Unit tests for order execution logic
│   └── test_trades.py          # Unit tests for FIFO lot matching & P&L
│
└── docs/                       # Comprehensive documentation
    ├── index.md                # Documentation portal & sitemap
    ├── QUICKSTART.md           # Step-by-step developer onboarding
    ├── ARCHITECTURE.md         # Deep-dive system architecture & data flow
    ├── API_REFERENCE.md        # Complete function signatures & public API reference
    ├── TECHNICAL.md            # Technical specifications & edge cases
    ├── THEORETICAL.md          # Quantitative formulas & mathematical models
    └── CHANGELOG.md            # Version release notes & history
```

---

## 🧪 Running Tests

MacroScope uses Python's standard `unittest` framework with isolated temporary databases for test executions:

```bash
# Run test suite
python -m unittest tests/test_execution.py tests/test_trades.py
```

---

## 📚 Documentation Index

For detailed guides, please refer to the documentation suite in [docs/](file:///Users/adamfilinger/FredProject/docs):

- **[docs/index.md](file:///Users/adamfilinger/FredProject/docs/index.md)**: Documentation portal.
- **[docs/QUICKSTART.md](file:///Users/adamfilinger/FredProject/docs/QUICKSTART.md)**: Developer setup, common CLI commands, and usage patterns.
- **[docs/ARCHITECTURE.md](file:///Users/adamfilinger/FredProject/docs/ARCHITECTURE.md)**: System design, DB schema, and data conventions.
- **[docs/API_REFERENCE.md](file:///Users/adamfilinger/FredProject/docs/API_REFERENCE.md)**: Complete public API reference for all `src/` modules.
- **[docs/TECHNICAL.md](file:///Users/adamfilinger/FredProject/docs/TECHNICAL.md)**: Module specifications and database migration rules.
- **[docs/THEORETICAL.md](file:///Users/adamfilinger/FredProject/docs/THEORETICAL.md)**: Quantitative financial theory, mathematical formulas, and proof sketches.
- **[docs/CHANGELOG.md](file:///Users/adamfilinger/FredProject/docs/CHANGELOG.md)**: Release milestones and changelog.
- **[CONTRIBUTING.md](file:///Users/adamfilinger/FredProject/CONTRIBUTING.md)**: Code style, PR guidelines, and development workflow.

---

## 📄 License

This project is licensed under the MIT License — see the [LICENSE](LICENSE) file for details.
