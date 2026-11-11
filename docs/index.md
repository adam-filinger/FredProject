# MacroScope Documentation Portal 📚

Welcome to the documentation for **MacroScope**, a quantitative stock analysis, multi-algorithm signal generation, and automated trade execution pipeline.

---

## 🗺️ Documentation Sitemap

### Core Documentation
- **[QUICKSTART.md](file:///Users/adamfilinger/FredProject/docs/QUICKSTART.md)**: Getting started guide, environment setup, CLI commands, and usage patterns.
- **[ARCHITECTURE.md](file:///Users/adamfilinger/FredProject/docs/ARCHITECTURE.md)**: Architectural blueprints, data flow diagrams, database schemas, and key design decisions.
- **[API_REFERENCE.md](file:///Users/adamfilinger/FredProject/docs/API_REFERENCE.md)**: Comprehensive reference documentation for all public functions and classes in `src/`.
- **[CHANGELOG.md](file:///Users/adamfilinger/FredProject/docs/CHANGELOG.md)**: Full version history, milestone releases, and planned features.

### Deep-Dive Quantitative Specifications
- **[TECHNICAL.md](file:///Users/adamfilinger/FredProject/docs/TECHNICAL.md)**: Low-level technical specifications, schema migrations, and module contracts.
- **[THEORETICAL.md](file:///Users/adamfilinger/FredProject/docs/THEORETICAL.md)**: Financial theory, mathematical formulations, derivations, and trading strategies.

### Project Resources
- **[README.md](file:///Users/adamfilinger/FredProject/README.md)**: Project overview, highlights, and quick intro.
- **[CONTRIBUTING.md](file:///Users/adamfilinger/FredProject/CONTRIBUTING.md)**: Contribution guidelines, Git workflows, and coding standards.

---

## 🏗️ System At A Glance

```text
┌─────────────────┐       ┌─────────────────┐       ┌──────────────────┐
│ Market Ingestion│ ────> │ Quantitative ML │ ────> │ Automated Orders │
│ price_data.py   │       │ signal_ensemble │       │ execution.py     │
│ financials.py   │       │ quant.py        │       │ trades.py (FIFO) │
└─────────────────┘       └─────────────────┘       └──────────────────┘
         │                         │                         │
         └─────────────────────────┼─────────────────────────┘
                                   ▼
                       SQLite Storage (macroscope.db)
```

---

## 💡 Quick Navigation by Role

- **Quantitative Researchers**: Start with [THEORETICAL.md](file:///Users/adamfilinger/FredProject/docs/THEORETICAL.md) to review model math, then look at [API_REFERENCE.md](file:///Users/adamfilinger/FredProject/docs/API_REFERENCE.md#quantpy--mathematical-models) to implement or tune strategies.
- **Software Engineers**: Read [ARCHITECTURE.md](file:///Users/adamfilinger/FredProject/docs/ARCHITECTURE.md) and [TECHNICAL.md](file:///Users/adamfilinger/FredProject/docs/TECHNICAL.md) to understand database contracts, concurrency, and pipeline orchestration.
- **New Developers**: Follow [QUICKSTART.md](file:///Users/adamfilinger/FredProject/docs/QUICKSTART.md) to get the environment and test suite running in 2 minutes.
