"""The token forecast added in S10: its fixed definition and its section in the backtest report.

Tokens are a second target from the same pre-run fields. The fit runs on copies of the rows, so no
token value reaches a duration fit and no duration stream moves. The report section is
descriptive: it chooses nothing and never enters "Where agentpace loses".
"""

import copy
import json
import math
import random
import unittest
from pathlib import Path
from unittest import mock

from agentpace import backtest, report, tokens
from agentpace import estimate as est
from tests.synthetic import dataset, row

REPO = Path(__file__).resolve().parent.parent
PERIOD_KEYS = ["folds", "status", "runs", "sessions"]
TOP_KEYS = ["method", "harness", "public_last_week", "forward_weeks", "time", "locked", "medians"]
READERS = (
    "Each reader counts tokens its own way. The Claude Code reader leaves cache reads and writes "
    "out; the Codex reader subtracts nothing for cached input, and Codex's source counts cached "
    "input inside `input_tokens` (`openai/codex` at `ef5c017`). The median run holds "
)
POOLED = (
    "apart only at the model level, so a cell that leans on its kind is scored in mixed counts."
)


def _small_run(rows, **kwargs):
    with (
        mock.patch.object(backtest, "CELL_DRAWS", 300),
        mock.patch.object(backtest, "PLAN_DRAWS", 200),
        mock.patch.object(backtest, "BOOTSTRAPS", 100),
    ):
        return backtest.run(rows, **kwargs)


def _with_tokens(rows, seed=3):
    """Token counts that vary with the duration and with noise of their own."""
    rng = random.Random(seed)
    found = copy.deepcopy(rows)
    for item in found:
        item["tokens"] = max(1, round(item["duration_s"] * 40 * math.exp(rng.gauss(0, 0.6))))
    return found


def _rows(count=40, value=1000, **overrides):
    return [
        row(batch=f"{i % 8:012x}", week=f"2026-W{i % 4 + 1:02d}", tokens=value, **overrides)
        for i in range(count)
    ]


class Recorded(unittest.TestCase):
    def test_only_completed_runs_with_a_positive_whole_count(self):
        self.assertTrue(tokens.recorded(row(tokens=1)))
        for kept_out in (
            row(tokens=0),
            row(tokens=-5),
            row(tokens=True),
            row(tokens=12.0),
            row(tokens=None),
            row(tokens=1000, outcome="failed"),
            row(tokens=1000, outcome="unknown"),
        ):
            self.assertFalse(tokens.recorded(kept_out), kept_out)
        missing = row()
        del missing["tokens"]
        self.assertFalse(tokens.recorded(missing))


class Fit(unittest.TestCase):
    def test_the_rows_passed_in_are_not_changed(self):
        rows = _with_tokens(dataset(sessions=12, weeks=3))
        before = copy.deepcopy(rows)
        tokens.fit(rows)
        self.assertEqual(rows, before)

    def test_it_is_the_shipped_fit_on_tokens_of_recorded_runs(self):
        rows = _with_tokens(dataset(sessions=12, weeks=3))
        rows[0]["tokens"] = 0
        del rows[1]["tokens"]
        rows[2]["outcome"] = "failed"
        model = tokens.fit(rows)
        copies = [{**r, "duration_s": r["tokens"]} for r in rows if tokens.recorded(r)]
        expected = est.fit(copies, "shrunk")
        self.assertEqual(tokens.METHOD, "shrunk")
        self.assertEqual(model.method.name, "shrunk")
        self.assertEqual(model.rows_used, len(rows) - 3)
        self.assertEqual(model.root.mu, expected.root.mu)
        self.assertEqual(model.session_effects, expected.session_effects)
        self.assertEqual(model.root.mu, est.fit(copies).root.mu)
        self.assertAlmostEqual(
            model.root.mean,
            sum(math.log(r["tokens"]) for r in copies) / len(copies),
        )

    def test_too_few_recorded_runs_is_refused(self):
        rows = _rows(count=est.MIN_ROWS - 1) + _rows(count=5, value=0)
        with self.assertRaises(ValueError):
            tokens.fit(rows)


