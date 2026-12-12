"""Honest evaluation: every forecast is made from strictly earlier or separate data.

Whole sessions move between train and test, because rows inside one session are far from
independent. A random row split would leak them across the line, so it is deliberately absent.

Two tracks exist because stored `size` is measured after a run. The pre-run track is the real
forecast and the headline. The oracle-size track is an upper bound and is labeled as one.

The default method is chosen by a rule fixed before any result was seen: the lowest
session-weighted pinball loss on the time split, with ties inside the bootstrap interval going to
the simpler candidate. Every other number is reported whether it flatters the project or not.
"""

from __future__ import annotations

import bisect
import math
import random
import statistics
from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from agentpace import estimate as est
from agentpace import tokens as tok
from agentpace.schema import Row

MIN_TRAIN_ROWS = 200
MIN_PROJECT_ROWS = 30
CELL_DRAWS = 4000
PLAN_DRAWS = 1000
BOOTSTRAPS = 2000
SEED = 20261107
MINUTES_PER_ROUND = 3

# Frozen. Selection uses time folds up to this week and never re-runs on later ones. Later weeks
# form the locked holdout, which scores the shipped method on data it was never chosen on.
SELECTION_LAST_WEEK = "2026-W45"
# Registered on 2026-11-07, after a local run with Codex rows pooled in had been seen (DESIGN
# section 11). Selection and the headline numbers score only this harness, the population the
# rule was frozen on. Every harness still trains the estimator and is reported on its own.
SELECTION_HARNESS = "claude-code"
LOCKED_MIN_SESSIONS = 20  # sessions with at least est.MIN_SESSION_RUNS completed runs

# Assumptions, not measurements. They stand in for what a person might guess.
HUMAN_HOURS = {
    "bugfix": 4.0,
    "docs": 2.0,
    "feature": 8.0,
    "migration": 16.0,
    "other": 2.0,
    "refactor": 6.0,
    "review": 1.0,
    "tests": 3.0,
}
ROUNDS = {
    "bugfix": 4,
    "docs": 2,
    "feature": 8,
    "migration": 12,
    "other": 3,
    "refactor": 8,
    "review": 2,
    "tests": 4,
}

BASELINES = ("human-guess", "fixed-rounds", "rounds-oracle", "global-median")
ERROR_METRICS = ("mape", "mdape", "male", "pinball")
# The calibration section's levels, labelled in percent. 0.5, 0.8 and 0.9 are the three above.
CALIBRATION_LEVELS = tuple(
    (str(level), level / 100) for level in (10, 20, 30, 40, 50, 60, 70, 80, 90, 95)
)
# The PIT bins' inner edges, 0.1 to 0.9. A PIT equal to an edge falls in the bin above it.
PIT_EDGES = tuple(tenth / 10 for tenth in range(1, 10))
# The last week of published rows when the token definition was fixed. Later weeks are its
# forward test.
TOKENS_PUBLIC_LAST_WEEK = "2026-W49"
TOKEN_SCORES = ("coverage50", "coverage80", "coverage90", "width", "pinball")


@dataclass(frozen=True)
class Forecast:
    p50: float
    p80: float
    p90: float
    actual: float
    session: str
    harness: str = "claude-code"
    # Added in 0.19.0 for the calibration section, from the draws the three quantiles above came
    # from. A forecast that is one number or three has no draws, so these stay empty.
    pit: float | None = None  # share of the simulated durations at or under the actual
    levels: tuple[float, ...] = ()  # the forecast at each of CALIBRATION_LEVELS


@dataclass(frozen=True)
class Fold:
    name: str
    train: list[Row]
    test: list[Row]


def _completed(rows: Sequence[Row]) -> list[Row]:
    return [row for row in rows if row["outcome"] == "completed"]


def _sessions(rows: Sequence[Row]) -> dict[str, list[Row]]:
    groups: dict[str, list[Row]] = defaultdict(list)
    for row in rows:
        groups[row["batch"]].append(row)
    return groups


def session_weeks(rows: Sequence[Row]) -> dict[str, str]:
    """A session belongs to the week of its first run, so it never straddles a split."""
    return {
        batch: min(members, key=lambda r: (r["offset_s"], r["week"]))["week"]
        for batch, members in _sessions(rows).items()
    }


def time_folds(rows: Sequence[Row]) -> list[Fold]:
    """Rolling origin: train on sessions that began in earlier weeks, test on those that began in
    one week. A session brings every run it made, so a fold can train on runs dated after its test
    week."""
    weeks = session_weeks(rows)
    folds = []
    for week in sorted(set(weeks.values())):
        train = [row for row in rows if weeks[row["batch"]] < week]
        test = [row for row in rows if weeks[row["batch"]] == week]
        if len(_completed(train)) >= MIN_TRAIN_ROWS and _completed(test):
            folds.append(Fold(week, train, test))
    return folds


def group_folds(rows: Sequence[Row], field: str, minimum: int) -> list[Fold]:
    """Leave one group out."""
    groups = sorted({row[field] for row in rows if field in row})
    folds = []
    for group in groups:
        test = [row for row in rows if row.get(field) == group]
        train = [row for row in rows if row.get(field) != group]
        if len(test) >= minimum and len(_completed(train)) >= MIN_TRAIN_ROWS:
            folds.append(Fold(group, train, test))
    return folds


def _candidate(method: str, use_size: bool) -> Callable[[Fold, random.Random], list[Forecast]]:
    def predict(fold: Fold, rng: random.Random) -> list[Forecast]:
        model = est.fit(fold.train, method, use_size)
        cache: dict[tuple[str, ...], tuple[list[float], tuple[float, ...]]] = {}
        forecasts = []
        for row in _completed(fold.test):
            query = {name: row[name] for name in ("task_kind", "risk", "model", "size")}
            key = tuple(query.values())
            if key not in cache:
                # The draws `est.cell_quantiles` reads, with the same random calls in the same
                # order, kept so the calibration section can read more than three quantiles.
                draws = est.cell_distribution(model, query, CELL_DRAWS, rng)
                cache[key] = draws, tuple(est.quantile(draws, q) for _, q in CALIBRATION_LEVELS)
            draws, levels = cache[key]
            p50, p80, p90 = (est.quantile(draws, q) for q in est.QUANTILES)
            actual = row["duration_s"]
            pit = bisect.bisect_right(draws, actual) / len(draws)
            forecasts.append(
                Forecast(p50, p80, p90, actual, row["batch"], row["harness"], pit, levels)
            )
        return forecasts

    return predict


