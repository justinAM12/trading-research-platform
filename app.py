"""Public, read-only Streamlit demonstration. Uses exclusively synthetic data.

This is a separate public-safe interface. It cannot read private account files,
accept uploads or update the author's trading journal.
"""
from pathlib import Path
import json

import numpy as np
import pandas as pd
import streamlit as st

from deep_dives_v12 import pair_report, weekday_report, period_report, research_breakdown, population_frame, group_report
from platform_v1 import prepare, read_csv, metrics, equity_curve, max_drawdown, monthly_stats, group_stats, data_quality
from robustness_v11 import analyze_month, InsufficientHistory, rolling_history
from make_demo_data import create_demo

ROOT = Path(__file__).resolve().parent
BASE = ROOT / 'demo_data' / 'data' / 'processed'

st.set_page_config(page_title='Trading Research Platform | Public Demo',page_icon='📊',layout='wide')

@st.cache_data(show_spinner=False)
def get_data(journal_path:str,ctx_path:str,journal_mtime:int,ctx_mtime:int):
    return prepare(read_csv(journal_path),read_csv(ctx_path))

if not (BASE/'all_imported_trades.csv').exists():
    create_demo()

prepared=get_data(str(BASE/'all_imported_trades.csv'), str(BASE/'journal_context_14.csv'),
                  (BASE/'all_imported_trades.csv').stat().st_mtime_ns,
                  (BASE/'journal_context_14.csv').stat().st_mtime_ns)
core=prepared.core

with st.sidebar:
    st.title('Research filters')
    st.caption('Empty selection includes all categories. All records and outcomes here are fabricated.')
    chosen_setups=st.multiselect('Primary setup',sorted(core.primary_setup.unique()))
    chosen_pairs=st.multiselect('Currency pair',sorted(core.pair.unique()))
    chosen_atr=st.multiselect('Journal ATR label',sorted(core.atr_label.unique()))
    date_min,date_max=core.date.min().date(),core.date.max().date()
    start_end=st.date_input('Date range',(date_min,date_max),min_value=date_min,max_value=date_max)
    st.divider()
    st.info('SYNTHETIC DATA ONLY. This demo never connects to a trading account.')

selected=core.copy()
for col,picks in [('primary_setup',chosen_setups),('pair',chosen_pairs),('atr_label',chosen_atr)]:
    if picks:selected=selected[selected[col].isin(picks)].copy()
if isinstance(start_end,(tuple,list)) and len(start_end)==2:
    selected=selected[selected.date.dt.date.between(*start_end)].copy()

st.title('Trading Research Platform')
st.caption('Public portfolio demonstration · Data engineering · Exploratory research · Reproducibility')
st.warning('**SYNTHETIC DEMO** — every trade, return, label and date is fabricated. No real market evidence or investment recommendation.')
if selected.empty:
    st.warning('No synthetic setups remain under these filters.')
    st.stop()

panels=st.tabs(['Overview','Strategy research','Calendar & instruments','Robustness','Data quality','Engineering notes'])

with panels[0]:
    st.subheader('Strategy performance')
    result=metrics(selected)
    a,b,c,d,e=st.columns(5)
    a.metric('Core setup records',result['setups'])
    b.metric('Aggregate hypothetical R',f"{result['total_r']:+.2f}R")
    c.metric('Average hypothetical R',f"{result['mean_r']:+.3f}R")
    d.metric('Positive-R share',f"{result['positive_pct']:.1f}%")
    e.metric('Sequence drawdown',f"{max_drawdown(selected):.2f}R")
    st.caption('One original journaled setup = one observation. These are fictitious setup-level R units, not account equity.')
    curve=equity_curve(selected)
    left,right=st.columns([1.5,1])
    with left:
        st.markdown('#### Synthetic cumulative R')
        st.line_chart(curve.set_index('trade_index')[['cumulative_r']],height=280)
    with right:
        st.markdown('#### Synthetic drawdown from peak')
        st.area_chart(curve.set_index('trade_index')[['drawdown_r']],height=280)
    st.markdown('#### Monthly hypothetical performance')
    months=monthly_stats(selected)
    st.bar_chart(months.set_index('month')[['total_r']],height=230)
    st.dataframe(months.round(3),width='stretch',hide_index=True)

with panels[1]:
    st.subheader('Research by setup and recorded conditions')
    st.caption('Associations are descriptive. Changing categories here does not test a predictive trading rule.')
    left,right=st.columns(2)
    with left:
        primary=group_stats(selected,'primary_setup')
        st.markdown('#### Primary setups')
        st.dataframe(primary.round(3),hide_index=True,width='stretch')
    with right:
        st.markdown('#### Mean hypothetical R by setup')
        st.bar_chart(primary.set_index('value')[['mean_r']],height=265)
    factor=st.selectbox('Investigate another variable',['atr_label','trigger_closed_through','llpb_refinement',
                                                         'spike','with_trend','trend_direction','pair','side'])
    report=group_stats(selected,factor)
    st.dataframe(report.round(3),hide_index=True,width='stretch')
    st.caption('ATR reset and five-candle post-entry results are excluded from decision-time comparisons. LLPBC is a primary category, LLPB is an entry refinement.')

