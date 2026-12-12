"""The two seams in `estimate`: `simulate` and `cell_distribution` give the same numbers as the
functions they sit under, at fixed seeds, and leave the random stream where those leave it."""

import random
import unittest

from agentpace import estimate as est
from agentpace.estimate import Task
from tests.synthetic import dataset

PLAN = [
    Task("a", "feature"),
    Task("b", "review", risk="low", depends_on=("a",)),
    Task("c", "docs"),
    Task("d", "migration", risk="high", depends_on=("b", "c")),
]
QUERIES = [
    {"task_kind": "feature", "risk": "normal", "model": "claude-opus-5-5"},
    {"task_kind": "review", "risk": "low", "model": None},
    {"task_kind": "migration", "risk": "high", "model": "claude-opus-5-5"},
]


class Simulate(unittest.TestCase):
    def setUp(self):
        self.model = est.fit(dataset())

    def test_plan_equals_estimate(self):
        for seed in (1, 7, 42):
            for cap in (1, 3):
                with self.subTest(seed=seed, cap=cap):
                    plan, _ = est.simulate(self.model, PLAN, cap, 500, seed)
                    self.assertEqual(plan, est.estimate(self.model, PLAN, cap, 500, seed))

    def test_totals_are_sorted_and_give_the_plan_quantiles(self):
        for seed in (1, 7):
            with self.subTest(seed=seed):
                plan, totals = est.simulate(self.model, PLAN, 2, 400, seed)
                self.assertEqual(len(totals), 400)
                self.assertEqual(totals, sorted(totals))
                self.assertEqual(
                    (plan.p50, plan.p80, plan.p90),
                    tuple(est.quantile(totals, q) for q in est.QUANTILES),
                )

    def test_refusals_unchanged(self):
        with self.assertRaises(ValueError):
            est.simulate(self.model, PLAN, 0, 500, 1)
        with self.assertRaises(ValueError):
            est.simulate(self.model, [], 1, 500, 1)
        with self.assertRaises(ValueError):
            est.simulate(self.model, PLAN, 1, 99, 1)


class CellDistribution(unittest.TestCase):
    def setUp(self):
        self.model = est.fit(dataset())

    def test_quantiles_read_from_the_distribution(self):
        for seed in (1, 9):
            for query in QUERIES:
                with self.subTest(seed=seed, query=query):
                    values = est.cell_distribution(self.model, query, 300, random.Random(seed))
                    self.assertEqual(len(values), 300)
                    self.assertEqual(values, sorted(values))
                    self.assertEqual(
                        est.cell_quantiles(self.model, query, 300, random.Random(seed)),
                        tuple(est.quantile(values, q) for q in est.QUANTILES),
                    )

    def test_same_random_calls_in_the_same_order(self):
        # The backtest shares one stream across many cells: both paths must leave it in one state.
        via_distribution = random.Random(5)
        via_quantiles = random.Random(5)
        for query in QUERIES:
            values = est.cell_distribution(self.model, query, 200, via_distribution)
            self.assertEqual(
                est.cell_quantiles(self.model, query, 200, via_quantiles),
                tuple(est.quantile(values, q) for q in est.QUANTILES),
            )
        self.assertEqual(via_distribution.getstate(), via_quantiles.getstate())


if __name__ == "__main__":
    unittest.main()
