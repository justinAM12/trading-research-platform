"""Trading Research Platform v1.2: restored, testable journal analytics.

No Streamlit dependency. Journal setups and broker tickets are NOT interchangeable.
This module never infers an execution timestamp or fills in unrecorded context.
"""
from __future__ import annotations

import re
from typing import Iterable
import pandas as pd
import numpy as np

from platform_v1 import metrics, _premise

WEEKDAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday']
ROLES = {'ORIGINAL_OR_UNMARKED':'Original / unmarked',
         'PYRAMID':'Pyramid', 'REENTRY':'Re-entry'}
TRUE = {'Y','YES','TRUE','1'}
FALSE = {'N','NO','FALSE','0'}


def yn_label(value: object) -> str:
    """Keep missing values unknown; never treat missing as No."""
    if value is None or pd.isna(value):
        return 'Unknown'
    x = str(value).strip().upper()
    if x in TRUE: return 'Yes'
    if x in FALSE: return 'No'
    return 'Unknown'


def labels(frame: pd.DataFrame, field: str) -> pd.Series:
    """Display labels suitable for filter widgets across the old journal schema."""
    if field not in frame:
        return pd.Series('Unknown', index=frame.index, dtype='string')
    if field in {'llpb_refinement','spike','daily_spike','four_hour','wsc','idf','iwf','dbe','spike_confluence'}:
        return frame[field].map(yn_label).astype('string')
    return (frame[field].astype('string').fillna('Unknown').str.strip()
            .replace('', 'Unknown'))


def group_report(df: pd.DataFrame, group_columns: list[str]) -> pd.DataFrame:
    """One row per distinct category. Premise and realised-R outcomes stay separate."""
    output = group_columns + ['records','positive_r_count','negative_r_count','flat_count',
                'positive_r_pct','premise_known','premise_win_pct','total_r','average_r',
                'average_win_r','average_loss_r']
    if df.empty:
        return pd.DataFrame(columns=output)
    missing = set(group_columns + ['realised_r']) - set(df.columns)
    if missing: raise ValueError(f'Grouping cannot proceed, missing: {sorted(missing)}')
    x=df.copy()
    x['realised_r']=pd.to_numeric(x['realised_r'],errors='coerce')
    x=x.dropna(subset=['realised_r']).copy()
    if x.empty: return pd.DataFrame(columns=output)
    x['_premise']=(x['premise'] if 'premise' in x else x.get('premise_outcome',pd.Series('',index=x.index)))
    x['_premise']=x['_premise'].astype(str).str.strip().str.upper()
    records=[]
    for group,g in x.groupby(group_columns,dropna=False,sort=False,observed=True):
        if not isinstance(group,tuple):group=(group,)
        r=g['realised_r'];w=r[r>0];l=r[r<0]
        valid=g['_premise'].isin(['W','L'])
        rec=dict(zip(group_columns,group))
        rec.update(records=int(len(g)),positive_r_count=int(len(w)),
                   negative_r_count=int(len(l)),flat_count=int(r.eq(0).sum()),
                   positive_r_pct=float(100*len(w)/len(g)),premise_known=int(valid.sum()),
                   premise_win_pct=float(100*g.loc[valid,'_premise'].eq('W').mean()) if valid.any() else np.nan,
                   total_r=float(r.sum()),average_r=float(r.mean()),
                   average_win_r=float(w.mean()) if len(w) else np.nan,
                   average_loss_r=float(l.mean()) if len(l) else np.nan)
        records.append(rec)
    return pd.DataFrame(records,columns=output)


def pair_report(core:pd.DataFrame)->pd.DataFrame:
    result=group_report(core,['pair'])
    if result.empty: return result
    return result.sort_values(['average_r','records'],ascending=[False,False]).reset_index(drop=True)


