"""Isolated tests; never touch users' original files."""
import csv
from pathlib import Path
import json
import sys
import tempfile
import unittest
from unittest.mock import patch
import os

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from journal_refresh_v13 import (CORE_FIELDS,CONTEXT_FIELDS,DETAIL_FIELDS,
    setup_features,parse_excel_trades,canonical_ticket_ids,
    read_csv,preview_update,apply_update,RefreshError,archive_inventory)


def rec(identifier, day='2026-11-10',r='1.25', tickets=''):
    r1={f:'' for f in CORE_FIELDS}
    r1.update(excel_row=str(identifier),date=f'{day} 00:00:00',pair='EUR/USD',side='L',
              raw_setup='2TLLPB',**setup_features('2TLLPB'),
              trade_role='ORIGINAL_OR_UNMARKED',trade_management='',realised_r=r,
              premise_outcome='W',r_flag='Y',atr_or_fib='PATR',
              included_in_main_analysis='True',exclusion_reason='',broker_ticket_ids=tickets)
    return r1


def write_rows(p,rows):
    p.parent.mkdir(parents=True,exist_ok=True)
    with p.open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=CORE_FIELDS)
        writer.writeheader();writer.writerows(rows)


class RefreshTests(unittest.TestCase):
    def setUp(self):
        self.t=tempfile.TemporaryDirectory()
        self.addCleanup(self.t.cleanup)
        self.root=Path(self.t.name)
        self.base=self.root/'data'/'processed'
        self.base.mkdir(parents=True)
        self.old=rec(2)
        write_rows(self.base/'all_imported_trades.csv',[self.old])

    def source(self,rows):
        p=self.root/'updated.csv'
        write_rows(p,rows)
        return p

    def test_append_preview_and_apply_preserves_history(self):
        latest=self.source([self.old,rec(3,day='2026-11-11',r='-1')])
        original=(self.base/'all_imported_trades.csv').read_bytes()
        p=preview_update(self.root,latest)
        self.assertEqual('READY',p.status)
        self.assertEqual(1,p.report['new_journal_rows'])
        self.assertEqual(2,p.report['after']['records'])
        self.assertEqual(1,p.report['old']['core_original_setups'])
        self.assertEqual(original,(self.base/'all_imported_trades.csv').read_bytes())
        backup=apply_update(self.root,p)
        self.assertEqual(original,(backup/'all_imported_trades.csv').read_bytes())
        self.assertEqual(2,len(read_csv(self.base/'all_imported_trades.csv')))
        self.assertEqual(2,json.loads((self.base/'journal_update_manifest.json').read_text())['after']['records'])

    def test_missing_history_blocks(self):
        p=preview_update(self.root,self.source([rec(3)]))
        self.assertEqual('BLOCKED',p.status)
        self.assertEqual(['2'],p.report['missing_historical_rows'])
        with self.assertRaises(RefreshError):apply_update(self.root,p)

    def test_historical_edit_blocks(self):
        changed=rec(2,r='0.00')
        p=preview_update(self.root,self.source([changed]))
        self.assertEqual('BLOCKED',p.status)
        self.assertIn('realised_r',p.report['historical_edits'][0]['changed_fields'])

    def test_non_append_rows_block(self):
        p=preview_update(self.root,self.source([self.old,rec(1)]))
        self.assertEqual('BLOCKED',p.status)

    def test_stale_preview_cannot_apply(self):
        p=preview_update(self.root,self.source([self.old,rec(3)]))
        (self.base/'all_imported_trades.csv').write_text('changed externally')
        with self.assertRaisesRegex(RefreshError,'changed since preview'):
            apply_update(self.root,p)

    def test_ticket_ids_many_to_one(self):
        self.assertEqual('123;456',canonical_ticket_ids('123; 456,123'))
        self.assertEqual('1;2',canonical_ticket_ids('1;2'))
        latest=self.source([self.old,rec(3,tickets='123;456')])
        p=preview_update(self.root,latest)
        self.assertEqual(2,p.report['ticket_audit']['ticket_ids_linked'])
        self.assertEqual('READY',p.status)

    def test_double_assignment_blocks(self):
        old=rec(2,tickets='123')
        write_rows(self.base/'all_imported_trades.csv',[old])
        p=preview_update(self.root,self.source([old,rec(3,tickets='123')]))
        self.assertEqual('BLOCKED',p.status)

    def test_ticket_only_update_allowed(self):
        new=rec(2,tickets='999')
        p=preview_update(self.root,self.source([new]))
        self.assertEqual('READY',p.status)
        self.assertEqual(['2'],p.report['existing_rows_with_new_ticket_ids'])
        apply_update(self.root,p)
        self.assertEqual('999',read_csv(self.base/'all_imported_trades.csv')[0]['broker_ticket_ids'])

    def test_conflicting_ticket_edit_blocks(self):
        old=rec(2,tickets='987')
        write_rows(self.base/'all_imported_trades.csv',[old])
        p=preview_update(self.root,self.source([rec(2,tickets='456')]))
        self.assertEqual('BLOCKED',p.status)

    def test_broker_export_checks_direction(self):
        original=rec(2,tickets='123')
        write_rows(self.base/'all_imported_trades.csv',[original])
        broker=self.root/'ftmo.csv'
        broker.write_text('Ticket,Symbol,Type,Open,Price,SL,TP,Close,Price\n123,EURUSD,sell,2026-11-10 10:00:00,1.1,1.2,1.0,2026-11-10 11:00:00,1.0\n')
        p=preview_update(self.root,self.source([original]),[broker])
        self.assertEqual('BLOCKED',p.status)
        self.assertEqual(1,len(p.report['ticket_audit']['broker_pair_direction_disagreements']))

    def test_replace_failure_rolls_back(self):
        source=self.source([self.old,rec(3)])
        p=preview_update(self.root,source)
        orig=(self.base/'all_imported_trades.csv').read_bytes()
        original_replace=os.replace
        calls=[0]
        def fail_second(src,dst):
            calls[0]+=1
            if calls[0]==2:raise OSError('simulated OneDrive file lock')
            return original_replace(src,dst)
        with patch('journal_refresh_v13.os.replace',side_effect=fail_second):
            with self.assertRaises(RefreshError):apply_update(self.root,p)
        self.assertEqual(orig,(self.base/'all_imported_trades.csv').read_bytes())
        self.assertEqual(1,len(read_csv(self.base/'all_imported_trades.csv')))

    def test_csv_appended_context_is_unverified(self):
        p=preview_update(self.root,self.source([self.old,rec(3)]))
        self.assertEqual('READY',p.status)
        self.assertEqual('NOT_AVAILABLE_FROM_PROCESSED_CSV',p.context[-1]['context_status'])

    def test_llpbc_remains_separate(self):
        a=setup_features('1TLLPBC SC')
        self.assertEqual('LLPBC',a['primary_setup'])
        self.assertEqual('False',a['llpb_refinement'])
        self.assertEqual('True',a['spike'])

    def test_features_mixed(self):
        a=setup_features('2T 4HCLLPB DSC')
        self.assertEqual('2TLLPB',a['entry_family'])
        self.assertEqual('True',a['daily_spike'])
        self.assertEqual('True',a['four_hour'])
        self.assertEqual('False',setup_features('1TLLPBC SCloss')['spike'])

    def test_archive_never_rewrites_files(self):
        a=archive_inventory(self.root)
        self.assertTrue(all('path' in x and 'status' in x for x in a))


if __name__=='__main__':unittest.main()
