"""Deterministic, entirely fabricated trading research demonstration data.

NEVER uses private journal files or broker account records.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import numpy as np
import pandas as pd

DEFAULT_SEED = 20261126
ROOT = Path(__file__).resolve().parent


def create_demo(root: Path = ROOT, seed: int = DEFAULT_SEED, n: int = 360) -> dict:
    """Generate a source-compatible fictitious journal/context. Never access real data."""
    if n < 100:
        raise ValueError('Demonstration requires at least 100 records')
    rng = np.random.default_rng(seed)
    dest = root / 'demo_data' / 'data' / 'processed'
    dest.mkdir(parents=True, exist_ok=True)
    days = np.sort(rng.integers(0, 450, n))
    dates = (pd.Timestamp('2025-08-01') + pd.to_timedelta(days, unit='D')).strftime('%Y-%m-%d')
    pairs = np.array(['EUR/USD','GBP/USD','USD/JPY','AUD/CAD','EUR/JPY','USD/CAD','EUR/GBP','GBP/JPY'])
    setups = np.array(['1T','2T','3T','LLPBC'])
    types = rng.choice(setups,size=n,p=[.38,.27,.12,.23])
    roles = rng.choice(['ORIGINAL_OR_UNMARKED','PYRAMID','REENTRY'],size=n,p=[.945,.035,.020])
    core_flags = rng.random(n)>.07
    # A synthetic mixture of losses/wins, intentionally independent of the user's actual trades.
    winners = rng.random(n)<.565
    realised = np.where(winners,rng.uniform(.35,1.85,n),-rng.uniform(.65,1.20,n))
    realised = np.round(realised,6)
    # Premise outcomes and realised-R signs are distinct concepts. Introduce a few
    # synthetic management/spread disagreements to demonstrate the distinction.
    premise_winners = np.where(rng.random(n)<.035, ~winners, winners)
    flags = np.where(core_flags,'Y','N')
    main = (roles=='ORIGINAL_OR_UNMARKED') & core_flags
    records=[];contexts=[]
    for i in range(n):
        rowid = str(10001+i)
        pair=str(rng.choice(pairs));side=str(rng.choice(['L','S']))
        kind=str(types[i]);role=str(roles[i])
        llpb = bool(rng.random()<.21 and kind!='LLPBC')
        spike = bool(rng.random()<.10)
        raw_setup=kind+('LLPB' if llpb else '')+(' SC' if spike else '')
        atr=str(rng.choice(['ATR','PATR','PATR EXTREME',''],p=[.28,.59,.06,.07]))
        rec={'excel_row':rowid,'date':str(dates[i]),'pair':pair,'side':side,
             'raw_setup':raw_setup,'primary_setup':kind,'entry_family':kind,
             'llpb_refinement':'Y' if llpb else 'N','four_hour':'Y' if rng.random()<.12 else 'N',
             'spike':'Y' if spike else 'N','daily_spike':'Y' if rng.random()<.055 else 'N',
             'wsc':'N','idf':'N','iwf':'N','dbe':'N',
             'trade_role':role,'trade_management':'synthetic demonstration',
             'realised_r':float(realised[i]),'premise_outcome':'W' if premise_winners[i] else 'L',
             'r_flag':str(flags[i]),'atr_or_fib':atr,'included_in_main_analysis':bool(main[i]),
             'exclusion_reason':'' if main[i] else 'Synthetic non-core / additional position'}
        records.append(rec)
        ctx={'excel_row':rowid,'source_date':str(dates[i]),'source_pair':pair,
             'source_setup':raw_setup,'source_side':side,
             'trigger_closed_through':str(rng.choice(['Y','N',''],p=[.35,.60,.05])),
             'onside_after_5hc':'','atr_reset':'',
             'trend_direction':str(rng.choice(['UP','DOWN',''],p=[.38,.38,.24])),
             'with_trend':str(rng.choice(['Y','N',''],p=[.32,.36,.32])),
             'round_number':str(rng.choice(['Y','N',''],p=[.29,.40,.31])),
             'context_status':'MATCHED'}
        contexts.append(ctx)
    # Stable and isolated: overwrites ONLY demo_data, never data/processed in the real application.
    p_j=dest/'all_imported_trades.csv';p_c=dest/'journal_context_14.csv'
    pd.DataFrame(records).to_csv(p_j,index=False,encoding='utf-8-sig')
    pd.DataFrame(contexts).to_csv(p_c,index=False,encoding='utf-8-sig')
    hashes={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in (p_j,p_c)}
    meta={'demo_only':True,'data_origin':'Generated statistical examples; no actual trade, market price or ticket data',
          'seed':seed,'records':n,'source_sha256':hashes,
          'interpretation':'Synthetic results are not empirical trading performance, predictive claims or recommendations.'}
    (dest/'synthetic_manifest.json').write_text(json.dumps(meta,indent=2)+'\n',encoding='utf8')
    return meta

if __name__=='__main__':
    parser=argparse.ArgumentParser(description='Generate fully synthetic demonstration dataset.')
    parser.add_argument('--seed',type=int,default=DEFAULT_SEED)
    parser.add_argument('--records',type=int,default=360)
    args=parser.parse_args()
    print(json.dumps(create_demo(seed=args.seed,n=args.records),indent=2))
