"""Trading Research Platform v1.0 — pure data modelling and analytics.

No Streamlit dependency. Setup-level observations are not broker tickets.
All grouping is descriptive; decisions/trigger metadata are never backfilled.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
import json
import re
from typing import Optional

import numpy as np
import pandas as pd

REQUIRED = {
    'excel_row', 'date', 'pair', 'side', 'primary_setup', 'trade_role',
    'r_flag', 'included_in_main_analysis', 'realised_r', 'premise_outcome',
}
CORE_ROLE = 'ORIGINAL_OR_UNMARKED'
SETUPS = ('1T', '2T', '3T', 'LLPBC')
CONTEXT_COLUMNS = ('trigger_closed_through', 'with_trend', 'trend_direction',
                   'round_number', 'atr_reset', 'onside_after_5hc')
TRUSTED_CONTEXT = ('MATCHED', 'MATCHED_SETUP_TEXT_CHANGED')
SOURCE_SCHEMA_VERSION = '1.0'


class DataValidationError(ValueError):
    """Input violates a cardinality or core-population invariant."""


def _str(s: pd.Series) -> pd.Series:
    return s.astype('string').fillna('').str.strip()


def _yes(s: pd.Series) -> pd.Series:
    return _str(s).str.upper().isin(['Y', 'YES', 'TRUE', '1'])


def _yn(value: object) -> str:
    if value is None or pd.isna(value):
        return 'Unknown'
    v = str(value).strip().upper()
    if v in ('Y', 'YES', 'TRUE', '1'):
        return 'Yes'
    if v in ('N', 'NO', 'FALSE', '0'):
        return 'No'
    return 'Unknown'


def _atr(value: object) -> str:
    s = '' if value is None or pd.isna(value) else str(value).upper().strip()
    compact = re.sub(r'\s+', '', s)
    if compact == 'ATR': return 'ATR'
    if compact == 'PATR': return 'PATR'
    if compact == 'PATREXTREME': return 'PATR EXTREME'
    if compact in ('ATR,FIB', 'FIB,ATR'): return 'ATR + FIB'
    if compact in ('ATR,PATR', 'PATR,ATR'): return 'MIXED ATR/PATR'
    if compact == 'FIB': return 'FIB ONLY'
    if compact in ('', 'N/A', 'NA', 'NONE') or compact.startswith('NONE('):
        return 'Unlabelled'
    return 'Other / ambiguous'


def _premise(value: object) -> str:
    if value is None or pd.isna(value): return 'Unknown'
    t = str(value).strip().upper()
    if t == 'W': return 'W'
    if t == 'L' or t.startswith('L ('): return 'L'
    return 'Unknown'


def read_csv(path_or_file) -> pd.DataFrame:
    """Keep IDs as strings; never use low-trust inference for excel_row."""
    return pd.read_csv(path_or_file, dtype={'excel_row': 'string'}, low_memory=False,
                       encoding='utf-8-sig')


def _normalise_pair(values: pd.Series) -> pd.Series:
    return _str(values).str.upper().str.replace(r'[^A-Z0-9]', '', regex=True)


def _context_quality(joined: pd.DataFrame) -> pd.Series:
    status = _str(joined.get('context_status', pd.Series('', index=joined.index))).str.upper()
    ok = status.isin(TRUSTED_CONTEXT)
    # Source keys are independently verified before a context attribute is used.
    for source, actual in [('source_date','date'), ('source_pair','pair'), ('source_side','side')]:
        if source not in joined.columns:
            return pd.Series(False, index=joined.index)
        if source == 'source_date':
            a = pd.to_datetime(joined[source], errors='coerce').dt.normalize()
            b = pd.to_datetime(joined[actual], errors='coerce').dt.normalize()
        elif source == 'source_pair':
            a = _normalise_pair(joined[source]); b = _normalise_pair(joined[actual])
        else:
            a = _str(joined[source]).str.upper(); b = _str(joined[actual]).str.upper()
        ok &= a.eq(b).fillna(False)
    return ok


@dataclass
class Prepared:
    all_rows: pd.DataFrame
    core: pd.DataFrame
    warnings: pd.DataFrame
    context_status: str


def prepare(journal: pd.DataFrame, context: Optional[pd.DataFrame] = None) -> Prepared:
    """Select strict core population, verify join cardinality, preserve exclusions."""
    missing = REQUIRED - set(journal.columns)
    if missing:
        raise DataValidationError('Processed journal is missing required columns: ' + ', '.join(sorted(missing)))
    all_rows = journal.copy()
    all_rows['excel_row'] = _str(all_rows['excel_row'])
    if all_rows['excel_row'].eq('').any():
        raise DataValidationError('Blank excel_row values: every row needs a stable identity.')
    duplicate = all_rows['excel_row'].duplicated(keep=False)
    if duplicate.any():
        raise DataValidationError('Duplicate excel_row values: ' + ', '.join(all_rows.loc[duplicate,'excel_row'].head(8)))
    all_rows['date'] = pd.to_datetime(all_rows['date'], errors='coerce')
    all_rows['realised_r'] = pd.to_numeric(all_rows['realised_r'], errors='coerce')
    all_rows['is_core'] = (_yes(all_rows['r_flag']) &
                           _yes(all_rows['included_in_main_analysis']) &
                           _str(all_rows['trade_role']).str.upper().eq(CORE_ROLE))
    core = all_rows.loc[all_rows['is_core']].copy()
    if core.empty:
        raise DataValidationError('There are no core original setups; check population flags.')
    bad = core['date'].isna() | (~np.isfinite(core['realised_r']))
    if bad.any():
        raise DataValidationError('Core trades with missing/invalid date or realised R: '
                                  + ', '.join(core.loc[bad,'excel_row'].head(8)))
    core['pair'] = _str(core['pair']).str.upper()
    core['side'] = _str(core['side']).str.upper()
    core['primary_setup'] = _str(core['primary_setup']).str.upper()
    core['atr_label'] = core['atr_or_fib'].map(_atr) if 'atr_or_fib' in core else 'Unlabelled'
    core['premise'] = core['premise_outcome'].map(_premise)
    core['month'] = core['date'].dt.strftime('%Y-%m')
    core['year'] = core['date'].dt.year.astype(int)
    core['quarter'] = core['date'].dt.to_period('Q').astype(str)
    core['row_sort'] = pd.to_numeric(core['excel_row'], errors='coerce')
    core['row_sort'] = core['row_sort'].fillna(float('inf'))
    for refinement in ('llpb_refinement','spike','four_hour','daily_spike'):
        core[refinement] = (_yes(core[refinement]) if refinement in core
                            else pd.Series(False,index=core.index))
    warnings = []
    bad_setup = ~core['primary_setup'].isin(SETUPS)
    for _, r in core.loc[bad_setup].iterrows():
        warnings.append({'excel_row': r.excel_row,'issue':'UNKNOWN_SETUP','detail':r.primary_setup})
    for _, r in core.loc[core['premise'].eq('Unknown')].iterrows():
        warnings.append({'excel_row':r.excel_row,'issue':'UNKNOWN_PREMISE_OUTCOME','detail':str(r.premise_outcome)})
    for _, r in core.loc[core['atr_label'].isin(['MIXED ATR/PATR','ATR + FIB','FIB ONLY','Other / ambiguous'])].iterrows():
        warnings.append({'excel_row':r.excel_row,'issue':'NON_PURE_ATR_LABEL','detail':r.atr_label})
    context_status = 'Missing; context analyses show Unknown'
    if context is not None:
        ctx = context.copy()
        if 'excel_row' not in ctx.columns:
            raise DataValidationError('Context CSV must contain excel_row.')
        ctx['excel_row'] = _str(ctx['excel_row'])
        if ctx['excel_row'].duplicated().any():
            raise DataValidationError('Duplicate excel_row values in context CSV; refusing ambiguous join.')
        # Avoid collisions with a newer processed journal that already contains context columns.
        overlaps = [c for c in ctx if c in core and c != 'excel_row']
        if overlaps:
            ctx = ctx.drop(columns=overlaps)
        core = core.merge(ctx, on='excel_row', how='left', validate='one_to_one')
        good = _context_quality(core)
        for col in CONTEXT_COLUMNS:
            if col not in core: core[col] = pd.NA
            core.loc[~good,col] = pd.NA
        for _, r in core.loc[~good].iterrows():
            warnings.append({'excel_row':r.excel_row,'issue':'CONTEXT_NOT_VERIFIED',
                             'detail':str(r.get('context_status','No context row'))})
        context_status = f'{int(good.sum())} of {len(core)} core rows have verified context'
    else:
        for col in CONTEXT_COLUMNS:
            if col not in core: core[col] = pd.NA
    for col in ('trigger_closed_through','with_trend','round_number','atr_reset'):
        core[col] = core[col].map(_yn)
    core['trend_direction'] = _str(core['trend_direction']).str.upper().replace('', 'Unknown')
    core['context_verified'] = core['trigger_closed_through'].ne('Unknown') | core['with_trend'].ne('Unknown')
    core = core.sort_values(['date','row_sort','excel_row']).reset_index(drop=True)
    return Prepared(all_rows,core,pd.DataFrame(warnings,columns=['excel_row','issue','detail']),context_status)


def metrics(df: pd.DataFrame) -> dict:
    r = pd.to_numeric(df['realised_r'], errors='coerce').dropna()
    premise = df['premise'] if 'premise' in df else df['premise_outcome'].map(_premise)
    premise = premise.astype('string')
    valid = premise.isin(['W','L'])
    return {'setups':int(len(df)), 'total_r':float(r.sum()),
            'mean_r':float(r.mean()) if len(r) else None,
            'median_r':float(r.median()) if len(r) else None,
            'positive_count':int(r.gt(0).sum()),
            'positive_pct':float(100*r.gt(0).mean()) if len(r) else None,
            'premise_n':int(valid.sum()),
            'premise_win_pct':float(100*premise[valid].eq('W').mean()) if valid.any() else None}


def group_stats(df: pd.DataFrame, field: str) -> pd.DataFrame:
    cols = ['value','setups','total_r','mean_r','positive_pct','premise_win_pct']
    if df.empty: return pd.DataFrame(columns=cols)
    recs=[]
    for value, sub in df.groupby(field, dropna=False, sort=False):
        m=metrics(sub)
        recs.append({'value':str(value),'setups':m['setups'], 'total_r':m['total_r'],
                     'mean_r':m['mean_r'], 'positive_pct':m['positive_pct'],
                     'premise_win_pct':m['premise_win_pct']})
    return pd.DataFrame(recs).sort_values(['setups','value'],ascending=[False,True]).reset_index(drop=True)


def monthly_stats(df: pd.DataFrame) -> pd.DataFrame:
    x=group_stats(df,'month').rename(columns={'value':'month'})
    return x.sort_values('month').reset_index(drop=True)


def equity_curve(df: pd.DataFrame) -> pd.DataFrame:
    ordered = df.sort_values(['date','row_sort','excel_row']).copy()
    ordered['cumulative_r'] = ordered['realised_r'].cumsum()
    ordered['peak_r'] = ordered['cumulative_r'].cummax().clip(lower=0)
    ordered['drawdown_r'] = ordered['cumulative_r'] - ordered['peak_r']
    ordered['trade_index'] = np.arange(1, len(ordered)+1)
    return ordered


def max_drawdown(df: pd.DataFrame) -> float:
    curve=equity_curve(df)
    return float(-curve['drawdown_r'].min()) if not curve.empty else 0.


def _period_prior_months(month: str, n: int) -> tuple[str,...]:
    period = pd.Period(month, freq='M')
    return tuple(str(period-i) for i in range(n,0,-1))


def select_baseline(df: pd.DataFrame, month: str, mode: str) -> tuple[pd.DataFrame,str]:
    if mode == 'Previous 3 calendar months':
        periods=_period_prior_months(month,3)
        return df[df['month'].isin(periods)].copy(),f"{periods[0]} to {periods[-1]}"
    if mode == 'Other months in the same year':
        year=int(month[:4])
        return df.loc[df['year'].eq(year) & ~df['month'].eq(month)].copy(),f'{year}, excluding {month}'
    if mode == 'All other journal dates':
        return df.loc[~df['month'].eq(month)].copy(),'All dates excluding selected month'
    raise ValueError('Unsupported comparison mode')


def compare_groups(target: pd.DataFrame, baseline: pd.DataFrame, field: str) -> pd.DataFrame:
    a=group_stats(target,field).set_index('value')
    b=group_stats(baseline,field).set_index('value')
    keys=sorted(set(a.index)|set(b.index))
    rec=[]
    for k in keys:
        an=int(a.at[k,'setups']) if k in a.index else 0
        bn=int(b.at[k,'setups']) if k in b.index else 0
        rec.append({'category':k, 'selected_n':an,'baseline_n':bn,
                    'selected_share_pct':100*an/len(target) if len(target) else 0,
                    'baseline_share_pct':100*bn/len(baseline) if len(baseline) else 0,
                    'selected_mean_r':float(a.at[k,'mean_r']) if an else np.nan,
                    'baseline_mean_r':float(b.at[k,'mean_r']) if bn else np.nan,
                    'selected_total_r':float(a.at[k,'total_r']) if an else 0,
                    'baseline_total_r':float(b.at[k,'total_r']) if bn else 0})
    out=pd.DataFrame(rec)
    if not out.empty: out=out.sort_values(['selected_n','category'],ascending=[False,True])
    return out


def data_quality(prepared: Prepared, inventory: Optional[pd.DataFrame]=None) -> pd.DataFrame:
    core=prepared.core
    out=[]
    def add(topic,problem,observed,total=None,detail=''):
        out.append({'area':topic,'check':problem,'count':int(observed),
                    'denominator':int(total) if total is not None else None,'detail':detail})
    add('Population','All imported journal rows',len(prepared.all_rows),len(prepared.all_rows))
    add('Population','Core original setups',len(core),len(prepared.all_rows))
    add('Population','Records outside core',len(prepared.all_rows)-len(core),len(prepared.all_rows),
        'Outside core includes other strategies, pyramids and re-entries')
    add('Context','Unknown trigger-close flag',core['trigger_closed_through'].eq('Unknown').sum(),len(core))
    add('Context','Unknown with-trend flag',core['with_trend'].eq('Unknown').sum(),len(core))
    add('Context','Unknown ATR/PATR label',core['atr_label'].eq('Unlabelled').sum(),len(core))
    add('Context','Unverified context',sum(1 for _,r in prepared.warnings.iterrows() if r.issue=='CONTEXT_NOT_VERIFIED'),len(core))
    add('Quality','Unusual primary setup',(~core['primary_setup'].isin(SETUPS)).sum(),len(core))
    add('Quality','Unknown premise outcome',core['premise'].eq('Unknown').sum(),len(core))
    if 'broker_ticket_ids' in core.columns:
        tickets=[]
        for _,r in core.iterrows():
            for ticket in re.split(r'[;,\s]+',str(r.get('broker_ticket_ids','') or '')):
                if ticket and ticket.lower() != 'nan': tickets.append((ticket,str(r['excel_row'])))
        owners={}
        for ticket,setup in tickets: owners.setdefault(ticket,set()).add(setup)
        collisions={t:s for t,s in owners.items() if len(s)>1}
        add('Execution','Ticket IDs reused across distinct journal setups',len(collisions),len(owners),
            'A split entry may contain multiple tickets; a reused ticket needs investigation')
    if inventory is not None and not inventory.empty:
        for col,name in [('invalid_rows','Invalid market candle rows'),('off_grid_timestamps','Off-grid market timestamps')]:
            if col in inventory:
                add('Market',name,pd.to_numeric(inventory[col],errors='coerce').fillna(0).sum(),len(inventory),
                    'Market inventory is an import audit, not price-time validation')
        add('Market','Imported H1/D1 files',len(inventory),len(inventory))
    return pd.DataFrame(out)


def sha256_file(path: Path) -> str:
    h=sha256()
    with path.open('rb') as f:
        for block in iter(lambda:f.read(1024*1024),b''):h.update(block)
    return h.hexdigest()


def load_local(root: Path) -> tuple[Prepared,Optional[pd.DataFrame],Optional[pd.DataFrame]]:
    base=root/'data'/'processed'
    journal=base/'all_imported_trades.csv'
    if not journal.exists():
        raise FileNotFoundError(f'Missing processed journal: {journal}. Run the existing journal importer first.')
    context_path=base/'journal_context_14.csv'
    context=read_csv(context_path) if context_path.exists() else None
    inventory_path=base/'market'/'market_inventory.csv'
    inventory=read_csv(inventory_path) if inventory_path.exists() else None
    market_path=base/'experiment_13'/'trade_level_approach_and_adr.csv'
    market=read_csv(market_path) if market_path.exists() else None
    return prepare(read_csv(journal), context),inventory,market


def build_snapshot(root: Path, target_month: str='2026-09', mode: str='Previous 3 calendar months') -> dict:
    """Reproducible, non-destructive outputs for data-engineering portfolio and audit."""
    prepared,inventory,market=load_local(root)
    df=prepared.core
    monthly=monthly_stats(df)
    focus=df[df['month'].eq(target_month)]
    other,period=select_baseline(df,target_month,mode)
    folder=root/'data'/'processed'/'experiment_15'
    folder.mkdir(parents=True,exist_ok=True)
    tables={
        'core_setups_v1.csv':df.drop(columns=['row_sort','is_core'],errors='ignore'),
        'monthly_performance.csv':monthly,
        'september_setup_comparison.csv':compare_groups(focus,other,'primary_setup'),
        'september_trigger_comparison.csv':compare_groups(focus,other,'trigger_closed_through'),
        'september_atr_comparison.csv':compare_groups(focus,other,'atr_label'),
        'september_pair_comparison.csv':compare_groups(focus,other,'pair'),
        'data_quality.csv':data_quality(prepared,inventory),
        'data_quality_details.csv':prepared.warnings,
    }
    for name,tbl in tables.items():tbl.to_csv(folder/name,index=False,encoding='utf-8-sig')
    filepaths=[root/'data'/'processed'/'all_imported_trades.csv',root/'data'/'processed'/'journal_context_14.csv']
    manifest={
        'experiment':'15','schema_version':SOURCE_SCHEMA_VERSION,
        'created_utc':datetime.now(timezone.utc).isoformat(),
        'core_definition':'r_flag=Y AND included_in_main_analysis=True AND trade_role=ORIGINAL_OR_UNMARKED',
        'observation_unit':'one journal strategy setup; not one FTMO execution',
        'all_rows':len(prepared.all_rows),'core_setups':len(df),
        'core_total_r':round(float(df.realised_r.sum()),6),
        'focus_month':target_month,'focus_count':len(focus),'focus_total_r':round(float(focus.realised_r.sum()),6),
        'baseline':period,'baseline_count':len(other),
        'context_status':prepared.context_status,
        'market_linked_setups':None if market is None else int(len(market)),
        'source_sha256':{str(p.relative_to(root)):sha256_file(p) for p in filepaths if p.exists()},
        'cautions':['No predictions or trading recommendations',
                    'No multi-ticket double-counting',
                    'Unknown contextual labels are never imputed',
                    'Post-entry factors are not treated as predictors',
                    'Month contrasts are descriptive and unadjusted',
                    'FTMO execution matches in experiment 13 remain provisional'],
    }
    with (folder/'manifest.json').open('w',encoding='utf-8') as file:
        json.dump(manifest,file,indent=2)
    return manifest
