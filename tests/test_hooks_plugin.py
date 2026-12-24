import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from agentpace import cli
from tests.test_skills import BANNED_PHRASES

REPO = Path(__file__).resolve().parent.parent
PLUGIN = REPO / "plugins" / "agentpace-hooks"
HOOKS = PLUGIN / "hooks" / "hooks.json"
# Exit 2 from a PreToolUse hook blocks the tool call, and an agentpace older than 0.19.0 answers
# `plan-hint` with exit 2. `; exit 0` holds in sh, Git Bash and PowerShell; `|| exit 0` fails in
# PowerShell, which runs hooks on Windows without Git Bash.
GUARD = "; exit 0"
FIRST_ENTRY = {
    "name": "agentpace",
    "source": "./",
    "description": (
        "Estimates how long software work will take when coding agents do it, from measured "
        "agent runs: P50/P80/P90 ranges with the human part stated apart. Four skills; needs the "
        "agentpace Python CLI on PATH."
    ),
}


def hooks():
    return json.loads(HOOKS.read_text(encoding="utf-8"))["hooks"]


def handlers(event):
    return [handler for group in hooks()[event] for handler in group["hooks"]]


class Marketplace(unittest.TestCase):
    def setUp(self):
        path = REPO / ".claude-plugin" / "marketplace.json"
        self.plugins = json.loads(path.read_text(encoding="utf-8"))["plugins"]

    def test_two_entries_the_first_unchanged(self):
        self.assertEqual(len(self.plugins), 2)
        self.assertEqual(self.plugins[0], FIRST_ENTRY)

    def test_the_second_entry_is_the_hooks_folder_and_is_its_own_manifest(self):
        entry = self.plugins[1]
        self.assertEqual(set(entry), {"name", "source", "description"})
        self.assertEqual(entry["name"], "agentpace-hooks")
        self.assertEqual(entry["source"], "./plugins/agentpace-hooks")
        self.assertEqual((REPO / entry["source"]).resolve(), PLUGIN.resolve())

    def test_the_description_is_short_and_carries_no_banned_phrase(self):
        description = self.plugins[1]["description"]
        self.assertTrue(1 <= len(description) <= 300)
        for phrase in BANNED_PHRASES:
            with self.subTest(phrase=phrase):
                self.assertNotIn(phrase.lower(), description.lower())


class Folder(unittest.TestCase):
    def test_no_root_hooks_folder(self):
        # The root plugin would load it for everyone.
        self.assertFalse((REPO / "hooks").exists())

    def test_the_folder_holds_the_hooks_file_and_the_readme_only(self):
        files = sorted(p.relative_to(PLUGIN).as_posix() for p in PLUGIN.rglob("*") if p.is_file())
        self.assertEqual(files, ["README.md", "hooks/hooks.json"])

    def test_no_file_runs_a_package_launcher(self):
        launcher = re.compile(r"\buvx\b|\bnpx\b|\bpipx run\b|\buv run\b")
        for path in (HOOKS, PLUGIN / "README.md"):
            with self.subTest(path=path.name):
                self.assertIsNone(launcher.search(path.read_text(encoding="utf-8")))


class Hooks(unittest.TestCase):
    def test_two_events_only(self):
        self.assertEqual(set(hooks()), {"SubagentStop", "PreToolUse"})

    def test_the_subagent_stop_block_is_the_pace_log_snippet(self):
        text = (REPO / "skills" / "pace-log" / "SKILL.md").read_text(encoding="utf-8")
        match = re.search(r'```json\n(\{"hooks": \{"SubagentStop".*?)\n```', text, re.DOTALL)
        assert match, "the pace-log snippet is missing"
        snippet = json.loads(match.group(1))["hooks"]
        self.assertEqual(hooks()["SubagentStop"], snippet["SubagentStop"])

    def test_plan_approval_runs_plan_hint_behind_the_guard(self):
        groups = hooks()["PreToolUse"]
        self.assertEqual([group["matcher"] for group in groups], ["ExitPlanMode"])
        self.assertEqual(
            handlers("PreToolUse"),
            [{"type": "command", "command": "agentpace plan-hint" + GUARD, "timeout": 30}],
        )

    def test_both_commands_parse_with_the_cli_parser(self):
        commands = [h["command"] for h in handlers("SubagentStop") + handlers("PreToolUse")]
        self.assertEqual(len(commands), 2)
        for command in commands:
            with self.subTest(command=command):
                words = command.removesuffix(GUARD).split()
                self.assertEqual(words[0], "agentpace")
                args = cli.build_parser().parse_args(words[1:])
                self.assertTrue(callable(args.handler))

    @unittest.skipUnless(shutil.which("sh"), "no sh on this machine")
    def test_the_guard_exits_0_with_an_old_or_missing_cli_in_sh(self):
        command = handlers("PreToolUse")[0]["command"]
        old_cli = "agentpace() { echo 'invalid choice' >&2; return 2; }; " + command
        with tempfile.TemporaryDirectory() as empty:
            for name, script, env in (
                ("old", old_cli, None),
                ("missing", command, {"PATH": empty}),
            ):
                with self.subTest(cli=name):
                    sh = shutil.which("sh")
                    assert sh
                    done = subprocess.run([sh, "-c", script], env=env, capture_output=True)
                    self.assertEqual(done.returncode, 0)
                    self.assertEqual(done.stdout, b"")


class Readme(unittest.TestCase):
    def setUp(self):
        self.text = (PLUGIN / "README.md").read_text(encoding="utf-8")

    def test_it_says_what_runs_reads_writes_and_sends(self):
        for words in (
            "`agentpace ingest --hook`",
            "`agentpace plan-hint; exit 0`",
            "reads only the transcript path",
            "`plan-hint` reads nothing",
            "~/.agentpace",
            "Nothing is sent anywhere",
            "agentpace 0.19.0 or later",
        ):
            with self.subTest(words=words):
                self.assertIn(words, self.text)

    def test_it_says_how_to_remove_it_and_to_use_it_or_the_pasted_hook(self):
        self.assertIn("claude plugin uninstall agentpace-hooks@agentpace", self.text)
        self.assertIn("`/pace-log`", self.text)
        self.assertIn("not both", self.text)

    def test_it_carries_no_banned_phrase(self):
        for phrase in BANNED_PHRASES:
            with self.subTest(phrase=phrase):
                self.assertNotIn(phrase.lower(), self.text.lower())


if __name__ == "__main__":
    unittest.main()
