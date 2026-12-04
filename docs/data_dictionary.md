# Synthetic demonstration data contract

Input files under `demo_data/data/processed/` were generated entirely by `make_demo_data.py` and are not real trading records.

## all_imported_trades.csv

| Field | Meaning |
|---|---|
| `excel_row` | Stable journal setup identifier, unique across every imported row |
| `date` | Date of original journal record (not an execution timestamp) |
| `pair` / `side` | Human readable instrument and long (`L`) / short (`S`) |
| `primary_setup` | `1T`, `2T`, `3T` or `LLPBC`; latter is its own primary setup |
| `raw_setup` | Original-like illustrative label, including possible refinements |
| `llpb_refinement` | Separate refinement, not a primary setup |
| `trade_role` | `ORIGINAL_OR_UNMARKED`, `PYRAMID` or `REENTRY` |
| `r_flag` | Whether the row is marked part of core strategy (`Y`/`N`) |
| `included_in_main_analysis` | Boolean decision from synthetic dataset creator |
| `realised_r` | Fabricated realised R; not account-level money |
| `premise_outcome` | Illustrative `W` or `L`, separate from realised R sign |
| `atr_or_fib` | Original journal classification as text; **not** reconstructed market indicator values |

## journal_context_14.csv

| Field | Meaning |
|---|---|
| `excel_row` | Foreign key to journal record |
| `source_date`, `source_pair`, `source_side` | Redundant source keys verified at merge time |
| `trigger_closed_through` | Illustrative label known at or before a trading decision |
| `trend_direction`, `with_trend` | Illustrative optional labels, possibly missing |
| `atr_reset`, `onside_after_5hc` | Post-entry fields; **never** treated as pre-entry predictors |
| `context_status` | `MATCHED` indicates a validated synthetic context source |

No real account IDs, ticket IDs, timestamps, monetary holdings or quote feeds are included.
