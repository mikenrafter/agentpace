# Track estimate panel

T3 publishes the track panel after a plan mutation. For a standalone export:

```sh
agentpace eta plan.json --panel-html panel.html
```

Set `"clock": "24h"` in `~/.config/agentpace/config.json` for a 24-hour clock.
The default, `"locale"`, follows the viewer's locale; `"12h"` is also supported.
The T3 bar uses the configured clock and `AGENTPACE_TIMEZONE` when provided.

A plan may declare `deliverables`, `tracks` and `midpoints`. Tasks reference a
track and midpoint by id. Old plans get one of each when read, without rewriting
their source. See `examples/panel-tracks.json`, copied from the tooling plan.

```sh
agentpace plan deliverable plan.json --entry-json '{"id":"ship","name":"Ship","done_when":"Installed","workq":[118]}'
agentpace plan track plan.json --entry-json '{"id":"build","name":"Build","deliverable":"ship","after":[]}'
agentpace plan midpoint plan.json --entry-json '{"id":"built","name":"Built","track":"build","endpoint":true,"workq":{"number":118,"relation":"closes"}}'
agentpace plan task plan.json --entry-json '{"id":"compile","desc":"Compile the app","track":"build","midpoint":"built","role":"implementation"}'
```

These commands merge fields by id and validate the whole hierarchy before saving.
When linking work items, they cache the saved WorkQ prose and emoji in
`workq_cache`. Use `--workq-session SESSION` when the plan belongs to a different
queue; the plan retains that selection. A later exporter reads live prose where
available and uses the cache when offline. It shows one WorkQ-unavailable notice
instead of substituting numbered references.
A track's `after` edges gate both scheduling and `plan start`. Task dependencies
continue to work across tracks and deliverables. Midpoints group tasks; their
order alone does not introduce scheduling dependencies.

Deliverables may define `scope.add` and `scope.trim`. Keys `s`, `m` and `l` each
hold `wording` and a positive `factor`. Add is multi-select; trim chooses one.
These are scope estimates, not a task deletion mechanism. Options are hidden
when their wording and factor have not been specified.

Single process options are precomputed with the scheduler. Scope combinations
are labelled estimates. Machine scenarios use stated duration factors for
sandbox availability and contention, not measured host speedups. The agent-cap control describes an actionable change; applying a capacity change
still uses the normal spend catalogue.

Running conditional tails are truncated at two hours by default, with a warning
and a request to decompose or re-forecast. An overrun whose remaining observations
have collapsed to a repeated value is re-forecast with an explicitly extrapolated
bounded tail; a cap never silently converts that uncertainty into a point estimate. `running_tail_seconds` controls the
ceiling. Runs over two hours remain in the observation ledger but are screened by the configured task duration limit (two hours by default)
from reference distributions and on-demand quantile training. Previously
trained quantile model artifacts must be retrained to remove old outliers.

T3's panel API has no reply bridge. Its HTML view sandbox also blocks connections,
forms and downloads. In that view, **Send to Claude** selects the prepared reply
and explains that it must be copied into the thread. **Copy** uses the clipboard
when permitted, with selection as a fallback. A standalone file export can
prepare a text download named `<plan-id>-panel-reply.txt`; save it in Downloads
and ask the agent to read it there. The panel never claims to have sent a reply.
Notes can be retained in browser storage in standalone exports; hosted opaque
origins cannot persist them. Reopening a refreshed hosted panel discards edits.

The planning-limit line shows the configured `running_tail_seconds`, falling back to
`max_task_seconds` (two hours by default). It preserves the ETA's conditioned
samples. Scenario factors apply before the final planning bound; reaching that
bound shows a request to split or re-forecast, rather than fitting a faster tail.
There is no separate one-hour re-forecast option.

`eta --json` includes diagnostic weighted sample pairs on running task summaries:
`forecast_pairs` are original total-duration samples before elapsed conditioning;
`remaining_pairs` are conditioned, bounded remaining-duration samples. Each pair
is `[seconds, weight]`, not a new independent observation. Both are null on
non-running tasks. `tail_ceiling` records the effective remaining-time bound.

Completed rows show recorded spans or omit them. Empty and finished deliverables
do not show three new deadlines. Combined choices say “Combined estimate” in the
header, sheet summary and process reply. At narrow widths, the slowest-part badge
occupies its own full-width line below the title.