def _point(guess: Callable[[Row, float], float]) -> Callable[[Fold, random.Random], list[Forecast]]:
    """A single-number baseline. The same number stands in for every quantile."""

    def predict(fold: Fold, _: random.Random) -> list[Forecast]:
        ordered = sorted(row["duration_s"] for row in _completed(fold.train))
        median = est.quantile(ordered, 0.5)
        forecasts = []
        for row in _completed(fold.test):
            value = guess(row, median)
            forecasts.append(
                Forecast(value, value, value, row["duration_s"], row["batch"], row["harness"])
            )
        return forecasts

    return predict


def _baselines() -> dict[str, Callable[[Fold, random.Random], list[Forecast]]]:
    return {
        "human-guess": _point(lambda row, _: HUMAN_HOURS[row["task_kind"]] * 3600),
        "fixed-rounds": _point(lambda row, _: ROUNDS[row["task_kind"]] * MINUTES_PER_ROUND * 60.0),
        "rounds-oracle": _point(
            lambda row, _: max(row["tool_calls"], 1) * MINUTES_PER_ROUND * 60.0
        ),
        "global-median": _point(lambda _, median: median),
    }


def _pinball(forecast: Forecast, predicted: float, q: float) -> float:
    gap = forecast.actual - predicted
    return max(q * gap, (q - 1) * gap)


def pinball_sum(forecast: Forecast) -> float:
    return (
        _pinball(forecast, forecast.p50, 0.5)
        + _pinball(forecast, forecast.p80, 0.8)
        + _pinball(forecast, forecast.p90, 0.9)
    )


LOG_LEVELS = (("50", 0.5), ("80", 0.8), ("90", 0.9))


def _log_pinball(forecast: Forecast, predicted: float, q: float) -> float:
    """Pinball loss on the log of the duration, so a forecast off by the same factor costs the
    same whatever the run's length."""
    gap = math.log(forecast.actual) - math.log(predicted)
    return max(q * gap, (q - 1) * gap)


def _log_losses(forecasts: Sequence[Forecast], weights: Sequence[float]) -> dict[str, float]:
    total = sum(weights)
    found = {
        f"pinball{label}": sum(
            w * _log_pinball(f, getattr(f, f"p{label}"), q)
            for f, w in zip(forecasts, weights, strict=True)
        )
        / total
        for label, q in LOG_LEVELS
    }
    found["pinball"] = sum(found[f"pinball{label}"] for label, _ in LOG_LEVELS)
    return found


def log_scale(forecasts: dict[str, list[Forecast]], winner: str) -> dict[str, Any]:
    """The shipped method and the baselines scored on the log scale, in both weightings, with
    skill against the global median: one minus the loss over the global median's. Descriptive
    only: from forecasts already drawn, so no random number is used, and it never chooses a
    method or enters the losses list."""
    found: dict[str, Any] = {}
    for name in (winner, *BASELINES):
        items = forecasts[name]
        sizes: dict[str, int] = defaultdict(int)
        for forecast in items:
            sizes[forecast.session] += 1
        weightings = {
            "row": [1.0] * len(items),
            "session": [1.0 / sizes[f.session] for f in items],
        }
        found[name] = {key: _log_losses(items, weights) for key, weights in weightings.items()}
    for name in found:
        for weighting, scores in found[name].items():
            median = found["global-median"][weighting]
            skills = {
                f"skill{key.removeprefix('pinball')}": (
                    1 - scores[key] / median[key] if median[key] else None
                )
                for key in ("pinball50", "pinball80", "pinball90", "pinball")
            }
            scores.update(skills)
    return found


def _weightings(items: Sequence[Forecast]) -> dict[str, list[float]]:
    sizes: dict[str, int] = defaultdict(int)
    for forecast in items:
        sizes[forecast.session] += 1
    return {"row": [1.0] * len(items), "session": [1.0 / sizes[f.session] for f in items]}


def _share(hits: Sequence[bool], weights: Sequence[float]) -> float:
    """The weighted share of forecasts where `hits` holds, in percent."""
    return 100 * (sum(w for hit, w in zip(hits, weights, strict=True) if hit) / sum(weights))


def _deciles(forecasts: dict[str, list[Forecast]], names: Sequence[str]) -> dict[str, Any]:
    """P80 coverage within each tenth of the actual durations, every run counting equally.

    The runs are grouped by their outcome, so this shows where misses fall, not a coverage a
    forecast could promise. A run equal to an edge falls in the decile below it."""
    actuals = sorted(f.actual for f in forecasts[names[0]])
    edges = [est.quantile(actuals, tenth / 10) for tenth in range(1, 10)]
    rows = [0] * 10
    for value in actuals:
        rows[bisect.bisect_left(edges, value)] += 1
    coverage: dict[str, list[float | None]] = {}
    for name in names:
        bins: list[list[bool]] = [[] for _ in range(10)]
        for f in forecasts[name]:
            bins[bisect.bisect_left(edges, f.actual)].append(f.actual <= f.p80)
        coverage[name] = [_share(hits, [1.0] * len(hits)) if hits else None for hits in bins]
    return {"edges": edges, "rows": rows, "coverage80": coverage}


