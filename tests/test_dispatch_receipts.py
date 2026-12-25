"""Dispatch identity and event-only stage clocks stay bound under parallel work."""
import json
import tempfile
import unittest
from pathlib import Path
from agentpace import dispatch_receipts as receipts, plan_state as ps

class DispatchReceipts(unittest.TestCase):
    def test_receipt_is_complete_and_cannot_be_overwritten(self):
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/'receipt.json'
            receipts.create(path,run_id='run-1',estimate={'p50':10,'p80':20},model='sol',kind='implementation')
            row=json.loads(path.read_text())
            self.assertEqual((row['run_id'],row['estimate']['p80']),('run-1',20))
            with self.assertRaises(FileExistsError):
                receipts.create(path,run_id='run-2',estimate={'p50':1,'p80':2},model='sol',kind='review')
            self.assertEqual(json.loads(path.read_text())['run_id'],'run-1')
    def test_missing_identity_leaves_no_receipt(self):
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/'receipt.json'
            with self.assertRaises(ValueError):
                receipts.create(path,run_id=None,estimate={'p50':1,'p80':2},model='sol',kind='review')
            self.assertFalse(path.exists())
    def test_stage_clocks_and_parallel_effort(self):
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/'plan.json'
            tasks=[{'id':key,'type':'agent','model':'sol','kind':'implementation'} for key in ['a','b','c']]
            tasks[2]['depends_on']=['a','b']
            ps.create(path,{'tasks':tasks},now=1)
            ps.update(path,'start','a',now=10);ps.update(path,'start','b',now=10)
            with self.assertRaises(ValueError):ps.update(path,'done','a',now=20,took=100)
            ps.update(path,'done','a',now=20);ps.update(path,'done','b',now=30)
            ps.update(path,'start','c',now=30);ps.update(path,'done','c',now=35)
            plan=ps.load(path)
            self.assertEqual(ps.timing_totals(plan),{'critical_path_s':25,'summed_agent_s':35})
            for task in plan['tasks']:
                events=[e for e in plan['events'] if e['task']==task['id']]
                self.assertEqual((task['started_at'],task['ended_at']),(events[0]['at'],events[1]['at']))
    def test_imported_typed_clock_is_rejected(self):
        with tempfile.TemporaryDirectory() as root:
            with self.assertRaises(ValueError):
                ps.create(Path(root)/'p.json',{'tasks':[{'id':'a','started_at':1}]})

    def test_missing_estimates_and_ceilings_are_counted_apart(self):
        from agentpace import calibration
        from tests.test_calibration import obs, NOW, DAY
        rows=[obs('sol','review',age_days=1,actual=10),
              obs('sol','review',age_days=2,actual=20,ceiling_s=30),
              obs('sol','review',age_days=3,actual=30,p50=20,p80=40)]
        report=calibration.calibrate(rows,now=NOW,window_s=7*DAY)
        self.assertEqual((report['estimates']['missing'],report['estimates']['ceiling'],report['estimates']['estimated']),(1,1,1))
        self.assertIn('Missing estimate: 1',calibration.render_markdown(report))

    def test_completion_is_idempotent(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/'receipt.json'
            with patch.object(receipts,'time',return_value=10):
                receipts.create(path,run_id='r',estimate={'p50':10,'p80':20},model='sol',kind='review')
            with patch.object(receipts,'time',return_value=25): row=receipts.complete(path)
            with patch.object(receipts,'time',return_value=40): self.assertEqual(receipts.complete(path),row)
            self.assertEqual(row['completed_at'],25)
            self.assertEqual(path.stat().st_mode & 0o777,0o600)

    def test_receipt_identity_is_bound_atomically_to_stage_events(self):
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/'plan.json'
            ps.create(path,{'tasks':[{'id':'a','type':'machine','seconds':10,'basis':'fixture'}]},now=1)
            receipt={'run_id':'r1','estimate':{'p50':10,'p80':20}}
            ps.update(path,'start','a',now=10,receipt=receipt)
            before=path.read_bytes()
            with self.assertRaises(ValueError):ps.update(path,'done','a',now=20,receipt={**receipt,'run_id':'r2'})
            self.assertEqual(path.read_bytes(),before)
            ps.update(path,'done','a',now=25,receipt=receipt)
            plan=ps.load(path)
            self.assertEqual(plan['tasks'][0]['actual_s'],15)
            self.assertEqual([e['run_id'] for e in plan['events']],['r1','r1'])

    def test_racing_dispatches_publish_exactly_one_complete_receipt(self):
        from concurrent.futures import ThreadPoolExecutor
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/'receipt.json'
            def publish(index):
                try:
                    return receipts.create(path,run_id=f'r{index}',estimate={'p50':index+1,'p80':index+2},model='sol',kind='review')
                except FileExistsError:
                    return None
            with ThreadPoolExecutor(max_workers=8) as pool:
                winners=[row for row in pool.map(publish,range(8)) if row]
            self.assertEqual(len(winners),1)
            self.assertEqual(json.loads(path.read_text()),winners[0])
            self.assertEqual(list(Path(root).glob('*.tmp')),[])
