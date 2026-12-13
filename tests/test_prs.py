"""`estimate --prs`: the user's own pull-request waits, from a file they exported (ruling R7).

Every export here is synthetic. Nothing was fetched from GitHub, and no `gh` is run.
"""

import ast
import contextlib
import io
import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from agentpace import cli, paths, prs, render, schema
from agentpace import estimate as est
from tests.synthetic import dataset
from tests.test_own_runs import Scratch, mine
from tests.test_skills import BANNED_PHRASES

SRC = Path(__file__).resolve().parent.parent / "src" / "agentpace"
MARKER = "PLANTED-MARKER-51c9"
START = datetime(2026, 9, 2, 8, 0, tzinfo=timezone.utc)
HEAD = "Your pull requests, from the file you exported: "
NOTE = (
    "Time as a draft counts in pickup: the export holds no ready-for-review time. These are waits "
    "on your own history, not effort, and a plan task is an agent run, not a pull request: nothing "
    "here is added to the total above, multiplied by the plan or taken from it."
)
PICKUP = "  Pickup, opened to the first review by someone else: "
REVIEW = "  Review, that first review to merge: "
OPENED = "  Opened to merge: "


def stamp(when):
    return when.strftime("%Y-%m-%dT%H:%M:%SZ")


def review(login, at, **extra):
    return {"author": {"login": login}, "submittedAt": stamp(at), "state": "APPROVED", **extra}


def pull(opened, merged, author="someone", branch="feature/x", reviews=(), **extra):
    """One entry as `gh pr list --json` writes it, with marker text in every field agentpace must
    never show."""
    return {
        "number": 4242,
        "title": f"{MARKER} title",
        "body": f"{MARKER} body",
        "url": f"https://example.invalid/{MARKER}",
        "labels": [{"name": MARKER}],
        "createdAt": stamp(opened),
        "mergedAt": None if merged is None else stamp(merged),
        "author": {"login": author, "name": MARKER, "is_bot": False},
        "headRefName": branch,
        "reviews": list(reviews),
        **extra,
    }


def history(count, author=f"{MARKER}-author", branch=f"feature/{MARKER}", reviewer="reviewer"):
    """`count` merged pull requests, a day apart: picked up after i+1 hours and merged two hours
    after that, each with a marker in the review body."""
    entries = []
    for i in range(count):
        opened = START + timedelta(days=i)
        first = opened + timedelta(hours=i + 1)
        entries.append(
            pull(
                opened,
                first + timedelta(hours=2),
                author=author,
                branch=branch,
                reviews=[review(reviewer, first, body=f"{MARKER} review")],
            )
        )
    return entries