def calibration(forecasts: dict[str, list[Forecast]], winner: str) -> dict[str, Any]:
    """The shipped method's PIT in ten bins and its coverage at ten levels, in both weightings;
    each one-number baseline's coverage, which is the same at every level; and P80 coverage by
    decile of the actual duration for all of them.

    A method gets a PIT and levels only when its forecasts carry the draws they came from. A
    baseline gives one number for every quantile, so it has neither. Descriptive only: from
    forecasts already drawn, so no random number is used, and it never chooses a method or enters
    the losses list."""
    names = (winner, *BASELINES)
    found: dict[str, Any] = {"pit": {}, "levels": {}, "at_point": {}}
    for name in names:
        items = forecasts[name]
        weightings = _weightings(items)
        pits = [f.pit for f in items if f.pit is not None and f.levels]
        if items and len(pits) == len(items):
            bins = [bisect.bisect_right(PIT_EDGES, pit) for pit in pits]
            found["pit"][name] = {
                key: [_share([b == i for b in bins], weights) for i in range(10)]
                for key, weights in weightings.items()
            }
            found["levels"][name] = {
                key: {
                    label: _share([f.actual <= f.levels[i] for f in items], weights)
                    for i, (label, _) in enumerate(CALIBRATION_LEVELS)
                }
                for key, weights in weightings.items()
            }
        elif all(f.p50 == f.p80 == f.p90 for f in items):
            found["at_point"][name] = {
                key: _share([f.actual <= f.p50 for f in items], weights)
                for key, weights in weightings.items()
            }
    found["deciles"] = _deciles(forecasts, names)
    return found


def _weighted_median(pairs: list[tuple[float, float]]) -> float:
    pairs = sorted(pairs)
    half = sum(weight for _, weight in pairs) / 2
    running = 0.0
    for value, weight in pairs:
        running += weight
        if running >= half:
            return value
    return pairs[-1][0]


def metrics(forecasts: Sequence[Forecast], weights: Sequence[float]) -> dict[str, float]:
    """Accuracy, calibration and sharpness. Width sits beside coverage, because a method can
    earn perfect coverage with absurdly wide ranges."""
    total = sum(weights)

    def mean(values: Sequence[float]) -> float:
        return sum(v * w for v, w in zip(values, weights, strict=True)) / total

    percentage = [abs(f.p50 - f.actual) / f.actual for f in forecasts]
    return {
        "mape": 100 * mean(percentage),
        "mdape": 100 * _weighted_median(list(zip(percentage, weights, strict=True))),
        "male": mean([abs(math.log(f.p50 / f.actual)) for f in forecasts]),
        "coverage50": 100 * mean([float(f.actual <= f.p50) for f in forecasts]),
        "coverage80": 100 * mean([float(f.actual <= f.p80) for f in forecasts]),
        "coverage90": 100 * mean([float(f.actual <= f.p90) for f in forecasts]),
        "pinball": mean([pinball_sum(f) for f in forecasts]),
        "width": _weighted_median(
            [(f.p90 / f.p50, w) for f, w in zip(forecasts, weights, strict=True)]
        ),
        # Added in 0.2.1 for the portable prompt. The same forecasts, no new random draw.
        "width80": _weighted_median(
            [(f.p80 / f.p50, w) for f, w in zip(forecasts, weights, strict=True)]
        ),
    }


def both_weightings(forecasts: Sequence[Forecast]) -> dict[str, dict[str, float]]:
    sizes: dict[str, int] = defaultdict(int)
    for forecast in forecasts:
        sizes[forecast.session] += 1
    return {
        "row": metrics(forecasts, [1.0] * len(forecasts)),
        "session": metrics(forecasts, [1.0 / sizes[f.session] for f in forecasts]),
    }


def session_means(
    forecasts: Sequence[Forecast], value: Callable[[Forecast], float]
) -> dict[str, float]:
    """One value per session, so a session-weighted metric is the plain mean of these."""
    groups: dict[str, list[float]] = defaultdict(list)
    for forecast in forecasts:
        groups[forecast.session].append(value(forecast))
    return {session: statistics.fmean(values) for session, values in groups.items()}


def session_losses(forecasts: Sequence[Forecast]) -> dict[str, float]:
    """The primary metric, one value per session."""
    return session_means(forecasts, pinball_sum)


def _covered(level: str) -> Callable[[Forecast], float]:
    return lambda f: 100.0 * (f.actual <= getattr(f, level))


def difference_interval(
    a: dict[str, float], b: dict[str, float], rng: random.Random
) -> tuple[float, float]:
    """95% cluster bootstrap interval for mean(a) - mean(b), resampling whole sessions."""
    sessions = sorted(a)
    gaps = [a[session] - b[session] for session in sessions]
    means = sorted(statistics.fmean(rng.choices(gaps, k=len(gaps))) for _ in range(BOOTSTRAPS))
    return est.quantile(means, 0.025), est.quantile(means, 0.975)


def mean_interval(values: dict[str, float], rng: random.Random) -> list[float]:
    """95% cluster bootstrap interval for the mean of one value per session."""
    return list(difference_interval(values, dict.fromkeys(values, 0.0), rng))


def intervals(
    forecasts: dict[str, list[Forecast]], winner: str, rivals: Sequence[str], rng: random.Random
) -> dict[str, Any]:
    """Session-bootstrap intervals for the shipped method's numbers, and for each rival's
    pinball loss minus ours. A gap interval above zero means the rival really is worse."""
    ours = forecasts[winner]
    losses = session_losses(ours)
    result: dict[str, Any] = {
        level: mean_interval(session_means(ours, _covered(f"p{level[-2:]}")), rng)
        for level in ("coverage50", "coverage80", "coverage90")
    }
    result["pinball"] = mean_interval(losses, rng)
    result["rival_minus_ours"] = {
        name: list(difference_interval(session_losses(forecasts[name]), losses, rng))
        for name in rivals
    }
    return result


def select(forecasts: dict[str, list[Forecast]], rng: random.Random) -> dict[str, Any]:
    """Apply the pre-registered rule. `est.METHODS` is ordered simplest first."""
    losses = {method.name: session_losses(forecasts[method.name]) for method in est.METHODS}
    means = {name: statistics.fmean(values.values()) for name, values in losses.items()}
    best = min(means, key=lambda name: means[name])
    intervals = {name: difference_interval(losses[name], losses[best], rng) for name in means}
    winner = next(
        name for name in means if name == best or intervals[name][0] <= 0 <= intervals[name][1]
    )
    return {
        "primary_metric": "session-weighted pinball loss, summed over 0.5, 0.8 and 0.9",
        "loss": means,
        "difference_from_best": {name: list(intervals[name]) for name in means},
        "lowest_loss": best,
        "winner": winner,
    }


