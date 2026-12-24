"""Report scores added in S8: log-scale pinball, skill, and each week's coverage interval.

All of them are descriptive. They come from forecasts already drawn, or from a stream of their
own, never choose a method, and never enter "Where agentpace loses".
"""

import json
import math
import random
import unittest
from pathlib import Path
from unittest import mock

from agentpace import backtest, report
from agentpace.backtest import Forecast
from tests.synthetic import dataset

REPO = Path(__file__).resolve().parent.parent
LEVEL_KEYS = ["pinball50", "pinball80", "pinball90", "pinball"]
SKILL_KEYS = ["skill50", "skill80", "skill90", "skill"]


def _small_run(rows, **kwargs):
    with (
        mock.patch.object(backtest, "CELL_DRAWS", 300),
        mock.patch.object(backtest, "PLAN_DRAWS", 200),
        mock.patch.object(backtest, "BOOTSTRAPS", 100),
    ):
        return backtest.run(rows, **kwargs)


def _point(value, actual, session):
    return Forecast(value, value, value, actual, session)


def _scored(ours, median):
    """Every name `log_scale` scores, with the baselines other than the median equal to it."""
    found = {"shrunk": ours}
    found.update({name: median for name in backtest.BASELINES})
    return found


class LogPinball(unittest.TestCase):
    def test_hand_values(self):
        forecast = _point(50, 100, "s")
        self.assertAlmostEqual(backtest._log_pinball(forecast, 50, 0.9), 0.9 * math.log(2))
        self.assertAlmostEqual(backtest._log_pinball(forecast, 200, 0.9), 0.1 * math.log(2))
        self.assertEqual(backtest._log_pinball(forecast, 100, 0.5), 0.0)

    def test_the_same_factor_costs_the_same_at_any_length(self):
        short = backtest._log_pinball(_point(30, 60, "s"), 30, 0.8)
        long = backtest._log_pinball(_point(1800, 3600, "s"), 1800, 0.8)
        self.assertAlmostEqual(short, long)


class LogScale(unittest.TestCase):
    def setUp(self):
        # Session "a" has three runs and session "b" one, so the weightings differ.
        self.ours = [
            Forecast(100, 200, 300, 100, "a"),
            Forecast(100, 200, 300, 100, "a"),
            Forecast(100, 200, 300, 100, "a"),
            Forecast(100, 200, 300, 400, "b"),
        ]
        self.median = [_point(200, f.actual, f.session) for f in self.ours]
        self.found = backtest.log_scale(_scored(self.ours, self.median), "shrunk")

    def test_the_shipped_method_and_every_baseline_in_order(self):
        self.assertEqual(list(self.found), ["shrunk", *backtest.BASELINES])
        for scores in self.found.values():
            self.assertEqual(list(scores), ["row", "session"])
            for weighting in scores.values():
                self.assertEqual(list(weighting), LEVEL_KEYS + SKILL_KEYS)

    def test_the_sum_is_the_three_levels(self):
        for scores in self.found.values():
            for m in scores.values():
                self.assertAlmostEqual(
                    m["pinball"], m["pinball50"] + m["pinball80"] + m["pinball90"]
                )

    def test_values_by_hand(self):
        log4, log2 = math.log(4), math.log(2)
        # Each run at "a" is exact at 0.5 and over-forecast at 0.8 and 0.9; "b" is under.
        a = {"pinball50": 0.0, "pinball80": 0.2 * log2, "pinball90": 0.1 * math.log(3)}
        b = {"pinball50": 0.5 * log4, "pinball80": 0.8 * log2, "pinball90": 0.9 * math.log(4 / 3)}
        for key in ("pinball50", "pinball80", "pinball90"):
            row = (3 * a[key] + b[key]) / 4
            session = (a[key] + b[key]) / 2
            self.assertAlmostEqual(self.found["shrunk"]["row"][key], row, msg=key)
            self.assertAlmostEqual(self.found["shrunk"]["session"][key], session, msg=key)

    def test_skill_is_one_minus_the_loss_over_the_global_medians(self):
        median = self.found["global-median"]
        for weighting in ("row", "session"):
            for loss, skill in zip(LEVEL_KEYS, SKILL_KEYS, strict=True):
                ours = self.found["shrunk"][weighting]
                expected = 1 - ours[loss] / median[weighting][loss]
                self.assertAlmostEqual(ours[skill], expected, msg=(weighting, skill))
                self.assertEqual(median[weighting][skill], 0.0)

    def test_a_perfect_forecast_has_skill_one(self):
        exact = [Forecast(f.actual, f.actual, f.actual, f.actual, f.session) for f in self.ours]
        found = backtest.log_scale(_scored(exact, self.median), "shrunk")
        for m in found["shrunk"].values():
            self.assertEqual([m[key] for key in LEVEL_KEYS], [0.0] * 4)
            self.assertEqual([m[key] for key in SKILL_KEYS], [1.0] * 4)

    def test_no_skill_when_the_global_median_has_no_loss(self):
        exact = [_point(f.actual, f.actual, f.session) for f in self.ours]
        found = backtest.log_scale(_scored(self.ours, exact), "shrunk")
        for m in found["shrunk"].values():
            self.assertEqual([m[key] for key in SKILL_KEYS], [None] * 4)
        lines = report._log_rows(json.loads(report.to_json(found)), "session")
        self.assertIn("| n/a | n/a | n/a | n/a |", lines[2])

    def test_no_random_number_is_drawn(self):
        with mock.patch.object(backtest.random, "Random", side_effect=AssertionError("drawn")):
            backtest.log_scale(_scored(self.ours, self.median), "shrunk")