class Temp(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        patch = mock.patch.dict(os.environ, {"AGENTPACE_HOME": str(self.root / "home")})
        patch.start()
        self.addCleanup(patch.stop)
        self.data = self.root / "runs.jsonl"
        schema.write_rows(self.data, dataset())
        self.plan = self.root / "plan.json"
        plan = {
            "agent_cap": 2,
            "tasks": [{"id": "a", "kind": "feature"}, {"id": "b", "kind": "docs"}],
        }
        self.plan.write_text(json.dumps(plan), encoding="utf-8")
        self.export = self.root / "prs.json"

    def write(self, entries, path=None):
        target = path or self.export
        target.write_text(json.dumps(entries), encoding="utf-8")
        return target

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with (
            mock.patch("sys.stdin", io.StringIO("")),
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(err),
        ):
            code = cli.main(list(args))
        return code, out.getvalue(), err.getvalue()

    def estimate(self, *extra):
        return self.run_cli(
            "estimate", str(self.plan), "--data", str(self.data), "--draws", "300", *extra
        )

    def block(self, *extra):
        code, out, err = self.estimate("--prs", str(self.export), *extra)
        self.assertEqual(code, 0, err)
        return out[out.index(HEAD) :].splitlines()


class Block(Temp):
    def test_the_block_follows_the_plan_output_which_stays_as_it_was(self):
        self.write(history(40))
        _, plain, _ = self.estimate()
        code, out, err = self.estimate("--prs", str(self.export))
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(out.startswith(plain.rstrip("\n") + "\n\n" + HEAD))
        self.assertEqual(out.splitlines()[-1], NOTE)

    def test_the_lines_read_as_the_ruling_gives_them(self):
        self.write(history(40))
        lines = self.block()
        self.assertEqual(
            lines[0],
            f"{HEAD}40 merged between 2026-09-02 and 2026-10-13 (calendar time, not the session "
            "clock).",
        )
        pickups = sorted(3600.0 * (i + 1) for i in range(40))
        p50, p80, p90 = (render.duration(est.quantile(pickups, q)) for q in est.QUANTILES)
        self.assertEqual(
            lines[1],
            f"{PICKUP}P50 {p50}, P80 {p80}, P90 {p90} (n = 40; 0 merged with no such review)",
        )
        self.assertEqual(lines[2], f"{REVIEW}P50 2.0 h, P80 2.0 h, P90 2.0 h (n = 40)")
        whole = sorted(3600.0 * (i + 3) for i in range(40))
        p50, p80, p90 = (render.duration(est.quantile(whole, q)) for q in est.QUANTILES)
        self.assertEqual(lines[3], f"{OPENED}P50 {p50}, P80 {p80}, P90 {p90} (n = 40)")
        self.assertEqual(lines[4:], [NOTE])

    def test_waits_of_two_days_or_more_print_in_days(self):
        # The CLI's own formatter, unchanged: hours under 48 h, days beyond, as R7's example shows.
        self.assertEqual(render.duration(50.4 * 3600), "2.1 days")
        self.assertEqual(render.duration(21 * 3600), "21.0 h")

    def test_under_30_merged_no_figure_prints(self):
        self.write(history(12))
        lines = self.block()
        need = "not enough merged pull requests (n = 12, need 30)"
        self.assertEqual(lines[1], f"{PICKUP}{need}; 0 merged with no such review")
        self.assertEqual(lines[2], f"{REVIEW}{need}")
        self.assertEqual(lines[3], f"{OPENED}{need}")
        self.assertNotIn("P50", "\n".join(lines))

    def test_the_floor_is_per_wait(self):
        entries = history(40)
        for entry in entries[:15]:
            entry["reviews"] = []
        self.write(entries)
        lines = self.block()
        self.assertEqual(
            lines[1],
            f"{PICKUP}not enough merged pull requests (n = 25, need 30); "
            "15 merged with no such review",
        )
        self.assertTrue(lines[3].startswith(f"{OPENED}P50 "))

    def test_only_merged_pull_requests_count(self):
        entries = history(30) + [
            pull(START, None, reviews=[review("reviewer", START + timedelta(hours=1))])
            for _ in range(5)
        ]
        self.write(entries)
        lines = self.block()
        self.assertIn(": 30 merged between", lines[0])
        self.assertTrue(lines[3].endswith("(n = 30)"))

    def test_an_export_with_nothing_merged(self):
        self.write([pull(START, None)])
        lines = self.block()
        self.assertEqual(lines[0], f"{HEAD}0 merged (calendar time, not the session clock).")
        self.assertEqual(lines[3], f"{OPENED}not enough merged pull requests (n = 0, need 30)")

    def test_no_output_carries_a_banned_phrase(self):
        self.write(history(40))
        text = "\n".join(self.block()).lower()
        for phrase in BANNED_PHRASES:
            self.assertNotIn(phrase.lower(), text)


class Reviews(Temp):
    def waits(self, entry):
        self.write([entry])
        latency = prs.latency(self.export)
        ((_, group),) = latency.groups
        return group

    def test_a_self_review_is_not_pickup(self):
        opened = START
        entry = pull(
            opened,
            opened + timedelta(hours=10),
            author="alice",
            reviews=[
                review("alice", opened + timedelta(minutes=5), state="COMMENTED"),
                review("bob", opened + timedelta(hours=3)),
            ],
        )
        with mock.patch.object(prs, "MIN_PRS", 1):
            group = self.waits(entry)
        self.assertEqual((group.pickup.p50, group.review.p50), (3 * 3600.0, 7 * 3600.0))

    def test_only_self_reviews_count_as_no_such_review(self):
        entry = pull(START, START + timedelta(hours=1), author="alice")
        entry["reviews"] = [review("alice", START + timedelta(minutes=5))]
        group = self.waits(entry)
        self.assertEqual((group.merged, group.no_review, group.pickup.n), (1, 1, 0))

    def test_reviews_after_the_merge_or_before_opening_are_not_pickup(self):
        merged = START + timedelta(hours=4)
        entry = pull(
            START,
            merged,
            reviews=[
                review("bob", START - timedelta(minutes=1)),
                review("bob", merged + timedelta(seconds=1)),
            ],
        )
        self.assertEqual(self.waits(entry).no_review, 1)

    def test_a_review_at_the_merge_counts(self):
        merged = START + timedelta(hours=4)
        entry = pull(START, merged, reviews=[review("bob", merged)])
        with mock.patch.object(prs, "MIN_PRS", 1):
            group = self.waits(entry)
        self.assertEqual((group.pickup.p50, group.review.p50), (4 * 3600.0, 0.0))

    def test_unusable_review_entries_are_skipped(self):
        later = START + timedelta(hours=2)
        entry = pull(START, START + timedelta(hours=5), author="alice")
        entry["reviews"] = [
            {"author": {"login": "bob"}, "submittedAt": None, "state": "PENDING"},
            {"author": None, "submittedAt": stamp(START + timedelta(minutes=1))},
            {"author": {"login": ""}, "submittedAt": stamp(START + timedelta(minutes=1))},
            {"author": {"login": "bob"}, "submittedAt": "yesterday"},
            "not an object",
            review("carol", later),
        ]
        with mock.patch.object(prs, "MIN_PRS", 1):
            group = self.waits(entry)
        self.assertEqual(group.pickup.p50, 2 * 3600.0)

    def test_a_bot_account_counts_as_someone_else(self):
        entry = pull(START, START + timedelta(hours=3), reviews=[review("helper[bot]", START)])
        with mock.patch.object(prs, "MIN_PRS", 1):
            group = self.waits(entry)
        self.assertEqual(group.pickup.p50, 0.0)

    def test_the_first_review_is_the_earliest_whatever_the_order(self):
        entry = pull(
            START,
            START + timedelta(hours=9),
            reviews=[
                review("bob", START + timedelta(hours=6)),
                review("carol", START + timedelta(hours=1)),
            ],
        )
        with mock.patch.object(prs, "MIN_PRS", 1):
            group = self.waits(entry)
        self.assertEqual(group.pickup.p50, 3600.0)

    def test_a_deleted_author_leaves_every_reviewer_as_someone_else(self):
        entry = pull(START, START + timedelta(hours=3), reviews=[review("bob", START)])
        entry["author"] = None
        self.assertEqual(self.waits(entry).no_review, 0)


class Split(Temp):
    def entries(self):
        agent = history(30, author="Agent-Account", branch="feature/one")
        named = history(5, author="someone", branch="agent/two")
        other = history(32, author="someone", branch="feature/three")
        return agent + named + other

    def test_two_blocks_under_the_rule_given(self):
        self.write(self.entries())
        lines = self.block("--agent-author", "agent-account", "--agent-branch", "agent/")
        self.assertIn(": 67 merged between", lines[0])
        self.assertEqual(lines[1], "Agent-authored, by the rule you gave:")
        self.assertTrue(lines[4].endswith("(n = 35)"))
        self.assertEqual(lines[5], "Other:")
        self.assertTrue(lines[8].endswith("(n = 32)"))
        self.assertEqual(lines[9:], [NOTE])

    def test_each_flag_is_repeatable_and_either_rule_marks_a_pull_request(self):
        self.write(self.entries())
        latency = prs.latency(self.export, ["agent/", "nothing/"], [])
        self.assertEqual([g.merged for _, g in latency.groups], [5, 62])
        latency = prs.latency(self.export, [], ["nobody", "AGENT-ACCOUNT"])
        self.assertEqual([g.merged for _, g in latency.groups], [30, 37])

    def test_a_small_side_says_so(self):
        self.write(self.entries())
        lines = self.block("--agent-branch", "agent/")
        self.assertEqual(lines[4], f"{OPENED}not enough merged pull requests (n = 5, need 30)")

    def test_a_split_flag_without_prs_is_refused(self):
        for flag in ("--agent-branch", "--agent-author"):
            with self.subTest(flag=flag):
                code, out, err = self.estimate(flag, "x")
                self.assertEqual((code, out), (2, ""))
                self.assertEqual(err, "agentpace: --agent-branch and --agent-author need --prs\n")

    def test_an_empty_rule_is_refused(self):
        self.write(self.entries())
        for flag in ("--agent-branch", "--agent-author"):
            with self.subTest(flag=flag):
                code, out, err = self.estimate("--prs", str(self.export), flag, " ")
                self.assertEqual((code, out), (2, ""))
                self.assertTrue(err.startswith(f"agentpace: {flag} needs "))


class Privacy(Temp):
    def outputs(self):
        self.write(history(40) + history(3, author="agent", branch=f"agent/{MARKER}"))
        texts = []
        for extra in ((), ("--json",), ("--agent-branch", "agent/", "--agent-author", "agent")):
            code, out, err = self.estimate("--prs", str(self.export), *extra)
            self.assertEqual(code, 0, err)
            texts += [out, err]
        return texts

    def test_no_text_from_the_file_reaches_any_output(self):
        for text in self.outputs():
            for planted in (MARKER, "reviewer", "agent/", "feature/", "4242"):
                self.assertNotIn(planted, text)

    def test_json_holds_counts_and_seconds_only(self):
        self.write(history(40))
        code, out, _ = self.estimate("--prs", str(self.export), "--json", "--agent-branch", "x")
        self.assertEqual(code, 0)
        shown = json.loads(out)
        self.assertEqual(list(shown)[-1], "prs")

        def leaves(value):
            if isinstance(value, dict):
                for key, item in value.items():
                    yield key, item
                    yield from leaves(item)

        for key, value in leaves(shown["prs"]):
            if not isinstance(value, dict):
                self.assertIsInstance(value, (int, float, bool, type(None)), key)
        self.assertEqual(set(shown["prs"]), {"merged", "split", "agent", "other"})

    def test_json_without_the_flag_is_unchanged_and_with_it_only_gains_prs(self):
        self.write(history(40))
        _, plain, _ = self.estimate("--json")
        self.assertNotIn('"prs"', plain)
        _, with_prs, _ = self.estimate("--json", "--prs", str(self.export))
        data = json.loads(with_prs)
        del data["prs"]
        self.assertEqual(json.dumps(data, indent=2) + "\n", plain)

    def test_nothing_is_recorded_about_the_file(self):
        self.write(history(40))
        self.estimate("--record")
        self.estimate("--record", "--prs", str(self.export))
        records = [
            json.loads(line)
            for line in paths.forecasts_file().read_text(encoding="utf-8").splitlines()
        ]
        self.assertEqual(len(records), 2)
        self.assertEqual(sorted(records[0]), sorted(records[1]))
        for key in ("id", "issued_at"):
            del records[0][key], records[1][key]
        self.assertEqual(records[0], records[1])
        self.assertNotIn(MARKER, paths.forecasts_file().read_text(encoding="utf-8"))

    def test_compare_takes_no_prs(self):
        self.write(history(40))
        err = io.StringIO()
        with self.assertRaises(SystemExit) as raised, contextlib.redirect_stderr(err):
            cli.main(["compare", str(self.plan), str(self.plan), "--prs", str(self.export)])
        self.assertEqual(raised.exception.code, 2)
        self.assertIn("unrecognized arguments: --prs", err.getvalue())


class Refusals(Temp):
    def refused(self, content=None, raw=None):
        if raw is not None:
            self.export.write_bytes(raw)
        elif content is not None:
            self.write(content)
        code, out, err = self.estimate("--prs", str(self.export), "--record")
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(len(err.splitlines()), 1)
        self.assertTrue(err.startswith("agentpace: --prs: "))
        self.assertNotIn(MARKER, err)
        self.assertNotIn("Traceback", err)
        self.assertFalse(paths.forecasts_file().exists())
        return err

    def test_a_missing_file(self):
        self.assertIn("no file at that path", self.refused())

    def test_a_file_that_is_not_json(self):
        self.assertIn("not valid JSON", self.refused(raw=f"[{MARKER}".encode()))
        self.assertIn("not valid JSON", self.refused(raw=b"\xff\xfe\x00[" + MARKER.encode()))

    def test_a_file_nested_too_deep_to_parse(self):
        deep = "[" * 100_000 + "]" * 100_000
        inside = json.dumps([{"title": MARKER}])[:-2] + ', "body": ' + deep + "}]"
        # How deep a file Python reads depends on the interpreter and the stack it has. Where
        # these parse, as on Python 3.14 on Linux, each is refused for what it holds.
        for raw, parsed in ((deep, "is not a JSON object"), (inside, "has no createdAt")):
            err = self.refused(raw=raw.encode())
            self.assertTrue("not valid JSON" in err or f"entry 1 of the file {parsed}" in err, err)
        # Where the parser gives up, on every interpreter. This patches every `json.loads`; the
        # schema is already read and cached.
        with mock.patch("json.loads", side_effect=RecursionError):
            for raw in (deep, inside):
                self.assertIn("not valid JSON", self.refused(raw=raw.encode()))

    def test_a_file_that_is_not_a_json_list(self):
        for document in ({"pullRequests": [MARKER]}, MARKER, 3, None):
            with self.subTest(document=document):
                self.assertIn("is not a JSON list", self.refused(document))

    def test_an_entry_that_is_not_an_object(self):
        err = self.refused([*history(2), MARKER])
        self.assertIn("entry 3 of the file is not a JSON object", err)

    def test_an_entry_missing_a_field_names_the_field_and_the_export(self):
        for name in prs.FIELDS:
            with self.subTest(field=name):
                entries = history(2)
                del entries[1][name]
                err = self.refused(entries)
                self.assertIn(f"entry 2 of the file has no {name}", err)
                self.assertIn("gh pr list --state merged --json", err)

    def test_a_bad_timestamp(self):
        for field in ("createdAt", "mergedAt"):
            for value in (f"{MARKER}", "2026-12-10T09:30:00", "2026-12-10 09:30:00Z", 1765359000):
                with self.subTest(field=field, value=value):
                    entries = history(2)
                    entries[0][field] = value
                    self.assertIn("is not a UTC time", self.refused(entries))

    def test_a_merge_before_opening(self):
        entries = history(1)
        entries[0]["mergedAt"] = stamp(START - timedelta(days=1))
        self.assertIn("merged before it was opened", self.refused(entries))

    def test_reviews_that_are_not_a_list(self):
        entries = history(1)
        entries[0]["reviews"] = {"nodes": [MARKER]}
        self.assertIn("reviews that are not a JSON list", self.refused(entries))


class Reading(Temp):
    def test_timestamps_ending_in_z_are_utc(self):
        self.assertEqual(
            prs._time("2026-12-10T09:30:00Z"),
            datetime(2026, 12, 10, 9, 30, tzinfo=timezone.utc).timestamp(),
        )

    def test_utf16_and_bom_exports_are_read(self):
        # Windows PowerShell 5.1 writes `>` redirects as UTF-16 with a byte-order mark.
        text = json.dumps(history(30))
        for encoded in (text.encode("utf-16"), text.encode("utf-8-sig")):
            with self.subTest(encoded=encoded[:3]):
                self.export.write_bytes(encoded)
                self.assertEqual(prs.latency(self.export).merged, 30)

    def test_null_reviews_read_as_none(self):
        entries = history(1)
        entries[0]["reviews"] = None
        self.write(entries)
        ((_, group),) = prs.latency(self.export).groups
        self.assertEqual(group.no_review, 1)


class Source(unittest.TestCase):
    TREE = ast.parse((SRC / "prs.py").read_text(encoding="utf-8"))
    READ = frozenset(
        {"createdAt", "mergedAt", "author", "login", "headRefName", "reviews", "submittedAt"}
    )

    def test_it_imports_nothing_that_runs_a_program_or_reaches_a_network(self):
        banned = {"socket", "ssl", "http", "urllib", "ftplib", "smtplib", "subprocess", "asyncio"}
        for node in ast.walk(self.TREE):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            else:
                continue
            for name in names:
                self.assertNotIn(name.split(".")[0], banned)

    def test_it_reads_only_the_ruled_fields(self):
        keys = set()
        for node in ast.walk(self.TREE):
            if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Constant):
                keys.add(node.slice.value)
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "get"
                and node.args
                and isinstance(node.args[0], ast.Constant)
            ):
                keys.add(node.args[0].value)
        self.assertLessEqual(keys, self.READ)
        self.assertEqual(set(prs.FIELDS), self.READ - {"login", "submittedAt"})


