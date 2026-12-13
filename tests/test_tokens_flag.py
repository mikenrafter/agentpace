"""`estimate --tokens` (S11): a token range for the plan, after its output and only with the flag.

The range is the fixed definition in `tokens.py` on its own stream, so the duration output is the
same with or without the flag. A guard withholds the range when a task leans on a broader cell
whose runs come from harnesses that count cached input differently.

A later block (`--prs`) may print after the token lines and add a key after `tokens`, so the tests
pin what follows the plan's own output, never what ends the output.
"""

import contextlib
import io
import json
import math
import os
import random
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from agentpace import cli, render, schema, tokens
from agentpace import estimate as est
from tests.synthetic import dataset, row
from tests.test_skills import BANNED_PHRASES

DRAWS = "500"
NOT_GIVEN_TAIL = (
    " fall in cells with too few runs, and the broader runs they lean on come from harnesses "
    "whose readers count cached input differently, so a range would mix two counts."
)
ONE_NOT_GIVEN_TAIL = (
    " falls in a cell with too few runs, and the broader runs it leans on come from harnesses "
    "whose readers count cached input differently, so a range would mix two counts."
)
LINE_ONE_TAIL = (
    " (input plus output tokens as each harness's reader counted them; the readers differ on "
    "cached input, so counts from different harnesses do not compare)"
)
LINE_TWO_TAIL = (
    ". Raw tokens: not a cost, and not a share of any usage window. Check its coverage in the "
    "published backtest report, under Tokens, before planning on any of the three."
)


def claude_rows():
    """Claude Code rows with token counts that vary, the first week holding no count."""
    rng = random.Random(5)
    found = dataset(sessions=40, weeks=4)
    for item in found:
        if item["week"] == "2026-W01":
            del item["tokens"]
        else:
            item["tokens"] = max(1, round(item["duration_s"] * 30 * math.exp(rng.gauss(0, 0.5))))
    return found


def codex_rows(kind="feature", count=40, with_tokens=True):
    return [
        row(
            harness="codex",
            model="gpt-x",
            task_kind=kind,
            risk="normal",
            duration_s=200 + i,
            tokens=900_000 + i if with_tokens else 0,
            batch=f"c{kind[:2]}{i:09x}",
            week="2026-W03",
            offset_s=0,
        )
        for i in range(count)
    ]


