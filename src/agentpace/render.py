"""Plain-text and JSON views of results. No math here."""

from __future__ import annotations

import dataclasses
import json
from collections.abc import Sequence
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from agentpace import forecasts, own
from agentpace.estimate import MIN_ROWS, HumanPart, PlanRange
from agentpace.prs import MIN_PRS, Latency, Stage
from agentpace.tokens import TokenRange

HUMAN_PART = "Human part (review, testing, decisions, waiting between agent turns)"
CLOCK_NOTE = (
    "The session clock counts agent runs and the gaps between them, each gap up to the idle cap "
    "(900 s by default), so waiting on you between runs sits inside the total up to that cap."
)


def count(n: int, noun: str, plural: str | None = None) -> str:
    """A count with its noun in agreement: `1 row`, `2 rows`. `plural` defaults to noun + s."""
    return f"{n} {noun if n == 1 else (plural or noun + 's')}"


def human_text(human: HumanPart) -> str:
    """The human block. It names the quantity and its status, and never offers a number derived
    from the plan total. A measured form quotes only the user's own waits, per human turn. No
    allowance for the human part is added to the total, but waits up to the idle cap already sit
    inside the session clock, so the measured form says not to add them."""
    p50, p80, p90 = human.per_turn_p50, human.per_turn_p80, human.per_turn_p90
    if p50 is not None and p80 is not None and p90 is not None:
        return (
            f"{HUMAN_PART}: {human.status} from {human.source}. Waiting on you per human turn: "
            f"P50 {duration(p50)}, P80 {duration(p80)}, P90 {duration(p90)} "
            f"({count(human.gaps or 0, 'gap')}, {count(human.sessions or 0, 'session')}); "
            "elapsed time, not effort. "
            "No allowance for it is added to the total above, and up to the idle cap such waits "
            "already sit inside the session clock, so do not add them to it. "
            "Do not derive the human part from the plan total."
        )
    return (
        f"{HUMAN_PART}: {human.status}. No allowance for it is added to the total above. "
        "State the human part separately; do not derive it from the plan total."
    )


def review_capacity_text(human: HumanPart) -> str | None:
    """A review capacity the user stated, verbatim and labelled as theirs. Nothing is parsed or
    computed from it: a plan task is an agent run, not a pull request, so no timeline follows."""
    if human.review_capacity_stated is None:
        return None
    return (
        f'Review capacity: "{human.review_capacity_stated}" (stated by you; not measured, not '
        "applied to the total: a plan task is an agent run, not a pull request)"
    )


def duration(seconds: float) -> str:
    """Two significant figures: anything finer would suggest precision the data lacks."""
    minutes = seconds / 60
    if seconds < 90:
        return f"{seconds:.0f} s"
    if minutes < 90:
        return f"{minutes:.0f} min"
    hours = minutes / 60
    return f"{hours:.1f} h" if hours < 48 else f"{hours / 24:.1f} days"


def quote_text(quoted: str) -> str:
    """A timeline someone already gave, verbatim. It is calendar time from an unknown source, so
    it is never converted, compared with the range or turned into a ratio."""
    return f'Quoted: "{quoted}" (calendar time, as quoted; unverified, not converted)'


def outcomes_text(plan: PlanRange) -> str | None:
    """The loaded runs that did not complete, by harness, counted from every loaded row and never
    per cell. A recorded harness outcome is not task acceptance, and `unknown` is not a failure,
    so both are named apart. None when nothing was counted."""
    summary = plan.outcomes
    if not summary.by_harness:
        return None
    parts = []
    for harness in summary.by_harness:
        missing = harness.failed + harness.unknown
        share = missing / harness.rows if harness.rows else 0.0
        parts.append(
            f"{harness.harness} {missing} of {harness.rows} ({share:.1%}; "
            f"{harness.failed} failed, {harness.unknown} unknown)"
        )
    line = (
        f"Not completed, by harness: {', '.join(parts)}. These are recorded harness outcomes, "
        "not task acceptance, and they are left out of the fit."
    )
    if summary.completed_without_duration:
        without = summary.completed_without_duration
        line += (
            f" {count(without, 'completed row')} with no duration "
            f"{'is' if without == 1 else 'are'} left out too."
        )
    return line


