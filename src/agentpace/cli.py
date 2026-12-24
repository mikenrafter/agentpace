"""Command line interface."""

from __future__ import annotations

import argparse
import dataclasses
import errno
import io
import json
import os
import sys
from collections.abc import Sequence
from contextlib import suppress
from pathlib import Path
from typing import Any

from agentpace import (
    __version__,
    backtest,
    claims,
    clock,
    convert,
    estimate,
    exclusions,
    forecasts,
    ingest,
    own,
    paths,
    prs,
    pseudonym,
    render,
    report,
    schema,
    share,
    site,
    tokens,
    turns,
    validate,
)
from agentpace.adapters import ADAPTERS, EXPERIMENTAL, get_adapter
from agentpace.cache import RunCache


def _kind_map(pairs: Sequence[str]) -> dict[str, str]:
    allowed = schema.enum("task_kind")
    mapping: dict[str, str] = {}
    for pair in pairs:
        name, separator, kind = pair.partition("=")
        if not separator or kind not in allowed:
            raise ValueError(f"--kind-map expects name=kind, with kind one of {allowed}")
        mapping[name] = kind
    return mapping


def _ingest_into_store(
    args: argparse.Namespace,
    path: Path,
    wait_s: float,
    found: list[clock.StoreCap] | None = None,
) -> tuple[ingest.IngestReport, int]:
    """Ingest into the rows file, which keeps one idle cap. The cap is checked under the lock and
    before anything is parsed, cached or created, so a refused ingest changes nothing. The cap
    the rows file had is appended to `found` when given."""
    clock.check_cap(args.idle_cap)
    adapter = get_adapter(args.source)
    out = Path(args.out) if args.out else paths.local_runs()
    with ingest.store_lock(out, wait_s=wait_s):
        cap = clock.store_cap(out)
        clock.admit(cap, args.idle_cap, out.name)
        if found is not None:
            found.append(cap)
        secret = pseudonym.load_secret(paths.home())
        labels = ingest.load_labels(paths.labels_file())
        # A non-default idle cap changes durations and keys, so it neither reads nor feeds the
        # cache.
        cache = (
            RunCache(paths.cache_file(adapter.name), adapter.name, adapter.version, args.idle_cap)
            if args.idle_cap == ingest.DEFAULT_IDLE_CAP_S
            else None
        )
        rows, report = ingest.ingest(
            adapter, path, secret, args.idle_cap, _kind_map(args.kind_map), labels, cache=cache
        )
        # The note goes first: a crash before the rows leaves a note beside no row, which pins
        # nothing.
        if cap.note_due:
            clock.write_note(out, args.idle_cap)
        return report, ingest.merge_into(out, rows)


def hook_session(payload_text: str) -> Path | None:
    """The session folder a SubagentStop payload points at, or None.

    Only `agent_transcript_path` is taken from the payload. Other fields, such as the agent's
    last message, are content and are dropped unread. The whole session is ingested, not the one
    file, because a run's offset comes from every sibling run in its session.
    """
    try:
        payload = json.loads(payload_text)
    except ValueError:
        return None
    value = payload.get("agent_transcript_path") if isinstance(payload, dict) else None
    del payload
    if not isinstance(value, str) or not value:
        return None
    parts = Path(value).parts
    if "subagents" not in parts:
        return None
    anchor = parts.index("subagents")
    if anchor < 3:  # needs a root, a project and a session above it
        return None
    folder = Path(*parts[:anchor])
    return folder if folder.is_dir() else None


def _ingest_hook(args: argparse.Namespace) -> int:
    """Run from a SubagentStop hook. It must never block or fail the agent it runs after.

    So it always exits 0, prints nothing, and gives up quietly when the store is busy: the next
    ingest picks the run up, since the cache re-reads anything that changed.
    """
    with suppress(Exception):  # a hook that raised would show its error in the user's session
        folder = hook_session(sys.stdin.read())
        if folder is not None:
            _ingest_into_store(args, folder, wait_s=5.0)
    return 0


EXPERIMENTAL_NOTE = (
    "note: the {name} adapter is experimental: built from the tool's source, not yet verified on "
    "real sessions. Check the rows before sharing them, and report problems at "
    "https://github.com/mohamedzhioua/agentpace/issues"
)


def cmd_plan_hint(args: argparse.Namespace) -> int:
    """Run from a PreToolUse hook on ExitPlanMode. It must never block or fail the approval.

    So it reads nothing, stdin included: the hook's payload holds the plan, and a plan is
    content. It prints one JSON object and always exits 0; with no stdout to write to, it gives
    up quietly. It prints no number, because a plan's task kinds are known only once the model
    has split it into tasks.
    """
    out = sys.stdout
    try:
        out.write(render.plan_hint_json() + "\n")
        out.flush()
    except Exception as error:  # stdout closed, missing or gone; the hook must still exit 0
        if isinstance(error, OSError):
            # Pending bytes would fail again at exit. Send them nowhere, as `main` does.
            with suppress(Exception):
                os.dup2(os.open(os.devnull, os.O_WRONLY), out.fileno())
        sys.stdout = io.StringIO()  # `main` flushes stdout after every command
    return 0


def cmd_ingest(args: argparse.Namespace) -> int:
    if args.hook:
        return _ingest_hook(args)
    adapter = get_adapter(args.source)
    path = Path(args.path) if args.path else adapter.default_path()
    if not path.exists():
        raise ValueError("the transcript path does not exist")
    found: list[clock.StoreCap] = []
    try:
        report, total = _ingest_into_store(args, path, wait_s=30.0, found=found)
    except ingest.StoreBusy as busy:
        raise ValueError(
            f"another ingest is writing the store. Try again, or delete {busy} if none is running"
        ) from None
    if adapter.name in EXPERIMENTAL:
        print(EXPERIMENTAL_NOTE.format(name=adapter.name), file=sys.stderr)
    if args.idle_cap != ingest.DEFAULT_IDLE_CAP_S:
        print(clock.not_default_warning(args.idle_cap), file=sys.stderr)
    for line in report.lines():
        print(line, file=sys.stderr)
    # Two spaces: the value lines up with the ingest report's 18-character label column above it.
    print(f"store now holds:  {render.count(total, 'row')}", file=sys.stderr)
    if any(cap.state == clock.NOT_RECORDED for cap in found):
        out = Path(args.out) if args.out else paths.local_runs()
        print(clock.not_recorded_note(out.name), file=sys.stderr)
    return 0


