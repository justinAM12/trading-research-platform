"""v1.2 restored analytics regression tests. Pure Python; no Streamlit needed."""
import unittest
import numpy as np
import pandas as pd
from deep_dives_v12 import (
    pair_report, weekday_report, period_report, population_frame,
    population_filter, group_report, research_filter, research_breakdown,
    cohort_summary, cohort_overlap, labels, yn_label,
)
from platform_v1 import prepare,metrics


def sample():
    trades=pd.DataFrame([
        {'excel_row':'2','date':'2026-08-03','pair':'EUR/USD','side':'S','primary_setup':'1T',
         'entry_family':'1T','raw_setup':'1T','trade_role':'ORIGINAL_OR_UNMARKED',
         'realised_r':1.0,'premise_outcome':'W','r_flag':'Y','atr_or_fib':'ATR',
         'included_in_main_analysis':True,'llpb_refinement':True},
        {'excel_row':'3','date':'2026-08-04','pair':'GBP/USD','side':'L','primary_setup':'LLPBC',
         'entry_family':'LLPBC','raw_setup':'1TLLPBC','trade_role':'ORIGINAL_OR_UNMARKED',
         'realised_r':-1.0,'premise_outcome':'W','r_flag':'Y','atr_or_fib':'PATR',
         'included_in_main_analysis':True,'llpb_refinement':False},
        {'excel_row':'4','date':'2026-09-07','pair':'EUR/USD','side':'S','primary_setup':'2T',
         'entry_family':'2T','raw_setup':'2T SC','trade_role':'ORIGINAL_OR_UNMARKED',
         'realised_r':0.5,'premise_outcome':'L','r_flag':'Y','atr_or_fib':'PATR',
         'included_in_main_analysis':True,'llpb_refinement':False},
        {'excel_row':'5','date':'2026-09-07','pair':'EUR/USD','side':'S','primary_setup':'2T',
         'entry_family':'2T','raw_setup':'2T','trade_role':'PYRAMID',
         'realised_r':0.4,'premise_outcome':'W','r_flag':'Y','atr_or_fib':'PATR',
         'included_in_main_analysis':False,'llpb_refinement':False},
        {'excel_row':'6','date':'2026-09-08','pair':'GBP/USD','side':'L','primary_setup':'1T',
         'entry_family':'1T','raw_setup':'1T','trade_role':'REENTRY',
         'realised_r':-0.2,'premise_outcome':'L','r_flag':'N','atr_or_fib':'ATR',
         'included_in_main_analysis':False,'llpb_refinement':False},
    ])
    return trades,prepare(trades).core

class DeepDiveTests(unittest.TestCase):
    def test_core_count_and_total_preserved(self):
        raw,core=sample()
        self.assertEqual(len(core),3)
        self.assertAlmostEqual(metrics(core)['total_r'],0.5)
        self.assertEqual(int(pair_report(core).records.sum()),3)

    def test_instruments_separate_premise_from_r(self):
        _,core=sample()
        gbp=pair_report(core).set_index('pair').loc['GBP/USD']
        self.assertEqual(gbp['positive_r_pct'],0)
        self.assertEqual(gbp['premise_win_pct'],100)
        self.assertAlmostEqual(gbp['average_r'],-1.0)

    def test_weekday_order_and_year_sum(self):
        _,core=sample()
        o=weekday_report(core);y=weekday_report(core,by_year=True)
        self.assertEqual(o.weekday.tolist(),['Monday','Tuesday'])
        self.assertEqual(int(o.records.sum()),3)
        self.assertEqual(int(y.records.sum()),3)
        self.assertAlmostEqual(o.total_r.sum(),0.5)

    def test_periods_reconcile_and_years_not_from_ticket_count(self):
        _,core=sample()
        for period in ('month','quarter','year'):
            result=period_report(core,period)
            self.assertEqual(int(result.records.sum()),len(core))
            self.assertAlmostEqual(result.total_r.sum(),0.5)

    def test_population_separates_core_noncore_and_roles(self):
        raw,core=sample();x=population_frame(raw)
        self.assertEqual(len(x),5)
        filtered=population_filter(x,['Original / unmarked'],['Core (Y)'])
        self.assertEqual(len(filtered),3)
        subset=population_filter(x,['Pyramid','Re-entry'],['Core (Y)','Non-core (N)'])
        self.assertEqual(len(subset),2)
        self.assertEqual(int(group_report(subset,['role_display']).records.sum()),2)

    def test_no_duplicate_journal_ids(self):
        raw,_=sample();raw.loc[4,'excel_row']='2'
        with self.assertRaises(ValueError):population_frame(raw)

    def test_boolean_and_missing_are_not_no(self):
        self.assertEqual(yn_label(None),'Unknown')
        self.assertEqual(yn_label(False),'No')
        self.assertEqual(yn_label(True),'Yes')
        self.assertEqual(yn_label(np.nan),'Unknown')

    def test_research_filter_preserves_raw_setup_and_llpbc(self):
        _,core=sample()
        self.assertEqual(len(research_filter(core,{'raw_setup':['1TLLPBC']})),1)
        self.assertEqual(len(research_filter(core,{'llpb_refinement':['Yes']})),1)
        self.assertEqual(len(research_filter(core,{'primary_setup':['LLPBC']})),1)

    def test_unrecorded_context_is_unknown(self):
        _,core=sample()
        self.assertTrue(labels(core,'trigger_closed_through').eq('Unknown').all())
        breakdown=research_breakdown(core,'trigger_closed_through')
        self.assertEqual(breakdown.iloc[0]['trigger_closed_through'],'Unknown')

    def test_ab_overlap_and_total(self):
        _,core=sample()
        a=research_filter(core,{'primary_setup':['1T','2T']})
        b=research_filter(core,{'atr_label':['PATR']})
        self.assertEqual(cohort_overlap(a,b),1)
        frame=cohort_summary(a,b)
        self.assertEqual(frame.setups.tolist(),[2,2])
        self.assertAlmostEqual(frame.total_r.iloc[0],1.5)

    def test_nonfinite_and_empty_group(self):
        raw,_=sample()
        raw.realised_r='nonnumeric'
        self.assertEqual(len(group_report(raw,['pair'])),0)

if __name__=='__main__':unittest.main()
