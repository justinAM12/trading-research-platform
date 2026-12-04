import tempfile
import unittest
from pathlib import Path
import numpy as np
from make_demo_data import create_demo
from platform_v1 import read_csv,prepare,metrics,DataValidationError
from deep_dives_v12 import weekday_report, pair_report,population_frame
from robustness_v11 import analyze_month

class DemoTests(unittest.TestCase):
    def test_determinism_and_synthetic_manifest(self):
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            first=create_demo(Path(a),n=130)
            second=create_demo(Path(b),n=130)
            self.assertEqual(first['source_sha256'],second['source_sha256'])
            self.assertTrue(first['demo_only'])

    def test_demo_outputs_validate_and_reconcile(self):
        with tempfile.TemporaryDirectory() as d:
            create_demo(Path(d),n=250)
            p=Path(d)/'demo_data'/'data'/'processed'
            raw=read_csv(p/'all_imported_trades.csv');ctx=read_csv(p/'journal_context_14.csv')
            parsed=prepare(raw,ctx)
            core=parsed.core
            self.assertEqual(len(raw),250)
            self.assertTrue(len(core)>150)
            self.assertEqual(int(pair_report(core).records.sum()),len(core))
            self.assertEqual(int(weekday_report(core).records.sum()),sum(core.date.dt.weekday<5))
            self.assertEqual(len(population_frame(parsed.all_rows)),250)
            self.assertAlmostEqual(metrics(core)['total_r'],core.realised_r.sum())
            self.assertEqual(parsed.context_status,f'{len(core)} of {len(core)} core rows have verified context')

    def test_missing_ids_never_silently_reconciled(self):
        with tempfile.TemporaryDirectory() as d:
            create_demo(Path(d),n=130)
            p=Path(d)/'demo_data'/'data'/'processed'
            x=read_csv(p/'all_imported_trades.csv');x.loc[1,'excel_row']=x.loc[0,'excel_row']
            with self.assertRaises(DataValidationError):prepare(x,read_csv(p/'journal_context_14.csv'))

    def test_retrospective_robustness_is_computable(self):
        with tempfile.TemporaryDirectory() as d:
            create_demo(Path(d),n=360)
            p=Path(d)/'demo_data'/'data'/'processed'
            core=prepare(read_csv(p/'all_imported_trades.csv'),read_csv(p/'journal_context_14.csv')).core
            available=sorted(core.date.dt.to_period('M').astype(str).unique())
            focus=available[-2]
            res=analyze_month(core,focus,n_sims=100)
            self.assertEqual(res.summary['target_month'],focus)
            self.assertEqual(res.summary['reference_setups'],len(core.loc[core.date.dt.to_period('M').astype(str)<focus]))
            self.assertTrue(np.isfinite(res.sample_totals.total_r).all())

if __name__=='__main__':unittest.main()