def _cached_starts() -> dict[str, float]:
    """Each session's earliest raw run start, by batch, from the local ingest caches.

    A row holds no clock time, and its batch is an HMAC, so the caches are the only record of
    which session came first. They are read in memory at the default idle cap, the only cap that
    feeds them; sessions ingested otherwise, or before a cache was rebuilt, are simply missing.
    Nothing is written, and no secret is created: without one, no batch could match.
    """
    secret_file = paths.home() / "secret"
    files = {name: paths.cache_file(name) for name in ADAPTERS}
    if not secret_file.exists() or not any(path.exists() for path in files.values()):
        return {}
    secret = pseudonym.load_secret(paths.home())
    starts: dict[str, float] = {}
    for adapter in ADAPTERS.values():
        cache = RunCache(
            files[adapter.name], adapter.name, adapter.version, ingest.DEFAULT_IDLE_CAP_S
        )
        for run in cache.runs():
            batch = pseudonym.batch(secret, run.session)
            starts[batch] = min(run.start, starts.get(batch, run.start))
    return starts


def _no_chronology(count: int) -> str:
    one = count == 1
    return (
        f"{render.count(count, 'session')} {'has' if one else 'have'} no local chronology "
        "(no cache entry, or ingested with another idle cap); "
        f"{'it is' if one else 'they are'} listed by week only. "
        "Run agentpace ingest to refresh the cache."
    )


def _cannot_tell_last(count: int) -> str:
    return (
        f"cannot tell which run is last: {render.count(count, 'session')} "
        f"{'has' if count == 1 else 'have'} no local chronology. "
        "Run agentpace ingest, or give a reference from agentpace runs"
    )


def cmd_runs(args: argparse.Namespace) -> int:
    from datetime import datetime, timezone

    from agentpace import learn
    rows = exclusions.apply(_local_rows() + learn.read_store(paths.state_dir()))
    if not rows:
        raise ValueError("no local rows yet; run `agentpace ingest` first")
    starts = _cached_starts()

    def order(row: schema.Row) -> tuple[str, int, float, str, int]:
        if "batch" not in row:
            end = row["end"]
            week = datetime.fromtimestamp(end, timezone.utc).strftime("%G-W%V")
            return (week, 1, end, row["id"], 0)
        # Unknown session starts sort first within their week, preserving the legacy listing.
        start = starts.get(row["batch"])
        return (row["week"], int(start is not None), start or 0.0, row["batch"], row["offset_s"])

    listed = sorted(rows, key=order)[-args.last :]
    for row in listed:
        marker = f"  excluded: {row['exclusion_reason']}" if row.get("exclusion_reason") else ""
        if "batch" not in row:
            print(f"{row['id']}  {row.get('model', 'unknown')}  "
                  f"{row.get('kind', 'unknown')}  {row.get('actual_s')}s{marker}")
        else:
            print(
                f"{ingest.run_ref(row)}  {row['week']}  {row['model']:<20} {row['task_kind']:<10}"
                f"{row['risk']:<7}{row['size']:<3} {row['duration_s']:>6}s  {row['outcome']}{marker}"
            )
    unknown = {row["batch"] for row in listed if "batch" in row and row["batch"] not in starts}
    if unknown:
        print(_no_chronology(len(unknown)), file=sys.stderr)
    return 0


def _last_ref(rows: Sequence[schema.Row], starts: dict[str, float]) -> str:
    """The last run of the session with the latest cached start, or a refusal.

    It refuses rather than guesses when a session without chronology could be the later one:
    one with a row in the chosen session's latest week or after it.
    """
    known = {row["batch"] for row in rows if row["batch"] in starts}
    if not known:
        unknown = {row["batch"] for row in rows}
        raise ValueError(_cannot_tell_last(len(unknown)))
    chosen = max(known, key=lambda batch: (starts[batch], batch))
    members = [row for row in rows if row["batch"] == chosen]
    latest_week = max(row["week"] for row in members)
    rivals = {
        row["batch"] for row in rows if row["batch"] not in starts and row["week"] >= latest_week
    }
    if rivals:
        raise ValueError(_cannot_tell_last(len(rivals)))
    return ingest.run_ref(max(members, key=lambda row: row["offset_s"]))


def _label_store(store: Path, args: argparse.Namespace) -> tuple[str, schema.Row]:
    """Label one run in the labels file and the store. The caller holds the store lock."""
    rows = schema.read_rows(store) if store.exists() else []
    ref = _last_ref(rows, _cached_starts()) if args.ref == "last" and rows else args.ref
    matches = [row for row in rows if ingest.run_ref(row) == ref]
    if not matches:
        raise ValueError("no local run has that reference; see `agentpace runs`")
    labels = ingest.load_labels(paths.labels_file())
    label = labels.setdefault(ref, {})
    if args.kind:
        label["kind"] = args.kind
    if args.risk:
        label["risk"] = args.risk
    paths.labels_file().write_text(json.dumps(labels, indent=2) + "\n", encoding="utf-8")
    for row in matches:
        ingest.apply_labels(row, labels)
    schema.write_rows(store, rows)
    return ref, matches[0]


def cmd_label(args: argparse.Namespace) -> int:
    if args.exclude is not None or args.include:
        from agentpace import learn
        if args.kind is not None or args.risk is not None:
            raise ValueError('use --exclude/--include separately from --kind/--risk')
        rows = _local_rows() + learn.read_store(paths.state_dir())
        ref = args.ref
        if ref == 'last':
            legacy = _local_rows()
            observed = [r for r in rows if 'id' in r and 'end' in r]
            latest = max(observed, key=lambda r: (r['end'], r['id'])) if observed else None
            if legacy:
                starts = _cached_starts()
                ref = _last_ref(legacy, starts)
                chosen = next(r for r in legacy if ingest.run_ref(r) == ref)
                if latest and latest['end'] > starts[chosen['batch']] + chosen['offset_s'] + chosen['duration_s']:
                    ref = latest['id']
            elif latest:
                ref = latest['id']
            else:
                raise ValueError('no local runs yet')
        exclusions.update(ref, None if args.include else args.exclude, rows)
        print(f"{ref}: included" if args.include else f"{ref}: excluded: {args.exclude.strip()}")
        return 0
    if args.kind is None and args.risk is None:
        raise ValueError("give --kind, --risk or both")
    store = paths.local_runs()
    # A SubagentStop hook can ingest at any moment; without the lock, one side's write is lost.
    try:
        with ingest.store_lock(store, wait_s=5.0):
            ref, labeled = _label_store(store, args)
    except ingest.StoreBusy:
        raise ValueError("another ingest is writing the store; try again") from None
    print(f"labeled {ref}: {labeled['task_kind']}, {labeled['risk']} risk")
    return 0