def _forecast_folds(
    folds: Sequence[Fold], use_size: bool, seed: int
) -> dict[str, list[list[Forecast]]]:
    """Forecasts per method and per fold. Each method draws from one stream across the folds in
    order, so appending later folds never changes the forecasts for earlier ones."""
    predictors = {m.name: _candidate(m.name, use_size) for m in est.METHODS}
    predictors.update(_baselines())
    forecasts: dict[str, list[list[Forecast]]] = {}
    for name, predict in predictors.items():
        rng = random.Random(f"{seed}:{name}:{use_size}")
        forecasts[name] = [predict(fold, rng) for fold in folds]
    return forecasts


def _pooled(per_fold: dict[str, list[list[Forecast]]], picked: range) -> dict[str, list[Forecast]]:
    return {name: [item for i in picked for item in folds[i]] for name, folds in per_fold.items()}


def _evaluate(
    folds: Sequence[Fold], use_size: bool, seed: int
) -> tuple[dict[str, list[Forecast]], dict[str, dict[str, dict[str, float]]]]:
    forecasts = _pooled(_forecast_folds(folds, use_size, seed), range(len(folds)))
    return forecasts, {name: both_weightings(items) for name, items in forecasts.items()}


def by_week(
    folds: Sequence[Fold],
    per_fold: dict[str, list[list[Forecast]]],
    winner: str,
    last: str,
    seed: int,
) -> list[dict[str, Any]]:
    """The shipped method fold by fold, because a pooled coverage can hide weeks that miss in
    both directions.

    Each week's per-session P80 coverage carries a session-bootstrap interval drawn from a
    stream named for that week, so adding a week never moves another week's interval."""
    weeks = []
    for i, fold in enumerate(folds):
        if not per_fold[winner][i]:
            continue  # a later week may hold no session of the selection harness
        ours = both_weightings(per_fold[winner][i])
        median = both_weightings(per_fold["global-median"][i])["session"]
        covered = session_means(per_fold[winner][i], _covered("p80"))
        rng = random.Random(f"{seed}:week-coverage:{fold.name}")
        weeks.append(
            {
                "week": fold.name,
                "period": "selection" if fold.name <= last else "locked",
                "sessions": len({f.session for f in per_fold[winner][i]}),
                "rows": len(per_fold[winner][i]),
                "coverage80_session": ours["session"]["coverage80"],
                "coverage80_row": ours["row"]["coverage80"],
                "width": ours["session"]["width"],
                "pinball": ours["session"]["pinball"],
                "median_pinball": median["pinball"],
                "coverage80_session_interval": mean_interval(covered, rng),
            }
        )
    return weeks


def plan_forecasts(
    folds: Sequence[Fold], method: str, seed: int, harness: str | None = None
) -> dict[str, list[Forecast]]:
    """Treat each held-out session as a plan and predict how long it took, end to end.

    Real dependencies are not recorded, so the critical path falls back to the longest run, and
    the observed peak concurrency stands in for the cap. That peak is itself an outcome, so this
    tests the throughput and session terms, not dependency planning.

    With `harness`, only that harness's sessions are scored. Training keeps every row.
    """
    ours: list[Forecast] = []
    naive: list[Forecast] = []
    for fold in folds:
        model = est.fit(fold.train, method)
        median = est.quantile(sorted(r["duration_s"] for r in _completed(fold.train)), 0.5)
        for batch, members in sorted(_sessions(_completed(fold.test)).items()):
            if len(members) < est.MIN_SESSION_RUNS:
                continue
            if harness is not None and members[0]["harness"] != harness:
                continue
            tasks = [
                est.Task(str(i), row["task_kind"], row["risk"], model=row["model"])
                for i, row in enumerate(members)
            ]
            cap = max(row["parallel_agents"] for row in members)
            plan = est.estimate(model, tasks, cap, PLAN_DRAWS, seed)
            first = min(row["offset_s"] for row in members)
            actual = max(row["offset_s"] + row["duration_s"] for row in members) - first
            actual = max(actual, 1)
            ours.append(Forecast(plan.p50, plan.p80, plan.p90, actual, batch))
            guess = median * len(members) / cap
            naive.append(Forecast(guess, guess, guess, actual, batch))
    return {"agentpace": ours, "sum-of-medians": naive}


def _losses(
    scheme: str, track: str, results: dict[str, dict[str, dict[str, float]]], winner: str
) -> list[dict[str, Any]]:
    """Every place a baseline beat the shipped method. Generated, so it cannot be edited out."""
    entries = []
    ours = results[winner]
    for weighting in ("row", "session"):
        for baseline in BASELINES:
            theirs = results[baseline][weighting]
            for metric in ERROR_METRICS:
                if theirs[metric] < ours[weighting][metric]:
                    entries.append(
                        {
                            "split": scheme,
                            "track": track,
                            "weighting": weighting,
                            "metric": metric,
                            "baseline": baseline,
                            "baseline_value": theirs[metric],
                            "agentpace_value": ours[weighting][metric],
                        }
                    )
            gap_theirs = abs(theirs["coverage80"] - 80)
            gap_ours = abs(ours[weighting]["coverage80"] - 80)
            if gap_theirs < gap_ours:
                entries.append(
                    {
                        "split": scheme,
                        "track": track,
                        "weighting": weighting,
                        "metric": "coverage80",
                        "baseline": baseline,
                        "baseline_value": theirs["coverage80"],
                        "agentpace_value": ours[weighting]["coverage80"],
                    }
                )
    return entries


def dataset_summary(rows: Sequence[Row]) -> dict[str, Any]:
    completed = _completed(rows)
    sessions = _sessions(rows)
    largest = sorted((len(members) for members in sessions.values()), reverse=True)
    project_sizes: dict[str, int] = defaultdict(int)
    for row in rows:
        project_sizes[row.get("project", "")] += 1
    return {
        "rows": len(rows),
        "completed": len(completed),
        "contributors": len({row["contributor"] for row in rows}),
        "projects": len({row["project"] for row in rows if "project" in row}),
        "sessions": len(sessions),
        "weeks": sorted({row["week"] for row in rows}),
        "top_project_share": 100 * max(project_sizes.values()) / len(rows),
        "top_three_session_share": 100 * sum(largest[:3]) / len(rows),
    }


