import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from agentpace import cli

SRC = Path(__file__).resolve().parent.parent / "src"

# R9's text, word for word. Kept here as a literal so a change to the source cannot pass unseen.
TEXT = (
    "agentpace: a plan is up for approval. If the plan or this conversation states or asks how "
    "long the work will take, do not answer in days, weeks or months of human-team time. Break "
    "the plan into agent tasks, run agentpace estimate on them (the agentpace skill and "
    "/pace-estimate give the steps), and show the measured P50, P80 and P90 for the plan total "
    "on the session clock, with the human part on its own line. If no timeline was stated or "
    "asked for, ignore this note. Record nothing unless the user asks."
)
EXPECTED = {"hookSpecificOutput": {"hookEventName": "PreToolUse", "additionalContext": TEXT}}
MARKER = "PLANTED-MARKER-7f3c"


class BrokenStdout(io.StringIO):
    """A stdout whose reader went away: every write fails as a closed pipe does."""

    def write(self, text):
        raise BrokenPipeError(32, "Broken pipe")

    def fileno(self):
        raise io.UnsupportedOperation("no file descriptor")


class ClosedStdout(io.StringIO):
    """A stdout closed under the command: every write fails as a closed file's does.

    Asked whether it is a terminal, it still answers, as the stdout of a process does: one closed
    before the start is None, and one closed later keeps its descriptor (`PlanHintProcess`). A
    closed `io.StringIO` raises instead, and Python 3.14's argparse asks while a parser is built.
    """

    def write(self, text):
        raise ValueError("I/O operation on closed file.")


class PlanHint(unittest.TestCase):
    """`plan-hint`, run by a Claude Code PreToolUse hook on ExitPlanMode."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)

    def run_hint(self, stdin=None, stdout=None, argv=("plan-hint",)):
        out = io.StringIO() if stdout is None else stdout
        err = io.StringIO()
        stdin = io.StringIO("") if stdin is None else stdin
        with (
            mock.patch.dict(os.environ, {"AGENTPACE_HOME": str(self.home)}),
            mock.patch("sys.stdin", stdin),
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(err),
        ):
            code = cli.main(list(argv))
        text = out.getvalue() if stdout is None else ""
        return code, text, err.getvalue()

    def test_it_prints_one_hook_object_holding_the_text_exactly(self):
        code, out, err = self.run_hint()
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(out.endswith("}\n"))
        self.assertEqual(json.loads(out), EXPECTED)

    def test_it_leaves_the_approval_as_it_is(self):
        _, out, _ = self.run_hint()
        specific = json.loads(out)["hookSpecificOutput"]
        self.assertNotIn("permissionDecision", specific)
        self.assertNotIn("updatedInput", specific)
        self.assertNotIn("decision", json.loads(out))

    def test_the_text_fits_the_hook_context_cap(self):
        self.assertLess(len(TEXT), 10_000)

    def test_stdin_is_never_read(self):
        payload = json.dumps(
            {
                "hook_event_name": "PreToolUse",
                "tool_name": "ExitPlanMode",
                "tool_input": {"plan": f"{MARKER}: build it in 3 weeks"},
            }
        )
        # A real text stream over bytes, so a read through `sys.stdin.buffer` is caught too.
        stdin = io.TextIOWrapper(io.BytesIO(payload.encode()), encoding="utf-8")
        code, out, err = self.run_hint(stdin=stdin)
        self.assertEqual(code, 0)
        self.assertNotIn(MARKER, out + err)
        self.assertEqual(json.loads(out), EXPECTED)
        self.assertEqual(stdin.buffer.tell(), 0)
        self.assertEqual(stdin.tell(), 0)

    def test_extra_arguments_are_ignored_and_it_still_exits_0(self):
        for extra in ("x", "--x", "--version"):
            with self.subTest(extra=extra):
                code, out, err = self.run_hint(argv=("plan-hint", extra))
                self.assertEqual((code, err), (0, ""))
                self.assertEqual(json.loads(out), EXPECTED)

    def test_other_commands_still_refuse_unknown_arguments(self):
        err = io.StringIO()
        with (
            contextlib.redirect_stderr(err),
            self.assertRaises(SystemExit) as raised,
        ):
            cli.main(["runs", "--last", "3", "zzz"])
        self.assertEqual(raised.exception.code, 2)
        self.assertTrue(err.getvalue().endswith("agentpace: error: unrecognized arguments: zzz\n"))

    def test_closed_or_missing_stdin_still_exits_0(self):
        closed = io.StringIO(MARKER)
        closed.close()
        for stdin in (closed, None):
            with self.subTest(stdin=stdin):
                with mock.patch("sys.stdin", stdin):
                    out, err = io.StringIO(), io.StringIO()
                    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                        code = cli.main(["plan-hint"])
                self.assertEqual((code, err.getvalue()), (0, ""))
                self.assertEqual(json.loads(out.getvalue()), EXPECTED)

    def test_closed_missing_or_broken_stdout_still_exits_0(self):
        for stdout in (ClosedStdout(), BrokenStdout()):
            with self.subTest(stdout=type(stdout).__name__):
                code, _, err = self.run_hint(stdout=stdout)
                self.assertEqual((code, err), (0, ""))
        err = io.StringIO()
        with (
            mock.patch("sys.stdin", io.StringIO("")),
            mock.patch("sys.stdout", None),
            contextlib.redirect_stderr(err),
        ):
            self.assertEqual(cli.main(["plan-hint"]), 0)
        self.assertEqual(err.getvalue(), "")

    def test_it_writes_nothing_to_the_home_folder(self):
        self.run_hint(stdin=io.StringIO(MARKER))
        self.assertEqual(list(self.home.iterdir()), [])


class PlanHintProcess(unittest.TestCase):
    """The same promises in a real interpreter, which flushes stdout again as it exits."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.env = {**os.environ, "PYTHONPATH": str(SRC), "AGENTPACE_HOME": folder.name}

    def run_process(self, prelude="", payload=None):
        script = (
            f"import os, sys\n{prelude}\n"
            "from agentpace import cli\nsys.exit(cli.main(['plan-hint']))\n"
        )
        return subprocess.run(
            [sys.executable, "-c", script],
            input=payload,
            stdin=None if payload is not None else subprocess.DEVNULL,
            capture_output=True,
            env=self.env,
            timeout=60,
            check=False,
        )

    def test_a_reader_that_went_away_still_exits_0(self):
        done = self.run_process("r, w = os.pipe()\nos.close(r)\nos.dup2(w, 1)")
        self.assertEqual((done.returncode, done.stderr), (0, b""))

    def test_a_closed_stdout_descriptor_still_exits_0(self):
        done = self.run_process("os.close(1)")
        self.assertEqual((done.returncode, done.stderr), (0, b""))

    def test_a_closed_stdin_descriptor_still_exits_0(self):
        done = self.run_process("os.close(0)")
        self.assertEqual((done.returncode, done.stderr), (0, b""))
        self.assertEqual(json.loads(done.stdout), EXPECTED)

    def test_a_payload_on_stdin_reaches_no_output(self):
        done = self.run_process(payload=json.dumps({"tool_input": {"plan": MARKER}}).encode())
        self.assertEqual((done.returncode, done.stderr), (0, b""))
        self.assertNotIn(MARKER.encode(), done.stdout)
        self.assertEqual(json.loads(done.stdout), EXPECTED)


if __name__ == "__main__":
    unittest.main()
