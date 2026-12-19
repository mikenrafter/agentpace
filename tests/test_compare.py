"""`agentpace compare` (0.18.0): two plans on one fit, each side exactly as `estimate` prints it."""

import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from agentpace import cli, paths, render, schema, turns
from agentpace import estimate as est
from tests.synthetic import dataset, row, write_store
from tests.test_skills import BANNED_PHRASES

DRAWS = ("--draws", "300")
TASKS = [
    {"id": "schema", "kind": "feature"},
    {"id": "api", "kind": "feature", "depends_on": ["schema"]},
    {"id": "ui", "kind": "feature", "depends_on": ["schema"]},
    {"id": "docs", "kind": "docs", "depends_on": ["api"]},
    {"id": "review", "kind": "review", "depends_on": ["api", "ui"]},
]
# Words the rulings keep away from the human part and the plan total.
RULED = ("agent time", "not included", "left out", "excluded")
# Every sentence a comparison can print about what a gap between caps rests on.
GAP_SENTENCES = (
    render.DIFFERENT_SESSIONS,
    render.SAME_SESSIONS,
    render.SAME_SESSIONS_LIMITED,
    render.TASKS_DIFFER,
    render.LARGER_CAP_LONGER.split("{rows}")[1],
)


def plan(cap, tasks=TASKS):
    return {"agent_cap": cap, "model": "claude-opus-5-5", "tasks": tasks}


