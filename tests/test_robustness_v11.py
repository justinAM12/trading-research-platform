import unittest
import numpy as np
import pandas as pd
from robustness_v11 import (analyze_month, bootstrap_returns, max_drawdown_series,
                            InsufficientHistory, monthly_history, rolling_history)


def example():
    date=pd.date_range('2026-01-01',periods=70,freq='4D')
    # 61 or so earlier observations, depending on Sep cut
    x=pd.DataFrame({'date':date, 'excel_row':[str(i) for i in range(len(date))],
                  'realised_r':np.where(np.arange(len(date))%3==0, -1.,1.)})
    return x

class Tests(unittest.TestCase):
    def test_initial_loss_is_drawdown(self):
        self.assertAlmostEqual(max_drawdown_series([-1,2,-.5]),1.)
    def test_empty_dd(self):self.assertEqual(max_drawdown_series([]),0.)
    def test_reproducibility(self):
        a=bootstrap_returns(np.arange(30),10,100,seed=19)
        b=bootstrap_returns(np.arange(30),10,100,seed=19)
        np.testing.assert_array_equal(a,b)
    def test_block_contiguity(self):
        a=bootstrap_returns(np.arange(40),20,100,'circular_block',5,seed=1)
        self.assertTrue(np.all(np.mod(a[:,1:5]-a[:,:4],40)==1))
    def test_no_future_leakage(self):
        df=example()
        a=analyze_month(df,'2026-08',n_sims=100)
        df.loc[df.date.dt.month>8,'realised_r']=-99999
        b=analyze_month(df,'2026-08',n_sims=100)
        self.assertEqual(a.summary['reference_mean_r'],b.summary['reference_mean_r'])
        np.testing.assert_array_equal(a.sample_totals['total_r'],b.sample_totals['total_r'])
    def test_evaluates_correct_num_trades(self):
        r=analyze_month(example(),'2026-08',n_sims=100)
        self.assertEqual(r.summary['target_setups'],len(example().loc[example().date.dt.month==8]))
        self.assertEqual(len(r.sample_totals),300)
    def test_duplicate_ids_rejected(self):
        x=example();x.loc[3,'excel_row']=x.loc[0,'excel_row']
        with self.assertRaises(ValueError):analyze_month(x,'2026-08',100)
    def test_insufficient(self):
        with self.assertRaises(InsufficientHistory):analyze_month(example(),'2026-01',100)
    def test_monthly_roll(self):
        x=example()
        self.assertEqual(int(monthly_history(x).n_setups.sum()),len(x))
        self.assertTrue(np.isnan(rolling_history(x).iloc[0].trailing_20_mean_r))
    def test_no_zero_future(self):
        x=example();x['realised_r']=0.
        z=analyze_month(x,'2026-08',100)
        self.assertEqual(z.summary['target_total_r'],0.)
        self.assertEqual(z.summary['simulation_models'][0]['share_simulated_total_le_actual_pct'],100.)

if __name__=='__main__':unittest.main()