class FullRun(unittest.TestCase):
    """Ten sessions of eight runs in each of six weeks, cut after W04, so the holdout runs."""

    @classmethod
    def setUpClass(cls):
        cls.rows = dataset(sessions=60, runs_per_session=8, weeks=6)
        cls.result = _small_run(cls.rows, selection_last_week="2026-W04")
        early = [r for r in cls.rows if r["week"] <= "2026-W04"]
        cls.without_later = _small_run(early, selection_last_week="2026-W04")
        cls.text = report.markdown(cls.result)

    def test_the_new_keys_sit_last_where_they_were_added(self):
        time = self.result["splits"]["time"]
        self.assertEqual(list(time)[-2:], ["by_week", "log_scale"])
        self.assertEqual(self.result["locked"]["status"], "ok")
        self.assertEqual(list(self.result["locked"])[-1], "log_scale")
        for week in time["by_week"]:
            self.assertEqual(list(week)[-1], "coverage80_session_interval")

    def test_log_scale_scores_the_forecasts_the_tables_score(self):
        winner = self.result["selection"]["winner"]
        time = self.result["splits"]["time"]
        self.assertEqual(list(time["log_scale"]), [winner, *backtest.BASELINES])
        self.assertEqual(list(self.result["locked"]["log_scale"]), [winner, *backtest.BASELINES])
        folds = backtest.time_folds(self.rows)
        with mock.patch.object(backtest, "CELL_DRAWS", 300):
            per_fold = backtest._forecast_folds(folds, False, backtest.SEED)
        selection = backtest._pooled(per_fold, range(len(time["folds"])))
        locked = backtest._pooled(per_fold, range(len(time["folds"]), len(folds)))
        self.assertEqual(time["log_scale"], backtest.log_scale(selection, winner))
        self.assertEqual(self.result["locked"]["log_scale"], backtest.log_scale(locked, winner))

    def test_each_week_interval_has_its_own_named_stream_and_brackets_the_point(self):
        winner = self.result["selection"]["winner"]
        folds = backtest.time_folds(self.rows)
        with mock.patch.object(backtest, "CELL_DRAWS", 300):
            per_fold = backtest._forecast_folds(folds, False, backtest.SEED)
        weeks = {w["week"]: w for w in self.result["splits"]["time"]["by_week"]}
        for i, fold in enumerate(folds):
            covered = backtest.session_means(per_fold[winner][i], backtest._covered("p80"))
            rng = random.Random(f"{backtest.SEED}:week-coverage:{fold.name}")
            with mock.patch.object(backtest, "BOOTSTRAPS", 100):
                expected = backtest.mean_interval(covered, rng)
            week = weeks[fold.name]
            self.assertEqual(week["coverage80_session_interval"], expected, fold.name)
            low, high = expected
            self.assertTrue(low <= week["coverage80_session"] <= high, fold.name)

    def test_later_weeks_move_no_earlier_interval_or_selection_score(self):
        a, b = self.result["splits"]["time"], self.without_later["splits"]["time"]
        self.assertEqual(report.to_json(a["log_scale"]), report.to_json(b["log_scale"]))
        kept = len(b["by_week"])
        self.assertEqual(report.to_json(a["by_week"][:kept]), report.to_json(b["by_week"]))

    def test_every_other_key_equals_a_run_without_the_scores(self):
        stripped = json.loads(report.to_json(self.result))
        del stripped["splits"]["time"]["log_scale"]
        del stripped["locked"]["log_scale"]
        for week in stripped["splits"]["time"]["by_week"]:
            del week["coverage80_session_interval"]

        def by_week(folds, per_fold, winner, last, seed):
            return [
                {k: v for k, v in week.items() if k != "coverage80_session_interval"}
                for week in original(folds, per_fold, winner, last, seed)
            ]

        original = backtest.by_week
        with (
            mock.patch.object(backtest, "log_scale", return_value=None),
            mock.patch.object(backtest, "by_week", side_effect=by_week),
        ):
            bare = _small_run(self.rows, selection_last_week="2026-W04")
        del bare["splits"]["time"]["log_scale"]
        del bare["locked"]["log_scale"]
        self.assertEqual(stripped, json.loads(report.to_json(bare)))

    def test_nothing_new_enters_the_losses_or_the_metrics(self):
        self.assertEqual(backtest.ERROR_METRICS, ("mape", "mdape", "male", "pinball"))
        for entry in self.result["losses"]:
            self.assertIn(entry["metric"], (*backtest.ERROR_METRICS, "coverage80"))

    def test_the_section_sits_after_the_holdout_and_before_the_losses(self):
        title = "## Loss on the log scale"
        self.assertLess(self.text.index("## Locked holdout"), self.text.index(title))
        self.assertLess(self.text.index(title), self.text.index("## Where agentpace loses"))
        section = self.text[self.text.index(title) : self.text.index("## Where agentpace loses")]
        self.assertIn(
            'They never choose the method, and they are not counted under "Where agentpace loses".',
            section,
        )
        folds = ", ".join(self.result["splits"]["time"]["folds"])
        self.assertIn(f"Selection folds, weeks {folds}. Each session counts equally:", section)
        self.assertIn(
            "Locked holdout, weeks 2026-W05, 2026-W06. Each session counts equally:", section
        )
        self.assertEqual(section.count("| Method | Loss at 0.5 |"), 4)
        self.assertIn("| global-median |", section)

    def test_the_week_table_prints_each_interval(self):
        section = self.text.split("## Time split, week by week")[1].split("\n## ")[0]
        self.assertIn("not an exact binomial one", section)
        self.assertIn("| P80 cov., per session | 95% interval | P80 cov., per run |", section)
        stored = json.loads(report.to_json(self.result))
        for week in stored["splits"]["time"]["by_week"]:
            low, high = week["coverage80_session_interval"]
            self.assertIn(
                f"| {week['coverage80_session']:.0f}% | {low:.0f}% to {high:.0f}% |", section
            )

    def test_a_holdout_without_results_says_so(self):
        locked = {"status": "not enough data (3 of 20 sessions with 5+ runs)", "folds": []}
        lines = report._log_section(self.result["splits"]["time"], locked)
        self.assertEqual(
            lines[-2], "Locked holdout: not enough data (3 of 20 sessions with 5+ runs)."
        )
        self.assertEqual("\n".join(lines).count("| Method | Loss at 0.5 |"), 2)


class Published(unittest.TestCase):
    """The committed report carries the scores, and the README's count of losses still holds."""

    @classmethod
    def setUpClass(cls):
        cls.stored = json.loads((REPO / "docs" / "backtest.json").read_text(encoding="utf-8"))

    def test_the_published_scores_are_there(self):
        winner = self.stored["selection"]["winner"]
        for found in (
            self.stored["splits"]["time"]["log_scale"],
            self.stored["locked"]["log_scale"],
        ):
            self.assertEqual(list(found), [winner, *backtest.BASELINES])
            for weighting in found["global-median"].values():
                self.assertEqual([weighting[key] for key in SKILL_KEYS], [0.0] * 4)
        for week in self.stored["splits"]["time"]["by_week"]:
            low, high = week["coverage80_session_interval"]
            self.assertTrue(low <= week["coverage80_session"] <= high, week["week"])

    def test_the_readme_loss_count_matches(self):
        text = (REPO / "README.md").read_text(encoding="utf-8")
        claim = f"<!-- claim:loss_count -->{len(self.stored['losses'])}<!-- /claim -->"
        self.assertIn(claim, text)


if __name__ == "__main__":
    unittest.main()
