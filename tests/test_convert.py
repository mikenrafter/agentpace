import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from agentpace import cli, estimate

MARKER = "PLANTED-MARKER-5d1e"


def task(task_id, status="pending", dependencies=(), subtasks=()):
    """A task-master task, its text fields carrying the marker."""
    return {
        "id": task_id,
        "title": f"title {MARKER}",
        "description": f"description {MARKER}",
        "details": f"details {MARKER}",
        "testStrategy": f"test {MARKER}",
        "status": status,
        "dependencies": list(dependencies),
        "priority": "high",
        "subtasks": list(subtasks),
    }


SUBTASK = {"id": 1, "title": f"subtask {MARKER}", "status": "pending", "dependencies": []}


def tagged(tasks, tag="master"):
    return {tag: {"tasks": tasks, "metadata": {"description": f"tag {MARKER}"}}}


# Task 1 done, 6 cancelled; 2 and 3 hang on 1, 5 on 2, 3 and 6; 2 holds a subtask list.
SAMPLE = [
    task(1, "done"),
    task(2, dependencies=[1], subtasks=[SUBTASK]),
    task(3, "in-progress", dependencies=[1]),
    task(4, "review", dependencies=[2]),
    task(5, "deferred", dependencies=[2, 3, 6]),
    task(6, "cancelled", subtasks=[SUBTASK]),
]


