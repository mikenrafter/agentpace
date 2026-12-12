"""`agentpace remaining`: a recorded forecast cut at the time elapsed, and the `totals` that
`estimate --record` keeps for it."""

import contextlib
import io
import json
import os
import random
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from agentpace import cli, estimate, forecasts, paths, pseudonym, render, schema
from agentpace.adapters import get_adapter
from agentpace.adapters.base import RawRun
from agentpace.cache import RunCache
from tests import test_codex
from tests.synthetic import dataset, row, simple_run, write_run, write_store
from tests.test_skills import BANNED_PHRASES

PLAN = {
    "agent_cap": 2,
    "tasks": [
        {"id": "a", "kind": "feature"},
        {"id": "b", "kind": "docs", "depends_on": ["a"]},
    ],
}
ONE_TASK = {"agent_cap": 1, "tasks": [{"id": "a", "kind": "feature"}]}
ISSUED = "2026-11-02T09:00:00Z"  # Monday of 2026-W45
ISSUED_EPOCH = forecasts.parse_issued(ISSUED)
# A hand-made grid: the forecast's quantile at level u is 1000 u seconds, from 0.01 to 0.99.
GRID = [10.0 * level for level in range(1, 100)]
HAND = {"id": "1a2b3c4d", "p50": 500.0, "p80": 800.0, "p90": 900.0}
LAST = (
    "This is the recorded forecast cut at the time elapsed, not a new forecast: nothing was "
    "fitted to this session, and this line has no backtest of its own."
)
NO_TOTALS = (
    "agentpace: that forecast holds no simulated totals to cut (an older agentpace recorded it); "
    "record the plan again with --revises\n"
)
ONE_TASK_REFUSAL = (
    "agentpace: a plan of one task is one agent run, compared with its task row; "
    "the time remaining is given for plan totals only\n"
)


