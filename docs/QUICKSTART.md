# Quickstart Guide 🚀

This guide walks you through setting up **MacroScope**, executing the pipeline, running quantitative models, and trading autonomously.

---

## 📋 System Requirements

- **Python**: 3.10 or higher (compatible up to 3.14).
- **SQLite**: Built into standard Python.
- **Git**: For version control.
- **Internet Access**: Required to download prices and fundamental data from Yahoo Finance.

---

## 🛠️ Installation & Setup

### 1. Clone the Repository
```bash
git clone https://github.com/adam-filinger/FredProject.git
cd FredProject
```

### 2. Configure Virtual Environment
```bash
# Create virtual environment
python3 -m venv .venv

# Activate virtual environment
# On macOS / Linux:
source .venv/bin/activate

# On Windows (cmd.exe):
.venv\Scripts\activate.bat

# On Windows (PowerShell):
.venv\Scripts\Activate.ps1
```

### 3. Install Python Dependencies
```bash
pip install --upgrade pip
pip install -r requirements.txt
```

### 4. Verify Installation
Ensure that the tests pass cleanly:
```bash
python -m unittest tests/test_execution.py tests/test_trades.py
```

---

## ⚡ Running MacroScope

### Option A: Complete Automated Pipeline (CLI)

The orchestrator [`src/integration.py`](file:///Users/adamfilinger/FredProject/src/integration.py) runs all 5 pipeline stages sequentially:

```bash
# Full end-to-end update with default "mid" trading horizon
python src/integration.py
```

#### Common CLI Execution Flags

You can customize the pipeline behavior in Python scripts or interactive sessions:

```python
import sys; sys.path.insert(0, "src")
import integration

# 1. Full run with swing-trading horizon (hourly bars, 730d lookback)
integration.update_all(horizon="short")

# 2. Run signals and report only (skip downloading prices to save bandwidth)
integration.update_all(skip_prices=True)

# 3. Skip downloading fundamentals
integration.update_all(skip_financials=True)

# 4. Long-term investment horizon (daily bars, 10y lookback)
integration.update_all(horizon="long")
```

---

### Option B: Interactive Prototyping (Jupyter Notebook)

Launch the self-contained analysis notebook [`yfin.ipynb`](file:///Users/adamfilinger/FredProject/yfin.ipynb):

```bash
jupyter lab yfin.ipynb
```

The notebook guides you through 8 interactive sections:
1. **Watchlist Management**: Add and inspect global tickers.
2. **Download Hourly Prices**: Execute incremental price sync.
3. **Inspect Stored Data**: Run SQL queries against the local SQLite database.
4. **Financial Fundamentals**: Download and pivot 53 fundamental metrics.
5. **Multi-Algorithm Signal Ensemble**: Compute and display individual and composite scores.
6. **Full Automated Pipeline**: Run the orchestrator.
7. **Execute Trades**: Run the zero-budget self-funding order execution engine.
8. **Trade Ledger & FIFO P&L**: Review portfolio positions, realised profits, and unrealised returns.

---

## 💡 Common Developer Workflows

### 1. Adding a New Stock to Watchlist
```python
import sys; sys.path.insert(0, "src")
import watchlist

# Add stock (metadata and currency are fetched automatically via yfinance)
watchlist.add("NVDA")

# Verify watchlist
print(watchlist.get_all())
```

### 2. Computing Ensemble Signals for a Single Stock
```python
import sys; sys.path.insert(0, "src")
import signal_ensemble

pipeline = signal_ensemble.EnsembleSignalPipeline(horizon="mid")
result = pipeline.analyse_stock("AAPL")

print(f"Signal: {result['signal']} ({result['composite_score']:+.2f})")
print(f"Algorithm Scores: {result['algo_scores']}")
```

### 3. Executing Self-Funding (Zero-Budget) Trades
```python
import sys; sys.path.insert(0, "src")
import execution

# Budget=0: sells 50% of positions with SELL signals first,
# then redistributes freed cash proceeds equally across BUY signals.
summary = execution.execute_trades(budget=0.0)
print(f"Freed Cash: ${summary['freed_funds']:,.2f}")
```

### 4. Inspecting Portfolio P&L
```python
import sys; sys.path.insert(0, "src")
import trades

# Formatted console breakdown
trades.print_pnl_report()

# Return complete DataFrame with realised and mark-to-market P&L
df = trades.pnl_all()
print(df)
```

---

## 🔍 Next Steps
- Dive into the system blueprints: **[docs/ARCHITECTURE.md](file:///Users/adamfilinger/FredProject/docs/ARCHITECTURE.md)**.
- Explore the public Python APIs: **[docs/API_REFERENCE.md](file:///Users/adamfilinger/FredProject/docs/API_REFERENCE.md)**.
- Review mathematical models: **[docs/THEORETICAL.md](file:///Users/adamfilinger/FredProject/docs/THEORETICAL.md)**.
