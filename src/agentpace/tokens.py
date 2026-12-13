"""Tokens for a plan: a second target, forecast from the same pre-run fields as a duration.

The definition was fixed in the 0.19.0 round, before any token forecast was scored, and is not
tuned: the shipped `shrunk` fit, unchanged, on the log of `tokens` of completed runs. A plan's
tokens are the sum over its tasks in each simulation, with the shared session effect and the cell
shift, on the random stream `f"{seed}:tokens"`. Tokens add up whatever runs at the same time, so
there is no critical path and no throughput term.

The fit runs on copies of the rows whose `duration_s` holds the run's `tokens`. The rows passed
in are never changed, so no token value can reach a duration fit, and no duration stream moves.

Only completed runs that recorded a positive whole number of tokens train it. A run with no
`tokens`, or with zero (every adapter stores a zero count as no count), is left out, as a run
without a duration is left out of a duration fit.
"""

from __future__ import annotations

import math
import random
from collections.abc import Sequence
from dataclasses import dataclass

from agentpace import estimate as est
from agentpace.schema import Row

# Fixed by the ruling, not read from `est.DEFAULT_METHOD`: a later change of the duration default
# must not change what a token range means.
METHOD = "shrunk"


@dataclass(frozen=True)
class TokenRange:
    """A plan's tokens, and the rows they were learned from."""

    p50: float
    p80: float
    p90: float
    runs: int  # completed runs with a recorded token count that the fit used
    first_week: str  # ISO week of the earliest of them
    last_week: str  # ISO week of the latest of them
    draws: int
    seed: int


def recorded(row: Row) -> bool:
    """A completed run with a positive whole number of tokens."""
    value = row.get("tokens")
    return (
        row["outcome"] == "completed"
        and isinstance(value, int)
        and not isinstance(value, bool)
        and value > 0
    )


def fit(rows: Sequence[Row]) -> est.Model:
    """The shipped fit on copies of the rows that recorded tokens, with tokens as the target.

    Raises `ValueError` when fewer than `est.MIN_ROWS` such runs exist."""
    return est.fit([{**row, "duration_s": row["tokens"]} for row in rows if recorded(row)], METHOD)


def totals(model: est.Model, tasks: Sequence[est.Task], draws: int, seed: int) -> list[float]:
    """The simulated plan totals, sorted. One draw of the session effect per simulation, shared
    by every task, and one cell shift per cell per simulation, shared by its tasks, as for a
    duration; then each task's own residual. Its own stream, so no duration draw moves."""
    if not tasks:
        raise ValueError("a plan needs at least one task")
    if draws < 100:
        raise ValueError("draws must be at least 100")
    order = est.topological_order(tasks)
    rng = random.Random(f"{seed}:tokens")
    located = {
        task.id: model.locate(
            {"task_kind": task.kind, "risk": task.risk, "model": task.model, "size": task.size}
        )
        for task in order
    }
    effects = model.session_effects
    shared = rng.choices(effects, k=draws) if effects else [0.0] * draws
    cell_shift: dict[str, list[float]] = {}
    for cell in located.values():
        if cell.label not in cell_shift:
            spread = math.sqrt(cell.v)
            cell_shift[cell.label] = [rng.gauss(0.0, spread) for _ in range(draws)]
    found = [0.0] * draws
    for task in order:
        cell = located[task.id]
        noise = cell.pool.draw(rng, draws)
        shift = cell_shift[cell.label]
        for i, (delta, b, e) in enumerate(zip(shift, shared, noise, strict=True)):
            found[i] += math.exp(min(cell.mu + delta + b + e, 30.0))
    found.sort()
    return found


def forecast(
    rows: Sequence[Row],
    tasks: Sequence[est.Task],
    seed: int = est.DEFAULT_SEED,
    draws: int = est.DEFAULT_DRAWS,
) -> TokenRange:
    """A plan's token P50, P80 and P90 from the rows, with the count and weeks of the runs the
    fit learned from. Raises `ValueError` as `fit` and `totals` do."""
    model = fit(rows)
    return range_from(model, tasks, seed, draws)


def range_from(model: est.Model, tasks: Sequence[est.Task], seed: int, draws: int) -> TokenRange:
    """`forecast` for a model already fitted by `fit`."""
    found = totals(model, tasks, draws, seed)
    p50, p80, p90 = (est.quantile(found, q) for q in est.QUANTILES)
    return TokenRange(
        p50=p50,
        p80=p80,
        p90=p90,
        runs=model.rows_used,
        first_week=model.first_week,
        last_week=model.last_week,
        draws=draws,
        seed=seed,
    )


def mixed_counts(model: est.Model, rows: Sequence[Row], tasks: Sequence[est.Task]) -> list[str]:
    """Ids of the tasks, in plan order, whose range would mix two ways of counting tokens.

    An output rule for `estimate --tokens`, not part of the definition: it reads the fitted model
    and the rows, and fits and draws nothing. A task counts when both hold:

    - its own cell is thin or unseen by the fit's own rule, `Located.thin`: no node at some level,
      or an effective size below `est.POOL_MIN`. Then its mean is taken from or shrunk toward a
      broader node and its residuals are pooled from one, as `locate` reports in `pooled_from`.
    - the completed runs with a token count under its kind come from more than one harness, whose
      readers count cached input differently. A kind with no such run reads all of them, since
      its mean comes from there.
    """
    harnesses: dict[str, set[str]] = {}
    for row in rows:
        if recorded(row):
            harnesses.setdefault(row["task_kind"], set()).add(row["harness"])
    every = set().union(*harnesses.values())
    found: list[str] = []
    for task in tasks:
        cell = model.locate(
            {"task_kind": task.kind, "risk": task.risk, "model": task.model, "size": task.size}
        )
        if cell.thin and len(harnesses.get(task.kind, every)) > 1 and task.id not in found:
            found.append(task.id)
    return found