class Cut(unittest.TestCase):
    """The cut itself, on a grid made by hand."""

    def cut(self, elapsed_s):
        return forecasts.cut(HAND, GRID, elapsed_s)

    def assert_remaining(self, cut, expected):
        for key, value in expected.items():
            with self.subTest(key=key):
                if value is None:
                    self.assertIsNone(cut.remaining[key])
                else:
                    self.assertAlmostEqual(cut.remaining[key], value, places=6)

    def test_elapsed_zero_returns_the_forecasts_own_quantiles(self):
        cut = self.cut(0)
        self.assert_remaining(cut, {"p50": 500.0, "p80": 800.0, "p90": 900.0})
        self.assertEqual(cut.longer, 1.0)
        self.assertEqual(cut.past, {"p50": False, "p80": False, "p90": False})
        self.assertFalse(cut.past_last)

    def test_the_cut_on_a_hand_made_grid(self):
        # p = 0.2; the levels are 0.6, 0.84 and 0.92, so 600, 840 and 920 s, less 200 s.
        cut = self.cut(200)
        self.assert_remaining(cut, {"p50": 400.0, "p80": 640.0, "p90": 720.0})
        self.assertAlmostEqual(cut.longer, 0.8)
        # Between two points: p = 0.555, so the P50 level is 0.7775.
        self.assert_remaining(self.cut(555), {"p50": 777.5 - 555})

    def test_the_cut_on_a_curved_grid(self):
        # The grid is (level x 100)^2 s: 1 s at 0.01, 2500 s at 0.50, 9801 s at 0.99.
        grid = [float(level * level) for level in range(1, 100)]
        forecast = {"p50": 2500.0, "p80": 6400.0, "p90": 8100.0}
        # Elapsed 2550 s lies between 2500 s (0.50) and 2601 s (0.51): p = 0.50 + 0.01 x 50 / 101.
        share = 0.5 + 0.01 * 50 / 101
        self.assertAlmostEqual(forecasts.share_at_or_under(grid, 2550), share)
        cut = forecasts.cut(forecast, grid, 2550)
        # P50: level p + 0.5 (1 - p) = 0.75 + p / 2 = 0.752475..., so 100 x level = 75.2475...,
        # between 75^2 = 5625 and 76^2 = 5776: 5625 + 151 x 0.2475... = 5662.38..., less 2550.
        position = 100 * (share + 0.5 * (1 - share))
        self.assertAlmostEqual(position, 75.24752475, places=6)
        expected = {"p50": 5625 + 151 * (position - 75) - 2550}
        # P80: level 0.8 + 0.2 p = 0.900990..., so 100 x level = 90.0990..., between 90^2 = 8100
        # and 91^2 = 8281: 8100 + 181 x 0.0990... = 8117.92..., less 2550.
        position = 100 * (share + 0.8 * (1 - share))
        self.assertAlmostEqual(position, 90.09900990, places=6)
        expected["p80"] = 8100 + 181 * (position - 90) - 2550
        # P90: level 0.9 + 0.1 p = 0.950495..., between 95^2 = 9025 and 96^2 = 9216.
        position = 100 * (share + 0.9 * (1 - share))
        self.assertAlmostEqual(position, 95.04950495, places=6)
        expected["p90"] = 9025 + 191 * (position - 95) - 2550
        self.assert_remaining(cut, expected)
        self.assertAlmostEqual(cut.remaining["p50"], 3112.376237, places=4)

    def test_below_the_first_point_the_share_runs_from_zero(self):
        self.assertAlmostEqual(forecasts.share_at_or_under(GRID, 5), 0.005)
        self.assert_remaining(self.cut(5), {"p50": 502.5 - 5})

    def test_the_share_takes_the_upper_end_of_tied_points(self):
        grid = [100.0] * 50 + [100.0 + level for level in range(1, 50)]
        self.assertAlmostEqual(forecasts.share_at_or_under(grid, 100.0), 0.5)
        self.assertAlmostEqual(forecasts.share_at_or_under(grid, 99.9), 0.01 * 99.9 / 100)

    def test_elapsed_past_a_quantile(self):
        cut = self.cut(850)
        self.assertEqual(cut.past, {"p50": True, "p80": True, "p90": False})

    def test_a_level_past_the_99th_percentile_has_no_value(self):
        # p = 0.955: the P50 level is 0.9775; the P80 and P90 levels pass 0.99.
        self.assert_remaining(self.cut(955), {"p50": 977.5 - 955, "p80": None, "p90": None})
        self.assertFalse(self.cut(955).past_last)

    def test_elapsed_at_the_last_point_leaves_every_level_beyond_it(self):
        cut = self.cut(990)
        self.assert_remaining(cut, {"p50": None, "p80": None, "p90": None})
        self.assertFalse(cut.past_last)

    def test_elapsed_past_the_last_point(self):
        cut = self.cut(990.1)
        self.assertTrue(cut.past_last)
        self.assertEqual(cut.last_s, 990.0)

    def test_the_grid_is_the_totals_percentiles_to_a_tenth_of_a_second(self):
        totals = sorted(random.Random(4).lognormvariate(7, 1) for _ in range(997))
        grid = forecasts.totals_grid(totals)
        self.assertEqual(len(grid), 99)
        for level, value in zip(range(1, 100), grid, strict=True):
            self.assertEqual(value, round(estimate.quantile(totals, level / 100), 1))
        self.assertEqual(forecasts.stored_totals({"totals": grid}), grid)

    def test_a_grid_that_does_not_read_as_one_is_none(self):
        bad = (
            None,
            GRID[:-1],
            [*GRID[:-1], True],
            [*GRID[:-1], float("nan")],
            [*GRID[:-1], -1.0],
            [*GRID[:-1], "990"],
            list(reversed(GRID)),
            [*GRID[:-1], 10**400],
        )
        for totals in bad:
            with self.subTest(totals=str(totals)[:30]):
                self.assertIsNone(forecasts.stored_totals({"totals": totals}))


class Damaged(unittest.TestCase):
    def test_an_integer_too_large_for_a_float_is_refused_not_raised(self):
        record = {**HAND, "plan": PLAN, "totals": [*GRID[:-1], 10**400]}
        with self.assertRaises(forecasts.ScoreRefused) as caught:
            forecasts.cuttable(record)
        self.assertEqual(f"agentpace: {caught.exception}\n", NO_TOTALS)


