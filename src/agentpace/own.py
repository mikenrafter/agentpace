"""Your own runs beside the seed's, cell by cell. An output only: nothing here reaches the fit.

Per-user calibration stays deferred (DESIGN section 11), so this module computes no ratio, no
difference and no adjusted range. It counts and takes medians of completed runs, and the range the
estimate prints pools both sides exactly as it did before.
"""

from __future__ import annotations

import statistics
from collections.abc import Collection, Sequence
from dataclasses import dataclass

from agentpace import schema
from agentpace.clock import Key
from agentpace.estimate import Task
from agentpace.schema import Row

# A side's median is shown from this many completed runs in the cell; below it only its count.
MIN_RUNS = 30


@dataclass(frozen=True)
class Side:
    """One side of a cell: its completed runs, and their median duration once there are enough."""

    n: int
    median_s: float | None


@dataclass(frozen=True)
class Cell:
    """A cell the plan names, by the task's own levels, with your runs and the seed's in it."""

    cell: str
    yours: Side
    seed: Side


def _levels(task: Task) -> tuple[str, ...]:
    """The cell the task is looked up in, as the plan boundary left it: kind, risk, and model
    when one is named. Never a broader fallback cell."""
    return (task.kind, task.risk) if task.model is None else (task.kind, task.risk, task.model)


def _side(rows: Sequence[Row], levels: tuple[str, ...]) -> Side:
    durations = [
        row["duration_s"]
        for row in rows
        if row["outcome"] == "completed"
        and row["duration_s"] > 0
        and (row["task_kind"], row["risk"], row["model"])[: len(levels)] == levels
    ]
    median = statistics.median(durations) if len(durations) >= MIN_RUNS else None
    return Side(n=len(durations), median_s=None if median is None else float(median))


def beside(
    tasks: Sequence[Task], rows: Sequence[Row], seed_keys: Collection[Key]
) -> tuple[Cell, ...]:
    """One entry per distinct cell the plan names in which you have at least one completed run,
    in plan order, from the pooled rows the fit read. A row whose run key (`schema.dedupe_key`, the
    key `share` and the pooling use) is in the seed is on the seed's side, with the labels the pool
    gives it; any other row is yours. So the two sides of a cell add up to the rows the pool holds
    in it. Empty when no cell the plan names holds a completed run of yours."""
    yours = [row for row in rows if schema.dedupe_key(row) not in seed_keys]
    if not yours:
        return ()
    seed = [row for row in rows if schema.dedupe_key(row) in seed_keys]
    cells = (
        Cell(cell=" x ".join(levels), yours=_side(yours, levels), seed=_side(seed, levels))
        for levels in dict.fromkeys(_levels(task) for task in tasks)
    )
    return tuple(cell for cell in cells if cell.yours.n >= 1)
