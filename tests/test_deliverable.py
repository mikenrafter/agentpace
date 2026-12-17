"""Deliverable clocks and layered commitment policy."""
import unittest
from unittest import mock
from agentpace import deliverable as dl
from agentpace import run_forecast as rf


class DeliverableTest(unittest.TestCase):
    def test_dependency_clock(self):
        # why: independent tasks overlap, gates wait for both.
        # catches: adding all durations despite explicit dependencies.
        tasks=[{'id':'a'},{'id':'b'},{'id':'gate','depends_on':['a','b']}]
        self.assertEqual(dl.makespan(tasks,{'a':10,'b':20,'gate':5}),25)
        with self.assertRaises(ValueError):
            dl.makespan([{'id':'a','depends_on':['a']}],{'a':1})

    def test_layered_appetite(self):
        # why: release gates retain conservative cuts inside an aggressive pilot.
        # catches: overwriting per-task policy with a single global quantile.
        config={'risk_appetite':'balanced','projects':{'/demo':{'risk_appetite':'conservative'}}}
        plan={'cwd':'/demo','deliverable':'pilot-apk','risk_appetite':'aggressive'}
        self.assertEqual(dl.appetite(config,plan,{'id':'code'})[:2],('aggressive',.3))
        self.assertEqual(dl.appetite(config,plan,{'id':'gate','risk_appetite':'conservative'})[:2],('conservative',.5))
        self.assertEqual(dl.appetite(config,plan,{'id':'gate','commit_quantile':.45})[1],.45)

    def test_plan_cut_from_task_cuts(self):
        # why: commit is built from task cuts while slip is from whole-plan draws.
        # catches: treating a sum of P80s as the plan's P80.
        plan={'deliverable':'pilot-apk','tasks':[{'id':'compile','type':'machine','seconds':100,'basis':'measured fixture'},{'id':'wait','type':'wait','seconds':20,'basis':'stated fixture','depends_on':['compile'],'risk_appetite':'conservative'}]}
        result=dl.simulate(plan,[],{},draws=100)
        self.assertEqual((result['commit'],result['p50'],result['p80']),(120,120,120))
        self.assertEqual([t['appetite'] for t in result['tasks']],['aggressive','conservative'])

    def test_tradeoff_override_restores_gate(self):
        # why: --keep full-suite restores the measured gate and its time.
        # catches: listing a trade-off without actually changing the simulation.
        plan={'tasks':[{'id':'gate','type':'machine','seconds':100,'basis':'measured'}], 'tradeoffs':[{'id':'targeted','task':'gate','seconds':20,'basis':'measured targeted set','risk':'less coverage','protects':['full-suite'],'savings_s':80}], 'apply':['targeted']}
        short=dl.simulate(plan,[],{},draws=100)
        full=dl.simulate(plan,[],{},draws=100,keep=['full-suite'])
        self.assertEqual(short['p50'],20)
        self.assertEqual(short['tradeoffs'][0]['savings_s'],80)
        self.assertEqual(full['p50'],100)


class DrawCost(unittest.TestCase):
    def test_batch_quantiles_match_one_at_a_time(self):
        # why: draws read many quantiles of one distribution; the batch must equal each single read.
        # catches: an off-by-one on the cumulative threshold or a different tie rule.
        pairs=[(5,1),(1,2.5),(9,.25),(5,3),(2,1e-9),(7,1)]
        ranks=[0,1e-12,.1,.25,.5,.65,.9,.999,1]
        self.assertEqual(rf.weighted_quantiles(pairs,ranks),[rf.weighted_quantile(pairs,q) for q in ranks])

    def test_agent_draws_sort_the_distribution_once(self):
        # why: each draw re-sorted the whole reference distribution: 4000 sorts per task, ~8 s of eta.
        # catches: simulate going back to one weighted_quantile (one sort) per draw.
        from tests.test_calibration import obs
        rows=[obs('sol','implementation',age_days=1+i/10,actual=100+i,p80=200,run_id=f'run:{i}') for i in range(30)]
        plan={'cwd':'/demo','tasks':[{'id':'code','type':'agent','model':'sol','kind':'implementation'}]}
        with mock.patch.object(rf,'weighted_quantile',wraps=rf.weighted_quantile) as single:
            dl.simulate(plan,rows,{},draws=500)
        self.assertLess(single.call_count,500)

    def test_draws_order_the_plan_once(self):
        # why: each of the draws re-ran the dependency sort on an unchanged plan: ~3 s of a 4 s eta.
        # catches: schedule re-ordering the same tasks once per draw.
        plan={'tasks':[{'id':'a','type':'machine','seconds':10,'basis':'fixture'},{'id':'b','type':'machine','seconds':5,'basis':'fixture','depends_on':['a']}]}
        with mock.patch.object(dl,'ordered',wraps=dl.ordered) as order:
            result=dl.simulate(plan,[],{},draws=500)
        self.assertLess(order.call_count,500)
        self.assertEqual(result['p50'],15)


class DoneTaskTiming(unittest.TestCase):
    def test_recorded_actual_needs_no_end_stamp(self):
        # why: a done task recorded with only its measured duration (--took) is complete evidence.
        # catches: the ended_at fallback being evaluated even when actual_s is present (KeyError).
        plan={'tasks':[{'id':'build','type':'machine','seconds':100,'basis':'fixture','status':'done','started_at':1000,'actual_s':42},{'id':'ship','type':'machine','seconds':10,'basis':'fixture','depends_on':['build']}]}
        result=dl.simulate(plan,[],{},draws=100)
        self.assertEqual(result['p50'],10)

    def test_done_without_timing_is_not_history(self):
        # why: a task closed with no end stamp and no duration has no measured time to learn from.
        # catches: the history seeding inventing a duration, or crashing on the missing ended_at.
        plan={'tasks':[{'id':'build','type':'machine','seconds':100,'basis':'fixture','status':'done','started_at':1000},{'id':'ship','type':'machine','seconds':10,'basis':'fixture','depends_on':['build']}]}
        result=dl.simulate(plan,[],{},draws=100)
        self.assertEqual(result['p50'],10)
