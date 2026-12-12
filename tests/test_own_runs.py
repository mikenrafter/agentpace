"""Your own runs beside the seed's (0.19.0, ruling R4): an output only, never a change to the range.

Every test runs in a scratch `AGENTPACE_HOME` on SYNTHETIC rows, with the seed folder patched to a
synthetic one, so no real store is read and the counts are known.
"""

import contextlib
import io
import json
import os
import re
import statistics
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from agentpace import cli, own, paths, render, schema
from agentpace import estimate as est
from tests.synthetic import dataset, row, write_store

DRAWS = ("--draws", "300")
MINE = "fedcba9876543210"
PLAN = {
    "agent_cap": 2,
    "model": "claude-opus-5-5",
    "tasks": [
        {"id": "schema", "kind": "feature"},
        {"id": "api", "kind": "feature", "depends_on": ["schema"]},
        {"id": "fix", "kind": "bugfix", "depends_on": ["api"]},
        {"id": "review", "kind": "review", "depends_on": ["fix"]},
    ],
}
OTHER_PLAN = {
    "agent_cap": 3,
    "model": "claude-opus-5-5",
    "tasks": [{"id": "look", "kind": "review"}, {"id": "write", "kind": "docs"}],
}


def mine(count, kind="feature", risk="normal", model="claude-opus-5-5", tag="m", base=600):
    """`count` completed runs of yours in one cell, each in its own session."""
    return [
        row(
            task_kind=kind,
            risk=risk,
            model=model,
            contributor=MINE,
            batch=f"{tag}{i:011d}",
            duration_s=base + 7 * i,
            week="2026-W07",
        )
        for i in range(count)
    ]


def seed_rows():
    """The synthetic seed: three busy cells, plus five bugfix runs, under the 30-run floor."""
    rows = dataset()
    rows += [
        row(task_kind="bugfix", batch=f"b{i:011d}", duration_s=400 + i, week="2026-W03")
        for i in range(5)
    ]
    return rows


def completed(rows, kind, risk, model="claude-opus-5-5"):
    return [
        r["duration_s"]
        for r in rows
        if (r["task_kind"], r["risk"], r["model"]) == (kind, risk, model)
        and r["outcome"] == "completed"
        and r["duration_s"] > 0
    ]


def without_block(text):
    """`text` with every own-runs block and the blank line above it taken out."""
    while "\n\n" + render.OWN_RUNS in text:
        start = text.index("\n\n" + render.OWN_RUNS)
        end = text.find("\n\n", start + 2)
        if end < 0:  # the block ends the text: keep the final newline print adds
            end = len(text) - text.endswith("\n")
        text = text[:start] + text[end:]
    return text