def rows_text(plan: PlanRange) -> str | None:
    """The weeks of the completed runs the fit used, and the latest week of each model the plan
    names. Weeks, never an age, so the line does not change with the calendar. None when the plan
    carries no weeks."""
    if plan.rows_first_week is None or plan.rows_last_week is None:
        return None
    line = f"Rows: completed runs from {plan.rows_first_week} to {plan.rows_last_week}."
    if plan.model_last_week:
        latest = ", ".join(
            f"{name} {week or 'none'}" for name, week in plan.model_last_week.items()
        )
        line += f" Latest week by model in this plan: {latest}."
    return line


OWN_RUNS = (
    "Your own runs beside the seed's, by cell (medians of completed runs; the range above pools "
    "both and is not adjusted by this):"
)


def _own_side(name: str, side: own.Side) -> str:
    if side.median_s is None:
        return f"{name} n={side.n}, too few to show (need {own.MIN_RUNS})"
    return f"{name} {duration(side.median_s)} (n={side.n})"


def own_runs_lines(cells: Sequence[own.Cell]) -> list[str]:
    """Your runs beside the seed's, one line per cell: each side's median and count, nothing
    computed between them. No lines when there is no cell to show."""
    if not cells:
        return []
    return [
        OWN_RUNS,
        *(
            f"  {cell.cell}: {_own_side('yours', cell.yours)}, {_own_side('seed', cell.seed)}"
            for cell in cells
        ),
    ]


def plan_text(
    plan: PlanRange,
    quoted: str | None = None,
    idle_cap: str | None = None,
    own_runs: Sequence[own.Cell] = (),
) -> str:
    """The text form. `idle_cap` is the finished `Idle cap:` line, under the quote when there is
    one and directly above the clock note. `own_runs`, when it holds a cell, is a block of its own
    above the warnings; every other line is the same with or without it."""
    width = max(len("task"), *(len(task.id) for task in plan.tasks))
    capacity = review_capacity_text(plan.human)
    lines = [
        f"Plan total on the session clock: P50 {duration(plan.p50)}, "
        f"P80 {duration(plan.p80)}, "
        f"P90 {duration(plan.p90)}",
        *([quote_text(quoted)] if quoted is not None else []),
        *([idle_cap] if idle_cap is not None else []),
        CLOCK_NOTE,
        human_text(plan.human),
        *([capacity] if capacity is not None else []),
        "",
        f"{'task':<{width}}  {'P50':>9}  {'P80':>9}  {'P90':>9}  {'critical':>8}  cell (n)",
    ]
    for task in plan.tasks:
        lines.append(
            f"{task.id:<{width}}  {duration(task.p50):>9}  {duration(task.p80):>9}  "
            f"{duration(task.p90):>9}  {task.criticality:>7.0%}  {task.cell} (n={task.n})"
        )
    lines += [
        "",
        f"Critical path: {' -> '.join(plan.critical_path)} "
        f"(longest in {plan.critical_path_share:.0%} of simulations)",
    ]
    if plan.effective_parallelism is None:
        lines.append(f"Effective parallelism at cap {plan.agent_cap}: not learned yet")
    else:
        lines.append(
            f"Effective parallelism at cap {plan.agent_cap}: {plan.effective_parallelism:.2f} "
            f"(from {count(plan.parallelism_sessions, 'session')}). Throughput set the total in "
            f"{plan.throughput_bound_share:.0%} of simulations."
        )
    excluded = f", {plan.rows_excluded} not completed so excluded" if plan.rows_excluded else ""
    lines.append(
        f"Method: {plan.method}. {count(plan.rows_used, 'run')}{excluded}. "
        f"{plan.draws} simulations, seed {plan.seed}."
    )
    outcomes = outcomes_text(plan)
    if outcomes is not None:
        lines.append(outcomes)
    weeks = rows_text(plan)
    if weeks is not None:
        lines.append(weeks)
    if plan.size_used:
        lines.append("Size used: oracle track, stored size is measured after a run.")
    if own_runs:
        lines += ["", *own_runs_lines(own_runs)]
    if plan.warnings:
        lines += ["", "Warnings:", *(f"  - {note}" for note in plan.warnings)]
    return "\n".join(lines)


