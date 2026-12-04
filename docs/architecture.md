# System architecture and boundaries

## Pipeline

1. **Source:** `make_demo_data.py` generates exactly reproducible fabricated data and a hash manifest. A private version of the software uses real Excel journal exports, but real records are not included here.
2. **Validation:** `platform_v1.prepare` validates schema, setup IDs, core population, date and numeric R. Duplicate stable setup IDs are rejected. Context labels are joined one-to-one and accepted only where date, instrument and direction agree with the journal.
3. **Observation unit:** One original journaled setup. Additional positions (pyramids/re-entries) remain in a separate population and aren't silently added to core opportunity statistics.
4. **Analysis:** Pure functions calculate metrics, groupings, chronological cumulative R and per-setup drawdown. Missing context remains `Unknown`.
5. **Robustness:** `robustness_v11.analyze_month` selects a month and resamples **only earlier** journal outcomes. Independent and short-block simulations are diagnostic sensitivity analyses, not predictive models.
6. **UI:** `app.py` is a read-only Streamlit presentation layer. Chart images and summaries are synthetic. The public demo has no trading/broker/API connection.

## Why separate strategy setups and executions?

A single planned strategy setup may be filled by multiple tickets (e.g. two 0.5-risk positions). A different broker ticket may be unrelated to the strategy. The key schema therefore tracks one setup observation independently from the number of tickets. Public sample data contains no real ticket identifiers.

## Temporal leakage safeguards

- No post-entry `ATR reset`, `five H1 candle outcome` or realized profit is used as a predictor of pre-entry opportunities.
- Robustness compares the selected month with outcomes recorded **strictly earlier** than that month.
- Monthly performance comparisons are retrospective, not causal inference.
- Detailed historical ATR20/approach and candle reconstruction are not part of this synthetic demo.

## Updater source versus demo application

The repository includes `journal_refresh_v13.py` to document a tested append-only local refresh design: preview, checks for stale workbooks and duplicate tickets, backup then apply. The synthetic-only Streamlit public demo does **not** expose this file-writing functionality. The full private application has a separate update screen. Do not deploy an uploader to a shared public host without authentication, isolation and retention controls.

## Later engineering backlog

- Explicit broker-ticket ingestion and one-to-many setup reconciliation with human review.
- Versioned data schemas and migration paths.
- Broker-local timezone rules, holiday/calendar validation and disambiguation.
- Incremental market-data refresh and data provenance.
- Research against all eligible opportunities, including rejected and unfilled setups.
- Held-out chronological evaluation, realistic costs and robustness analysis.
- Systematic level detection and screenshot-assisted review, separate from execution or trade advice.
