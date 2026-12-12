"""Report calibration added in S9: the PIT in ten bins, coverage at ten levels, and P80 coverage
by decile of the actual duration.

All of it is descriptive. It comes from forecasts already drawn, never chooses a method and never
enters "Where agentpace loses". Only a forecast that carries its draws gets a PIT and levels; a
baseline's one number gets its coverage, the same at every level.
"""

import bisect
import json
import random
import unittest
from pathlib import Path
from unittest import mock

from agentpace import backtest, report
from agentpace import estimate as est
from agentpace.backtest import Forecast
from tests.synthetic import dataset

REPO = Path(__file__).resolve().parent.parent
LEVEL_KEYS = ["10", "20", "30", "40", "50", "60", "70", "80", "90", "95"]
NEW_KEYS = ["pit", "levels", "at_point", "deciles"]


def _small_run(rows, **kwargs):
    with (
        mock.patch.object(backtest, "CELL_DRAWS", 300),
        mock.patch.object(backtest, "PLAN_DRAWS", 200),
        mock.patch.object(backtest, "BOOTSTRAPS", 100),
    ):
        return backtest.run(rows, **kwargs)


def _drawn(actual, session, pit, levels=None):
    """A candidate's forecast with its PIT, and levels that bracket the actual."""
    levels = levels or tuple(actual * (1 + q) for _, q in backtest.CALIBRATION_LEVELS)
    return Forecast(levels[4], levels[7], levels[8], actual, session, pit=pit, levels=levels)


def _point(value, actual, session):
    return Forecast(value, value, value, actual, session)


def _scored(ours, point):
    found = {"shrunk": ours}
    found.update({name: point for name in backtest.BASELINES})
    return found


class Constants(unittest.TestCase):
    def test_the_levels_and_edges(self):
        self.assertEqual([label for label, _ in backtest.CALIBRATION_LEVELS], LEVEL_KEYS)
        levels = dict(backtest.CALIBRATION_LEVELS)
        self.assertEqual((levels["50"], levels["80"], levels["90"]), est.QUANTILES)
        self.assertEqual(levels["95"], 0.95)
        self.assertEqual(len(backtest.PIT_EDGES), 9)

    def test_a_pit_on_an_edge_falls_in_the_bin_above(self):
        edges = backtest.PIT_EDGES
        self.assertEqual(bisect.bisect_right(edges, 0.0), 0)
        self.assertEqual(bisect.bisect_right(edges, 400 / 4000), 1)
        self.assertEqual(bisect.bisect_right(edges, 0.0999), 0)
        self.assertEqual(bisect.bisect_right(edges, 2800 / 4000), 7)
        self.assertEqual(bisect.bisect_right(edges, 1.0), 9)

    def test_nothing_new_enters_the_losses(self):
        self.assertEqual(backtest.ERROR_METRICS, ("mape", "mdape", "male", "pinball"))