def plan_dict(plan: PlanRange) -> dict[str, Any]:
    data = dataclasses.asdict(plan)
    data["human"] = {key: value for key, value in data["human"].items() if value is not None}
    return data


def with_own_runs(data: dict[str, Any], own_runs: Sequence[own.Cell]) -> dict[str, Any]:
    """`data` with an `own_runs` key just before `human` when there is a cell to show; else
    `data` as it was. Every other key keeps its place and value."""
    if not own_runs:
        return data
    shown = [dataclasses.asdict(cell) for cell in own_runs]
    out: dict[str, Any] = {}
    for key, value in data.items():
        if key == "human":
            out["own_runs"] = shown
        out[key] = value
    return out


def plan_json(
    plan: PlanRange,
    idle_cap: dict[str, Any] | None = None,
    own_runs: Sequence[own.Cell] = (),
    tokens: TokenPart | None = None,
) -> str:
    """The JSON form. `idle_cap`, when given, is added as one top-level key of that name, and
    `own_runs` as one key before `human` when it holds a cell. `tokens`, given only with
    `--tokens`, comes after them, with `tokens_withheld_for` directly after `tokens` when the
    guard withheld the range."""
    data = with_own_runs(plan_dict(plan), own_runs)
    if idle_cap is not None:
        data["idle_cap"] = idle_cap
    if tokens is not None:
        data["tokens"] = tokens_dict(tokens)
        if tokens.found is None and tokens.mixed:
            data["tokens_withheld_for"] = list(tokens.mixed)
    return json.dumps(data, indent=2)


@dataclasses.dataclass(frozen=True)
class TokenPart:
    """What `estimate --tokens` adds after the plan's output: a range, or why none is given."""

    found: TokenRange | None = None
    mixed: tuple[str, ...] = ()  # tasks the guard withheld the range for, in plan order
    recorded: int = 0  # completed runs with a token count, when too few to fit
    same_cells: bool = True  # False when the durations used another method or size


def token_count(value: float) -> str:
    """Two significant figures, rounded half up, then a unit: 950, 9.5k, 95k, 950k, 9.5M, 9.5B.
    The unit follows the rounded value, so 999,500 prints 1.0M, never 1000k; B is the largest
    unit, so a trillion prints 1000B. Kept apart from `duration`, whose rules are its own."""
    if not value > 0:
        return "0"
    exact = Decimal(value)
    rounded = exact.quantize(Decimal(1).scaleb(exact.adjusted() - 1), rounding=ROUND_HALF_UP)
    shown, unit = rounded, ""
    for power, name in ((9, "B"), (6, "M"), (3, "k")):
        if rounded >= Decimal(1).scaleb(power):
            shown, unit = rounded.scaleb(-power), name
            break
    places = max(0, 1 - shown.adjusted())
    return f"{shown:.{places}f}{unit}"


TOKENS_COUNTED = (
    "(input plus output tokens as each harness's reader counted them; the readers differ on "
    "cached input, so counts from different harnesses do not compare)"
)
TOKENS_NOT_A_COST = (
    "Raw tokens: not a cost, and not a share of any usage window. Check its coverage in the "
    "published backtest report, under Tokens, before planning on any of the three."
)


