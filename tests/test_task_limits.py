"""Synthetic plans exercise refusal and warnings through the shipped CLI."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from agentpace import deliverable, eta_html, local_runs, plan_state, task_limits


class TaskLimits(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.plan = self.root / "plan.json"
        self.source = self.root / "source.json"
        self.config = self.root / "config.json"
        self.config.write_text("{}")
        self.env = {
            **os.environ,
            "HOME": str(self.root),
            "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src"),
            "AGENTPACE_HOME": str(self.root),
            "AGENTPACE_VIGIL_LEDGER": str(self.root / "missing-ledger"),
            "XDG_STATE_HOME": str(self.root / "state"),
        }
        for key in ("T3_PANEL_URL", "T3_THREAD_ID", "T3_PANEL_TOKEN"):
            self.env.pop(key, None)

    def cli(self, *args):
        return subprocess.run(
            [sys.executable, "-m", "agentpace", *map(str, args)],
            cwd=self.root,
            env=self.env,
            capture_output=True,
            text=True,
            timeout=10,
        )

    def task(self, name, seconds, **fields):
        return dict(id=name, type="wait", seconds=seconds, basis="synthetic owner wait", **fields)

    def test_init_refuses_long_task_and_does_not_write_plan(self):
        # why: a hand-entered three-hour wait needs decomposition before admission.
        # catches: validating add only, or saving before validation.
        self.source.write_text(json.dumps({"tasks": [self.task("owner-wait", 10800)]}))
        result = self.cli("plan", "init", self.plan, "--from", self.source)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(
            result.stderr,
            "agentpace: task owner-wait: estimate 3 h exceeds task limit 2 h; "
            "decompose it or recalibrate\n",
        )
        self.assertFalse(self.plan.exists())
        self.source.write_text(json.dumps({"tasks": [self.task("at-limit", 7200)]}))
        self.assertEqual(self.cli("plan", "init", self.plan, "--from", self.source).returncode, 0)

    def test_add_override_is_persisted_and_actuals_require_events(self):
        # why: exceptions are explicit and audited; long actuals remain valid observations.
        # catches: treating --allow-long as ephemeral or applying admission limits to done --took.
        self.assertEqual(self.cli("plan", "init", self.plan).returncode, 0)
        args = (
            "plan",
            "add",
            self.plan,
            "owner-wait",
            "--type",
            "wait",
            "--seconds",
            "10800",
            "--basis",
            "stated",
        )
        self.assertEqual(self.cli(*args).returncode, 2)
        took = self.cli(
            "plan",
            "add",
            self.plan,
            "took-estimate",
            "--type",
            "wait",
            "--took",
            "10800",
            "--basis",
            "stated",
        )
        self.assertEqual(took.returncode, 2)
        allowed = self.cli(*args, "--allow-long", "external review window")
        self.assertEqual(allowed.returncode, 0, allowed.stderr)
        self.assertEqual(
            plan_state.load(self.plan)["tasks"][0]["allow_long"], "external review window"
        )
        self.assertEqual(
            self.cli("plan", "done", self.plan, "owner-wait", "--took", "11000").returncode, 2
        )
        plan_state.update(self.plan, "start", "owner-wait", now=0)
        plan_state.update(self.plan, "done", "owner-wait", now=11000)
        self.assertEqual(plan_state.load(self.plan)["tasks"][0]["actual_s"], 11000)

    def test_custom_limit_and_task_json_cannot_bypass_admission(self):
        # why: all task admission paths obey the configured limit and validate override reasons.
        # catches: hard-coding two hours or checking only --seconds.
        self.config.write_text('{"max_task_seconds": 60}')
        self.assertEqual(self.cli("plan", "init", self.plan).returncode, 0)
        for task in (self.task("json-wait", 61), self.task("blank", 61, allow_long=" ")):
            with self.subTest(task=task["id"]):
                result = self.cli(
                    "plan",
                    "add",
                    self.plan,
                    task["id"],
                    "--task-json",
                    json.dumps(task),
                    "--config",
                    self.config,
                )
                self.assertEqual(result.returncode, 2, result.stderr)
        result = self.cli(
            "plan",
            "scope",
            self.plan,
            "--add-json",
            json.dumps(self.task("scope-wait", 10800)),
            "--reason",
            "new",
        )
        self.assertEqual(result.returncode, 2)
        self.assertEqual(plan_state.load(self.plan)["tasks"], [])

    def test_eta_warns_once_per_task_and_legacy_long_plans_still_work(self):
        # why: permitted long waits and overrun elapsed time both stay visible.
        # catches: suppressing allowed warnings, checking only remainders, or refusing legacy plans.
        tasks = [
            self.task("allowed-wait", 10800, allow_long="external review window"),
            self.task("overrun", 60, status="running", started_at=1000),
        ]
        self.plan.write_text(json.dumps({"tasks": tasks}))
        result = self.cli("eta", self.plan, "--now", "10000", "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        forecast = json.loads(result.stdout)
        self.assertEqual(
            forecast["warnings"],
            [
                "task allowed-wait: forecast/cut 3 h exceeds task limit 2 h; "
                "decompose it or recalibrate; "
                "allowed: external review window",
                "task overrun: elapsed 2 h 30 min exceeds task limit 2 h; "
                "decompose it or recalibrate",
                "task overrun: remaining support re-forecast using bounded tail",
            ],
        )
        html = eta_html.render(forecast, {"tasks": tasks})
        self.assertLess(html.index("task overrun:"), html.index('data-role="summary"'))
        for action in ("show", "sync"):
            with self.subTest(action=action):
                shown = self.cli(
                    "plan", action, self.plan, "--at", "1970-01-01T02:46:40Z", "--json"
                )
                self.assertEqual(shown.returncode, 0, shown.stderr)
                self.assertEqual(json.loads(shown.stdout)["warnings"], forecast["warnings"])

    def test_short_tasks_are_quiet_and_forecast_only_excess_warns(self):
        # why: warn on per-task forecasts, never on a sum of reasonable tasks.
        # catches: warning on total duration or ignoring forecast_s on agent tasks.
        plan = {"tasks": [self.task("one", 7200), self.task("two", 7199)]}
        result = deliverable.simulate(plan, [], {}, now=10000, draws=100)
        self.assertEqual(result["warnings"], [])
        plan["tasks"][1]["seconds"] = 7201
        result = deliverable.simulate(plan, [], {}, now=10000, draws=100)
        self.assertEqual(len(result["warnings"]), 1)
        self.assertIn("task two:", result["warnings"][0])

    def test_learned_machine_forecast_obeys_configured_warning_limit(self):
        # why: a long forecast without hand-entered seconds must still be flagged.
        # catches: checking declared seconds only, or ignoring config during forecasting.
        task = dict(id="measured-suite", type="machine", what="suite:full", host="synthetic")
        timing = dict(
            project=local_runs.identity("/demo"), what="suite:full", host="synthetic", seconds=90
        )
        result = deliverable.simulate(
            {"cwd": "/demo", "tasks": [task]},
            [],
            {"max_task_seconds": 60},
            timings=[timing],
            draws=100,
        )
        self.assertEqual(
            result["warnings"],
            [
                "task measured-suite: forecast/cut 90 s exceeds task limit 60 s; "
                "decompose it or recalibrate"
            ],
        )

    def test_missing_running_start_is_a_clear_plan_error(self):
        # why: malformed running tasks should be diagnosable without a traceback.
        # catches: indexing started_at without validating the running task.
        self.plan.write_text(json.dumps({"tasks": [self.task("broken-run", 60, status="running")]}))
        result = self.cli("eta", self.plan)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(
            result.stderr, "agentpace: task broken-run: running task needs a valid started_at\n"
        )

    def test_panel_worker_reports_error_class_and_redacts_token(self):
        # why: background forecast errors need an actionable diagnostic without leaking credentials.
        # catches: swallowing exceptions or printing the unredacted task name containing a token.
        self.env.update(
            T3_PANEL_URL="http://127.0.0.1:1",
            T3_THREAD_ID="synthetic",
            T3_PANEL_TOKEN="secret-token",
        )
        for task_id, shown in (("broken-run", "broken-run"), ("secret-token", "[redacted]")):
            with self.subTest(task_id=task_id):
                self.plan.write_text(
                    json.dumps({"tasks": [self.task(task_id, 60, status="running")]})
                )
                result = subprocess.run(
                    [sys.executable, "-m", "agentpace.t3_panels", str(self.plan), "10000"],
                    cwd=self.root,
                    env=self.env,
                    capture_output=True,
                    text=True,
                    timeout=10,
                )
                self.assertEqual(result.returncode, 0)
                self.assertEqual(
                    result.stderr,
                    f"agentpace: could not update the T3 estimate panel: ValueError: task {shown}: "
                    "running task needs a valid started_at\n",
                )

    def test_panel_export_contains_both_warnings_at_the_top(self):
        # why: warnings must reach the real T3 export rather than only the ETA CLI.
        # catches: dropping warnings between the forecast and the panel renderer.
        from tests.test_t3_panels import panel_server

        self.plan.write_text(
            json.dumps(
                {
                    "tasks": [
                        self.task("allowed-wait", 10800, allow_long="external review window"),
                        self.task("overrun", 60, status="running", started_at=1000),
                    ]
                }
            )
        )
        with panel_server() as (url, requests):
            self.env.update(T3_PANEL_URL=url, T3_THREAD_ID="synthetic", T3_PANEL_TOKEN="stub-token")
            result = subprocess.run(
                [sys.executable, "-m", "agentpace.t3_panels", str(self.plan), "10000"],
                cwd=self.root,
                env=self.env,
                capture_output=True,
                text=True,
                timeout=10,
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(requests), 1)
        html = Path(requests[0][2]["html"]["path"]).read_text()
        self.assertLess(html.index("task allowed-wait:"), html.index('data-role="summary"'))
        self.assertLess(html.index("task overrun:"), html.index('data-role="summary"'))

    def test_admission_and_warning_use_exact_readable_policy_durations(self):
        # why: a few seconds above a large limit must not collapse into identical exponent text.
        # catches: raw %g seconds in admission, forecasts, elapsed time or the threshold.
        for seconds, label, estimate, elapsed in (
            (86400, "1 d", "1 d 1 s", "1 d 2 s"),
            (1209600, "14 d", "14 d 1 s", "14 d 2 s"),
            (90061, "1 d 1 h 1 min 1 s", "1 d 1 h 1 min 2 s", "1 d 1 h 1 min 3 s"),
            (5000, "1 h 23 min 20 s", "1 h 23 min 21 s", "1 h 23 min 22 s"),
        ):
            config = {"max_task_seconds": seconds}
            task = dict(id="long", seconds=seconds + 1, status="running", started_at=0)
            with self.assertRaises(ValueError) as error:
                task_limits.admit(task, config)
            self.assertEqual(
                str(error.exception),
                f"task long: estimate {estimate} exceeds task limit {label}; "
                "decompose it or recalibrate",
            )
            self.assertEqual(
                task_limits.warnings([task], config, now=seconds + 2),
                [
                    f"task long: forecast/cut {estimate}; elapsed {elapsed} "
                    f"exceeds task limit {label}; decompose it or recalibrate"
                ],
            )