def harness_summary(
    rows: Sequence[Row], forecasts: dict[str, list[Forecast]], winner: str
) -> dict[str, Any]:
    """Each harness on its own, from forecasts already drawn, so no random number is used.

    The estimator does not use the harness. This shows how each one fares before anyone
    pools them, which is the check a harness term would have to pass."""
    completed = _completed(rows)
    dataset = {
        harness: {
            "rows": sum(row["harness"] == harness for row in rows),
            "completed": sum(row["harness"] == harness for row in completed),
            "sessions": len({row["batch"] for row in rows if row["harness"] == harness}),
        }
        for harness in sorted({row["harness"] for row in rows})
    }
    selection: dict[str, Any] = {}
    for harness in dataset:
        ours = [f for f in forecasts[winner] if f.harness == harness]
        median = [f for f in forecasts["global-median"] if f.harness == harness]
        if not ours:
            continue
        mine, theirs = both_weightings(ours), both_weightings(median)
        selection[harness] = {
            "sessions": len({f.session for f in ours}),
            "rows": len(ours),
            "pinball": mine["session"]["pinball"],
            "median_pinball": theirs["session"]["pinball"],
            "coverage80_session": mine["session"]["coverage80"],
            "coverage80_row": mine["row"]["coverage80"],
            "width": mine["session"]["width"],
        }
    return {"dataset": dataset, "selection_folds": selection}


def harness_methods(forecasts: dict[str, list[Forecast]]) -> dict[str, Any]:
    """Every candidate and the global median, per harness, at task level. The forward test
    for a harness the selection does not score: from forecasts already drawn, so no random
    number is used."""
    names = [method.name for method in est.METHODS] + ["global-median"]
    result: dict[str, Any] = {}
    for harness in sorted({f.harness for f in forecasts[names[0]]}):
        scores = {}
        for name in names:
            items = [f for f in forecasts[name] if f.harness == harness]
            found = both_weightings(items)["session"]
            scores[name] = {
                "pinball": found["pinball"],
                "coverage80": found["coverage80"],
                "width": found["width"],
            }
        items = [f for f in forecasts[names[0]] if f.harness == harness]
        result[harness] = {
            "sessions": len({f.session for f in items}),
            "rows": len(items),
            "methods": scores,
        }
    return result


def _project_order(
    folds: Sequence[Fold], per_fold: dict[str, list[list[Forecast]]], winner: str
) -> list[int]:
    """Fold indexes, most held-out sessions first, then most rows, then pseudonym, so the
    order never depends on how folds were listed. Folds with no completed run are left out."""
    sizes = {
        i: (len({f.session for f in per_fold[winner][i]}), len(per_fold[winner][i]), fold.name)
        for i, fold in enumerate(folds)
        if per_fold[winner][i]
    }
    return sorted(sizes, key=lambda i: (-sizes[i][0], -sizes[i][1], sizes[i][2]))


def by_project(
    folds: Sequence[Fold], per_fold: dict[str, list[list[Forecast]]], winner: str
) -> list[dict[str, Any]]:
    """Each held-out project on its own, from forecasts already drawn, so no random number is
    used. Listed in rank order and never by pseudonym: the rank is the label."""
    result = []
    for i in _project_order(folds, per_fold, winner):
        ours, median = per_fold[winner][i], per_fold["global-median"][i]
        mine, theirs = both_weightings(ours), both_weightings(median)
        result.append(
            {
                "harness": ", ".join(sorted({row["harness"] for row in folds[i].test})),
                "sessions": len({f.session for f in ours}),
                "rows": len(ours),
                "pinball": mine["session"]["pinball"],
                "median_pinball": theirs["session"]["pinball"],
                "coverage80_session": mine["session"]["coverage80"],
                "coverage80_row": mine["row"]["coverage80"],
                "width": mine["session"]["width"],
            }
        )
    return result


def without_largest(
    folds: Sequence[Fold], per_fold: dict[str, list[list[Forecast]]], winner: str
) -> dict[str, Any]:
    """The project split's session-weighted pinball with and without the project holding the
    most held-out sessions, so one project's vote is visible. From forecasts already drawn."""
    order = _project_order(folds, per_fold, winner)
    largest = order[0]
    candidates = [method.name for method in est.METHODS]
    names = [*candidates, "global-median"]

    def loss(name: str, kept: Sequence[int]) -> float:
        items = [f for i in kept for f in per_fold[name][i]]
        return both_weightings(items)["session"]["pinball"]

    rest = [i for i in order if i != largest]
    without = {name: loss(name, rest) for name in names}
    with_it = {name: loss(name, order) for name in candidates}
    return {
        "project": 1,
        "harness": ", ".join(sorted({row["harness"] for row in folds[largest].test})),
        "sessions": len({f.session for f in per_fold[winner][largest]}),
        "of_sessions": len({f.session for i in order for f in per_fold[winner][i]}),
        "loss": without,
        "lowest": min(candidates, key=lambda name: without[name]),
        "lowest_with_it": min(candidates, key=lambda name: with_it[name]),
    }


def project_rows(
    folds: Sequence[Fold], per_fold: dict[str, list[list[Forecast]]], winner: str
) -> dict[str, Any]:
    """Each project alone and, when at least two have completed runs, the split without the
    largest. With only one, dropping it would leave nothing to score."""
    rows = by_project(folds, per_fold, winner)
    result: dict[str, Any] = {"by_project": rows}
    if len(rows) >= 2:
        result["without_largest"] = without_largest(folds, per_fold, winner)
    return result