class Options(unittest.TestCase):
    def test_existing_spellings_keep_their_meaning(self):
        parser = cli.build_parser()
        args = parser.parse_args(["estimate", "p.json", "--plan-name", "n", "--record"])
        self.assertEqual((args.plan_name, args.prs), ("n", None))
        args = parser.parse_args(["estimate", "p.json", "--plan", "x"])
        self.assertEqual((args.plan_flag, args.prs), ("x", None))
        args = parser.parse_args(["estimate", "p.json", "--pr", "f.json"])
        self.assertEqual(args.prs, "f.json")


class WithTheOtherBlocks(Scratch):
    """Ruling A10: the plan's output with your own runs above `Warnings:`, then the token lines,
    then the pull-request block last; in `--json`, `tokens` before `prs`, and `prs` last."""

    def test_the_order_of_the_blocks_and_of_the_json_keys(self):
        self.store(mine(41, base=900))
        export = self.root / "prs.json"
        export.write_text(json.dumps(history(40)), encoding="utf-8")
        tokened = self.estimate("--tokens")
        out = self.estimate("--tokens", "--prs", str(export))
        self.assertTrue(out.startswith(tokened.rstrip("\n") + "\n\n" + HEAD))
        order = [out.index(text) for text in (render.OWN_RUNS, "Tokens for the plan: ", HEAD)]
        self.assertEqual(order, sorted(order))
        if "\nWarnings:\n" in out:
            self.assertLess(out.index(render.OWN_RUNS), out.index("\nWarnings:\n"))
            self.assertLess(out.index("\nWarnings:\n"), order[1])
        self.assertEqual(out.splitlines()[-1], NOTE)
        keys = list(json.loads(self.estimate("--json", "--tokens", "--prs", str(export))))
        self.assertLess(keys.index("own_runs"), keys.index("human"))
        self.assertEqual(keys[-1], "prs")
        self.assertLess(keys.index("tokens"), keys.index("prs"))
        plain = list(json.loads(self.estimate("--json", "--tokens")))
        self.assertEqual(keys[:-1], plain)


if __name__ == "__main__":
    unittest.main()