with panels[2]:
    st.subheader('Instrument, weekday and calendar studies')
    choice=st.radio('Breakdown',['Instrument','Weekday','Weekday by year','Monthly','Quarterly','Yearly'],horizontal=True)
    if choice=='Instrument': table=pair_report(selected);index='pair'
    elif choice=='Weekday':table=weekday_report(selected);index='weekday'
    elif choice=='Weekday by year':table=weekday_report(selected,by_year=True);index='weekday'
    elif choice=='Monthly':table=period_report(selected,'month');index='month'
    elif choice=='Quarterly':table=period_report(selected,'quarter');index='quarter'
    else:table=period_report(selected,'year');index='year'
    st.dataframe(table.round(3),width='stretch',hide_index=True)
    metric='average_r' if 'average_r' in table else 'total_r'
    if choice!='Weekday by year':
        st.bar_chart(table.set_index(index)[[metric]],height=270)
    else:
        st.caption('The table separates weekdays by calendar year.')
    st.download_button('Download synthetic breakdown CSV',table.to_csv(index=False).encode('utf-8-sig'),
                       file_name='synthetic_research_breakdown.csv',mime='text/csv')

with panels[3]:
    st.subheader('Retrospective losing-month stress test')
    st.caption('Bootstraps use only synthetic journal observations earlier than the selected month. Not a forecast or formal significance test.')
    months=sorted(selected.date.dt.to_period('M').astype(str).unique())
    available=[m for m in months if len(selected.loc[selected.date.dt.to_period('M').astype(str)<m])>=20]
    if not available:
        st.info('Select a wider date range to include at least 20 earlier observations.')
    else:
        focus=st.selectbox('Select month',available,index=len(available)-1)
        nsim=st.select_slider('Simulated sequences',options=[1000,3000,6000,12000],value=3000)
        try:
            diagnostics=analyze_month(selected,month=focus,n_sims=nsim)
            s=diagnostics.summary
            a,b,c=st.columns(3)
            a.metric('Synthetic month setups',s['target_setups'])
            b.metric('Observed fictional total',f"{s['target_total_r']:+.2f}R")
            c.metric('Pre-month sample size',s['reference_setups'])
            rows=pd.DataFrame(s['simulation_models'])
            st.dataframe(rows[['model','simulated_total_p05','simulated_total_median','simulated_total_p95',
                               'share_simulated_total_le_actual_pct']].round(2),width='stretch',hide_index=True)
            st.caption('Simulations are conditional on the fabricated earlier outcomes and chosen resampling assumptions. Selection and clustering limit interpretation.')
            model=st.selectbox('Distribution',rows.model.tolist())
            subset=diagnostics.histogram[diagnostics.histogram.model.eq(model)]
            st.bar_chart(subset.set_index('bin_midpoint_r')[['simulations']],height=270)
            st.markdown('#### Rolling hypothetical expectancy')
            roll=rolling_history(selected)
            st.line_chart(roll.set_index('trade_number')[['trailing_20_mean_r','trailing_40_mean_r']],height=230)
        except (InsufficientHistory,ValueError) as exc:
            st.info(str(exc))

with panels[4]:
    st.subheader('Data integrity and population rules')
    st.dataframe(data_quality(prepared).round(3),width='stretch',hide_index=True)
    population=population_frame(prepared.all_rows)
    st.markdown('#### Journal populations are not broker tickets')
    st.dataframe(group_report(population,['role_display','flag_display']).round(3),width='stretch',hide_index=True)
    st.markdown('#### Source manifest')
    st.json(json.loads((BASE/'synthetic_manifest.json').read_text(encoding='utf8')))
    st.caption('Unverified or missing context is not imputed. Re-entry/pyramid records are excluded from original-setup performance.')

with panels[5]:
    st.subheader('Reproducible research architecture')
    st.markdown('''**Input** → validated journal schema → stable setup IDs → strict original-setup population → analytics → dashboards & reports.

**Design principles**

- Separate strategy setups from execution tickets and additional positions.
- Preserve journal labels rather than inventing unavailable information.
- Never use post-entry events as prediction-time features.
- Enforce schema validation and unique observation identifiers.
- Keep a deterministic synthetic demonstration so source data stays private.
- Run automated regression tests to prevent silent parser and counting errors.
''')
    st.caption('See README.md, docs/architecture.md and tests/ in the repository for the implementation and limitations.')

st.divider()
st.caption('Portfolio demonstration · All data generated algorithmically · Research software, not investment or execution advice')
