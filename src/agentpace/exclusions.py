"""Owner-controlled learning policy, separate from replayable observations.

This module owns overrides.json. Updates serialize under its own lock and replace
atomically; readers apply a snapshot to copies and never rewrite source rows.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from agentpace import paths


def load(state: Path | None = None) -> dict[str, str]:
    path = (state or paths.state_dir()) / "overrides.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (ValueError, UnicodeError):
        raise ValueError("overrides.json: invalid JSON") from None
    if not isinstance(data, dict) or any(
        not isinstance(k, str) or not isinstance(v, str) or not v.strip() for k, v in data.items()
    ):
        raise ValueError("overrides.json: expected reference keys and nonempty reason strings")
    return {str(k): str(v) for k, v in data.items()}


def keys(row: Mapping[str, Any]) -> set[str]:
    from agentpace import learn

    result: set[str] = set()
    if row.get("id"):
        result.add("id:" + str(row["id"]))
    if "batch" in row and "offset_s" in row:
        result.add(f"legacy:{row['batch']}:{row['offset_s']}")
    alias_row = row
    if row.get("t3_thread_id"):
        ordinal = re.search(r":ordinal:(\d+)$", learn._decoded(row.get("run_id")))
        alias_row = dict(
            row,
            source="t3-database",
            thread_id=row["t3_thread_id"],
            ordinal=int(ordinal[1]) if ordinal else row.get("ordinal", 1),
        )
    result.update(learn._run_aliases(alias_row))
    if row.get("run_id"):
        result.add("run:" + learn._decoded(row["run_id"]))
    for container in (row.get("link") or {}, row.get("meta") or {}):
        if container.get("run"):
            result.update(learn.recorded_keys(container["run"]))
        if container.get("t3_run_id"):
            result.add("run:" + learn._decoded(container["t3_run_id"]))
    return result


def reference_keys(ref: str) -> set[str]:
    from agentpace import learn

    return learn.recorded_keys(ref) | {"id:" + ref, "legacy:" + ref}


def apply(rows: Iterable[Mapping[str, Any]], state: Path | None = None) -> list[dict[str, Any]]:
    overrides: dict[str, set[str]] = {}
    for ref, reason in load(state).items():
        for key in reference_keys(ref):
            overrides.setdefault(key, set()).add(reason)
    result = []
    for row in rows:
        reasons = sorted({reason for k in keys(row) if k in overrides for reason in overrides[k]})
        result.append(dict(row, exclusion_reason="; ".join(reasons)) if reasons else dict(row))
    return result


def usable(rows: Iterable[Mapping[str, Any]], state: Path | None = None) -> list[dict[str, Any]]:
    return [
        r
        for r in apply(rows, state)
        if not r.get("exclusion_reason") and r.get("censor_reason", "none") == "none"
    ]


def update(
    ref: str, reason: str | None, rows: Iterable[Mapping[str, Any]], state: Path | None = None
) -> None:
    from agentpace import ingest, learn

    state = state or paths.state_dir()
    if reason is not None and not reason.strip():
        raise ValueError("--exclude needs a nonempty reason")
    reference = learn._decoded(ref)
    matching = [
        r
        for r in rows
        if ref in (str(r.get("id", "")), str(r.get("run_id", "")))
        or ("batch" in r and ingest.run_ref(r) == ref)
        or keys(r) & learn.recorded_keys(ref)
    ]
    selected = reference_keys(ref)
    if matching:
        selected = set().union(*(keys(r) for r in matching))
        # A run label must not spread to later turns on the same thread.
        selected = {k for k in selected if not k.startswith("thread:")}
    elif not reference.startswith(("node:delegated-task:", "turn-item:delegated-task:", "run:")):
        raise ValueError(
            "no local run has that reference; see `agentpace runs` or give a T3 taskId"
        )
    state.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        with ingest.store_lock(state / "overrides.json", wait_s=5.0):
            overrides = load(state)
            for existing in list(overrides):
                if reference_keys(existing) & selected:
                    del overrides[existing]
            if reason is not None:
                overrides[ref] = reason.strip()
                for row in matching:
                    # Keep exact run identities as well as a task alias across rebuilds.
                    for field in ("id", "run_id"):
                        if row.get(field):
                            overrides[str(row[field])] = reason.strip()
            fd, name = tempfile.mkstemp(prefix=".overrides-", dir=state)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as handle:
                    json.dump(overrides, handle, indent=2, sort_keys=True)
                    handle.write("\n")
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(name, state / "overrides.json")
                learn._fsync_directory(state)
            finally:
                if os.path.exists(name):
                    os.unlink(name)
    except ingest.StoreBusy:
        raise ValueError("another label is writing overrides; try again") from None
