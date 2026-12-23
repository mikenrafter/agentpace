"""Scheduler projections shared by panel rendering and its option deltas."""

from __future__ import annotations

import copy

from agentpace import deliverable, local_runs, plan_layout, run_forecast

GLOBAL = [
    dict(
        k="cap",
        label="Agents at once",
        act="yes",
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


def tail_values(summary, ceiling):
    """Recondition the original running distribution for this scenario's ceiling."""
    pairs = summary.get("forecast_pairs")
    if not pairs:
        pairs = [
            (summary[key] + summary.get("elapsed_s", 0), 1) for key in ("commit", "p50", "p80")
        ]
    result = run_forecast.bounded_remaining(
        pairs, summary.get("elapsed_s", 0), ceiling, require_spread=summary.get("type") == "agent"
    )
    return dict(
        commit=run_forecast.weighted_quantile(result["pairs"], summary.get("quantile", 0.4)),
        p50=result["p50"],
        p80=result["p80"],
        policy_cuts={
            key: run_forecast.weighted_quantile(result["pairs"], q)
            for key, q in (("aggr", 0.3), ("bal", 0.4), ("safe", 0.5))
        },
    )


def project(tasks, summaries, state, cap):
    """Run scenario durations through the scheduler; caps bound distributions, not clocks."""
    tails = {
        t["id"]: tail_values(summaries[t["id"]], state.get("tail", 7200))
        for t in tasks
        if t.get("status") == "running"
    }
    runs = []
    for q, key in enumerate(("commit", "p50", "p80")):
        durations = {}
        for task in tasks:
            summary = tails.get(task["id"], summaries[task["id"]])
            seconds = summary[key]
            typ = task.get("type", "agent")
            if q == 0 and state.get("policy", "plan") != "plan":
                seconds = summary["policy_cuts"][state["policy"]]
            if typ == "wait":
                seconds *= state.get("owner", 1)
            elif typ == "machine":
                seconds *= state.get("boxes", 1) * state.get("host", 1)
            seconds *= state.get("scope", {}).get(task["track"], 1) if typ == "agent" else 1
            durations[task["id"]] = seconds
        runs.append(deliverable.timeline(tasks, durations, cap)["tasks"])
    return {
        t["id"]: dict(
            start=[r[t["id"]]["start_s"] / 60 for r in runs],
            end=[r[t["id"]]["end_s"] / 60 for r in runs],
        )
        for t in tasks
    }


def build(result, plan):
    p = plan_layout.normalize(plan)
    tasks = deliverable.ordered(p["tasks"])
    summaries = {s["id"]: s for s in result["tasks"]}
    live = local_runs.workq_text(p.get("cwd", "."), p.get("workq_session"))
    linked = plan_layout.referenced_workq(p)
    texts = {str(n): p["workq_cache"][str(n)] for n in linked if str(n) in p.get("workq_cache", {})}
    texts.update({str(n): live[n] for n in linked if live and n in live})
    warnings = list(result.get("warnings", []))
    if linked and live is None:
        warnings.append(
            "workq unavailable; showing saved work items"
            if any(str(n) in texts for n in linked)
            else "workq unavailable"
        )
    elif linked and not live:
        warnings.append("workq empty; showing saved work items" if texts else "workq empty")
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
                            act=(task.get("actual_s") or 0) / 60,
                            actual_known=task.get("actual_s") is not None,
                            actual_times=[
                                local_runs.epoch(task[k]) for k in ("started_at", "ended_at")
                            ]
                            if all(task.get(k) is not None for k in ("started_at", "ended_at"))
                            else None,
                            tails={str(cap): tail_values(s, cap) for cap in (3600, 7200)}
                            if s["status"] == "running"
                            else {},
                            after=", ".join(task.get("depends_on", [])) or "—",
                            deps=task.get("depends_on", []),
                            policy={k: v / 60 for k, v in s.get("policy_cuts", {}).items()},
                            wait=span.get("wait_s", 0) > 0
                            and span.get("start_with_extra_agent_s", span.get("start_s", 0))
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
                        actual = task.get("actual_s")
                        if actual is None and row["actual_times"]:
                            actual = row["actual_times"][1] - row["actual_times"][0]
                        row["actual_known"] = actual is not None
                        row["act"] = actual / 60 if actual is not None else None
                        row["el"] = row["act"]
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
                if link and str(link["number"]) not in texts:
                    link = None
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
                wq=[dict(n=n, t=texts[str(n)]) for n in d["workq"] if str(n) in texts],
                tracks=tracks,
                scope=d.get("scope", {}),
                planned_scope=d.get("planned_scope", d["done_when"]),
                state="empty"
                if not any(t["track"] in {tr["id"] for tr in tracks} for t in tasks)
                else "done"
                if all(
                    t.get("status") in ("done", "removed")
                    for t in tasks
                    if t["track"] in {tr["id"] for tr in tracks}
                )
                else "open",
            )
        )
    controls = [dict(copy.deepcopy(c), **{"def": c["def_"]}) for c in GLOBAL]
    cap = result.get("agent_cap", 1)
    controls[0]["def"] = str(cap)
    if not any(o[0] == str(cap) for o in controls[0]["opts"]):
        controls[0]["opts"].append([str(cap), str(cap), cap])
    for option in controls[0]["opts"]:
        option[1] = f"{cap} (now)" if option[0] == str(cap) else option[0]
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
        task_limit_s=result.get("task_limit_s", 7200),
        deliverables=ds,
        workq=texts,
        controls=controls,
        order=[t["id"] for t in tasks],
        single_options=options,
        scope_options=scope_options,
        baseline=project(tasks, summaries, {}, cap),
        warnings=warnings,
        plan_id=p.get("id", "plan"),
    )
