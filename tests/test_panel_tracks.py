"""Panel contracts through plan persistence and the production scheduler."""

import copy
import json
import tempfile
import unittest
from pathlib import Path

from agentpace import deliverable, local_runs, plan_state, run_forecast


class PanelTracks(unittest.TestCase):
    def plan(self):
        return dict(
            id="fixture",
            cwd=".",
            deliverables=[dict(id="ship", name="Ship", done_when="installed")],
            tracks=[
                dict(id="build", name="Build", deliverable="ship"),
                dict(id="install", name="Install", deliverable="ship", after=["build"]),
            ],
            midpoints=[dict(id="built", name="Built", track="build", endpoint=True)],
            tasks=[
                dict(
                    id="compile",
                    type="machine",
                    seconds=120,
                    basis="measured",
                    track="build",
                    midpoint="built",
                ),
                dict(id="install", type="wait", seconds=30, basis="owner", track="install"),
            ],
        )

    def test_track_dependencies_reach_scheduler(self):
        # why: track after must affect real ETA, not just the panel grouping.
        # catches: ignoring track dependencies; independent tasks finish at 120 instead of 150.
        result = deliverable.simulate(self.plan(), [], {}, now=100, draws=100)
        self.assertEqual(result["commit"], 150)
        self.assertEqual(result["schedule"]["tasks"]["install"]["start_s"], 120)

    def test_normalization_is_backward_compatible_and_pure(self):
        # why: old plans need one deliverable/track without rewriting the source.
        # catches: requiring new fields or mutating a plan during export.
        from agentpace import plan_layout

        old = dict(id="old", deliverable="Legacy", tasks=[dict(id="a", type="wait")])
        before = copy.deepcopy(old)
        layout = plan_layout.normalize(old)
        self.assertEqual(old, before)
        self.assertEqual([d["name"] for d in layout.get("deliverables", [])], ["Legacy"])
        self.assertEqual(layout["tasks"][0]["track"], layout["tracks"][0]["id"])

    def test_invalid_links_refused_before_persistence(self):
        # why: dangling references should not break a later ETA update.
        # catches: validating only at rendering time.
        plan = self.plan()
        plan["tasks"][0]["track"] = "missing"
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "plan.json"
            with self.assertRaises(ValueError):
                plan_state.create(path, plan, now=0)
            self.assertFalse(path.exists())
            plan["tasks"][0]["track"] = "build"
            plan_state.create(path, plan, now=0)
            self.assertTrue(path.exists())

    def test_overrun_tail_bounded_and_warned(self):
        # why: #118 must not turn an overrun into a multi-day conditional tail.
        # catches: capping only extrapolation, leaving supported long tails unbounded.
        plan = dict(
            tasks=[
                dict(
                    id="long",
                    type="wait",
                    seconds=300000,
                    basis="stated",
                    status="running",
                    started_at=0,
                )
            ]
        )
        result = deliverable.simulate(plan, [], {}, now=1000, draws=100)
        self.assertLessEqual(result["p80"], 7200)
        self.assertLess(result["p50"], result["p80"])
        self.assertTrue(any("tail capped" in warning for warning in result["warnings"]))

    def test_long_history_screened_without_deleting_observations(self):
        # why: a seven-hour run must not set future P80; retain the raw measurement.
        # catches: filtering only stored observations, bypassed by plan completion history.
        rows = [
            local_runs.make_row(
                start=0, end=v, model="sol", kind="implementation", project=".", session=str(v)
            )
            for v in (60, 120, 25200)
        ]
        query = local_runs.make_row(
            start=30000, end=30001, model="sol", kind="implementation", project=".", session="new"
        )
        pairs = run_forecast.distribution(rows, query, "reference")
        self.assertEqual(sorted(v for v, _ in pairs), [60, 120])
        self.assertEqual(rows[-1]["actual_s"], 25200)

    def test_panel_exports_real_hierarchy_and_safe_data(self):
        # why: exported scripts must preserve user text without HTML/script injection.
        # catches: interpolating unescaped JSON into executable scripts.
        from agentpace import panel_html

        plan = self.plan()
        plan["deliverables"][0]["name"] = "</script><img src=x>"
        result = deliverable.simulate(plan, [], {}, now=100, draws=100)
        html = panel_html.render(result, plan)
        self.assertNotIn("</script><img src=x>", html)
        self.assertIn('id="runnow"', html)
        self.assertIn('id="sheet"', html)
        self.assertIn("What Claude receives", html)
        self.assertEqual(
            json.loads(
                html.split('id="panel-data" type="application/json">')[1].split("</script>")[0]
            )["now"],
            100,
        )

    def test_hierarchy_commands_edit_existing_tasks_atomically(self):
        # why: agents must assign existing work without hand-editing plan files.
        # catches: exposing hierarchy only through plan init and silently breaking references.
        import os
        import subprocess
        import sys

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "plan.json"
            plan_state.create(path, self.plan(), now=0)
            env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")}
            env.pop("T3_PANEL_URL", None)
            command = [sys.executable, "-m", "agentpace", "plan", "task", str(path), "--entry-json"]
            good = subprocess.run(
                [*command, json.dumps(dict(id="compile", desc="Compile the build", role="tests"))],
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(good.returncode, 0, good.stderr)
            self.assertEqual(plan_state.load(path)["tasks"][0]["desc"], "Compile the build")
            before = path.read_bytes()
            bad = subprocess.run(
                [*command, json.dumps(dict(id="compile", track="missing"))],
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(bad.returncode, 2, bad.stderr)
            self.assertEqual(path.read_bytes(), before)

    def test_track_dependency_blocks_start_until_prior_work_done(self):
        # why: a track dependency must also gate the lifecycle command.
        # catches: the ETA knows the dependency but plan start ignores it.
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "plan.json"
            plan_state.create(path, self.plan(), now=0)
            with self.assertRaises(ValueError):
                plan_state.update(path, "start", "install", now=10)
            plan_state.update(path, "start", "compile", now=0)
            plan_state.update(path, "done", "compile", now=120)
            task = plan_state.update(path, "start", "install", now=120)
            self.assertEqual(task["status"], "running")

    def test_option_projection_keeps_machine_and_owner_domains_separate(self):
        # why: more agents must not speed a machine step or the owner's reply.
        # catches: multiplying the final ETA instead of rescheduling individual work.
        from agentpace import panel_model

        plan = self.plan()
        result = deliverable.simulate(plan, [], {}, now=100, draws=100)
        model = panel_model.build(result, plan)
        # 120s machine + 30s owner. A sandbox uses the stated .6 machine factor.
        self.assertEqual(model["single_options"]["cap:3"]["install"]["end"][1], 2.5)
        self.assertEqual(model["single_options"]["boxes:remote"]["install"]["end"][1], 1.7)
        self.assertEqual(model["single_options"]["owner:fast"]["install"]["end"][1], 130 / 60)

    def test_config_clock_reaches_panel_title(self):
        # why: clock preference must apply to the T3 bar as well as the browser.
        # catches: browser-only 24-hour clock with a contradictory AM/PM title.
        from agentpace import t3_panels

        result = deliverable.simulate(self.plan(), [], {"clock": "24h"}, now=100, draws=100)
        panel = t3_panels._panel(self.plan(), result, 100, Path("/tmp/export.html"))
        self.assertRegex(panel["short"], r"~\d{2}:\d{2}$")

    def test_render_reads_full_workq_text_and_saved_emoji_from_cli(self):
        # why: the hook snapshot truncates text and omits later items; the panel needs the board.
        # catches: calling list --json, reading only six items, or dropping the saved emoji.
        import os
        import sys
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            executable = root / "workq"
            executable.write_text(
                "#!" + sys.executable + "\nimport json,sys\n"
                'assert sys.argv[1:]==["board","--json"]\n'
                'print(json.dumps({"items":[{"n":118,"text":"saved full work item",'
                ' "emoji":"🧰"}]}))\n'
            )
            executable.chmod(0o755)
            with patch.dict(os.environ, PATH=folder + os.pathsep + os.environ.get("PATH", "")):
                self.assertEqual(local_runs.workq_text(root), {118: "🧰 saved full work item"})

    def test_running_tasks_finish_without_queueing_behind_each_other(self):
        # why: running work already occupies capacity, even after the configured cap drops.
        # catches: treating an already-running task as queued behind another running task.
        tasks = [dict(id="a", status="running"), dict(id="b", status="running"), dict(id="next")]
        one = deliverable.timeline(tasks, {"a": 20, "b": 50, "next": 10}, agent_cap=1)
        two = deliverable.timeline(tasks, {"a": 20, "b": 50, "next": 10}, agent_cap=2)
        self.assertEqual([one["tasks"][k]["start_s"] for k in ("a", "b", "next")], [0, 0, 50])
        self.assertEqual([two["tasks"][k]["start_s"] for k in ("a", "b", "next")], [0, 0, 20])

    def test_overrunning_agent_keeps_a_bounded_remaining_spread(self):
        # why: an empirical tail containing only repeated values must not imply certainty.
        # catches: hard-clipping tails or trusting a collapsed set of surviving observations.
        rows = [
            local_runs.make_row(
                start=-1000,
                end=-1000 + v,
                model="sol",
                kind="implementation",
                project=".",
                session=str(v),
            )
            for v in (60, 120, 600)
        ]
        plan = dict(
            tasks=[
                dict(id="run", model="sol", kind="implementation", status="running", started_at=0)
            ]
        )
        result = deliverable.simulate(
            plan, rows, {"forecast_method": "reference"}, now=400, draws=100
        )
        task = result["tasks"][0]
        self.assertLessEqual(task["commit"], task["p50"])
        self.assertLess(task["p50"], task["p80"])
        self.assertLessEqual(task["p80"], 7200)
        self.assertTrue(any("re-forecast" in warning for warning in result["warnings"]))

    def test_linking_workq_caches_saved_prose_and_survives_an_unavailable_cli(self):
        # why: a panel refreshed outside the owner's queue must retain its saved work-item wording.
        # catches: falling back to numbered references when an exporter cannot reach workq.
        from unittest.mock import patch

        from agentpace import panel_model, plan_layout

        text = "🧰 review-ledger init copies --threat-model into shared review/threat-model.md"
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "plan.json"
            plan_state.create(path, self.plan(), now=0)
            with patch.object(local_runs, "workq_text", return_value={116: text}):
                plan_layout.set_entry(path, "deliverables", dict(id="ship", workq=[116]), now=1)
            saved = plan_state.load(path)
            self.assertEqual(saved.get("workq_cache"), {"116": text})
            result = deliverable.simulate(saved, [], {}, now=100, draws=100)
            with patch.object(
                local_runs, "workq_text", return_value={116: text, 999: "unrelated item"}
            ):
                online = panel_model.build(result, saved)
            self.assertEqual(online["workq"], {"116": text})
            with patch.object(local_runs, "workq_text", return_value=None):
                model = panel_model.build(result, saved)
            self.assertEqual(model["workq"]["116"], text)
            self.assertEqual(
                model["warnings"].count("workq unavailable; showing saved work items"), 1
            )
            self.assertEqual(next(c for c in model["controls"] if c["k"] == "cap")["act"], "yes")
            saved.pop("workq_cache")
            with patch.object(local_runs, "workq_text", return_value=None):
                unavailable = panel_model.build(result, saved)
            self.assertEqual(unavailable["warnings"].count("workq unavailable"), 1)
            self.assertEqual(unavailable["deliverables"][0]["wq"], [])