def _locked_holdout(
    locked: Sequence[Fold],
    forecasts: dict[str, list[Forecast]],
    winner: str,
    seed: int,
    harness: str | None = None,
    everyone: dict[str, list[Forecast]] | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Score the shipped method on weeks after selection. Nothing here feeds back into it.

    The headline scores `harness`, as selection does. `everyone` adds each harness at task
    level, whatever the headline status, so a harness selection never scored is tested here."""
    plans = plan_forecasts(locked, winner, seed, harness)
    qualifying = len(plans["agentpace"])
    base: dict[str, Any] = {
        "folds": [fold.name for fold in locked],
        "min_sessions": LOCKED_MIN_SESSIONS,
        "qualifying_sessions": qualifying,
    }
    if everyone is not None and everyone[winner]:
        base["by_harness"] = harness_methods(everyone)
    if qualifying < LOCKED_MIN_SESSIONS:
        status = (
            f"not enough data ({qualifying} of {LOCKED_MIN_SESSIONS} sessions with "
            f"{est.MIN_SESSION_RUNS}+ runs)"
        )
        return {**base, "status": status}, []
    names = [winner, *BASELINES]
    results = {name: both_weightings(forecasts[name]) for name in names}
    rng = random.Random(f"{seed}:locked-intervals")
    locked_result = {
        **base,
        "status": "ok",
        "rows": len(forecasts[winner]),
        "tracks": {"pre-run": results},
        "intervals": intervals(forecasts, winner, BASELINES, rng),
        "plans": {name: both_weightings(items)["row"] for name, items in plans.items()},
        "log_scale": log_scale(forecasts, winner),
    }
    return locked_result, _losses("locked", "pre-run", results, winner)


def _of_harness(forecasts: list[Forecast], harness: str | None) -> list[Forecast]:
    return forecasts if harness is None else [f for f in forecasts if f.harness == harness]


def _pooled_selection(
    everyone: dict[str, list[Forecast]], harnesses: Sequence[str], seed: int
) -> dict[str, Any]:
    """The same rule over every harness at once, printed for the record and never shipped.
    Its own random stream, so it moves no other number."""
    if len(harnesses) < 2:
        return {"status": f"same as above ({len(harnesses)} harness)"}
    result = select(everyone, random.Random(f"{seed}:pooled-selection"))
    result["status"] = "ok"
    result["baselines"] = {
        name: both_weightings(everyone[name])["session"]["pinball"] for name in BASELINES
    }
    return result


def _plan_losses(split: str, results: dict[str, dict[str, float]]) -> list[dict[str, Any]]:
    ours = results["agentpace"]
    theirs = results["sum-of-medians"]
    return [
        {
            "split": split,
            "track": "whole sessions",
            "weighting": "session",
            "metric": metric,
            "baseline": "sum-of-medians",
            "baseline_value": theirs[metric],
            "agentpace_value": ours[metric],
        }
        for metric in ("mape", "mdape", "male", "pinball")
        if theirs[metric] < ours[metric]
    ]


def _qualifying(rows: Sequence[Row], harness: str | None) -> dict[str, list[Row]]:
    """The sessions `plan_forecasts` scores: completed runs per batch, at least
    `est.MIN_SESSION_RUNS` of them, of `harness` when one is given."""
    return {
        batch: members
        for batch, members in _sessions(_completed(rows)).items()
        if len(members) >= est.MIN_SESSION_RUNS
        and (harness is None or members[0]["harness"] == harness)
    }


def project_plan_folds(rows: Sequence[Row], harness: str | None) -> list[Fold]:
    """Leave one project out, for whole sessions. Training is every row outside the project,
    from every harness and every week, minus any row of a session that also runs inside it.
    A project is kept when it holds a qualifying session and enough completed runs lie outside."""
    folds = []
    for fold in group_folds(rows, "project", 1):
        if not fold.name or not _qualifying(fold.test, harness):
            continue
        held = {row["batch"] for row in fold.test}
        train = [row for row in fold.train if row["batch"] not in held]
        if len(_completed(train)) >= MIN_TRAIN_ROWS:
            folds.append(Fold(fold.name, train, fold.test))
    return folds


def _project_plan_row(fold: Fold, forecasts: dict[str, list[Forecast]]) -> dict[str, Any]:
    ours, naive = forecasts["agentpace"], forecasts["sum-of-medians"]
    scored = {f.session for f in ours}
    mine = both_weightings(ours)["row"]
    return {
        "sessions": len(scored),
        "runs": sum(1 for row in _completed(fold.test) if row["batch"] in scored),
        "train_rows": len(_completed(fold.train)),
        "within50": sum(f.actual <= f.p50 for f in ours),
        "within80": sum(f.actual <= f.p80 for f in ours),
        "within90": sum(f.actual <= f.p90 for f in ours),
        "pinball": mine["pinball"],
        "naive_pinball": both_weightings(naive)["row"]["pinball"],
        "width": mine["width"],
    }


def project_plans(
    rows: Sequence[Row], winner: str, seed: int, harness: str | None
) -> dict[str, Any]:
    """The whole-session test with one project held out at a time instead of later weeks.

    Retrospective: training includes later weeks. Each plan seeds its own generator, so the
    forecasts consume no shared stream, and the intervals draw from a stream of their own. Each
    session is one forecast, so only the row weighting is reported. It never chooses anything."""
    folds = project_plan_folds(rows, harness)
    if len(folds) < 2:
        return {
            "status": "could not run (fewer than 2 projects with a qualifying session)",
            "label": "oracle-structure",
        }
    per_fold = [plan_forecasts([fold], winner, seed, harness) for fold in folds]
    names = list(per_fold[0])
    pooled = {name: [f for found in per_fold for f in found[name]] for name in names}
    entries = [_project_plan_row(fold, found) for fold, found in zip(folds, per_fold, strict=True)]
    # Most held-out sessions first, then most runs, then pseudonym. The pseudonym is not stored.
    order = sorted(
        range(len(folds)),
        key=lambda i: (-entries[i]["sessions"], -entries[i]["runs"], folds[i].name),
    )
    rest = order[1:]
    rng = random.Random(f"{seed}:project-plan-intervals")
    return {
        "status": "ok",
        "label": "oracle-structure",
        "harness": harness or "all",
        "min_train_rows": MIN_TRAIN_ROWS,
        "folds": len(folds),
        "sessions": len(pooled["agentpace"]),
        "results": {name: both_weightings(items)["row"] for name, items in pooled.items()},
        "intervals": intervals(pooled, "agentpace", ["sum-of-medians"], rng),
        "by_project": [entries[i] for i in order],
        "without_largest": {
            "project": 1,
            "sessions": entries[order[0]]["sessions"],
            "of_sessions": len(pooled["agentpace"]),
            "results": {
                name: both_weightings([f for i in rest for f in per_fold[i][name]])["row"]
                for name in names
            },
        },
    }


def token_forecasts(
    folds: Sequence[Fold], seed: int, harness: str | None = None
) -> tuple[dict[str, list[Forecast]], dict[str, list[Forecast]], list[str]]:
    """Token forecasts per run and per whole session, each beside the global median.

    Each fold fits `tok.fit` on its training rows. A held-out run is a one-task plan; a held-out
    session with at least `est.MIN_SESSION_RUNS` scored runs is a plan of those runs, and its
    actual is their sum. Only completed runs that recorded tokens are scored, of `harness` when
    one is given. The global median is the training median per run, times the runs for a session.
    Every plan seeds its own `f"{seed}:tokens"` stream, as `tok.forecast` does, so no duration
    stream is touched. A fold whose training rows hold too few recorded runs is skipped, and so
    is one with no run to score; the names of the folds fitted and scored are returned last."""
    runs: dict[str, list[Forecast]] = {"agentpace": [], "global-median": []}
    names: list[str] = []
    sessions: dict[str, list[Forecast]] = {"agentpace": [], "global-median": []}
    for fold in folds:
        try:
            model = tok.fit(fold.train)
        except ValueError:
            continue
        trained = sorted(float(row["tokens"]) for row in fold.train if tok.recorded(row))
        median = est.quantile(trained, 0.5)
        scored = [
            row
            for row in fold.test
            if tok.recorded(row) and (harness is None or row["harness"] == harness)
        ]
        if not scored:
            continue
        names.append(fold.name)
        cache: dict[tuple[str, ...], tok.TokenRange] = {}
        for row in scored:
            key = (row["task_kind"], row["risk"], row["model"])
            if key not in cache:
                task = est.Task("1", row["task_kind"], row["risk"], model=row["model"])
                cache[key] = tok.range_from(model, [task], seed, CELL_DRAWS)
            found = cache[key]
            actual = float(row["tokens"])
            runs["agentpace"].append(
                Forecast(found.p50, found.p80, found.p90, actual, row["batch"], row["harness"])
            )
            runs["global-median"].append(
                Forecast(median, median, median, actual, row["batch"], row["harness"])
            )
        for batch, members in sorted(_sessions(scored).items()):
            if len(members) < est.MIN_SESSION_RUNS:
                continue
            tasks = [
                est.Task(str(i), row["task_kind"], row["risk"], model=row["model"])
                for i, row in enumerate(members)
            ]
            found = tok.range_from(model, tasks, seed, PLAN_DRAWS)
            actual = float(sum(row["tokens"] for row in members))
            sessions["agentpace"].append(Forecast(found.p50, found.p80, found.p90, actual, batch))
            guess = median * len(members)
            sessions["global-median"].append(Forecast(guess, guess, guess, actual, batch))
    return runs, sessions, names


def _token_scores(
    forecasts: dict[str, list[Forecast]], weightings: Sequence[str], rng: random.Random
) -> dict[str, Any]:
    results = {
        name: {
            weighting: {key: found[key] for key in TOKEN_SCORES}
            for weighting, found in both_weightings(items).items()
            if weighting in weightings
        }
        for name, items in forecasts.items()
    }
    return {
        "results": results,
        "intervals": intervals(forecasts, "agentpace", ["global-median"], rng),
    }


def token_period(
    folds: Sequence[Fold], seed: int, harness: str | None, period: str
) -> dict[str, Any]:
    """Per-run and whole-session token scores over `folds`, each interval on a stream of its own.
    Only the folds fitted and scored are listed."""
    runs, sessions, names = token_forecasts(folds, seed, harness)
    found: dict[str, Any] = {"folds": names}
    if not runs["agentpace"]:
        return {**found, "status": "could not run (no scored run recorded tokens)"}
    found["status"] = "ok"
    found["runs"] = {
        "rows": len(runs["agentpace"]),
        "sessions": len({f.session for f in runs["agentpace"]}),
        **_token_scores(
            runs, ("row", "session"), random.Random(f"{seed}:tokens-intervals:{period}:runs")
        ),
    }
    if not sessions["agentpace"]:
        found["sessions"] = {"sessions": 0}
        return found
    found["sessions"] = {
        "sessions": len(sessions["agentpace"]),
        **_token_scores(
            sessions, ("row",), random.Random(f"{seed}:tokens-intervals:{period}:sessions")
        ),
    }
    return found


def token_medians(rows: Sequence[Row]) -> dict[str, float]:
    """The median run's tokens per harness, over the runs a token fit could use, by harness
    name. Each harness's reader counts tokens its own way, so the report prints these side by
    side. Counting only: no random number is used."""
    counts: dict[str, list[float]] = defaultdict(list)
    for row in rows:
        if tok.recorded(row):
            counts[row["harness"]].append(float(row["tokens"]))
    return {name: est.quantile(sorted(counts[name]), 0.5) for name in sorted(counts)}


def token_shared_models(rows: Sequence[Row]) -> list[str]:
    """Models with runs a token fit could use from more than one harness, by name. Where there
    is none, the model level keeps each harness's counts apart."""
    harnesses: dict[str, set[str]] = defaultdict(set)
    for row in rows:
        if tok.recorded(row):
            harnesses[row["model"]].add(row["harness"])
    return sorted(model for model, found in harnesses.items() if len(found) > 1)


def token_report(
    time: Sequence[Fold],
    locked: Sequence[Fold],
    locked_status: str,
    seed: int,
    harness: str | None,
    rows: Sequence[Row],
) -> dict[str, Any]:
    """The token range scored on the folds the durations use. Descriptive only: it never
    chooses anything and never enters the losses list. The holdout's entry follows its status,
    as every other holdout number does. The medians per harness were added last, after the
    scores had been published, so no earlier key moves."""
    found: dict[str, Any] = {
        "method": tok.METHOD,
        "harness": harness or "all",
        "public_last_week": TOKENS_PUBLIC_LAST_WEEK,
        "forward_weeks": [
            fold.name for fold in [*time, *locked] if fold.name > TOKENS_PUBLIC_LAST_WEEK
        ],
        "time": token_period(time, seed, harness, "time"),
    }
    if locked_status == "ok":
        found["locked"] = token_period(locked, seed, harness, "locked")
    found["medians"] = token_medians(rows)
    shared = token_shared_models(rows)
    if shared:
        found["shared_models"] = shared  # only when some model is shared, so no key moves
    return found


def run(
    rows: Sequence[Row], seed: int = SEED, selection_last_week: str = SELECTION_LAST_WEEK
) -> dict[str, Any]:
    """Everything `docs/backtest.md` reports."""
    usable = [dict(row) for row in rows]
    for row in usable:
        row.setdefault("project", "")
    every_week = time_folds(usable)
    time = [fold for fold in every_week if fold.name <= selection_last_week]
    locked = [fold for fold in every_week if fold.name > selection_last_week]
    if not time:
        raise ValueError("not enough weeks of data for a time split")
    harnesses = sorted({row["harness"] for row in rows})
    # The population the rule was frozen on. A dataset without it, such as one person's Codex
    # rows, has a single harness, and selection scores all of it.
    population = SELECTION_HARNESS if SELECTION_HARNESS in harnesses else None
    every_fold = _forecast_folds([*time, *locked], use_size=False, seed=seed)
    per_fold = {
        name: [_of_harness(fold, population) for fold in folds]
        for name, folds in every_fold.items()
    }
    forecasts = _pooled(per_fold, range(len(time)))
    everyone = _pooled(every_fold, range(len(time)))
    pre_run = {name: both_weightings(items) for name, items in forecasts.items()}
    selection = select(forecasts, random.Random(seed))
    selection["last_week"] = selection_last_week
    selection["harness"] = population or "all"
    winner = selection["winner"]
    oracle_forecasts, _ = _evaluate(time, use_size=True, seed=seed)
    oracle = {
        name: both_weightings(_of_harness(items, population))
        for name, items in oracle_forecasts.items()
    }
    report: dict[str, Any] = {
        "seed": seed,
        "dataset": dataset_summary(rows),
        "selection": selection,
        "pooled_selection": _pooled_selection(everyone, harnesses, seed),
        "splits": {
            "time": {
                "status": "ok",
                "folds": [fold.name for fold in time],
                "rows": len(forecasts[winner]),
                "tracks": {"pre-run": pre_run, "oracle-size": oracle},
                "intervals": intervals(
                    forecasts, winner, BASELINES, random.Random(f"{seed}:intervals")
                ),
                "by_week": by_week([*time, *locked], per_fold, winner, selection_last_week, seed),
                "log_scale": log_scale(forecasts, winner),
            }
        },
    }
    report_losses = _losses("time", "pre-run", pre_run, winner)
    report_losses += _losses("time", "oracle-size", oracle, winner)
    # Added in 0.19.0 as the report's last key, so no earlier key moves. The holdout's entry
    # follows its status, as every other holdout number does.
    calibrated = {"time": calibration(forecasts, winner)}
    if locked:
        later = range(len(time), len(time) + len(locked))
        held = _pooled(per_fold, later)
        report["locked"], locked_losses = _locked_holdout(
            locked,
            held,
            winner,
            seed,
            population,
            _pooled(every_fold, later),
        )
        if report["locked"]["status"] == "ok":
            calibrated["locked"] = calibration(held, winner)
    else:
        report["locked"] = {
            "status": f"not enough data (no weeks after {selection_last_week} yet)",
            "folds": [],
            "min_sessions": LOCKED_MIN_SESSIONS,
            "qualifying_sessions": 0,
        }
        locked_losses = []

    projects = group_folds(usable, "project", MIN_PROJECT_ROWS)
    projects = [fold for fold in projects if fold.name]
    if len(projects) >= 2:
        # The same draws `_evaluate` makes, kept per fold so each project can be shown alone.
        per_project = _forecast_folds(projects, use_size=False, seed=seed)
        held_out = _pooled(per_project, range(len(projects)))
        project_results = {name: both_weightings(items) for name, items in held_out.items()}
        report["splits"]["project"] = {
            "status": "ok",
            "folds": len(projects),
            "rows": len(held_out[winner]),
            "tracks": {"pre-run": project_results},
            **project_rows(projects, per_project, winner),
        }
        report_losses += _losses("project", "pre-run", project_results, winner)
    else:
        report["splits"]["project"] = {"status": "could not run (fewer than 2 usable projects)"}

    contributors = len({row["contributor"] for row in rows})
    if contributors >= 2:
        groups = group_folds(usable, "contributor", 1)
        held_out, contributor_results = _evaluate(groups, use_size=False, seed=seed)
        report["splits"]["contributor"] = {
            "status": "ok",
            "folds": len(groups),
            "rows": len(held_out[winner]),
            "tracks": {"pre-run": contributor_results},
        }
        report_losses += _losses("contributor", "pre-run", contributor_results, winner)
    else:
        report["splits"]["contributor"] = {"status": f"could not run ({contributors} contributor)"}

    if len(harnesses) >= 2:
        groups = group_folds(usable, "harness", 1)
        held_out, harness_results = _evaluate(groups, use_size=False, seed=seed)
        report["splits"]["harness"] = {
            "status": "ok",
            "folds": len(groups),
            "rows": len(held_out[winner]),
            "tracks": {"pre-run": harness_results},
        }
        report_losses += _losses("harness", "pre-run", harness_results, winner)
    else:
        report["splits"]["harness"] = {"status": f"could not run ({len(harnesses)} harness)"}
    report["harness"] = harness_summary(rows, everyone, winner)

    plans = plan_forecasts(time, winner, seed, population)
    report["plans"] = {
        "label": "oracle-structure",
        "sessions": len(plans["agentpace"]),
        "results": {name: both_weightings(items)["row"] for name, items in plans.items()},
        "intervals": intervals(
            plans, "agentpace", ["sum-of-medians"], random.Random(f"{seed}:plan-intervals")
        ),
    }
    report["project_plans"] = project_plans(usable, winner, seed, population)
    report_losses += _plan_losses("time", report["plans"]["results"])
    if report["project_plans"]["status"] == "ok":
        report_losses += _plan_losses("project", report["project_plans"]["results"])
    if report["locked"]["status"] == "ok":
        locked_losses += _plan_losses("locked", report["locked"]["plans"])
    # Added in 0.19.0 just before the losses, so no earlier key moves and the calibration stays
    # last. Fitted on copies of the rows with tokens as the target, so no duration number moves.
    report["tokens"] = token_report(
        time, locked, report["locked"]["status"], seed, population, rows
    )
    report["losses"] = report_losses + locked_losses
    report["calibration"] = calibrated
    return report
