"""Pull-request waits from a file the user exported with their own `gh pr list --json ...`.

agentpace reads the file and calls nothing: the export is the user's, made with their own `gh`.
Five things are read from each pull request: `createdAt`, `mergedAt`, `author.login`,
`headRefName`, and from each entry of `reviews` its `author.login` and `submittedAt`. Logins are
compared and dropped: none is printed, stored or returned. Every other field, the title, body and
URL included, is never read into anything.

The waits are calendar time on the user's own history. A plan task is an agent run, not a pull
request, so nothing here is added to the plan total, multiplied by the plan or taken from it.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from agentpace import estimate as est

# A figure prints from this many pull requests, as other per-cell figures do.
MIN_PRS = 30
FIELDS = ("createdAt", "mergedAt", "author", "headRefName", "reviews")
EXPORT_HINT = "export it with gh pr list --state merged --json " + ",".join(FIELDS)
_TIME_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


@dataclass(frozen=True)
class Stage:
    """One wait: how many merged pull requests it covers and, from MIN_PRS, its quantiles in
    seconds. Below MIN_PRS the quantiles are None."""

    n: int
    p50: float | None
    p80: float | None
    p90: float | None


@dataclass(frozen=True)
class Group:
    """The three waits of one set of merged pull requests. `no_review` counts those merged with
    no review by someone else between opening and merge."""

    merged: int
    no_review: int
    pickup: Stage
    review: Stage
    opened_to_merge: Stage


@dataclass(frozen=True)
class Latency:
    """What `estimate --prs` shows. `groups` is `(("all", ...),)` without a rule, and
    `(("agent", ...), ("other", ...))` with one. The days are UTC dates of the first and last
    merge, None when nothing was merged."""

    merged: int
    first_day: str | None
    last_day: str | None
    groups: tuple[tuple[str, Group], ...]


@dataclass(frozen=True)
class _Merged:
    """One merged pull request, reduced to what the waits need. No login, no branch name."""

    opened: float
    merged: float
    first_review: float | None
    agent: bool


def _time(value: Any) -> float | None:
    """A GitHub timestamp such as `2026-12-10T09:30:00Z`, as epoch seconds. Parsed with
    `strptime`, since Python 3.10's `fromisoformat` rejects the trailing Z."""
    if not isinstance(value, str):
        return None
    try:
        return datetime.strptime(value, _TIME_FORMAT).replace(tzinfo=timezone.utc).timestamp()
    except ValueError:
        return None


def _login(author: Any) -> str | None:
    """`author.login`, or None when the account is gone or the entry has none."""
    if not isinstance(author, dict):
        return None
    login = author.get("login")
    return login if isinstance(login, str) and login else None


def _first_review(reviews: list[Any], author: str | None, opened: float, merged: float) -> float:
    """The earliest submitted review by an account other than the author, between opening and
    merge; `inf` when there is none. A review with no usable login or `submittedAt` (a pending
    review has none) is skipped, as is one submitted after the merge. Bots are not told apart."""
    first = float("inf")
    for review in reviews:
        if not isinstance(review, dict):
            continue
        login, submitted = _login(review.get("author")), _time(review.get("submittedAt"))
        if login is None or submitted is None or login == author:
            continue
        if opened <= submitted <= merged:
            first = min(first, submitted)
    return first


def _merged(
    entry: Any, place: int, branches: Sequence[str], authors: Sequence[str]
) -> _Merged | None:
    """One entry of the export, or None when it was not merged. A malformed entry is refused by
    its place in the file, never by its content."""
    where = f"--prs: entry {place} of the file"
    if not isinstance(entry, dict):
        raise ValueError(f"{where} is not a JSON object; {EXPORT_HINT}")
    for name in FIELDS:
        if name not in entry:
            raise ValueError(f"{where} has no {name}; {EXPORT_HINT}")
    if entry["mergedAt"] is None:
        return None
    opened, merged = _time(entry["createdAt"]), _time(entry["mergedAt"])
    if opened is None or merged is None:
        raise ValueError(
            f"{where} has a createdAt or mergedAt that is not a UTC time such as "
            "2026-12-10T09:30:00Z"
        )
    if merged < opened:
        raise ValueError(f"{where} was merged before it was opened")
    reviews = entry["reviews"]
    if reviews is None:
        reviews = []
    if not isinstance(reviews, list):
        raise ValueError(f"{where} has reviews that are not a JSON list; {EXPORT_HINT}")
    author = _login(entry["author"])
    branch = entry["headRefName"]
    agent = (isinstance(branch, str) and any(branch.startswith(p) for p in branches)) or (
        author is not None and author.casefold() in {login.casefold() for login in authors}
    )
    first = _first_review(reviews, author, opened, merged)
    return _Merged(opened, merged, None if first == float("inf") else first, agent)


def _stage(values: list[float]) -> Stage:
    if len(values) < MIN_PRS:
        return Stage(len(values), None, None, None)
    ordered = sorted(values)
    p50, p80, p90 = (est.quantile(ordered, q) for q in est.QUANTILES)
    return Stage(len(values), p50, p80, p90)


def _group(prs: Sequence[_Merged]) -> Group:
    reviewed = [(pr, pr.first_review) for pr in prs if pr.first_review is not None]
    return Group(
        merged=len(prs),
        no_review=len(prs) - len(reviewed),
        pickup=_stage([first - pr.opened for pr, first in reviewed]),
        review=_stage([pr.merged - first for pr, first in reviewed]),
        opened_to_merge=_stage([pr.merged - pr.opened for pr in prs]),
    )


def _day(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, tz=timezone.utc).strftime("%Y-%m-%d")


def check_rule(branches: Sequence[str], authors: Sequence[str]) -> None:
    """The split rule the user gives. An empty value would match everything, so it is refused."""
    if any(not prefix.strip() for prefix in branches):
        raise ValueError("--agent-branch needs a branch-name prefix, such as agent/")
    if any(not login.strip() for login in authors):
        raise ValueError("--agent-author needs an account login")


def latency(path: Path, branches: Sequence[str] = (), authors: Sequence[str] = ()) -> Latency:
    """Read the export at `path` and return the waits of its merged pull requests, split by the
    user's rule when one is given. Refusals name the file's structure, never its content."""
    check_rule(branches, authors)
    if not path.is_file():
        raise ValueError("--prs: no file at that path")
    try:
        document = json.loads(path.read_bytes())
    except OSError:
        raise ValueError("--prs: the file cannot be read") from None
    except (ValueError, RecursionError):
        # JSONDecodeError, UnicodeDecodeError, and nesting too deep to parse; no message repeated.
        raise ValueError("--prs: the file is not valid JSON") from None
    if not isinstance(document, list):
        raise ValueError(f"--prs: the file is not a JSON list; {EXPORT_HINT}")
    merged = [
        pr
        for place, entry in enumerate(document, start=1)
        if (pr := _merged(entry, place, branches, authors)) is not None
    ]
    groups: tuple[tuple[str, Group], ...]
    if branches or authors:
        groups = (
            ("agent", _group([pr for pr in merged if pr.agent])),
            ("other", _group([pr for pr in merged if not pr.agent])),
        )
    else:
        groups = (("all", _group(merged)),)
    days = [pr.merged for pr in merged]
    return Latency(
        merged=len(merged),
        first_day=_day(min(days)) if days else None,
        last_day=_day(max(days)) if days else None,
        groups=groups,
    )