def _dataset(sources: Sequence[str]) -> list[schema.Row]:
    """Explicit sources, or else the bundled seed rows plus your own ingested rows."""
    if sources:
        chosen = [Path(source) for source in sources]
        for path in chosen:
            if not path.exists():
                raise ValueError("a --data path does not exist")
    else:
        chosen = [path for path in (paths.seed_dir(), paths.local_runs()) if path.exists()]
    rows = schema.read_dataset(chosen)
    if not rows:
        raise ValueError("no runs found; run `agentpace ingest` or pass --data")
    return rows


def _pool(sources: Sequence[str]) -> tuple[list[schema.Row], set[clock.Key]]:
    """`_dataset`'s rows, and the run keys of the bundled seed's rows among them. With --data the
    rows were chosen and no key is the seed's. The default pool is read here source by source, so
    the seed is parsed once: the seed's rows, then your store's over them, one row per run key and
    the last source winning, in key order, as `schema.read_dataset` pools them."""
    if sources:
        return _dataset(sources), set()
    seed_dir, store = paths.seed_dir(), paths.local_runs()
    seed = schema.read_dataset([seed_dir]) if seed_dir.exists() else []
    merged = {schema.dedupe_key(row): row for row in seed}
    seed_keys = set(merged)
    if store.exists():
        merged.update((schema.dedupe_key(row), row) for row in schema.read_dataset([store]))
    if not merged:
        raise ValueError("no runs found; run `agentpace ingest` or pass --data")
    return [merged[key] for key in sorted(merged)], seed_keys


def _json_document(raw: str | bytes, what: str) -> Any:
    """`raw` as JSON, refused by the name `what`. `json.loads` finds the encoding of bytes itself,
    so it reads a file Windows PowerShell saved: UTF-16, or UTF-8 with a byte-order mark."""
    try:
        return json.loads(raw)
    except UnicodeDecodeError:
        raise ValueError(f"the {what} is not UTF-8 text") from None
    except (json.JSONDecodeError, RecursionError):  # RecursionError: nested past Python's limit
        raise ValueError(f"the {what} is not valid JSON") from None


def _plan_source(args: argparse.Namespace) -> str | bytes:
    if args.example and args.plan is not None:
        raise ValueError("give a plan or --example, not both")
    if args.example:
        return paths.example_plan().read_text(encoding="utf-8")
    if args.plan is None:
        raise ValueError("give a plan file, - for stdin, or --example")
    if args.plan == "-":
        # Its bytes: the text layer would decode them by the locale, which on Windows is not UTF-8.
        source: str | bytes = getattr(sys.stdin, "buffer", sys.stdin).read()
        return source
    plan = Path(args.plan)
    if not plan.is_file():
        raise ValueError("no plan file at that path")
    return plan.read_bytes()


def _experimental_rows_note(rows: Sequence[schema.Row]) -> str | None:
    """Rows from unverified adapters in the estimate's data. They stay in; the user is told."""
    harnesses = [row["harness"] for row in rows if row["harness"] in EXPERIMENTAL]
    if not harnesses:
        return None
    names = ", ".join(sorted(set(harnesses)))
    one = len(harnesses) == 1
    return (
        f"note: {len(harnesses)} of {render.count(len(rows), 'row')} "
        f"{'comes' if one else 'come'} from experimental adapters ({names}); "
        f"{'it takes' if one else 'they take'} part in this estimate because "
        f"{'it is' if one else 'they are'} in your local store. "
        "Pass --data to choose the rows."
    )


def _stated_figure(text: str) -> str:
    """A review capacity the user states, kept verbatim: one short line, never parsed for a
    number or a unit, and never used to compute anything."""
    stated = text.strip()
    if not stated or len(stated.splitlines()) > 1 or len(stated) > 80:
        raise ValueError('--review-capacity needs one short line, such as "4 PRs a day"')
    return stated


def _plan_name(text: str) -> str:
    """A name the user gives a plan: free text, one line, kept local. Never taken from a file."""
    name = text.strip()
    if not name or len(name.splitlines()) > 1 or len(name) > 80:
        raise ValueError('--plan-name needs one line of at most 80 characters, such as "auth API"')
    return name


def _revised_forecast(ref: str) -> str:
    """The id of the recorded forecast a new one revises. Only an exact id is taken, as in
    `score`, so a missing parent is refused and never guessed."""
    if ref not in forecasts.read(paths.forecasts_file()).forecasts:
        raise ValueError(
            "--revises needs the id of a recorded forecast, and none has that id; "
            "see ~/.agentpace/forecasts.jsonl"
        )
    return ref


def _token_part(
    rows: Sequence[schema.Row], tasks: Sequence[estimate.Task], args: argparse.Namespace
) -> render.TokenPart:
    """What `--tokens` adds: the token range, or why none is given. Its own fit and its own random
    stream, so the duration range is the same with or without the flag."""
    recorded = sum(1 for row in rows if tokens.recorded(row))
    if recorded < estimate.MIN_ROWS:
        return render.TokenPart(recorded=recorded)
    model = tokens.fit(rows)
    mixed = tokens.mixed_counts(model, rows, tasks)
    if mixed:
        return render.TokenPart(mixed=tuple(mixed))
    return render.TokenPart(
        found=tokens.range_from(model, tasks, args.seed, args.draws),
        same_cells=args.method == tokens.METHOD and not args.use_size,
    )


def _pull_requests(args: argparse.Namespace) -> prs.Latency | None:
    """The user's own pull-request waits, from the file given with --prs; None without it. Read
    before anything is printed, so a refusal leaves stdout and the ledger untouched."""
    if args.prs is None:
        if args.agent_branch or args.agent_author:
            raise ValueError("--agent-branch and --agent-author need --prs")
        return None
    return prs.latency(Path(args.prs), args.agent_branch, args.agent_author)