class Text(unittest.TestCase):
    def test_a_session_cut(self):
        text = render.remaining_text(HAND, forecasts.cut(HAND, GRID, 200), from_session=True)
        self.assertEqual(
            text.splitlines(),
            [
                "Forecast 1a2b3c4d: P50 8 min, P80 13 min, P90 15 min",
                "Elapsed: 3 min (that session's span so far on its own clock: finished agent "
                "runs plus the gaps between them, each gap up to the idle cap)",
                "Elapsed is past: P50 no, P80 no, P90 no",
                "Time remaining, given the time elapsed: P50 7 min, P80 11 min, P90 12 min "
                "(80% of the forecast's simulations ran longer than the time elapsed)",
                f"{LAST} Runs still going are not in the time elapsed. Nothing was recorded.",
            ],
        )

    def test_a_figure_given_by_you(self):
        lines = render.remaining_text(
            HAND, forecasts.cut(HAND, GRID, 960), from_session=False
        ).splitlines()
        self.assertEqual(lines[1], "Elapsed: 16 min (given by you)")
        self.assertEqual(lines[2], "Elapsed is past: P50 yes, P80 yes, P90 yes")
        self.assertEqual(
            lines[3],
            "Time remaining, given the time elapsed: P50 20 s, "
            "P80 beyond the forecast's 99th percentile, P90 beyond the forecast's 99th "
            "percentile (4% of the forecast's simulations ran longer than the time elapsed)",
        )
        self.assertEqual(lines[4], f"{LAST} Nothing was recorded.")

    def test_elapsed_past_the_99th_percentile(self):
        lines = render.remaining_text(
            HAND, forecasts.cut(HAND, GRID, 3600), from_session=False
        ).splitlines()
        self.assertEqual(
            lines[3],
            "The time elapsed is past the forecast's 99th percentile (16 min), the last point it "
            "recorded, so the forecast says nothing about what remains.",
        )
        self.assertEqual(len(lines), 5)