class Calibration(unittest.TestCase):
    def setUp(self):
        # Session "a" has three runs and session "b" one, so the weightings differ.
        self.ours = [
            _drawn(100, "a", 0.05),
            _drawn(100, "a", 0.1),
            _drawn(100, "a", 0.95),
            _drawn(400, "b", 1.0, levels=tuple(float(v) for v in range(10, 110, 10))),
        ]
        self.point = [_point(200, f.actual, f.session) for f in self.ours]
        self.found = backtest.calibration(_scored(self.ours, self.point), "shrunk")

    def test_keys_in_order(self):
        self.assertEqual(list(self.found), NEW_KEYS)
        self.assertEqual(list(self.found["pit"]), ["shrunk"])
        self.assertEqual(list(self.found["levels"]), ["shrunk"])
        self.assertEqual(list(self.found["at_point"]), list(backtest.BASELINES))
        self.assertEqual(list(self.found["levels"]["shrunk"]["row"]), LEVEL_KEYS)
        self.assertEqual(list(self.found["deciles"]), ["edges", "rows", "coverage80"])
        self.assertEqual(list(self.found["deciles"]["coverage80"]), ["shrunk", *backtest.BASELINES])

    def test_pit_bins_by_hand(self):
        pit = self.found["pit"]["shrunk"]
        expected_row = [25.0, 25.0, 0, 0, 0, 0, 0, 0, 0, 50.0]
        self.assertEqual(pit["row"], expected_row)
        # Each run of "a" weighs a third, "b"'s run one, over a total of two.
        third = 100 * ((1 / 3) / 2)
        last = 100 * ((1 / 3 + 1) / 2)
        for got, want in zip(pit["session"], [third, third, *[0] * 7, last], strict=True):
            self.assertAlmostEqual(got, want)

    def test_levels_by_hand(self):
        row = self.found["levels"]["shrunk"]["row"]
        # The runs of "a" sit under every level; "b"'s 400 s sits over every level up to 100 s.
        self.assertEqual(list(row.values()), [75.0] * 10)
        session = self.found["levels"]["shrunk"]["session"]
        self.assertEqual(list(session.values()), [50.0] * 10)

    def test_each_label_reads_its_own_level(self):
        # Levels 10 s to 100 s against an actual of 35 s: missed at 0.1 to 0.3, covered from 0.4.
        levels = tuple(float(v) for v in range(10, 110, 10))
        ours = [_drawn(35, "a", 0.3, levels=levels)]
        found = backtest.calibration(_scored(ours, [_point(35, 35, "a")]), "shrunk")
        expected = dict(zip(LEVEL_KEYS, [0.0] * 3 + [100.0] * 7, strict=True))
        for weighting in ("row", "session"):
            self.assertEqual(found["levels"]["shrunk"][weighting], expected)

    def test_a_point_baseline_gets_one_coverage_and_no_pit(self):
        for name in backtest.BASELINES:
            self.assertNotIn(name, self.found["pit"])
            self.assertNotIn(name, self.found["levels"])
            self.assertEqual(self.found["at_point"][name]["row"], 75.0)
            self.assertEqual(self.found["at_point"][name]["session"], 50.0)

    def test_a_three_quantile_forecast_without_draws_gets_deciles_only(self):
        three = [Forecast(100, 200, 300, f.actual, f.session) for f in self.ours]
        found = backtest.calibration(_scored(self.ours, three), "shrunk")
        self.assertEqual(found["at_point"], {})
        self.assertEqual(list(found["pit"]), ["shrunk"])
        self.assertEqual(list(found["deciles"]["coverage80"]), ["shrunk", *backtest.BASELINES])

    def test_no_random_number_is_drawn(self):
        with mock.patch.object(backtest.random, "Random", side_effect=AssertionError("drawn")):
            backtest.calibration(_scored(self.ours, self.point), "shrunk")


class Deciles(unittest.TestCase):
    def test_twenty_runs_two_per_decile(self):
        actuals = list(range(1, 21))
        ours = [Forecast(a, 10.5, 30, a, f"s{a}") for a in actuals]
        found = backtest._deciles({"x": ours}, ["x"])
        edges = [est.quantile([float(a) for a in actuals], t / 10) for t in range(1, 10)]
        self.assertEqual(found["edges"], edges)
        self.assertEqual(found["rows"], [2] * 10)
        # P80 is 10.5 s for every run: the five lowest deciles are covered, the rest are not.
        self.assertEqual(found["coverage80"]["x"], [100.0] * 5 + [0.0] * 5)

    def test_a_run_on_an_edge_counts_in_the_decile_below(self):
        ours = [Forecast(1, 1, 1, a, "s") for a in [1.0] * 10 + [2.0] * 10]
        found = backtest._deciles({"x": ours}, ["x"])
        self.assertEqual(found["edges"], [1.0] * 4 + [1.5] + [2.0] * 4)
        # Every 1 s run is at the first edge, every 2 s run at the sixth.
        self.assertEqual(found["rows"], [10, 0, 0, 0, 0, 10, 0, 0, 0, 0])
        self.assertEqual(found["coverage80"]["x"], [100.0, *[None] * 4, 0.0, *[None] * 4])
        lines = report._calibration_period(
            "T.", {"pit": {}, "levels": {}, "at_point": {}, "deciles": found}
        )
        self.assertIn("| 2 | 1 s to 1 s | 0 | n/a |", lines)
        self.assertIn("| 6 | 2 s to 2 s | 10 | 0.0% |", lines)
        self.assertIn("| 10 | over 2 s | 0 | n/a |", lines)

    def test_edge_labels(self):
        self.assertEqual(report._edge(89.4), "89 s")
        self.assertEqual(report._edge(90), "1.5 min")
        self.assertEqual(report._edge(5399), "90.0 min")
        self.assertEqual(report._edge(5400), "1.5 h")
        edges = [10.0, 20, 30, 40, 50, 60, 70, 80, 600]
        self.assertEqual(report._decile_label(edges, 0), "up to 10 s")
        self.assertEqual(report._decile_label(edges, 1), "10 s to 20 s")
        self.assertEqual(report._decile_label(edges, 9), "over 10.0 min")


