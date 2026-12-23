"""Second-review contracts for planning bounds and configured defaults."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agentpace import deliverable, local_runs, panel_html, panel_model


class PanelRoundTwo(unittest.TestCase):
    def test_configured_tail_matches_eta_and_each_row_uses_its_own_cap(self):
        # why: the default panel cannot silently replace a configured forecast with a 2 h one.
        # catches: hardcoded 7200 defaults or per-row tails computed with the wrong cap.
        for config, ceiling in (
            ({"running_tail_seconds": 3600}, 3600),
            ({"max_task_seconds": 14400}, 14400),
        ):
            plan = dict(
                tasks=[
                    dict(
                        id="run",
                        type="wait",
                        seconds=30000,
                        basis="test",
                        status="running",
                        started_at=0,
                    )
                ]
            )
            result = deliverable.simulate(plan, [], config, now=1000, draws=100)
            with patch.object(local_runs, "workq_text", return_value={}):
                model = panel_model.build(result, plan)
            summary = result["tasks"][0]
            self.assertAlmostEqual(model["baseline"]["run"]["end"][1] * 60, summary["p50"])
            self.assertAlmostEqual(model["baseline"]["run"]["end"][2] * 60, summary["p80"])
            task = model["deliverables"][0]["tracks"][0]["ms"][0]["tasks"][0]
            self.assertEqual(set(task["tails"]), {str(ceiling)})
            self.assertAlmostEqual(task["tails"][str(ceiling)]["p80"], summary["p80"])
            control = next(c for c in model["controls"] if c["k"] == "tail")
            self.assertEqual(len(control["opts"]), 1)
            self.assertEqual(control["opts"][0][2], ceiling)
            self.assertNotIn("re-forecast", control["opts"][0][1])

    def test_scope_factor_is_applied_before_the_running_bound(self):
        # why: adding scope must not push a still-capped running task past its stated limit.
        # catches: applying scope factors after capping, or dropping the cap.
        rows = [
            local_runs.make_row(
                start=-10000,
                end=-10000 + v,
                model="sol",
                kind="implementation",
                project=".",
                session=str(v),
            )
            for v in (6000, 6600, 7200)
        ]
        plan = dict(
            tasks=[
                dict(id="agent", model="sol", kind="implementation", status="running", started_at=0)
            ]
        )
        result = deliverable.simulate(
            plan, rows, {"forecast_method": "reference"}, now=100, draws=100
        )
        task = dict(plan["tasks"][0], track="default")
        summary = result["tasks"][0]
        projection = panel_model.project(
            [task], {"agent": summary}, {"scope": {"default": 1.45}}, 1
        )
        self.assertGreater(
            summary["p80"] * 1.45, 7200
        )  # positive witness that the bound is reached
        self.assertEqual(projection["agent"]["end"][2], 120)
        self.assertGreaterEqual(projection["agent"]["end"][1], summary["p50"] / 60)

    def test_missing_link_from_nonempty_workq_warns_and_keeps_cached_prose(self):
        # why: a reachable but incomplete board must not silently look fully synchronized.
        # catches: warning only for an unavailable or completely empty board.
        plan = dict(
            deliverables=[dict(id="d", name="Ship", workq=[116, 118])],
            workq_cache={"118": "saved tail fix"},
            tasks=[dict(id="a", type="wait", seconds=5, basis="test")],
        )
        result = deliverable.simulate(plan, [], {}, now=100, draws=100)
        with patch.object(local_runs, "workq_text", return_value={116: "live ledger fix"}):
            model = panel_model.build(result, plan)
        self.assertEqual(model["workq"], {"116": "live ledger fix", "118": "saved tail fix"})
        self.assertTrue(any("missing linked" in w for w in model["warnings"]))

    def test_eta_json_documents_original_and_conditioned_samples(self):
        # why: sample arrays are diagnostic inputs, not extra independent task measurements.
        # catches: swapping original/remaining pairs or exposing an undocumented second duration.
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            plan = root / "plan.json"
            plan.write_text(
                json.dumps(
                    dict(
                        tasks=[
                            dict(
                                id="wait",
                                type="wait",
                                seconds=600,
                                basis="test",
                                status="running",
                                started_at=0,
                            )
                        ]
                    )
                )
            )
            config = root / "config.json"
            config.write_text("{}")
            env = {
                **os.environ,
                "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src"),
                "AGENTPACE_HOME": str(root),
                "AGENTPACE_VIGIL_LEDGER": str(root / "missing-ledger"),
            }
            env.pop("T3_PANEL_URL", None)
            reply = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "agentpace",
                    "eta",
                    str(plan),
                    "--now",
                    "100",
                    "--json",
                    "--config",
                    str(config),
                ],
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(reply.returncode, 0, reply.stderr)
            task = json.loads(reply.stdout)["tasks"][0]
            self.assertEqual(task["forecast_pairs"], [[600.0, 1]])
            self.assertEqual(task.get("remaining_pairs"), [[500.0, 1]])

    def test_no_second_tail_option_and_all_warnings_stay_visible_in_one_box(self):
        # why: the discarded 1 h forecast must not be offered as a manufactured speed-up.
        # catches: retaining the short-tail option or hiding a warning while consolidating boxes.
        from html.parser import HTMLParser

        plan = dict(tasks=[dict(id="a", type="wait", seconds=60, basis="test")])
        result = deliverable.simulate(plan, [], {}, now=100, draws=100)
        result["warnings"] = ["first warning", "second warning", "third warning"]

        class Warnings(HTMLParser):
            def __init__(self):
                super().__init__()
                self.boxes = []
                self.active = False

            def handle_starttag(self, tag, attrs):
                if "warnbox" in dict(attrs).get("class", "").split():
                    self.boxes.append("")
                    self.active = True

            def handle_endtag(self, tag):
                if tag == "div":
                    self.active = False

            def handle_data(self, text):
                if self.active:
                    self.boxes[-1] += text

        with patch.object(local_runs, "workq_text", return_value={}):
            model = panel_model.build(result, plan)
            html = panel_html.render(result, plan)
        tail = next(c for c in model["controls"] if c["k"] == "tail")
        self.assertEqual(len(tail["opts"]), 1)
        parser = Warnings()
        parser.feed(html)
        self.assertEqual(len(parser.boxes), 1)
        for text in result["warnings"]:
            self.assertIn(text, parser.boxes[0])