def cmd_estimate(args: argparse.Namespace) -> int:
    # `--plan` would otherwise stand for `--plan-name` and store a file path as the name.
    if args.plan_flag is not None:
        raise ValueError(
            "--plan is not an option: give the plan file as the argument, "
            "and name the plan with --plan-name"
        )
    capacity = None if args.review_capacity is None else _stated_figure(args.review_capacity)
    # Checked before anything is printed, so a refusal leaves stdout and the ledger untouched.
    if not args.record and (args.plan_name is not None or args.revises is not None):
        raise ValueError("--plan-name and --revises need --record")
    plan_name = None if args.plan_name is None else _plan_name(args.plan_name)
    revises = None if args.revises is None else _revised_forecast(args.revises)
    pull_requests = _pull_requests(args)
    document = _json_document(_plan_source(args), "plan")
    tasks, cap = estimate.tasks_from_json(document, args.use_risk)
    rows, seed_keys = _pool(args.data)
    # Rows beyond the bundled seed get an `Idle cap:` line and an `idle_cap` key; nothing else.
    caps = clock.estimate_caps(args.data)
    # Only the default pool takes in rows unasked; rows passed with --data were chosen.
    experimental = None if args.data else _experimental_rows_note(rows)
    if experimental:
        print(experimental, file=sys.stderr)
    model = estimate.fit(rows, args.method, args.use_size)
    if args.turns and not Path(args.turns).exists():
        raise ValueError("the turns file does not exist")
    human = _human_part(Path(args.turns) if args.turns else paths.turns_file())
    if capacity is not None:
        human = dataclasses.replace(human, review_capacity_stated=capacity)
    # `simulate` gives the plan `estimate` gives, with the totals it was read from for --record.
    plan, totals = estimate.simulate(model, tasks, cap, args.draws, args.seed, human)
    # Your runs beside the seed's: the default pool only, since rows passed with --data were
    # chosen, and never beside the shipped example, whose output the README quotes byte for byte.
    mine = () if args.data or args.example else own.beside(tasks, rows, seed_keys)
    token_part = _token_part(rows, tasks, args) if args.tokens else None
    if args.json:
        output = render.plan_json(plan, caps.as_dict() if caps.shown else None, mine, token_part)
        print(output if pull_requests is None else render.with_prs(output, pull_requests))
    else:
        print(render.plan_text(plan, args.quoted, caps.line() if caps.shown else None, mine))
        if token_part is not None:
            print(render.tokens_text(token_part))
        # The user's own waits, last, on lines of their own: never part of the total.
        if pull_requests is not None:
            print(f"\n{render.prs_text(pull_requests)}")
    if args.record:
        record = forecasts.forecast_record(
            issued_at=forecasts.utc_now(),
            version=__version__,
            plan_document=document,
            result=render.plan_dict(plan),
            quoted=args.quoted,
            plan_name=plan_name,
            revises=revises,
            totals=totals,
        )
        forecasts.append(paths.forecasts_file(), record)
        note = f"recorded forecast {record['id']} in {paths.forecasts_file()}"
        if args.quoted is not None:
            note += (
                "; quote stored as calendar time, as quoted"
                if "quoted_s" in record
                else "; quote not parseable, stored as text"
            )
        print(note, file=sys.stderr)
    return 0


def _compare_plan(side: str, name: str, use_risk: bool) -> tuple[list[estimate.Task], int]:
    """One plan file for `compare`, refused as `estimate` refuses it, with the side named. The
    empty list and the task graph are checked here too: `estimate.estimate` refuses them later,
    without the side."""
    plan = Path(name)
    if not plan.is_file():
        raise ValueError(f"plan {side}: no plan file at that path")
    try:
        document = _json_document(plan.read_bytes(), "plan")
        tasks, cap = estimate.tasks_from_json(document, use_risk)
        if not tasks:
            raise ValueError("a plan needs at least one task")
        estimate.topological_order(tasks)
    except ValueError as error:
        raise ValueError(f"plan {side}: {error}") from None
    return tasks, cap


def _same_tasks(a: Sequence[estimate.Task], b: Sequence[estimate.Task]) -> bool:
    """Whether two plans hold the same tasks, in any order."""
    return sorted(a, key=lambda task: task.id) == sorted(b, key=lambda task: task.id)


def _gap_notes(
    model: estimate.Model,
    tasks: tuple[Sequence[estimate.Task], Sequence[estimate.Task]],
    plans: tuple[estimate.PlanRange, estimate.PlanRange],
) -> list[str]:
    """What a gap between two caps rests on, each sentence printed only where it holds. None for
    equal caps or with no parallelism learned: the data then holds no cap difference to describe."""
    cap_a, cap_b = plans[0].agent_cap, plans[1].agent_cap
    bucket_a, bucket_b = model.throughput(cap_a), model.throughput(cap_b)
    if cap_a == cap_b or bucket_a is None or bucket_b is None:
        return []
    if not _same_tasks(*tasks):
        return [render.TASKS_DIFFER]
    if (bucket_a.low, bucket_a.high) != (bucket_b.low, bucket_b.high):
        longer = render.larger_cap_note(*plans)
        return [render.DIFFERENT_SESSIONS, *([longer] if longer else [])]
    # One group: the rates differ only where a recorded session ran above the lower cap.
    if bucket_a.values[-1] > min(cap_a, cap_b):
        return [render.SAME_SESSIONS_LIMITED]
    return [render.SAME_SESSIONS]


def cmd_compare(args: argparse.Namespace) -> int:
    """Two plans on one fit. Each side is the plan `estimate` gives on its own: the same rows,
    seed and draws, and its own random stream, since `estimate.estimate` seeds its own."""
    tasks_a, cap_a = _compare_plan("A", args.plan_a, args.use_risk)
    tasks_b, cap_b = _compare_plan("B", args.plan_b, args.use_risk)
    rows, seed_keys = _pool(args.data)
    caps = clock.estimate_caps(args.data)
    # The rows are shared, so the note is printed once for both sides.
    experimental = None if args.data else _experimental_rows_note(rows)
    if experimental:
        print(experimental, file=sys.stderr)
    model = estimate.fit(rows, args.method)
    human = _human_part(paths.turns_file())
    plan_a = estimate.estimate(model, tasks_a, cap_a, args.draws, args.seed, human)
    plan_b = estimate.estimate(model, tasks_b, cap_b, args.draws, args.seed, human)
    mine = (
        ((), ())
        if args.data
        else (own.beside(tasks_a, rows, seed_keys), own.beside(tasks_b, rows, seed_keys))
    )
    if args.json:
        print(render.compare_json(plan_a, plan_b, caps.as_dict() if caps.shown else None, mine))
        return 0
    notes = _gap_notes(model, (tasks_a, tasks_b), (plan_a, plan_b))
    print(render.compare_text(plan_a, plan_b, caps.line() if caps.shown else None, notes, mine))
    return 0