class Totals(unittest.TestCase):
    def test_a_plan_is_the_sum_of_its_tasks(self):
        # One token count everywhere: no spread, no session effect, every task exactly 1000.
        model = tokens.fit(_rows())
        plan = [est.Task(str(i), "feature", model="claude-opus-5-5") for i in range(3)]
        found = tokens.totals(model, plan, 100, 1)
        self.assertEqual(len(found), 100)
        for value in found:
            self.assertAlmostEqual(value, 3000.0)

    def test_the_draws_by_hand_on_its_own_stream(self):
        model = tokens.fit(_with_tokens(dataset(sessions=24, weeks=3)))
        plan = [
            est.Task("a", "feature", model="claude-opus-5-5"),
            est.Task("b", "review", "low", model="claude-opus-5-5", depends_on=("a",)),
            est.Task("c", "feature", model="claude-opus-5-5"),
        ]
        draws, seed = 200, 11
        rng = random.Random(f"{seed}:tokens")
        located = {
            t.id: model.locate(
                {"task_kind": t.kind, "risk": t.risk, "model": t.model, "size": t.size}
            )
            for t in est.topological_order(plan)
        }
        shared = rng.choices(model.session_effects, k=draws)
        shift = {}
        for cell in located.values():
            if cell.label not in shift:
                shift[cell.label] = [rng.gauss(0.0, math.sqrt(cell.v)) for _ in range(draws)]
        expected = [0.0] * draws
        for task in est.topological_order(plan):
            cell = located[task.id]
            noise = cell.pool.draw(rng, draws)
            for i in range(draws):
                expected[i] += math.exp(
                    min(cell.mu + shift[cell.label][i] + shared[i] + noise[i], 30)
                )
        self.assertEqual(tokens.totals(model, plan, draws, seed), sorted(expected))

    def test_no_duration_draw_moves(self):
        rows = _with_tokens(dataset(sessions=24, weeks=3))
        model = est.fit(rows)
        plan = [est.Task("a", "feature", model="claude-opus-5-5")]
        before = est.simulate(model, plan, 1, 300, 5)
        tokens.forecast(rows, plan, seed=5, draws=300)
        self.assertEqual(est.simulate(model, plan, 1, 300, 5), before)

    def test_refusals(self):
        model = tokens.fit(_rows())
        with self.assertRaises(ValueError):
            tokens.totals(model, [], 100, 1)
        with self.assertRaises(ValueError):
            tokens.totals(model, [est.Task("a", "feature")], 99, 1)


class Forecast(unittest.TestCase):
    def test_the_range_and_where_it_was_learned(self):
        rows = _with_tokens(dataset(sessions=24, weeks=3))
        rows[0]["tokens"] = 0
        plan = [est.Task(str(i), "feature", model="claude-opus-5-5") for i in range(4)]
        found = tokens.forecast(rows, plan, seed=9, draws=400)
        totals = tokens.totals(tokens.fit(rows), plan, 400, 9)
        self.assertEqual(
            (found.p50, found.p80, found.p90), tuple(est.quantile(totals, q) for q in est.QUANTILES)
        )
        self.assertEqual(found.runs, len(rows) - 1)
        self.assertEqual((found.first_week, found.last_week), ("2026-W01", "2026-W03"))
        self.assertEqual((found.draws, found.seed), (400, 9))
        self.assertLess(found.p50, found.p80)
        self.assertLess(found.p80, found.p90)
        self.assertEqual(tokens.forecast(rows, plan, seed=9, draws=400), found)
        self.assertNotEqual(tokens.forecast(rows, plan, seed=10, draws=400), found)

    def test_the_defaults_are_the_estimates(self):
        rows = _rows()
        found = tokens.forecast(rows, [est.Task("a", "feature", model="claude-opus-5-5")])
        self.assertEqual((found.seed, found.draws), (est.DEFAULT_SEED, est.DEFAULT_DRAWS))


