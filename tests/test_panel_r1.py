"""Regressions from Fable's first panel review, through production entry points."""

import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agentpace import deliverable, local_runs, panel_model, plan_layout, plan_state, run_forecast


class PanelReview(unittest.TestCase):
    def rows(self):
        return [
            local_runs.make_row(
                start=-1000,
                end=-1000 + v,
                model="sol",
                kind="implementation",
                project=".",
                session=str(v),
            )
            for v in (60, 120)
        ]

    def test_running_null_history_does_not_break_distributions_or_warning_scan(self):
        # why: a real running-history row has no actual duration yet.
        # catches: converting actual_s to float before checking whether a run completed.
        rows = self.rows()
        running = local_runs.make_row(
            start=0, end=1, model="sol", kind="implementation", project=".", session="open"
        )
        running.update(actual_s=None, censor_reason="running")
        query = local_runs.make_row(
            start=200, end=201, model="sol", kind="implementation", project=".", session="query"
        )
        clean = run_forecast.distribution(rows, query, "reference")
        self.assertEqual(run_forecast.distribution([*rows, running], query, "reference"), clean)
        result = deliverable.simulate(
            dict(tasks=[dict(id="next", model="sol", kind="implementation")]),
            [*rows, running],
            {"forecast_method": "reference"},
            now=200,
            draws=100,
        )
        self.assertGreater(result["p50"], 0)
        self.assertEqual(result["warnings"], [])
        import argparse

        from agentpace import quantiles

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "rows.jsonl").write_text(
                "".join(json.dumps(r) + "\n" for r in [*rows, running])
            )
            (root / "config.json").write_text('{"forecast_method":"quantile"}')
            parser = argparse.ArgumentParser()
            deliverable.eta_arguments(parser)
            args = parser.parse_args(
                [
                    str(root / "plan.json"),
                    "--data",
                    str(root / "rows.jsonl"),
                    "--config",
                    str(root / "config.json"),
                    "--now",
                    "200",
                ]
            )
            with patch.object(quantiles, "load_runtime", return_value={"reference": rows}):
                _, forecast, _ = deliverable.forecast_eta(
                    args,
                    plan=dict(tasks=[dict(id="next", model="sol", kind="implementation")]),
                    sync_ledger=False,
                )
            self.assertGreater(forecast["p50"], 0)

    def test_scenario_planning_bounds_preserve_order_and_engine_uncertainty(self):
        # why: scenario ceilings are planning bounds, while the engine retains learned uncertainty.
        # catches: removing the scenario bound or collapsing the learned running distribution.
        task = dict(
            id="run",
            type="wait",
            seconds=30000,
            basis="stated",
            status="running",
            started_at=0,
            track="default",
        )
        result = deliverable.simulate(
            dict(tasks=[task]), [], {"running_tail_seconds": 20000}, now=1000, draws=100
        )
        summaries = {s["id"]: s for s in result["tasks"]}
        for ceiling in (3600, 7200):
            end = panel_model.project([task], summaries, {"running_tail_seconds": ceiling}, 1)[
                "run"
            ]["end"]
            self.assertLessEqual(end[0], end[1])
            self.assertLessEqual(end[1], end[2])
            self.assertLessEqual(end[2], ceiling / 60)

        # Learned single-point support is not a guaranteed finish even before its median.
        agent = dict(
            id="learned", model="sol", kind="implementation", status="running", started_at=0
        )
        row = local_runs.make_row(
            start=-1000, end=-400, model="sol", kind="implementation", project=".", session="single"
        )
        learned = deliverable.simulate(
            dict(tasks=[agent]), [row], {"forecast_method": "reference"}, now=100, draws=100
        )["tasks"][0]
        self.assertLess(learned["p50"], learned["p80"])

    def test_scope_factors_and_policy_cut_both_reach_the_scheduler(self):
        # why: control deltas must reschedule task inputs, not just relabel clocks.
        # catches: ignoring scope factors or ignoring the chosen policy cut.
        task = dict(id="a", type="agent", track="work")
        summary = dict(commit=100, p50=200, p80=400, policy_cuts={"aggr": 20})
        projection = panel_model.project(
            [task], {"a": summary}, {"policy": "aggr", "scope": {"work": 1.5}}, 1
        )
        # 20*1.5/60, 200*1.5/60, 400*1.5/60 minutes.
        self.assertEqual(projection["a"]["end"], [0.5, 5, 10])

    def test_finished_rows_use_recorded_times_and_controls_do_not_mutate_defaults(self):
        # why: completed work is historical, and rendering one plan cannot alter the next.
        # catches: synthetic now-to-now completed spans, zero elapsed, or shared opts lists.
        plan = dict(
            tasks=[
                dict(
                    id="a",
                    type="wait",
                    seconds=60,
                    basis="stated",
                    status="done",
                    started_at=10,
                    ended_at=130,
                )
            ]
        )
        result = deliverable.simulate(plan, [], {}, now=200, draws=100)
        before = copy.deepcopy(panel_model.GLOBAL)
        with patch.object(local_runs, "workq_text", return_value={}):
            for cap in (4, 5, 1):
                model = panel_model.build(dict(result, agent_cap=cap), plan)
        self.assertEqual(panel_model.GLOBAL, before)
        task = model["deliverables"][0]["tracks"][0]["ms"][0]["tasks"][0]
        self.assertEqual(task["actual_times"], [10, 130])
        self.assertEqual(task["act"], 2)
        self.assertEqual(task["el"], 2)

    def test_extrapolated_overrun_warns_without_reaching_the_cap(self):
        # why: elapsed work outside every observation is extrapolation even below two hours.
        # catches: warning only when truncating or when repeated support collapses.
        result = deliverable.simulate(
            dict(
                tasks=[
                    dict(
                        id="late",
                        type="wait",
                        seconds=60,
                        basis="stated",
                        status="running",
                        started_at=0,
                    )
                ]
            ),
            [],
            {},
            now=300,
            draws=100,
        )
        self.assertTrue(result["tasks"][0]["extrapolated"])
        self.assertTrue(any("re-forecast" in w or "extrapolat" in w for w in result["warnings"]))

    def test_empty_workq_is_empty_and_cli_errors_say_what_to_do(self):
        # why: a valid empty queue differs from an unreadable queue; malformed edits need an action.
        # catches: treating the CLI's empty sentinel as a failure, or leaking a traceback.
        from types import SimpleNamespace

        with patch(
            "agentpace.local_runs.subprocess.run",
            return_value=SimpleNamespace(
                returncode=1, stdout="", stderr="workq: no work recorded for this session\n"
            ),
        ):
            self.assertEqual(local_runs.workq_text("."), {})
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "missing.json"
            with self.assertRaisesRegex(ValueError, "plan init"):
                plan_state.load(path)
            plan_state.create(path, dict(tasks=[]), now=0)
            with self.assertRaisesRegex(ValueError, "id"):
                plan_layout.set_entry(path, "tracks", dict(name="Missing id"), now=1)

    def test_elapsed_crossing_median_marks_over_before_p80(self):
        # why: running work turns red at the median, not at the later slip forecast.
        # catches: comparing elapsed with P80 instead of the original median.
        plan = dict(
            tasks=[dict(id="a", model="sol", kind="implementation", status="running", started_at=0)]
        )
        result = deliverable.simulate(
            plan, self.rows(), {"forecast_method": "reference"}, now=90, draws=100
        )
        with patch.object(local_runs, "workq_text", return_value={}):
            task = panel_model.build(result, plan)["deliverables"][0]["tracks"][0]["ms"][0][
                "tasks"
            ][0]
        self.assertTrue(task["over"])
        self.assertLess(task["d"][1], task["el"])
        self.assertLess(task["el"], task["d"][2])