def tokens_text(part: TokenPart) -> str:
    """The token lines, only with `--tokens`, after the plan's output and one empty line."""
    found = part.found
    if found is None and part.mixed:
        *first, last = part.mixed
        if first:
            named = f"{', '.join(first)} and {last} fall in cells with too few runs, and the "
            named += "broader runs they lean on"
        else:
            named = f"{last} falls in a cell with too few runs, and the broader runs it leans on"
        lines = [
            f"Tokens for the plan: not given. {named} come from harnesses whose readers count "
            "cached input differently, so a range would mix two counts."
        ]
    elif found is None:
        lines = [
            f"Tokens for the plan: not given. The rows hold "
            f"{count(part.recorded, 'completed run')} with a token count, too few for a range: "
            f"it needs at least {MIN_ROWS}."
        ]
    else:
        source = (
            "From the same cells as the durations above"
            if part.same_cells
            else "From kind x risk x model cells by the shrunk method, as every token range is"
        )
        lines = [
            f"Tokens for the plan: P50 {token_count(found.p50)}, P80 {token_count(found.p80)}, "
            f"P90 {token_count(found.p90)} {TOKENS_COUNTED}",
            f"{source}, on {count(found.runs, 'completed run')} from {found.first_week} to "
            f"{found.last_week}. {TOKENS_NOT_A_COST}",
        ]
    return "\n".join(["", *lines])


def tokens_dict(part: TokenPart) -> dict[str, Any] | None:
    """The `tokens` JSON value: `None` when no range is given."""
    found = part.found
    if found is None:
        return None
    return {
        "p50": found.p50,
        "p80": found.p80,
        "p90": found.p90,
        "runs": found.runs,
        "first_week": found.first_week,
        "last_week": found.last_week,
    }


PRS_NOTE = (
    "Time as a draft counts in pickup: the export holds no ready-for-review time. These are waits "
    "on your own history, not effort, and a plan task is an agent run, not a pull request: nothing "
    "here is added to the total above, multiplied by the plan or taken from it."
)
_PRS_HEADINGS = {"agent": "Agent-authored, by the rule you gave:", "other": "Other:"}


def _prs_stage(label: str, stage: Stage, no_review: int | None = None) -> str:
    """One wait on its own line. Below the floor the line says so instead of a figure."""
    missing = "" if no_review is None else f"{no_review} merged with no such review"
    if stage.p50 is None or stage.p80 is None or stage.p90 is None:
        tail = f"; {missing}" if missing else ""
        return f"  {label}: not enough merged pull requests (n = {stage.n}, need {MIN_PRS}){tail}"
    counts = f"n = {stage.n}; {missing}" if missing else f"n = {stage.n}"
    return (
        f"  {label}: P50 {duration(stage.p50)}, P80 {duration(stage.p80)}, "
        f"P90 {duration(stage.p90)} ({counts})"
    )


def prs_text(latency: Latency) -> str:
    """`estimate --prs`: the user's own pull-request waits, in calendar time, on lines of their
    own. No login, branch name or other text from the file is shown."""
    between = (
        f" between {latency.first_day} and {latency.last_day}"
        if latency.first_day is not None
        else ""
    )
    lines = [
        f"Your pull requests, from the file you exported: {latency.merged} merged{between} "
        "(calendar time, not the session clock)."
    ]
    for name, group in latency.groups:
        if name in _PRS_HEADINGS:
            lines.append(_PRS_HEADINGS[name])
        lines += [
            _prs_stage(
                "Pickup, opened to the first review by someone else", group.pickup, group.no_review
            ),
            _prs_stage("Review, that first review to merge", group.review),
            _prs_stage("Opened to merge", group.opened_to_merge),
        ]
    lines.append(PRS_NOTE)
    return "\n".join(lines)


def prs_dict(latency: Latency) -> dict[str, Any]:
    """The `prs` key of `estimate --json`: counts and seconds only, no date, login or branch."""
    return {
        "merged": latency.merged,
        "split": len(latency.groups) > 1,
        **{name: dataclasses.asdict(group) for name, group in latency.groups},
    }


def with_prs(plan_json_text: str, latency: Latency) -> str:
    """`plan_json`'s output with `prs` added as its last key; every other key is as it was."""
    data = json.loads(plan_json_text)
    data["prs"] = prs_dict(latency)
    return json.dumps(data, indent=2)


