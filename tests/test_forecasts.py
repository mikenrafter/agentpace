"""The local forecast ledger: `estimate --record` and `--quoted`."""

import ast
import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from agentpace import cli, forecasts, paths, pseudonym, render, schema
from agentpace.adapters import get_adapter
from agentpace.adapters.base import RawRun
from agentpace.cache import RunCache
from tests import test_codex
from tests.synthetic import dataset, row, simple_run, write_run, write_store
from tests.test_skills import BANNED_PHRASES

REPO = Path(__file__).resolve().parent.parent
PLAN = {
    "agent_cap": 2,
    "tasks": [
        {"id": "a", "kind": "feature"},
        {"id": "b", "kind": "docs", "depends_on": ["a"]},
    ],
}
ONE_TASK = {"agent_cap": 1, "tasks": [{"id": "a", "kind": "feature"}]}


class Durations(unittest.TestCase):
    def test_exact_quotes_parse_by_fixed_units(self):
        cases = {
            "3 weeks": 3 * 7 * 86_400,
            "3w": 3 * 7 * 86_400,
            "2 Days": 2 * 86_400,
            "1.5 h": 5_400,
            "45 min": 2_700,
            "1 month": 30 * 86_400,
            " 2 mo ": 60 * 86_400,
        }
        for text, seconds in cases.items():
            with self.subTest(text=text):
                self.assertEqual(forecasts.parse_duration(text), seconds)

    def test_anything_else_is_not_a_duration(self):
        for text in ("3", "about 3 weeks", "3 weeks-ish", "2-3 weeks", "a month", "3 sprints", ""):
            with self.subTest(text=text):
                self.assertIsNone(forecasts.parse_duration(text))


