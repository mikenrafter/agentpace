# Command reference

Every `agentpace` command, its flags, its input and output formats, its exit codes and the files it keeps. `agentpace <command> --help` prints the parser's own summary of the same flags. For what the numbers mean and how they are tested, see the [README](../README.md) and [DESIGN](DESIGN.md).

```text
agentpace [--version] <command> [options]
```

| Command | What it does |
|---|---|
| [`ingest`](#ingest) | Read local agent history into rows |
| [`plan-hint`](#plan-hint) | Print a note for a Claude Code hook on plan approval; reads nothing |
| [`runs`](#runs) | List recent local runs and their references |
| [`label`](#label) | Correct the kind or risk of one run |
| [`estimate`](#estimate) | P50/P80/P90 for a plan of tasks |
| [`compare`](#compare) | Two plans' P50/P80/P90 side by side, on the same data |
| [`convert`](#convert) | Print another tool's task file as an agentpace plan; writes nothing |
| [`score`](#score) | Score a recorded forecast, or show how your forecasts held up |
| [`remaining`](#remaining) | Cut a recorded forecast at the time already elapsed; records nothing |
| [`turns`](#turns) | Measure how long you wait between agent turns, kept local |
| [`backtest`](#backtest) | Evaluate on held-out runs and write the published report |
| [`share`](#share) | Preview your rows, or write a file to contribute |
| [`validate`](#validate) | Check data files |
| [`site`](#site) | Refresh the data inside the static page |
| [`claims`](#claims) | Tie numbers in documents to the data |
| [`learn`](#learn) | Ingest runs finished since the last cursor into a local observation store |
| [`calibration`](#calibration) | Estimates against actuals per model and kind, for a weekly review |

## Output and exit codes

**stdout carries the answer, stderr carries everything else.** Results, listings and the rows `share --dry-run` previews go to stdout, so they can be piped or redirected. Progress reports, notes, warnings about the run itself and error messages go to stderr. Closing the pipe early, as `agentpace share | head` does, stops the command quietly.

| Exit code | Meaning |
|---|---|
| 0 | Success. `ingest --hook` and `plan-hint` always exit 0, whatever happened. |
| 1 | A check found a problem: `validate` found invalid rows, or `backtest --check`, `site --check` or `claims --check` found published files out of date. |
| 2 | The command refused its input. Either the arguments are wrong (an unknown command, flag or choice; argparse prints the usage), or the input is (a missing path, a plan path that is not a file, an invalid plan, an unknown run reference, or a store whose idle cap does not allow the command). The message is one line on stderr, starting `agentpace:`. |

Any other failure ends with a Python traceback and exit code 1. None is known; please report one in an [issue](https://github.com/mohamedzhioua/agentpace/issues).

## Files: `AGENTPACE_HOME`

agentpace keeps its local files in `~/.agentpace`, or in the folder the `AGENTPACE_HOME` environment variable names. Nothing in it is sent anywhere. Only `share --write` writes rows meant for publication, and it writes them outside this folder.

| File | Written by | Holds |
|---|---|---|
| `secret` | the first command that needs it | A random key, created on first use (owner-only permissions where the system supports them). The `contributor`, `batch` and `project` pseudonyms are keyed by it, so a new secret gives new rows new pseudonyms. Never share it. |
| `runs.jsonl` | `ingest`, `label` | Your rows, one JSON object per line, in the [run schema](../schema/run.schema.json). `estimate` pools them with the seed by default. |
| `runs.jsonl.clock.json` | `ingest` | The idle cap the store was filled with, written before its first rows. Local only, never shared. See [The idle cap](#the-idle-cap). |
| `runs.jsonl.lock` | `ingest`, `label` | Present only while a command is writing the store, so a hook and a manual run never interleave. One older than 15 minutes is taken to be left by a crash. |
| `labels.json` | `label` | Your kind and risk corrections, by run reference. `ingest` re-applies them to fresh rows. |
| `cache-<harness>.json` | `ingest` at the default idle cap | One per harness, such as `cache-claude-code.json`. Parsed runs by transcript path, so a second ingest reads only what changed. It holds transcript paths, so project folder names sit in it raw, as they do in the transcripts. Local only, never shared. |
| `turns.jsonl` | `turns` | Your waits between agent turns. Local only, never shared. |
| `forecasts.jsonl` | `estimate --record`, `score` | The forecast ledger: recorded forecasts and their scores. Local only, never shared. |

`ingest --out` and `turns --out` move their own output file elsewhere. The secret, labels and caches stay in the home folder.

## ingest

```text
agentpace ingest [path] [--source NAME] [--out FILE] [--idle-cap SECONDS] [--kind-map NAME=KIND]... [--hook]
```

Reads a harness's local history and merges the rows into the store. Only timestamps, model ids, token and tool counts and a few flags are copied out of it, never content; DESIGN section 3 lists what each adapter copies.

| Option | Default | Meaning |
|---|---|---|
| `path` | the harness's own history folder | Where to read from. It must exist. |
| `--source` | `claude-code` | One of `claude-code`, `cline`, `codex`, `gemini-cli`, `opencode`. `gemini-cli`, `opencode` and `cline` are experimental: built from each tool's source, not yet verified on real sessions, and `validate` rejects their rows. See [verify-adapter.md](verify-adapter.md). |
| `--out` | `~/.agentpace/runs.jsonl` | The rows file to merge into. |
| `--idle-cap` | `900` | Seconds an idle gap may contribute, inside a run's duration and between runs on the session clock. A non-default cap neither reads nor writes the cache. A rows file keeps one cap; see [The idle cap](#the-idle-cap). |
| `--kind-map NAME=KIND` | none | Map one of your agent types to a task kind. Repeatable. |
| `--hook` | off | Read a Claude Code `SubagentStop` payload on stdin and ingest that session quietly. Prints nothing and always exits 0. Gives up after 5 s if the store is busy. Because it cannot report, run `agentpace ingest` by hand when runs stop appearing: it prints what the hook could not, such as a store line that is not valid JSON. |

stdout: nothing. stderr: a note when the source is experimental, then, when the idle cap is not the default, a warning:

```text
warning: idle cap is 600 s, not the default 900 s. The published dataset uses 900 s, so these rows cannot be shared, and an estimate that pools them with the bundled seed mixes two clocks.
```

then the report (files seen, read from cache, rows produced, empty runs, unreadable files, unparsed lines, zero-duration, still running, and skipped files or runs when there are any), then `store now holds:  N rows`. Last, on an ingest by hand into a store whose idle cap was never recorded:

```text
note: runs.jsonl has no recorded idle cap: it was filled before agentpace kept one. share refuses such a store. To record the cap, rebuild it: https://github.com/mohamedzhioua/agentpace/blob/main/docs/cli.md#the-idle-cap
```

### The idle cap

`--idle-cap` sets how many seconds an idle gap may contribute, inside a run and between runs on the session clock. It changes a run's `duration_s` and `offset_s`, so the same run ingested under two caps would be stored twice. A rows file therefore keeps one cap.

- The first ingest into a new or empty rows file writes `<file>.clock.json` beside it, holding `{"version": 1, "idle_cap_s": N}`. For the default store that is `runs.jsonl.clock.json`. Keep `--out` files outside `data/runs`: `validate` rejects any file there that is not `.jsonl`.
- A later ingest with another `--idle-cap` is refused with exit 2 and ingests nothing. For another cap, pass `--out` with a new file.
- With a cap other than the default, `ingest` warns: the published dataset uses 900 s, so those rows cannot be shared.
- `share` runs only when the default store's cap is known to be 900 s.
- `estimate` prints an `Idle cap:` line under the total whenever your own rows or `--data` take part.

**A store from before 0.13.0** has rows and no record. If every row in it is a published row, it counts as 900 s and the next ingest writes the record. Otherwise its cap is not recorded: `ingest` still adds to it at the default cap and says so, `estimate` still uses it and says so, and `share` refuses it. To record the cap, rebuild the store:

1. Rename `runs.jsonl` in your agentpace folder, for example to `runs-before-0.13.jsonl`. agentpace no longer reads it, and nothing is lost.
2. Run `agentpace ingest`, once for each harness you log (`--source codex`, and so on). It rebuilds `runs.jsonl` at the default cap from the history your harness still has, and writes the record.

Runs whose transcripts the harness has deleted are not rebuilt; they stay in the renamed file, which `estimate --data` can still read. Labels are re-applied by run reference, and a label made on a row from another cap may no longer match its run, so check `agentpace runs` afterwards. Do the same to repair a store that was filled under two caps. The record cannot see a write by an agentpace older than 0.13.0, which ignores it.

**A default store started at another cap,** such as by `agentpace ingest --idle-cap 600`, keeps that cap. An ingest at a cap other than the default neither reads nor writes the cache, so its sessions have no cached start. The `--hook` ingest runs at the default cap, so into this store it adds nothing and says nothing, and exits 0. An `agentpace ingest` by hand at the default is refused with exit 2 and prints the reason:

```text
agentpace: runs.jsonl was filled with a 600 s idle cap, and this ingest asked for 900 s. Nothing was ingested. A store keeps one cap; for another, pass --out with a new file
```

`score --session` on one of this store's sessions is refused, for want of a cached start, unless a default-cap ingest of that session also ran, such as `agentpace ingest --out other.jsonl`: any default-cap ingest fills the shared cache, whatever file it wrote, and the cache holds the start that proves the session began after the forecast. The score is then verified, and prints its idle-cap note (see [score](#score)). To get back to one store at the default cap, rebuild it with the two steps above, naming the old file for its cap, such as `runs-600.jsonl`. Rename its record with it, `runs.jsonl.clock.json` to `runs-600.jsonl.clock.json`, so `estimate --data` still reads that file at 600 s; the first ingest then writes a new record at the default. The hook adds to the rebuilt store again.

## plan-hint

```text
agentpace plan-hint
```

For a Claude Code `PreToolUse` hook matching `ExitPlanMode`, the tool call that puts a plan up for approval. It takes no option, ignores any argument given, and reads nothing: not stdin, where the hook payload carries the plan, not the store, not a plan file. It writes nothing, prints no estimate and always exits 0, even with stdin or stdout closed.

stdout: one JSON object, on one line:

```json
{"hookSpecificOutput": {"hookEventName": "PreToolUse", "additionalContext": "<the note below>"}}
```

It holds no `permissionDecision`, so the approval goes on as it would without the hook; the note only reaches the model's context. The note, whole:

```text
agentpace: a plan is up for approval. If the plan or this conversation states or asks how long the work will take, do not answer in days, weeks or months of human-team time. Break the plan into agent tasks, run agentpace estimate on them (the agentpace skill and /pace-estimate give the steps), and show the measured P50, P80 and P90 for the plan total on the session clock, with the human part on its own line. If no timeline was stated or asked for, ignore this note. Record nothing unless the user asks.
```

It prints no number because a plan's task kinds are known only once it is split into tasks, which the model does; the measured line is the one `estimate` then prints. stderr: nothing.

## runs

```text
agentpace runs [--last N]
```

Lists local runs in order, ending with the most recent. `--last` sets how many (default `20`).

stdout: one line per run: its reference (`<batch>:<offset_s>`), week, model, kind, risk, size, duration in seconds and outcome. The reference is what `label` and `score --session` take.

**Chronology.** A row carries its ISO week but no clock time, so the order within a week comes from your local ingest caches, never from the row. Runs are sorted by week, then by their session's earliest cached start. A session with no cached start sorts first within its week, so `--last` prefers sessions whose time is known, and one line on stderr says how many of the listed runs' sessions have no local chronology. Sessions have no cached start when their rows came from an `ingest --idle-cap` run (a non-default cap never feeds the cache), when the cache was rebuilt after the transcripts were deleted, or when the secret was replaced. `agentpace ingest` refreshes the cache for transcripts that still exist.

## label

```text
agentpace label REF [--kind KIND] [--risk RISK]
```

Corrects one run's kind or risk, in `labels.json` and in the store. Give `--kind`, `--risk` or both.

| Option | Meaning |
|---|---|
| `REF` | A reference from `agentpace runs`, or `last`. |
| `--kind` | One of `feature`, `bugfix`, `refactor`, `migration`, `tests`, `docs`, `review`, `other`. |
| `--risk` | One of `low`, `normal`, `high`. |

`last` is the latest run of the session with the latest cached start. It refuses, with exit 2, rather than guess: when no session has a cached start, or when a session without one has rows in that session's latest week or later. The message counts the sessions without a cached start that could be the later one; when no session has one, that is all of them. Then run `agentpace ingest`, or give a reference from `agentpace runs`. `label` holds the store's lock while it writes, and says so if another ingest is writing.

stdout: `labeled <ref>: <kind>, <risk> risk`.

## estimate

```text
agentpace estimate (PLAN | - | --example) [--data PATH]... [--method NAME] [--use-size] [--use-risk] [--draws N] [--seed N] [--json] [--turns FILE] [--record [--plan-name NAME] [--revises ID]] [--quoted TEXT] [--review-capacity TEXT] [--tokens] [--prs FILE [--agent-branch PREFIX]... [--agent-author LOGIN]...]
```

Simulates a plan of tasks and prints P50, P80 and P90 per task (agent run time) and for the plan (its span on the session clock).

| Option | Default | Meaning |
|---|---|---|
| `PLAN` | none | A plan file in the format below, or `-` to read it from stdin. |
| `--example` | off | Estimate the example plan that ships with agentpace. Not together with a plan. |
| `--data PATH` | the seed data plus `~/.agentpace/runs.jsonl` if it exists | A rows file or folder. Repeatable. When given, only these rows are used. |
| `--method` | `shrunk` | One of `global`, `kind`, `backoff`, `shrunk`, `weighted`. The default is the backtest's pre-registered winner. |
| `--use-size` | off | Use `size`. An oracle track, because stored size is measured after a run. |
| `--use-risk` | off | Look each task's `risk` up as written, as a recorded category (review and research agents `low`, migration agents `high`, all else `normal`), even where no recorded run has that kind at that risk. By default such a task takes its kind's recorded risk; see `risk` under Plan JSON. |
| `--draws` | `20000` | Simulations. At least 100. |
| `--seed` | `20261107` | Random seed. The same plan, data and seed give the same result. |
| `--json` | off | Print the result as JSON instead of text. |
| `--turns FILE` | `~/.agentpace/turns.jsonl` | Waits measured by `agentpace turns`, for the human part line. The file must exist when given. |
| `--record` | off | Keep this forecast in `~/.agentpace/forecasts.jsonl`, to score later. The record also holds `totals`, the 1st to 99th percentiles of the simulated plan totals to 0.1 s, which `remaining` cuts; they are not printed, and `--json` does not carry them. |
| `--quoted TEXT` | none | A timeline someone already gave, such as `"3 weeks"`. Shown beside the range as quoted, and stored with the forecast when `--record` is given. |
| `--review-capacity TEXT` | none | Your own review capacity, such as `"4 PRs a day"`. Shown verbatim on its own line under the human part line, as stated by you: not measured and never applied to the range. Nothing is parsed or computed from it. It must be one line of at most 80 characters once stripped; otherwise the command exits 2. Stored with the forecast when `--record` is given. |
| `--plan-name NAME` | none | A name for this plan, such as `"auth API"`, stored with the forecast as `plan_name` and listed by `score`. Free text, kept only in your local ledger and never shared. It is never taken from the plan's file name. It must be one line of at most 80 characters once stripped; otherwise the command exits 2. Needs `--record`. |
| `--revises ID` | none | The id of a recorded forecast that this one revises, stored as `revises`. The revision is a new forecast; the original stays in the ledger as it was. The id must match a recorded forecast exactly; otherwise the command exits 2 and nothing is recorded. Needs `--record`. |
| `--tokens` | off | Also print a token range for the plan, after the plan's output; see [Tokens](#tokens) below. A second target: never a duration, a cost or a share of a usage window. |
| `--prs FILE` | none | Your merged pull requests, from a file you exported with your own `gh`. Their waits print last, after the plan's output and after the token lines when `--tokens` is also given, in calendar time, and are never added to the range or recorded; see [Pull-request waits](#pull-request-waits---prs). |
| `--agent-branch PREFIX` | none | With `--prs`, count a pull request whose branch name starts with `PREFIX` as agent-authored. Repeatable. |
| `--agent-author LOGIN` | none | With `--prs`, count a pull request opened by the account `LOGIN` as agent-authored, compared without regard to case. Repeatable. |

`--plan-name` and `--revises` without `--record` exit 2. `--plan` is refused: the plan file is the argument. These checks run before anything is printed, so a refusal leaves stdout empty and the ledger unchanged.

stdout: the result, as text or JSON. stderr, with `--record`: `recorded forecast <id> in <path>`, and with `--quoted`, whether the quote was parsed as calendar time or stored as text.

**Experimental rows.** Without `--data`, the estimate pools the seed data with your local store, so rows you ingested from an experimental adapter (`gemini-cli`, `opencode`, `cline`) take part in it. When any do, one line on stderr says so: `note: N of M rows come from experimental adapters (<names>); they take part in this estimate because they are in your local store. Pass --data to choose the rows.` stdout, the JSON and any recorded forecast are the same with or without it. The seed data holds no experimental rows.

The text form starts with the total, the clock note and the human part:

```text
Plan total on the session clock: P50 …, P80 …, P90 …
The session clock counts agent runs and the gaps between them, each gap up to the idle cap (900 s by default), so waiting on you between runs sits inside the total up to that cap.
Human part (review, testing, decisions, waiting between agent turns): not measured. No allowance for it is added to the total above. State the human part separately; do not derive it from the plan total.
```

The clock note gives the default cap. When rows other than the bundled seed take part, your local store or `--data`, one more line sits above it, under the total and under the `Quoted:` line when there is one. It names the idle cap each source was clipped at, from the record `ingest` keeps beside a rows file.

```text
Idle cap: 900 s (bundled seed, your local store).
Idle cap: 900 s (bundled seed), 600 s (your local store). This range pools rows on different clocks.
Idle cap: 900 s (bundled seed), not recorded (your local store). The rows with no recorded cap may be on another clock.
Idle cap: 600 s (--data rows).
Idle cap: not recorded (--data rows).
```

A rows file with no record counts as 900 s when every row in it is a published row, and as not recorded otherwise. For one clock, pass `--data` with rows ingested under it. With only the bundled seed, whose rows are at 900 s, the line is absent.

With `--quoted`, one line sits directly under the total. It holds the quote verbatim and is never converted or compared with the range:

```text
Quoted: "3 weeks" (calendar time, as quoted; unverified, not converted)
```

Then a table of tasks with their P50, P80, P90, how often each was on the critical path and the data cell it drew from, then the critical path, the effective parallelism, the method and the number of runs used, the runs that did not complete by harness, the weeks of the rows, and any warnings. Durations print to two significant figures: seconds under 90 s, minutes under 90 min, hours under 48 h, days beyond. The line after the method counts every loaded run, never per cell: `Not completed, by harness: <harness> N of M (S%; F failed, U unknown), ...`, then says these are recorded harness outcomes, not task acceptance, left out of the fit, and, when there are any, how many completed rows with no duration are left out too.

The next line gives the ISO weeks of the completed runs the estimate learned from, then, for each model the plan names, in plan order, the latest week holding a completed run of that model:

```text
Rows: completed runs from <week> to <week>. Latest week by model in this plan: <model> <week>, <model> <week>.
```

A model with no completed run reads `<model> none`, and a plan that names no model ends after the first sentence. The line gives weeks, never an age, so the same rows print the same line on any day.

**Your own runs beside the seed's.** Without `--data` and without `--example`, when your local store holds runs the bundled seed lacks, and you have at least one completed run in a cell the plan names, a block of its own sits above `Warnings:`, after a blank line. A run counts as the seed's when its key (`contributor`, `batch`, `offset_s`, `duration_s`) is in the seed, the key `share` and the pooling use, so a published run you relabeled locally is still the seed's, counted under your labels, as the pool and the task table count it. When every local run is published, or none of yours is a completed run in a cell the plan names, nothing prints, and `--json` holds no `own_runs` key.

```text
Your own runs beside the seed's, by cell (medians of completed runs; the range above pools both and is not adjusted by this):
  <cell>: yours <median> (n=<runs>), seed <median> (n=<runs>)
  <cell>: yours n=<runs>, too few to show (need 30), seed <median> (n=<runs>)
```

One line per distinct cell the plan names in which you have at least one completed run, in plan order, by the task's own levels as it is looked up (kind, risk after the risk rule, and the model's family when the task has a model), never the broader cell the fit falls back to. Each side counts its completed runs with a duration in that cell and shows their median from 30 runs; under 30, that side reads `n=<runs>, too few to show (need 30)`, on either side, the seed's `n=0` included. A cell where your side counts 0 prints no line. Nothing is computed between the two sides: the range above pools both, as it does without the block, and is not adjusted by it. Every other line is the same with or without it, and `--record` keeps nothing of it.

### Tokens

With `--tokens`, two more lines print after the plan's output, past the warnings and one empty line. Tokens are a second target, forecast from the same pre-run fields as the durations; they never predict a duration.

```text
Tokens for the plan: P50 <tokens>, P80 <tokens>, P90 <tokens> (input plus output tokens as each harness's reader counted them; the readers differ on cached input, so counts from different harnesses do not compare)
From the same cells as the durations above, on <N> completed runs from <week> to <week>. Raw tokens: not a cost, and not a share of any usage window. Check its coverage in the published backtest report, under Tokens, before planning on any of the three.
```

The range is the definition fixed before any token forecast was scored: the `shrunk` fit, unchanged, on the log of the tokens of completed runs that recorded a token count, with the plan's tokens summed over its tasks in each simulation, the shared session effect and cell shift included. It draws on a random stream of its own, so the durations print the same with or without `--tokens`, and the same plan, data and seed print the same token lines. Counts print to two significant figures, rounded half up, with `k` for thousands, `M` for millions and `B` for billions and beyond: `950`, `9.5k`, `95k`, `950k`, `1.2M`, `2.5B`. The unit follows the rounded count, so 999,500 prints `1.0M`. The second line counts the completed runs with a token count that the token fit learned from, and gives their first and last week, not those of the durations. The range is scored in the [backtest report](backtest.md), under Tokens, which also says how each harness's reader counts tokens.

The token range always uses the `shrunk` method on kind × risk × model cells, without size. With `--method` other than `shrunk`, or with `--use-size`, the durations come from other cells, so the second line starts `From kind x risk x model cells by the shrunk method, as every token range is, on <N> completed runs` and goes on as above.

No range prints when it would mix two ways of counting tokens: when a task's cell is thin or unseen, by the rule the warnings use (no recorded run with a token count, or an effective size below 30, so its mean leans on a broader cell and its residuals are pooled from one), and the completed runs with a token count under that task's kind come from more than one harness. A kind with no completed run with a token count reads all such runs instead, since its mean comes from them. The two lines are then one, naming those tasks; in `--json`, `tokens` is `null` and `tokens_withheld_for` lists them. With one task, and with two or more (`a and b`, `a, b and c`):

```text
Tokens for the plan: not given. <id> falls in a cell with too few runs, and the broader runs it leans on come from harnesses whose readers count cached input differently, so a range would mix two counts.
Tokens for the plan: not given. <ids> fall in cells with too few runs, and the broader runs they lean on come from harnesses whose readers count cached input differently, so a range would mix two counts.
```

When the rows hold fewer than 10 completed runs with a token count, one line takes the range's place and `tokens` in `--json` is `null`:

```text
Tokens for the plan: not given. The rows hold <N> completed runs with a token count, too few for a range: it needs at least 10.
```

Either way the rest of the output is unchanged and the command exits 0. `--record` stores nothing about tokens, and `compare`, `score` and `remaining` have no token range. `--tokens` works with `--example`; the example's own output is unchanged above the token lines. Since `--tokens` exists, `--t` no longer stands for `--turns`: it is ambiguous and exits 2; `--tu` still means `--turns`.

### Plan JSON

A plan is a JSON object, in UTF-8 or UTF-16, with or without a byte-order mark, so a file that Windows PowerShell wrote with `>` is read. Keys not listed here are ignored.

| Key | Type | Default | Meaning |
|---|---|---|---|
| `tasks` | list of task objects | required | At least one task. |
| `agent_cap` | integer, 1 or more | `1` | How many agents run at once. |
| `model` | string or `null` | `null` | The model for every task that does not name its own. `null` means no model. |

Each task:

| Key | Type | Default | Meaning |
|---|---|---|---|
| `id` | string or integer | required | Unique within the plan. An integer is read as its string form. |
| `kind` | string | required | One of `feature`, `bugfix`, `refactor`, `migration`, `tests`, `docs`, `review`, `other`. |
| `risk` | string or `null` | the kind's recorded risk: `low` for `review`, `high` for `migration`, else `normal` | One of `low`, `normal`, `high`. In the rows, risk is the agent's role, not a rating of the work. A written value is used when the rows can record that kind at that risk (`review` low, `migration` high, `other` low for research or normal, all else normal); any other value takes the kind's recorded risk and a warning names the task; `--use-risk` looks every written value up as given. |
| `size` | string or `null` | `null` | One of `S`, `M`, `L`, `XL`, `na`. Ignored, with a warning, unless `--use-size` is given. |
| `model` | string or `null` | the plan's `model` | Overrides the plan's model for this task. An explicit `null` means no model for this task; it does not inherit the plan's `model`. |
| `depends_on` | list of task ids | `[]` | Tasks that must finish before this one starts. Each must be in the plan, and the graph must have no cycle. |

The plan holds no durations: every number comes from the data. A task with a model draws from the model × kind × risk cell, and one without from kind × risk. Rows store a model's public family, so a written `model`, at plan or task level, is read as its family when it has one: a dated, dotted, upper-case or provider-prefixed id such as `claude-opus-5-5-20261001`, `claude-opus-5.5` or `anthropic/claude-opus-5-5` is looked up as `claude-opus-5-5`, and one warning names each task read that way with the family used: `model read as its public family for <task> (<family>), ...: rows store the family, so a dated, dotted or provider-prefixed id is looked up under it.` A string with no known family is looked up as written, never as `other`. A model name the data has never seen falls back to the broader cell with a wider interval and a warning, so use the model family as it appears in `agentpace runs`, such as `claude-opus-5-5`. A cell with no recorded run gets a warning that names the level that had none (kind, risk or model), which of the task's levels were therefore not used, where the mean and the residuals came from, and what is recorded under the broader cell. A cell with too few runs to stand alone gets one that says its mean was shrunk toward broader cells and names the cell its residuals were pooled from. A written risk the rows cannot record at that kind gets one that names each such task with its risk as written and the risk used.

A plan that breaks these rules is refused with exit 2. A field problem is reported by the task's position and the rule (`task #2: ...`), never by the plan's text. A dependency on an id that is not in the plan is reported with both ids; a duplicate id or a cycle is reported as such. `model` must be a string or `null`, at plan and task level.

```json
{
  "agent_cap": 2,
  "model": "claude-opus-5-5",
  "tasks": [
    { "id": "schema", "kind": "feature" },
    { "id": "research", "kind": "other", "risk": "low" },
    { "id": "api", "kind": "feature", "depends_on": ["schema"] },
    { "id": "docs", "kind": "docs", "model": null, "depends_on": ["api"] }
  ]
}
```

### `--json` output

One JSON object. Every duration is in seconds, as a number.

| Key | Type | Meaning |
|---|---|---|
| `p50`, `p80`, `p90` | number | The plan's total on the session clock: agent runs plus the gaps between them, each gap up to the idle cap. |
| `tasks` | list | One object per task, in plan order: `id` (string), `p50`, `p80`, `p90` (seconds), `cell` (the data cell it drew from, such as `feature x normal x claude-opus-5-5`, or `all`), `n` (runs in that cell, 0 when the cell was never seen), `n_eff` (the cell's effective size), `criticality` (share of simulations in which the task was on the longest chain, 0 to 1). |
| `critical_path` | list of strings | Task ids of the chain that was longest most often. |
| `critical_path_share` | number, 0 to 1 | Share of simulations in which that chain was the longest. |
| `agent_cap` | integer | From the plan. |
| `effective_parallelism` | number or `null` | The median of total work over elapsed span in past multi-run sessions, grouped by peak concurrency and taken from the nearest group at or below the cap, never above the cap. `null` when there are no multi-run sessions to learn from; one at a time is then assumed. |
| `parallelism_sessions` | integer | Sessions `effective_parallelism` was learned from. 0 when it is `null`. |
| `throughput_bound_share` | number, 0 to 1 | Share of simulations in which total work over parallelism, rather than the critical path, set the total. |
| `method` | string | The method used. |
| `size_used` | boolean | Whether `--use-size` was given. |
| `rows_used` | integer | Completed runs the estimate learned from. |
| `rows_excluded` | integer | Runs left out of the fit: those that did not complete (failed or unknown), and completed runs with no duration. |
| `outcomes` | object | Recorded harness outcomes of every row the estimate loaded, after duplicates are dropped, and never per cell: `rows`, `completed`, `failed`, `unknown`, `completed_without_duration` (completed rows with no positive duration), and `by_harness`, a list sorted by harness name of objects with `harness`, `rows`, `completed`, `failed` and `unknown`. An outcome is how the run ended in its harness, not task acceptance, and `unknown` is not counted as a failure. The counts are shown, never used to change the range. `rows` is `completed` + `failed` + `unknown`, `rows_used` is `completed` - `completed_without_duration`, and `rows_excluded` is `failed` + `unknown` + `completed_without_duration`. |
| `draws` | integer | Simulations run. |
| `seed` | integer | The random seed. |
| `warnings` | list of strings | Thin or unseen cells, ignored sizes, a written risk the estimate did not use, a model read as its family, an assumed parallelism. Pass them on. |
| `rows_first_week`, `rows_last_week` | string | The earliest and latest ISO week, such as `2026-W49`, of the completed runs the estimate learned from, as on the `Rows:` line. |
| `model_last_week` | object | One key per model the plan names, in plan order, as looked up: the latest ISO week holding a completed run of that model, or `null` when there is none. `{}` when the plan names no model. |
| `own_runs` | list | Present only when the block of your own runs is shown, under the same rule. One object per line of it, in plan order: `cell` (such as `feature x normal x claude-opus-5-5`), then `yours` and `seed`, each `{"n": <runs>, "median_s": <seconds>}`, with `median_s` `null` under 30 runs. Every other key is the same with or without it. |
| `human` | object | The human part. `status` is `not measured` or `measured`, and `included_in_total` is always `false`: no allowance for the human part is added to the total (waits shorter than the idle cap sit inside the session clock already). When measured, it also holds `source`, `per_turn_p50`, `per_turn_p80`, `per_turn_p90` (seconds per human turn), `gaps` and `sessions`. With `--review-capacity`, it holds `review_capacity_stated`, your text as given, stripped. Keys without a value are left out. |
| `idle_cap` | object | Present only when rows other than the bundled seed take part, under the same rule as the `Idle cap:` line, such as `{"seconds": 900, "sources": [{"source": "bundled seed", "seconds": 900}, {"source": "your local store", "seconds": 900}]}`. `seconds` is the one idle cap every source shares, else `null`. `sources` has one entry per source label and cap, in the line's order: `source` is `bundled seed`, `your local store` or `--data rows`, and its `seconds` is `null` when the cap is not recorded. |
| `tokens` | object or `null` | Present only with `--tokens`, after the plan's own keys: `p50`, `p80`, `p90` (the plan's tokens, as numbers), `runs` (completed runs with a token count that the token fit learned from), `first_week` and `last_week` (their earliest and latest ISO week). `null` when no range is given: a task would mix two ways of counting tokens, or the rows hold fewer than 10 completed runs with a token count. See [Tokens](#tokens). |
| `tokens_withheld_for` | list of strings | Present only when `--tokens` withheld the range to avoid mixing two ways of counting tokens, directly after `tokens`: the task ids the `not given` line names, in plan order. Absent when a range prints and when the rows hold too few runs with a token count. |

The JSON output does not change with `--record`, `--plan-name`, `--revises` or `--quoted`.

### Pull-request waits: `--prs`

agentpace runs no program and reaches no network for this. You export your merged pull requests with your own GitHub CLI, then pass the file:

```text
gh pr list --state merged --limit 500 --json createdAt,mergedAt,author,headRefName,reviews > prs.json
agentpace estimate plan.json --prs prs.json
```

`--state merged` lists only merged pull requests, and `--limit` sets the most it fetches (`gh` fetches 30 by default). Add `--repo OWNER/REPO` to export another repository. A file written as UTF-16, as a redirect in Windows PowerShell 5.1 writes it, is read as it is.

Five things are read from each pull request: `createdAt`, `mergedAt`, `author.login`, `headRefName`, and each review's `author.login` and `submittedAt`. Logins are compared and dropped, never printed, stored or put in `--json`. Every other field in the file, the title, body, URL and labels included, is never read into any output. Only merged pull requests count: an entry whose `mergedAt` is `null` is passed over.

After the plan's own output, warnings included, and after the token lines when `--tokens` is also given, then a blank line:

```text
Your pull requests, from the file you exported: <n> merged between <date> and <date> (calendar time, not the session clock).
  Pickup, opened to the first review by someone else: P50 <wait>, P80 <wait>, P90 <wait> (n = <n>; <n> merged with no such review)
  Review, that first review to merge: P50 <wait>, P80 <wait>, P90 <wait> (n = <n>)
  Opened to merge: P50 <wait>, P80 <wait>, P90 <wait> (n = <n>)
Time as a draft counts in pickup: the export holds no ready-for-review time. These are waits on your own history, not effort, and a plan task is an agent run, not a pull request: nothing here is added to the total above, multiplied by the plan or taken from it.
```

The dates are the UTC days of the first and last merge. The three stages:

- **Pickup**: from opening to the first submitted review by an account other than the pull request's author, at or before the merge. A review the author left on their own pull request, such as a reply in a review thread, is not pickup. A review submitted after the merge is not pickup either: the pull request then counts as merged with no such review. Every other account counts as someone else, bots included: agentpace does not guess which accounts are bots. To leave an account's reviews out, remove them from the file first. A review with no `submittedAt` (a pending one) or no login (a deleted account) is passed over.
- **Review**: from that first review to the merge, for the same pull requests.
- **Opened to merge**: from opening to merge, for every merged pull request.

A stage prints its P50, P80 and P90 from 30 pull requests; with fewer, its line reads `not enough merged pull requests (n = <n>, need 30)`, and pickup's adds `; <n> merged with no such review`. Waits print as the rest of the output does: hours under 48 h, days beyond.

With `--agent-branch` or `--agent-author`, the three stages print twice, under `Agent-authored, by the rule you gave:` and under `Other:`. A pull request is agent-authored when its branch name starts with a prefix you gave or its author is an account you gave. Nothing else marks one: no bot account and no commit trailer is read as an agent.

`--json` gains one key, `prs`, only with the flag; it is the last key, after `tokens` and `tokens_withheld_for` when `--tokens` is also given: `merged`, `split` (whether a rule was given), then `all`, or `agent` and `other` with a rule. Each holds `merged`, `no_review`, and `pickup`, `review` and `opened_to_merge`, each with `n` and `p50`, `p80` and `p90` in seconds, `null` under 30. It holds counts and seconds only: no date, login or branch name.

The waits are never added to, multiplied into or taken from the total, and the human part line stays as it is. `--record` stores nothing from the file. `compare`, `score` and `remaining` take no `--prs`.

Refused with exit 2, before anything is printed or recorded, with one line that names where the file breaks the format and never quotes it: `--agent-branch` or `--agent-author` without `--prs`, or with an empty value; no file at the path; a file that is not valid JSON or not a JSON list; an entry that is not an object or lacks one of the five fields; a `createdAt` or `mergedAt` that is not a UTC time such as `2026-12-10T09:30:00Z`; a merge before the opening; `reviews` that are not a list. An entry is named by its place in the file, such as `agentpace: --prs: entry 3 of the file has no reviews; export it with gh pr list --state merged --json createdAt,mergedAt,author,headRefName,reviews`. A review entry that cannot be used is passed over rather than refused.

## compare

```text
agentpace compare A B [--data PATH]... [--method NAME] [--use-risk] [--draws N] [--seed N] [--json]
```

Estimates two plans on the same rows and shows their totals side by side, for questions such as "what if this plan runs with more agents, or with fewer tasks?". The rows are fitted once. Each plan is then simulated with the same seed and draws and its own random stream, so each side is exactly what `agentpace estimate` prints for that plan with the same options.

| Option | Default | Meaning |
|---|---|---|
| `A`, `B` | none | Two plan files in the [plan format](#plan-json). Each may have its own `agent_cap`. |
| `--data PATH` | the seed data plus `~/.agentpace/runs.jsonl` if it exists | A rows file or folder. Repeatable. When given, only these rows are used, for both plans. |
| `--method` | `shrunk` | As in `estimate`. |
| `--use-risk` | off | As in `estimate`, for both plans. |
| `--draws` | `20000` | Simulations per plan. At least 100. |
| `--seed` | `20261107` | Random seed, the same for both plans. |
| `--json` | off | Print both results as JSON instead of text. |

`compare` records nothing and takes no `--record`, `--plan-name`, `--revises`, `--quoted`, `--review-capacity`, `--use-size`, `--turns` or `--example`; each of them, like any unknown flag, exits 2. It reads no plan from stdin. The human part line comes from `~/.agentpace/turns.jsonl`, as in `estimate` without `--turns`. A plan `estimate` would refuse is refused with exit 2 before anything is printed, and the message names the side, such as `agentpace: plan B: no plan file at that path`.

stdout: `Plan A, the first file:`, then plan A's text exactly as `estimate` prints it, with its idle-cap line, human part line, block of your own runs for its cells and warnings, then a blank line, `Plan B, the second file:` and plan B's text the same way, a blank line, and the comparison. No file path is printed; the sides are named by position, as in `--json`.

- `Plan totals on the session clock, side by side:`, then the P50, P80 and P90 of A and of B and the difference, B minus A, with `+` when B is longer. The difference is taken before rounding, so it can differ from the difference of the two rounded figures. A last row gives both `agent_cap` values.
- One line per side: `agent_cap N: effective parallelism X, from S sessions`, the parallelism and session count of that side's `Effective parallelism` line. With no multi-run sessions to learn from, it reads `agent_cap N: effective parallelism not learned yet, from 0 sessions`.
- When the two caps differ and parallelism was learned, one sentence on what a gap between the caps rests on. Each cap takes its parallelism from one group of recorded sessions, grouped by peak concurrency: the nearest group at or below the cap, or the lowest group when the cap is below them all (see `effective_parallelism` under [`--json` output](#--json-output)). A session whose parallelism was above the cap counts at the cap. Two plans hold the same tasks when each task of one is in the other under the same id with every field the same, in any order; the plan's `model` counts as each task's. The sentence is one of four:
  - Same tasks, different groups: `The two caps take their parallelism from different recorded sessions; the gap between the totals rests on those sessions alone.`
  - Same tasks, one group, no session in it above the lower cap: `Both caps use the same recorded sessions, so the totals match; the data cannot tell these caps apart.`
  - Same tasks, one group, a session in it above the lower cap: `Both caps use the same recorded sessions; a session whose parallelism was above a cap counts at that cap, and the gap between the totals rests on that limit alone.`
  - Different tasks: `The two plans differ in their tasks as well as in agent_cap, so the gap between the totals does not show what the caps alone change; to see that, compare the same tasks at both caps.`

  Equal caps print none of the four, and neither does a comparison with no parallelism learned.
- After the first of the four, when the plan with the larger cap has the longer total in a row of the table, one more line names those rows: `The larger cap has the longer total at P50, P80 and P90. Only the median parallelism of the recorded sessions is kept from falling as the cap rises, so this can happen; it does not show that more agents slow the same work.`
- Last: `The table is a scenario difference between two plans on the same data, not a proven saving, a linear speedup or a calendar deadline.`

stderr: the experimental-rows note, under the same rule as `estimate`, printed once for both plans.

On the seed data shipped with 0.18.0, `examples/plan.json` (cap 3) against the same plan with `"agent_cap": 4` ends with this comparison, below the two `estimate` texts:

```text
Plan totals on the session clock, side by side:
                   A          B   B minus A
P50            1.7 h     84 min     -20 min
P80            4.0 h      3.1 h     -51 min
P90            6.2 h      4.8 h     -81 min
agent_cap          3          4
agent_cap 3: effective parallelism 0.93, from 46 sessions
agent_cap 4: effective parallelism 1.27, from 10 sessions
The two caps take their parallelism from different recorded sessions; the gap between the totals rests on those sessions alone.
The table is a scenario difference between two plans on the same data, not a proven saving, a linear speedup or a calendar deadline.
```

The same plan at cap 5 against cap 6 reads one group of recorded sessions:

```text
Plan totals on the session clock, side by side:
                   A          B   B minus A
P50            1.6 h      1.6 h         0 s
P80            3.9 h      3.9 h         0 s
P90            6.1 h      6.1 h         0 s
agent_cap          5          6
agent_cap 5: effective parallelism 1.52, from 9 sessions
agent_cap 6: effective parallelism 1.52, from 9 sessions
Both caps use the same recorded sessions, so the totals match; the data cannot tell these caps apart.
The table is a scenario difference between two plans on the same data, not a proven saving, a linear speedup or a calendar deadline.
```

At cap 4 against cap 5 the larger cap has the longer total:

```text
Plan totals on the session clock, side by side:
                   A          B   B minus A
P50           84 min      1.6 h     +13 min
P80            3.1 h      3.9 h     +44 min
P90            4.8 h      6.1 h     +76 min
agent_cap          4          5
agent_cap 4: effective parallelism 1.27, from 10 sessions
agent_cap 5: effective parallelism 1.52, from 9 sessions
The two caps take their parallelism from different recorded sessions; the gap between the totals rests on those sessions alone.
The larger cap has the longer total at P50, P80 and P90. Only the median parallelism of the recorded sessions is kept from falling as the cap rises, so this can happen; it does not show that more agents slow the same work.
The table is a scenario difference between two plans on the same data, not a proven saving, a linear speedup or a calendar deadline.
```

These three tables come from the seed data shipped with 0.18.0 and are not regenerated: later data gives other numbers, and can give other sentences.

With `--json`, one object, `{"a": {...}, "b": {...}}`. Each side is the object `estimate --json` prints for that plan with the same options, keys as in [`--json` output](#--json-output), including `idle_cap` and `own_runs` when they are shown. The comparison itself is text only.

## convert

```text
agentpace convert task-master FILE --kind KIND [--kind-map ID=KIND]... [--model MODEL] [--agent-cap N] [--tag NAME]
```

Reads a [task-master](https://docs.task-master.dev/capabilities/task-structure) `tasks.json` and prints an agentpace plan, in the [plan format](#plan-json), on stdout: `agentpace convert task-master tasks.json --kind feature > plan.json`, then `agentpace estimate plan.json`. `estimate` still reads that one plan format and nothing else. `convert` writes no file, records nothing and reads nothing from `~/.agentpace`.

| Option | Default | Meaning |
|---|---|---|
| `task-master` | none | The tool the file comes from; the only one read. |
| `FILE` | none | Its task file, UTF-8 or UTF-16 JSON. |
| `--kind KIND` | required | The kind of every task, one of the kinds `estimate` accepts. No kind is guessed from a title. |
| `--kind-map ID=KIND` | none | Another kind for the task with that id. Repeatable. An id that is no task in the list is refused. |
| `--model MODEL` | none | Written as the plan's `model`. Left out of the plan when not given. |
| `--agent-cap N` | none | Written as the plan's `agent_cap`, 1 or more. Left out when not given, so `estimate` takes 1. |
| `--tag NAME` | `master` | The tag whose tasks are read, in a tagged file. |

From each task it reads `id`, `dependencies` and `status`, and counts `subtasks`; titles, descriptions, details, test strategies and every other field are never read, so none can reach the output or a message. Both of task-master's layouts are read: an object keyed by tag name, each tag holding a `tasks` list, and the older untagged file with a top-level `tasks` list, which task-master reads as the `master` tag. In an untagged file, a `--tag` other than `master` is refused.

- Each task becomes `{"id": ..., "kind": ...}`, in file order, with `depends_on` when it keeps a link. An integer id or link is written as its string form, so `1` and `"1"` are the same task. A missing or `null` `dependencies` reads as no link.
- Tasks whose `status` is `done` or `cancelled` are left out, and so is every link to them. Every other status, `pending`, `in-progress`, `review` and `deferred` among them, stays in the plan.
- A task's subtasks are not read: each task is one agent task in the plan.
- A link from a task kept in the plan to an id that is no top-level task in the list, such as a subtask's `1.2` or a deleted task, is refused, by count: dropping it would shorten the critical path unseen, and keeping it would give a plan `estimate` refuses. A task left out never enters the plan, so its own links are not checked.

stderr: one line, `left out N tasks marked done or cancelled; M subtask lists were not read`, where M counts the tasks kept in the plan that hold a non-empty `subtasks` list. A count of one reads `1 task` and `1 subtask list was not read`.

Refused with exit 2, in one line that names a task by its position (`task #2: ...`) and a problem by a count, never by the file's text, and never echoing `--tag`: a file that is not valid JSON, nested too deeply to read, or not a JSON object; a tag that is missing (`no tag by that name in the file`) or holds no `tasks` list; an empty task list (`the task list is empty: no task to estimate`); a task with no integer or string id; `dependencies` that are not a list of ids; a `status` that is not a string; a repeated id; an unknown link from a task kept; a cycle; and a list whose every task is done or cancelled. The plan printed passes the checks `estimate` makes.

## score

```text
agentpace score [ID] [--session REF | --actual DURATION]
```

Without an id, prints how your recorded forecasts held up: how many are scored, how often the actual fell within each quantile, and, for quoted timelines, how often the quote was closer than the P50. The latest score of each forecast counts. Forecasts scored from a session (`--session`, verified) and forecasts whose actual you attested (`--actual`) are rated apart, never pooled, and each group shows its rates only once it has 5 scored forecasts; until then it says how many more it needs:

```text
Your forecasts, n = 7, of which 2 attested by you.
Verified by your sessions, n = 5: actual within P50 40%, P80 80%, P90 100%. Mean pinball loss: 912 s.
Attested by you: not enough scored forecasts (n = 2, need 5), so 3 more are needed.
```

The quoted-timeline comparison is split the same way, by where the actual came from; the quote itself stays unverified. Each group needs 5 scored forecasts with a parseable quote before its comparison is shown, and a group with none prints no line for it: `Quoted timelines against actuals attested by you: not enough to rate (n = 2, need 5), so 3 more are needed.` Above the closing line it lists the forecasts not yet scored, one per line, with the id, the day it was issued (UTC), the P80, and the plan name and the forecast it revises when they were recorded:

```text
Not yet scored: 2 forecasts.
  3f9c21ab, issued 2026-12-06, P80 7.4 h, plan "auth API"
  b81e0d47, issued 2026-12-07, P80 6.1 h, plan "auth API", revises 3f9c21ab
```

The plan name is printed as a JSON string, so any character in it stays plain ASCII. When every recorded forecast has a score, or none is recorded, the list is one line: `Not yet scored: none.` A forecast leaves the list once it is scored.

With an id from `estimate --record`, scores that forecast and records the score in the ledger. Give exactly one of:

| Option | Meaning |
|---|---|
| `--session REF` | A session, or any run reference from `runs` (its session is used). The actual is the span of that session's completed local runs on its own clock. A session of one completed run scores only a forecast whose plan has one task, and is then compared with that task's row (agent run time), not the plan total: one run's span is just its duration, while the plan total also carries the throughput learned from sessions of 2 or more runs. Such a score is recorded with `"basis": "task"`; a score without it was compared with the plan total. It is refused when the session has no completed runs, when it has fewer than 2 and the plan has more than one task, when the forecast holds no task row to compare one run with, when the session ran before the forecast was issued, or when it has no cached start to prove it began after the forecast. |
| `--actual DURATION` | Your own figure, attested by you, such as `"2h"` or `"3 days"`: a number and one of `min`, `h`, `d`, `w`, `mo`, or their long forms. 1 d = 86,400 s, 1 w = 7 d, 1 mo = 30 d. |

stdout: the forecast, the actual and whether it fell within each quantile, plus the quote's ratio to the actual when one was recorded. For a one-run score the first line reads `Forecast <id>, its one task (agent run time):` and gives that task's row. stderr: a count of damaged ledger lines, if any were skipped. With `--session`, a note when your store's idle cap was never recorded:

```text
note: runs.jsonl has no recorded idle cap, so this session's span may not be on the forecast's clock.
```

or when it was recorded at a cap other than the default:

```text
note: runs.jsonl was filled with a 600 s idle cap, so this session's span is on that clock, which may not be the forecast's.
```

## remaining

```text
agentpace remaining ID (--session REF | --elapsed DURATION)
```

Cuts a recorded forecast at the time already elapsed, and prints what is left of it. With p the share of the forecast's simulated plan totals at or under the time elapsed, the time remaining at each level q is the forecast's quantile at p + q(1 - p), minus the time elapsed, by linear interpolation between the 99 points `estimate --record` kept (`totals`); below the 1st percentile, the share is interpolated from the point (0 s, share 0). Nothing is fitted and nothing is drawn: this is the recorded forecast, cut, not a new forecast, and it has no backtest of its own. The time elapsed never reaches `estimate`, a recorded forecast, a score, the backtest or a published number, and `remaining` writes nothing: the ledger is only read.

Give exactly one of:

| Option | Meaning |
|---|---|
| `--session REF` | A session, or any run reference from `runs` (its session is used). The time elapsed is the span of that session's completed local runs so far, on its own clock: finished agent runs plus the gaps between them, each gap up to the idle cap. Runs still going are not in it. One completed run is enough. The session must have started after the forecast was issued, proven as `score` proves it, from the earliest cached start, and it is refused, as `score` refuses it, when it has no completed runs (`` that session has no completed local runs; run `agentpace ingest` ``), ran before the forecast was issued (`that session ran before the forecast was issued, so the forecast cannot be cut at it`), started before it (`that session started before the forecast was issued`), or has no cached start to prove it began after the forecast (`cannot verify this session started after the forecast; use --elapsed to give your own figure`). |
| `--elapsed DURATION` | Your own figure, such as `"2h"` or `"45 min"`: a number and one of `min`, `h`, `d`, `w`, `mo`, or their long forms, as for `score --actual`. |

agentpace never picks the session: you name it, as for `score`. stdout:

```text
Forecast <id>: P50 <duration>, P80 <duration>, P90 <duration>
Elapsed: <duration> (that session's span so far on its own clock: finished agent runs plus the gaps between them, each gap up to the idle cap)
Elapsed is past: P50 yes, P80 no, P90 no
Time remaining, given the time elapsed: P50 <duration>, P80 <duration>, P90 <duration> (<share> of the forecast's simulations ran longer than the time elapsed)
This is the recorded forecast cut at the time elapsed, not a new forecast: nothing was fitted to this session, and this line has no backtest of its own. Runs still going are not in the time elapsed. Nothing was recorded.
```

The time remaining at a level can exceed the forecast's own figure at that level: when the forecast has a long tail, what remains at P80 after some time has passed without finishing can be more than the original P80. With `--elapsed`, the second line reads `(given by you)` and the sentence on runs still going is left out. A level past the forecast's 99th percentile prints `beyond the forecast's 99th percentile` for its value. When the time elapsed is itself past that point, the fourth line reads:

```text
The time elapsed is past the forecast's 99th percentile (<duration>), the last point it recorded, so the forecast says nothing about what remains.
```

It exits 2, with the ledger unchanged, for a forecast an older agentpace recorded, which holds no `totals`: `that forecast holds no simulated totals to cut (an older agentpace recorded it); record the plan again with --revises`. Such a forecast still scores as before. It also exits 2 for a plan of one task: `a plan of one task is one agent run, compared with its task row; the time remaining is given for plan totals only`. stderr, with `--session`: the same idle-cap note as `score --session`, when your store's cap was never recorded or is not the default.

## turns

```text
agentpace turns [path] [--out FILE]
```

Measures how long you wait between agent turns, from the timestamps of your Claude Code main sessions. Kept local, never shared, and never added to an estimate's total.

| Option | Default | Meaning |
|---|---|---|
| `path` | Claude Code's projects folder | Where to read from. It must exist. |
| `--out` | `~/.agentpace/turns.jsonl` | The turns file. |

stdout: the number of gaps and sessions, the wait per human turn at P50, P80 and P90, and the median share of a session spent waiting on you. stderr: the read report.

## backtest

```text
agentpace backtest [--data PATH]... [--out FOLDER] [--seed N] [--check]
```

Runs the published evaluation on held-out runs. Run it from the repository root.

| Option | Default | Meaning |
|---|---|---|
| `--data PATH` | the seed data | A rows file or folder. Repeatable. Your local store is not used unless you pass it. |
| `--out` | `docs` | Where `backtest.md`, `backtest.json` and the two charts under `assets/` go. |
| `--seed` | `20261107` | Random seed. |
| `--check` | off | Write nothing; exit 1 if the results differ from the published `backtest.json`, or `backtest.md` is missing or differs from what they render. |

stdout: what was written and the winning method, or that the numbers match. stderr: the mismatch under `--check`, and a note when the winner is not the shipped default.

## share

```text
agentpace share [--dry-run | --write] [--out-dir FOLDER] [--since YYYY-Www] [--drop-project]
                [--drop-session REF]...
```

Prepares your local rows for a data pull request. It never sends anything.

| Option | Default | Meaning |
|---|---|---|
| `--dry-run` | on | Print the exact rows `--write` would write, and write nothing. |
| `--write` | off | Write them. |
| `--out-dir` | `data/runs` | The dataset folder. Rows already present anywhere in it are left out. |
| `--since YYYY-Www` | none | Only rows from this ISO week onward. |
| `--drop-project` | off | Leave out the `project` field. |
| `--drop-session REF` | none | Leave out a whole session, in the dry run and in the file. A session, or any run reference from `runs` (its session is used). Repeatable. Its rows are left out before anything else, so they count neither as published nor in the file name's weeks. A `REF` whose session has no local row is refused with exit 2, and nothing is written. |

`share` runs only on a store whose idle cap is known to be 900 s (see [The idle cap](#the-idle-cap)). In both modes, before it reads `--out-dir` or applies any option, it refuses with exit 2, prints nothing on stdout and writes nothing when the store was filled with another cap:

```text
agentpace: runs.jsonl was filled with a 600 s idle cap, and the published dataset uses 900 s, so its rows cannot be shared. Nothing was written. To contribute, rename it and run agentpace ingest at the default cap
```

or when its cap was never recorded:

```text
agentpace: runs.jsonl has no recorded idle cap, so share cannot tell whether its rows are on the published 900 s clock. Nothing was written. Rebuild the store first: https://github.com/mohamedzhioua/agentpace/blob/main/docs/cli.md#the-idle-cap
```

`--write` adds or extends one file, `<contributor>-<first week>-<last week>.jsonl`, in `--out-dir`. If that file exists, the new rows are appended and its existing bytes are left as they are. A file holding another contributor's rows is refused with exit 2. The dry run says which of the two `--write` would do.

stdout, in a dry run: the rows, one canonical JSON object per line. stderr: what the rows reveal, how many rows the dropped sessions held (`N rows from M dropped sessions left out.`), how many were already published, a warning when any come from an experimental adapter (`validate` rejects those, so a pull request with them stays red until they are reconciled), and after `--write`, what was written and the commands to submit it, starting with `agentpace validate`. See [CONTRIBUTING.md](../CONTRIBUTING.md#contribute-your-runs).

## validate

```text
agentpace validate [PATH]...
```

Checks data files: the schema, duplicates across files, implausible values, unknown model names, experimental harnesses and anything shaped like personal data. Findings name a file, a line and a rule, never the offending value.

| Option | Default | Meaning |
|---|---|---|
| `PATH` | the seed data shipped with agentpace | Files or folders. Contributors pass `data/runs`: `agentpace validate data/runs`. |

stdout: one `file:line: rule` line per finding, or `all rows valid`. stderr: `N problems`. Exit 1 when there is any finding.

## site

```text
agentpace site [--data PATH]... [--out FILE] [--check]
```

Refreshes the data and the sentences inside the static page from the rows and `backtest.json` beside it. Run `backtest` first.

| Option | Default | Meaning |
|---|---|---|
| `--data PATH` | the seed data | A rows file or folder. Repeatable. |
| `--out` | `docs/index.html` | The page. |
| `--check` | off | Write nothing; exit 1 if the page is out of date. |

## claims

```text
agentpace claims [FILE]... [--data PATH]... [--report FILE] [--check]
```

Rewrites every number between claim markers (`<!-- claim:name -->...<!-- /claim -->`) from the data and the backtest report. Run it from the repository root, because it estimates `examples/plan.json` for the README's example output and `examples/quote-plan.json`, with `--quoted "3 months"`, for its quoted-timeline example.

| Option | Default | Meaning |
|---|---|---|
| `FILE` | `README.md` and `skills/agentpace/assets/portable-prompt.md` | Documents to update. |
| `--data PATH` | the seed data | A rows file or folder. Repeatable. |
| `--report` | `docs/backtest.json` | The backtest report the numbers come from. |
| `--check` | off | Write nothing; exit 1 if any number is stale. |

## estimate-run

Agent-facing run distribution, used internally by deliverable ETAs and vigil.
Call before dispatch; mid-run pass the measured elapsed seconds.

```text
agentpace estimate-run --model sol --kind implementation --brief task.md --cwd /repo --json
agentpace estimate-run --model sol --kind implementation --elapsed 300 --json
agentpace estimate-run --model sol --kind implementation --expect-s
agentpace estimate-run --model sol --kind implementation --vigil-meta
```

`--expect-s` prints only one integer, run P80 seconds, for vigil's overdue alarm.
`--vigil-meta` prints one line to append to `vigil hold add`:
`--expect-s <P80> --meta p50=<s> --meta p80=<s> --meta est=agentpace-<version> --meta model=<m> --meta kind=<k>`
(model and kind as learn stores them: `gemini-4-neon` is `neon`, `impl` is `implementation`).
A value with whitespace or a glob character is refused (exit 2): the line is expanded unquoted, where quotes do not help.
Dispatch first, then register the hold with that line and `--meta run=<id>`. For a T3 delegate the id is its
`taskId` (what `delegate_task` or `t3_thread_send` returned: exact, one run). The `childRunId` is exact too; the
`childThreadId` also works but names every run on the thread, so the hold's window picks the run (see `learn`).
For a Claude background agent it is the `agentId`; for Codex, the session id:

```sh
vigil hold add "$HOLD" --for none --label sol-fix $(agentpace estimate-run --model sol --kind implementation --vigil-meta) --meta run=<taskId>
```

`learn` scores the `p50`/`p80` the hold carries as the run's estimate and finds the run by `run`, not by
label and time. It cannot be combined with `--json` or `--expect-s`.
`--json` returns P50/P80/P90, method, derived features, machine term, row count
and elapsed time. `--elapsed SECONDS` conditions on survival, not subtraction
from an unconditional median. `support` counts historical survivors;
`extrapolated: true` marks elapsed times beyond empirical support. Tell the
owner when that weakens the estimate.

`--expect SECONDS` supplies an estimate actually issued before the run, for
calibration against the reference class. Never invent one from the answer
being predicted. `--human-minutes` is an explicit human-difficulty guess, not a
renamed agent estimate. `--effort`, `--session`, `--host`, `--machine`, `--data`
and `--timings` supply their corresponding context. `--method` is for declared
experiments; live defaults use the train-selected `~/.agentpace/model-policy.json`.
The rows default to `~/.agentpace/local-runs.jsonl`. No public seed rows enter.

## eta

The primary user is the agent. Answer the owner's ETA to APK/PR from the
persistent deliverable plan, not a new guessed task list on every ask.

```text
agentpace eta /project.research/plans/pilot.json --json
agentpace eta /project.research/plans/pilot.json
agentpace eta /project.research/plans/pilot.json --html eta.html
```

`--html PATH` also writes one self-contained page (inline CSS, no network; the host theme's CSS variables with fallbacks) for a preview: the commit, median and slip first, a computed "What would make it faster" card, a thin timeline rail of the schedule (one bar per open task from its start to end, coloured like its card's left border, a dashed ghost where one more agent would start it earlier) beside a card per open task, finished tasks collapsed. The `--json` result is embedded unchanged in `<script id="agentpace-state" type="application/json">`, so an agent can read the page's snapshot instead of calling `eta` again. Stdout is unchanged.

Tasks have `status` of `todo`, `running`, `done`, or `removed`. Running tasks
need `started_at`; done tasks retain `actual_s` and start/end. Scope events keep
added/removed task identities and timestamps. Todo tasks use normal forecasts;
running tasks use conditional remaining distributions; completed work is fixed.
`commit`, `p50`, `p80` are remaining seconds from issue time. `total_p50` and
`total_p80` include elapsed wall time since the plan started; `actual_work_s`
sums known done task durations, which can overlap. JSON includes resolved
per-task appetite, `needs_owner`, tail support, assumed shortcuts,
`available_spend`, configured `agent_cap` and `what_would_change_it`.

The JSON also carries what the page draws, all computed by the scheduler
(`deliverable.timeline`, `critical_path`, `speedups`):

- `schedule`: `makespan_s`, `agent_cap`, `critical_path` (what delays the end: the
  chain of binding predecessors back from the task that ends last, each one being
  whatever set the next task's start, a dependency or the task that held its agent
  slot, so at cap 1 a run of agent tasks is one chain and a machine step with slack
  is not on it), `ticks_s` (quarter points), `with_extra_agent`, and per task
  `start_s`, `end_s`, `wait_s` (ready but waiting for an agent), `bound_by` (the
  task whose end set the start, or null) and `start_with_extra_agent_s`, all for
  the median durations from now.
- `speedups`: one more agent, each catalogue cut not applied or protected by
  `--keep`/`--no-defer`, and all of them together, at the highest agent cap any of
  them uses, when that saves more than any one. Each row has `saves_s` and
  `commit_s`, both makespan differences from the same scheduler as `commit`, on
  commit cuts (`duration_basis`; the schedule above uses medians); a `saves_s` of 0
  means the candidate was checked and does not help. A row that raises the agent cap
  has `needs_owner: true` and `agent_cap`; `catalogue_id` is the extra-agents entry
  behind it, or null when the plan has none (`cost` is then `{"class": "high"}`, what
  such an entry must declare).
- per task `p80` (from the simulated draws), `notes` and `note_warnings`.

Agents attach notes to open tasks, kept in the plan state as `agent_notes`:

```text
agentpace plan note PLAN full-suite --kind cut --text 'touched modules only' --saves-s 1200
agentpace plan note PLAN docs --kind parallel --text 'independent of implement' --saves-s 1500
agentpace plan note PLAN apk --kind note --text 'waits on the signing key'
```

A note is the agent's claim, and the saving is always that claim: the scheduler
cannot know whether a task really gets shorter. With `--saves-s`, `eta` checks the
ETA effect. A `cut` asks "if this task saves that many seconds, does the ETA move
by as much": the task's cut is shortened by the claim and the makespan compared. A
`parallel` note asks the same of one more agent for this task: the task must start
earlier with it (a machine or wait step takes no agent, so it never does) and the
makespan change must match. `scheduler_saves_s` is what the scheduler found,
`why_not_backed` says when the check did not apply, and `backed` is true only
when the effect matches within half a second; the page then shows "ETA effect
checked", and otherwise the claim with the scheduler's figure beside it (in seconds
when both would print as the same minutes).

`plan note` refuses a hand-written plan file with no event log (exit 2); run
`plan init` and note on the state file. `plan note`, `plan add` and `plan scope
--add-json` refuse notes that are not an object with a kind (`cut`, `parallel`,
`note`), non-empty text and a finite `saves_s` of zero or more (only on `cut` and
`parallel`). A plan an agent edited by hand can still hold a bad note: `eta` skips
it, lists it under the task's `note_warnings` and prints the warning on the card.

Every ETA is logged with a snapshot and timestamp. `eta` automatically syncs
vigil ledger completions first. Older ad-hoc plan files get a companion
`.state.json`; use that file or explicit `plan init` for subsequent state changes.
`--now` supplies an explicit replay timestamp; omit for live work. `--ledger`
overrides the completed-items ledger for replay/testing. `--json` is stable
structured output; the text form is short enough to relay to the owner.

Policy layers are user default, inferred kind/type, configured project,
configured deliverable, plan, task. Settings live in
`~/.config/agentpace/config.json`, with `risk_appetite`, `commit_quantile`,
`agent_cap`, `projects` keyed by absolute cwd, `deliverables` keyed by type,
and an optional owner-edited `allow_spend` list. Conservative/balanced/aggressive
map to P50/P40/P30. A numeric cut must be above zero and at most 0.5. The composed
commit follows task cuts through dependencies; it is not a whole-plan quantile.
Whole-plan P50/P80 use shared residual ranks and list scheduling under the cap.

`--risk-appetite`, `--commit-quantile`, and `--task-risk ID=APPETITE` request
overrides. A cut more aggressive than the configured/inferred layer requires
an owner grant; otherwise JSON marks `needs_owner: true` and retains the baseline.
`--owner-grant '<verbatim owner quote>'` logs the authorization and timestamp.
The agent must not invent a quote or treat a vague reply as permission. Local
quote logging is an auditable attestation, not cryptographic speaker proof.

Catalogue entries declare `id`, `task`, replacement `seconds`, `savings_s`,
`basis`, added `risk`, optional `protects`, and `cost`. A cost object has `class`
(`none`, `low`, `high`) and concrete spend such as `tokens`, `usage_window_pct`
or `sandbox_hours`. Entries without cost default to none for old local plans.
`--apply ID` selects a declared shortcut. `--keep NAME` and `--no-defer TASK`
block corresponding shortcuts; no undeclared work is removed. `target_s`
reports a miss when the unchanged plan cannot fit.

High-cost options stay suggestions unless requested with `--allow-spend NAME`
and authorized by an actual owner quote or owner-edited config. A flag alone
is not authority. JSON marks suggestions `needs_owner: true`, gives their ETA
gain and cost, and text shows `available with --allow-spend NAME`. Fast/ultra
modes, extra parallel agents beyond the cap, large or extra remote sandboxes and idle
sandbox time must be high cost. Extra-agent entries use
`mechanism: extra-agents` and `agent_cap`; they remain suggestable by default.
Max reasoning effort is not a speed lever and is rejected as an accelerator.
Historical effort effects are descriptive, confounded comparisons.

Parallel machine tasks need actual resources; the cap governs agent tasks,
not host scheduling. Model uncertainty, changing scope and unknown machine
contention remain limitations. Relay every applied trade-off and spending
suggestion to the owner. Never silently apply one to make a promised ETA fit.

## plan

Maintain one file per deliverable as work progresses. Every subcommand has
`--json`; `--at` supplies an explicit epoch or ISO timestamp for replay.

```text
agentpace plan init PLAN --from DECLARED_PLAN.json --json
agentpace plan add PLAN review2 --model opus --kind review --depends-on implement --json
agentpace plan start PLAN implement --json
agentpace plan done PLAN implement --took 120 --json
agentpace plan scope PLAN --remove stretch --reason 'Owner deferred to next build' --json
agentpace plan note PLAN implement --kind cut --text 'reuse the landed row' --saves-s 900
agentpace plan sync PLAN --json
agentpace plan deliver PLAN --json
agentpace plan show PLAN --json
```

Task durations default to a two-hour limit (7200 seconds), defined by
`DEFAULT_MAX_TASK_SECONDS`. Set `max_task_seconds` to a finite positive number
in `~/.config/agentpace/config.json` to change it; `plan --config` (after the
subcommand) and `eta --config` select another configuration file.

`plan init`, `plan add` and `plan scope --add-json` refuse explicit task
`seconds` above that limit: decompose the task or recalibrate. Exactly the
limit is accepted. `plan add --took` also sets an estimate when `--seconds`
is absent. Measured `plan done --took` actuals are never refused for length.
For an intentional long task, use `plan add --allow-long 'external review window'`
or a non-empty `allow_long` reason on the task in source/plan JSON. The reason
is stored with the task. For example:

```text
agentpace plan add PLAN review-window --type wait --seconds 10800 --basis 'stated review window' --allow-long 'external review window'
```

`eta`, `plan show`, `plan sync` and the T3 panel warn once per open task whose
forecast (P50/P80 or commitment cut) or running elapsed time exceeds the limit.
An allowance does not suppress the warning: it adds `allowed: <reason>`.
Warnings name the task and say "decompose it or recalibrate"; the panel puts
them above the estimate. ETA JSON includes `warnings`; show/sync add that key
when warnings exist. Closed and removed tasks do not warn, and the limit applies
to individual tasks, not the whole plan. Show/sync use declared durations or
stored `forecast_s` if a fresh forecast cannot be calculated (for example, no
local history). Existing long plans can still be read, synced and forecast.
A running task missing a valid `started_at` produces a task-specific plan error.

`init` accepts `--cwd` without a source file. `add` accepts `--task-json` or task
flags including `--type`, `--seconds`, `--basis`, and repeated `--depends-on`.
`scope --add-json` adds a declared task; removal preserves its identity and
records the timestamp and reason. `start` refuses unfinished dependencies.
`done` needs a prior start or measured `--took`. Completed tasks are idempotent.

Put `--meta task=<plan-id>/<task-id>` on the vigil item. `sync` and `eta` close
linked successful items from `~/.local/state/vigil/items.jsonl`, preserving
ledger times and avoiding duplicate events. Unknown plan/task links are ignored.
`--ledger` on `sync` selects an explicit replay fixture. Agent and machine rows
still retain whether actuals came from a transcript or hold completion.

`deliver` refuses open tasks. Once closed/removed, it records delivery and scores
every issued ETA against actual remaining time, including coverage and pinball
loss. Forecasts retain their issued scope snapshot even if scope later changed.
The outcome is immutable on repeated `deliver` calls.

### T3 thread estimates

When T3 sets `T3_PANEL_URL`, `T3_THREAD_ID`, and `T3_PANEL_TOKEN`, plan changes
refresh the thread's estimate in the background. Set `short_name` in the plan
JSON to choose the label, or let agentpace use the first three words of the
deliverable. The last completed task removes the panel.

Run the plan command from the T3 session's checkout. Agentpace writes the
panel HTML to `<checkout>.research/agentpace/` even when the plan belongs to
another project. A linked worktree uses the main checkout's research folder.
If agentpace can't create the research directory, it uses
`<checkout>/.agentpace/`. T3 threads bound to a linked worktree may reject that
fallback. Outside a Git checkout, agentpace writes beside the plan if it is
inside the plan's workspace or research folder, and uses the agentpace state
directory otherwise.

Background forecast/export failures print the exception class and message on
stderr with the T3 token redacted. Panel updates remain best-effort.
If a panel update fails, agentpace prints the HTTP status and the error code
when T3 provides one, such as `HTTP 422 panel.html-path`.

## record

Record observed machine work instead of writing a new free-text TIMINGS row.
All forms have `--json`.

```text
agentpace record start --project /repo --what suite:full --host laptop --json
agentpace record stop --id RETURNED_ID --json
agentpace record --project /repo --what build:apk --host remote:4cpu --took 120 --json
```

Capture normalized `--what`, `--host` or sandbox class, optional `--n-tests`,
`--n-files`, `--contention`, and `--note`. One-shot `--took` is measured seconds.
Records include start/end and live in `<project>.research/timings.jsonl`, indexed
by `~/.agentpace/timings-index.json`. `--out` overrides the project store.
Unknown timing ids are refused; start/stop state lives locally. Machine lookup
uses uncontended, reviewed project/key/host observations, not estimate prose.
Pass `--plan PATH` with a one-shot record or at timer start to refresh that T3
estimate when the timing is saved.

## timings

Import old notes once and inspect parse diagnostics before trusting their
machine classes. Every form has `--json`.

```text
agentpace timings import /repo.research/TIMINGS.md --json
agentpace timings show --project /repo --json
```

`import` accepts `--project` and `--out`, is idempotent by source-line identity,
and leaves the original Markdown untouched. Only observed Took/Actual columns
are imported; ranges, killed jobs, unsupported prose and mixed agent/machine
tasks are flagged in `timings-import.json`. Unknown-host rows need review and
are excluded from automatic machine lookup. `show` groups by project, normalized
key, host, contention and review flag, showing n and P50/P80/P90 seconds.

### Optional models and local configuration

Local-estimator files honor `AGENTPACE_HOME` (default `~/.agentpace`).
`--data`, `--timings`, `--config` and `--ledger` override individual inputs.
`AGENTPACE_T3_DB` defaults to `~/.t3/userdata/statev2.sqlite`; the database is
always opened read-only. Session readers accept root arguments; defaults can
also be set with `AGENTPACE_CODEX_SESSIONS` and `AGENTPACE_CLAUDE_PROJECTS`.
`AGENTPACE_VIGIL_LEDGER` defaults to `~/.local/state/vigil/items.jsonl`.
`AGENTPACE_TIMEZONE` defaults to UTC for diagnostic overnight-gap classification.
Other named zones require a system zoneinfo database or Python tzdata.

No local labels or fitted models ship. Use `experiments/local_pilot.py --pairs
<export.json> --timing <TIMINGS.md> --report <report.json>` to derive local rows;
`--timing` is repeatable and no sibling projects are scanned automatically.
`experiments/deliverable_replay.py --input <private-asks.json> --rows <rows.jsonl>
--out <report.json>` loads replay inputs externally. Each input has asked_at,
actual_s and the pre-ask plan. Results only use earlier complete source sessions.
Private reports and replay inputs must stay outside this repository.

Direct quantiles are experimental: set model_file in model-policy.json to a
locally fitted artifact (default quantile-model.json), and select --method
quantile. Fit via agentpace.quantiles.fit on your earlier derived rows and save
the returned object as JSON. Retain a time-split holdout for evaluation.
The default method is ridge unless a local model-policy.json specifies another
method. Empty local history is an error, not a fallback to an invented ETA.
Interpolated quantile support is not a count of historical surviving runs.

### Wait risks and research reliability

Optional usage-model.json and long-risk.json contain separately fitted local
risk models. Missing or invalid optional models never block the main forecast.
Read separate_risks on run JSON and tasks[].separate_risks on ETA JSON. Unknown
conditional wait durations are null; never infer a zero-hour reset from no
observations. Supply --budget-remaining-pct only for a measured dispatch snapshot.
Only evidenced usage resets are trimmed from main labels; other pauses remain.

Research forecasts return reliable=false and their historical P50/P90. Plans
with remaining research list unbounded_tasks and commit_is_actionable=false;
quantiles remain illustrative and deadline_met is unknown. Relay that warning
to the owner. Done/removed research does not lower remaining-plan confidence.
No general research-duration reliability has been established.

## usage-gaps

```text
agentpace usage-gaps [--t3-db PATH | --no-t3] [--claude-dir PATH | --no-claude] [--codex-dir PATH | --no-codex] [--max-gap-s SECONDS] [--strong-only] [--no-collapse] [--json]
```

Measures between-run waits after a run ends on a provider usage limit and a later
run resumes the same work. Reads T3 `statev2.sqlite` strictly read-only (`mode=ro`,
`PRAGMA query_only=ON`) plus local Claude and Codex transcripts, without feeding
gaps into runtime estimates or persisting prompts or workspace paths.

Pairing precedence: `explicit-continuation` (`usageLimitContinuationOfRunId`) >
`same-t3-thread` > `same-session` (all strong) > `same-project-provider` (weak,
excluded by `--strong-only`). Intermediate zero-progress limit retries collapse
into one episode unless `--no-collapse` is passed. Gaps above `--max-gap-s`
(default `43200`, 12 hours) are classified as `owner-away` and excluded from
usage-wait P50/P80/P90 quantiles.

## learn

```text
agentpace learn [--state DIR] [--t3-db PATH] [--vigil-ledger PATH] [--claude-projects DIR] [--codex-sessions DIR] [--plans DIR]... [--json]
```

Reads runs finished since the last cursor from every source and appends one observation per run to `observations.jsonl` in the state directory (`AGENTPACE_STATE`, else `$XDG_STATE_HOME/agentpace`, else `~/.local/state/agentpace`). Running it twice adds nothing. `cursor.json` holds a finished-time watermark for T3 and the ledger (re-read with a 6 h overlap) and per-file state (`mtime_ns`, size) for transcripts and plans; a file is recorded only after it parsed. The cursor moves only after the rows are written, so a crash loses and doubles nothing. A row whose content changed (a resumed subagent) is appended again and the later line wins. A store written by an older schema is moved aside (`observations.v1.jsonl`) and rebuilt from the sources; so is a cursor whose store has no rows. A subagent resumed by its parent (a coordinator message or a system notification after a finished turn) starts a new span, and its actual is the sum of its spans, never the idle time between them.

| Source | Default location (override) | Read as |
|---|---|---|
| T3 database | `~/.t3/userdata/statev2.sqlite` (`AGENTPACE_T3_DB`) | Completed runs of every provider, Antigravity included, and runs that ended on a usage limit, with the estimator's features (effort, ordinal, concurrency, queue wait). Filtered by the cursor in SQL; opened `mode=ro`. A main-thread (non-delegated) turn is stored as `orchestrator-turn`. |
| vigil item ledger | `$XDG_STATE_HOME/vigil/items.jsonl` (`AGENTPACE_VIGIL_LEDGER`) | Completed items, linked to the run the hold watched through the orchestrator's transcript (the hold registration, the dispatch before it, the run or subagent its result names). A hold with `--meta run=<id>` is linked to that run by id alone (a T3 run id, child thread id, task id or follow-up task id, url-encoded or not; a Claude background-agent id; or a Codex session id) before any transcript, label or time is looked at, and the label never makes it a check-in or machine job. A thread id names every run on the thread: the hold claims the one run that overlaps it and started no earlier than 15 minutes before it, however many runs the thread has; a cancelled, failed or interrupted run that the hold also watched makes it `multi-run`. Any other id is exact: it names one run, and the hold may have opened late (a hold that opened after its run ended is `target-ended-first` and claims nothing). A taskId names the run its `delegate_task` or `t3_thread_send` call started, never a later run T3 started on its own. An id that matches nothing is `link-failed`, not guessed; a hold that found its run but carries no estimate or ceiling is `linked-no-estimate`. A hold carrying the estimator's `--meta p50`/`p80` is scored as that estimate (`estimate_source` `agentpace`); a hand-set `--expect-s` without them is a `ceiling`, kept apart and never scored as a P80. Either is scored against the run only when the hold watched exactly one run: a thread id that spans two is `multi-run`, an exact id is that run. Check-ins and owner waits are `checkin`; holds that name no model are `machine`. |
| Claude subagent transcripts | `~/.claude/projects` (`AGENTPACE_CLAUDE_PROJECTS`) | One observation per subagent transcript; the actual is the sum of its turns, and API-error stubs are not work. A subagent inside a delegated T3 run is linked to it and not a second sample. |
| Codex transcripts | `~/.codex/sessions` (`AGENTPACE_CODEX_SESSIONS`) | One run per completed turn; turns that ended on a usage limit are kept. |
| Plan files | every `*.research/plans` beside the current directory's project (`AGENTPACE_PLAN_DIRS`, `os.pathsep` separated) | Done agent tasks; `forecast_s` is kept as the P50 estimate. |

A missing source is reported as `absent`; a source that fails is reported as `error: <type>` and the others are still read; a bad file or row is skipped and counted. An observation holds the estimate at dispatch when one existed, the actual, model, kind, how the kind and model were labelled (`kind_source`, `model_source`), how the actual was measured (`label_source`), a category (`orchestrator-turn`, `machine`, `checkin`, then `usage-wait`, `over-12h`, `research`, `ordinary`, in that precedence), and pointers (thread id, transcript path, vigil hold and label, plan task). It never holds prompt text. The same run can appear in two sources; readers call `learn.collapse`, which drops a Codex transcript row that belongs to a T3 run, merges a vigil item with the plan task closed from it, moves a hold's estimate onto the one run it watched, and links subagents to their parent turn.

`estimate-run --learned` adds learned agent-run samples that finished after the last row of `--data`, so fresh history reaches an estimate without replaying the whole history. Orchestrator turns, holds and nested subagents are never added.

## calibration

```text
agentpace calibration [--since 7d] [--json | --md] [--out FILE] [--html PATH] [--top N] [--state DIR] [--at TIME]
```

Reads the observation store and compares runs finished in the last `--since` window (`7d`, `12h`, `2w`) with everything earlier, per model and kind and per model overall: mean pinball loss of the estimates made at dispatch, coverage of P50/P80/P90 (the share of actuals at or under each estimate; targets 50/80/90), models and kinds with little history, the largest misses with pointers, and drift flags (`p80-undercoverage`, `loss-up`). Usage-wait runs, orchestrator turns, machine jobs and check-ins are counted and not scored, and so are vigil holds that could not be tied to exactly one run, or whose run had ended before the hold started (the report lists them by reason, `target-cancelled` apart from `link-failed`). A group with no estimate shows no loss, not zero. A hand-set ceiling (a `--expect-s` with no estimator output behind it) is never in those figures: the report counts it (`estimates.ceiling`) and its own section says how often runs finished within it (`ceiling` in each group's stats), because a loose alarm that every run meets is not a calibrated P80. `--top` must be at least 1 and `--at` a finite time. The default output is Markdown; `--out` writes it to a file, owner-only (0600).

`--html PATH` also writes the report as one self-contained page (owner-only, 0600, like `--out`): the largest misses with pointers, drift flags, and one card per model and kind with P50/P80/P90 coverage bars against their targets (thin-history models are cards in the same grid with a badge and the reason), with the `--json` report embedded in `<script id="agentpace-state" type="application/json">`. Stdout is unchanged.

The report is evidence for a reader. It never changes an estimator, and its flags are thresholds, not rules.
