"""A local ledger of forecasts, so a user can later see how often their own estimates held.

`estimate --record` appends one forecast record to `~/.agentpace/forecasts.jsonl`. Scores are
appended later as separate records, never edited in place. The file is local only: `share` never
reads it. It may hold free text, such as task ids, a plan name and a quoted human-scale timeline.
agentpace itself writes no file paths, no data sources and nothing derived from the local secret
into it.

A quote such as "3 weeks" is calendar time as someone said it. It is stored as given, and turned
into seconds only when it parses exactly, by fixed units. No other conversion is ever applied.
"""

from __future__ import annotations

import hashlib
import itertools
import json
import math
import re
import statistics
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from agentpace.estimate import quantile

Record = dict[str, Any]

FORECAST, SCORE = "forecast", "score"
_UNITS = {
    "min": 60,
    "minute": 60,
    "minutes": 60,
    "h": 3600,
    "hour": 3600,
    "hours": 3600,
    "d": 86_400,
    "day": 86_400,
    "days": 86_400,
    "w": 7 * 86_400,
    "week": 7 * 86_400,
    "weeks": 7 * 86_400,
    "mo": 30 * 86_400,
    "month": 30 * 86_400,
    "months": 30 * 86_400,
}
_DURATION = re.compile(
    r"^\s*(\d+(?:\.\d+)?)\s*(min|minutes?|h|hours?|d|days?|w|weeks?|mo|months?)\s*$",
    re.IGNORECASE,
)