class Convert(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.home = self.root / "home"
        self.home.mkdir()
        self.work = self.root / "work"
        self.work.mkdir()

    def convert(self, document, *options):
        path = self.work / "tasks.json"
        path.write_text(json.dumps(document), encoding="utf-8")
        out, err = io.StringIO(), io.StringIO()
        with (
            mock.patch.dict(os.environ, {"AGENTPACE_HOME": str(self.home)}),
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(err),
        ):
            code = cli.main(["convert", "task-master", str(path), *options])
        self.assertNotIn(MARKER, out.getvalue())
        self.assertNotIn(MARKER, err.getvalue())
        return code, out.getvalue(), err.getvalue()

    def refused(self, document, *options):
        code, out, err = self.convert(document, *options)
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertTrue(err.startswith("agentpace: "), err)
        self.assertEqual(len(err.splitlines()), 1, err)
        return err

    def test_a_tagged_file_becomes_a_plan_estimate_reads(self):
        code, out, err = self.convert(
            tagged(SAMPLE), "--kind", "feature", "--kind-map", "4=review", "--agent-cap", "2"
        )
        self.assertEqual(code, 0)
        plan = json.loads(out)
        self.assertEqual(
            plan,
            {
                "agent_cap": 2,
                "tasks": [
                    {"id": "2", "kind": "feature"},
                    {"id": "3", "kind": "feature"},
                    {"id": "4", "kind": "review", "depends_on": ["2"]},
                    {"id": "5", "kind": "feature", "depends_on": ["2", "3"]},
                ],
            },
        )
        tasks, cap = estimate.tasks_from_json(plan)
        self.assertEqual(cap, 2)
        self.assertEqual([t.id for t in estimate.topological_order(tasks)], ["2", "3", "4", "5"])
        self.assertEqual(
            err, "left out 2 tasks marked done or cancelled; 1 subtask list was not read\n"
        )

    def test_the_output_is_stable_in_key_order_and_file_order(self):
        tasks = [task(9), task(3, dependencies=[9]), task(7)]
        _, first, _ = self.convert(
            tagged(tasks), "--kind", "bugfix", "--model", "m", "--agent-cap", "4"
        )
        _, second, _ = self.convert(
            tagged(tasks), "--kind", "bugfix", "--model", "m", "--agent-cap", "4"
        )
        self.assertEqual(first, second)
        plan = json.loads(first)
        self.assertEqual(list(plan), ["agent_cap", "model", "tasks"])
        self.assertEqual([t["id"] for t in plan["tasks"]], ["9", "3", "7"])
        self.assertEqual(list(plan["tasks"][1]), ["id", "kind", "depends_on"])

    def test_model_and_cap_are_left_out_unless_given(self):
        _, out, _ = self.convert(tagged([task(1)]), "--kind", "tests")
        self.assertEqual(json.loads(out), {"tasks": [{"id": "1", "kind": "tests"}]})

    def test_the_untagged_layout_is_read_as_master(self):
        document = {"tasks": [task("1"), task("2", dependencies=[1])], "metadata": {}}
        code, out, err = self.convert(document, "--kind", "feature")
        self.assertEqual(code, 0)
        self.assertEqual(
            json.loads(out)["tasks"],
            [{"id": "1", "kind": "feature"}, {"id": "2", "kind": "feature", "depends_on": ["1"]}],
        )
        self.assertEqual(
            err, "left out 0 tasks marked done or cancelled; 0 subtask lists were not read\n"
        )

    def test_another_tag_in_the_untagged_layout_is_refused(self):
        err = self.refused({"tasks": [task(1)]}, "--kind", "feature", "--tag", "feature-x")
        self.assertIn("no tags", err)

    def test_tag_chooses_the_list(self):
        document = {**tagged([task(1)]), **tagged([task(8), task(9)], tag="feature-x")}
        _, out, _ = self.convert(document, "--kind", "feature", "--tag", "feature-x")
        self.assertEqual([t["id"] for t in json.loads(out)["tasks"]], ["8", "9"])

    def test_a_missing_tag_is_refused(self):
        err = self.refused(tagged([task(1)], tag="feature-x"), "--kind", "feature")
        self.assertEqual(err, "agentpace: no tag by that name in the file\n")
        self.refused(tagged([task(1)]), "--kind", "feature", "--tag", "nope")

    def test_a_tag_is_never_echoed(self):
        for document in (tagged([task(1)]), {"tasks": [task(1)]}):
            with self.subTest(layout=list(document)):
                err = self.refused(document, "--kind", "feature", "--tag", "a\nb TAG-ECHO")
                self.assertNotIn("TAG-ECHO", err)

    def test_a_link_to_no_task_is_refused_by_count(self):
        err = self.refused(tagged([task(1, dependencies=[41, 42])]), "--kind", "feature")
        self.assertIn("2 dependency links name no top-level task", err)
        self.assertNotIn("41", err)

    def test_a_link_to_a_subtask_is_refused(self):
        err = self.refused(tagged([task(1), task(2, dependencies=["1.1"])]), "--kind", "feature")
        self.assertIn("1 dependency link names no top-level task", err)

    def test_string_and_integer_ids_meet(self):
        _, out, _ = self.convert(tagged([task("1"), task(2, dependencies=[1])]), "--kind", "docs")
        self.assertEqual(json.loads(out)["tasks"][1]["depends_on"], ["1"])

    def test_a_missing_or_null_dependency_list_is_empty(self):
        bare = {"id": 1, "title": MARKER}
        _, out, _ = self.convert(
            tagged([bare, {**task(2), "dependencies": None}]), "--kind", "docs"
        )
        self.assertEqual(
            json.loads(out)["tasks"], [{"id": "1", "kind": "docs"}, {"id": "2", "kind": "docs"}]
        )

    def test_a_repeated_id_is_refused(self):
        err = self.refused(tagged([task(1), task("1")]), "--kind", "feature")
        self.assertIn("1 task id repeats", err)

    def test_a_cycle_is_refused(self):
        err = self.refused(
            tagged([task(1, dependencies=[2]), task(2, dependencies=[1])]), "--kind", "feature"
        )
        self.assertIn("cycle", err)

    def test_nothing_left_is_refused(self):
        err = self.refused(tagged([task(1, "done"), task(2, "cancelled")]), "--kind", "feature")
        self.assertIn("every task is marked done or cancelled", err)

    def test_an_empty_list_is_refused_as_empty(self):
        for document in (tagged([]), {"tasks": []}):
            with self.subTest(layout=list(document)):
                err = self.refused(document, "--kind", "feature")
                self.assertEqual(err, "agentpace: the task list is empty: no task to estimate\n")

    def test_a_dead_link_on_a_task_left_out_is_not_checked(self):
        tasks = [task(1, "done", dependencies=[99]), task(2, "cancelled", dependencies=["7.1"])]
        code, out, _ = self.convert(
            tagged([*tasks, task(3, dependencies=[1, 2])]), "--kind", "docs"
        )
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["tasks"], [{"id": "3", "kind": "docs"}])
        err = self.refused(tagged([*tasks, task(3, dependencies=[98])]), "--kind", "feature")
        self.assertIn("1 dependency link names no top-level task", err)

    def test_bad_fields_are_refused_by_position(self):
        for broken in (
            {"title": MARKER},
            {**task(1), "id": True},
            {**task(1), "dependencies": "2"},
            {**task(1), "status": 3},
        ):
            with self.subTest(broken=broken):
                err = self.refused(tagged([task(5), broken]), "--kind", "feature")
                self.assertIn("task #2", err)

    def test_files_that_are_not_task_master_files_are_refused(self):
        for document in ([], {"master": []}, {"master": {"tasks": {}}}):
            with self.subTest(document=document):
                self.refused(document, "--kind", "feature")
        path = self.work / "bad.json"
        path.write_text(f"{{{MARKER}", encoding="utf-8")
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            code = cli.main(["convert", "task-master", str(path), "--kind", "feature"])
        self.assertEqual((code, err.getvalue()), (2, "agentpace: the file is not valid JSON\n"))

    def test_a_file_saved_by_windows_powershell_is_read(self):
        path = self.work / "saved.json"
        for encoding in ("utf-8-sig", "utf-16"):
            with self.subTest(encoding=encoding):
                path.write_bytes(json.dumps(tagged([task(1)])).encode(encoding))
                out = io.StringIO()
                with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(out):
                    code = cli.main(["convert", "task-master", str(path), "--kind", "feature"])
                self.assertEqual((code, len(json.loads(out.getvalue())["tasks"])), (0, 1))

    def test_a_file_nested_past_the_recursion_limit_is_refused(self):
        path = self.work / "deep.json"
        path.write_text("[" * 100000 + "]" * 100000, encoding="utf-8")

        def refusal():
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stderr(err), contextlib.redirect_stdout(out):
                code = cli.main(["convert", "task-master", str(path), "--kind", "feature"])
            self.assertEqual((code, out.getvalue()), (2, ""))
            return err.getvalue()

        too_deep = "agentpace: the file is not valid JSON\n"
        # How deep a file Python reads depends on the interpreter and the stack it has. Where this
        # one parses, as on Python 3.14 on Linux, it is refused for what it holds: a list.
        self.assertIn(refusal(), (too_deep, "agentpace: a task-master file is a JSON object\n"))
        # Where the parser gives up, on every interpreter. This patches every `json.loads`; the
        # call above has already read the schema, which is cached.
        with mock.patch("json.loads", side_effect=RecursionError):
            self.assertEqual(refusal(), too_deep)

    def test_kind_is_required_and_never_guessed(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as stop:
            cli.main(["convert", "task-master", "tasks.json"])
        self.assertEqual(stop.exception.code, 2)
        self.assertIn("--kind", err.getvalue())
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            cli.main(["convert", "task-master", "tasks.json", "--kind", "chore"])

    def test_kind_map_is_checked(self):
        self.refused(tagged([task(1)]), "--kind", "feature", "--kind-map", "1=chore")
        self.refused(tagged([task(1)]), "--kind", "feature", "--kind-map", "1")
        err = self.refused(tagged([task(1)]), "--kind", "feature", "--kind-map", "7=docs")
        self.assertIn("--kind-map names 1 id with no task", err)
        # A map for a task left out is accepted and changes nothing.
        code, _, _ = self.convert(
            tagged([task(1, "done"), task(2)]), "--kind", "feature", "--kind-map", "1=docs"
        )
        self.assertEqual(code, 0)

    def test_agent_cap_below_one_is_refused(self):
        self.refused(tagged([task(1)]), "--kind", "feature", "--agent-cap", "0")

    def test_nothing_is_written(self):
        self.convert(tagged(SAMPLE), "--kind", "feature")  # writes the input file
        before = {path: path.stat().st_mtime_ns for path in self.root.rglob("*")}
        code, _, _ = self.convert(tagged(SAMPLE), "--kind", "feature")
        self.assertEqual(code, 0)
        after = {path: path.stat().st_mtime_ns for path in self.root.rglob("*")}
        self.assertEqual(sorted(after), sorted(before))
        self.assertEqual(list(self.home.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