def cmd_convert(args: argparse.Namespace) -> int:
    """Another tool's task file as an agentpace plan, on stdout. Nothing is written or recorded."""
    kinds = convert.kind_map(args.kind_map)
    source = Path(args.file)
    if not source.is_file():
        raise ValueError("no file at that path")
    document = _json_document(source.read_bytes(), "file")
    result = convert.task_master(document, args.kind, kinds, args.model, args.agent_cap, args.tag)
    print(json.dumps(result.plan, indent=2))
    print(result.summary(), file=sys.stderr)
    return 0


def _first_cached_start(batch: str) -> float | None:
    """The earliest raw start of a session's runs, from the local ingest caches."""
    return _cached_starts().get(batch)


def _session_of(ref: str) -> str:
    """The session a reference names: a bare batch, or the batch of a `<batch>:<offset_s>` ref."""
    return ref.split(":", 1)[0]


def _recorded(ledger: forecasts.Ledger, key: str) -> forecasts.Record:
    """The recorded forecast with exactly that id, or a refusal; never a guess."""
    forecast = ledger.forecasts.get(key)
    if forecast is None:
        raise ValueError("no recorded forecast has that id; see ~/.agentpace/forecasts.jsonl")
    return forecast


def _named_session(ref: str) -> tuple[str, list[schema.Row], float | None, str | None]:
    """The session the user named, as `score` and `remaining` both read it: its batch, its
    completed local runs, its earliest cached start, and the store's idle-cap note. Matching uses
    the batch, never a raw session id, and only the user picks the session."""
    batch = _session_of(ref)
    store = paths.local_runs()
    local = _local_rows()
    note = clock.session_note(clock.store_cap(store, local), store.name)
    rows = [r for r in local if r["batch"] == batch and r["outcome"] == "completed"]
    return batch, rows, _first_cached_start(batch), note


def _score_one(args: argparse.Namespace, ledger: forecasts.Ledger) -> int:
    forecast = _recorded(ledger, args.id)
    if (args.session is None) == (args.actual is None):
        raise ValueError("give --session <ref> or --actual <duration>, not both")
    note = None
    if args.actual is not None:
        actual = forecasts.parse_duration(args.actual)
        if actual is None:
            raise ValueError('--actual needs "<number> <unit>", such as "2h" or "3 days"')
        record = forecasts.score_record(
            forecast,
            actual_s=actual,
            source="actual",
            verified=False,
            scored_at=forecasts.utc_now(),
        )
        source = "attested by you"
    else:
        batch, rows, first_start, note = _named_session(args.session)
        try:
            actual, basis = forecasts.check_session(forecast, rows, first_start)
        except forecasts.ScoreRefused as refused:
            raise ValueError(str(refused)) from None
        record = forecasts.score_record(
            forecast,
            actual_s=actual,
            source="session",
            verified=True,
            scored_at=forecasts.utc_now(),
            session=batch,
            basis=basis,
        )
        source = (
            "that session's one completed run: its duration on its own clock, "
            "compared with the task row, not the plan total"
            if basis == forecasts.TASK_BASIS
            else "that session's span on its own clock: agent runs plus the gaps between them, "
            "each gap up to the idle cap"
        )
    forecasts.append(paths.forecasts_file(), record)
    if note is not None:
        print(note, file=sys.stderr)
    print(render.score_text(forecast, record, source))
    human = _human_part(paths.turns_file())
    if human.status == "measured":
        print(render.human_text(human))
    return 0


def _local_rows() -> list[schema.Row]:
    store = paths.local_runs()
    return schema.read_rows(store) if store.exists() else []


def cmd_score(args: argparse.Namespace) -> int:
    ledger = forecasts.read(paths.forecasts_file())
    if ledger.skipped:
        print(
            f"skipped {render.count(ledger.skipped, 'damaged line')} in the ledger",
            file=sys.stderr,
        )
    if args.id:
        return _score_one(args, ledger)
    if args.session or args.actual:
        raise ValueError("give the forecast id to score")
    print(render.ledger_summary_text(forecasts.summarize(ledger), forecasts.unscored(ledger)))
    return 0


def cmd_remaining(args: argparse.Namespace) -> int:
    """A recorded forecast cut at the time elapsed. It fits nothing, draws nothing and records
    nothing: the ledger is only read."""
    forecast = _recorded(forecasts.read(paths.forecasts_file()), args.id)
    if (args.session is None) == (args.elapsed is None):
        raise ValueError("give --session <ref> or --elapsed <duration>, not both")
    note = None
    try:
        grid = forecasts.cuttable(forecast)
        if args.elapsed is not None:
            elapsed = forecasts.parse_duration(args.elapsed)
            if elapsed is None:
                raise ValueError('--elapsed needs "<number> <unit>", such as "2h" or "45 min"')
        else:
            _, rows, first_start, note = _named_session(args.session)
            elapsed = forecasts.session_elapsed(forecast, rows, first_start)
    except forecasts.ScoreRefused as refused:
        raise ValueError(str(refused)) from None
    if note is not None:
        print(note, file=sys.stderr)
    cut = forecasts.cut(forecast, grid, elapsed)
    print(render.remaining_text(forecast, cut, from_session=args.session is not None))
    return 0


def _human_part(store: Path) -> estimate.HumanPart:
    """The user's own waits per human turn, if `agentpace turns` has measured them."""
    summary = turns.summarize(turns.read_turns(store))
    if summary is None:
        return estimate.HumanPart()
    return estimate.HumanPart(
        status="measured",
        source="your history, local",
        per_turn_p50=summary.p50,
        per_turn_p80=summary.p80,
        per_turn_p90=summary.p90,
        gaps=summary.gaps,
        sessions=summary.sessions,
    )


def cmd_turns(args: argparse.Namespace) -> int:
    path = Path(args.path) if args.path else get_adapter("claude-code").default_path()
    if not path.exists():
        raise ValueError("the transcript path does not exist")
    store = Path(args.out) if args.out else paths.turns_file()
    report_lines = turns.update(path, store, pseudonym.load_secret(paths.home())).lines()
    for line in report_lines:
        print(line, file=sys.stderr)
    summary = turns.summarize(turns.read_turns(store))
    if summary is None:
        print("No waits on you were found, so the human part stays not measured.")
        return 0
    print(
        f"Waiting on you, from your history (local): {render.count(summary.gaps, 'gap')} "
        f"between agent turns in {render.count(summary.sessions, 'session')}."
    )
    print(
        f"Per human turn: P50 {render.duration(summary.p50)}, P80 {render.duration(summary.p80)}, "
        f"P90 {render.duration(summary.p90)}. {summary.over_hour:.0%} of gaps were over 1 h."
    )
    print(
        "Median share of a session's elapsed time spent waiting on you: "
        f"{summary.waiting_share:.0%}."
    )
    print(
        "A gap runs from the agent's last record to the next prompt you typed, so it holds "
        "review, testing, decisions and everything else between turns, breaks included. "
        "It is elapsed time, not effort. It is kept on this machine and never shared."
    )
    return 0


