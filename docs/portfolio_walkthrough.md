# Five-minute engineering portfolio walkthrough

1. **Problem (30 seconds):** A strategy journal, broker execution history and market data represent different units of observation and can be easily miscounted.
2. **Architecture (60 seconds):** Show the README diagram, source schemas, and `platform_v1.prepare` enforcing unique setup IDs and validated context merges.
3. **Dashboard (90 seconds):** Show Overview, the instrument/weekday breakdowns and Data Quality, noting all figures are synthetic.
4. **Research trust (60 seconds):** Show the independent-vs-block resampling controls and explain strict pre-month cutoff and why resampling is not a probability forecast.
5. **Testing (60 seconds):** Run `python -m unittest discover -s tests -p 'test_*.py' -v`; explain regression tests against duplicate IDs, sample sizes and look-ahead leakage.
6. **Roadmap (30 seconds):** Explain approved ticket IDs, incremental broker matching, chronological evaluation, privacy controls and eventual market-pattern analysis.

**Honest interview phrasing:** "I designed the research data model and built a tested analysis dashboard using pandas, NumPy and Streamlit. This public demonstration uses deterministic synthetic data; private market studies and trading results are intentionally excluded." Don't claim the model predicts future returns or is a broker-connected product.
