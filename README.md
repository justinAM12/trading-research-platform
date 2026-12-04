# Trading Research Platform — Public Portfolio Demo

A reproducible **Python data engineering and exploratory analytics project** for journaled trading strategies, built using pandas, NumPy, Streamlit and unittest. The dashboard shown by this repository uses **100% synthetic data**. No proprietary trading history, broker account data, personal tickets or private strategy results are shipped.

> **Important:** This is a research software demonstration, not a predictive trading model or an automated trading system. The synthetic returns and stats are intentionally fictional, and no statistical edge or future performance is claimed.

## Quick start

Python 3.11+ is recommended. From a terminal in this repository:

**Windows / PowerShell**

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r .\requirements.txt
.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_*.py" -v
.\.venv\Scripts\python.exe -m streamlit run .\app.py
```

**macOS / Linux**

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m unittest discover -s tests -p 'test_*.py' -v
.venv/bin/python -m streamlit run app.py
```

The app reads only `demo_data/`. All plots and tables are labeled synthetic. It **does not accept private uploads or write to a trading account**.

## What this project demonstrates

- **Data modelling:** Distinguishes a journaled strategy setup from a broker execution ticket, pyramids and re-entries.
- **Validation:** Enforces stable setup IDs, schema requirements and one-to-one enrichment joins, with unknown classifications preserved.
- **Analytics:** Setup-level returns, expectancy descriptions, drawdowns, instrument and weekday comparisons, and original ATR/PATR journal labels.
- **Research controls:** Studies only decision-time information in historical grouping; excludes post-entry labels from pre-entry predictors.
- **Risk diagnostics:** Retrospective, independent and block-bootstrap losing-month comparisons with a strict pre-month data cutoff.
- **Reproducibility:** Deterministic synthetic data generation, source checksums, regression tests and documented limitations.
- **Software architecture:** Pure analytical functions are decoupled from the Streamlit interface.

## Demo data

The source code generates fictitious journal and context observations using a fixed seed. The committed fixtures were generated using:

```powershell
.\.venv\Scripts\python.exe .\make_demo_data.py
```

This **overwrites only `demo_data/`**. It does not read or modify any private source. You can also run `make_demo_data.py --seed 5 --records 400` to inspect robustness on a different synthetic dataset. The two generated CSVs are joined by `excel_row`, preserving context provenance.

## Architecture

```mermaid
flowchart TD
    A[Synthetic journal CSV] --> C[Schema and stable-ID validation]
    B[Synthetic contextual labels CSV] --> C
    C --> D[One-to-one validated enrichment]
    D --> E[Core original strategy setups]
    D --> F[Full population audit: pyramids / re-entries / non-core]
    E --> G[Descriptive research and summaries]
    E --> H[Pre-month-only robustness simulation]
    F --> I[Quality monitoring]
    G --> J[Read-only Streamlit demo]
    H --> J
    I --> J
```

See [architecture](docs/architecture.md), [data dictionary](docs/data_dictionary.md), and [portfolio walkthrough](docs/portfolio_walkthrough.md).

## Repository layout

```text
app.py                         Streamlit synthetic-only portfolio dashboard
platform_v1.py                 Pure journal schema, core selection, analytics, source QA
deep_dives_v12.py              Pair, weekday, period, population and cohort research
robustness_v11.py              Pre-month-only retrospective resampling
journal_refresh_v13.py         Source for safe, transactional local journal refresh engine
make_demo_data.py              Fully synthetic data generator
demo_data/data/processed/       Generated fake data + SHA-256 manifest
tests/                          Regression and synthetic data integrity tests
docs/                           Architecture, data contract and demonstration guide
```

**The private research app is larger than this public demo.** In particular, manually verified execution matching and high-resolution market execution backtesting are not claimed as delivered features. The private project also contains historical market-study snapshots, which are not included in this public sample.

## Engineering notes and caveats

Journal-level cumulative R is **not** a broker account equity curve, and separately filled tickets are not automatically independent strategy opportunities. Bootstrap results are conditional on the input data and assumptions, not future-loss probabilities or p-values. A properly engineered market backtester would additionally require high-resolution price data, realistic bid/ask spreads, execution-cost assumptions, and held-out periods.

## License and use

No open-source license has been selected for this prototype. Before making a public repository, choose a license appropriate to whether the project will remain proprietary or become a commercial product. Never upload actual journal files or broker exports without deliberate anonymisation and permission.