class Scratch(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.home = self.root / "home"
        self.home.mkdir()
        patch = mock.patch.dict(os.environ, {"AGENTPACE_HOME": str(self.home)})
        patch.start()
        self.addCleanup(patch.stop)
        self.seed = seed_rows()
        self.use_seed(self.seed)
        self.plan = self.write_plan("plan.json", PLAN)

    def use_seed(self, rows, name="seed"):
        folder = self.root / name
        folder.mkdir()
        schema.write_rows(folder / "runs.jsonl", rows)
        patch = mock.patch.object(paths, "seed_dir", return_value=folder)
        patch.start()
        self.addCleanup(patch.stop)
        return folder

    def store(self, rows):
        write_store(paths.local_runs(), rows)

    def write_plan(self, name, document):
        path = self.root / name
        path.write_text(json.dumps(document), encoding="utf-8")
        return str(path)

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(list(args))
        self.assertEqual(code, 0, err.getvalue())
        return out.getvalue()

    def estimate(self, *extra):
        return self.run_cli("estimate", self.plan, *DRAWS, *extra)


class WhenItShows(Scratch):
    def test_each_side_median_from_30_runs_and_the_count_below(self):
        yours = mine(41, base=900) + mine(12, kind="review", risk="low", tag="r", base=100)
        self.store(yours)
        out = self.estimate()
        feature = statistics.median(completed(yours, "feature", "normal"))
        seed_feature = statistics.median(completed(self.seed, "feature", "normal"))
        seed_n = len(completed(self.seed, "feature", "normal"))
        seed_review = completed(self.seed, "review", "low")
        expected = [
            "",
            render.OWN_RUNS,
            f"  feature x normal x claude-opus-5-5: yours {render.duration(feature)} (n=41), "
            f"seed {render.duration(seed_feature)} (n={seed_n})",
            "  review x low x claude-opus-5-5: yours n=12, too few to show (need 30), "
            f"seed {render.duration(statistics.median(seed_review))} (n={len(seed_review)})",
            "",
            "Warnings:",
        ]
        lines = out.splitlines()
        start = lines.index(render.OWN_RUNS) - 1
        self.assertEqual(lines[start : start + len(expected)], expected)
        # The plan's bugfix cell holds no run of yours, so it has no line (R4 as amended in A12).
        self.assertNotIn("  bugfix x normal x claude-opus-5-5: yours", out)

    def test_the_floor_is_30_on_each_side(self):
        self.store(mine(29))
        self.assertIn("yours n=29, too few to show (need 30)", self.estimate())
        self.store(mine(30) + mine(1, kind="bugfix", tag="g"))
        median = render.duration(statistics.median(completed(mine(30), "feature", "normal")))
        self.assertIn(f"yours {median} (n=30)", self.estimate())
        self.assertIn(
            "  bugfix x normal x claude-opus-5-5: yours n=1, too few to show (need 30), "
            "seed n=5, too few to show (need 30)",
            self.estimate(),
        )

    def test_only_completed_runs_with_a_duration_count(self):
        rows = mine(30)
        rows[0]["outcome"] = "failed"
        rows[1]["outcome"] = "unknown"
        rows[2]["duration_s"] = 0
        self.store(rows)
        self.assertIn("yours n=27, too few to show (need 30)", self.estimate())

    def test_rows_match_on_the_cells_own_levels_only(self):
        # Your runs on another model, or at another risk, are not in the plan's cell.
        self.store(
            mine(40, model="claude-sonnet-5-5") + mine(40, risk="high", tag="h") + mine(3, tag="o")
        )
        self.assertIn(
            "  feature x normal x claude-opus-5-5: yours n=3, too few to show (need 30)",
            self.estimate(),
        )

    def test_a_cell_the_seed_never_saw_shows_seed_n_0(self):
        # The fit falls back to a broader cell; the block does not.
        self.store(mine(35, model="claude-sonnet-5-5"))
        plan = self.write_plan(
            "sonnet.json", {"model": "claude-sonnet-5-5", "tasks": [{"id": "a", "kind": "feature"}]}
        )
        out = self.run_cli("estimate", plan, *DRAWS)
        median = render.duration(statistics.median(completed(mine(35), "feature", "normal")))
        self.assertIn(
            f"  feature x normal x claude-sonnet-5-5: yours {median} (n=35), "
            "seed n=0, too few to show (need 30)",
            out,
        )

    def test_the_plan_boundary_rules_name_the_cell(self):
        # A dated id is read as its family, and a risk the rows cannot record at that kind takes
        # the kind's recorded risk, exactly as the task is looked up.
        self.store(mine(3))
        plan = self.write_plan(
            "dated.json",
            {
                "model": "claude-opus-5-5-20261001",
                "tasks": [{"id": "a", "kind": "feature", "risk": "high"}],
            },
        )
        out = self.run_cli("estimate", plan, *DRAWS)
        self.assertIn("  feature x normal x claude-opus-5-5: yours n=3,", out)

    def test_use_risk_names_the_cell_at_the_risk_as_written(self):
        self.store(mine(3, risk="high") + mine(2, tag="n"))
        plan = self.write_plan(
            "risky.json",
            {"model": "claude-opus-5-5", "tasks": [{"id": "a", "kind": "feature", "risk": "high"}]},
        )
        self.assertIn(
            "  feature x high x claude-opus-5-5: yours n=3,",
            self.run_cli("estimate", plan, *DRAWS, "--use-risk"),
        )
        self.assertIn(
            "  feature x normal x claude-opus-5-5: yours n=2,",
            self.run_cli("estimate", plan, *DRAWS),
        )
        compared = self.run_cli("compare", plan, plan, *DRAWS, "--use-risk")
        self.assertEqual(compared.count("  feature x high x claude-opus-5-5: yours n=3,"), 2)

    def test_a_relabeled_published_run_counts_where_the_pool_puts_it(self):
        # Five published feature runs relabeled bugfix in your store: the pool keeps your labels,
        # so the block counts them on the seed's side under bugfix, as the task table does.
        relabeled = [dict(r) for r in self.seed if r["task_kind"] == "feature"][:5]
        for r in relabeled:
            r["task_kind"] = "bugfix"
        self.store(relabeled + mine(3) + mine(1, kind="bugfix", tag="g"))
        out = self.estimate()
        # A task row ends `<criticality>%  <cell> (n=<n>)`; a block line is `  <cell>: yours ...`.
        table = dict((cell, int(n)) for cell, n in re.findall(r"(?m)%  (\S.*?) \(n=(\d+)\)$", out))
        block = {
            cell: [int(n) for n in re.findall(r"n=(\d+)", sides)]
            for cell, sides in re.findall(r"(?m)^  (\S.*?): (yours .*)$", out)
        }
        feature = "feature x normal x claude-opus-5-5"
        bugfix = "bugfix x normal x claude-opus-5-5"
        self.assertEqual(block[feature][0], 3)
        self.assertEqual(block[bugfix], [1, 10])
        for cell in (feature, bugfix):
            with self.subTest(cell=cell):
                self.assertEqual(sum(block[cell]), table[cell])

    def test_a_task_with_no_model_is_its_kind_and_risk(self):
        self.store(mine(2) + mine(2, model="claude-sonnet-5-5", tag="s"))
        plan = self.write_plan("nomodel.json", {"tasks": [{"id": "a", "kind": "feature"}]})
        self.assertIn("  feature x normal: yours n=4,", self.run_cli("estimate", plan, *DRAWS))

    def test_each_distinct_cell_once_in_plan_order(self):
        self.store(
            mine(1, kind="review", risk="low", tag="r") + mine(1, kind="bugfix", tag="g") + mine(1)
        )
        cells = [
            line
            for line in self.estimate().splitlines()
            if line.startswith("  ") and ": yours" in line
        ]
        self.assertEqual(
            [line.split(":")[0].strip() for line in cells],
            [
                "feature x normal x claude-opus-5-5",
                "bugfix x normal x claude-opus-5-5",
                "review x low x claude-opus-5-5",
            ],
        )

    def test_no_ratio_difference_or_percentage(self):
        self.store(mine(40))
        lines = self.estimate().split(render.OWN_RUNS)[1].split("Warnings:")[0]
        for word in ("%", "ratio", "minus", "faster", "slower", "adjusted range", "x the"):
            with self.subTest(word=word):
                self.assertNotIn(word, lines)


class WhenItDoesNot(Scratch):
    def test_not_with_the_seed_alone(self):
        self.assertNotIn(render.OWN_RUNS, self.estimate())
        self.assertNotIn("own_runs", json.loads(self.estimate("--json")))

    def test_not_with_data(self):
        self.store(mine(40))
        rows = self.root / "chosen.jsonl"
        write_store(rows, self.seed + mine(40))
        self.assertNotIn(render.OWN_RUNS, self.estimate("--data", str(rows)))
        self.assertNotIn("own_runs", json.loads(self.estimate("--data", str(rows), "--json")))

    def test_not_when_every_local_row_is_published(self):
        # A published run relabeled locally is still the seed's run: the key is the run, not its
        # labels.
        published = [dict(r) for r in self.seed[:60]]
        published[0]["task_kind"] = "migration"
        published[0]["risk"] = "high"
        self.store(published)
        self.assertNotIn(render.OWN_RUNS, self.estimate())
        self.assertNotIn("own_runs", json.loads(self.estimate("--json")))

    def test_not_beside_the_example(self):
        self.store(mine(40))
        out = self.run_cli("estimate", "--example", *DRAWS)
        self.assertNotIn(render.OWN_RUNS, out)
        self.assertNotIn(
            "own_runs", json.loads(self.run_cli("estimate", "--example", *DRAWS, "--json"))
        )

    def test_not_when_no_cell_the_plan_names_holds_a_run_of_yours(self):
        # Your runs on another model, or ones that did not complete in the plan's cells, leave
        # no line, so there is no block and no key (R4 as amended in A12).
        rows = mine(40, model="claude-sonnet-5-5") + mine(3, tag="f")
        for r in rows[-3:]:
            r["outcome"] = "failed"
        self.store(rows)
        self.assertNotIn(render.OWN_RUNS, self.estimate())
        self.assertNotIn("own_runs", json.loads(self.estimate("--json")))
        other = self.write_plan("other.json", OTHER_PLAN)
        self.assertNotIn(render.OWN_RUNS, self.run_cli("compare", self.plan, other, *DRAWS))
        sides = json.loads(self.run_cli("compare", self.plan, other, *DRAWS, "--json"))
        self.assertNotIn("own_runs", sides["a"])
        self.assertNotIn("own_runs", sides["b"])

    def test_a_cell_with_no_run_of_yours_has_no_entry(self):
        keys = {schema.dedupe_key(r) for r in self.seed}
        tasks = [
            est.Task(id="a", kind="feature", model="claude-opus-5-5"),
            est.Task(id="b", kind="bugfix", model="claude-opus-5-5"),
        ]
        (cell,) = own.beside(tasks, [*self.seed, *mine(2)], keys)
        self.assertEqual(cell.cell, "feature x normal x claude-opus-5-5")
        self.assertEqual(own.beside(tasks[1:], [*self.seed, *mine(2)], keys), ())

    def test_yours_is_decided_by_the_run_key(self):
        keys = {schema.dedupe_key(r) for r in self.seed}
        task = [est.Task(id="a", kind="feature", model="claude-opus-5-5")]
        self.assertEqual(own.beside(task, self.seed, keys), ())
        (cell,) = own.beside(task, [*self.seed, *mine(2)], keys)
        self.assertEqual(cell.yours, own.Side(n=2, median_s=None))
        self.assertEqual(cell.seed.n, len(completed(self.seed, "feature", "normal")))


class NothingElseMoves(Scratch):
    """The same pooled rows, once with yours unpublished and once with them in the seed: the
    only change anywhere is the block, and the `own_runs` key."""

    def setUp(self):
        super().setUp()
        self.yours = mine(41) + mine(12, kind="review", risk="low", tag="r", base=100)
        self.store(self.yours)
        self.other = self.write_plan("other.json", OTHER_PLAN)

    def both(self, *args):
        shown = self.run_cli(*args)
        self.use_seed(self.seed + self.yours, name="seed-with-yours")
        hidden = self.run_cli(*args)
        return shown, hidden

    def test_estimate_text(self):
        shown, hidden = self.both("estimate", self.plan, *DRAWS)
        self.assertNotIn(render.OWN_RUNS, hidden)
        block = shown[shown.index("\n\n" + render.OWN_RUNS) : shown.index("\n\nWarnings:")]
        self.assertEqual(shown.replace(block, "", 1), hidden)
        self.assertEqual(without_block(shown), hidden)

    def test_estimate_json(self):
        shown, hidden = self.both("estimate", self.plan, *DRAWS, "--json")
        with_block, without = json.loads(shown), json.loads(hidden)
        keys = list(with_block)
        self.assertEqual(keys[keys.index("own_runs") + 1], "human")
        self.assertEqual(keys[-1], "idle_cap")
        cells = with_block.pop("own_runs")
        self.assertEqual(with_block, without)
        self.assertEqual(list(with_block), list(without))
        self.assertEqual(
            cells[0],
            {
                "cell": "feature x normal x claude-opus-5-5",
                "yours": {
                    "n": 41,
                    "median_s": float(
                        statistics.median(completed(self.yours, "feature", "normal"))
                    ),
                },
                "seed": {
                    "n": len(completed(self.seed, "feature", "normal")),
                    "median_s": float(statistics.median(completed(self.seed, "feature", "normal"))),
                },
            },
        )
        self.assertEqual([cell["cell"] for cell in cells][1:], ["review x low x claude-opus-5-5"])
        self.assertEqual(cells[1]["yours"], {"n": 12, "median_s": None})

    def test_compare_shows_it_on_both_sides(self):
        shown, hidden = self.both("compare", self.plan, self.other, *DRAWS)
        side_a, side_b = shown.split("Plan B, the second file:\n")
        self.assertIn("  feature x normal x claude-opus-5-5: yours", side_a)
        self.assertIn("  review x low x claude-opus-5-5: yours n=12", side_b)
        self.assertNotIn("  docs x normal x claude-opus-5-5: yours", side_b)
        self.assertNotIn("feature x normal x claude-opus-5-5: yours", side_b)
        self.assertEqual(shown.count(render.OWN_RUNS), 2)
        self.assertEqual(without_block(shown), hidden)

    def test_compare_sides_equal_estimate(self):
        out = self.run_cli("compare", self.plan, self.other, *DRAWS)
        a = self.run_cli("estimate", self.plan, *DRAWS)
        b = self.run_cli("estimate", self.other, *DRAWS)
        self.assertTrue(
            out.startswith(f"Plan A, the first file:\n{a}\nPlan B, the second file:\n{b}\n")
        )
        sides = json.loads(self.run_cli("compare", self.plan, self.other, *DRAWS, "--json"))
        self.assertEqual(
            sides["a"], json.loads(self.run_cli("estimate", self.plan, *DRAWS, "--json"))
        )
        self.assertEqual(sides["b"]["own_runs"][0]["cell"], "review x low x claude-opus-5-5")

    def test_compare_json(self):
        shown, hidden = self.both("compare", self.plan, self.other, *DRAWS, "--json")
        with_block, without = json.loads(shown), json.loads(hidden)
        for side in ("a", "b"):
            with_block[side].pop("own_runs")
        self.assertEqual(with_block, without)

    def test_nothing_is_recorded_about_it(self):
        self.run_cli("estimate", self.plan, *DRAWS, "--record")
        ledger = paths.forecasts_file().read_text(encoding="utf-8")
        self.assertNotIn("own_runs", ledger)
        self.assertNotIn("yours", ledger)


if __name__ == "__main__":
    unittest.main()
