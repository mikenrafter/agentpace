"""Scheduler projections shared by panel rendering and its option deltas."""

from __future__ import annotations

import shutil
import subprocess

from agentpace import deliverable, local_runs, plan_layout

GLOBAL = [
    dict(
        k="cap",
        label="Agents at once",
        act="what-if",
        opts=[["1", "1", 1], ["2", "2", 2], ["3", "3", 3]],
        def_="1",
    ),
    dict(
        k="boxes",
        label="Extra machines",
        act="yes",
        opts=[
            ["none", "local qex only", 1],
            ["remote", "+ a remote sandbox", 0.6],
            ["two", "+ 2 sandboxes", 0.45],
        ],
        def_="none",
    ),
    dict(
        k="owner",
        label="Your replies",
        act="you",
        opts=[
            ["fast", "within 10 min", 1 / 3],
            ["plan", "within 30 min (plan)", 1],
            ["slow", "within 1 h", 2],
        ],
        def_="plan",
    ),
    dict(
        k="host",
        label="Machine load",
        act="what-if",
        opts=[["quiet", "quiet", 0.7], ["normal", "normal", 1], ["busy", "busy", 1.6]],
        def_="normal",
    ),
    dict(
        k="policy",
        label="Commit policy",
        act="yes",
        opts=[
            ["plan", "as planned", None],
            ["aggr", "aggressive P30", 0.3],
            ["bal", "balanced P40", 0.4],
            ["safe", "conservative P50", 0.5],
        ],
        def_="plan",
    ),
    dict(
        k="tail",
        label="Running-task tails",
        act="yes",
        opts=[["cap", "capped at 2 h", 7200], ["short", "re-forecast at 1 h", 3600]],
        def_="cap",
    ),
]


def workq_text(cwd, session=None):
    """Read saved text at export time; unavailable workq leaves numbered references."""
    try:
        command = [shutil.which("workq") or "/nonexistent/workq"]
        if session:
            command.extend(["-s", session])
        reply = subprocess.run(  # noqa: S603 — fixed workq read command; no shell
            [*command, "board", "--json"],
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=2,
        )
        import json

        rows = json.loads(reply.stdout)
        if isinstance(rows, dict):
            rows = rows.get("items", [])
        return {
            int(r.get("n", r.get("number", r.get("id")))): (
                (r.get("emoji", "") + " ") if r.get("emoji") else ""
            )
            + r.get("text", r.get("title", ""))
            for r in rows
        }
    except (OSError, ValueError, TypeError, subprocess.TimeoutExpired):
        return {}


def project(tasks, summaries, state, cap):
    """Run all three duration vectors through deliverable.timeline, in seconds."""
    runs = []
    for q, key in enumerate(("commit", "p50", "p80")):
        durations = {}
        for task in tasks:
            summary = summaries[task["id"]]
            seconds = summary[key]
            typ = task.get("type", "agent")
            if q == 0 and state.get("policy", "plan") != "plan":
                seconds = summary["policy_cuts"][state["policy"]]
            if typ == "wait":
                seconds *= state.get("owner", 1)
            elif typ == "machine":
                seconds *= state.get("boxes", 1) * state.get("host", 1)
            seconds *= state.get("scope", {}).get(task["track"], 1) if typ == "agent" else 1
            if task.get("status") == "running":
                seconds = min(seconds, state.get("tail", 7200))
            durations[task["id"]] = seconds
        runs.append(deliverable.timeline(tasks, durations, cap)["tasks"])
    return {
        task["id"]: dict(
            start=[r[task["id"]]["start_s"] / 60 for r in runs],
            end=[r[task["id"]]["end_s"] / 60 for r in runs],
        )
        for task in tasks
    }