def cmd_backtest(args: argparse.Namespace) -> int:
    rows = _dataset(args.data or [str(paths.seed_dir())])
    results = backtest.run(rows, args.seed)
    out = Path(args.out)
    if args.check:
        if report.is_current(results, out):
            print("backtest numbers match the published report")
            return 0
        print("backtest numbers differ from the published report", file=sys.stderr)
        return 1
    report.write(results, rows, out)
    selection = results["selection"]
    print(f"wrote {out / 'backtest.md'}; winner: {selection['winner']}")
    if selection["winner"] != estimate.DEFAULT_METHOD:
        print(
            f"note: the default method stays {estimate.DEFAULT_METHOD}. Selection is frozen at "
            "2026-W45 and a pin test fails CI on a flip; a flip needs re-registration in "
            "CHANGELOG (DESIGN section 6).",
            file=sys.stderr,
        )
    return 0


def cmd_share(args: argparse.Namespace) -> int:
    store = paths.local_runs()
    rows = schema.read_rows(store) if store.exists() else []
    if not rows:
        raise ValueError("no local rows yet; run `agentpace ingest` first")
    # Before the output folder is read or any filter applied, in both modes.
    clock.check_shareable(clock.store_cap(store, rows), store.name)
    out = Path(args.out_dir)
    published = schema.read_dataset([out]) if out.exists() else []
    sessions = [_session_of(ref) for ref in args.drop_session]
    chosen, skipped, dropped = share.select(
        rows, args.since, args.drop_project, published, sessions
    )
    print(share.NOTICE, file=sys.stderr)
    if dropped:
        print(
            f"{render.count(sum(dropped.values()), 'row')} from "
            f"{render.count(len(dropped), 'dropped session')} left out.",
            file=sys.stderr,
        )
    if skipped:
        print(
            f"{render.count(skipped, 'row')} {'is' if skipped == 1 else 'are'} already published "
            "and left out.",
            file=sys.stderr,
        )
    if not chosen:
        print("nothing new to share.", file=sys.stderr)
        return 0
    note = share.experimental_note(chosen)
    if note:
        print(note, file=sys.stderr)
    path = out / share.file_name(chosen)
    if not args.write:
        held = share.held_rows(path, chosen)
        for row in chosen:
            print(schema.canonical(row))
        target = (
            f"--write would create {path}."
            if held is None
            else f"--write would add {'it' if len(chosen) == 1 else 'them'} to {path}, "
            f"which holds {render.count(held, 'row')}."
        )
        print(
            f"dry run: {render.count(len(chosen), 'row')} shown above, nothing written. {target}",
            file=sys.stderr,
        )
        return 0
    added, existing = share.write_contribution(path, chosen)
    if existing:
        print(
            f"added {render.count(added, 'row')} to {path}, which already held {existing}. "
            "Nothing has been sent. To submit:",
            file=sys.stderr,
        )
    else:
        print(
            f"wrote {render.count(added, 'row')} to {path}. Nothing has been sent. To submit:",
            file=sys.stderr,
        )
    for command in share.git_commands(path):
        print(f"  {command}", file=sys.stderr)
    return 0


def cmd_validate(args: argparse.Namespace) -> int:
    sources = [Path(path) for path in args.paths] or [paths.seed_dir()]
    if not all(source.exists() for source in sources):
        raise ValueError("a path does not exist")
    findings = validate.validate(sources)
    for finding in findings:
        print(finding)
    if findings:
        print(render.count(len(findings), "problem"), file=sys.stderr)
        return 1
    print("all rows valid")
    return 0


def cmd_site(args: argparse.Namespace) -> int:
    rows = _dataset(args.data or [str(paths.seed_dir())])
    page = Path(args.out)
    if not page.exists():
        raise ValueError("the page does not exist")
    stored = page.parent / "backtest.json"
    if not stored.exists():
        raise ValueError("run `agentpace backtest` first: the page quotes its results")
    results = json.loads(stored.read_text(encoding="utf-8"))
    current = page.read_text(encoding="utf-8")
    updated = site.build(current, site.payload(rows, results))
    if args.check:
        if updated == current:
            print("the page's data is current")
            return 0
        print("the page's data is out of date; run `agentpace site`", file=sys.stderr)
        return 1
    page.write_text(updated, encoding="utf-8", newline="\n")
    print(f"updated {page}")
    return 0


def cmd_claims(args: argparse.Namespace) -> int:
    stored = Path(args.report)
    if not stored.exists():
        raise ValueError("run `agentpace backtest` first: claims come from its report")
    rows = _dataset(args.data or [str(paths.seed_dir())])
    report_data = json.loads(stored.read_text(encoding="utf-8"))
    known = claims.values(
        rows, report_data, Path("examples/plan.json"), Path("examples/quote-plan.json")
    )
    stale = []
    for name in args.files:
        path = Path(name)
        current = path.read_text(encoding="utf-8")
        updated = claims.apply(current, known)
        if updated == current:
            continue
        stale.append(name)
        if not args.check:
            path.write_text(updated, encoding="utf-8", newline="\n")
    if args.check and stale:
        print(f"out of date: {', '.join(stale)}. Run `agentpace claims`.", file=sys.stderr)
        return 1
    print("claims match the data" if args.check else f"updated {render.count(len(stale), 'file')}")
    return 0