class Streams(unittest.TestCase):
    """Each candidate's forecasts and stream are those `est.cell_quantiles` gave before."""

    @classmethod
    def setUpClass(cls):
        rows = dataset(sessions=60, runs_per_session=8, weeks=6)
        cls.fold = backtest.time_folds(rows)[-1]

    def test_the_same_quantiles_and_the_same_random_state(self):
        for method in est.METHODS:
            with self.subTest(method=method.name):
                ours, theirs = random.Random(f"x:{method.name}"), random.Random(f"x:{method.name}")
                with mock.patch.object(backtest, "CELL_DRAWS", 300):
                    found = backtest._candidate(method.name, False)(self.fold, ours)
                model = est.fit(self.fold.train, method.name, False)
                cache = {}
                expected = []
                for row in backtest._completed(self.fold.test):
                    query = {name: row[name] for name in ("task_kind", "risk", "model", "size")}
                    key = tuple(query.values())
                    if key not in cache:
                        cache[key] = est.cell_quantiles(model, query, 300, theirs)
                    expected.append(cache[key])
                self.assertEqual([(f.p50, f.p80, f.p90) for f in found], expected)
                self.assertEqual(ours.getstate(), theirs.getstate())

    def test_pit_and_levels_come_from_the_same_draws(self):
        method = est.DEFAULT_METHOD
        with mock.patch.object(backtest, "CELL_DRAWS", 300):
            found = backtest._candidate(method, False)(self.fold, random.Random(7))
        model = est.fit(self.fold.train, method, False)
        rng, cache = random.Random(7), {}
        for row, forecast in zip(backtest._completed(self.fold.test), found, strict=True):
            query = {name: row[name] for name in ("task_kind", "risk", "model", "size")}
            key = tuple(query.values())
            if key not in cache:
                cache[key] = est.cell_distribution(model, query, 300, rng)
            draws = cache[key]
            self.assertEqual(forecast.pit, bisect.bisect_right(draws, row["duration_s"]) / 300)
            levels = [est.quantile(draws, q) for _, q in backtest.CALIBRATION_LEVELS]
            self.assertEqual(list(forecast.levels), levels)
            self.assertEqual(
                (forecast.levels[4], forecast.levels[7], forecast.levels[8]),
                (forecast.p50, forecast.p80, forecast.p90),
            )

    def test_a_draw_equal_to_the_actual_counts_as_at_or_under(self):
        row = dict(backtest._completed(self.fold.test)[0], duration_s=2)
        fold = backtest.Fold(self.fold.name, self.fold.train, [row])
        with mock.patch.object(est, "cell_distribution", return_value=[1.0, 2.0, 3.0, 4.0]):
            (found,) = backtest._candidate(est.DEFAULT_METHOD, False)(fold, random.Random(1))
        self.assertEqual(found.pit, 0.5)

    def test_a_baseline_carries_no_draws(self):
        forecasts = backtest._baselines()["global-median"](self.fold, random.Random(1))
        self.assertTrue(all(f.pit is None and f.levels == () for f in forecasts))


