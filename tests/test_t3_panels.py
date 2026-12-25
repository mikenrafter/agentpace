"""The agentpace CLI publishes estimates to the thread-scoped T3 HTTP API."""

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Event, Thread

EARLIEST = "2025-01-02T20:55:00Z"
AS_OF = "2025-01-02T21:00:00Z"
SNAPSHOT = re.compile(r'<script id="agentpace-state" type="application/json">(.*?)</script>')


@contextmanager
def panel_server(
    status=204, respond=None, headers=(), received=None, *, project=None, worktree=None, error=b""
):
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def do_PUT(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            self.capture(json.loads(body))

        def do_DELETE(self):
            self.capture(None)

        def capture(self, body):
            requests.append((self.path, self.headers["Authorization"], body))
            if received is not None:
                received.set()
            if respond is None or respond.wait(5):
                response_status = status() if callable(status) else status
                response_body = error
                if project is not None and body is not None:
                    export = Path(body["html"]["path"]).resolve()
                    research = project.with_name(project.name + ".research")
                    workspace = worktree if worktree is not None else project
                    if not (export.is_relative_to(workspace) or export.is_relative_to(research)):
                        response_status = 422
                        response_body = b'{"code":"panel.html-path"}'
                self.send_response(response_status)
                for key, value in headers:
                    self.send_header(key, value)
                if response_body:
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(response_body)))
                self.end_headers()
                if response_body:
                    self.wfile.write(response_body)

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        worker = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
        worker.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", requests
        finally:
            if respond is not None:
                respond.set()
            server.shutdown()
            worker.join()