PLAN_HINT = (
    "agentpace: a plan is up for approval. If the plan or this conversation states or asks how "
    "long the work will take, do not answer in days, weeks or months of human-team time. Break "
    "the plan into agent tasks, run agentpace estimate on them (the agentpace skill and "
    "/pace-estimate give the steps), and show the measured P50, P80 and P90 for the plan total "
    "on the session clock, with the human part on its own line. If no timeline was stated or "
    "asked for, ignore this note. Record nothing unless the user asks."
)


def plan_hint_json() -> str:
    """What `plan-hint` prints: a Claude Code PreToolUse hook output that adds PLAN_HINT to the
    model's context. It carries no permissionDecision, so the approval goes on as it would."""
    output = {"hookSpecificOutput": {"hookEventName": "PreToolUse", "additionalContext": PLAN_HINT}}
    return json.dumps(output)


SCENARIO_NOTE = (
    "The table is a scenario difference between two plans on the same data, not a proven saving, "
    "a linear speedup or a calendar deadline."
)
DIFFERENT_SESSIONS = (
    "The two caps take their parallelism from different recorded sessions; the gap between the "
    "totals rests on those sessions alone."
)
SAME_SESSIONS = (
    "Both caps use the same recorded sessions, so the totals match; the data cannot tell these "
    "caps apart."
)
SAME_SESSIONS_LIMITED = (
    "Both caps use the same recorded sessions; a session whose parallelism was above a cap counts "
    "at that cap, and the gap between the totals rests on that limit alone."
)
TASKS_DIFFER = (
    "The two plans differ in their tasks as well as in agent_cap, so the gap between the totals "
    "does not show what the caps alone change; to see that, compare the same tasks at both caps."
)
LARGER_CAP_LONGER = (
    "The larger cap has the longer total at {rows}. Only the median parallelism of the recorded "
    "sessions is kept from falling as the cap rises, so this can happen; it does not show that "
    "more agents slow the same work."
)


def _difference(seconds: float) -> str:
    """B minus A, signed, at the same two significant figures as the totals."""
    text = duration(abs(seconds))
    if text == "0 s":
        return text
    return f"{'+' if seconds > 0 else '-'}{text}"


def larger_cap_note(a: PlanRange, b: PlanRange) -> str | None:
    """Names the rows where the plan with the larger cap has the longer total, as the table shows
    them. None when no row does."""
    low, high = (a, b) if a.agent_cap < b.agent_cap else (b, a)
    rows = [
        name.upper()
        for name in ("p50", "p80", "p90")
        if _difference(getattr(high, name) - getattr(low, name)).startswith("+")
    ]
    if not rows:
        return None
    listed = rows[0] if len(rows) == 1 else f"{', '.join(rows[:-1])} and {rows[-1]}"
    return LARGER_CAP_LONGER.format(rows=listed)


def parallelism_line(plan: PlanRange) -> str:
    """What one side's parallelism was learned from."""
    if plan.effective_parallelism is None:
        return f"agent_cap {plan.agent_cap}: effective parallelism not learned yet, from 0 sessions"
    return (
        f"agent_cap {plan.agent_cap}: effective parallelism {plan.effective_parallelism:.2f}, "
        f"from {count(plan.parallelism_sessions, 'session')}"
    )


def compare_table(a: PlanRange, b: PlanRange, notes: Sequence[str]) -> str:
    """The two plan totals side by side with plain differences, B minus A, and what the gap rests
    on: `notes`, the sentences the caller chose, then the scenario note."""
    lines = [
        "Plan totals on the session clock, side by side:",
        f"{'':<9}  {'A':>9}  {'B':>9}  {'B minus A':>10}",
    ]
    for name in ("p50", "p80", "p90"):
        first, second = getattr(a, name), getattr(b, name)
        lines.append(
            f"{name.upper():<9}  {duration(first):>9}  {duration(second):>9}  "
            f"{_difference(second - first):>10}"
        )
    lines += [
        f"{'agent_cap':<9}  {a.agent_cap:>9}  {b.agent_cap:>9}",
        parallelism_line(a),
        parallelism_line(b),
    ]
    lines += [*notes, SCENARIO_NOTE]
    return "\n".join(lines)