class Run(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        patch = mock.patch.dict(os.environ, {"AGENTPACE_HOME": str(self.root / "home")})
        patch.start()
        self.addCleanup(patch.stop)
        self.rows = claude_rows() + codex_rows() + codex_rows("docs", with_tokens=False)
        self.data = self.root / "runs.jsonl"
        schema.write_rows(self.data, self.rows)

    def plan(self, *tasks, model="claude-opus-5-5"):
        path = self.root / "plan.json"
        document = {"agent_cap": 2, "model": model, "tasks": list(tasks)}
        path.write_text(json.dumps(document), encoding="utf-8")
        return path

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(list(args))
        return code, out.getvalue(), err.getvalue()

    def estimate(self, plan, *extra):
        code, out, err = self.run_cli(
            "estimate", str(plan), "--data", str(self.data), "--draws", DRAWS, *extra
        )
        self.assertEqual((code, err), (0, ""))
        return out

    def tasks(self, plan):
        return est.tasks_from_json(json.loads(plan.read_text(encoding="utf-8")))[0]

    def added(self, plan, *extra):
        """The lines `--tokens` adds after the plan's own output, which must not change."""
        without = self.estimate(plan, *extra)
        tokened = self.estimate(plan, "--tokens", *extra)
        self.assertTrue(tokened.startswith(without))
        lines = tokened[len(without) :].splitlines()
        self.assertEqual(lines[0], "")
        return lines[1:]

    def added_json(self, plan, *extra):
        """The keys `--tokens` adds, after every key of the plan's own JSON, which must not move."""
        without = json.loads(self.estimate(plan, "--json", *extra))
        tokened = json.loads(self.estimate(plan, "--json", "--tokens", *extra))
        self.assertEqual(list(tokened)[: len(without)], list(without))
        self.assertEqual({key: tokened[key] for key in without}, without)
        return {key: value for key, value in tokened.items() if key not in without}


class WithoutTheFlag(Run):
    def test_text_is_unchanged_and_the_token_lines_follow_it(self):
        plan = self.plan({"id": "a", "kind": "feature"}, {"id": "b", "kind": "review"})
        self.assertNotIn("Tokens", self.estimate(plan))
        lines = self.added(plan)
        self.assertEqual(len(lines), 2)
        self.assertTrue(lines[0].startswith("Tokens for the plan: P50 "))
        self.assertTrue(lines[1].startswith("From the same cells as the durations above, on "))

    def test_json_gains_one_key_after_its_own_and_nothing_else_moves(self):
        plan = self.plan({"id": "a", "kind": "feature"}, {"id": "b", "kind": "review"})
        without = self.estimate(plan, "--json")
        self.assertNotIn("tokens", json.loads(without))
        self.assertEqual(set(self.added_json(plan)), {"tokens"})
        tokened = json.loads(self.estimate(plan, "--json", "--tokens"))
        del tokened["tokens"]
        self.assertEqual(json.dumps(tokened, indent=2) + "\n", without)

    def test_the_example_keeps_its_output_and_adds_the_lines(self):
        code, without, err = self.run_cli("estimate", "--example", "--draws", "200")
        self.assertEqual((code, err), (0, ""))
        code, tokened, err = self.run_cli("estimate", "--example", "--draws", "200", "--tokens")
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(tokened.startswith(without))
        self.assertTrue(tokened[len(without) :].startswith("\nTokens for the plan: "))

    def test_the_ledger_stores_nothing_about_tokens(self):
        plan = self.plan({"id": "a", "kind": "feature"})
        for extra in ((), ("--tokens",)):
            code, _, err = self.run_cli(
                "estimate",
                str(plan),
                "--data",
                str(self.data),
                "--draws",
                DRAWS,
                "--record",
                *extra,
            )
            self.assertEqual(code, 0)
            self.assertTrue(err.startswith("recorded forecast "))
        ledger = self.root / "home" / "forecasts.jsonl"
        first, second = (json.loads(line) for line in ledger.read_text("utf-8").splitlines())
        for record in (first, second):
            del record["id"], record["issued_at"]
        self.assertEqual(first, second)
        self.assertNotIn("token", json.dumps(second).lower())

    def test_compare_has_no_such_flag(self):
        plan = self.plan({"id": "a", "kind": "feature"})
        with self.assertRaises(SystemExit) as caught, contextlib.redirect_stderr(io.StringIO()):
            cli.main(["compare", str(plan), str(plan), "--data", str(self.data), "--tokens"])
        self.assertEqual(caught.exception.code, 2)


class TheRange(Run):
    def test_the_range_is_the_fixed_definition_on_its_own_seed(self):
        plan = self.plan({"id": "a", "kind": "feature"}, {"id": "b", "kind": "review"})
        shown = json.loads(self.estimate(plan, "--json", "--tokens", "--seed", "11"))["tokens"]
        found = tokens.forecast(self.rows, self.tasks(plan), seed=11, draws=int(DRAWS))
        self.assertEqual(
            shown,
            {
                "p50": found.p50,
                "p80": found.p80,
                "p90": found.p90,
                "runs": found.runs,
                "first_week": found.first_week,
                "last_week": found.last_week,
            },
        )
        other = tokens.forecast(self.rows, self.tasks(plan), seed=12, draws=int(DRAWS))
        self.assertNotEqual(other.p80, found.p80)

    def test_one_seed_one_token_line(self):
        plan = self.plan({"id": "a", "kind": "feature"}, {"id": "b", "kind": "review"})
        first = self.estimate(plan, "--tokens", "--seed", "4")
        self.assertEqual(first, self.estimate(plan, "--tokens", "--seed", "4"))

    def test_the_durations_do_not_move_with_the_flag(self):
        plan = self.plan({"id": "a", "kind": "feature"}, {"id": "b", "kind": "docs"})
        for seed in ("1", "2"):
            with self.subTest(seed=seed):
                without = json.loads(self.estimate(plan, "--json", "--seed", seed))
                tokened = json.loads(self.estimate(plan, "--json", "--seed", seed, "--tokens"))
                del tokened["tokens"]
                self.assertEqual(tokened, without)

    def test_the_second_line_counts_the_runs_the_token_fit_used(self):
        plan = self.plan({"id": "a", "kind": "feature"})
        lines = self.added(plan)
        found = tokens.forecast(self.rows, self.tasks(plan), draws=int(DRAWS))
        used = est.fit(self.rows).rows_used
        self.assertNotEqual(found.runs, used)
        self.assertEqual(found.first_week, "2026-W02")
        self.assertEqual(
            lines[1],
            f"From the same cells as the durations above, on {found.runs} completed runs from "
            f"2026-W02 to 2026-W04{LINE_TWO_TAIL}",
        )
        self.assertEqual(
            lines[0],
            f"Tokens for the plan: P50 {render.token_count(found.p50)}, "
            f"P80 {render.token_count(found.p80)}, P90 {render.token_count(found.p90)}"
            f"{LINE_ONE_TAIL}",
        )

    def test_another_method_or_size_says_the_token_cells_are_their_own(self):
        plan = self.plan({"id": "a", "kind": "feature"})
        start = "From kind x risk x model cells by the shrunk method, as every token range is, on "
        shrunk = self.added(plan)
        for extra in (["--method", "global"], ["--method", "backoff"], ["--use-size"]):
            with self.subTest(extra=extra):
                lines = self.added(plan, *extra)
                self.assertTrue(lines[1].startswith(start))
                self.assertEqual(lines[0], shrunk[0])
                self.assertEqual(lines[1].partition(" on ")[2], shrunk[1].partition(" on ")[2])

    def test_no_banned_phrase(self):
        plan = self.plan({"id": "a", "kind": "feature"})
        text = self.estimate(plan, "--tokens").lower()
        for phrase in BANNED_PHRASES:
            self.assertNotIn(phrase.lower(), text)


class Guard(Run):
    def test_a_thin_cell_under_a_kind_of_two_harnesses_withholds_the_range(self):
        plan = self.plan(
            {"id": "a", "kind": "feature"},
            {"id": "b", "kind": "feature", "model": "gpt-new"},
            {"id": "c", "kind": "feature", "model": "gpt-other"},
        )
        self.assertEqual(
            self.added(plan), [f"Tokens for the plan: not given. b and c{NOT_GIVEN_TAIL}"]
        )

    def test_json_names_the_withheld_tasks_directly_after_tokens(self):
        plan = self.plan(
            {"id": "a", "kind": "feature"},
            {"id": "b", "kind": "feature", "model": "gpt-new"},
            {"id": "c", "kind": "feature", "model": "gpt-other"},
        )
        added = self.added_json(plan)
        self.assertEqual(list(added)[:2], ["tokens", "tokens_withheld_for"])
        self.assertEqual(added, {"tokens": None, "tokens_withheld_for": ["b", "c"]})

    def test_one_id_alone(self):
        plan = self.plan({"id": "a", "kind": "feature", "model": "gpt-new"})
        self.assertEqual(
            self.added(plan), [f"Tokens for the plan: not given. a{ONE_NOT_GIVEN_TAIL}"]
        )

    def test_an_unseen_kind_reads_every_run_with_a_count(self):
        # No run of kind refactor has a token count, so its mean comes from all of them, and
        # here those hold Claude Code and Codex runs.
        plan = self.plan({"id": "r", "kind": "refactor"})
        self.assertEqual(
            self.added(plan), [f"Tokens for the plan: not given. r{ONE_NOT_GIVEN_TAIL}"]
        )
        self.assertEqual(self.added_json(plan), {"tokens": None, "tokens_withheld_for": ["r"]})

    def test_an_unseen_kind_under_one_harness_keeps_the_range(self):
        self.rows = claude_rows()
        schema.write_rows(self.data, self.rows)
        plan = self.plan({"id": "r", "kind": "refactor"})
        self.assertTrue(self.added(plan)[0].startswith("Tokens for the plan: P50 "))
        self.assertEqual(set(self.added_json(plan)), {"tokens"})

    def test_the_guard_reads_the_token_fit_not_the_duration_fit(self):
        # Runs on a second model, enough for a duration cell of their own, but with no token
        # count: in the token fit that cell is unseen and leans on the mixed feature runs.
        self.rows = self.rows + [
            dict(item, model="claude-sonnet-5-5", batch="d" + item["batch"][1:], tokens=0)
            for item in claude_rows()
            if item["task_kind"] == "feature"
        ]
        schema.write_rows(self.data, self.rows)
        task = {"id": "s", "kind": "feature", "model": "claude-sonnet-5-5"}
        query = {"task_kind": "feature", "risk": "normal", "model": "claude-sonnet-5-5"}
        self.assertFalse(est.fit(self.rows).locate(query).thin)
        self.assertTrue(tokens.fit(self.rows).locate(query).thin)
        self.assertEqual(
            self.added(self.plan(task)), [f"Tokens for the plan: not given. s{ONE_NOT_GIVEN_TAIL}"]
        )

    def test_a_cell_that_stands_alone_keeps_the_range(self):
        plan = self.plan({"id": "a", "kind": "feature"}, {"id": "b", "kind": "feature"})
        model = tokens.fit(self.rows)
        self.assertFalse(
            model.locate(
                {"task_kind": "feature", "risk": "normal", "model": "claude-opus-5-5"}
            ).thin
        )
        self.assertTrue(self.added(plan)[0].startswith("Tokens for the plan: P50 "))

    def test_a_kind_of_one_harness_with_tokens_keeps_the_range(self):
        # The codex docs rows hold no token count, so docs runs with tokens are Claude Code only.
        plan = self.plan({"id": "a", "kind": "docs", "model": "gpt-new"})
        self.assertTrue(self.added(plan)[0].startswith("Tokens for the plan: P50 "))

    def test_the_helper_is_the_fit_s_own_thin_rule(self):
        model = tokens.fit(self.rows)
        tasks = self.tasks(
            self.plan(
                {"id": "own", "kind": "feature"},
                {"id": "unseen", "kind": "feature", "model": "gpt-new"},
                {"id": "nomodel", "kind": "feature", "model": None},
                {"id": "docs", "kind": "docs", "model": "gpt-new"},
                {"id": "refactor", "kind": "refactor"},
            )
        )
        located = {
            task.id: model.locate(
                {"task_kind": task.kind, "risk": task.risk, "model": task.model, "size": None}
            )
            for task in tasks
        }
        thin = [key for key, cell in located.items() if cell.thin]
        self.assertEqual(thin, ["unseen", "docs", "refactor"])
        self.assertEqual(located["unseen"].pooled_from, "feature x normal")
        self.assertEqual(located["refactor"].pooled_from, "all")
        self.assertEqual(tokens.mixed_counts(model, self.rows, tasks), ["unseen", "refactor"])


class TooFewRuns(Run):
    def test_one_line_in_place_of_the_range_and_the_estimate_stands(self):
        self.rows = claude_rows()
        for item in self.rows[:-3]:
            item.pop("tokens", None)
        schema.write_rows(self.data, self.rows)
        plan = self.plan({"id": "a", "kind": "feature"})
        recorded = sum(1 for item in self.rows if tokens.recorded(item))
        self.assertEqual(
            self.added(plan),
            [
                f"Tokens for the plan: not given. The rows hold {recorded} completed runs "
                "with a token count, too few for a range: it needs at least 10."
            ],
        )
        self.assertEqual(self.added_json(plan), {"tokens": None})


class Abbreviations(Run):
    def test_t_no_longer_stands_for_turns(self):
        plan = self.plan({"id": "a", "kind": "feature"})
        err = io.StringIO()
        with self.assertRaises(SystemExit) as caught, contextlib.redirect_stderr(err):
            cli.main(["estimate", str(plan), "--t", "turns.jsonl"])
        self.assertEqual(caught.exception.code, 2)
        self.assertIn("ambiguous option: --t could match --turns, --tokens", err.getvalue())

    def test_tu_and_to_still_resolve(self):
        args = cli.build_parser().parse_args(["estimate", "--example", "--tu", "x", "--to"])
        self.assertEqual((args.turns, args.tokens), ("x", True))


class Formatter(unittest.TestCase):
    def test_two_significant_figures_with_a_unit(self):
        cases = {
            0: "0",
            0.54: "0.54",
            7: "7.0",
            79.4: "79",
            123: "120",
            949: "950",
            994: "990",
            995: "1.0k",
            1_234: "1.2k",
            1_250: "1.3k",
            9_949: "9.9k",
            9_950: "10k",
            99_499: "99k",
            99_500: "100k",
            994_999: "990k",
            995_000: "1.0M",
            999_500: "1.0M",
            1_234_567: "1.2M",
            94_999_999: "95M",
            999_999_999: "1.0B",
            2_500_000_000: "2.5B",
            1_234_000_000_000: "1200B",
        }
        for value, shown in cases.items():
            with self.subTest(value=value):
                self.assertEqual(render.token_count(value), shown)

    def test_durations_keep_their_own_format(self):
        self.assertEqual(render.duration(1500), "25 min")
        self.assertEqual(render.duration(45), "45 s")


if __name__ == "__main__":
    unittest.main()