class Compare(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        patch = mock.patch.dict(os.environ, {"AGENTPACE_HOME": str(self.root / "home")})
        patch.start()
        self.addCleanup(patch.stop)
        self.data = self.root / "rows.jsonl"
        write_store(self.data, dataset())

    def write_plan(self, name, document):
        path = self.root / name
        path.write_text(json.dumps(document), encoding="utf-8")
        return str(path)

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(list(args))
        return code, out.getvalue(), err.getvalue()

    def expected_text(self, a, b, extra):
        """The compare output's two side blocks, built from two standalone `estimate` runs."""
        code_a, out_a, err_a = self.run_cli("estimate", a, *extra)
        code_b, out_b, err_b = self.run_cli("estimate", b, *extra)
        self.assertEqual((code_a, code_b), (0, 0))
        self.assertEqual(err_a, err_b)
        return f"Plan A, the first file:\n{out_a}\nPlan B, the second file:\n{out_b}\n", err_a

    def assert_sides_match(self, a, b, *extra):
        """Each text side equals standalone `estimate` byte for byte, each JSON side equals
        `estimate --json` structurally, and stderr is what `estimate` prints once."""
        sides, estimate_err = self.expected_text(a, b, extra)
        code, out, err = self.run_cli("compare", a, b, *extra)
        self.assertEqual(code, 0, err)
        self.assertTrue(out.startswith(sides), out)
        self.assertTrue(out[len(sides) :].startswith("Plan totals on the session clock"))
        self.assertEqual(err, estimate_err)
        code, compared, err = self.run_cli("compare", a, b, *extra, "--json")
        self.assertEqual(code, 0, err)
        self.assertEqual(err, estimate_err)
        shown = json.loads(compared)
        self.assertEqual(list(shown), ["a", "b"])
        for key, path in (("a", a), ("b", b)):
            _, standalone, _ = self.run_cli("estimate", path, *extra, "--json")
            self.assertEqual(shown[key], json.loads(standalone))
        return out, shown

    def table(self, out):
        return out[out.index("Plan totals on the session clock, side by side:") :]

    def assert_no_gap_sentence(self, out):
        for sentence in GAP_SENTENCES:
            self.assertNotIn(sentence, out)
        self.assertEqual(len(self.table(out).splitlines()), 9)

    def test_no_path_is_printed(self):
        a = self.write_plan("a.json", plan(1))
        b = self.write_plan("b.json", plan(4))
        code, out, err = self.run_cli("compare", a, b, "--data", str(self.data), *DRAWS)
        self.assertEqual(code, 0, err)
        for text in (a, b, "a.json", "b.json", str(self.root)):
            self.assertNotIn(text, out)
        self.assertTrue(out.startswith("Plan A, the first file:\n"))
        self.assertIn("\n\nPlan B, the second file:\n", out)

    def test_the_rows_are_fitted_once(self):
        a = self.write_plan("a.json", plan(1))
        b = self.write_plan("b.json", plan(4))
        with mock.patch.object(est, "fit", wraps=est.fit) as fit:
            code, _, err = self.run_cli("compare", a, b, "--data", str(self.data), *DRAWS)
        self.assertEqual(code, 0, err)
        fit.assert_called_once()

    def test_sides_match_estimate_with_non_default_options(self):
        tasks = [{"id": "probe", "kind": "feature", "risk": "high"}, *TASKS]
        a = self.write_plan("a.json", plan(1, tasks))
        b = self.write_plan("b.json", plan(4, tasks))
        options = ("--method", "kind", "--seed", "7", "--use-risk")
        _, shown = self.assert_sides_match(a, b, "--data", str(self.data), *options, *DRAWS)
        for side in shown.values():
            self.assertEqual((side["method"], side["seed"]), ("kind", 7))
            self.assertFalse(any(note.startswith("risk as written") for note in side["warnings"]))

    def test_sides_match_estimate_with_measured_waits_and_explicit_data(self):
        turns.write_turns(
            paths.turns_file(),
            [
                {"session": "0123456789ab", "week": "2026-W45", "gap_s": gap, "agent_turn_s": 90}
                for gap in (40, 75, 200, 610)
            ],
        )
        a = self.write_plan("a.json", plan(1))
        b = self.write_plan("b.json", plan(4))
        out, shown = self.assert_sides_match(a, b, "--data", str(self.data), *DRAWS)
        self.assertEqual(out.count("Human part (review, testing, decisions"), 2)
        self.assertEqual(out.count(": measured from your history, local."), 2)
        self.assertEqual(out.count("Idle cap: 900 s (--data rows)."), 2)
        for side in shown.values():
            self.assertEqual(side["human"]["status"], "measured")
            sources = [{"source": "--data rows", "seconds": 900}]
            self.assertEqual(side["idle_cap"], {"seconds": 900, "sources": sources})

    def test_sides_match_estimate_with_mixed_and_unknown_idle_caps(self):
        other = self.root / "other.jsonl"
        schema.write_rows(other, dataset(seed=3, sessions=8))
        mixed = self.root / "mixed.jsonl"
        write_store(mixed, dataset(seed=5, sessions=8), idle_cap_s=600)
        a = self.write_plan("a.json", plan(2))
        b = self.write_plan("b.json", plan(3))
        for data in ((self.data, mixed), (self.data, other), (other,)):
            with self.subTest(data=[path.name for path in data]):
                extra = [arg for path in data for arg in ("--data", str(path))]
                _, shown = self.assert_sides_match(a, b, *extra, *DRAWS)
                self.assertIn("idle_cap", shown["a"])
                self.assertEqual(shown["a"]["idle_cap"], shown["b"]["idle_cap"])

    def test_sides_match_estimate_with_experimental_rows_in_the_store(self):
        rows = [
            row(harness=harness, week="2026-W45", offset_s=index)
            for index, harness in enumerate(("opencode", "gemini-cli", "claude-code", "opencode"))
        ]
        # No clock record beside it: the store's idle cap is not recorded.
        schema.write_rows(paths.local_runs(), rows)
        a = self.write_plan("a.json", plan(1))
        b = self.write_plan("b.json", plan(2))
        out, shown = self.assert_sides_match(a, b, *DRAWS)
        self.assertEqual(out.count("not recorded (your local store)"), 2)
        self.assertEqual(shown["a"]["idle_cap"]["sources"][-1]["seconds"], None)
        _, _, err = self.run_cli("compare", a, b, *DRAWS)
        self.assertEqual(err.count("come from experimental adapters (gemini-cli, opencode)"), 1)

    def test_the_seed_alone_shows_no_idle_cap(self):
        a = self.write_plan("a.json", plan(1))
        b = self.write_plan("b.json", plan(3))
        out, shown = self.assert_sides_match(a, b, *DRAWS)
        self.assertNotIn("Idle cap:", out)
        self.assertNotIn("idle_cap", shown["a"])

    def test_warnings_stay_on_both_sides(self):
        tasks = [{"id": "port", "kind": "refactor", "size": "M"}, *TASKS]
        a = self.write_plan("a.json", plan(1, tasks))
        b = self.write_plan("b.json", plan(2, tasks))
        out, shown = self.assert_sides_match(a, b, "--data", str(self.data), *DRAWS)
        self.assertEqual(out.count("\nWarnings:\n"), 2)
        self.assertEqual(out.count("size ignored: stored size is measured after a run"), 2)
        for side in shown.values():
            self.assertTrue(any(note.startswith("size ignored") for note in side["warnings"]))

    def test_identical_plans_give_identical_sides_and_no_group_sentence(self):
        a = self.write_plan("a.json", plan(2))
        b = self.write_plan("b.json", plan(2))
        out, shown = self.assert_sides_match(a, b, "--data", str(self.data), *DRAWS)
        self.assertEqual(shown["a"], shown["b"])
        extra = ("--data", str(self.data), *DRAWS)
        self.assertEqual(self.run_cli("estimate", a, *extra), self.run_cli("estimate", b, *extra))
        table = self.table(out).splitlines()
        for line, name in zip(table[2:5], ("P50", "P80", "P90"), strict=True):
            self.assertTrue(line.startswith(name))
            self.assertTrue(line.endswith("  0 s"), line)
        self.assertEqual(table[6], table[7])
        self.assert_no_gap_sentence(out)
        self.assertEqual(table[-1], render.SCENARIO_NOTE)

    def model(self):
        return est.fit(schema.read_dataset([self.data]))

    def test_caps_from_different_recorded_groups(self):
        model = self.model()
        self.assertNotEqual(model.throughput(1), model.throughput(4))
        a = self.write_plan("a.json", plan(1))
        b = self.write_plan("b.json", plan(4))
        code, out, _ = self.run_cli("compare", a, b, "--data", str(self.data), *DRAWS)
        self.assertEqual(code, 0)
        table = self.table(out).splitlines()
        self.assertEqual(table[8], render.DIFFERENT_SESSIONS)
        self.assertNotIn(render.SAME_SESSIONS, out)
        self.assertNotIn(render.TASKS_DIFFER, out)
        _, standalone, _ = self.run_cli("estimate", b, "--data", str(self.data), "--json", *DRAWS)
        side = json.loads(standalone)
        self.assertEqual(
            table[7],
            f"agent_cap 4: effective parallelism {side['effective_parallelism']:.2f}, "
            f"from {side['parallelism_sessions']} sessions",
        )
        self.assertTrue(table[6].startswith("agent_cap 1: effective parallelism "))

    def test_caps_in_one_recorded_group(self):
        model = self.model()
        # Above the highest recorded peak, both caps read the last group.
        self.assertIs(model.throughput(5), model.throughput(6))
        self.assertLessEqual(model.throughput(5).values[-1], 5)
        a = self.write_plan("a.json", plan(5))
        b = self.write_plan("b.json", plan(6))
        out, shown = self.assert_sides_match(a, b, "--data", str(self.data), *DRAWS)
        for key in ("p50", "p80", "p90", "effective_parallelism", "parallelism_sessions"):
            self.assertEqual(shown["a"][key], shown["b"][key])
        table = self.table(out).splitlines()
        self.assertEqual(table[-2], render.SAME_SESSIONS)
        self.assertNotIn(render.DIFFERENT_SESSIONS, out)
        self.assertNotIn(render.SAME_SESSIONS_LIMITED, out)
        self.assertEqual(table[5].split(), ["agent_cap", "5", "6"])

    def test_the_same_tasks_in_another_order_are_the_same_tasks(self):
        a = self.write_plan("a.json", plan(5))
        b = self.write_plan("b.json", plan(6, TASKS[::-1]))
        code, out, err = self.run_cli("compare", a, b, "--data", str(self.data), *DRAWS)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.table(out).splitlines()[-2], render.SAME_SESSIONS)
        _, shown, _ = self.run_cli("compare", a, b, "--data", str(self.data), "--json", *DRAWS)
        sides = json.loads(shown)
        for key in ("p50", "p80", "p90"):
            self.assertEqual(sides["a"][key], sides["b"][key])

    def test_different_tasks_on_different_groups(self):
        a = self.write_plan("a.json", plan(1, TASKS[:3]))
        b = self.write_plan("b.json", plan(4))
        code, out, err = self.run_cli("compare", a, b, "--data", str(self.data), *DRAWS)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.table(out).splitlines()[-2], render.TASKS_DIFFER)
        self.assertNotIn(render.DIFFERENT_SESSIONS, out)
        self.assertNotIn(render.SAME_SESSIONS, out)

    def test_different_tasks_on_one_group(self):
        a = self.write_plan("a.json", plan(5, TASKS[:3]))
        b = self.write_plan("b.json", plan(6))
        out, shown = self.assert_sides_match(a, b, "--data", str(self.data), *DRAWS)
        self.assertEqual(self.table(out).splitlines()[-2], render.TASKS_DIFFER)
        self.assertNotIn(render.SAME_SESSIONS, out)
        self.assertNotEqual(shown["a"]["p90"], shown["b"]["p90"])

    def test_different_tasks_at_equal_caps(self):
        a = self.write_plan("a.json", plan(2, TASKS[:3]))
        b = self.write_plan("b.json", plan(2))
        code, out, err = self.run_cli("compare", a, b, "--data", str(self.data), *DRAWS)
        self.assertEqual(code, 0, err)
        self.assert_no_gap_sentence(out)

    def test_a_cap_that_limits_a_session_in_one_group(self):
        limited = self.root / "limited.jsonl"
        write_store(limited, [r for r in dataset() if r["parallel_agents"] >= 3])
        model = est.fit(schema.read_dataset([limited]))
        self.assertIs(model.throughput(1), model.throughput(2))
        self.assertGreater(model.throughput(1).values[-1], 1)
        a = self.write_plan("a.json", plan(1))
        b = self.write_plan("b.json", plan(2))
        out, shown = self.assert_sides_match(a, b, "--data", str(limited), *DRAWS)
        self.assertEqual(self.table(out).splitlines()[-2], render.SAME_SESSIONS_LIMITED)
        self.assertGreater(shown["a"]["p50"], shown["b"]["p50"])
        self.assertNotIn(render.SAME_SESSIONS, out)

    def test_the_larger_cap_with_the_longer_total_is_named(self):
        buckets = [
            est.ThroughputBucket(1, 1, (1.0,) * 6),
            est.ThroughputBucket(2, 2, (0.2, 0.2, 1.5, 1.5, 1.5, 1.5)),
        ]
        small = self.write_plan("a.json", plan(1))
        large = self.write_plan("b.json", plan(2))
        extra = ("--data", str(self.data), *DRAWS)
        with mock.patch.object(est, "_throughput", return_value=buckets):
            _, low, _ = self.run_cli("estimate", small, "--json", *extra)
            _, high, _ = self.run_cli("estimate", large, "--json", *extra)
            low, high = json.loads(low), json.loads(high)
            rows = [
                key.upper()
                for key in ("p50", "p80", "p90")
                if high[key] > low[key] and render.duration(high[key] - low[key]) != "0 s"
            ]
            self.assertTrue(rows)
            listed = rows[0] if len(rows) == 1 else f"{', '.join(rows[:-1])} and {rows[-1]}"
            note = render.LARGER_CAP_LONGER.format(rows=listed)
            for a, b in ((small, large), (large, small)):
                with self.subTest(order=(Path(a).name, Path(b).name)):
                    out, _ = self.assert_sides_match(a, b, *extra)
                    table = self.table(out).splitlines()
                    self.assertEqual(
                        table[-3:], [render.DIFFERENT_SESSIONS, note, render.SCENARIO_NOTE]
                    )

    def test_no_recorded_group_prints_no_group_sentence(self):
        single = self.root / "single.jsonl"
        write_store(single, dataset(sessions=40, runs_per_session=1))
        a = self.write_plan("a.json", plan(1))
        b = self.write_plan("b.json", plan(3))
        out, _ = self.assert_sides_match(a, b, "--data", str(single), *DRAWS)
        table = self.table(out).splitlines()
        self.assertEqual(
            table[6:8],
            [
                "agent_cap 1: effective parallelism not learned yet, from 0 sessions",
                "agent_cap 3: effective parallelism not learned yet, from 0 sessions",
            ],
        )
        self.assert_no_gap_sentence(out)

    def test_the_table_shows_signed_differences_b_minus_a(self):
        a = self.write_plan("a.json", plan(1, TASKS[:1]))
        b = self.write_plan("b.json", plan(1))
        out, shown = self.assert_sides_match(a, b, "--data", str(self.data), *DRAWS)
        table = self.table(out).splitlines()
        self.assertEqual(table[1].split(), ["A", "B", "B", "minus", "A"])
        for line, key in zip(table[2:5], ("p50", "p80", "p90"), strict=True):
            first, second = shown["a"][key], shown["b"][key]
            self.assertGreater(second, first)
            self.assertEqual(
                line.split(),
                [
                    key.upper(),
                    *render.duration(first).split(),
                    *render.duration(second).split(),
                    *("+" + render.duration(second - first)).split(),
                ],
            )
        self.assert_no_gap_sentence(out)
        code, out, _ = self.run_cli("compare", b, a, "--data", str(self.data), *DRAWS)
        self.assertEqual(code, 0)
        self.assertIn("-" + render.duration(shown["b"]["p90"] - shown["a"]["p90"]), out)

    def test_the_fixed_sentences(self):
        self.assertEqual(
            render.SCENARIO_NOTE,
            "The table is a scenario difference between two plans on the same data, not a proven "
            "saving, a linear speedup or a calendar deadline.",
        )
        self.assertEqual(
            render.DIFFERENT_SESSIONS,
            "The two caps take their parallelism from different recorded sessions; the gap "
            "between the totals rests on those sessions alone.",
        )
        self.assertEqual(
            render.SAME_SESSIONS,
            "Both caps use the same recorded sessions, so the totals match; the data cannot tell "
            "these caps apart.",
        )
        self.assertEqual(
            render.SAME_SESSIONS_LIMITED,
            "Both caps use the same recorded sessions; a session whose parallelism was above a cap "
            "counts at that cap, and the gap between the totals rests on that limit alone.",
        )
        self.assertEqual(
            render.TASKS_DIFFER,
            "The two plans differ in their tasks as well as in agent_cap, so the gap between the "
            "totals does not show what the caps alone change; to see that, compare the same tasks "
            "at both caps.",
        )
        self.assertEqual(
            render.LARGER_CAP_LONGER,
            "The larger cap has the longer total at {rows}. Only the median parallelism of the "
            "recorded sessions is kept from falling as the cap rises, so this can happen; it does "
            "not show that more agents slow the same work.",
        )

    def test_no_fixed_sentence_carries_banned_wording(self):
        sentences = (
            render.SCENARIO_NOTE,
            render.DIFFERENT_SESSIONS,
            render.SAME_SESSIONS,
            render.SAME_SESSIONS_LIMITED,
            render.TASKS_DIFFER,
            render.LARGER_CAP_LONGER,
        )
        for sentence in sentences:
            for phrase in (*BANNED_PHRASES, *RULED):
                with self.subTest(sentence=sentence[:30], phrase=phrase):
                    self.assertNotIn(phrase.lower(), sentence.lower())

    def test_no_banned_wording(self):
        a = self.write_plan("a.json", plan(1))
        b = self.write_plan("b.json", plan(4))
        code, out, err = self.run_cli("compare", a, b, "--data", str(self.data), *DRAWS)
        self.assertEqual(code, 0)
        for phrase in BANNED_PHRASES:
            with self.subTest(phrase=phrase):
                self.assertNotIn(phrase.lower(), (out + err).lower())
        table = self.table(out).lower()
        self.assertIn("on the session clock", table)
        for phrase in (*RULED, "human"):
            with self.subTest(phrase=phrase):
                self.assertNotIn(phrase, table)

    def test_estimate_only_flags_are_refused(self):
        a = self.write_plan("a.json", plan(1))
        b = self.write_plan("b.json", plan(2))
        for flag in (
            ("--record",),
            ("--quoted", "3 weeks"),
            ("--review-capacity", "4 PRs a day"),
            ("--plan-name", "auth API"),
            ("--revises", "3f9c21ab"),
            ("--use-size",),
            ("--turns", str(self.data)),
            ("--example",),
        ):
            with self.subTest(flag=flag[0]):
                with self.assertRaises(SystemExit) as raised:
                    self.run_cli("compare", a, b, "--data", str(self.data), *flag)
                self.assertEqual(raised.exception.code, 2)
        self.assertFalse(paths.forecasts_file().exists())

    def test_bad_plans_exit_2_and_print_nothing(self):
        good = self.write_plan("a.json", plan(1))
        broken = self.root / "broken.json"
        broken.write_text("{", encoding="utf-8")
        empty = self.write_plan("empty.json", {"agent_cap": 1})
        cases = {
            "missing": (good, str(self.root / "none.json"), "plan B: no plan file at that path"),
            "folder": (str(self.root), good, "plan A: no plan file at that path"),
            "not json": (good, str(broken), "plan B: the plan is not valid JSON"),
            "no tasks": (empty, good, 'plan A: a plan is an object with a "tasks" list'),
        }
        for case, (a, b, message) in cases.items():
            with self.subTest(case=case):
                code, out, err = self.run_cli("compare", a, b, "--data", str(self.data))
                self.assertEqual((code, out), (2, ""))
                self.assertEqual(err, f"agentpace: {message}\n")

    def test_plans_saved_by_windows_powershell_are_read(self):
        a, b = self.write_plan("a.json", plan(1)), self.write_plan("b.json", plan(2))
        common = ("--data", str(self.data), "--draws", "500")
        want = self.run_cli("compare", a, b, *common)
        self.assertEqual(want[0], 0)
        for path, encoding in ((Path(a), "utf-8-sig"), (Path(b), "utf-16")):
            path.write_bytes(path.read_text(encoding="utf-8").encode(encoding))
        self.assertEqual(self.run_cli("compare", a, b, *common), want)

    def test_a_plan_nested_past_the_recursion_limit_is_refused_with_the_side(self):
        good = self.write_plan("good.json", plan(1))
        with mock.patch("json.loads", side_effect=RecursionError):
            refused = self.run_cli("compare", good, good, "--data", str(self.data))
        self.assertEqual(refused, (2, "", "agentpace: plan A: the plan is not valid JSON\n"))

    def test_plans_estimate_refuses_later_are_refused_with_the_side(self):
        good = self.write_plan("good.json", plan(1))
        documents = {
            "empty": ({"agent_cap": 1, "tasks": []}, "a plan needs at least one task"),
            "duplicate": (plan(1, [*TASKS, TASKS[0]]), "task ids must be unique"),
            "unknown": (
                plan(1, [*TASKS[:3], {"id": "docs", "kind": "docs", "depends_on": ["nope"]}]),
                "task 'docs' depends on unknown task 'nope'",
            ),
            "cycle": (
                plan(
                    1,
                    [
                        {"id": "x", "kind": "feature", "depends_on": ["y"]},
                        {"id": "y", "kind": "feature", "depends_on": ["x"]},
                    ],
                ),
                "the task graph has a cycle",
            ),
        }
        for case, (document, message) in documents.items():
            bad = self.write_plan(f"{case}.json", document)
            for side, (a, b) in (("A", (bad, good)), ("B", (good, bad))):
                with self.subTest(case=case, side=side):
                    code, out, err = self.run_cli("compare", a, b, "--data", str(self.data))
                    self.assertEqual((code, out), (2, ""))
                    self.assertEqual(err, f"agentpace: plan {side}: {message}\n")

    def test_the_same_refusals_as_estimate(self):
        a = self.write_plan("a.json", plan(1))
        missing = ("--data", str(self.root / "nowhere.jsonl"))
        for extra in (("--draws", "50"), missing):
            with self.subTest(extra=extra):
                code, out, err = self.run_cli("compare", a, a, *extra)
                expected = self.run_cli("estimate", a, *extra)
                self.assertEqual((code, out, err), expected)
                self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