class Home(unittest.TestCase):
    """A scratch home with a ledger and, on demand, a named session in the store and cache."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        patch = mock.patch.dict(os.environ, {"AGENTPACE_HOME": str(self.root / "home")})
        patch.start()
        self.addCleanup(patch.stop)
        self.secret = pseudonym.load_secret(paths.home())
        self.batch = pseudonym.batch(self.secret, "session-1")

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(list(args))
        return code, out.getvalue(), err.getvalue()

    def forecast(self, plan=PLAN, totals=tuple(range(1, 1001)), tasks=()):
        result = {
            "method": "shrunk",
            "seed": 1,
            "draws": 1000,
            "rows_used": 20,
            "rows_excluded": 0,
            "p50": 500.0,
            "p80": 800.0,
            "p90": 900.0,
            "tasks": list(tasks),
            "human": {"status": "not measured", "included_in_total": False},
        }
        record = forecasts.forecast_record(
            issued_at=ISSUED,
            version="0.19.0",
            plan_document=plan,
            result=result,
            quoted=None,
            totals=None if totals is None else [float(value) for value in totals],
        )
        forecasts.append(paths.forecasts_file(), record)
        return record["id"]

    def session(self, start_offset_s=60.0, week="2026-W45", spans=((0, 300), (200, 900))):
        rows = [
            row(batch=self.batch, week=week, offset_s=offset, duration_s=length)
            for offset, length in spans
        ]
        write_store(paths.local_runs(), rows)
        adapter = get_adapter("claude-code")
        cache = RunCache(paths.cache_file(adapter.name), adapter.name, adapter.version, 900)
        for index, (offset, length) in enumerate(spans):
            start = ISSUED_EPOCH + start_offset_s + offset
            run = RawRun(
                harness="claude-code",
                model="claude-opus-5-5",
                start=start,
                end=start + length,
                spans=((start, start + length),),
                active_s=length,
                tool_calls=1,
                edit_calls=0,
                tokens=None,
                errors=0,
                outcome="completed",
                session="session-1",
            )
            cache.store(f"/x/agent-{index}.jsonl", [[1, 1]], [run])
        cache.save()

    def ledger_bytes(self):
        return paths.forecasts_file().read_bytes()


class Remaining(Home):
    def test_a_named_session_gives_the_time_elapsed(self):
        key = self.forecast()
        self.session()
        before = self.ledger_bytes()
        code, out, err = self.run_cli("remaining", key, "--session", f"{self.batch}:0")
        self.assertEqual((code, err), (0, ""))
        lines = out.splitlines()
        self.assertEqual(lines[0], f"Forecast {key}: P50 8 min, P80 13 min, P90 15 min")
        self.assertTrue(lines[1].startswith("Elapsed: 18 min (that session's span so far"))
        self.assertIn("Runs still going are not in the time elapsed.", lines[4])
        self.assertEqual(self.ledger_bytes(), before)
        for phrase in BANNED_PHRASES:
            self.assertNotIn(phrase.lower(), out.lower())

    def test_one_completed_run_is_enough(self):
        key = self.forecast()
        self.session(spans=((0, 300),))
        code, out, err = self.run_cli("remaining", key, "--session", self.batch)
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(out.splitlines()[1].startswith("Elapsed: 5 min (that session's span"))

    def test_a_figure_given_by_you(self):
        key = self.forecast()
        before = self.ledger_bytes()
        code, out, err = self.run_cli("remaining", key, "--elapsed", "5 min")
        self.assertEqual((code, err), (0, ""))
        lines = out.splitlines()
        self.assertEqual(lines[1], "Elapsed: 5 min (given by you)")
        self.assertEqual(lines[4], f"{LAST} Nothing was recorded.")
        self.assertEqual(self.ledger_bytes(), before)

    def test_nothing_is_fitted_drawn_or_recorded(self):
        key = self.forecast()
        self.session()
        before = self.ledger_bytes()
        refuse = mock.Mock(side_effect=AssertionError("remaining must not fit or draw"))
        with (
            mock.patch.object(estimate, "fit", refuse),
            mock.patch.object(estimate, "simulate", refuse),
            mock.patch.object(estimate, "estimate", refuse),
            mock.patch.object(random, "Random", refuse),
            mock.patch.object(forecasts, "append", refuse),
        ):
            for extra in (("--session", self.batch), ("--elapsed", "2h")):
                with self.subTest(extra=extra):
                    code, _, err = self.run_cli("remaining", key, *extra)
                    self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.ledger_bytes(), before)

    def test_an_older_record_without_totals_is_refused_and_still_scores(self):
        key = self.forecast(totals=None)
        record = forecasts.read(paths.forecasts_file()).forecasts[key]
        self.assertNotIn("totals", record)
        self.assertEqual(forecasts.record_id(record), key)
        self.session()
        before = self.ledger_bytes()
        for extra in (("--session", self.batch), ("--elapsed", "2h")):
            with self.subTest(extra=extra):
                self.assertEqual(self.run_cli("remaining", key, *extra), (2, "", NO_TOTALS))
        self.assertEqual(self.ledger_bytes(), before)
        code, out, err = self.run_cli("score", key, "--session", self.batch)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out.splitlines()[-1], f"Recorded score for {key}.")

    def test_a_plan_of_one_task_is_refused(self):
        key = self.forecast(plan=ONE_TASK)
        self.session(spans=((0, 300),))
        before = self.ledger_bytes()
        for extra in (("--session", self.batch), ("--elapsed", "2h")):
            with self.subTest(extra=extra):
                self.assertEqual(self.run_cli("remaining", key, *extra), (2, "", ONE_TASK_REFUSAL))
        self.assertEqual(self.ledger_bytes(), before)

    def assert_session_refused(self, key, ref, line):
        before = self.ledger_bytes()
        code, out, err = self.run_cli("remaining", key, "--session", ref)
        self.assertEqual((code, out, err), (2, "", f"agentpace: {line}\n"))
        self.assertEqual(self.ledger_bytes(), before)

    def test_a_session_from_an_earlier_week_is_refused(self):
        key = self.forecast()
        self.session(week="2026-W44")
        self.assert_session_refused(
            key,
            self.batch,
            "that session ran before the forecast was issued, so the forecast cannot be cut at it",
        )

    def test_a_session_started_before_the_forecast_is_refused(self):
        key = self.forecast()
        self.session(start_offset_s=-60.0)
        self.assert_session_refused(
            key, self.batch, "that session started before the forecast was issued"
        )

    def test_a_session_with_no_cached_start_is_refused(self):
        key = self.forecast()
        schema.write_rows(
            paths.local_runs(),
            [
                row(batch=self.batch, week="2026-W45"),
                row(batch=self.batch, week="2026-W45", offset_s=9),
            ],
        )
        self.assert_session_refused(
            key,
            self.batch,
            "cannot verify this session started after the forecast; "
            "use --elapsed to give your own figure",
        )

    def test_a_session_with_no_completed_run_is_refused(self):
        key = self.forecast()
        self.assert_session_refused(
            key,
            "0000000000000000",
            "that session has no completed local runs; run `agentpace ingest`",
        )

    def test_the_idle_cap_note_is_scores(self):
        key = self.forecast()
        self.session()
        paths.local_runs().with_name("runs.jsonl.clock.json").unlink()
        code, _, err = self.run_cli("remaining", key, "--session", self.batch)
        self.assertEqual(code, 0)
        self.assertEqual(
            err,
            "note: runs.jsonl has no recorded idle cap, so this session's span may not be on "
            "the forecast's clock.\n",
        )

    def test_the_arguments(self):
        key = self.forecast()
        cases = (
            (("remaining", "deadbeef", "--elapsed", "2h"), "no recorded forecast has that id"),
            (("remaining", key), "give --session <ref> or --elapsed <duration>, not both"),
            (
                ("remaining", key, "--session", self.batch, "--elapsed", "2h"),
                "give --session <ref> or --elapsed <duration>, not both",
            ),
            (("remaining", key, "--elapsed", "two hours"), '--elapsed needs "<number> <unit>"'),
        )
        before = self.ledger_bytes()
        for args, message in cases:
            with self.subTest(args=args):
                code, out, err = self.run_cli(*args)
                self.assertEqual((code, out), (2, ""))
                self.assertTrue(err.startswith(f"agentpace: {message}"), err)
                self.assertEqual(len(err.splitlines()), 1)
        self.assertEqual(self.ledger_bytes(), before)


class Record(Home):
    """What `estimate --record` keeps, and what it leaves as it was."""

    def setUp(self):
        super().setUp()
        self.data = self.root / "runs.jsonl"
        schema.write_rows(self.data, dataset())
        self.plan = self.root / "plan.json"
        self.plan.write_text(json.dumps(PLAN), encoding="utf-8")

    def estimate(self, *extra):
        return self.run_cli(
            "estimate", str(self.plan), "--data", str(self.data), "--draws", "300", *extra
        )

    def test_the_record_holds_the_totals_percentiles(self):
        code, out, _ = self.estimate("--json", "--record")
        self.assertEqual(code, 0)
        (record,) = forecasts.read(paths.forecasts_file()).forecasts.values()
        grid = record["totals"]
        self.assertEqual(forecasts.stored_totals(record), grid)
        self.assertTrue(all(value == round(value, 1) for value in grid))
        shown = json.loads(out)
        for key, level in (("p50", 50), ("p80", 80), ("p90", 90)):
            self.assertAlmostEqual(grid[level - 1], shown[key], delta=0.05)
        self.assertEqual(forecasts.record_id(record), record["id"])

    def test_the_output_is_unchanged_by_the_totals(self):
        for extra in ((), ("--json",)):
            with self.subTest(extra=extra):
                plain = self.estimate(*extra)
                recorded = self.estimate(*extra, "--record")
                self.assertEqual(recorded[1], plain[1])
        self.assertNotIn("totals", json.loads(self.estimate("--json")[1]))


class FullCycle(test_codex.Temp):
    """Record, ingest a synthetic session, then cut the forecast at that session and at a figure
    given by you, in a scratch home. The start lookup is the real one: the cache the ingest
    filled."""

    def test_a_full_cycle(self):
        data = self.root / "runs.jsonl"
        schema.write_rows(data, dataset())
        plan = self.root / "plan.json"
        plan.write_text(json.dumps(PLAN), encoding="utf-8")
        # The synthetic Claude Code history starts at 2026-03-02T09:00:00Z.
        with mock.patch.object(forecasts, "utc_now", return_value="2026-03-02T08:00:00Z"):
            code, _, err = self.run_cli(
                "estimate", str(plan), "--data", str(data), "--draws", "300", "--record"
            )
        self.assertEqual(code, 0, err)
        (key,) = forecasts.read(paths.forecasts_file()).forecasts
        folder = self.root / "projects"
        write_run(folder, "p", "s", "a", simple_run(0, 300))
        write_run(folder, "p", "s", "b", simple_run(400, 600))
        self.assertEqual(self.run_cli("ingest", str(folder))[0], 0)
        ref = self.run_cli("runs")[1].splitlines()[-1].split()[0]
        before = paths.forecasts_file().read_bytes()
        code, out, err = self.run_cli("remaining", key, "--session", ref)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out.splitlines()[1].split(" (")[0], "Elapsed: 17 min")
        code, out, err = self.run_cli("remaining", key, "--elapsed", "17 min")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out.splitlines()[1], "Elapsed: 17 min (given by you)")
        self.assertEqual(paths.forecasts_file().read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