def _reader_went_away(error: OSError) -> bool:
    return isinstance(error, BrokenPipeError) or (os.name == "nt" and error.errno == errno.EINVAL)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="agentpace",
        description="Real run times for coding agents, as P50/P80/P90 ranges.",
    )
    parser.add_argument("--version", action="version", version=f"agentpace {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)
    from agentpace import local_runs

    local_runs.add_commands(commands)
    from agentpace import deliverable

    deliverable.add_command(commands)
    from agentpace import calibration, learn, machine_timings, plan_state, usage_gap

    plan_state.add_commands(commands)
    machine_timings.add_commands(commands)
    usage_gap.add_command(commands)
    learn.add_command(commands)
    calibration.add_command(commands)

    ingest_cmd = commands.add_parser("ingest", help="read local agent history into rows")
    ingest_cmd.add_argument("path", nargs="?", help="history folder (default: the harness's own)")
    ingest_cmd.add_argument("--source", default="claude-code", choices=sorted(ADAPTERS))
    ingest_cmd.add_argument("--out", help="rows file (default: ~/.agentpace/runs.jsonl)")
    ingest_cmd.add_argument(
        "--idle-cap",
        type=int,
        default=ingest.DEFAULT_IDLE_CAP_S,
        help="seconds an idle gap may contribute (default: %(default)s)",
    )
    ingest_cmd.add_argument(
        "--kind-map",
        action="append",
        default=[],
        metavar="NAME=KIND",
        help="map one of your agent types to a task kind (repeatable)",
    )
    ingest_cmd.add_argument(
        "--hook",
        action="store_true",
        help="read a Claude Code SubagentStop payload on stdin and ingest that session quietly",
    )
    ingest_cmd.set_defaults(handler=cmd_ingest)

    plan_hint_cmd = commands.add_parser(
        "plan-hint",
        help="print a Claude Code PreToolUse hook note for plan approval; reads nothing",
    )
    plan_hint_cmd.set_defaults(handler=cmd_plan_hint)

    runs_cmd = commands.add_parser("runs", help="list recent local runs and their references")
    runs_cmd.add_argument("--last", type=int, default=20, help="how many (default: %(default)s)")
    runs_cmd.set_defaults(handler=cmd_runs)

    label_cmd = commands.add_parser("label", help="correct labels or exclude/include a run from learning")
    label_cmd.add_argument("ref", help="a reference from `agentpace runs`, 'last', or a T3 taskId (even before completion)")
    label_cmd.add_argument("--kind", choices=schema.enum("task_kind"))
    label_cmd.add_argument("--risk", choices=schema.enum("risk"))
    exclusion = label_cmd.add_mutually_exclusive_group()
    exclusion.add_argument('--exclude', metavar='REASON', help='durably exclude from learning; stored in state-dir overrides.json')
    exclusion.add_argument('--include', action='store_true', help='remove owner exclusion; retain source censoring')
    label_cmd.set_defaults(handler=cmd_label)

    estimate_cmd = commands.add_parser("estimate", help="P50/P80/P90 for a plan of tasks")
    estimate_cmd.add_argument("plan", nargs="?", help="tasks JSON file, or - for stdin")
    estimate_cmd.add_argument(
        "--example",
        action="store_true",
        help="estimate the example plan that ships with agentpace (examples/plan.json)",
    )
    estimate_cmd.add_argument("--data", action="append", default=[], help="rows file or folder")
    estimate_cmd.add_argument(
        "--method", default=estimate.DEFAULT_METHOD, choices=[m.name for m in estimate.METHODS]
    )
    estimate_cmd.add_argument(
        "--use-size",
        action="store_true",
        help="use size: an oracle track, because stored size is measured after a run",
    )
    estimate_cmd.add_argument(
        "--use-risk",
        action="store_true",
        help="use each task's risk as written, as a recorded category (review and research agents "
        "low, migration agents high, all else normal), even where no recorded run has that kind "
        "at that risk; by default such a task takes its kind's recorded risk",
    )
    estimate_cmd.add_argument("--draws", type=int, default=estimate.DEFAULT_DRAWS)
    estimate_cmd.add_argument("--seed", type=int, default=estimate.DEFAULT_SEED)
    estimate_cmd.add_argument("--json", action="store_true", help="machine-readable output")
    estimate_cmd.add_argument(
        "--turns", help="waits measured by `agentpace turns` (default: ~/.agentpace/turns.jsonl)"
    )
    estimate_cmd.add_argument(
        "--record",
        action="store_true",
        help="keep this forecast in ~/.agentpace/forecasts.jsonl to score later",
    )
    estimate_cmd.add_argument(
        "--quoted",
        metavar="TEXT",
        help='a timeline someone already gave, such as "3 weeks": shown beside the range as '
        "quoted, and stored with the forecast when --record is given",
    )
    estimate_cmd.add_argument(
        "--review-capacity",
        metavar="TEXT",
        help='your own review capacity, such as "4 PRs a day": shown on its own line as stated by '
        "you, never applied to the range, and stored with the forecast when --record is given",
    )
    estimate_cmd.add_argument(
        "--plan-name",
        metavar="NAME",
        help='a name for this plan, such as "auth API": one line of at most 80 characters, kept '
        "only in your local ledger and listed by `score`; needs --record",
    )
    estimate_cmd.add_argument(
        "--revises",
        metavar="ID",
        help="the id of a recorded forecast this one revises; the original is kept as it was; "
        "needs --record",
    )
    estimate_cmd.add_argument(
        "--tokens",
        action="store_true",
        help="also print a token range for the plan, after its output: a second target, never a "
        "duration, a cost or a share of a usage window",
    )
    estimate_cmd.add_argument(
        "--prs",
        metavar="FILE",
        help="your merged pull requests, exported with your own `gh pr list --state merged --json "
        "createdAt,mergedAt,author,headRefName,reviews`: their waits print on lines of their own, "
        "in calendar time, never added to the range; nothing is recorded",
    )
    estimate_cmd.add_argument(
        "--agent-branch",
        metavar="PREFIX",
        action="append",
        default=[],
        help="with --prs, count pull requests whose branch starts with PREFIX as agent-authored; "
        "repeatable",
    )
    estimate_cmd.add_argument(
        "--agent-author",
        metavar="LOGIN",
        action="append",
        default=[],
        help="with --prs, count pull requests opened by LOGIN as agent-authored; repeatable",
    )
    # Refused in `cmd_estimate`; it exists so that `--plan` is not read as `--plan-name`.
    estimate_cmd.add_argument("--plan", dest="plan_flag", help=argparse.SUPPRESS)
    estimate_cmd.set_defaults(handler=cmd_estimate)

    compare_cmd = commands.add_parser(
        "compare", help="two plans' P50/P80/P90 side by side, on the same data"
    )
    compare_cmd.add_argument("plan_a", metavar="A", help="the first plan's tasks JSON file")
    compare_cmd.add_argument("plan_b", metavar="B", help="the second plan's tasks JSON file")
    compare_cmd.add_argument("--data", action="append", default=[], help="rows file or folder")
    compare_cmd.add_argument(
        "--method", default=estimate.DEFAULT_METHOD, choices=[m.name for m in estimate.METHODS]
    )
    compare_cmd.add_argument(
        "--use-risk",
        action="store_true",
        help="use each task's risk as written, as a recorded category (review and research agents "
        "low, migration agents high, all else normal), even where no recorded run has that kind "
        "at that risk; by default such a task takes its kind's recorded risk",
    )
    compare_cmd.add_argument("--draws", type=int, default=estimate.DEFAULT_DRAWS)
    compare_cmd.add_argument("--seed", type=int, default=estimate.DEFAULT_SEED)
    compare_cmd.add_argument("--json", action="store_true", help="machine-readable output")
    compare_cmd.set_defaults(handler=cmd_compare)

    convert_cmd = commands.add_parser(
        "convert", help="print another tool's task file as an agentpace plan; writes nothing"
    )
    convert_cmd.add_argument("source", choices=["task-master"], help="the tool the file is from")
    convert_cmd.add_argument("file", metavar="FILE", help="its task file, such as tasks.json")
    convert_cmd.add_argument(
        "--kind",
        required=True,
        choices=schema.enum("task_kind"),
        help="the task kind for every task; no kind is guessed from a title",
    )
    convert_cmd.add_argument(
        "--kind-map",
        action="append",
        default=[],
        metavar="ID=KIND",
        help="another kind for one task, by its id (repeatable)",
    )
    convert_cmd.add_argument("--model", help="the plan's model, for every task")
    convert_cmd.add_argument("--agent-cap", type=int, help="the plan's agent_cap (default: 1)")
    convert_cmd.add_argument(
        "--tag",
        default=convert.DEFAULT_TAG,
        help="the tag whose tasks are read, in a tagged file (default: %(default)s)",
    )
    convert_cmd.set_defaults(handler=cmd_convert)

    score_cmd = commands.add_parser(
        "score", help="score a recorded forecast, or show how your forecasts held up"
    )
    score_cmd.add_argument("id", nargs="?", help="forecast id from `estimate --record`")
    score_cmd.add_argument(
        "--session",
        metavar="REF",
        help="a session, or any run ref from `runs` (its session is used); one run scores only "
        "a plan of one task, against its task row",
    )
    score_cmd.add_argument("--actual", metavar="DURATION", help='your own figure, such as "2h"')
    score_cmd.set_defaults(handler=cmd_score)

    remaining_cmd = commands.add_parser(
        "remaining", help="cut a recorded forecast at the time already elapsed; records nothing"
    )
    remaining_cmd.add_argument("id", help="forecast id from `estimate --record`")
    remaining_cmd.add_argument(
        "--session",
        metavar="REF",
        help="a session that started after the forecast, or any run ref from `runs` (its session "
        "is used); the time elapsed is its completed runs' span on its own clock",
    )
    remaining_cmd.add_argument(
        "--elapsed", metavar="DURATION", help='your own figure for the time elapsed, such as "2h"'
    )
    remaining_cmd.set_defaults(handler=cmd_remaining)

    turns_cmd = commands.add_parser(
        "turns", help="measure how long you wait between agent turns, kept local"
    )
    turns_cmd.add_argument("path", nargs="?", help="Claude Code projects folder (default: its own)")
    turns_cmd.add_argument("--out", help="turns file (default: ~/.agentpace/turns.jsonl)")
    turns_cmd.set_defaults(handler=cmd_turns)

    backtest_cmd = commands.add_parser("backtest", help="evaluate on held-out runs")
    backtest_cmd.add_argument("--data", action="append", default=[], help="rows file or folder")
    backtest_cmd.add_argument("--out", default="docs", help="report folder (default: %(default)s)")
    backtest_cmd.add_argument("--seed", type=int, default=backtest.SEED)
    backtest_cmd.add_argument(
        "--check", action="store_true", help="fail if results differ from the published report"
    )
    backtest_cmd.set_defaults(handler=cmd_backtest)

    share_cmd = commands.add_parser(
        "share", help="preview your rows, or write a file to contribute"
    )
    mode = share_cmd.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="print exact rows (the default)")
    mode.add_argument("--write", action="store_true", help="create the contribution file")
    share_cmd.add_argument("--out-dir", default="data/runs", help="default: %(default)s")
    share_cmd.add_argument("--since", metavar="YYYY-Www", help="only this ISO week onward")
    share_cmd.add_argument("--drop-project", action="store_true", help="omit the project field")
    share_cmd.add_argument(
        "--drop-session",
        action="append",
        default=[],
        metavar="REF",
        help="leave out a whole session: a session, or any run ref from `runs`. Repeatable",
    )
    share_cmd.set_defaults(handler=cmd_share)

    validate_cmd = commands.add_parser("validate", help="check data files")
    validate_cmd.add_argument(
        "paths",
        nargs="*",
        help="files or folders (default: the seed data shipped with agentpace; "
        "contributors pass data/runs)",
    )
    validate_cmd.set_defaults(handler=cmd_validate)

    site_cmd = commands.add_parser("site", help="refresh the data inside the static page")
    site_cmd.add_argument("--data", action="append", default=[], help="rows file or folder")
    site_cmd.add_argument("--out", default="docs/index.html", help="default: %(default)s")
    site_cmd.add_argument("--check", action="store_true", help="fail if the page is out of date")
    site_cmd.set_defaults(handler=cmd_site)

    claims_cmd = commands.add_parser("claims", help="tie numbers in documents to the data")
    claims_cmd.add_argument(
        "files", nargs="*", default=["README.md", "skills/agentpace/assets/portable-prompt.md"]
    )
    claims_cmd.add_argument("--data", action="append", default=[], help="rows file or folder")
    claims_cmd.add_argument("--report", default="docs/backtest.json")
    claims_cmd.add_argument("--check", action="store_true", help="fail if any number is stale")
    claims_cmd.set_defaults(handler=cmd_claims)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args, extra = parser.parse_known_args(argv)
    # `plan-hint` runs from a hook, where exit 2 would block the tool call: it ignores extra
    # arguments. Every other command refuses them as `parse_args` would, word for word.
    if extra and args.handler is not cmd_plan_hint:
        parser.error(f"unrecognized arguments: {' '.join(extra)}")
    try:
        result: int = args.handler(args)
        sys.stdout.flush()
    except ValueError as error:
        print(f"agentpace: {error}", file=sys.stderr)
        return 2
    except OSError as error:
        if not _reader_went_away(error):
            raise
        # Piping into `head` is a normal way to preview rows. Stop quietly.
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 0
    return result
