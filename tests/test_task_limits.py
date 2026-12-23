"""Synthetic plans exercise refusal and warnings through the shipped CLI."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from agentpace import deliverable, eta_html, plan_state


class TaskLimits(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.plan = self.root / 'plan.json'
        self.source = self.root / 'source.json'
        self.config = self.root / 'config.json'
        self.config.write_text('{}')
        self.env = {**os.environ, 'HOME': str(self.root), 'AGENTPACE_HOME': str(self.root),
                    'AGENTPACE_VIGIL_LEDGER': str(self.root / 'missing-ledger')}
        for key in ('T3_PANEL_URL', 'T3_THREAD_ID', 'T3_PANEL_TOKEN'):
            self.env.pop(key, None)

    def cli(self, *args):
        return subprocess.run([sys.executable, '-m', 'agentpace', *map(str, args)],
                              env=self.env, capture_output=True, text=True, timeout=10)

    def task(self, name, seconds, **fields):
        return dict(id=name, type='wait', seconds=seconds, basis='synthetic owner wait', **fields)

    def test_init_refuses_long_task_and_does_not_write_plan(self):
        # why: a hand-entered three-hour wait needs decomposition before admission.
        # catches: validating add only, or saving before validation.
        self.source.write_text(json.dumps({'tasks': [self.task('owner-wait', 10800)]}))
        result = self.cli('plan', 'init', self.plan, '--from', self.source)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stderr, 'agentpace: task owner-wait: estimate 10800s exceeds task limit 7200s; decompose it or recalibrate\n')
        self.assertFalse(self.plan.exists())
        self.source.write_text(json.dumps({'tasks': [self.task('at-limit', 7200)]}))
        self.assertEqual(self.cli('plan', 'init', self.plan, '--from', self.source).returncode, 0)

    def test_add_override_is_persisted_but_measured_actuals_are_not_refused(self):
        # why: exceptions are explicit and audited; long actuals remain valid observations.
        # catches: treating --allow-long as ephemeral or applying admission limits to done --took.
        self.assertEqual(self.cli('plan', 'init', self.plan).returncode, 0)
        args = ('plan', 'add', self.plan, 'owner-wait', '--type', 'wait', '--seconds', '10800', '--basis', 'stated')
        self.assertEqual(self.cli(*args).returncode, 2)
        allowed = self.cli(*args, '--allow-long', 'external review window')
        self.assertEqual(allowed.returncode, 0, allowed.stderr)
        self.assertEqual(plan_state.load(self.plan)['tasks'][0]['allow_long'], 'external review window')
        self.assertEqual(self.cli('plan', 'done', self.plan, 'owner-wait', '--took', '11000').returncode, 0)

    def test_custom_limit_and_task_json_cannot_bypass_admission(self):
        # why: all task admission paths obey the configured limit and validate override reasons.
        # catches: hard-coding two hours or checking only --seconds.
        self.config.write_text('{"max_task_seconds": 60}')
        self.assertEqual(self.cli('plan', 'init', self.plan).returncode, 0)
        for task in (self.task('json-wait', 61), self.task('blank', 61, allow_long=' ')):
            with self.subTest(task=task['id']):
                result = self.cli('plan', 'add', self.plan, task['id'], '--task-json', json.dumps(task), '--config', self.config)
                self.assertEqual(result.returncode, 2, result.stderr)
        result = self.cli('plan', 'scope', self.plan, '--add-json', json.dumps(self.task('scope-wait', 10800)), '--reason', 'new')
        self.assertEqual(result.returncode, 2)
        self.assertEqual(plan_state.load(self.plan)['tasks'], [])

    def test_eta_warns_once_per_task_and_legacy_long_plans_still_work(self):
        # why: permitted long waits and overrun elapsed time both stay visible.
        # catches: suppressing allowed warnings, checking only remaining time, or refusing legacy eta.
        tasks = [self.task('allowed-wait', 10800, allow_long='external review window'),
                 self.task('overrun', 60, status='running', started_at=1000)]
        self.plan.write_text(json.dumps({'tasks': tasks}))
        result = self.cli('eta', self.plan, '--now', '10000', '--json')
        self.assertEqual(result.returncode, 0, result.stderr)
        forecast = json.loads(result.stdout)
        self.assertEqual(forecast['warnings'], [
            'task allowed-wait: forecast/cut 10800s exceeds task limit 7200s; decompose it or recalibrate; allowed: external review window',
            'task overrun: elapsed 9000s exceeds task limit 7200s; decompose it or recalibrate'])
        html = eta_html.render(forecast, {'tasks': tasks})
        self.assertLess(html.index('task overrun:'), html.index('data-role="summary"'))
        for action in ('show', 'sync'):
            with self.subTest(action=action):
                shown = self.cli('plan', action, self.plan, '--at', '1970-01-01T02:46:40Z', '--json')
                self.assertEqual(shown.returncode, 0, shown.stderr)
                self.assertEqual(json.loads(shown.stdout)['warnings'], forecast['warnings'])

    def test_short_tasks_are_quiet_and_forecast_only_excess_warns(self):
        # why: warn on per-task forecasts, never on a sum of reasonable tasks.
        # catches: warning on total duration or ignoring forecast_s on agent tasks.
        plan = {'tasks': [self.task('one', 7200), self.task('two', 7199)]}
        result = deliverable.simulate(plan, [], {}, now=10000, draws=100)
        self.assertEqual(result['warnings'], [])
        plan['tasks'][1]['seconds'] = 7201
        result = deliverable.simulate(plan, [], {}, now=10000, draws=100)
        self.assertEqual(len(result['warnings']), 1)
        self.assertIn('task two:', result['warnings'][0])

    def test_missing_running_start_is_a_clear_plan_error(self):
        # why: malformed running tasks should be diagnosable without a traceback.
        # catches: indexing started_at without validating the running task.
        self.plan.write_text(json.dumps({'tasks': [self.task('broken-run', 60, status='running')]}))
        result = self.cli('eta', self.plan)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stderr, 'agentpace: task broken-run: running task needs a valid started_at\n')
