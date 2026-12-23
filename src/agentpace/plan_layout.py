"""Presentation hierarchy; normalize copies inputs and resolves track dependencies.

The normalized task dependencies are consumed by the same scheduler as the CLI.
Missing hierarchy on old plans becomes one deliverable, track and midpoint.
"""

from __future__ import annotations

import copy
import math


def _index(rows, label):
    if not isinstance(rows, list):
        raise ValueError(f"{label} entries must be a list")
    result = {}
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("id"), str) or not row["id"].strip():
            raise ValueError(f"{label} needs a nonempty id")
        if row["id"] in result:
            raise ValueError(f"duplicate {label} id: {row['id']}")
        result[row["id"]] = row
    return result


def normalize(plan):
    """Return a validated copy, adding presentation defaults and dependency edges."""
    if not isinstance(plan, dict) or not isinstance(plan.get("tasks"), list):
        raise ValueError("plan needs a tasks list")
    p = copy.deepcopy(plan)
    p.setdefault(
        "deliverables",
        [
            dict(
                id="default",
                name=p.get("deliverable", p.get("id", "Deliverable")),
                done_when=p.get("done_when", "All planned tasks complete"),
            )
        ],
    )
    ds = _index(p["deliverables"], "deliverable")
    if not ds:
        raise ValueError("plan needs at least one deliverable")
    for d in ds.values():
        d.setdefault("name", d["id"])
        d.setdefault("done_when", "All planned tasks complete")
        d.setdefault("workq", [])
        if not isinstance(d["workq"], list) or any(
            not isinstance(n, int) or isinstance(n, bool) or n < 1 for n in d["workq"]
        ):
            raise ValueError("deliverable workq must contain positive item numbers")
        if not isinstance(d.get("scope", {}), dict):
            raise ValueError("scope must contain add and trim objects")
        for options in d.get("scope", {}).values():
            if not isinstance(options, dict):
                raise ValueError("scope options must be objects")
            for option in options.values():
                if not isinstance(option, dict):
                    raise ValueError("scope option must be an object")
                factor = option.get("factor")
                if (
                    not isinstance(factor, (float, int))
                    or isinstance(factor, bool)
                    or not math.isfinite(factor)
                    or factor <= 0
                ):
                    raise ValueError("scope factor must be finite and positive")
                if not isinstance(option.get("wording"), str) or not option["wording"].strip():
                    raise ValueError("scope option needs wording")
    p.setdefault("tracks", [dict(id="default", name="Work", deliverable=next(iter(ds)))])
    ts = _index(p["tracks"], "track")
    for t in ts.values():
        if t.get("deliverable") not in ds:
            raise ValueError(f"unknown deliverable for track {t['id']}")
        t.setdefault("name", t["id"])
        if not isinstance(t.get("after", []), list) or any(a not in ts for a in t.get("after", [])):
            raise ValueError("track after needs known track ids")
    p.setdefault("midpoints", [])
    ms = _index(p["midpoints"], "midpoint")
    for m in ms.values():
        if m.get("track") not in ts:
            raise ValueError("midpoint needs a known track")
        m.setdefault("name", m["id"])
        link = m.get("workq")
        if link is not None and (
            not isinstance(link, dict) or link.get("relation") not in ("closes", "needs", "done")
        ):
            raise ValueError("midpoint workq relation must be closes, needs or done")
    for t in ts.values():
        if not any(m["track"] == t["id"] for m in ms.values()):
            key = "endpoint-" + t["id"]
            ms[key] = dict(id=key, name=t["name"], track=t["id"], endpoint=True)
    p["midpoints"] = list(ms.values())
    ids = _index(p.get("tasks", []), "task")
    for task in ids.values():
        task.setdefault("track", next(iter(ts), None))
    for task in ids.values():
        if task["track"] not in ts:
            raise ValueError(f"unknown track for task {task['id']}")
        choices = [m for m in ms.values() if m["track"] == task["track"]]
        task.setdefault("midpoint", choices[0]["id"])
        if task["midpoint"] not in ms or ms[task["midpoint"]]["track"] != task["track"]:
            raise ValueError(f"unknown or cross-track midpoint for task {task['id']}")
        task.setdefault("desc", task.get("name", task.get("label", task["id"])))
        task.setdefault("role", task.get("kind", task.get("type", "implementation")))
        for field in ("desc", "role"):
            if not isinstance(task[field], str) or not task[field].strip():
                raise ValueError(f"task {field} must be nonempty text")
        dependencies = list(task.get("depends_on", []))
        prior_tracks = set()
        pending = list(ts[task["track"]].get("after", []))
        while pending:
            prior = pending.pop()
            if prior not in prior_tracks:
                prior_tracks.add(prior)
                pending.extend(ts[prior].get("after", []))
        for prior in prior_tracks:
            dependencies.extend(k["id"] for k in ids.values() if k.get("track") == prior)
        task["depends_on"] = list(dict.fromkeys(dependencies))

    # Track cycles, including empty tracks, are invalid even without task edges.
    def visit(key, active, done):
        if key in active:
            raise ValueError("cycle in track dependencies")
        if key in done:
            return
        for prior in ts[key].get("after", []):
            visit(prior, active | {key}, done)
        done.add(key)

    done = set()
    for key in ts:
        visit(key, set(), done)
    from agentpace.deliverable import ordered

    if p.get("tasks"):
        ordered(p["tasks"])
    return p


def set_entry(path, section, entry, now, config=None, workq_session=None):
    """Upsert one hierarchy entry atomically; invalid edits leave the plan untouched."""
    from agentpace import plan_state

    if (
        not isinstance(entry, dict)
        or not isinstance(entry.get("id"), str)
        or not entry["id"].strip()
    ):
        raise ValueError('entry needs id; use --entry-json with a nonempty "id" field')
    with plan_state.transaction(path) as plan:
        rows = plan.setdefault(section, [])
        previous = next((r for r in rows if r["id"] == entry["id"]), None)
        if previous:
            previous.update(entry)
        else:
            rows.append(entry)
        normalize(plan)
        if workq_session:
            plan["workq_session"] = workq_session
        cache_workq(plan)
        if section == "tasks":
            from agentpace import task_limits

            task_limits.admit(next(t for t in rows if t["id"] == entry["id"]), config or {})
        plan.setdefault("events", []).append(dict(action=section, at=now, id=entry["id"]))
    return entry


def referenced_workq(plan):
    """Numbers explicitly linked by deliverables and midpoints."""
    return {n for d in plan.get("deliverables", []) for n in d.get("workq", [])} | {
        m["workq"]["number"] for m in plan.get("midpoints", []) if m.get("workq")
    }


def cache_workq(plan):
    """Keep linked prose with its plan so background exporters can read it offline."""
    import os

    from agentpace import local_runs

    linked = referenced_workq(plan)
    if not linked:
        return
    session = (
        plan.get("workq_session")
        or os.environ.get("CLAUDE_CODE_SESSION_ID")
        or os.environ.get("WORKQ_SESSION")
    )
    if session:
        plan["workq_session"] = session
    texts = local_runs.workq_text(plan.get("cwd", "."), session)
    cache = plan.setdefault("workq_cache", {})
    cache.update({str(n): texts[n] for n in linked if texts and texts.get(n)})