class FullRun(unittest.TestCase):
    """Ten sessions of eight runs in each of six weeks, cut after W04, so the holdout runs."""

    @classmethod
    def setUpClass(cls):
        cls.rows = _with_tokens(dataset(sessions=60, runs_per_session=8, weeks=6))
        cls.result = _small_run(cls.rows, selection_last_week="2026-W04")
        cls.stored = json.loads(report.to_json(cls.result))
        cls.text = report.markdown(cls.result)

    def test_the_new_key_sits_before_the_losses(self):
        self.assertEqual(list(self.result)[-3:], ["tokens", "losses", "calibration"])
        found = self.result["tokens"]
        self.assertEqual(list(found), TOP_KEYS)
        self.assertEqual(self.result["locked"]["status"], "ok")
        for period in ("time", "locked"):
            self.assertEqual(list(found[period]), PERIOD_KEYS)
            self.assertEqual(
                list(found[period]["runs"]), ["rows", "sessions", "results", "intervals"]
            )
            self.assertEqual(list(found[period]["sessions"]), ["sessions", "results", "intervals"])
            for part, weightings in (("runs", ["row", "session"]), ("sessions", ["row"])):
                results = found[period][part]["results"]
                self.assertEqual(list(results), ["agentpace", "global-median"])
                for scores in results.values():
                    self.assertEqual(list(scores), weightings)
                    for m in scores.values():
                        self.assertEqual(list(m), list(backtest.TOKEN_SCORES))
        self.assertEqual(found["time"]["folds"], self.result["splits"]["time"]["folds"])
        self.assertEqual(found["locked"]["folds"], self.result["locked"]["folds"])
        self.assertEqual(found["harness"], "claude-code")
        self.assertEqual(found["public_last_week"], "2026-W49")
        self.assertEqual(found["forward_weeks"], [])

    def test_every_other_key_equals_a_run_without_tokens(self):
        stripped = copy.deepcopy(self.stored)
        del stripped["tokens"]
        with mock.patch.object(backtest, "token_report", return_value=None):
            bare = _small_run(self.rows, selection_last_week="2026-W04")
        del bare["tokens"]
        self.assertEqual(stripped, json.loads(report.to_json(bare)))

    def test_no_token_value_reaches_a_duration_number(self):
        without = copy.deepcopy(self.rows)
        for item in without:
            del item["tokens"]
        found = _small_run(without, selection_last_week="2026-W04")
        self.assertEqual(
            found["tokens"]["time"]["status"], "could not run (no scored run recorded tokens)"
        )
        stripped = copy.deepcopy(self.stored)
        del stripped["tokens"]
        other = json.loads(report.to_json(found))
        del other["tokens"]
        self.assertEqual(stripped, other)
        self.assertEqual(found["tokens"]["time"]["folds"], [])
        self.assertIn(
            "Selection folds. Could not run (no scored run recorded tokens).",
            report.markdown(found),
        )

    def test_the_forecasts_are_the_definitions(self):
        folds = backtest.time_folds(self.rows)
        fold = folds[-1]
        with (
            mock.patch.object(backtest, "CELL_DRAWS", 300),
            mock.patch.object(backtest, "PLAN_DRAWS", 200),
        ):
            runs, sessions, _ = backtest.token_forecasts([fold], backtest.SEED, "claude-code")
        scored = [r for r in fold.test if tokens.recorded(r)]
        self.assertEqual(len(runs["agentpace"]), len(scored))
        first = scored[0]
        one = tokens.forecast(
            fold.train,
            [est.Task("1", first["task_kind"], first["risk"], model=first["model"])],
            backtest.SEED,
            300,
        )
        self.assertEqual((runs["agentpace"][0].p50, runs["agentpace"][0].p90), (one.p50, one.p90))
        self.assertEqual(runs["agentpace"][0].actual, first["tokens"])
        batch = sessions["agentpace"][0].session
        members = [r for r in scored if r["batch"] == batch]
        plan = [
            est.Task(str(i), r["task_kind"], r["risk"], model=r["model"])
            for i, r in enumerate(members)
        ]
        whole = tokens.forecast(fold.train, plan, backtest.SEED, 200)
        ours = sessions["agentpace"][0]
        self.assertEqual((ours.p50, ours.p80, ours.p90), (whole.p50, whole.p80, whole.p90))
        self.assertEqual(ours.actual, sum(r["tokens"] for r in members))
        trained = sorted(float(r["tokens"]) for r in fold.train if tokens.recorded(r))
        median = est.quantile(trained, 0.5)
        self.assertEqual(runs["global-median"][0].p80, median)
        self.assertEqual(sessions["global-median"][0].p80, median * len(members))

    def test_runs_without_tokens_are_not_scored(self):
        rows = copy.deepcopy(self.rows)
        for item in rows[::7]:
            item["tokens"] = 0
        folds = backtest.time_folds(rows)
        with mock.patch.object(backtest, "CELL_DRAWS", 300):
            runs, _, _ = backtest.token_forecasts(folds, backtest.SEED)
        expected = sum(1 for fold in folds for r in fold.test if tokens.recorded(r))
        self.assertEqual(len(runs["agentpace"]), expected)
        self.assertTrue(all(f.actual > 0 for f in runs["agentpace"]))

    def test_each_interval_has_its_own_named_stream(self):
        folds = backtest.time_folds(self.rows)
        time = [f for f in folds if f.name <= "2026-W04"]
        with (
            mock.patch.object(backtest, "CELL_DRAWS", 300),
            mock.patch.object(backtest, "PLAN_DRAWS", 200),
            mock.patch.object(backtest, "BOOTSTRAPS", 100),
        ):
            runs, sessions, _ = backtest.token_forecasts(time, backtest.SEED, "claude-code")
            for part, found in (("runs", runs), ("sessions", sessions)):
                rng = random.Random(f"{backtest.SEED}:tokens-intervals:time:{part}")
                expected = backtest.intervals(found, "agentpace", ["global-median"], rng)
                self.assertEqual(
                    self.stored["tokens"]["time"][part]["intervals"],
                    json.loads(report.to_json(expected)),
                    part,
                )

    def test_nothing_new_enters_the_losses(self):
        self.assertEqual(backtest.ERROR_METRICS, ("mape", "mdape", "male", "pinball"))
        for entry in self.result["losses"]:
            self.assertIn(entry["metric"], (*backtest.ERROR_METRICS, "coverage80"))
            self.assertNotIn("token", json.dumps(entry))

    def test_a_single_harness_prints_its_median_and_no_pooling(self):
        medians = self.result["tokens"]["medians"]
        self.assertEqual(medians, backtest.token_medians(self.rows))
        self.assertEqual(list(medians), ["claude-code"])
        section = self.text.split("## Tokens")[1].split("\n## ")[0]
        value = self.stored["tokens"]["medians"]["claude-code"]
        self.assertIn(f"{READERS}{value:,.0f} tokens for claude-code.\n", section)
        self.assertNotIn("One fit pools", section)

    def test_the_section_sits_after_the_calibration_and_before_the_losses(self):
        title = "## Tokens"
        self.assertLess(self.text.index("## Calibration across the range"), self.text.index(title))
        self.assertLess(self.text.index(title), self.text.index("## Where agentpace loses"))
        section = self.text[self.text.index(title) : self.text.index("## Where agentpace loses")]
        self.assertIn(
            "The weeks up to 2026-W49 were public when this definition was fixed, so on them this "
            "is not a forward test. Later weeks are its forward test: there are none in these "
            "rows yet.",
            section,
        )
        self.assertIn("with no tuning and no choice among candidates", section)
        self.assertIn('they are not counted under "Where agentpace loses".', section)
        folds = ", ".join(self.result["splits"]["time"]["folds"])
        self.assertIn(f"Selection folds, weeks {folds}. Each held-out run,", section)
        self.assertIn("Locked holdout, weeks 2026-W05, 2026-W06. Each held-out run,", section)
        self.assertEqual(section.count("| Method | P50 cov. |"), 6)
        self.assertEqual(section.count("Whole sessions, "), 2)

    def test_printed_values_come_from_the_stored_numbers(self):
        found = self.stored["tokens"]["time"]
        m = found["runs"]["results"]["agentpace"]["session"]
        self.assertIn(
            f"| agentpace | {m['coverage50']:.1f}% | {m['coverage80']:.1f}% | "
            f"{m['coverage90']:.1f}% | {m['width']:.1f}x | {m['pinball']:,.0f} |",
            self.text,
        )
        m = found["sessions"]["results"]["global-median"]["row"]
        self.assertIn(
            f"| global-median | {m['coverage50']:.0f}% | {m['coverage80']:.0f}% | "
            f"{m['coverage90']:.0f}% | {m['width']:.1f}x | {m['pinball']:,.0f} |",
            self.text,
        )

    def test_later_weeks_are_named_as_the_forward_test(self):
        with mock.patch.object(backtest, "TOKENS_PUBLIC_LAST_WEEK", "2026-W04"):
            found = backtest.token_report([], [], "not enough data", 1, None, [])
            self.assertEqual(found["forward_weeks"], [])
            self.assertNotIn("locked", found)
        folds = backtest.time_folds(self.rows)
        weeks = [f.name for f in folds if f.name > "2026-W04"]
        self.assertEqual(weeks, ["2026-W05", "2026-W06"])
        stored = {**self.stored["tokens"], "forward_weeks": weeks}
        lines = report._tokens_section(stored, self.stored["locked"])
        self.assertIn(
            "Later weeks are its forward test: weeks 2026-W05, 2026-W06 in these rows.", lines[6]
        )

    def test_no_holdout_entry_without_holdout_results(self):
        early = [r for r in self.rows if r["week"] <= "2026-W04"]
        found = _small_run(early, selection_last_week="2026-W04")
        self.assertNotEqual(found["locked"]["status"], "ok")
        self.assertEqual(list(found["tokens"]), [k for k in TOP_KEYS if k != "locked"])
        self.assertEqual(
            report.to_json(found["tokens"]["time"]), report.to_json(self.result["tokens"]["time"])
        )
        section = report.markdown(found).split("## Tokens")[1].split("\n## ")[0]
        self.assertIn(f"Locked holdout: {found['locked']['status']}.", section)