def compare_text(
    a: PlanRange,
    b: PlanRange,
    idle_cap: str | None,
    notes: Sequence[str],
    own_runs: tuple[Sequence[own.Cell], Sequence[own.Cell]] = ((), ()),
) -> str:
    """Each side as `estimate` prints it, named by position, then the comparison table."""
    return "\n".join(
        [
            "Plan A, the first file:",
            plan_text(a, None, idle_cap, own_runs[0]),
            "",
            "Plan B, the second file:",
            plan_text(b, None, idle_cap, own_runs[1]),
            "",
            compare_table(a, b, notes),
        ]
    )


def compare_json(
    a: PlanRange,
    b: PlanRange,
    idle_cap: dict[str, Any] | None = None,
    own_runs: tuple[Sequence[own.Cell], Sequence[own.Cell]] = ((), ()),
) -> str:
    """`{"a": ..., "b": ...}`, each the plan dict `estimate --json` prints."""
    sides = {}
    for key, plan, cells in (("a", a, own_runs[0]), ("b", b, own_runs[1])):
        data = with_own_runs(plan_dict(plan), cells)
        if idle_cap is not None:
            data["idle_cap"] = idle_cap
        sides[key] = data
    return json.dumps(sides, indent=2)


def score_text(forecast: dict[str, Any], score: dict[str, Any], source: str) -> str:
    """The forecast's quantiles are those of the score's basis: the plan total, or for one run,
    the single task row."""
    actual = score["actual_s"]
    quantiles = forecasts.quantiles_for(forecast, score)
    if quantiles is None:
        raise ValueError(forecasts.NO_TASK_ROW)
    hits = ", ".join(
        f"P{key[1:]} {'yes' if actual <= quantiles[key] else 'no'}" for key in ("p50", "p80", "p90")
    )
    basis = ", its one task (agent run time)" if score.get("basis") == forecasts.TASK_BASIS else ""
    lines = [
        f"Forecast {forecast['id']}{basis}: P50 {duration(quantiles['p50'])}, "
        f"P80 {duration(quantiles['p80'])}, P90 {duration(quantiles['p90'])}",
        f"Actual: {duration(actual)} ({source})",
        f"Within: {hits}",
    ]
    if "quoted_s" in forecast:
        ratio = forecast["quoted_s"] / actual
        closer = "closer" if score["quote_closer"] else "not closer"
        lines.append(
            f'Quoted: "{forecast["quoted"]}" (as quoted, calendar time), {ratio:.1f}x the actual, '
            f"{closer} than the P50 by ratio"
        )
    elif "quoted" in forecast:
        lines.append(f'Quoted: "{forecast["quoted"]}", not parseable, so not scored')
    lines.append(f"Recorded score for {forecast['id']}.")
    return "\n".join(lines)


BEYOND_LAST = "beyond the forecast's 99th percentile"


def remaining_text(forecast: dict[str, Any], cut: forecasts.Remaining, from_session: bool) -> str:
    """A recorded forecast cut at the time elapsed, labelled as that and nothing more: no fit,
    no backtest of its own, nothing recorded. `from_session` says the elapsed time is a named
    session's span; otherwise the user gave it."""
    source = (
        "that session's span so far on its own clock: finished agent runs plus the gaps between "
        "them, each gap up to the idle cap"
        if from_session
        else "given by you"
    )
    past = ", ".join(
        f"P{key[1:]} {'yes' if cut.past[key] else 'no'}" for key in ("p50", "p80", "p90")
    )
    if cut.past_last:
        left = (
            f"The time elapsed is past the forecast's 99th percentile ({duration(cut.last_s)}), "
            "the last point it recorded, so the forecast says nothing about what remains."
        )
    else:
        values = ", ".join(
            f"P{key[1:]} {BEYOND_LAST if value is None else duration(value)}"
            for key, value in cut.remaining.items()
        )
        left = (
            f"Time remaining, given the time elapsed: {values} ({cut.longer:.0%} of the "
            "forecast's simulations ran longer than the time elapsed)"
        )
    running = " Runs still going are not in the time elapsed." if from_session else ""
    return "\n".join(
        [
            f"Forecast {forecast['id']}: P50 {duration(forecast['p50'])}, "
            f"P80 {duration(forecast['p80'])}, P90 {duration(forecast['p90'])}",
            f"Elapsed: {duration(cut.elapsed_s)} ({source})",
            f"Elapsed is past: {past}",
            left,
            "This is the recorded forecast cut at the time elapsed, not a new forecast: nothing "
            "was fitted to this session, and this line has no backtest of its own."
            f"{running} Nothing was recorded.",
        ]
    )


