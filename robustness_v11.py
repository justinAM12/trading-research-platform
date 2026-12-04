"""Version 1.1: retrospective robustness diagnostics for setup-level realised R.

Research-only. Resampling is conditional on a fixed historical baseline and is
NOT a probability forecast, backtest, or a test that a trading rule works.
"""
from __future__ import annotations

from dataclasses import dataclass
import numpy as np
import pandas as pd


class InsufficientHistory(ValueError):
    """No defensible pre-month resampling pool is available."""


def _ordered(core: pd.DataFrame) -> pd.DataFrame:
    needed={'date','realised_r','excel_row'}
    missing=needed-set(core.columns)
    if missing: raise ValueError(f'Prepared journal missing fields: {sorted(missing)}')
    df=core.copy()
    df['date']=pd.to_datetime(df['date'],errors='coerce')
    df['realised_r']=pd.to_numeric(df['realised_r'],errors='coerce')
    if df['date'].isna().any() or not np.isfinite(df['realised_r']).all():
        raise ValueError('Dates and realised R must be complete and finite')
    if df['excel_row'].astype(str).duplicated().any():
        raise ValueError('Repeated journal setup ID; refusing to count twice')
    if 'row_sort' not in df:
        df['row_sort']=pd.to_numeric(df['excel_row'],errors='coerce').fillna(np.inf)
    return df.sort_values(['date','row_sort','excel_row']).reset_index(drop=True)


def max_drawdown_series(returns: np.ndarray) -> float:
    """Include zero initial peak so an initial loss creates a drawdown."""
    x=np.asarray(returns,dtype=float)
    if len(x)==0:return 0.0
    c=np.concatenate(([0.0],np.cumsum(x)))
    return float(np.max(np.maximum.accumulate(c)-c))


def _drawdown_rows(draws: np.ndarray) -> np.ndarray:
    """Drawdown of every simulated chronological path, rows = simulations."""
    eq=np.concatenate((np.zeros((len(draws),1)),np.cumsum(draws,axis=1)),axis=1)
    return np.max(np.maximum.accumulate(eq,axis=1)-eq,axis=1)


def bootstrap_returns(baseline: np.ndarray,n_trades:int,n_sims:int=12000,
                      mode:str='independent',block_size:int=5,seed:int=20261125)->np.ndarray:
    """Return simulations x n_trades; no future observations in the pool."""
    src=np.asarray(baseline,dtype=float)
    if len(src)<20: raise InsufficientHistory('At least 20 earlier core setups are required.')
    if n_trades<=0 or not 100<=n_sims<=100000: raise ValueError('Bad simulation sizes')
    if not np.isfinite(src).all():raise ValueError('Nonfinite historical realised R')
    rng=np.random.default_rng(seed)
    if mode=='independent':
        inds=rng.integers(0,len(src),size=(n_sims,n_trades))
    elif mode=='circular_block':
        if not 2<=block_size<=len(src):raise ValueError('Invalid block size')
        n_blocks=(n_trades+block_size-1)//block_size
        start=rng.integers(0,len(src),size=(n_sims,n_blocks))
        offsets=np.arange(block_size)
        inds=((start[:,:,None]+offsets)%len(src)).reshape(n_sims,-1)[:,:n_trades]
    else:raise ValueError('Unknown sampling mode')
    return src[inds]


def monthly_history(core: pd.DataFrame)->pd.DataFrame:
    df=_ordered(core)
    df['month']=df['date'].dt.to_period('M').astype(str)
    out=df.groupby('month',sort=True)['realised_r'].agg(n_setups='size',total_r='sum',mean_r='mean').reset_index()
    return out


def rolling_history(core: pd.DataFrame)->pd.DataFrame:
    x=_ordered(core)
    x['trade_number']=np.arange(1,len(x)+1)
    for k in (20,40):
        x[f'trailing_{k}_mean_r']=x['realised_r'].rolling(k,min_periods=k).mean()
    x['cumulative_r']=x['realised_r'].cumsum()
    x['running_drawdown_r']=np.maximum.accumulate(np.r_[0.0,x.cumulative_r.to_numpy()])[1:]-x['cumulative_r'].to_numpy()
    return x[['trade_number','excel_row','date','realised_r','cumulative_r',
              'running_drawdown_r','trailing_20_mean_r','trailing_40_mean_r']]