class Readers(unittest.TestCase):
    """How each reader counts, with the median run per harness generated from the rows."""

    def test_the_medians_per_harness_over_recorded_runs(self):
        rows = [
            row(harness="codex", tokens=10),
            row(harness="codex", tokens=30),
            row(harness="codex", tokens=1_000_000, outcome="failed"),
            row(harness="claude-code", tokens=5),
            row(harness="claude-code", tokens=0),
            row(harness="gemini-cli", tokens=None),
        ]
        found = backtest.token_medians(rows)
        self.assertEqual(found, {"claude-code": 5.0, "codex": 20.0})
        self.assertEqual(list(found), ["claude-code", "codex"])

    def test_two_harnesses_print_the_passage_as_ruled(self):
        lines = report._token_counts({"claude-code": 6242.0, "codex": 1454000.0})
        self.assertEqual(
            lines,
            [
                f"{READERS}6,242 tokens for claude-code and 1,454,000 for codex. One fit pools "
                f"both, {POOLED}",
                "",
            ],
        )

    def test_one_harness_prints_no_pooling(self):
        (text, _) = report._token_counts({"claude-code": 6242.0})
        self.assertEqual(text, f"{READERS}6,242 tokens for claude-code.")
        self.assertNotIn("pools", text)

    def test_three_harnesses_in_name_order(self):
        (text, _) = report._token_counts({"a": 1.0, "b": 2.0, "c": 3000.0})
        self.assertTrue(text.startswith(f"{READERS}1 tokens for a, 2 for b and 3,000 for c."))
        self.assertTrue(text.endswith(f"One fit pools them all, {POOLED}"))

    def test_no_recorded_run_prints_nothing(self):
        self.assertEqual(report._token_counts({}), [])