def _escaped(value: Any) -> str:
    """Ledger text as a JSON string without its quotes: ASCII, and on one line."""
    return json.dumps(str(value))[1:-1]


def unscored_lines(records: list[dict[str, Any]]) -> list[str]:
    """Forecasts waiting for a score. Ledger text is printed JSON-escaped, and the plan name as a
    JSON string, so any character in the ledger stays on one ASCII-safe line."""
    if not records:
        return ["Not yet scored: none."]
    lines = [f"Not yet scored: {count(len(records), 'forecast')}."]
    for record in records:
        issued = _escaped(str(record.get("issued_at", ""))[:10]) or "unknown"
        parts = [
            f"  {_escaped(record['id'])}",
            f"issued {issued}",
            f"P80 {duration(record['p80'])}",
        ]
        if "plan_name" in record:
            parts.append(f"plan {json.dumps(record['plan_name'])}")
        if "revises" in record:
            parts.append(f"revises {_escaped(record['revises'])}")
        lines.append(", ".join(parts))
    return lines


_GROUPS = (("verified_rates", "Verified by your sessions"), ("attested_rates", "Attested by you"))


def _more(have: int, need: int) -> str:
    left = need - have
    return f"{left} more {'is' if left == 1 else 'are'} needed"


def ledger_summary_text(summary: Any, unscored: list[dict[str, Any]] | None = None) -> str:
    """Rates are shown per group, verified by a session or attested by you, never pooled, and only
    once a group has 5. With `unscored`, the forecasts waiting for a score are listed above the
    closing line."""
    lines = [f"Your forecasts, n = {summary.scored}, of which {summary.attested} attested by you."]
    groups = [(getattr(summary, name), label) for name, label in _GROUPS]
    for rates, label in groups:
        if rates.within is None:
            lines.append(
                f"{label}: not enough scored forecasts (n = {rates.scored}, need 5), so "
                f"{_more(rates.scored, 5)}."
            )
        else:
            within = ", ".join(f"P{key[1:]} {share:.0%}" for key, share in rates.within.items())
            lines.append(
                f"{label}, n = {rates.scored}: actual within {within}. Mean pinball loss: "
                f"{rates.pinball:.0f} s."
            )
    for rates, label in groups:
        if not rates.quotes:
            continue
        # The quote itself stays unverified (`quote_text`); the group names the actuals.
        quoted = f"Quoted timelines against actuals {label.lower()}"
        if rates.quote_closer is None:
            lines.append(
                f"{quoted}: not enough to rate (n = {rates.quotes}, need 5), so "
                f"{_more(rates.quotes, 5)}."
            )
        else:
            lines.append(
                f"{quoted} (n = {rates.quotes}, calendar time as quoted): closer than the P50 "
                f"in {rates.quote_closer:.0%}, median {rates.quote_ratio:.1f}x the actual."
            )
    if unscored is not None:
        lines.extend(unscored_lines(unscored))
    lines.append(
        "Actuals are session spans on their own clock (agent runs plus the gaps between them, "
        "each gap up to the idle cap), or figures you attested, as given."
    )
    return "\n".join(lines)