@dataclass
class RobustnessResult:
    summary:dict
    sample_totals:pd.DataFrame
    histogram:pd.DataFrame
    monthly:pd.DataFrame
    rolling:pd.DataFrame


def analyze_month(core:pd.DataFrame,month:str='2026-09',n_sims:int=12000,
                  seed:int=20261125,block_sizes:tuple[int,...]=(5,10))->RobustnessResult:
    df=_ordered(core)
    try: period=pd.Period(month,freq='M')
    except Exception as exc:raise ValueError('Expected month YYYY-MM') from exc
    stamp=df['date'].dt.to_period('M')
    target=df.loc[stamp.eq(period)]
    earlier=df.loc[stamp.lt(period)]
    if target.empty:raise ValueError(f'No core original setups recorded in {month}')
    if len(earlier)<20:raise InsufficientHistory(f'Only {len(earlier)} setups before {month}; need at least 20')
    vals=earlier['realised_r'].to_numpy(float)
    t=target['realised_r'].to_numpy(float)
    obs_total=float(t.sum()); obs_mdd=max_drawdown_series(t)
    models=[('Independent-trade bootstrap','independent',None)]
    for b in block_sizes:
        if b<=len(vals):models.append((f'Circular blocks of {b} setups','circular_block',int(b)))
    hist_records=[]; sim_tables=[]; dist=[]
    for i,(name,mode,block) in enumerate(models):
        simulations=bootstrap_returns(vals,len(t),n_sims=n_sims,mode=mode,block_size=block or 5,
                                      seed=seed+i*1009)
        totals=simulations.sum(axis=1)
        dds=_drawdown_rows(simulations)
        hist_records.append({
          'model':name,'n_sims':n_sims,'reference_prior_setups':len(vals),
          'simulated_trades_per_period':len(t),'historical_target_total_r':obs_total,
          'historical_target_drawdown_r':obs_mdd,
          'simulated_total_p05':float(np.quantile(totals,.05)),
          'simulated_total_median':float(np.median(totals)),
          'simulated_total_p95':float(np.quantile(totals,.95)),
          'share_simulated_total_le_actual_pct':float(np.mean(totals<=obs_total)*100),
          'share_simulated_total_negative_pct':float(np.mean(totals<0)*100),
          'share_simulated_drawdown_ge_actual_pct':float(np.mean(dds>=obs_mdd)*100),
          'simulated_drawdown_p95':float(np.quantile(dds,.95)),
        })
        sim_tables.append(pd.DataFrame({'model':name,'simulation':np.arange(1,n_sims+1),
                         'total_r':totals,'max_drawdown_r':dds}))
        counts,edges=np.histogram(totals,bins=32)
        dist.extend([{'model':name,'bin_start_r':float(edges[k]),
                      'bin_end_r':float(edges[k+1]),'bin_midpoint_r':float((edges[k]+edges[k+1])/2),
                      'simulations':int(counts[k])} for k in range(len(counts))])
    summary={
        'version':'1.1','target_month':str(period),'target_setups':len(target),
        'target_total_r':obs_total,'target_mean_r':float(t.mean()),
        'target_month_max_drawdown_r':obs_mdd,
        'reference_period':f'{earlier.date.min().date()} through {earlier.date.max().date()}',
        'reference_setups':len(earlier),'reference_mean_r':float(vals.mean()),
        'all_selected_core_setups':len(df), 'seed':seed,
        'simulation_models':hist_records,
        'limits':[
            'Retrospective descriptive resampling, NOT an estimate of future loss probability or a formal p-value.',
            'Month selected after observing results; comparisons have selection bias.',
            'Pre-target journal may contain selection/survivorship bias; only executed journaled setups are modelled.',
            'Independent simulation ignores clustering; circular blocks only approximate short-range clustering.',
            'Setups from correlated FX pairs are not independent account risks.',
            'Recorded per-setup R is not account equity and should not be used as portfolio drawdown.',
            'No new trading rules, thresholds, or filter performance claims are validated here.',
        ]
    }
    return RobustnessResult(summary,pd.concat(sim_tables,ignore_index=True),
                            pd.DataFrame(dist),monthly_history(df),rolling_history(df))
