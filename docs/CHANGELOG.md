# Changelog 📝

All notable changes to the **MacroScope** project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

---

## [Unreleased]

### Added
- **Daily Historical P&L Engine (`daily_pnl_history`)**: Implemented daily historical mark-to-market P&L calculation in `src/trades.py`:
  - Each row represents one day in historical portfolio or single-stock P&L.
  - References daily closing prices from `price_data`.
  - Flexible lookback horizon parameters (`horizon='30d'`, `'90d'`, `'short'`, `'mid'`, `'long'`, `days=N`, `start_date`, `end_date`).
  - Day-over-day P&L tracking (`daily_pnl`), Modified Dietz daily percentage returns (`daily_return_pct`), cumulative total returns (`total_pnl_pct`), and position counts.
  - Console report generator: `print_daily_pnl_report()`.
  - Notebook integration in `yfin.ipynb` Part 9.

### Planned
- Real-time websocket price ingestion and streaming signals.
- Automated stop-loss and trailing take-profit order execution.
- Web dashboard interface for visualising ensemble confidence distributions.

---

## [0.2.0] - 2026-10-28

### Added
- **Standard Documentation Suite**: Added comprehensive developer documentation:
  - `README.md`: Modernized project overview, architecture diagram, and quickstart.
  - `CONTRIBUTING.md`: Contribution standards, Git workflow, PEP 8 guidelines, and PR checklist.
  - `docs/index.md`: Central documentation portal and navigation index.
  - `docs/QUICKSTART.md`: Step-by-step developer onboarding and common CLI usage patterns.
  - `docs/ARCHITECTURE.md`: Deep-dive architectural blueprints, data flow diagrams, and SQLite schema contracts.
  - `docs/API_REFERENCE.md`: Complete public API documentation for all `src/` modules.
  - `docs/CHANGELOG.md`: Release notes and milestone history.
- **Multi-Algorithm Signal Ensemble Notebook Integration**: Updated `yfin.ipynb` Part 5 to run the 5-model ensemble (`signal_ensemble.EnsembleSignalPipeline`), displaying score bars, per-model breakdowns, and fundamental metric overlays.
- **Zero-Budget / Self-Funding Trade Execution**:
  - Implemented `execution.execute_trades(budget=0.0)` in `src/execution.py`.
  - Added self-funding rebalancing logic: liquidates open positions for `SELL` signals first, aggregates proceeds into `freed_funds`, and redistributes capital across `BUY` candidates.
  - Rewrote `yfin.ipynb` Part 7 to count signals, inspect active open positions, and execute zero-budget rebalancing.
- **Unit Test Coverage**:
  - Added `tests/test_execution.py` testing zero-budget rebalancing, positive budget allocation, and zero-position edge cases.
  - Added `tests/test_trades.py` testing FIFO lot matching, partial lot sales, and percentual P&L calculations.

### Changed
- Defaulted `budget` parameter in `execution.execute_trades()` to `0.0` (zero-budget mode).
- Cleaned up trailing scratch cells in `yfin.ipynb`.
- Updated `pyproject.toml` and `requirements.txt` to include `yfinance>=0.2.30`.

---

## [0.1.5] - 2026-10-16

### Added
- **Percentual P&L Calculation**: Added percentage return calculations to `src/trades.py` (`pnl_all()` and `print_pnl_report()`).
- Added mark-to-market valuations comparing current market prices against FIFO open cost basis.

---

## [0.1.0] - 2026-10-03

### Added
- **Modular MacroScope Pipeline**:
  - `src/db.py`: Shared SQLite database layer with `init_all_tables()`.
  - `src/watchlist.py`: Dynamic watchlist registry with yfinance metadata resolution.
  - `src/price_data.py`: Incremental hourly candle downloader with integer-cents storage.
  - `src/financials.py`: Daily fundamental snapshot downloader capturing 53 metrics.
  - `src/quant.py`: Implemented 6 core quantitative algorithms (Dual EMA, Donchian, Bollinger, ARIMA-GARCH, Random Forest, Pairs Trading).
  - `src/signal_ensemble.py`: Continuous score normalisation in $[-1.0, +1.0]$ with multi-horizon weighting (`short`, `mid`, `long`).
  - `src/output.py`: Terminal report generator with ASCII score bars.
  - `src/integration.py`: End-to-end pipeline orchestrator.
  - `src/trades.py`: Order ledger and FIFO cost-basis matcher.
- **Interactive Prototyping**: Created `yfin.ipynb` exploring the modular workflow.

---

## [0.0.1] - 2026-09-15

### Added
- Initial macroeconomic visualization prototype utilizing FRED API and Streamlit (archived to `src/_old/`).
