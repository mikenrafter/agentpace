"""A plan's model read as its family (R1), the rows' weeks beside every range (R2), and the README's
bound for the one-in-ten mark (R3). Synthetic rows only; nothing here came from a real run."""

import contextlib
import dataclasses
import io
import json
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from agentpace import claims, cli, estimate, paths, render, schema
from tests.synthetic import dataset, row

REPO = Path(__file__).resolve().parent.parent
FAMILY = "claude-opus-5-5"
FAMILY_NOTE = (
    "model read as its public family for {tasks}: rows store the family, so a dated, dotted or "
    "provider-prefixed id is looked up under it."
)


def plan_document(model, **extra):
    return {
        "agent_cap": 2,
        "model": model,
        "tasks": [
            {"id": "a", "kind": "feature"},
            {"id": "b", "kind": "review", "depends_on": ["a"]},
        ],
        **extra,
    }


class ModelFamily(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model = estimate.fit(dataset(sessions=30))

    def plan(self, document):
        tasks, cap = estimate.tasks_from_json(document)
        return tasks, estimate.estimate(self.model, tasks, cap, draws=500)

    def test_dated_dotted_and_prefixed_ids_reach_the_family_cell(self):
        for written in (
            "claude-opus-5-5-20261001",
            "claude-opus-5.5",
            "anthropic/claude-opus-5-5",
            "us.anthropic.claude-opus-5-5-20261001-v1:0",
            "Claude-Opus-5-5",
        ):
            with self.subTest(written=written):
                tasks, plan = self.plan(plan_document(written))
                self.assertEqual([task.model for task in tasks], [FAMILY, FAMILY])
                self.assertTrue(all(task.model_as_family for task in tasks))
                self.assertEqual(
                    [task.cell for task in plan.tasks],
                    [f"feature x normal x {FAMILY}", f"review x low x {FAMILY}"],
                )
                self.assertTrue(all(task.n > 0 for task in plan.tasks))
                self.assertIn(
                    FAMILY_NOTE.format(tasks=f"a ({FAMILY}), b ({FAMILY})"), plan.warnings
                )

    def test_the_family_gives_the_canonical_output_plus_one_warning(self):
        _, canonical = self.plan(plan_document(FAMILY))
        _, dated = self.plan(plan_document("claude-opus-5-5-20261001"))
        note = FAMILY_NOTE.format(tasks=f"a ({FAMILY}), b ({FAMILY})")
        self.assertEqual(dated.warnings, (*canonical.warnings, note))
        self.assertEqual(dataclasses.replace(dated, warnings=canonical.warnings), canonical)

    def test_a_canonical_id_gives_no_warning(self):
        tasks, plan = self.plan(plan_document(FAMILY))
        self.assertFalse(any(task.model_as_family for task in tasks))
        self.assertFalse(any(note.startswith("model read as") for note in plan.warnings))

    def test_a_string_with_no_known_family_stays_as_written(self):
        for written in ("my-house-model", "other", "Mystery Model 7"):
            with self.subTest(written=written):
                tasks, plan = self.plan(plan_document(written))
                self.assertEqual([task.model for task in tasks], [written, written])
                self.assertFalse(any(task.model_as_family for task in tasks))
                self.assertFalse(any(note.startswith("model read as") for note in plan.warnings))

    def test_nothing_is_mapped_to_other(self):
        for written in ("my-house-model", "arn:aws:bedrock:custom", "x"):
            with self.subTest(written=written):
                tasks, _ = estimate.tasks_from_json(plan_document(written))
                self.assertNotIn("other", [task.model for task in tasks])

    def test_task_level_models_are_read_too_and_named_per_task(self):
        document = plan_document(FAMILY)
        document["tasks"][1]["model"] = "openai/gpt-6.2-sol"
        document["tasks"].append({"id": "c", "kind": "docs", "model": None})
        tasks, plan = self.plan(document)
        self.assertEqual([task.model for task in tasks], [FAMILY, "gpt-6.2-sol", None])
        self.assertIn(FAMILY_NOTE.format(tasks="b (gpt-6.2-sol)"), plan.warnings)

    def test_the_warning_never_quotes_the_written_id(self):
        _, plan = self.plan(plan_document("acme-proxy/claude-opus-5-5-20261001"))
        self.assertFalse(any("acme" in note for note in plan.warnings))


class RowsLine(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        rows = dataset(sessions=30)
        # Not completed, so not in the weeks: the line counts the runs the fit used.
        rows.append(row(outcome="failed", week="2026-W20", batch="f" * 12))
        rows.append(row(model="gpt-6-sol", week="2026-W02", batch="e" * 12))
        cls.rows = rows
        cls.model = estimate.fit(rows)

    def plan(self, document):
        tasks, cap = estimate.tasks_from_json(document)
        return estimate.estimate(self.model, tasks, cap, draws=500)

    def test_the_weeks_and_the_latest_week_by_model(self):
        document = plan_document(FAMILY)
        document["tasks"][1]["model"] = "gpt-6-sol"
        document["tasks"].append({"id": "c", "kind": "docs", "model": "gpt-6.2-astra"})
        self.assertEqual(
            render.rows_text(self.plan(document)),
            "Rows: completed runs from 2026-W01 to 2026-W06. Latest week by model in this plan: "
            "claude-opus-5-5 2026-W06, gpt-6-sol 2026-W02, gpt-6.2-astra none.",
        )

    def test_a_plan_naming_no_model_drops_the_second_sentence(self):
        plan = self.plan(plan_document(None))
        self.assertEqual(plan.model_last_week, {})
        self.assertEqual(render.rows_text(plan), "Rows: completed runs from 2026-W01 to 2026-W06.")

    def test_the_line_sits_after_the_method_and_outcomes_lines(self):
        plan = self.plan(plan_document(FAMILY))
        lines = render.plan_text(plan).splitlines()
        method = next(i for i, line in enumerate(lines) if line.startswith("Method: "))
        self.assertEqual(lines[method + 1], render.outcomes_text(plan))
        self.assertEqual(lines[method + 2], render.rows_text(plan))
        self.assertEqual(sum(line.startswith("Rows: ") for line in lines), 1)

    def test_the_json_keys(self):
        shown = json.loads(render.plan_json(self.plan(plan_document("gpt-6.2-astra"))))
        self.assertEqual(shown["rows_first_week"], "2026-W01")
        self.assertEqual(shown["rows_last_week"], "2026-W06")
        self.assertEqual(shown["model_last_week"], {"gpt-6.2-astra": None})

    def test_a_plan_built_without_weeks_prints_no_line(self):
        plan = dataclasses.replace(self.plan(plan_document(FAMILY)), rows_first_week=None)
        self.assertIsNone(render.rows_text(plan))
        self.assertNotIn("Rows: ", render.plan_text(plan))

    def test_weeks_are_bookkeeping_only(self):
        moved = [{**r, "week": "2026-W30"} for r in self.rows]
        before = self.plan(plan_document(FAMILY))
        tasks, cap = estimate.tasks_from_json(plan_document(FAMILY))
        after = estimate.estimate(estimate.fit(moved), tasks, cap, draws=500)
        blank = {"rows_first_week": None, "rows_last_week": None, "model_last_week": {}}
        self.assertEqual(dataclasses.replace(before, **blank), dataclasses.replace(after, **blank))
        self.assertEqual(
            render.rows_text(after).split(".")[0], "Rows: completed runs from 2026-W30 to 2026-W30"
        )


class RowsLineCommand(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        patch = mock.patch.dict(os.environ, {"AGENTPACE_HOME": str(self.root / "home")})
        patch.start()
        self.addCleanup(patch.stop)
        self.data = self.root / "runs" / "runs.jsonl"
        schema.write_rows(self.data, dataset(sessions=20))
        self.plan_a = self.root / "a.json"
        self.plan_a.write_text(json.dumps(plan_document("claude-opus-5.5")), encoding="utf-8")
        self.plan_b = self.root / "b.json"
        self.plan_b.write_text(json.dumps(plan_document(None, agent_cap=3)), encoding="utf-8")

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(list(args))
        self.assertEqual(code, 0, err.getvalue())
        return out.getvalue()

    def test_compare_sides_equal_estimate(self):
        common = ("--data", str(self.data), "--draws", "300")
        first = self.run_cli("estimate", str(self.plan_a), *common)
        second = self.run_cli("estimate", str(self.plan_b), *common)
        both = self.run_cli("compare", str(self.plan_a), str(self.plan_b), *common)
        self.assertIn(
            f"Plan A, the first file:\n{first.rstrip()}\n\nPlan B, the second file:", both
        )
        self.assertIn(f"Plan B, the second file:\n{second.rstrip()}\n\n", both)
        self.assertIn(
            "Rows: completed runs from 2026-W01 to 2026-W06. Latest week by model in this plan: "
            "claude-opus-5-5 2026-W06.",
            first,
        )
        self.assertIn("Rows: completed runs from 2026-W01 to 2026-W06.\n", second)


class CompareSameTasks(unittest.TestCase):
    """A model written as a dated id names the same tasks as its family, so `compare` gives the
    gap sentence it gives for the canonical plan, never the one for different tasks."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        patch = mock.patch.dict(os.environ, {"AGENTPACE_HOME": str(self.root / "home")})
        patch.start()
        self.addCleanup(patch.stop)

    def write(self, name, **changes):
        document = {**json.loads((REPO / "examples" / "plan.json").read_text(encoding="utf-8"))}
        document.update(changes)
        path = self.root / name
        path.write_text(json.dumps(document), encoding="utf-8")
        return str(path)

    def comparison(self, a, b):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["compare", a, b, "--draws", "1000"])
        self.assertEqual(code, 0, err.getvalue())
        return out.getvalue().rsplit("Plan totals on the session clock, side by side:", 1)[1]

    def test_a_dated_id_gives_the_canonical_gap_sentence(self):
        base = self.write("a.json")
        canonical = self.comparison(base, self.write("b.json", agent_cap=4))
        dated = self.comparison(
            base, self.write("c.json", agent_cap=4, model="claude-opus-5-5-20261001")
        )
        self.assertEqual(dated, canonical)
        self.assertNotIn(render.TASKS_DIFFER, dated)
        self.assertIn(render.DIFFERENT_SESSIONS, dated)

    def test_no_run_left_out_leaves_the_mark_where_it_is(self):
        self.assertEqual(claims.bound_level(100, 0), 0.9)

    def test_at_the_edge_the_bound_is_the_longest_completed_run(self):
        self.assertEqual(claims.bound_level(9, 1), 1.0)
        self.assertEqual(claims.bound_level(90, 10), 1.0)
        rows = [row(duration_s=60 * (i + 1), batch=f"{i:012x}") for i in range(9)]
        rows.append(row(outcome="failed", batch="f" * 12))
        self.assertEqual(claims._p90_bound(rows), "claude-code from 8 min to 9 min")

    def test_past_the_edge_there_is_no_mark(self):
        self.assertIsNone(claims.bound_level(8, 1))
        self.assertIsNone(claims.bound_level(89, 10))
        self.assertIsNone(claims.bound_level(0, 3))
        rows = [row(harness="codex", batch=f"{i:012x}") for i in range(8)]
        rows.append(row(harness="codex", outcome="unknown", batch="f" * 12))
        self.assertEqual(
            claims._p90_bound(rows),
            "codex has no such mark, because more than one run in ten did not complete",
        )

    def test_between_it_reads_the_completed_runs_at_the_raised_level(self):
        durations = [60 * (i + 1) for i in range(100)]
        rows = [row(duration_s=d, batch=f"{i:012x}") for i, d in enumerate(durations)]
        rows += [row(outcome="unknown", batch=f"u{i:011x}") for i in range(5)]
        level = claims.bound_level(100, 5)
        self.assertAlmostEqual(level, 0.945)
        mark = render.duration(estimate.quantile(durations, 0.9))
        bound = render.duration(estimate.quantile(durations, level))
        self.assertEqual(claims._p90_bound(rows), f"claude-code from {mark} to {bound}")


class P90BoundReadme(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.readme = (REPO / "README.md").read_text(encoding="utf-8")
        cls.value = claims.values(
            schema.read_dataset([paths.seed_dir()]),
            json.loads((REPO / "docs" / "backtest.json").read_text(encoding="utf-8")),
        )["p90_bound"]

    def test_the_failed_runs_bullet_carries_the_sentence_and_the_marker(self):
        bullet = next(
            line
            for line in self.readme.splitlines()
            if line.startswith("- **Failed runs are under-counted.**")
        )
        self.assertIn(
            "Counting every run that did not complete as longer than any completed run moves the "
            "mark that one run in ten exceeds: <!-- claim:p90_bound -->",
            bullet,
        )

    def test_its_values_sit_only_inside_markers(self):
        unmarked = claims._MARKER.sub("", self.readme)
        self.assertNotIn(self.value, unmarked)
        for part in self.value.split("; "):
            with self.subTest(part=part):
                self.assertNotIn(part, unmarked)
        self.assertRegex(
            self.value, r"^[a-z-]+ (from \d+(\.\d)? [a-z]+ to \d+(\.\d)? [a-z]+|has no)"
        )

    def test_estimate_prints_nothing_for_it(self):
        model = estimate.fit(dataset(sessions=20))
        tasks, cap = estimate.tasks_from_json(plan_document(FAMILY))
        text = render.plan_text(estimate.estimate(model, tasks, cap, draws=300))
        self.assertNotIn("one run in ten", text)
        self.assertFalse(re.search(r"no such mark", text))


if __name__ == "__main__":
    unittest.main()
