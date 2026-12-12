"""Turn another tool's task file into an agentpace plan. One reader: task-master's tasks.json.

`estimate` still reads one plan format; this prints that format and writes nothing. From each
task only `id`, `dependencies` and `status` are read, and `subtasks` is only counted: titles,
descriptions, details and every other field stay unread, so no message can quote them. A refusal
names a task by its position and a problem by a count, never by the file's text.

task-master keeps tasks in one of two layouts, and both are read. The tagged one is an object
keyed by tag name, each tag holding a `tasks` list (`master` by default). The older untagged one
holds a top-level `tasks` list, next to an optional `metadata`, which task-master reads as the
`master` tag; `--tag` chooses among tags only in the tagged layout.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from agentpace import estimate, render, schema

DEFAULT_TAG = "master"
# The statuses whose tasks are left out, with every link to them: finished, or never to be done.
LEFT_OUT = ("done", "cancelled")
# Top-level keys of the untagged layout. Any other key makes the file tagged, as in task-master.
UNTAGGED_KEYS = frozenset({"tasks", "metadata"})


@dataclass(frozen=True)
class Conversion:
    plan: dict[str, Any]
    left_out: int  # tasks marked done or cancelled
    subtask_lists: int  # non-empty subtask lists on the tasks kept, none of them read

    def summary(self) -> str:
        """The stderr line. Counts only."""
        lists = self.subtask_lists
        return (
            f"left out {render.count(self.left_out, 'task')} marked done or cancelled; "
            f"{render.count(lists, 'subtask list')} {'was' if lists == 1 else 'were'} not read"
        )


def kind_map(pairs: Sequence[str]) -> dict[str, str]:
    """`--kind-map ID=KIND` pairs. The kind must be one `estimate` accepts."""
    allowed = schema.enum("task_kind")
    mapping: dict[str, str] = {}
    for pair in pairs:
        task_id, separator, kind = pair.partition("=")
        if not separator or not task_id or kind not in allowed:
            raise ValueError(f"--kind-map expects ID=KIND, with KIND one of {allowed}")
        mapping[task_id] = kind
    return mapping


def _is_id(value: Any) -> bool:
    return (isinstance(value, int) and not isinstance(value, bool)) or (
        isinstance(value, str) and value != ""
    )


def _task_list(document: Any, tag: str) -> list[Any]:
    """The tasks of one tag, from either layout."""
    if not isinstance(document, dict):
        raise ValueError("a task-master file is a JSON object")
    if isinstance(document.get("tasks"), list) and set(document) <= UNTAGGED_KEYS:
        if tag != DEFAULT_TAG:
            raise ValueError(
                f"the file has no tags, so it holds only the {DEFAULT_TAG} tasks; "
                "leave out --tag to convert them"
            )
        tasks: list[Any] = document["tasks"]
        return tasks
    # The tag is never echoed: it is free text, and a refusal is one line.
    if tag not in document:
        raise ValueError("no tag by that name in the file")
    held = document[tag]
    if not isinstance(held, dict) or not isinstance(held.get("tasks"), list):
        raise ValueError("that tag holds no tasks list")
    tagged: list[Any] = held["tasks"]
    return tagged


def task_master(
    document: Any,
    kind: str,
    kinds: Mapping[str, str],
    model: str | None = None,
    agent_cap: int | None = None,
    tag: str = DEFAULT_TAG,
) -> Conversion:
    """An agentpace plan from a parsed tasks.json, tasks in file order.

    A link to a task left out is dropped with it. A link from a task kept to an id that is no
    top-level task in the list, such as a subtask's dotted id or a deleted task, is refused:
    dropping it would shorten the critical path unseen, and keeping it would make a plan
    `estimate` refuses. A task left out never enters the plan, so its links are not checked."""
    if kind not in schema.enum("task_kind"):
        raise ValueError(f"--kind must be one of {schema.enum('task_kind')}")
    if agent_cap is not None and agent_cap < 1:
        raise ValueError("--agent-cap must be at least 1")
    items = _task_list(document, tag)
    if not items:
        raise ValueError("the task list is empty: no task to estimate")
    read: list[tuple[str, list[str], bool, bool]] = []
    for position, item in enumerate(items):
        where = f"task #{position + 1}"
        if not isinstance(item, dict) or not _is_id(item.get("id")):
            raise ValueError(f"{where}: needs an id, an integer or a string")
        links = item.get("dependencies")
        links = [] if links is None else links  # task-master reads a missing list as empty
        if not isinstance(links, list) or not all(_is_id(link) for link in links):
            raise ValueError(f"{where}: dependencies must be a list of task ids")
        status = item.get("status")
        if status is not None and not isinstance(status, str):
            raise ValueError(f"{where}: status must be a string")
        subtasks = item.get("subtasks")
        has_subtasks = isinstance(subtasks, list) and len(subtasks) > 0
        read.append(
            (str(item["id"]), [str(link) for link in links], status in LEFT_OUT, has_subtasks)
        )
    ids = [task_id for task_id, _, _, _ in read]
    repeated = len(ids) - len(set(ids))
    if repeated:
        raise ValueError(
            f"{render.count(repeated, 'task id')} {'repeats' if repeated == 1 else 'repeat'} "
            "an earlier one; task ids must be unique"
        )
    unknown_ids = sorted(set(kinds) - set(ids))
    if unknown_ids:
        raise ValueError(f"--kind-map names {render.count(len(unknown_ids), 'id')} with no task")
    left_out = {task_id for task_id, _, finished, _ in read if finished}
    known = set(ids)
    unknown = sum(
        link not in known for _, links, finished, _ in read if not finished for link in links
    )
    if unknown:
        raise ValueError(
            f"{render.count(unknown, 'dependency link')} {'names' if unknown == 1 else 'name'} "
            "no top-level task in this list, "
            "such as a subtask or a deleted task; a plan holds top-level tasks only"
        )
    tasks: list[dict[str, Any]] = []
    subtask_lists = 0
    for task_id, links, finished, has_subtasks in read:
        if finished:
            continue
        subtask_lists += has_subtasks
        task: dict[str, Any] = {"id": task_id, "kind": kinds.get(task_id, kind)}
        kept = [link for link in dict.fromkeys(links) if link not in left_out]
        if kept:
            task["depends_on"] = kept
        tasks.append(task)
    if not tasks:
        raise ValueError("every task is marked done or cancelled: no task is left to estimate")
    plan: dict[str, Any] = {}
    if agent_cap is not None:
        plan["agent_cap"] = agent_cap
    if model is not None:
        plan["model"] = model
    plan["tasks"] = tasks
    # The plan `estimate` would read: its own checks, the task graph included.
    estimate.topological_order(estimate.tasks_from_json(plan)[0])
    return Conversion(plan=plan, left_out=len(left_out), subtask_lists=subtask_lists)