class FullRun(unittest.TestCase):
    """Ten sessions of eight runs in each of six weeks, cut after W04, so the holdout runs."""

    @classmethod
    def setUpClass(cls):
        cls.rows = dataset(sessions=60, runs_per_session=8, weeks=6)
        cls.result = _small_run(cls.rows, selection_last_week="2026-W04")
        cls.text = report.markdown(cls.result)

    def test_the_new_key_sits_last_in_the_report(self):
        self.assertEqual(list(self.result)[-2:], ["losses", "calibration"])
        self.assertEqual(self.result["locked"]["status"], "ok")
        self.assertEqual(list(self.result["calibration"]), ["time", "locked"])
        self.assertNotIn("calibration", self.result["splits"]["time"])
        self.assertNotIn("calibration", self.result["locked"])

    def test_no_holdout_entry_without_holdout_results(self):
        early = [r for r in self.rows if r["week"] <= "2026-W04"]
        found = _small_run(early, selection_last_week="2026-W04")
        self.assertNotEqual(found["locked"]["status"], "ok")
        self.assertEqual(list(found["calibration"]), ["time"])
        self.assertEqual(found["calibration"]["time"], self.result["calibration"]["time"])
        text = report.markdown(found)
        section = text.split("## Calibration across the range")[1].split("\n## ")[0]
        self.assertIn(f"Locked holdout: {found['locked']['status']}.", section)

    def test_calibration_scores_the_forecasts_the_tables_score(self):
        winner = self.result["selection"]["winner"]
        time = self.result["splits"]["time"]
        folds = backtest.time_folds(self.rows)
        with mock.patch.object(backtest, "CELL_DRAWS", 300):
            per_fold = backtest._forecast_folds(folds, False, backtest.SEED)
        selection = backtest._pooled(per_fold, range(len(time["folds"])))
        locked = backtest._pooled(per_fold, range(len(time["folds"]), len(folds)))
        found = self.result["calibration"]
        self.assertEqual(found["time"], backtest.calibration(selection, winner))
        self.assertEqual(found["locked"], backtest.calibration(locked, winner))

    def test_levels_at_the_three_quantiles_are_the_tables_coverage(self):
        winner = self.result["selection"]["winner"]
        for period, part in (
            ("time", self.result["splits"]["time"]),
            ("locked", self.result["locked"]),
        ):
            tables = part["tracks"]["pre-run"]
            found = self.result["calibration"][period]
            for weighting in ("row", "session"):
                levels = found["levels"][winner][weighting]
                for label in ("50", "80", "90"):
                    self.assertEqual(levels[label], tables[winner][weighting][f"coverage{label}"])
                for name in backtest.BASELINES:
                    m = tables[name][weighting]
                    self.assertEqual(found["at_point"][name][weighting], m["coverage50"])
                    self.assertEqual(m["coverage50"], m["coverage90"])

    def test_every_other_key_equals_a_run_without_calibration(self):
        stripped = json.loads(report.to_json(self.result))
        del stripped["calibration"]
        with mock.patch.object(backtest, "calibration", return_value=None):
            bare = _small_run(self.rows, selection_last_week="2026-W04")
        del bare["calibration"]
        self.assertEqual(stripped, json.loads(report.to_json(bare)))

    def test_nothing_new_enters_the_losses(self):
        for entry in self.result["losses"]:
            self.assertIn(entry["metric"], (*backtest.ERROR_METRICS, "coverage80"))

    def test_the_section_sits_after_the_log_scale_and_before_the_losses(self):
        title = "## Calibration across the range"
        self.assertLess(self.text.index("## Loss on the log scale"), self.text.index(title))
        self.assertLess(self.text.index(title), self.text.index("## Where agentpace loses"))
        section = self.text[self.text.index(title) : self.text.index("## Where agentpace loses")]
        self.assertIn(
            'They never choose the method, and they are not counted under "Where agentpace loses".',
            section,
        )
        self.assertIn("so they have no PIT and no levels of their own", section)
        self.assertIn("conditioned on the outcome", section)
        folds = ", ".join(self.result["splits"]["time"]["folds"])
        self.assertIn(f"Selection folds, weeks {folds}. PIT,", section)
        self.assertIn("Locked holdout, weeks 2026-W05, 2026-W06. PIT,", section)
        self.assertEqual(section.count("| 0 to 0.1 |"), 2)
        self.assertEqual(section.count("| 0.9 | 0.95 |"), 2)
        self.assertEqual(section.count("| Baseline | Each session counts equally |"), 2)
        self.assertEqual(section.count("| Decile | Actual duration | Runs |"), 2)

    def test_printed_values_come_from_the_stored_numbers(self):
        stored = json.loads(report.to_json(self.result))
        winner = stored["selection"]["winner"]
        found = stored["calibration"]["time"]
        cells = " | ".join(f"{v:.1f}%" for v in found["levels"][winner]["session"].values())
        self.assertIn(f"| Each session counts equally | {cells} |", self.text)
        cells = " | ".join(f"{v:.1f}%" for v in found["pit"][winner]["row"])
        self.assertIn(f"| Each run counts equally | {cells} |", self.text)

    def test_a_holdout_without_results_says_so(self):
        locked = {"status": "not enough data (3 of 20 sessions with 5+ runs)", "folds": []}
        stored = json.loads(report.to_json(self.result))
        lines = report._calibration_section(
            stored["splits"]["time"], locked, stored["calibration"], "shrunk"
        )
        self.assertEqual(
            lines[-2], "Locked holdout: not enough data (3 of 20 sessions with 5+ runs)."
        )
        self.assertEqual("\n".join(lines).count("| Decile |"), 1)


class Published(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.stored = json.loads((REPO / "docs" / "backtest.json").read_text(encoding="utf-8"))

    def test_the_published_calibration_is_there(self):
        winner = self.stored["selection"]["winner"]
        self.assertEqual(list(self.stored)[-2:], ["losses", "calibration"])
        for period, part in (
            ("time", self.stored["splits"]["time"]),
            ("locked", self.stored["locked"]),
        ):
            found = self.stored["calibration"][period]
            self.assertEqual(list(found), NEW_KEYS)
            self.assertEqual(list(found["pit"]), [winner])
            self.assertEqual(list(found["levels"]), [winner])
            self.assertEqual(list(found["at_point"]), list(backtest.BASELINES))
            self.assertEqual(len(found["pit"][winner]["session"]), 10)
            self.assertEqual(sum(found["deciles"]["rows"]), part["rows"])
            tables = part["tracks"]["pre-run"][winner]["session"]
            for label in ("50", "80", "90"):
                self.assertEqual(
                    found["levels"][winner]["session"][label], tables[f"coverage{label}"]
                )


if __name__ == "__main__":
    unittest.main()