class EstimatePanel(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.cwd = self.root
        self.plan = self.root / "ship.json"
        self.source = self.root / "source.json"
        self.env = {
            **os.environ,
            "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src"),
            "AGENTPACE_HOME": str(self.root / "agentpace"),
            "AGENTPACE_VIGIL_LEDGER": str(self.root / "missing-ledger"),
            "HOME": str(self.root),
            "USERPROFILE": str(self.root),
            "XDG_STATE_HOME": str(self.root / "state"),
            "TZ": "America/Denver",
            "AGENTPACE_TIMEZONE": "America/Denver",
        }
        for key in ("T3_PANEL_URL", "T3_THREAD_ID", "T3_PANEL_TOKEN"):
            self.env.pop(key, None)

    def configure(self, url):
        self.env.update(T3_PANEL_URL=url, T3_THREAD_ID="thread-one", T3_PANEL_TOKEN="stub-token")

    def cli(self, *args):
        return subprocess.run(
            [sys.executable, "-m", "agentpace", *map(str, args)],
            cwd=self.cwd,
            env=self.env,
            capture_output=True,
            text=True,
            timeout=10,
        )

    def init(self, tasks, **fields):
        self.source.write_text(
            json.dumps({"deliverable": "APK for thread panels", "tasks": tasks, "timing_source": "legacy-import", **fields})
        )
        return self.cli("plan", "init", self.plan, "--from", self.source, "--at", EARLIEST)

    def git(self, cwd, *args):
        subprocess.run(
            ["git", "-C", cwd, *args],
            env={
                **self.env,
                "GIT_AUTHOR_NAME": "Test",
                "GIT_AUTHOR_EMAIL": "test@example.com",
                "GIT_COMMITTER_NAME": "Test",
                "GIT_COMMITTER_EMAIL": "test@example.com",
            },
            check=True,
            capture_output=True,
            timeout=10,
        )

    def test_plan_start_publishes_the_forecast_and_its_html(self):
        # why: Starting a task must publish the saved plan with the same forecast as ETA.
        # catches: Basing startedAt on the most recent start and omitting the UTC conversion.
        prep = {
            "id": "prep",
            "type": "machine",
            "status": "done",
            "started_at": EARLIEST,
            "ended_at": "2025-01-02T20:56:00Z",
            "actual_s": 60,
        }
        build = {
            "id": "build",
            "name": "Android build",
            "type": "machine",
            "seconds": 600,
            "basis": "observed",
            "depends_on": ["prep"],
        }
        self.assertEqual(self.init([prep, build], short_name="APK", target_s=720).returncode, 0)
        with panel_server() as (url, requests):
            self.configure(url)
            start = self.cli("plan", "start", self.plan, "build", "--at", AS_OF)
        self.assertEqual(start.returncode, 0, start.stderr)
        self.assertEqual(start.stderr, "")
        self.assertEqual(
            start.stdout,
            "Plan ship: start recorded. "
            f"Use agentpace eta {self.plan} --json for the current remainder.\n",
        )
        self.assertEqual(len(requests), 1)
        path, auth, body = requests[0]
        self.assertEqual(path, "/api/threads/thread-one/panels/agentpace")
        self.assertEqual(auth, "Bearer stub-token")
        self.assertEqual(
            body,
            {
                "kind": "estimate",
                "source": "agentpace",
                "title": "APK estimate",
                "short": "APK ~2:10 PM",
                "placement": {"bar": True, "inbox": True, "order": 10},
                "data": {
                    "startedAt": EARLIEST,
                    "p50At": "2025-01-02T21:10:00Z",
                    "p80At": "2025-01-02T21:10:00Z",
                    "nowPhase": "Android build",
                    "behindS": 180,  # 300 seconds elapsed + 600 seconds remaining - 720 target.
                },
                "html": body["html"],
            },
        )
        saved = json.loads(self.plan.read_text())
        self.assertEqual([event["action"] for event in saved["events"]], ["start"])
        self.assertEqual(saved["forecasts"], [])
        export = Path(body["html"]["path"])
        self.assertEqual(export.parent, self.plan.parent)
        self.assertEqual(export.suffix, ".html")
        html = export.read_text()
        match = SNAPSHOT.search(html)
        self.assertIsNotNone(match)
        assert match is not None
        estimate = json.loads(match[1])
        self.assertEqual((estimate["p50"], estimate["p80"]), (600, 600))
        self.assertEqual(estimate["tasks"][1]["status"], "running")

    def test_each_plan_mutation_refreshes_but_reads_and_repeats_do_not(self):
        # why: Each changed action must refresh the same card, and a read or repeat must be quiet.
        # catches: Hooking only start/done, or publishing every time a plan command runs.
        with panel_server() as (url, requests):
            self.configure(url)
            task = {"id": "build", "type": "machine", "seconds": 120, "basis": "observed"}
            self.assertEqual(self.init([task]).returncode, 0)
            self.assertEqual(len(requests), 1)
            self.assertEqual(requests[0][2]["short"], "APK for thread ~1:57 PM")
            self.assertEqual(requests[0][2]["data"]["startedAt"], EARLIEST)
            self.assertNotIn("nowPhase", requests[0][2]["data"])
            self.assertNotIn("behindS", requests[0][2]["data"])
            ledger = self.root / "ledger"
            ledger.write_text(
                json.dumps({
                    "v": 1,
                    "outcome": "success",
                    "meta": {"task": "ship/suite"},
                    "started_at": EARLIEST,
                    "ended_at": AS_OF,
                }) + "\n"
            )
            actions = [
                (("add", "suite", "--type", "wait", "--seconds", "300", "--basis", "observed"), 2),
                (("note", "build", "--kind", "note", "--text", "Warm build"), 3),
                (("scope", "--add-json", json.dumps({**task, "id": "upload"}),
                  "--reason", "Add an upload"), 4),
                (("sync", "--ledger", ledger), 5),
                (("sync", "--ledger", ledger), 5),
                (("done", "suite"), 5),
                (("scope", "--remove", "build", "--reason", "Replaced"), 6),
                (("done", "upload", "--took", "120"), 7),
                (("deliver",), 7),
                (("deliver",), 7),
                (("show",), 7),
            ]
            for args, expected in actions:
                with self.subTest(action=args[0]):
                    result = self.cli("plan", args[0], self.plan, *args[1:], "--at", AS_OF)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(len(requests), expected)
            self.assertEqual(
                requests[-1],
                ("/api/threads/thread-one/panels/agentpace", "Bearer stub-token", None),
            )

    def test_incomplete_environment_leaves_no_export(self):
        # why: Every variable gates both the export and PUT.
        # catches: Guessing the thread, URL or token when a variable is absent.
        task = {"id": "build", "type": "machine", "seconds": 120, "basis": "observed"}
        self.assertEqual(self.init([task]).returncode, 0)
        with panel_server() as (url, requests):
            self.configure(url)
            for name in ("T3_THREAD_ID", "T3_PANEL_TOKEN", "T3_PANEL_URL"):
                with self.subTest(variable=name):
                    value = self.env.pop(name)
                    result = self.cli(
                        "plan", "note", self.plan, "build", "--kind", "note", "--text", name
                    )
                    self.env[name] = value
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(result.stderr, "")
                    self.assertEqual(list(self.root.rglob("*.html")), [])
                    self.assertEqual(len(requests), 0)
            control = self.cli(
                "plan", "note", self.plan, "build", "--kind", "note", "--text", "linked"
            )
            self.assertEqual(control.returncode, 0, control.stderr)
            self.assertEqual(len(requests), 1)
            self.assertTrue(Path(requests[0][2]["html"]["path"]).is_file())

    def test_record_refreshes_from_the_new_measurement(self):
        # why: A measurement affects the plan only after the timing reaches the indexed store.
        # catches: Refreshing before append/index or discarding the timer's plan path on stop.
        task = {"id": "build", "type": "machine", "what": "build:apk", "host": "local"}
        self.assertEqual(self.init([task], cwd=str(self.root)).returncode, 0)
        timing_file = self.root / "timings.jsonl"
        with panel_server() as (url, requests):
            self.configure(url)
            one_shot = self.cli(
                "record", "--what", "build:apk", "--host", "local", "--took", "120",
                "--plan", self.plan, "--out", timing_file,
            )
            self.assertEqual(one_shot.returncode, 0, one_shot.stderr)
            self.assertEqual(one_shot.stdout, "Recorded build:apk: 120.0s on local.\n")
            self.assertEqual(len(requests), 1)
            start = self.cli(
                "record", "start", "--what", "build:apk", "--host", "local", "--id", "build",
                "--plan", self.plan, "--out", timing_file,
            )
            self.assertEqual(start.returncode, 0, start.stderr)
            self.assertEqual(len(requests), 1)
            pending = self.root / "agentpace" / "machine-pending.json"
            timers = json.loads(pending.read_text())
            timers["build"]["started_at"] -= 300
            pending.write_text(json.dumps(timers))
            stop = self.cli("record", "stop", "--id", "build", "--json")
            self.assertEqual(stop.returncode, 0, stop.stderr)
            self.assertEqual(len(requests), 2)
        snapshot = Path(requests[1][2]["html"]["path"]).read_text()
        match = SNAPSHOT.search(snapshot)
        self.assertIsNotNone(match)
        assert match is not None
        estimate = json.loads(match[1])
        self.assertEqual(estimate["p50"], 120)
        self.assertEqual(estimate["p80"], json.loads(stop.stdout)["seconds"])
        self.assertGreater(requests[1][2]["data"]["p80At"], requests[1][2]["data"]["p50At"])

    def test_refused_put_reports_one_line_and_keeps_the_plan_change(self):
        # why: HTTP refusal must leave the CLI command successful with its mutation saved.
        # catches: Swallowing rejection silently or turning it into a failed plan command.
        task = {"id": "build", "type": "machine", "seconds": 120, "basis": "observed"}
        self.assertEqual(self.init([task]).returncode, 0)
        with panel_server(status=403) as (url, requests):
            self.configure(url)
            result = self.cli("plan", "start", self.plan, "build", "--at", AS_OF, "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["status"], "running")
        self.assertEqual(len(requests), 1)
        self.assertEqual(result.stderr, "agentpace: T3 estimate panel update failed (HTTP 403).\n")
        self.assertEqual(json.loads(self.plan.read_text())["tasks"][0]["status"], "running")

    def test_refused_put_reports_t3_error_code(self):
        # why: A path refusal must identify the T3 rule that blocked the estimate.
        # catches: Reporting only the HTTP status when T3 supplies an error code.
        task = {"id": "build", "type": "machine", "seconds": 120, "basis": "observed"}
        with panel_server(status=422, error=b'{"code":"panel.html-path"}') as (url, requests):
            self.configure(url)
            result = self.init([task])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(requests), 1)
        self.assertEqual(
            result.stderr, "agentpace: T3 estimate panel update failed (HTTP 422 panel.html-path).\n"
        )

    def test_worker_starts_when_agentpace_is_only_on_the_launchers_sys_path(self):
        # why: Packaged installs (Nix wrappers) put agentpace on sys.path in the launcher, not in PYTHONPATH.
        # catches: Starting the worker with `python -m` and an environment that cannot import agentpace.
        task = {"id": "build", "type": "machine", "seconds": 120, "basis": "observed"}
        self.assertEqual(self.init([task]).returncode, 0)
        source = self.env.pop("PYTHONPATH")
        launcher = (
            "import sys; sys.path.insert(0, sys.argv.pop(1)); "
            "from agentpace.cli import main; sys.argv[0] = 'agentpace'; sys.exit(main())"
        )
        with panel_server() as (url, requests):
            self.configure(url)
            result = subprocess.run(
                [sys.executable, "-c", launcher, source, "plan", "start", self.plan, "build", "--at", AS_OF],
                cwd=self.root,
                env=self.env,
                capture_output=True,
                text=True,
                timeout=10,
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertEqual(len(requests), 1)

    def test_redirect_does_not_forward_the_thread_token(self):
        # why: T3 grants the credential to its own endpoint, even when it returns a redirect.
        # catches: Following a redirect with the Authorization header attached.
        task = {"id": "build", "type": "machine", "seconds": 120, "basis": "observed"}
        self.assertEqual(self.init([task]).returncode, 0)
        with (
            panel_server() as (other, redirected),
            panel_server(status=307, headers=[("Location", f"{other}/redirect")]) as first,
        ):
            url, requests = first
            self.configure(url)
            result = self.cli("plan", "start", self.plan, "build", "--at", AS_OF)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(requests), 1)
        self.assertEqual(redirected, [])
        self.assertEqual(result.stderr, "agentpace: T3 estimate panel update failed (HTTP 307).\n")

    def test_identical_panel_skips_put_and_preserves_file(self):
        # why: A repeat estimate leaves the registered file and server's updated time intact.
        # catches: Comparing command inputs, or rewriting the registered inode on a duplicate.
        task = {"id": "build", "type": "machine", "seconds": 120, "basis": "observed"}
        with panel_server() as (url, requests):
            self.configure(url)
            self.assertEqual(self.init([task]).returncode, 0)
            self.assertEqual(len(requests), 1)
            export = Path(requests[0][2]["html"]["path"])
            inode = export.stat().st_ino
            repeat = self.cli("plan", "scope", self.plan, "--reason", "Replayed", "--at", EARLIEST)
            self.assertEqual(repeat.returncode, 0, repeat.stderr)
            self.assertEqual(len(requests), 1)
            self.assertEqual(export.stat().st_ino, inode)

    def test_renamed_file_with_unchanged_body_is_sent_once_more(self):
        # why: T3 pins the HTML file's inode at PUT and answers 404 once it changes.
        # catches: Keying the skip on the body alone, which leaves a renamed file unregistered.
        task = {"id": "build", "type": "machine", "seconds": 120, "basis": "observed"}
        with panel_server() as (url, requests):
            self.configure(url)
            self.assertEqual(self.init([task]).returncode, 0)
            self.assertEqual(len(requests), 1)
            export = Path(requests[0][2]["html"]["path"])
            replacement = export.with_name("replacement.tmp")
            replacement.write_bytes(export.read_bytes())
            before = export.stat().st_ino
            replacement.replace(export)
            self.assertNotEqual(export.stat().st_ino, before)
            for expected in (2, 2):
                repeat = self.cli("plan", "scope", self.plan, "--reason", "Replayed", "--at", EARLIEST)
                self.assertEqual(repeat.returncode, 0, repeat.stderr)
                self.assertEqual(len(requests), expected)
            self.assertEqual(requests[1][2], requests[0][2])

    def test_ahead_panel_uses_utf16_limits(self):
        # why: The T3 decoder counts UTF-16 units and expects signed schedule variance.
        # catches: Counting emoji as one unit or reporting only late estimates.
        phase = "a" * 37 + "⏱😀"
        task = {
            "id": "build", "name": phase, "type": "machine", "seconds": 120, "basis": "observed",
        }
        with panel_server() as (url, requests):
            self.assertEqual(self.init([task], target_s=600, short_name=phase).returncode, 0)
            self.configure(url)
            start = self.cli("plan", "start", self.plan, "build", "--at", EARLIEST)
            self.assertEqual(start.returncode, 0, start.stderr)
            self.assertEqual(len(requests), 1)
            self.assertEqual(requests[-1][2]["data"]["nowPhase"], phase)  # 40 units.
            add = self.cli(
                "plan", "add", self.plan, "verify", "--at", EARLIEST,
                "--task-json", json.dumps({**task, "id": "verify", "name": phase + "b"}),
            )
            self.assertEqual(add.returncode, 0, add.stderr)
            done = self.cli("plan", "done", self.plan, "build", "--at", EARLIEST)
            self.assertEqual(done.returncode, 0, done.stderr)
            start = self.cli("plan", "start", self.plan, "verify", "--at", EARLIEST)
            self.assertEqual(start.returncode, 0, start.stderr)
        self.assertEqual(requests[-1][2]["data"]["nowPhase"], "a" * 37 + "⏱…")
        self.assertEqual(requests[-1][2]["data"]["behindS"], -480)
        self.assertEqual(requests[-1][2]["short"], "a" * 37 + "⏱…")
        self.assertEqual(requests[-1][2]["title"], "a" * 37 + "⏱…")

    def test_cross_project_plan_exports_under_session_research(self):
        # why: T3 authorizes the session project and its research sibling.
        # catches: Using the plan's project or XDG state for a cross-project export.
        self.cwd = self.root / "session project"
        self.cwd.mkdir()
        self.git(self.cwd, "init", "-q")
        other_repo = self.root / "other-project"
        other_repo.mkdir()
        self.git(other_repo, "init", "-q")
        self.plan = self.root / "other-project.research" / "plans" / "ship.json"
        task = {"id": "build", "type": "machine", "seconds": 120, "basis": "observed"}
        with panel_server(project=self.cwd) as (url, requests):
            self.configure(url)
            result = self.init([task], cwd=str(other_repo))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertEqual(len(requests), 1)
        export = Path(requests[0][2]["html"]["path"])
        self.assertEqual(export.parent, self.root / "session project.research" / "agentpace")
        self.assertTrue(export.is_file())

    def test_linked_worktree_uses_main_checkout_research(self):
        # why: T3 is bound to the main project even when the CLI runs in a linked worktree.
        # catches: Using the linked worktree's own checkout root or the process subdirectory.
        project = self.root / "project"
        project.mkdir()
        worktree = self.root / "project.worktrees" / "topic"
        self.git(project, "init", "-q")
        self.git(project, "commit", "-qm", "base", "--allow-empty")
        self.git(project, "worktree", "add", "-q", "--detach", worktree)
        self.cwd = worktree / "nested"
        self.cwd.mkdir()
        research_exports = self.root / "project.research" / "agentpace"
        research_exports.mkdir(parents=True)
        task = {"id": "build", "type": "machine", "seconds": 120, "basis": "observed"}
        with panel_server(project=project, worktree=worktree) as (url, requests):
            self.configure(url)
            result = self.init([task], cwd=str(worktree))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertEqual(len(requests), 1)
        export = Path(requests[0][2]["html"]["path"])
        self.assertEqual(export.parent, research_exports)
        self.assertTrue(export.is_file())

    def test_blocked_research_directory_uses_checkout(self):
        # why: A blocked research directory still leaves a T3-approved place for the HTML.
        # catches: Abandoning the export when the research directory cannot be created.
        self.cwd = self.root / "project"
        self.cwd.mkdir()
        self.git(self.cwd, "init", "-q")
        (self.root / "project.research").touch()
        task = {"id": "build", "type": "machine", "seconds": 120, "basis": "observed"}
        with panel_server(project=self.cwd) as (url, requests):
            self.configure(url)
            result = self.init([task])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertEqual(len(requests), 1)
        export = Path(requests[0][2]["html"]["path"])
        self.assertEqual(export.parent, self.cwd / ".agentpace")
        self.assertTrue(export.is_file())

    def test_no_git_preserves_xdg_state_for_plan_outside_workspace(self):
        # why: Outside Git, the existing fallback keeps external plan exports in XDG state.
        # catches: Exporting into the current directory when Git has no checkout.
        workspace = self.root / "project"
        workspace.mkdir()
        task = {"id": "build", "type": "machine", "seconds": 120, "basis": "observed"}
        with panel_server(project=self.root / "state") as (url, requests):
            self.configure(url)
            result = self.init([task], cwd=str(workspace))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertEqual(len(requests), 1)
        export = Path(requests[0][2]["html"]["path"])
        self.assertEqual(export.parent, self.root / "state" / "agentpace" / "panels")
        self.assertTrue(export.is_file())

    def test_rate_limited_put_backs_off_then_retries(self):
        # why: A rate limit must not drop an update or immediately repeat the request.
        # catches: Treating 429 as a permanent failure or retrying without a delay.
        from time import monotonic

        attempts = []

        def status():
            attempts.append(monotonic())
            return 429 if len(attempts) == 1 else 204

        task = {"id": "build", "type": "machine", "seconds": 120, "basis": "observed"}
        with panel_server(status=status) as (url, requests):
            self.configure(url)
            result = self.init([task])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertEqual(len(requests), 2)
        self.assertEqual(requests[0], requests[1])
        self.assertGreaterEqual(attempts[1] - attempts[0], 0.99)

    def test_silent_server_times_out_without_losing_the_change(self):
        # why: A stalled server cannot keep a completed CLI mutation waiting indefinitely.
        # catches: Omitting the network timeout or losing the saved plan on timeout.
        task = {"id": "build", "type": "machine", "seconds": 120, "basis": "observed"}
        self.assertEqual(self.init([task]).returncode, 0)
        received = Event()
        with panel_server(respond=Event(), received=received) as (url, requests):
            self.configure(url)
            args = ["plan", "start", str(self.plan), "build", "--at", AS_OF, "--json"]
            # Only the worker holds stderr open after the CLI process exits.
            with subprocess.Popen(
                [sys.executable, "-m", "agentpace", *args],
                cwd=self.root,
                env=self.env,
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            ) as process:
                # Interpreter startup dominates this wait and takes ~3 s under ARM emulation.
                self.assertTrue(received.wait(15), "the stub did not receive the PUT")
                # Below the worker's 2 s timeout, so a CLI that blocks on the PUT still fails.
                self.assertEqual(process.wait(timeout=1.5), 0)
                output, error = process.communicate(timeout=3)
        self.assertEqual(len(requests), 1)
        self.assertEqual(json.loads(output)["status"], "running")
        self.assertEqual(error, "agentpace: T3 estimate panel update timed out.\n")


if __name__ == "__main__":
    unittest.main()
