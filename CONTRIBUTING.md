# Contributing to MacroScope

Thank you for your interest in contributing to **MacroScope**! This document provides guidelines and instructions for submitting contributions to this codebase.

---

## 🛠️ Development Setup

1. **Clone the repository**:
   ```bash
   git clone https://github.com/adam-filinger/FredProject.git
   cd FredProject
   ```

2. **Set up a Python 3.10+ virtual environment**:
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate  # On Windows: .venv\Scripts\activate
   ```

3. **Install dependencies**:
   ```bash
   pip install --upgrade pip
   pip install -r requirements.txt
   ```

4. **Verify the test suite**:
   ```bash
   python -m unittest tests/test_execution.py tests/test_trades.py
   ```

---

## 🌿 Branching & Git Workflow

- **`main`**: Protected branch representing stable, tested code.
- **`dev`**: Active integration branch for upcoming releases.
- **Feature Branches**: Branch off `dev` (or `main`) using descriptive branch naming:
  - `feat/feature-name` for new algorithms or modules.
  - `fix/bug-description` for bug fixes.
  - `docs/doc-updates` for documentation enhancements.
  - `refactor/component-name` for code refactoring.

### Commit Messages

We adhere to the [Conventional Commits](https://www.conventionalcommits.org/) standard:

```text
<type>(<scope>): <short description>

[optional body explaining rationale]
```

**Types**:
- `feat`: A new feature or algorithm (e.g., `feat(execution): add zero-budget rebalancing mode`).
- `fix`: A bug fix (e.g., `fix(price_data): handle missing tz in timestamps`).
- `docs`: Documentation updates (e.g., `docs(api): document signal_ensemble parameters`).
- `refactor`: Code restructuring without behavioral changes (e.g., `refactor(trades): optimise FIFO lot matching`).
- `test`: Adding or updating test cases (e.g., `test(execution): add zero-holding test case`).

---

## 📐 Coding Standards & Guidelines

### 1. Python Style & Conventions
- Follow **PEP 8** style guidelines.
- Use **Type Hints** (`typing` / built-in generics) across all public functions and class methods.
- Document modules, classes, and public functions with clear docstrings (NumPy or Google docstring format).
- Avoid wildcard imports (`from module import *`). Use explicit imports.

### 2. Database Conventions (`src/db.py`)
- **Always** acquire database connections via `db.get_conn()`. Never use `sqlite3.connect()` directly in feature modules.
- **Idempotency**: Use `INSERT OR IGNORE` or unique composite keys (`stock_id, time` / `stock_id, snapshot_date`) to ensure repeated script runs do not duplicate data.
- **Integer Cents**: All monetary price values in SQLite must be stored as integer cents (`price * 100`) to avoid floating-point inaccuracies. Divide by 100 when returning user-facing floats.

### 3. Path Handling
- Ensure modules can run both as scripts and when imported from subdirectories/notebooks by using:
  ```python
  import os, sys
  _SRC = os.path.dirname(os.path.abspath(__file__))
  if _SRC not in sys.path:
      sys.path.insert(0, _SRC)
  ```

### 4. Adding a New Quantitative Algorithm
When implementing a new algorithm in `src/quant.py`:
1. Implement it as a self-contained class with a `.run()` method accepting Pandas Series or DataFrames.
2. Return a dictionary with at minimum `'signal'` (values in `[-1, 0, +1]`), raw indicators, and metadata.
3. If integrating into `src/signal_ensemble.py`:
   - Register the algo in `ALGO_NAMES`.
   - Add a normaliser in `_NORMALISERS` mapping outputs to continuous scores in `[-1.0, +1.0]`.
   - Add default weights in each `HorizonProfile` (`short`, `mid`, `long`).

---

## 🧪 Testing Guidelines

- All new features and bug fixes must include unit tests under `tests/`.
- Test files must follow the `test_<module>.py` naming convention.
- **Database isolation**: Tests that interact with the database must use `tempfile.NamedTemporaryFile` in `setUp()` and point `db.DB_FILE` to the temporary file, restoring the original in `tearDown()`.
- Ensure tests pass locally before opening a Pull Request:
  ```bash
  python -m unittest tests/test_execution.py tests/test_trades.py
  ```

---

## 🚀 Pull Request Checklist

Before submitting a Pull Request, please ensure:
- [ ] Code follows PEP 8 standards and includes type hints.
- [ ] All new functions and public APIs are documented.
- [ ] Existing tests pass, and new tests are added covering the changes.
- [ ] Documentation (`README.md`, `docs/API_REFERENCE.md`, `docs/ARCHITECTURE.md`) is updated if public APIs or DB schemas changed.
- [ ] `docs/CHANGELOG.md` is updated under the `[Unreleased]` section.
