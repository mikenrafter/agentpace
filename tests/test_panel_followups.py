"""Post-install regressions for the planning limit and visible scenario state."""

import unittest
from unittest.mock import patch

from agentpace import deliverable, local_runs, panel_html, panel_model


class PanelFollowups(unittest.TestCase):
    def test_invalid_tail_is_rejected_even_without_running_tasks(self):
        # why: a config error must be actionable before any task begins running.
        # catches: converting null, accepting bool/nonfinite/zero, or validating only running tasks.
        plan = dict(tasks=[dict(id="next", type="wait", seconds=10, basis="test")])
        for value in (None, False, True, 0, -5, float("inf"), float("nan"), "7200"):
            with (
                self.subTest(value=value),
                self.assertRaisesRegex(
                    ValueError, "running_tail_seconds must be a finite positive number"
                ),
            ):
                deliverable.simulate(plan, [], {"running_tail_seconds": value}, now=0, draws=100)

    def test_configured_limit_is_friendly_information_not_a_choice(self):
        # why: a fixed policy must not promise an actionable alternative.
        # catches: hardcoding 2 h, retaining a tail button, or formatting fractional hours.
        plan = dict(tasks=[dict(id="next", type="wait", seconds=10, basis="test")])
        for config, label in (
            ({}, "2 h"),
            ({"max_task_seconds": 4980}, "1 h 23 min"),
            ({"running_tail_seconds": 90}, "90 s"),
            ({"running_tail_seconds": 5000.1234567}, "1 h 23 min 20 s"),
        ):
            with self.subTest(config=config):
                result = deliverable.simulate(plan, [], config, now=0, draws=100)
                with patch.object(local_runs, "workq_text", return_value={}):
                    model = panel_model.build(result, plan)
                    page = panel_html.render(result, plan)
                self.assertEqual(
                    model["tail_statement"], f"Running tasks are planned to at most {label} more"
                )
                self.assertFalse(any(c["k"] == "tail" for c in model["controls"]))
                self.assertIn('id="panel-data"', page)

    def test_day_limits_keep_days_and_remainders(self):
        # why: long planning limits should remain readable at and beyond a day.
        # catches: rendering every day as 24 h or dropping sub-day remainders.
        for seconds, label in (
            (86399, "23 h 59 min 59 s"),
            (86400, "1 d"),
            (1209600, "14 d"),
            (90061, "1 d 1 h 1 min 1 s"),
            (5000, "1 h 23 min 20 s"),
        ):
            plan = dict(tasks=[dict(id="next", type="wait", seconds=seconds + 60, basis="test")])
            row = local_runs.make_row(
                start=-seconds - 2,
                end=-1,
                model="sol",
                kind="implementation",
                project=".",
                session="long",
            )
            result = deliverable.simulate(
                plan, [row], {"max_task_seconds": seconds}, now=0, draws=100
            )
            with patch.object(local_runs, "workq_text", return_value={}):
                model = panel_model.build(result, plan)
            self.assertEqual(
                model["tail_statement"], f"Running tasks are planned to at most {label} more"
            )
            self.assertIn(
                f"1 timing runs over {label} screened from forecasts; observations retained",
                result["warnings"],
            )
            self.assertEqual(model["task_limit_label"], label)

    def test_scenario_override_uses_the_documented_limit_spelling(self):
        # why: the scenario scheduler must not silently ignore the same key the config uses.
        # catches: reading the obsolete internal tail key instead of running_tail_seconds.
        task = dict(id="run", type="wait", status="running", track="default")
        summary = dict(commit=5000, p50=5500, p80=6000, tail_ceiling=7200, policy_cuts={})
        projection = panel_model.project([task], {"run": summary}, {"running_tail_seconds": 90}, 1)
        self.assertEqual(projection["run"]["end"], [1.5, 1.5, 1.5])
