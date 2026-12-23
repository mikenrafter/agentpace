"""One duration policy for admission, CLI diagnostics and estimate panels."""

from __future__ import annotations

import json
import math
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, cast

from agentpace import local_runs

DEFAULT_MAX_TASK_SECONDS = 7200


def load_config(path: str | Path) -> dict[str, Any]:
    return cast(dict[str, Any], json.loads(Path(path).read_text())) if Path(path).exists() else {}


def limit(config: Mapping[str, Any]) -> float:
    value = config.get("max_task_seconds", DEFAULT_MAX_TASK_SECONDS)
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        or value <= 0
    ):
        raise ValueError("max_task_seconds must be a finite positive number")
    return float(value)


def running_limit(config: Mapping[str, Any]) -> float:
    """Validate the remaining-time policy even when no task is running."""
    value = config.get("running_tail_seconds", limit(config))
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        or value <= 0
    ):
        raise ValueError("running_tail_seconds must be a finite positive number")
    return float(value)


def duration_label(seconds):
    """Render a policy duration without fractional-hour implementation detail."""
    seconds = max(1, round(seconds))
    if seconds < 120:
        return f"{seconds} s"
    days, rest = divmod(seconds, 86400)
    hours, rest = divmod(rest, 3600)
    minutes, seconds = divmod(rest, 60)
    return " ".join(
        f"{value} {unit}"
        for value, unit in ((days, "d"), (hours, "h"), (minutes, "min"), (seconds, "s"))
        if value
    )


def admit(task: Mapping[str, Any], config: Mapping[str, Any]) -> None:
    """Refuse oversized explicit estimates; measured actuals never pass through here."""
    threshold = limit(config)
    reason = task.get("allow_long")
    if reason is not None and (not isinstance(reason, str) or not reason.strip()):
        raise ValueError(f"task {task['id']}: allow_long must be a non-empty reason")
    seconds = task.get("seconds")
    if seconds is not None and float(seconds) > threshold and reason is None:
        raise ValueError(
            f"task {task['id']}: estimate {duration_label(float(seconds))} "
            f"exceeds task limit {duration_label(threshold)}; "
            "decompose it or recalibrate"
        )


def elapsed(task: Mapping[str, Any], now: float) -> float:
    if task.get("status") != "running":
        return 0.0
    try:
        started = float(local_runs.epoch(task["started_at"]))  # type: ignore[no-untyped-call]
        if not math.isfinite(started):
            raise ValueError("nonfinite start")
    except (KeyError, ValueError, TypeError, AttributeError, OverflowError):
        raise ValueError(f"task {task['id']}: running task needs a valid started_at") from None
    return max(0.0, now - started)


def warnings(
    tasks: Sequence[Mapping[str, Any]],
    config: Mapping[str, Any],
    now: float,
    summaries: Sequence[Mapping[str, Any]] = (),
) -> list[str]:
    """One warning per open task, combining long forecasts and elapsed time."""
    threshold = limit(config)
    threshold_label = duration_label(threshold)
    forecasts = {summary["id"]: summary for summary in summaries}
    found = []
    for task in tasks:
        if task.get("status") in ("done", "removed"):
            continue
        summary = forecasts.get(task["id"], {})
        duration = max(float(summary.get(key, 0) or 0) for key in ("commit", "p50", "p80"))
        if not summary:
            duration = max(float(task.get(key, 0) or 0) for key in ("seconds", "forecast_s"))
        observations = []
        if duration > threshold:
            observations.append(f"forecast/cut {duration_label(duration)}")
        running = elapsed(task, now)
        if running > threshold:
            observations.append(f"elapsed {duration_label(running)}")
        if observations:
            message = (
                f"task {task['id']}: {'; '.join(observations)} "
                f"exceeds task limit {threshold_label}; "
                "decompose it or recalibrate"
            )
            if task.get("allow_long"):
                message += f"; allowed: {task['allow_long']}"
            found.append(message)
    return found