class OtherDatasets(unittest.TestCase):
    """What prints for rows other than the published ones."""

    @classmethod
    def setUpClass(cls):
        cls.rows = _with_tokens(dataset(sessions=60, runs_per_session=8, weeks=6))
        cls.folds = backtest.time_folds(cls.rows)

    def test_without_the_selection_harness_the_runs_are_still_named(self):
        with (
            mock.patch.object(backtest, "CELL_DRAWS", 300),
            mock.patch.object(backtest, "PLAN_DRAWS", 200),
            mock.patch.object(backtest, "BOOTSTRAPS", 100),
        ):
            found = backtest.token_report(self.folds[:2], [], "no", backtest.SEED, None, self.rows)
        self.assertEqual(found["harness"], "all")
        stored = json.loads(report.to_json(found))
        text = "\n".join(report._tokens_section(stored, {"status": "no"}))
        self.assertIn("the locked holdout, scoring runs and sessions as above,", text)

    def test_a_fold_that_cannot_fit_is_not_listed(self):
        first, *rest = self.folds[:3]
        bare = [{k: v for k, v in r.items() if k != "tokens"} for r in first.train]
        folds = [backtest.Fold(first.name, bare, first.test), *rest]
        with (
            mock.patch.object(backtest, "CELL_DRAWS", 300),
            mock.patch.object(backtest, "BOOTSTRAPS", 100),
        ):
            found = backtest.token_period(folds, backtest.SEED, None, "time")
        names = [fold.name for fold in rest]
        self.assertEqual(found["folds"], names)
        self.assertEqual(found["runs"]["rows"], sum(len(f.test) for f in rest))
        title = report._token_period(report._token_title("Selection folds", found["folds"]), found)
        self.assertTrue(title[0].startswith(f"Selection folds, weeks {', '.join(names)}. "))
        self.assertEqual(report._token_title("Locked holdout", []), "Locked holdout.")

    def test_a_shared_model_drops_the_model_level_clause(self):
        rows = [
            row(harness="codex", model="m", tokens=10),
            row(harness="opencode", model="m", tokens=20),
            row(harness="opencode", model="n", tokens=20),
            row(harness="cline", model="n", tokens=0),
        ]
        self.assertEqual(backtest.token_shared_models(rows), ["m"])
        self.assertEqual(backtest.token_shared_models(rows[1:]), [])
        (text, _) = report._token_counts({"codex": 10.0, "opencode": 20.0}, ["m"])
        self.assertTrue(text.endswith(". One fit pools both, so cells are scored in mixed counts."))
        self.assertNotIn("model level", text)
        (text, _) = report._token_counts({"a": 1.0, "b": 2.0, "c": 3.0}, ["m"])
        self.assertTrue(
            text.endswith(" One fit pools them all, so cells are scored in mixed counts.")
        )
        (text, _) = report._token_counts({"a": 1.0, "b": 2.0}, [])
        self.assertTrue(text.endswith(f"One fit pools both, {POOLED}"))

    def test_the_shared_models_key_is_added_only_when_one_is_shared(self):
        found = backtest.token_report([], [], "no", 1, None, [row(harness="codex", model="m")])
        self.assertNotIn("shared_models", found)
        rows = [row(harness="codex", model="m"), row(harness="cline", model="m")]
        found = backtest.token_report([], [], "no", 1, None, rows)
        self.assertEqual(list(found)[-2:], ["medians", "shared_models"])
        self.assertEqual(found["shared_models"], ["m"])