def build(result, plan):
    p = plan_layout.normalize(plan)
    tasks = deliverable.ordered(p["tasks"])
    summaries = {s["id"]: s for s in result["tasks"]}
    texts = workq_text(p.get("cwd", "."), p.get("workq_session"))
    ds = []
    for d in p["deliverables"]:
        tracks = []
        for ti, track in enumerate(t for t in p["tracks"] if t["deliverable"] == d["id"]):
            midpoints = []
            for m in (m for m in p["midpoints"] if m["track"] == track["id"]):
                rows = []
                for task in (t for t in tasks if t["midpoint"] == m["id"]):
                    s = summaries[task["id"]]
                    span = result.get("schedule", {}).get("tasks", {}).get(task["id"], {})
                    rows.append(
                        dict(
                            id=task["id"],
                            desc=task["desc"],
                            who=task.get("model")
                            or ("you" if task.get("type") == "wait" else task.get("host", "qex")),
                            role=task["role"],
                            kind={"wait": "owner", "machine": "machine"}.get(
                                task.get("type"), "agent"
                            ),
                            st=task.get("status", "todo"),
                            d=[
                                s.get("original_quantiles", s)[k] / 60
                                for k in ("commit", "p50", "p80")
                            ],
                            rd=[s[k] / 60 for k in ("commit", "p50", "p80")],
                            over=s["elapsed_s"] > s.get("original_quantiles", s)["p50"],
                            el=s["elapsed_s"] / 60,
                            act=task.get("actual_s", 0) / 60,
                            actual_known="actual_s" in task,
                            after=", ".join(task.get("depends_on", [])) or "—",
                            deps=task.get("depends_on", []),
                            policy={k: v / 60 for k, v in s.get("policy_cuts", {}).items()},
                            wait=span.get("start_with_extra_agent_s", span.get("start_s", 0))
                            < span.get("start_s", 0),
                            crit=task["id"] in result.get("schedule", {}).get("critical_path", []),
                            note=task.get("note")
                            or "\n".join(n["text"] for n in task.get("agent_notes", [])),
                            policy_label=(
                                f"P{s['quantile'] * 100:g}, {s['appetite']} ({s['source']})"
                            ),
                        )
                    )
                for row in rows:
                    if row["st"] == "done":
                        task = next(t for t in tasks if t["id"] == row["id"])
                        row["d"] = [
                            None,
                            task["forecast_s"] / 60 if task.get("forecast_s") is not None else None,
                            None,
                        ]
                original = [t for t in tasks if t["midpoint"] == m["id"]]
                actual = None
                if original and all(
                    t.get("status") == "done"
                    and t.get("started_at") is not None
                    and t.get("ended_at") is not None
                    for t in original
                ):
                    actual = (
                        max(local_runs.epoch(t["ended_at"]) for t in original)
                        - min(local_runs.epoch(t["started_at"]) for t in original)
                    ) / 60
                link = m.get("workq")
                midpoints.append(
                    dict(
                        id=m["id"],
                        n=m["name"],
                        sub=m.get("subtitle", ""),
                        end=m.get("endpoint", False),
                        wq=dict(
                            n=link["number"],
                            label=link["relation"],
                            done=link["relation"] == "done",
                        )
                        if link
                        else None,
                        tasks=rows,
                        actual=actual,
                    )
                )
            tracks.append(
                dict(id=track["id"], name=track["name"], c=f"--t{ti % 4 + 1}", ms=midpoints)
            )
        ds.append(
            dict(
                id=d["id"],
                name=d["name"],
                done=d["done_when"],
                wq=[dict(n=n, t=texts.get(n, f"workq #{n}")) for n in d["workq"]],
                tracks=tracks,
                scope=d.get("scope", {}),
            )
        )
    controls = [dict(c, **{"def": c["def_"]}) for c in GLOBAL]
    cap = result.get("agent_cap", 1)
    controls[0]["def"] = str(cap)
    if not any(o[0] == str(cap) for o in controls[0]["opts"]):
        controls[0]["opts"].append([str(cap), str(cap), cap])
    # Single option projections are exact schedule passes, not multiplicative ETA guesses.
    options = {}
    for control in controls:
        for value, _, factor in control["opts"]:
            change = (
                {}
                if value == control["def"]
                else {control["k"]: factor if control["k"] != "policy" else value}
            )
            options[control["k"] + ":" + value] = project(
                tasks, summaries, change, int(value) if control["k"] == "cap" else cap
            )
    scope_options = {}
    for d in p["deliverables"]:
        owned = {t["id"] for t in p["tracks"] if t["deliverable"] == d["id"]}
        for section, choices in d.get("scope", {}).items():
            for key, choice in choices.items():
                scope_options[d["id"] + ":" + section + ":" + key] = project(
                    tasks, summaries, {"scope": {t: choice["factor"] for t in owned}}, cap
                )
    return dict(
        now=result.get("now", 0),
        clock=result.get("clock", "locale"),
        deliverables=ds,
        workq=texts,
        controls=controls,
        order=[t["id"] for t in tasks],
        single_options=options,
        scope_options=scope_options,
        baseline=project(tasks, summaries, {}, cap),
        warnings=result.get("warnings", []),
        plan_id=p.get("id", "plan"),
    )
