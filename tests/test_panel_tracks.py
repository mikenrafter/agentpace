"""Panel contracts through plan persistence and the production scheduler."""
import copy
import json
import tempfile
import unittest
from pathlib import Path

from agentpace import deliverable, local_runs, plan_state, run_forecast


class PanelTracks(unittest.TestCase):
    def plan(self):
        return dict(id='fixture', cwd='.', deliverables=[dict(id='ship', name='Ship', done_when='installed')],
                    tracks=[dict(id='build', name='Build', deliverable='ship'),
                            dict(id='install', name='Install', deliverable='ship', after=['build'])],
                    midpoints=[dict(id='built', name='Built', track='build', endpoint=True)],
                    tasks=[dict(id='compile', type='machine', seconds=120, basis='measured', track='build', midpoint='built'),
                           dict(id='install', type='wait', seconds=30, basis='owner', track='install')])

    def test_track_dependencies_reach_scheduler(self):
        # why: track after must affect real ETA, not just the panel grouping.
        # catches: ignoring track dependencies; independent tasks finish at 120 instead of 150.
        result = deliverable.simulate(self.plan(), [], {}, now=100, draws=100)
        self.assertEqual(result['commit'], 150)
        self.assertEqual(result['schedule']['tasks']['install']['start_s'], 120)

    def test_normalization_is_backward_compatible_and_pure(self):
        # why: old plans need one deliverable/track without rewriting the source.
        # catches: requiring new fields or mutating a plan during export.
        from agentpace import plan_layout
        old = dict(id='old', deliverable='Legacy', tasks=[dict(id='a', type='wait')])
        before = copy.deepcopy(old)
        layout = plan_layout.normalize(old)
        self.assertEqual(old, before)
        self.assertEqual([d['name'] for d in layout.get('deliverables', [])], ['Legacy'])
        self.assertEqual(layout['tasks'][0]['track'], layout['tracks'][0]['id'])

    def test_invalid_links_refused_before_persistence(self):
        # why: dangling references should not break a later ETA update.
        # catches: validating only at rendering time.
        plan = self.plan()
        plan['tasks'][0]['track'] = 'missing'
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'plan.json'
            with self.assertRaises(ValueError):
                plan_state.create(path, plan, now=0)
            self.assertFalse(path.exists())
            plan['tasks'][0]['track'] = 'build'
            plan_state.create(path, plan, now=0)
            self.assertTrue(path.exists())

    def test_overrun_tail_bounded_and_warned(self):
        # why: #118 must not turn an overrun into a multi-day conditional tail.
        # catches: capping only extrapolation, leaving supported long tails unbounded.
        plan = dict(tasks=[dict(id='long', type='wait', seconds=300000, basis='stated', status='running', started_at=0)])
        result = deliverable.simulate(plan, [], {}, now=1000, draws=100)
        self.assertLessEqual(result['p80'], 7200)
        self.assertTrue(any('tail capped' in warning for warning in result['warnings']))

    def test_long_history_screened_without_deleting_observations(self):
        # why: a seven-hour run must not set future P80; retain the raw measurement.
        # catches: filtering only stored observations, bypassed by plan completion history.
        rows = [local_runs.make_row(start=0,end=v,model='sol',kind='implementation',project='.',session=str(v)) for v in (60, 120, 25200)]
        query = local_runs.make_row(start=30000,end=30001,model='sol',kind='implementation',project='.',session='new')
        pairs = run_forecast.distribution(rows, query, 'reference')
        self.assertEqual(sorted(v for v, _ in pairs), [60, 120])
        self.assertEqual(rows[-1]['actual_s'], 25200)

    def test_panel_exports_real_hierarchy_and_safe_data(self):
        # why: exported scripts must preserve user text without HTML/script injection.
        # catches: interpolating unescaped JSON into executable scripts.
        from agentpace import panel_html
        plan = self.plan()
        plan['deliverables'][0]['name'] = '</script><img src=x>'
        result = deliverable.simulate(plan, [], {}, now=100, draws=100)
        html = panel_html.render(result, plan)
        self.assertNotIn('</script><img src=x>', html)
        self.assertIn('id="runnow"', html)
        self.assertIn('id="sheet"', html)
        self.assertIn('What Claude receives', html)
        self.assertEqual(json.loads(html.split('id="panel-data" type="application/json">')[1].split('</script>')[0])['now'], 100)