class Published(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.stored = json.loads((REPO / "docs" / "backtest.json").read_text(encoding="utf-8"))

    def test_the_published_token_scores_are_there(self):
        self.assertEqual(list(self.stored)[-3:], ["tokens", "losses", "calibration"])
        found = self.stored["tokens"]
        self.assertEqual(list(found), TOP_KEYS)
        self.assertNotIn("shared_models", found)
        self.assertEqual(found["method"], "shrunk")
        self.assertEqual(list(found["medians"]), ["claude-code", "codex"])
        text = (REPO / "docs" / "backtest.md").read_text(encoding="utf-8")
        for name, value in found["medians"].items():
            self.assertIn(f"{value:,.0f}", text)
            self.assertIn(f" for {name}", text)
        self.assertIn(f"One fit pools both, {POOLED}", text)
        self.assertEqual(found["public_last_week"], "2026-W49")
        self.assertEqual(found["harness"], self.stored["selection"]["harness"])
        self.assertEqual(found["time"]["folds"], self.stored["splits"]["time"]["folds"])
        self.assertEqual(found["locked"]["folds"], self.stored["locked"]["folds"])
        for period in ("time", "locked"):
            self.assertEqual(found[period]["status"], "ok")
            for part in ("runs", "sessions"):
                m = found[period][part]["results"]["agentpace"]["row"]
                low, high = found[period][part]["intervals"]["pinball"]
                self.assertTrue(m["coverage50"] <= m["coverage80"] <= m["coverage90"])
                self.assertLess(low, high)


if __name__ == "__main__":
    unittest.main()
