"""Owner exclusions survive replay and cover every learning consumer."""
import contextlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from agentpace import calibration, cli, estimate, ingest, learn, local_runs, paths, quantiles, research, run_forecast, schema
from tests.synthetic import row
from tests.test_calibration import obs, NOW, DAY

TASK = 'node:delegated-task:command%3Amcp%3Asynthetic%3Adelegate-task%3Aone'


class Exclusions(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        self.state = root / 'state'
        self.home = root / 'home'
        self.home.mkdir()
        patch = mock.patch.dict(os.environ, AGENTPACE_HOME=str(self.home), AGENTPACE_STATE=str(self.state))
        patch.start()
        self.addCleanup(patch.stop)

    def command(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = cli.main(list(args))
            except SystemExit as error:
                code = error.code
        return code, out.getvalue(), err.getvalue()

    def observations(self):
        bad = obs('sol', 'implementation', age_days=1, actual=9000, p80=100,
                  run_id='run:bad')
        bad.update(thread_id='thread:delegated-task:command:mcp:synthetic:delegate-task:one', ordinal=1)
        good = obs('sol', 'implementation', age_days=2, actual=10, p80=100, run_id='run:good')
        return bad, good

    def test_future_task_exclusion_survives_rebuild_and_include(self):
        # why: an owner may label an active run before learn has ever seen it.
        # catches: requiring a completed row or storing the label only in observations.
        self.assertEqual(self.command('label', TASK, '--exclude', 'owner outlier')[0], 0)
        bad, good = self.observations()
        learn.append_observations(self.state, [bad, good])
        self.assertEqual([r['run_id'] for r in learn.reference_rows(self.state, after=0)], ['run:good'])
        self.assertEqual(learn.read_store(self.state)[0]['censor_reason'], 'none')
        (self.state / 'observations.jsonl').unlink()
        learn.append_observations(self.state, [bad, good])
        self.assertEqual([r['run_id'] for r in learn.reference_rows(self.state, after=0)], ['run:good'])
        self.assertEqual(self.command('label', TASK, '--include')[0], 0)
        self.assertEqual({r['run_id'] for r in learn.reference_rows(self.state, after=0)}, {'run:bad', 'run:good'})

    def test_legacy_ref_is_listed_with_reason_and_excluded_from_fit(self):
        # why: runs must remain inspectable while their duration stops influencing estimates.
        # catches: hiding excluded rows or filtering only the learned store.
        bad, good = row(), row(offset_s=60)
        schema.write_rows(paths.local_runs(), [bad, good])
        self.assertEqual(self.command('label', ingest.run_ref(bad), '--exclude', 'owner outlier')[0], 0)
        code, out, _ = self.command('runs')
        self.assertEqual(code, 0)
        self.assertIn('excluded: owner outlier', out)
        self.assertIn(ingest.run_ref(good), out)
        self.assertEqual(estimate._usable([bad, good]), [good])
        self.assertEqual(self.command('label', ingest.run_ref(bad), '--include')[0], 0)
        self.assertEqual(estimate._usable([bad, good]), [bad, good])

    def test_every_history_consumer_ignores_the_outlier(self):
        # why: a replayed row bypasses learn, so each public fitting seam needs the same policy.
        # catches: filtering learn but leaving forecast, quantile, research or calibration samples.
        bad, good = self.observations()
        self.assertEqual(self.command('label', TASK, '--exclude', 'owner outlier')[0], 0)
        query = local_runs.make_row(start=NOW + 1, end=NOW + 2, model='sol', kind='implementation')
        self.assertEqual([v for v, _ in run_forecast.distribution([bad, good], query)], [10])
        self.assertEqual(run_forecast.context(query, [bad, good])['project_count'], 1)
        self.assertEqual(quantiles.fit([bad, good], rounds=0)['models'][0]['intercept'], 10)
        measured = research.history([dict(bad, kind='research'), dict(good, kind='research')])
        self.assertEqual(measured['n'], 1)
        report = calibration.calibrate([bad, good], now=NOW, window_s=7 * DAY)
        self.assertEqual(report['groups'][0]['this']['n'], 1)

    def test_vigil_run_meta_and_natural_censor_are_preserved(self):
        # why: holds can name a task directly, and include must never undo usage-limit censoring.
        # catches: matching only T3 columns or implementing include by clearing censor_reason.
        from agentpace import exclusions
        self.assertEqual(self.command('label', TASK, '--exclude', 'owner outlier')[0], 0)
        hold = dict(id='hold', source='vigil-ledger', link={'run': TASK}, censor_reason='usage-limit')
        good = dict(id='other', censor_reason='none')
        marked = exclusions.apply([hold, good])
        self.assertEqual(marked[0]['exclusion_reason'], 'owner outlier')
        self.assertEqual(marked[1], good)
        self.assertEqual(self.command('label', TASK, '--include')[0], 0)
        self.assertEqual(exclusions.apply([hold, good]), [hold, good])

    def test_blank_reason_and_conflicting_flags_refuse(self):
        # why: accidental empty labels must not silently remove a run from evidence.
        # catches: accepting whitespace reasons or ambiguous include/exclude commands.
        self.assertEqual(self.command('label', TASK, '--exclude', ' ')[0], 2)
        self.assertEqual(self.command('label', TASK, '--exclude', 'x', '--include')[0], 2)