def parse_duration(text: str) -> int | None:
    """Seconds for an exact "<number> <unit>", by fixed units (1 d = 86,400 s, 1 w = 7 d,
    1 mo = 30 d). Anything else is None, never a guess."""
    match = _DURATION.match(text)
    if match is None:
        return None
    seconds = float(match.group(1)) * _UNITS[match.group(2).lower()]
    return round(seconds) if seconds >= 1 else None


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _canonical(record: Mapping[str, Any]) -> str:
    return json.dumps(record, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def record_id(record: Mapping[str, Any]) -> str:
    """Derived from the content and the time it was issued, so no random draw is needed."""
    body = {key: value for key, value in record.items() if key != "id"}
    return hashlib.sha256((record["issued_at"] + _canonical(body)).encode("utf-8")).hexdigest()[:8]


def forecast_record(
    *,
    issued_at: str,
    version: str,
    plan_document: Mapping[str, Any],
    result: Mapping[str, Any],
    quoted: str | None,
    plan_name: str | None = None,
    revises: str | None = None,
    totals: Sequence[float] | None = None,
) -> Record:
    """`result` is the dict `render.plan_json` prints, so the ledger holds what the user saw.
    `plan_name` and `revises` are kept only when given, so a record without them, and its id,
    stay what they were before 0.15. `totals`, the sorted simulated plan totals, is kept as their
    1st to 99th percentiles, to 0.1 s, for `remaining`; a record without it has the fields, and
    the id, it had before."""
    record: Record = {
        "kind": FORECAST,
        "issued_at": issued_at,
        "version": version,
        "method": result["method"],
        "seed": result["seed"],
        "draws": result["draws"],
        "rows_used": result["rows_used"],
        "rows_excluded": result["rows_excluded"],
        "plan": plan_document,
        "p50": result["p50"],
        "p80": result["p80"],
        "p90": result["p90"],
        "tasks": [
            {"id": t["id"], "p50": t["p50"], "p80": t["p80"], "p90": t["p90"], "cell": t["cell"]}
            for t in result["tasks"]
        ],
        "human": result["human"],
    }
    # Counted from the loaded rows. Records from before 0.10 lack it and still read and score.
    # Kept in its JSON form, so the record equals what the ledger reads back.
    if "outcomes" in result:
        record["outcomes"] = json.loads(json.dumps(result["outcomes"]))
    if quoted is not None:
        record["quoted"] = quoted
        seconds = parse_duration(quoted)
        if seconds is not None:
            record["quoted_s"] = seconds
    # Kept only when given. A revision is a new forecast that names the one it revises; the
    # original is never edited.
    if plan_name is not None:
        record["plan_name"] = plan_name
    if revises is not None:
        record["revises"] = revises
    if totals is not None:
        record["totals"] = totals_grid(totals)
    record["id"] = record_id(record)
    return record


def append(path: Path, record: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # A last line without its newline would otherwise be joined to the new record.
    joined = False
    if path.exists() and path.stat().st_size:
        with path.open("rb") as handle:
            handle.seek(-1, 2)
            joined = handle.read(1) != b"\n"
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(("\n" if joined else "") + _canonical(record) + "\n")


@dataclass
class Ledger:
    forecasts: dict[str, Record] = field(default_factory=dict)
    scores: list[Record] = field(default_factory=list)
    skipped: int = 0


def _valid(record: Any) -> bool:
    if not isinstance(record, dict) or not isinstance(record.get("id"), str):
        return False
    if record.get("kind") == FORECAST:
        # Records from before 0.15 have no plan name and revise nothing.
        optional = all(
            isinstance(record[key], str) for key in ("plan_name", "revises") if key in record
        )
        return optional and all(
            isinstance(record.get(key), (int, float)) for key in ("p50", "p80", "p90")
        )
    if record.get("kind") == SCORE:
        # No basis means the plan total, as in every score before 0.16; the only one written
        # is the task row, and any other is skipped rather than guessed at.
        known = "basis" not in record or record["basis"] == TASK_BASIS
        return isinstance(record.get("actual_s"), int) and known
    return False


def read(path: Path) -> Ledger:
    """Every valid record. A damaged or unknown line is skipped and counted, never fatal."""
    ledger = Ledger()
    if not path.exists():
        return ledger
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            try:
                record = json.loads(line)
            except ValueError:
                record = None
            if not _valid(record):
                ledger.skipped += 1
            elif record["kind"] == FORECAST:
                ledger.forecasts[record["id"]] = record
            else:
                ledger.scores.append(record)
    return ledger


def latest_scores(scores: Sequence[Record]) -> dict[str, Record]:
    """The latest score per forecast wins, so a correction never needs an edit in place."""
    latest: dict[str, Record] = {}
    for score in scores:
        latest[score["id"]] = score
    return latest


def unscored(ledger: Ledger) -> list[Record]:
    """Forecasts with no score yet, in ledger order."""
    scored = latest_scores(ledger.scores)
    return [record for key, record in ledger.forecasts.items() if key not in scored]


# Scoring. A score compares a forecast with what happened. With a session, the actual is that
# session's span on its own clock: agent runs plus the gaps between them, each gap up to the idle
# cap. That is the same quantity the forecast predicts and the backtest scores. It is not wall
# clock, and no allowance for the human part is added to it. With `--actual`, the user attests the
# figure themselves.
#
# A session of one run scores only a forecast whose plan has one task, and then against that
# task's row (agent run time), not the plan total: the total divides the work by a throughput
# learned only from sessions of 2 or more runs, while one run's span is just its duration. Such a
# score carries `"basis": "task"`; a score without the key compares with the plan total.

MIN_RATED = 5
QUANTILE_KEYS = (("p50", 0.5), ("p80", 0.8), ("p90", 0.9))
PLAN_BASIS, TASK_BASIS = None, "task"
NO_TASK_ROW = "that forecast holds no task row to compare one run with; use --actual to attest it"
NO_RUNS = "that session has no completed local runs; run `agentpace ingest`"


class ScoreRefused(ValueError):
    """A score that cannot be made honestly, with the reason as its message."""


def parse_issued(text: str) -> float:
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()


def iso_week_of(epoch: float) -> str:
    year, week, _ = datetime.fromtimestamp(epoch, tz=timezone.utc).isocalendar()
    return f"{year}-W{week:02d}"


def session_span(rows: Sequence[Mapping[str, Any]]) -> int:
    """`max(offset + duration) - min(offset)` on the session clock, as in the backtest."""
    end = max(int(row["offset_s"]) + int(row["duration_s"]) for row in rows)
    return max(1, end - min(int(row["offset_s"]) for row in rows))


def _number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def plan_tasks(forecast: Mapping[str, Any]) -> int | None:
    """How many tasks the forecast's plan holds, or None when the record does not say."""
    plan = forecast.get("plan")
    tasks = plan.get("tasks") if isinstance(plan, Mapping) else None
    return len(tasks) if isinstance(tasks, list) else None


def task_row(forecast: Mapping[str, Any]) -> dict[str, float] | None:
    """The P50, P80 and P90 of a one-task forecast's task row (agent run time). None unless the
    plan has exactly one task and the record holds that one row with all three, never a guess."""
    tasks = forecast.get("tasks")
    if plan_tasks(forecast) != 1 or not isinstance(tasks, list) or len(tasks) != 1:
        return None
    row = tasks[0]
    if not isinstance(row, Mapping) or not all(_number(row.get(key)) for key, _ in QUANTILE_KEYS):
        return None
    return {key: row[key] for key, _ in QUANTILE_KEYS}


def quantiles_for(forecast: Mapping[str, Any], score: Mapping[str, Any]) -> dict[str, float] | None:
    """The P50, P80 and P90 a score is compared with, by its basis: the task row for
    `"basis": "task"`, else the plan total. None when the forecast lacks that task row."""
    if score.get("basis", PLAN_BASIS) == TASK_BASIS:
        return task_row(forecast)
    return {key: forecast[key] for key, _ in QUANTILE_KEYS}


def _quote_closer(quoted: Any, p50: float, actual_s: int) -> bool | None:
    """Whether the quoted timeline was closer to the actual than the P50, by ratio."""
    if not isinstance(quoted, int) or quoted <= 0 or p50 <= 0 or actual_s <= 0:
        return None
    return abs(math.log(quoted / actual_s)) < abs(math.log(p50 / actual_s))


def score_record(
    forecast: Mapping[str, Any],
    *,
    actual_s: int,
    source: str,
    verified: bool,
    scored_at: str,
    session: str | None = None,
    basis: str | None = PLAN_BASIS,
) -> Record:
    """`basis` is kept only when it is the task row, so a plan-total score stays as before."""
    record: Record = {
        "kind": SCORE,
        "id": forecast["id"],
        "scored_at": scored_at,
        "actual_s": actual_s,
        "source": source,
        "verified": verified,
    }
    if basis is not PLAN_BASIS:
        record["basis"] = basis
    quantiles = quantiles_for(forecast, record)
    if quantiles is None:
        raise ScoreRefused(NO_TASK_ROW)
    record["quote_closer"] = _quote_closer(forecast.get("quoted_s"), quantiles["p50"], actual_s)
    if session is not None:
        record["session"] = session
    return record


def check_session(
    forecast: Mapping[str, Any], rows: Sequence[Mapping[str, Any]], first_start: float | None
) -> tuple[int, str | None]:
    """The actual and basis for a session score, or a refusal. A session scores only when it
    provably started after the forecast was issued.

    The session is always one the user named: matching a session by itself stays out. One run
    scores only a forecast whose plan has one task, and its basis is then that task's row."""
    if not rows:
        raise ScoreRefused(NO_RUNS)
    basis = PLAN_BASIS
    if len(rows) == 1:
        if plan_tasks(forecast) != 1:
            raise ScoreRefused(
                "that session has fewer than 2 completed local runs, and only a plan of one task "
                "scores against one run; run `agentpace ingest`, or use --actual to attest it"
            )
        if task_row(forecast) is None:
            raise ScoreRefused(NO_TASK_ROW)
        basis = TASK_BASIS
    return proven_span(forecast, rows, first_start), basis


def proven_span(
    forecast: Mapping[str, Any],
    rows: Sequence[Mapping[str, Any]],
    first_start: float | None,
    *,
    too_early: str = "so it cannot score it",
    unproven: str = "use --actual to attest it",
) -> int:
    """The span of a named session's completed runs on its own clock, once it is proven to have
    started after the forecast was issued, or a refusal. `score` and `remaining` both read a
    session through this one proof: its weeks, and its earliest cached start. `too_early` and
    `unproven` end two refusals with what the calling command can do; the defaults are `score`'s."""
    issued = parse_issued(forecast["issued_at"])
    if min(row["week"] for row in rows) < iso_week_of(issued):
        raise ScoreRefused(f"that session ran before the forecast was issued, {too_early}")
    if first_start is None:
        raise ScoreRefused(f"cannot verify this session started after the forecast; {unproven}")
    if first_start < issued:
        raise ScoreRefused("that session started before the forecast was issued")
    return session_span(rows)


def _pinball(actual: float, predicted: float, q: float) -> float:
    gap = actual - predicted
    return max(q * gap, (q - 1) * gap)


@dataclass(frozen=True)
class Rates:
    """One group's rates. Each stays None until the group has `MIN_RATED` observations."""

    scored: int = 0
    within: dict[str, float] | None = None
    pinball: float | None = None
    quotes: int = 0
    quote_closer: float | None = None
    quote_ratio: float | None = None


def _rates(pairs: Sequence[tuple[Record, Record]]) -> Rates:
    within = pinball = None
    if len(pairs) >= MIN_RATED:
        within = {
            key: sum(score["actual_s"] <= forecast[key] for forecast, score in pairs) / len(pairs)
            for key, _ in QUANTILE_KEYS
        }
        pinball = sum(
            sum(_pinball(score["actual_s"], forecast[key], q) for key, q in QUANTILE_KEYS)
            for forecast, score in pairs
        ) / len(pairs)
    quoted = [(f, s) for f, s in pairs if isinstance(f.get("quoted_s"), int)]
    closer = ratio = None
    if len(quoted) >= MIN_RATED:
        closer = sum(bool(s["quote_closer"]) for _, s in quoted) / len(quoted)
        ratio = statistics.median(f["quoted_s"] / s["actual_s"] for f, s in quoted)
    return Rates(len(pairs), within, pinball, len(quoted), closer, ratio)


@dataclass(frozen=True)
class Summary:
    """The first seven fields pool every scored forecast; the summary text shows rates only per
    group, `verified_rates` (scored from a session) and `attested_rates` (attested by you)."""

    scored: int
    attested: int
    within: dict[str, float] | None
    pinball: float | None
    quotes: int
    quote_closer: float | None
    quote_ratio: float | None
    verified_rates: Rates = field(default_factory=Rates)
    attested_rates: Rates = field(default_factory=Rates)


def summarize(ledger: Ledger) -> Summary:
    """The latest score per forecast wins first; only then are the forecasts split into the
    verified and the attested, so a replacement score moves a forecast between the groups.

    Each forecast is read with the P50, P80 and P90 of its score's basis. A score whose basis
    the forecast cannot give is not compared."""
    pairs = [
        ({**forecast, **quantiles}, score)
        for key, score in latest_scores(ledger.scores).items()
        if (forecast := ledger.forecasts.get(key)) is not None
        and (quantiles := quantiles_for(forecast, score)) is not None
    ]
    verified = [(f, s) for f, s in pairs if s.get("verified") is True]
    attested = [(f, s) for f, s in pairs if s.get("verified") is not True]
    pooled = _rates(pairs)
    return Summary(
        pooled.scored,
        len(attested),
        pooled.within,
        pooled.pinball,
        pooled.quotes,
        pooled.quote_closer,
        pooled.quote_ratio,
        verified_rates=_rates(verified),
        attested_rates=_rates(attested),
    )


# The time remaining. `remaining` cuts a recorded forecast at the time already elapsed: with p
# the share of the forecast's simulated totals at or under the elapsed time, the remaining
# quantile at q is the forecast's quantile at p + q(1 - p), minus the elapsed time, by linear
# interpolation on the 99 recorded points. Nothing is fitted or drawn, and nothing is recorded:
# elapsed time never reaches a forecast, a score, the backtest or a published number.

PERCENTILES = tuple(range(1, 100))
LAST_LEVEL = PERCENTILES[-1] / 100
NO_TOTALS = (
    "that forecast holds no simulated totals to cut (an older agentpace recorded it); "
    "record the plan again with --revises"
)
ONE_TASK = (
    "a plan of one task is one agent run, compared with its task row; "
    "the time remaining is given for plan totals only"
)


def totals_grid(totals: Sequence[float]) -> list[float]:
    """The 1st to 99th percentiles of the sorted simulated plan totals, to 0.1 s, read as the
    plan's P50, P80 and P90 are."""
    return [round(quantile(totals, level / 100), 1) for level in PERCENTILES]


def stored_totals(forecast: Mapping[str, Any]) -> list[float] | None:
    """The recorded grid, or None when the record holds none that reads as one: 99 finite,
    non-negative numbers in order."""
    totals = forecast.get("totals")
    if not isinstance(totals, list) or len(totals) != len(PERCENTILES):
        return None
    if not all(_number(value) for value in totals):
        return None
    try:
        grid = [float(value) for value in totals]
    except OverflowError:  # an integer too large for a float
        return None
    if not all(math.isfinite(value) and value >= 0 for value in grid):
        return None
    if any(later < earlier for earlier, later in itertools.pairwise(grid)):
        return None
    return grid


def cuttable(forecast: Mapping[str, Any]) -> list[float]:
    """The grid `remaining` cuts, or a refusal: a plan of one task, or a record with no grid."""
    if plan_tasks(forecast) == 1:
        raise ScoreRefused(ONE_TASK)
    grid = stored_totals(forecast)
    if grid is None:
        raise ScoreRefused(NO_TOTALS)
    return grid


def session_elapsed(
    forecast: Mapping[str, Any], rows: Sequence[Mapping[str, Any]], first_start: float | None
) -> int:
    """The time elapsed in a session the user named: its completed runs' span on its own clock,
    with the proof of a session score, and its refusals ending in what `remaining` can do. One
    completed run is enough here."""
    if not rows:
        raise ScoreRefused(NO_RUNS)
    return proven_span(
        forecast,
        rows,
        first_start,
        too_early="so the forecast cannot be cut at it",
        unproven="use --elapsed to give your own figure",
    )


def share_at_or_under(grid: Sequence[float], elapsed_s: float) -> float:
    """p: the share of the forecast at or under the elapsed time, by linear interpolation between
    the recorded points, with no total at or under 0 s. Up to 0.99, the last point recorded."""
    levels = zip(PERCENTILES, grid, strict=True)
    points = [(0.0, 0.0), *((value, level / 100) for level, value in levels)]
    share = 0.0
    for (low_s, low_p), (high_s, high_p) in itertools.pairwise(points):
        if elapsed_s >= high_s:
            share = high_p
            continue
        if elapsed_s > low_s:
            share = low_p + (high_p - low_p) * (elapsed_s - low_s) / (high_s - low_s)
        break
    return share


def grid_quantile(grid: Sequence[float], level: float) -> float:
    """The forecast's quantile at a level from 0.01 to 0.99, by linear interpolation between the
    recorded points."""
    position = min(max(level * 100 - 1, 0.0), len(grid) - 1.0)
    low = int(position)
    high = min(low + 1, len(grid) - 1)
    return grid[low] + (grid[high] - grid[low]) * (position - low)


@dataclass(frozen=True)
class Remaining:
    """A recorded forecast cut at the time elapsed. `remaining` holds None for a level past the
    99th percentile; `past_last` says the elapsed time itself is past it."""

    elapsed_s: float
    past: dict[str, bool]
    past_last: bool
    last_s: float
    longer: float
    remaining: dict[str, float | None]


def cut(forecast: Mapping[str, Any], grid: Sequence[float], elapsed_s: float) -> Remaining:
    """The remaining quantile at q is the forecast's quantile at p + q(1 - p), minus the elapsed
    time. No fit and no draw."""
    past = {key: elapsed_s > forecast[key] for key, _ in QUANTILE_KEYS}
    share = share_at_or_under(grid, elapsed_s)
    remaining: dict[str, float | None] = {}
    for key, q in QUANTILE_KEYS:
        level = share + q * (1 - share)
        remaining[key] = (
            None if level > LAST_LEVEL + 1e-12 else max(0.0, grid_quantile(grid, level) - elapsed_s)
        )
    return Remaining(elapsed_s, past, elapsed_s > grid[-1], grid[-1], 1 - share, remaining)