def weekday_report(core:pd.DataFrame, by_year:bool=False)->pd.DataFrame:
    x=core.copy()
    x['date']=pd.to_datetime(x['date'],errors='coerce')
    x=x[x['date'].notna()].copy()
    x['weekday']=x['date'].dt.day_name()
    x=x[x['weekday'].isin(WEEKDAYS)].copy()
    if by_year:
        x['year']=x['date'].dt.year.astype(int)
    result=group_report(x,['year','weekday'] if by_year else ['weekday'])
    if result.empty:return result
    result['_weekday_order']=pd.Categorical(result.weekday,WEEKDAYS,ordered=True)
    return result.sort_values((['year'] if by_year else [])+['_weekday_order']).drop(columns='_weekday_order').reset_index(drop=True)


def period_report(core:pd.DataFrame, period:str)->pd.DataFrame:
    if period not in ('year','quarter','month'):raise ValueError('Unsupported period')
    x=core.copy();x['date']=pd.to_datetime(x['date'],errors='coerce')
    x=x[x.date.notna()].copy()
    if period=='year':x['_period']=x.date.dt.strftime('%Y')
    elif period=='quarter':x['_period']=x.date.dt.to_period('Q').astype(str)
    else:x['_period']=x.date.dt.strftime('%Y-%m')
    result=group_report(x,['_period'])
    return result.rename(columns={'_period':period}).sort_values(period).reset_index(drop=True)


def population_frame(all_rows:pd.DataFrame)->pd.DataFrame:
    """Contains ALL imported journal rows; NEVER automatically combines risk across roles."""
    required={'excel_row','date','trade_role','r_flag','realised_r','premise_outcome'}
    if not required.issubset(all_rows.columns):
        raise ValueError('Population audit is missing: '+str(sorted(required-set(all_rows.columns))))
    x=all_rows.copy()
    x['realised_r']=pd.to_numeric(x['realised_r'],errors='coerce')
    x['date']=pd.to_datetime(x['date'],errors='coerce')
    x['role_display']=x.trade_role.astype(str).str.strip().str.upper().map(ROLES).fillna('Unknown role')
    x['flag_display']=x.r_flag.astype(str).str.strip().str.upper().map({'Y':'Core (Y)','N':'Non-core (N)'}).fillna('Unknown flag')
    x['month']=x.date.dt.strftime('%Y-%m')
    x['year']=x.date.dt.year
    x['premise']=x.premise_outcome.map(_premise)
    if x.excel_row.astype(str).duplicated().any():
        raise ValueError('Duplicate journal row IDs in population audit')
    return x


def population_filter(x:pd.DataFrame,roles:Iterable[str],flags:Iterable[str],start=None,end=None)->pd.DataFrame:
    work=x[x.role_display.isin(list(roles)) & x.flag_display.isin(list(flags))].copy()
    if start is not None:work=work[work.date.dt.date>=start]
    if end is not None:work=work[work.date.dt.date<=end]
    return work


def research_filter(x:pd.DataFrame, selection:dict[str,list[str]])->pd.DataFrame:
    """Cross-filter on pretrade features, preserving Unknown values."""
    out=x.copy()
    for field, values in selection.items():
        if values:
            out=out[labels(out,field).isin(values)].copy()
    return out


def cohort_summary(a:pd.DataFrame,b:pd.DataFrame)->pd.DataFrame:
    """A/B summaries: overlap is disclosed; cohorts are not assumed independent."""
    rows=[]
    for name,x in [('A',a),('B',b)]:
        m=metrics(x)
        rows.append({'cohort':name,'setups':m['setups'],'total_r':m['total_r'],
                     'average_r':m['mean_r'],'positive_r_pct':m['positive_pct'],
                     'premise_win_pct':m['premise_win_pct']})
    return pd.DataFrame(rows)


def cohort_overlap(a:pd.DataFrame,b:pd.DataFrame)->int:
    if 'excel_row' not in a or 'excel_row' not in b: raise ValueError('Stable journal ID required')
    return len(set(a.excel_row.astype(str)) & set(b.excel_row.astype(str)))


def research_breakdown(x:pd.DataFrame,field:str)->pd.DataFrame:
    work=x.copy();work['_category']=labels(work,field)
    result=group_report(work,['_category'])
    return result.rename(columns={'_category':field}).sort_values('records',ascending=False)
