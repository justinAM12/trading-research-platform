"""Unit/regression tests for Experiment 15 data model (no real trading data needed)."""
import tempfile
import unittest
from pathlib import Path

import pandas as pd

from platform_v1 import (DataValidationError, prepare, metrics, equity_curve,
                         max_drawdown, select_baseline, compare_groups, _atr,
                         _premise, data_quality, group_stats, build_snapshot)


def sample():
    rows=[];contexts=[]
    for i,(day,setup,role,r,prem,attr) in enumerate([
        ('2026-06-10','1T','ORIGINAL_OR_UNMARKED',1.0,'W','ATR'),
        ('2026-07-10','LLPBC','ORIGINAL_OR_UNMARKED',-1.,'L','PATR'),
        ('2026-08-10','2T','ORIGINAL_OR_UNMARKED',0.5,'W','ATR'),
        ('2026-09-10','1T','ORIGINAL_OR_UNMARKED',-1.,'L','PATR'),
        ('2026-09-11','1T','PYRAMID',1.0,'W','ATR')
    ]):
        rid=i+2
        rows.append({'excel_row':str(rid),'date':day,'pair':'EUR/USD','side':'S',
                     'primary_setup':setup,'raw_setup':setup,'trade_role':role,
                     'realised_r':r,'premise_outcome':prem,'r_flag':'Y',
                     'atr_or_fib':attr,'included_in_main_analysis':True})
        contexts.append({'excel_row':str(rid),'source_date':day,'source_pair':'EUR/USD',
                         'source_side':'S','context_status':'MATCHED',
                         'trigger_closed_through':'Y' if i == 3 else 'N'})
    return pd.DataFrame(rows),pd.DataFrame(contexts)


class TestPlatform(unittest.TestCase):
    def test_population_and_r(self):
        raw,ctx=sample();x=prepare(raw,ctx)
        self.assertEqual(len(x.all_rows),5)
        self.assertEqual(len(x.core),4)
        self.assertAlmostEqual(metrics(x.core)['total_r'],-0.5)

    def test_no_double_count_for_multiple_tickets(self):
        raw,ctx=sample();raw['broker_ticket_ids']='100;101'
        p=prepare(raw,ctx)
        self.assertEqual(len(p.core),4)
        self.assertEqual(metrics(p.core)['setups'],4)

    def test_reused_ticket_flagged(self):
        raw,ctx=sample();raw['broker_ticket_ids']=['100','100','101','102','103']
        p=prepare(raw,ctx)
        quality=data_quality(p)
        hit=quality[quality['check'].eq('Ticket IDs reused across distinct journal setups')]
        self.assertEqual(int(hit.iloc[0]['count']),1)

    def test_duplicate_excel_row_refused(self):
        raw,ctx=sample();raw.loc[4,'excel_row']='2'
        with self.assertRaises(DataValidationError):prepare(raw,ctx)

    def test_bad_core_r_refused(self):
        raw,ctx=sample();raw['realised_r']=raw['realised_r'].astype(object);raw.loc[0,'realised_r']='not-a-number'
        with self.assertRaises(DataValidationError):prepare(raw,ctx)

    def test_unverified_context_is_not_used(self):
        raw,ctx=sample();ctx.loc[3,'source_pair']='GBP/USD'
        p=prepare(raw,ctx)
        self.assertEqual(p.core.set_index('excel_row').loc['5','trigger_closed_through'],'Unknown')
        self.assertEqual(len(p.warnings[p.warnings.issue.eq('CONTEXT_NOT_VERIFIED')]),1)

    def test_mismatched_side_context_refused(self):
        raw,ctx=sample();ctx.loc[3,'source_side']='L'
        p=prepare(raw,ctx)
        self.assertEqual(p.core.set_index('excel_row').loc['5','trigger_closed_through'],'Unknown')

    def test_missing_context_unknown_not_no(self):
        raw,_=sample();p=prepare(raw,None)
        self.assertEqual(set(p.core['trigger_closed_through']),{'Unknown'})

    def test_missing_context_duplicate_refused(self):
        raw,ctx=sample();ctx.loc[4,'excel_row']='2'
        with self.assertRaises(DataValidationError):prepare(raw,ctx)

    def test_original_setup_labels(self):
        raw,ctx=sample();p=prepare(raw,ctx)
        self.assertIn('LLPBC',set(p.core.primary_setup))
        self.assertEqual(group_stats(p.core,'primary_setup')['setups'].sum(),4)

    def test_atr_never_forces_mixed_into_atr(self):
        self.assertEqual(_atr('ATR,PATR'),'MIXED ATR/PATR')
        self.assertEqual(_atr('PATR Extreme'),'PATR EXTREME')
        self.assertEqual(_atr('ATR, Fib'),'ATR + FIB')

    def test_premise_outcome_distinct_from_r(self):
        self.assertEqual(_premise('L (Spread loss See Notes)'),'L')
        raw,ctx=sample();raw.loc[0,'realised_r']=-0.1
        p=prepare(raw,ctx)
        self.assertNotEqual(metrics(p.core)['positive_pct'],metrics(p.core)['premise_win_pct'])

    def test_baseline_period_is_exact_previous_calendar_months(self):
        raw,ctx=sample();p=prepare(raw,ctx)
        b,description=select_baseline(p.core,'2026-09','Previous 3 calendar months')
        self.assertEqual(description,'2026-06 to 2026-08')
        self.assertEqual(len(b),3)

    def test_month_comparison_counts_sum(self):
        raw,ctx=sample();p=prepare(raw,ctx)
        f=p.core[p.core.month.eq('2026-09')];b,_=select_baseline(p.core,'2026-09','Previous 3 calendar months')
        table=compare_groups(f,b,'primary_setup')
        self.assertEqual(table.selected_n.sum(),len(f))
        self.assertEqual(table.baseline_n.sum(),len(b))

    def test_drawdown_sorted_by_date(self):
        raw,ctx=sample();p=prepare(raw,ctx)
        self.assertAlmostEqual(max_drawdown(p.core),1.5)
        self.assertEqual(len(equity_curve(p.core)),4)

    def test_snapshot_written_and_hashes_included(self):
        raw,ctx=sample()
        with tempfile.TemporaryDirectory() as t:
            base=Path(t)/'data'/'processed';base.mkdir(parents=True)
            raw.to_csv(base/'all_imported_trades.csv',index=False)
            ctx.to_csv(base/'journal_context_14.csv',index=False)
            manifest=build_snapshot(Path(t))
            self.assertEqual(manifest['core_setups'],4)
            self.assertEqual(len(manifest['source_sha256']),2)
            self.assertTrue((base/'experiment_15'/'september_setup_comparison.csv').exists())

if __name__=='__main__':unittest.main()