class Ledger(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "forecasts.jsonl"

    def record(self, quoted=None, **named):
        result = {
            "method": "shrunk",
            "seed": 1,
            "draws": 10,
            "rows_used": 20,
            "rows_excluded": 0,
            "p50": 1.0,
            "p80": 2.0,
            "p90": 3.0,
            "tasks": [{"id": "a", "p50": 1.0, "p80": 2.0, "p90": 3.0, "cell": "all", "n": 1}],
            "human": {"status": "not measured", "included_in_total": False},
        }
        return forecasts.forecast_record(
            issued_at="2026-11-07T10:00:00Z",
            version="0.4.0",
            plan_document=PLAN,
            result=result,
            quoted=quoted,
            **named,
        )

    def test_a_record_round_trips(self):
        record = self.record("3 weeks")
        forecasts.append(self.path, record)
        ledger = forecasts.read(self.path)
        self.assertEqual(ledger.forecasts, {record["id"]: record})
        self.assertEqual(record["quoted_s"], 1_814_400)

    def test_the_id_comes_from_the_content_and_time(self):
        self.assertEqual(self.record()["id"], self.record()["id"])
        self.assertNotEqual(self.record()["id"], self.record("3 weeks")["id"])
        self.assertRegex(self.record()["id"], r"^[0-9a-f]{8}$")

    def test_damaged_and_unknown_lines_are_skipped_and_counted(self):
        forecasts.append(self.path, self.record())
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write("not json\n")
            handle.write('{"kind": "mystery", "id": "x"}\n')
            handle.write('{"kind": "forecast", "id": "y"}\n')
        ledger = forecasts.read(self.path)
        self.assertEqual(len(ledger.forecasts), 1)
        self.assertEqual(ledger.skipped, 3)

    def test_a_missing_file_is_an_empty_ledger(self):
        self.assertEqual(forecasts.read(self.path).forecasts, {})

    def test_a_record_without_a_name_keeps_its_fields_and_id(self):
        # The ids main computed for these inputs at 0.14.2, before plan names existed.
        self.assertEqual(self.record()["id"], "faf82824")
        self.assertEqual(self.record("3 weeks")["id"], "d88f1b99")
        for record in (self.record(), self.record("3 weeks")):
            self.assertNotIn("plan_name", record)
            self.assertNotIn("revises", record)

    def test_a_name_and_a_parent_are_kept_and_change_the_id(self):
        named = self.record(plan_name="auth API", revises="faf82824")
        self.assertEqual((named["plan_name"], named["revises"]), ("auth API", "faf82824"))
        self.assertNotEqual(named["id"], self.record()["id"])
        forecasts.append(self.path, named)
        self.assertEqual(forecasts.read(self.path).forecasts, {named["id"]: named})

    def test_totals_are_kept_only_when_given_and_leave_the_rest_as_it_was(self):
        plain = self.record()
        self.assertNotIn("totals", plain)
        self.assertEqual(plain["id"], "faf82824")
        cut = self.record(totals=[float(value) for value in range(1, 1001)])
        self.assertEqual(len(cut["totals"]), 99)
        self.assertEqual(cut["totals"][49], 500.5)
        rest = {key: value for key, value in cut.items() if key not in ("totals", "id")}
        self.assertEqual(rest, {key: value for key, value in plain.items() if key != "id"})
        # The id hashes the whole record, as it always has, so the totals are part of it.
        self.assertEqual(forecasts.record_id(cut), cut["id"])
        self.assertNotEqual(cut["id"], plain["id"])
        forecasts.append(self.path, cut)
        self.assertEqual(forecasts.read(self.path).forecasts, {cut["id"]: cut})

    def test_an_old_ledger_reads_exactly_as_before(self):
        old = self.record()
        score = forecasts.score_record(
            old, actual_s=60, source="actual", verified=False, scored_at="2026-11-08T10:00:00Z"
        )
        forecasts.append(self.path, old)
        forecasts.append(self.path, score)
        forecasts.append(self.path, self.record("3 weeks"))
        before = self.path.read_bytes()
        ledger = forecasts.read(self.path)
        parsed = [json.loads(line) for line in before.decode("utf-8").splitlines()]
        self.assertEqual(list(ledger.forecasts.values()), [parsed[0], parsed[2]])
        self.assertEqual(ledger.scores, [parsed[1]])
        self.assertEqual(ledger.skipped, 0)
        self.assertEqual(self.path.read_bytes(), before)

    def test_the_new_fields_must_be_strings_when_present(self):
        base = self.record()
        self.assertTrue(forecasts._valid(base))
        self.assertTrue(forecasts._valid({**base, "plan_name": "auth API", "revises": "faf82824"}))
        for key in ("plan_name", "revises"):
            for bad in (None, 3, ["x"], {"a": 1}):
                with self.subTest(key=key, value=bad):
                    self.assertFalse(forecasts._valid({**base, key: bad}))

    def test_unscored_lists_forecasts_without_a_score_in_ledger_order(self):
        first, second = self.record(), self.record(plan_name="auth API")
        for record in (first, second):
            forecasts.append(self.path, record)
        self.assertEqual(forecasts.unscored(forecasts.read(self.path)), [first, second])
        forecasts.append(
            self.path,
            forecasts.score_record(
                first, actual_s=60, source="actual", verified=False, scored_at=first["issued_at"]
            ),
        )
        self.assertEqual(forecasts.unscored(forecasts.read(self.path)), [second])

    def test_the_ledger_uses_no_randomness(self):
        tree = ast.parse((REPO / "src" / "agentpace" / "forecasts.py").read_text(encoding="utf-8"))
        imported = {
            alias.name.split(".")[0]
            for node in ast.walk(tree)
            if isinstance(node, (ast.Import, ast.ImportFrom))
            for alias in node.names
        }
        imported |= {
            node.module.split(".")[0]
            for node in ast.walk(tree)
            if isinstance(node, ast.ImportFrom) and node.module
        }
        self.assertNotIn("random", imported)
        self.assertNotIn("secrets", imported)


class RecordCommand(unittest.TestCase):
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
        self.plan.write_text(json.dumps(PLAN), encoding="utf-8")

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(list(args))
        return code, out.getvalue(), err.getvalue()

    def estimate(self, *extra):
        return self.run_cli(
            "estimate", str(self.plan), "--data", str(self.data), "--draws", "300", *extra
        )

    def test_recording_does_not_change_what_is_printed(self):
        _, plain, _ = self.estimate()
        code, recorded, err = self.estimate("--record")
        self.assertEqual(code, 0)
        self.assertEqual(plain, recorded)
        self.assertIn("recorded forecast", err)
        self.assertEqual(len(err.strip().splitlines()), 1)

    def test_the_record_holds_what_the_user_saw(self):
        _, out, _ = self.estimate("--json", "--record")
        shown = json.loads(out)
        (record,) = forecasts.read(paths.forecasts_file()).forecasts.values()
        self.assertEqual(
            (record["p50"], record["p80"], record["p90"]),
            (shown["p50"], shown["p80"], shown["p90"]),
        )
        self.assertEqual(record["human"], shown["human"])
        self.assertEqual(record["plan"], PLAN)
        self.assertTrue(record["issued_at"].endswith("Z"))

    def test_no_path_or_source_is_recorded(self):
        self.estimate("--record")
        text = paths.forecasts_file().read_text(encoding="utf-8")
        for fragment in (str(self.root), "runs.jsonl", "plan.json", "\\\\", "/home"):
            self.assertNotIn(fragment, text)

    def test_a_parseable_quote_is_stored_with_seconds(self):
        _, _, err = self.estimate("--record", "--quoted", "3 weeks")
        (record,) = forecasts.read(paths.forecasts_file()).forecasts.values()
        self.assertEqual((record["quoted"], record["quoted_s"]), ("3 weeks", 1_814_400))
        self.assertIn("calendar time", err)

    def test_an_unparseable_quote_is_stored_as_text_only(self):
        _, _, err = self.estimate("--record", "--quoted", "about 3 weeks")
        (record,) = forecasts.read(paths.forecasts_file()).forecasts.values()
        self.assertEqual(record["quoted"], "about 3 weeks")
        self.assertNotIn("quoted_s", record)
        self.assertIn("not parseable, stored as text", err)

    def test_a_quote_alone_is_shown_and_writes_no_ledger(self):
        code, out, err = self.estimate("--quoted", "3 weeks")
        self.assertEqual(code, 0, err)
        self.assertEqual(err, "")
        lines = out.splitlines()
        self.assertTrue(lines[0].startswith("Plan total on the session clock: P50 "))
        self.assertEqual(
            lines[1], 'Quoted: "3 weeks" (calendar time, as quoted; unverified, not converted)'
        )
        self.assertEqual(lines[2], "Idle cap: not recorded (--data rows).")
        self.assertEqual(lines[3], render.CLOCK_NOTE)
        self.assertTrue(lines[4].startswith("Human part"))
        self.assertFalse(paths.forecasts_file().exists())
        self.assertEqual(list(self.root.rglob("forecasts.jsonl")), [])

    def test_the_quote_line_is_the_only_text_change(self):
        _, plain, _ = self.estimate()
        _, quoted, _ = self.estimate("--quoted", "about 3 weeks")
        lines = quoted.splitlines()
        self.assertEqual(lines[1], render.quote_text("about 3 weeks"))
        self.assertEqual(lines[:1] + lines[2:], plain.splitlines())
        self.assertNotIn("Quoted:", plain)

    def test_a_quote_leaves_the_json_unchanged(self):
        _, plain, _ = self.estimate("--json")
        _, quoted, err = self.estimate("--json", "--quoted", "3 weeks")
        self.assertEqual(quoted, plain)
        self.assertEqual(err, "")

    def test_a_recorded_quote_shows_the_line_and_keeps_the_record_line(self):
        _, out, err = self.estimate("--record", "--quoted", "3 weeks")
        (record,) = forecasts.read(paths.forecasts_file()).forecasts.values()
        self.assertIn(render.quote_text("3 weeks"), out.splitlines())
        self.assertEqual(
            err,
            f"recorded forecast {record['id']} in {paths.forecasts_file()}"
            "; quote stored as calendar time, as quoted\n",
        )

    def test_share_is_unchanged_by_a_ledger(self):
        write_store(paths.local_runs(), [row(), row(offset_s=5)])
        out_dir = str(self.root / "runs")
        _, before, _ = self.run_cli("share", "--out-dir", out_dir, "--dry-run")
        self.estimate("--record", "--quoted", "3 weeks")
        self.assertTrue(paths.forecasts_file().exists())
        _, after, _ = self.run_cli("share", "--out-dir", out_dir, "--dry-run")
        self.assertEqual(before, after)

    def test_share_never_carries_a_plan_name(self):
        write_store(paths.local_runs(), [row(), row(offset_s=5)])
        out_dir = str(self.root / "runs")
        _, before, _ = self.run_cli("share", "--out-dir", out_dir, "--dry-run")
        self.estimate("--record", "--plan-name", "secret plan")
        self.assertIn("secret plan", paths.forecasts_file().read_text(encoding="utf-8"))
        _, after, _ = self.run_cli("share", "--out-dir", out_dir, "--dry-run")
        self.assertEqual(before, after)
        self.assertNotIn("secret plan", after)

    def ledger(self):
        return forecasts.read(paths.forecasts_file()).forecasts

    def test_a_plan_name_is_recorded_in_either_argument_order(self):
        orders = (
            ("--plan-name", "auth API", str(self.plan), "--record"),
            (str(self.plan), "--record", "--plan-name", "auth API"),
        )
        for order in orders:
            with self.subTest(order=order):
                code, out, err = self.run_cli(
                    "estimate", *order, "--data", str(self.data), "--draws", "300"
                )
                self.assertEqual(code, 0, err)
                self.assertTrue(out.startswith("Plan total on the session clock: P50 "))
        # Read line by line: two runs in the same second share an id.
        lines = paths.forecasts_file().read_text(encoding="utf-8").splitlines()
        self.assertEqual([json.loads(line)["plan_name"] for line in lines], ["auth API"] * 2)

    def test_a_record_without_totals_still_reads_and_scores(self):
        self.estimate("--record")
        (record,) = self.ledger().values()
        self.assertEqual(len(record["totals"]), 99)
        old = {key: value for key, value in record.items() if key not in ("totals", "id")}
        old["id"] = forecasts.record_id(old)
        paths.forecasts_file().write_text("", encoding="utf-8")
        forecasts.append(paths.forecasts_file(), old)
        self.assertEqual(list(self.ledger()), [old["id"]])
        code, out, err = self.run_cli("score", old["id"], "--actual", "2h")
        self.assertEqual(code, 0, err)
        self.assertIn(f"Recorded score for {old['id']}.", out)
        self.assertEqual(forecasts.read(paths.forecasts_file()).scores[0]["actual_s"], 7200)

    def test_a_record_without_the_flags_has_no_new_fields(self):
        self.estimate("--record")
        (record,) = self.ledger().values()
        self.assertNotIn("plan_name", record)
        self.assertNotIn("revises", record)

    def test_a_name_is_stripped_and_kept_to_one_line_of_80_characters(self):
        code, _, err = self.estimate("--record", "--plan-name", "  " + "x" * 80 + "  ")
        self.assertEqual(code, 0, err)
        (record,) = self.ledger().values()
        self.assertEqual(record["plan_name"], "x" * 80)
        before = paths.forecasts_file().read_bytes()
        for bad in ("x" * 81, "one\ntwo", "   ", ""):
            with self.subTest(name=bad):
                code, out, err = self.estimate("--record", "--plan-name", bad)
                self.assertEqual(code, 2)
                self.assertEqual(out, "")
                self.assertEqual(
                    err,
                    "agentpace: --plan-name needs one line of at most 80 characters, "
                    'such as "auth API"\n',
                )
                self.assertEqual(paths.forecasts_file().read_bytes(), before)

    def test_the_new_flags_need_record(self):
        for extra in (("--plan-name", "auth API"), ("--revises", "faf82824")):
            with self.subTest(flag=extra[0]):
                code, out, err = self.estimate(*extra)
                self.assertEqual(code, 2)
                self.assertEqual(out, "")
                self.assertEqual(err, "agentpace: --plan-name and --revises need --record\n")
                self.assertFalse(paths.forecasts_file().exists())

    def test_a_missing_parent_is_refused_and_never_guessed(self):
        # The id is a hash of the issue time, so about 1 in 43 is all digits, and then
        # its upper case is the id itself. Pin one with letters so every case is a miss.
        with mock.patch.object(forecasts, "record_id", return_value="0a5c44f2"):
            self.estimate("--record")
        (original,) = self.ledger()
        before = paths.forecasts_file().read_bytes()
        for parent in ("deadbeef", original[:4], original.upper(), f" {original}"):
            with self.subTest(parent=parent):
                code, out, err = self.estimate("--record", "--revises", parent)
                self.assertEqual(code, 2)
                self.assertEqual(out, "")
                self.assertIn("--revises needs the id of a recorded forecast", err)
                self.assertEqual(paths.forecasts_file().read_bytes(), before)

    def test_plan_is_refused_in_either_argument_order(self):
        orders = (
            ("--plan", "C:/work/client/plan.json", str(self.plan), "--record"),
            (str(self.plan), "--record", "--plan", "C:/work/client/plan.json"),
        )
        for order in orders:
            with self.subTest(order=order):
                code, out, err = self.run_cli(
                    "estimate", *order, "--data", str(self.data), "--draws", "300"
                )
                self.assertEqual((code, out), (2, ""))
                self.assertEqual(
                    err,
                    "agentpace: --plan is not an option: give the plan file as the argument, "
                    "and name the plan with --plan-name\n",
                )
                self.assertFalse(paths.forecasts_file().exists())

    def test_a_revision_starts_its_own_line_after_a_line_without_a_newline(self):
        self.estimate("--record")
        (original,) = self.ledger()
        ledger_file = paths.forecasts_file()
        ledger_file.write_bytes(ledger_file.read_bytes().rstrip(b"\n"))
        before = ledger_file.read_bytes()
        code, _, err = self.estimate("--record", "--revises", original)
        self.assertEqual(code, 0, err)
        self.assertTrue(ledger_file.read_bytes().startswith(before))
        ledger = forecasts.read(ledger_file)
        self.assertEqual(ledger.skipped, 0)
        self.assertEqual(len(ledger.forecasts), 2)
        self.assertIn(original, ledger.forecasts)

    def test_a_parent_is_refused_on_an_empty_ledger(self):
        code, out, _ = self.estimate("--record", "--revises", "deadbeef")
        self.assertEqual((code, out), (2, ""))
        self.assertFalse(paths.forecasts_file().exists())

    def test_a_revision_is_a_new_forecast_and_keeps_the_original(self):
        self.estimate("--record", "--plan-name", "auth API")
        (original,) = self.ledger()
        before = paths.forecasts_file().read_bytes()
        code, _, err = self.estimate(
            "--record", "--plan-name", "auth API v2", "--revises", original
        )
        self.assertEqual(code, 0, err)
        after = paths.forecasts_file().read_bytes()
        self.assertTrue(after.startswith(before))
        self.assertEqual(len(after.splitlines()), 2)
        ledger = self.ledger()
        revision = next(record for key, record in ledger.items() if key != original)
        self.assertEqual(revision["revises"], original)
        self.assertEqual(revision["plan_name"], "auth API v2")
        self.assertNotIn("revises", ledger[original])
        self.assertEqual(ledger[original]["plan_name"], "auth API")

    def test_the_new_flags_leave_the_output_unchanged(self):
        _, plain, _ = self.estimate("--json")
        _, named, _ = self.estimate("--json", "--record", "--plan-name", "auth API")
        self.assertEqual(named, plain)
        _, text, _ = self.estimate()
        _, named_text, _ = self.estimate("--record", "--plan-name", "auth API")
        self.assertEqual(named_text, text)


ISSUED = "2026-11-02T09:00:00Z"  # Monday of 2026-W45
ISSUED_EPOCH = forecasts.parse_issued(ISSUED)
TASK_ROW = {"id": "a", "p50": 600.0, "p80": 640.0, "p90": 900.0, "cell": "all"}


class ScoreCommand(RecordCommand):
    """Scores appended to the ledger, with the honesty rule for sessions."""

    def setUp(self):
        super().setUp()
        self.secret = pseudonym.load_secret(paths.home())
        self.batch = pseudonym.batch(self.secret, "session-1")

    def forecast(
        self,
        quoted=None,
        p50=600.0,
        p80=1200.0,
        p90=1800.0,
        issued_at=ISSUED,
        plan=PLAN,
        tasks=(),
        **named,
    ):
        result = {
            "method": "shrunk",
            "seed": 1,
            "draws": 10,
            "rows_used": 20,
            "rows_excluded": 0,
            "p50": p50,
            "p80": p80,
            "p90": p90,
            "tasks": list(tasks),
            "human": {"status": "not measured", "included_in_total": False},
        }
        record = forecasts.forecast_record(
            issued_at=issued_at,
            version="0.4.0",
            plan_document=plan,
            result=result,
            quoted=quoted,
            **named,
        )
        forecasts.append(paths.forecasts_file(), record)
        return record["id"]

    def session(
        self, start_offset_s=60.0, week="2026-W45", spans=((0, 300), (200, 900)), outcome=None
    ):
        """Local rows in one batch, two by default, and the matching runs in the ingest cache."""
        rows = [
            row(
                batch=self.batch,
                week=week,
                offset_s=offset,
                duration_s=length,
                outcome=outcome or "completed",
            )
            for offset, length in spans
        ]
        write_store(paths.local_runs(), rows)
        adapter = get_adapter("claude-code")
        cache = RunCache(paths.cache_file(adapter.name), adapter.name, adapter.version, 900)
        for index, (offset, length) in enumerate(spans):
            start = ISSUED_EPOCH + start_offset_s + offset
            run = RawRun(
                harness="claude-code",
                model="claude-opus-5-5",
                start=start,
                end=start + length,
                spans=((start, start + length),),
                active_s=length,
                tool_calls=1,
                edit_calls=0,
                tokens=None,
                errors=0,
                outcome=outcome or "completed",
                session="session-1",
            )
            cache.store(f"/x/agent-{index}.jsonl", [[1, 1]], [run])
        cache.save()

    def scores(self):
        return forecasts.read(paths.forecasts_file()).scores

    def test_a_session_started_after_the_forecast_scores_verified(self):
        key = self.forecast(quoted="3 weeks")
        self.session()
        code, out, _ = self.run_cli("score", key, "--session", f"{self.batch}:0")
        self.assertEqual(code, 0)
        (score,) = self.scores()
        self.assertEqual(
            (score["actual_s"], score["source"], score["verified"]), (1100, "session", True)
        )
        self.assertEqual(score["session"], self.batch)
        self.assertFalse(score["quote_closer"])
        self.assertIn("span on its own clock", out)
        self.assertIn("as quoted, calendar time", out)
        self.assertNotIn("wall clock", out.lower())
        for phrase in BANNED_PHRASES:
            self.assertNotIn(phrase.lower(), out.lower())

    def test_a_session_started_before_the_forecast_is_refused(self):
        key = self.forecast()
        self.session(start_offset_s=-60.0)
        code, _, err = self.run_cli("score", key, "--session", self.batch)
        self.assertNotEqual(code, 0)
        self.assertIn("started before the forecast", err)
        self.assertEqual(self.scores(), [])

    def test_a_session_missing_from_the_cache_is_refused(self):
        key = self.forecast()
        schema.write_rows(
            paths.local_runs(),
            [
                row(batch=self.batch, week="2026-W45"),
                row(batch=self.batch, week="2026-W45", offset_s=9),
            ],
        )
        code, _, err = self.run_cli("score", key, "--session", self.batch)
        self.assertNotEqual(code, 0)
        self.assertIn("cannot verify this session started after the forecast", err)
        self.assertEqual(
            err,
            "agentpace: cannot verify this session started after the forecast; "
            "use --actual to attest it\n",
        )

    def test_a_session_from_an_earlier_week_is_refused(self):
        key = self.forecast()
        self.session(week="2026-W44")
        code, _, err = self.run_cli("score", key, "--session", self.batch)
        self.assertNotEqual(code, 0)
        self.assertIn("ran before the forecast was issued", err)
        self.assertEqual(
            err,
            "agentpace: that session ran before the forecast was issued, so it cannot score it\n",
        )

    def test_an_attested_actual_is_marked_unverified(self):
        key = self.forecast()
        code, out, _ = self.run_cli("score", key, "--actual", "2h")
        self.assertEqual(code, 0)
        (score,) = self.scores()
        self.assertEqual(
            (score["actual_s"], score["source"], score["verified"]), (7200, "actual", False)
        )
        self.assertIn("attested by you", out)

    def test_the_summary_needs_five_scored_forecasts(self):
        for index in range(4):
            self.run_cli("score", self.forecast(p50=100.0 + index), "--actual", "10 min")
        _, out, _ = self.run_cli("score")
        self.assertIn("not enough scored forecasts (n = 4, need 5)", out.lower())
        self.run_cli("score", self.forecast(p50=200.0), "--actual", "10 min")
        _, out, _ = self.run_cli("score")
        self.assertIn("n = 5, of which 5 attested", out)
        self.assertIn("Attested by you, n = 5: actual within P50 0%, P80 100%, P90 100%", out)

    def test_the_latest_score_per_forecast_wins(self):
        key = self.forecast()
        self.run_cli("score", key, "--actual", "1h")
        self.run_cli("score", key, "--actual", "5 min")
        latest = forecasts.latest_scores(self.scores())
        self.assertEqual(latest[key]["actual_s"], 300)
        self.assertEqual(forecasts.summarize(forecasts.read(paths.forecasts_file())).scored, 1)

    def test_the_summary_lists_unscored_forecasts_above_its_closing_line(self):
        plain = self.forecast()
        named = self.forecast(p80=1500.0, plan_name="auth API")
        revision = self.forecast(
            p80=7200.0, issued_at="2026-11-03T09:00:00Z", plan_name="auth API", revises=named
        )
        code, out, _ = self.run_cli("score")
        self.assertEqual(code, 0)
        lines = out.splitlines()
        listing = [
            "Not yet scored: 3 forecasts.",
            f"  {plain}, issued 2026-11-02, P80 20 min",
            f'  {named}, issued 2026-11-02, P80 25 min, plan "auth API"',
            f'  {revision}, issued 2026-11-03, P80 2.0 h, plan "auth API", revises {named}',
        ]
        self.assertEqual(lines[-5:-1], listing)
        self.assertTrue(lines[-1].startswith("Actuals are session spans on their own clock"))
        self.run_cli("score", named, "--actual", "10 min")
        _, out, _ = self.run_cli("score")
        self.assertNotIn(f"  {named},", out)
        self.assertIn("Not yet scored: 2 forecasts.", out)
        self.assertIn(f"revises {named}", out)

    def test_the_summary_says_when_nothing_waits(self):
        _, empty, _ = self.run_cli("score")
        self.assertEqual(empty.splitlines()[-2], "Not yet scored: none.")
        self.run_cli("score", self.forecast(), "--actual", "10 min")
        _, out, _ = self.run_cli("score")
        self.assertEqual(out.splitlines()[-2], "Not yet scored: none.")

    def test_a_plan_name_prints_ascii_safe(self):
        self.forecast(plan_name="café → API")
        _, out, _ = self.run_cli("score")
        self.assertIn('plan "caf\\u00e9 \\u2192 API"', out)
        self.assertTrue(out.isascii())

    def test_ledger_text_in_the_listing_stays_on_one_ascii_line(self):
        key = self.forecast(revises="bad\nline →")
        _, out, _ = self.run_cli("score")
        self.assertTrue(out.isascii())
        (line,) = [line for line in out.splitlines() if line.startswith(f"  {key},")]
        self.assertTrue(line.endswith("revises bad\\nline \\u2192"))
        self.assertEqual(len(out.splitlines()), 6)

    def one_task(self, **named):
        """A one-task forecast whose task row sits well below its plan total."""
        return self.forecast(
            plan=ONE_TASK, tasks=[TASK_ROW], p50=1200.0, p80=1800.0, p90=2400.0, **named
        )

    def test_one_run_scores_a_one_task_forecast_on_its_task_row(self):
        # 660 s lies between the task row's P80 (640 s) and the plan total's P80 (1800 s).
        key = self.one_task(quoted="15 min")
        self.session(spans=((0, 660),))
        code, out, err = self.run_cli("score", key, "--session", f"{self.batch}:0")
        self.assertEqual(code, 0, err)
        (score,) = self.scores()
        self.assertEqual(
            (score["actual_s"], score["source"], score["verified"], score["basis"]),
            (660, "session", True, "task"),
        )
        self.assertEqual(score["session"], self.batch)
        self.assertIn(f"Forecast {key}, its one task (agent run time): P50 10 min", out)
        self.assertIn("Within: P50 no, P80 no, P90 yes", out)
        self.assertIn("compared with the task row, not the plan total", out)
        # The quote is compared with the task row's P50 too: on the plan total's it was closer.
        self.assertFalse(score["quote_closer"])
        self.assertIn("not closer than the P50", out)
        for phrase in BANNED_PHRASES:
            self.assertNotIn(phrase.lower(), out.lower())

    def test_a_plan_total_score_records_no_basis(self):
        key = self.forecast()
        self.session()
        self.run_cli("score", key, "--session", self.batch)
        self.run_cli("score", key, "--actual", "2h")
        self.assertEqual([score.get("basis", "none") for score in self.scores()], ["none"] * 2)

    def assert_refused(self, key, message):
        before = paths.forecasts_file().read_bytes()
        code, out, err = self.run_cli("score", key, "--session", self.batch)
        self.assertNotEqual(code, 0)
        self.assertEqual(out, "")
        self.assertIn(message, err)
        self.assertEqual(paths.forecasts_file().read_bytes(), before)

    def test_a_session_with_no_completed_run_is_refused(self):
        key = self.one_task()
        self.session(spans=((0, 660),), outcome="failed")
        self.assert_refused(key, "that session has no completed local runs")

    def test_one_run_is_refused_for_a_plan_of_several_tasks(self):
        key = self.forecast(tasks=[TASK_ROW, {**TASK_ROW, "id": "b"}])
        self.session(spans=((0, 660),))
        self.assert_refused(key, "fewer than 2 completed local runs")

    def test_one_run_that_started_before_the_forecast_is_refused(self):
        key = self.one_task()
        self.session(start_offset_s=-60.0, spans=((0, 660),))
        self.assert_refused(key, "started before the forecast")

    def test_one_run_without_a_cached_start_is_refused(self):
        key = self.one_task()
        write_store(paths.local_runs(), [row(batch=self.batch, week="2026-W45")])
        self.assert_refused(key, "cannot verify this session started after the forecast")

    def test_one_run_is_refused_when_the_forecast_holds_no_task_row(self):
        key = self.forecast(plan=ONE_TASK, tasks=[{**TASK_ROW, "p80": None}])
        self.session(spans=((0, 660),))
        self.assert_refused(key, "holds no task row to compare one run with")

    def test_the_summary_reads_each_score_on_its_basis(self):
        for index in range(5):
            key = self.one_task(issued_at=f"2026-11-0{index + 2}T09:00:00Z")
            record = forecasts.score_record(
                forecasts.read(paths.forecasts_file()).forecasts[key],
                actual_s=660,
                source="session",
                verified=True,
                scored_at=ISSUED,
                basis=forecasts.TASK_BASIS,
            )
            forecasts.append(paths.forecasts_file(), record)
        summary = forecasts.summarize(forecasts.read(paths.forecasts_file()))
        self.assertEqual(summary.within, {"p50": 0.0, "p80": 0.0, "p90": 1.0})

    def test_a_score_with_an_unknown_basis_is_skipped(self):
        key = self.forecast()
        for basis in ("task", "plan"):
            forecasts.append(
                paths.forecasts_file(),
                {"kind": "score", "id": key, "actual_s": 60, "basis": basis},
            )
        ledger = forecasts.read(paths.forecasts_file())
        self.assertEqual(([s["basis"] for s in ledger.scores], ledger.skipped), (["task"], 1))
        # This forecast has no task row, so its task score is not compared.
        self.assertEqual(forecasts.summarize(ledger).scored, 0)

    def test_an_unknown_id_is_a_clean_error(self):
        code, _, err = self.run_cli("score", "deadbeef", "--actual", "1h")
        self.assertNotEqual(code, 0)
        self.assertIn("no recorded forecast has that id", err)

    def test_the_secret_never_reaches_the_ledger(self):
        key = self.forecast()
        self.session()
        self.run_cli("score", key, "--session", self.batch)
        self.assertNotIn(self.secret.hex(), paths.forecasts_file().read_text(encoding="utf-8"))

    # Verified and attested scores are rated apart, each only once it has five.

    def verify(self, key, actual_s=1000):
        """A session score, appended as `score --session` would append it."""
        forecast = forecasts.read(paths.forecasts_file()).forecasts[key]
        record = forecasts.score_record(
            forecast,
            actual_s=actual_s,
            source="session",
            verified=True,
            scored_at=ISSUED,
            session=self.batch,
        )
        forecasts.append(paths.forecasts_file(), record)

    def scored(self, verified, attested, quoted=None):
        """Fresh forecasts: `verified` scored by a session at 1000 s, `attested` at 1500 s."""
        keys, start = [], len(self.ledger())
        for index in range(verified + attested):
            key = self.forecast(quoted=quoted, p50=600.0 + start + index)
            keys.append(key)
            if index < verified:
                self.verify(key)
            else:
                self.run_cli("score", key, "--actual", "25 min")
        return keys

    def summary_lines(self):
        _, out, _ = self.run_cli("score")
        self.assertTrue(out.isascii())
        return out.splitlines()

    def test_four_of_one_kind_and_one_of_the_other_show_no_rate(self):
        for verified, attested in ((4, 1), (1, 4)):
            with self.subTest(verified=verified, attested=attested):
                paths.forecasts_file().unlink(missing_ok=True)
                self.scored(verified, attested)
                lines = self.summary_lines()
                self.assertEqual(
                    lines[:3],
                    [
                        f"Your forecasts, n = 5, of which {attested} attested by you.",
                        "Verified by your sessions: not enough scored forecasts "
                        f"(n = {verified}, need 5), so {5 - verified} more "
                        f"{'is' if verified == 4 else 'are'} needed.",
                        f"Attested by you: not enough scored forecasts (n = {attested}, need 5), "
                        f"so {5 - attested} more {'is' if attested == 4 else 'are'} needed.",
                    ],
                )
                self.assertNotIn("%", "\n".join(lines))
                self.assertNotIn("pinball", "\n".join(lines))

    def test_each_group_reaches_five_on_its_own(self):
        self.scored(5, 0)
        lines = self.summary_lines()
        self.assertEqual(
            lines[1:3],
            [
                "Verified by your sessions, n = 5: actual within P50 0%, P80 100%, P90 100%. "
                "Mean pinball loss: 319 s.",
                "Attested by you: not enough scored forecasts (n = 0, need 5), "
                "so 5 more are needed.",
            ],
        )
        self.scored(0, 4)
        self.assertEqual(
            self.summary_lines()[2],
            "Attested by you: not enough scored forecasts (n = 4, need 5), so 1 more is needed.",
        )
        self.scored(0, 1)
        lines = self.summary_lines()
        self.assertEqual(lines[0], "Your forecasts, n = 10, of which 5 attested by you.")
        self.assertTrue(lines[1].startswith("Verified by your sessions, n = 5: actual within P50"))
        self.assertTrue(
            lines[2].startswith("Attested by you, n = 5: actual within P50 0%, P80 0%, P90 100%.")
        )
        summary = forecasts.summarize(forecasts.read(paths.forecasts_file()))
        self.assertEqual((summary.verified_rates.scored, summary.attested_rates.scored), (5, 5))
        self.assertEqual(summary.verified_rates.within, {"p50": 0.0, "p80": 1.0, "p90": 1.0})
        self.assertEqual(summary.attested_rates.within, {"p50": 0.0, "p80": 0.0, "p90": 1.0})

    def test_a_replacement_score_moves_a_forecast_between_groups(self):
        keys = self.scored(4, 1)
        self.verify(keys[-1])
        lines = self.summary_lines()
        self.assertEqual(lines[0], "Your forecasts, n = 5, of which 0 attested by you.")
        self.assertTrue(lines[1].startswith("Verified by your sessions, n = 5: actual within"))
        self.assertTrue(lines[2].startswith("Attested by you: not enough scored forecasts (n = 0,"))
        self.run_cli("score", keys[0], "--actual", "25 min")
        lines = self.summary_lines()
        self.assertEqual(lines[0], "Your forecasts, n = 5, of which 1 attested by you.")
        self.assertEqual(
            lines[1:3],
            [
                "Verified by your sessions: not enough scored forecasts (n = 4, need 5), "
                "so 1 more is needed.",
                "Attested by you: not enough scored forecasts (n = 1, need 5), "
                "so 4 more are needed.",
            ],
        )

    def test_the_quote_comparison_needs_five_quotes_in_each_group(self):
        verified = "Quoted timelines against actuals verified by your sessions"
        attested = "Quoted timelines against actuals attested by you"
        self.scored(4, 1, quoted="3 weeks")
        lines = self.summary_lines()
        self.assertEqual(
            lines[3:5],
            [
                f"{verified}: not enough to rate (n = 4, need 5), so 1 more is needed.",
                f"{attested}: not enough to rate (n = 1, need 5), so 4 more are needed.",
            ],
        )
        self.scored(1, 0, quoted="3 weeks")
        self.scored(4, 0)
        lines = self.summary_lines()
        self.assertEqual(
            lines[3:5],
            [
                f"{verified} (n = 5, calendar time as quoted): closer than the P50 in 0%, "
                "median 1814.4x the actual.",
                f"{attested}: not enough to rate (n = 1, need 5), so 4 more are needed.",
            ],
        )
        summary = forecasts.summarize(forecasts.read(paths.forecasts_file()))
        self.assertEqual((summary.quotes, summary.verified_rates.quotes), (6, 5))
        self.assertIsNone(summary.attested_rates.quote_closer)

    def test_verified_one_run_scores_are_rated_on_their_task_row(self):
        # 660 s lies between the task row's P80 (640 s) and the plan total's P80 (1800 s).
        for index in range(5):
            key = self.one_task(issued_at=f"2026-11-0{index + 2}T09:00:00Z")
            record = forecasts.score_record(
                forecasts.read(paths.forecasts_file()).forecasts[key],
                actual_s=660,
                source="session",
                verified=True,
                scored_at=ISSUED,
                session=self.batch,
                basis=forecasts.TASK_BASIS,
            )
            forecasts.append(paths.forecasts_file(), record)
        summary = forecasts.summarize(forecasts.read(paths.forecasts_file()))
        self.assertEqual(summary.verified_rates.within, {"p50": 0.0, "p80": 0.0, "p90": 1.0})
        self.assertEqual(summary.attested_rates.scored, 0)
        self.assertTrue(
            self.summary_lines()[1].startswith(
                "Verified by your sessions, n = 5: actual within P50 0%, P80 0%, P90 100%."
            )
        )

    def test_a_score_without_verified_counts_as_attested(self):
        key = self.forecast()
        forecasts.append(paths.forecasts_file(), {"kind": "score", "id": key, "actual_s": 60})
        summary = forecasts.summarize(forecasts.read(paths.forecasts_file()))
        self.assertEqual((summary.scored, summary.attested), (1, 1))
        self.assertEqual((summary.verified_rates.scored, summary.attested_rates.scored), (0, 1))

    def test_a_replacement_score_moves_a_quote_between_groups(self):
        (key,) = self.scored(1, 0, quoted="3 weeks")
        summary = forecasts.summarize(forecasts.read(paths.forecasts_file()))
        self.assertEqual((summary.verified_rates.quotes, summary.attested_rates.quotes), (1, 0))
        self.run_cli("score", key, "--actual", "25 min")
        summary = forecasts.summarize(forecasts.read(paths.forecasts_file()))
        self.assertEqual((summary.verified_rates.quotes, summary.attested_rates.quotes), (0, 1))
        self.assertEqual(summary.quotes, 1)


class CodexOneRun(test_codex.Temp):
    """A synthetic Codex rollout, ingested for real, scored through the CLI. The start lookup is
    the real one: the cache the ingest filled, keyed by the hashed session id."""

    def setUp(self):
        super().setUp()
        self.data = self.root / "runs.jsonl"
        schema.write_rows(self.data, dataset())
        self.plan = self.root / "plan.json"
        self.plan.write_text(json.dumps(ONE_TASK), encoding="utf-8")

    def record(self, plan=None, issued_at="2026-11-02T08:00:00Z"):
        """`estimate --record`, issued an hour before the rollout's first turn."""
        if plan is not None:
            self.plan.write_text(json.dumps(plan), encoding="utf-8")
        with mock.patch.object(forecasts, "utc_now", return_value=issued_at):
            code, _, err = self.run_cli(
                "estimate", str(self.plan), "--data", str(self.data), "--draws", "300", "--record"
            )
        self.assertEqual(code, 0, err)
        (key,) = list(forecasts.read(paths.forecasts_file()).forecasts)[-1:]
        return key

    def one_turn(self):
        self.write([test_codex.meta(), *test_codex.turn(0, 600, "t1")])

    def test_one_codex_turn_scores_a_one_task_forecast_verified(self):
        key = self.record()
        self.one_turn()
        (run,), _ = self.ingest()
        code, out, err = self.run_cli("score", key, "--session", f"{run['batch']}:0")
        self.assertEqual(code, 0, err)
        (score,) = forecasts.read(paths.forecasts_file()).scores
        self.assertEqual(
            (score["actual_s"], score["source"], score["verified"], score["basis"]),
            (run["duration_s"], "session", True, "task"),
        )
        forecast = forecasts.read(paths.forecasts_file()).forecasts[key]
        self.assertIn(f"P80 {render.duration(forecast['tasks'][0]['p80'])}", out)

    def test_one_codex_turn_is_refused_for_a_plan_of_several_tasks(self):
        key = self.record(plan=PLAN)
        self.one_turn()
        (run,), _ = self.ingest()
        before = paths.forecasts_file().read_bytes()
        code, _, err = self.run_cli("score", key, "--session", run["batch"])
        self.assertNotEqual(code, 0)
        self.assertIn("fewer than 2 completed local runs", err)
        self.assertEqual(paths.forecasts_file().read_bytes(), before)

    def test_one_codex_turn_before_the_forecast_is_refused(self):
        key = self.record(issued_at="2026-11-02T09:05:00Z")
        self.one_turn()
        (run,), _ = self.ingest()
        before = paths.forecasts_file().read_bytes()
        code, _, err = self.run_cli("score", key, "--session", run["batch"])
        self.assertNotEqual(code, 0)
        self.assertIn("started before the forecast", err)
        self.assertEqual(paths.forecasts_file().read_bytes(), before)

    def test_a_session_ingested_only_at_another_idle_cap_cannot_verify_one_run(self):
        key = self.record()
        self.one_turn()
        code, _, err = self.run_cli(
            "ingest", str(self.history), "--source", "codex", "--idle-cap", "600"
        )
        self.assertEqual(code, 0, err)
        (run,) = schema.read_rows(paths.local_runs())
        before = paths.forecasts_file().read_bytes()
        code, _, err = self.run_cli("score", key, "--session", run["batch"])
        self.assertNotEqual(code, 0)
        self.assertIn("cannot verify this session started after the forecast", err)
        self.assertEqual(paths.forecasts_file().read_bytes(), before)

    def test_a_default_cap_ingest_into_another_file_still_proves_the_start(self):
        # The start comes from the cache, which any default-cap ingest fills, whatever file it
        # wrote. The store's own cap is shown in a note, not enforced (DESIGN 11, 0.14 round).
        key = self.record()
        self.one_turn()
        for extra in (("--idle-cap", "600"), ("--out", str(self.root / "other.jsonl"))):
            code, _, err = self.run_cli("ingest", str(self.history), "--source", "codex", *extra)
            self.assertEqual(code, 0, err)
        (run,) = schema.read_rows(paths.local_runs())
        code, _, err = self.run_cli("score", key, "--session", run["batch"])
        self.assertEqual(code, 0, err)
        self.assertIn("runs.jsonl was filled with a 600 s idle cap", err)
        (score,) = forecasts.read(paths.forecasts_file()).scores
        self.assertEqual((score["verified"], score["basis"]), (True, "task"))


class FullCycle(test_codex.Temp):
    """Record, ingest, score and summarize in a scratch home, on synthetic histories. The start
    lookup is the real one: the cache the ingest filled."""

    def setUp(self):
        super().setUp()
        self.data = self.root / "runs.jsonl"
        schema.write_rows(self.data, dataset())
        self.plan = self.root / "plan.json"

    def cycle(self, plan, issued_at, write_history, source):
        self.plan.write_text(json.dumps(plan), encoding="utf-8")
        with mock.patch.object(forecasts, "utc_now", return_value=issued_at):
            code, _, err = self.run_cli(
                "estimate",
                str(self.plan),
                "--data",
                str(self.data),
                "--draws",
                "300",
                "--record",
                "--plan-name",
                "billing API",
            )
        self.assertEqual(code, 0, err)
        self.assertRegex(err, r"^recorded forecast [0-9a-f]+ in ")
        (key,) = forecasts.read(paths.forecasts_file()).forecasts
        history = write_history()
        code, _, err = self.run_cli("ingest", str(history), "--source", source)
        self.assertEqual(code, 0, err)
        code, out, err = self.run_cli("score")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("Not yet scored: 1 forecast.", out)
        self.assertIn(f"  {key}, issued {issued_at[:10]}, P80 ", out)
        self.assertIn(', plan "billing API"', out)
        code, out, err = self.run_cli("runs")
        self.assertEqual((code, err), (0, ""))
        ref = out.splitlines()[-1].split()[0]
        code, scored, err = self.run_cli("score", key, "--session", ref)
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(scored.startswith(f"Forecast {key}"))
        self.assertEqual(scored.splitlines()[-1], f"Recorded score for {key}.")
        (score,) = forecasts.read(paths.forecasts_file()).scores
        self.assertEqual((score["source"], score["verified"]), ("session", True))
        code, out, err = self.run_cli("score")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(
            out.splitlines()[:4],
            [
                "Your forecasts, n = 1, of which 0 attested by you.",
                "Verified by your sessions: not enough scored forecasts (n = 1, need 5), so 4 "
                "more are needed.",
                "Attested by you: not enough scored forecasts (n = 0, need 5), so 5 more are "
                "needed.",
                "Not yet scored: none.",
            ],
        )
        return scored, score

    def test_a_full_cycle_on_claude_code(self):
        def history():
            folder = self.root / "projects"
            write_run(folder, "p", "s", "a", simple_run(0, 300))
            write_run(folder, "p", "s", "b", simple_run(400, 600))
            return folder

        # The synthetic Claude Code history starts at 2026-03-02T09:00:00Z.
        scored, score = self.cycle(PLAN, "2026-03-02T08:00:00Z", history, "claude-code")
        self.assertEqual(score["actual_s"], 1000)
        self.assertNotIn("basis", score)
        self.assertIn("(that session's span on its own clock", scored)

    def test_a_full_cycle_on_codex(self):
        def history():
            self.write([test_codex.meta(), *test_codex.turn(0, 600, "t1")])
            return self.history

        # The synthetic Codex rollout starts at 2026-11-02T09:00:00Z.
        scored, score = self.cycle(ONE_TASK, "2026-11-02T08:00:00Z", history, "codex")
        self.assertEqual(score["basis"], "task")
        self.assertIn(", its one task (agent run time):", scored.splitlines()[0])


if __name__ == "__main__":
    unittest.main()
