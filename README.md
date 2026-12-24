# agentpace

## Local ETA fork

This is a fork of [mohamedzhioua/agentpace](https://github.com/mohamedzhioua/agentpace).
It adds agent-facing plan ETAs, local execution labels, a vigil ledger reader,
and an explicit reliability flag for research tasks. Plan state tracks what is
done, running and still to do. Local history stays on your machine; no private
training rows or fitted models ship with this fork. Research totals are
illustrative rather than firm commitments.

From this checkout:

```bash
PYTHONPATH=src python3 -m agentpace --help
```

Install with `python -m pip install .`. For local commands and
configuration, see [the CLI guide](docs/cli.md#estimate-run) and
[the agent manual](skills/agentpace/SKILL.md). The sections below describe the
upstream commands and public seed dataset. MIT code licensing and the upstream
copyright are unchanged; the bundled upstream data retains its own license.

**Stop estimating agent work in human weeks.** agentpace answers "how long will this take?" from measured agent runs: a P50/P80/P90 range, with the human part (review, testing, decisions) stated on its own line and never derived from agent time.

![A dashed speech bubble holds a faded calendar that asks '3 weeks?' and sheds its pages. Beside it, two small terminal-cursor robots hold up a solid stopwatch whose dial shows a range marked P50, P80 and P90, its hand on P80.](https://raw.githubusercontent.com/mohamedzhioua/agentpace/main/docs/assets/hero.svg)

[![CI](https://github.com/mohamedzhioua/agentpace/actions/workflows/ci.yml/badge.svg)](https://github.com/mohamedzhioua/agentpace/actions/workflows/ci.yml)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)
[![Code: MIT](https://img.shields.io/badge/code-MIT-blue)](LICENSE)
[![Data: CC0-1.0](https://img.shields.io/badge/data-CC0--1.0-blue)](data/LICENSE)

## Try it

With [uv](https://docs.astral.sh/uv/), this needs no install, no clone and no history of your own:

```bash
uvx agentpace estimate --example
```

```text
<!-- claim:example_output -->
Plan total on the session clock: P50 1.7 h, P80 3.8 h, P90 5.9 h
The session clock counts agent runs and the gaps between them, each gap up to the idle cap (900 s by default), so waiting on you between runs sits inside the total up to that cap.
Human part (review, testing, decisions, waiting between agent turns): not measured. No allowance for it is added to the total above. State the human part separately; do not derive it from the plan total.

task          P50        P80        P90  critical  cell (n)
schema     24 min     61 min      1.7 h     100%  feature x normal x claude-opus-5-5 (n=502)
api        24 min     61 min      1.7 h      53%  feature x normal x claude-opus-5-5 (n=502)
ui         24 min     61 min      1.7 h      47%  feature x normal x claude-opus-5-5 (n=502)
docs         67 s      5 min     11 min      18%  docs x normal x claude-opus-5-5 (n=0)
review      3 min      8 min     13 min      82%  review x low x claude-opus-5-5 (n=1943)

Critical path: schema -> ui -> review (longest in 47% of simulations)
Effective parallelism at cap 3: 0.94 (from 51 sessions). Throughput set the total in 75% of simulations.
Method: shrunk. 5384 runs, 67 not completed so excluded. 20000 simulations, seed 20261107.
Not completed, by harness: claude-code 28 of 5184 (0.5%; 6 failed, 22 unknown), codex 39 of 267 (14.6%; 37 failed, 2 unknown). These are recorded harness outcomes, not task acceptance, and they are left out of the fit.
Rows: completed runs from 2026-W40 to 2026-W50. Latest week by model in this plan: claude-opus-5-5 2026-W50.

Warnings:
  - cell docs x normal x claude-opus-5-5: n=0. No recorded run has kind docs at risk normal with model claude-opus-5-5. Mean from docs x normal (n=22); residuals pooled from all; interval widened by the spread between models. Recorded models under docs x normal: claude-sonnet-5-5 (22).
<!-- /claim -->
```

The plan it estimated is [examples/plan.json](examples/plan.json), where each task is one agent run:

```json
{
  "agent_cap": 3,
  "model": "claude-opus-5-5",
  "tasks": [
    { "id": "schema", "kind": "feature", "risk": "normal" },
    { "id": "api", "kind": "feature", "risk": "normal", "depends_on": ["schema"] },
    { "id": "ui", "kind": "feature", "risk": "normal", "depends_on": ["schema"] },
    { "id": "docs", "kind": "docs", "risk": "normal", "depends_on": ["api"] },
    { "id": "review", "kind": "review", "risk": "low", "depends_on": ["api", "ui"] }
  ]
}
```

To estimate your own, write a plan like it and run `agentpace estimate plan.json`, or pass `-` to read it from stdin. In a plan, `depends_on` and `model` are optional, and `risk` can be left out: it defaults to the risk the rows record for the task's kind, because in the data risk is the agent's role, not a rating of the work.

### Reading the output

- **The plan total** is a range, not one number, because agent run times have a long tail and any single number misses most of the time. P50 is a coin flip. P80 is the forecast's 80th percentile, the one to plan on, not a promise: the [backtest](#backtest-how-often-it-is-wrong) shows how often it held.
- **The session clock** counts agent runs and the gaps between them, each gap up to the idle cap, so a short wait on you sits inside the total and a longer one is clipped at the cap. When your own rows or `--data` take part, an `Idle cap:` line under the total names the cap they were clipped at and says when they do not share one.
- **The human part** (review, testing, decisions, waiting between agent turns) is not measured, and no allowance for it is added. It stays on its own line, and agentpace never derives it from agent time.
- **`cell (n)`** is the group of recorded runs a task falls in, by kind, risk and model, and how many runs it holds. **`critical`** is the share of simulations in which the task was on the longest chain of dependent tasks.
- **Effective parallelism** is work divided by elapsed time, learned from recorded sessions at the plan's agent cap. It can be below 1, because a session's clock includes the time between runs.
- **`Rows:`** gives the weeks of the completed runs the range was learned from, and the latest week with a completed run of each model the plan names, so you can see how old the data behind a model is.
- **Your own runs beside the seed's** print in a block above `Warnings:`, unless you pass `--data` or `--example`, once your store holds a completed run the seed lacks in a cell the plan names. For each such cell the block gives the median of your completed runs and of the seed's. Each side shows its median from 30 runs; below that, only its count. The range above pools both and is not adjusted by it.
- **Warnings** are part of the answer. When a task's cell has no or few recorded runs, one says so, what the range could not use (the kind, the risk level or the model) and where it leaned instead.

### In your agent

```bash
npx skills add mohamedzhioua/agentpace
```

or, in Claude Code 2.1.275 or later, as a plugin:

```text
/plugin install agentpace --marketplace mohamedzhioua/agentpace
```

Either way, install the CLI first ([Install](#install)). `npx skills add` gives `/pace-estimate`, `/pace-log` and `/pace-share`; the plugin namespaces them as `/agentpace:pace-estimate`, `/agentpace:pace-log` and `/agentpace:pace-share`. The `agentpace` skill triggers by itself in both. Install one route, not both, or each skill loads twice.

Then ask your agent "How long will the billing feature take?": the skill calls the CLI.

## Why agentpace

Ask an assistant how long a feature will take and it answers in human-team time, "a few weeks", even when agents will do the work. agentpace answers from measured agent runs instead, as a standard-library Python CLI, a set of agent skills and an open CC0 dataset, and it publishes how often it is wrong.

![How long agent runs took, by task kind](https://raw.githubusercontent.com/mohamedzhioua/agentpace/main/docs/assets/run-ranges.svg)

These are <!-- claim:completed -->5,384<!-- /claim --> completed agent runs: Claude Code subagent runs and Codex turns. Half finished within <!-- claim:overall_p50 -->3 min<!-- /claim -->, and one in ten took more than <!-- claim:overall_p90 -->26 min<!-- /claim -->. All of them come from one person so far, so read [Limitations](#limitations) before trusting any of this, and consider [contributing your runs](#contribute-your-runs): [issue #2](https://github.com/mohamedzhioua/agentpace/issues/2) is the standing call.

Whether the range helps anyone else plan is an open question. The [pilot](https://github.com/mohamedzhioua/agentpace/blob/main/docs/pilot.md) tests it on your own work: forecast, do the work, check the actual, twice. agentpace sends nothing. Sign up on [issue #68](https://github.com/mohamedzhioua/agentpace/issues/68).

## Does it fit your setup?

| You want to | Works with today |
|---|---|
| Estimate a plan | Anywhere. The seed data ships inside the package, so no history of your own is needed |
| Log your own runs | Claude Code, subagent runs only: work Claude Code hands to a subagent, not the main conversation. Your rows pool with the seed, and `--data ~/.agentpace/runs.jsonl` uses only yours |
| Log your own Codex runs | Codex, one agent turn per run: `agentpace ingest --source codex` reads `~/.codex/sessions`. The published rows include Codex turns, and the backtest scores Codex on its own |
| Log your own Gemini CLI, OpenCode or Cline runs | Experimental: `--source gemini-cli`, `opencode` or `cline`. Each adapter is built from the tool's source, not yet verified on real sessions, and no published rows come from it (`validate` rejects them until the adapter is verified; [how to verify one](docs/verify-adapter.md)). Report problems in an [issue](https://github.com/mohamedzhioua/agentpace/issues) |
| Another harness | Not yet. The adapter interface takes one module per harness |

## Install

```bash
uv tool install agentpace
```

`pipx install agentpace` works too. It needs Python 3.10 or later and has no dependencies. After installing, drop `uvx` from the command above.

For the agent skills, use [In your agent](#in-your-agent): the `npx` command, or the plugin in Claude Code. Without Node, copy the four folders under [skills/](skills/) into your agent's skills folder, for example `~/.claude/skills/` for Claude Code. No skill-capable agent? Paste [the portable prompt](skills/agentpace/assets/portable-prompt.md) into any assistant.

## Skills

| Skill | Say this | You get |
|---|---|---|
| [`agentpace`](skills/agentpace/SKILL.md) | "How long will the billing feature take?", or "my manager says this is a 3-month project" | The work split into agent tasks, a measured P50/P80/P90 range with its critical path, the human part on its own line, and any quoted timeline shown beside it as unverified. Ask it to record the forecast, and when you tell it in the same conversation that the work is done, it scores the forecast against the session you name or your own timed figure |
| [`/pace-estimate`](skills/pace-estimate/SKILL.md) | `/pace-estimate plan.json`, or a task list | The same estimate for a plan you hand it, with the same record and score when you ask |
| [`/pace-log`](skills/pace-log/SKILL.md) | `/pace-log`, "log my agent runs", "that run was a bug fix" | Your runs ingested into `~/.agentpace`, labels corrected, and the opt-in hook that logs each run as it finishes |
| [`/pace-share`](skills/pace-share/SKILL.md) | `/pace-share`, only when you ask | The exact rows you could contribute, previewed first. It writes a file only after you say yes, and sends nothing |

`agentpace` triggers by itself on questions about how long software work will take. The three `/pace-*` skills run when you call them. The [portable prompt](skills/agentpace/assets/portable-prompt.md) gives a rule-of-thumb version of the same answer in assistants without skills.

### Re-answer a quoted timeline

Suppose someone has called a customer-import feature "a 3-month project". The skill splits it into agent tasks, as in [examples/quote-plan.json](examples/quote-plan.json), and passes the quote on exactly as it was given:

```bash
agentpace estimate examples/quote-plan.json --quoted "3 months"
```

```text
<!-- claim:quote_example_output -->
Plan total on the session clock: P50 3.4 h, P80 7.2 h, P90 11.0 h
Quoted: "3 months" (calendar time, as quoted; unverified, not converted)
The session clock counts agent runs and the gaps between them, each gap up to the idle cap (900 s by default), so waiting on you between runs sits inside the total up to that cap.
Human part (review, testing, decisions, waiting between agent turns): not measured. No allowance for it is added to the total above. State the human part separately; do not derive it from the plan total.

task               P50        P80        P90  critical  cell (n)
schema          24 min     61 min      1.7 h     100%  feature x normal x claude-opus-5-5 (n=502)
importer        24 min     61 min      1.7 h      41%  feature x normal x claude-opus-5-5 (n=502)
api             24 min     61 min      1.7 h      59%  feature x normal x claude-opus-5-5 (n=502)
settings-ui     24 min     62 min      1.7 h      26%  feature x normal x claude-opus-5-5 (n=502)
tests           42 min      2.0 h      3.5 h      74%  tests x normal x claude-opus-5-5 (n=3)
review           3 min      8 min     13 min     100%  review x low x claude-opus-5-5 (n=1943)

Critical path: schema -> importer -> tests -> review (longest in 41% of simulations)
Effective parallelism at cap 3: 0.94 (from 51 sessions). Throughput set the total in 77% of simulations.
Method: shrunk. 5384 runs, 67 not completed so excluded. 20000 simulations, seed 20261107.
Not completed, by harness: claude-code 28 of 5184 (0.5%; 6 failed, 22 unknown), codex 39 of 267 (14.6%; 37 failed, 2 unknown). These are recorded harness outcomes, not task acceptance, and they are left out of the fit.
Rows: completed runs from 2026-W40 to 2026-W50. Latest week by model in this plan: claude-opus-5-5 2026-W50.

Warnings:
  - cell tests x normal x claude-opus-5-5: n=3, effective n=3.0, below 30. Mean shrunk toward broader cells; residuals pooled from all; interval widened.
<!-- /claim -->
```

The quote is calendar time, as quoted, and nothing has checked it. The range is built from measured agent runs on the session clock, which counts the gaps between runs up to the idle cap. The human part is stated apart, on its own line, and no allowance for it is added to either. The quote is shown beside the range, never converted or set against it.

## Commands

| Use | What it does |
|---|---|
| `agentpace estimate <plan>` | P50, P80 and P90 for a plan, and the human part on its own line |
| `agentpace estimate <plan> --review-capacity "4 PRs a day"` | The same, with your stated review capacity shown on its own line as yours: not measured, not applied to the range |
| `agentpace estimate <plan> --data ~/.agentpace/runs.jsonl` | The same, from your own ingested runs only |
| `agentpace estimate <plan> --record --quoted "3 weeks"` | Keep the forecast on your machine, to score later or to cut at the time elapsed with `remaining`, with any timeline someone already quoted |
| `agentpace estimate <plan> --tokens` | The same, with the plan's token range after it: input plus output tokens, a second target, never a duration or a cost |
| `agentpace estimate <plan> --prs prs.json` | The same, with the waits of your own merged pull requests, from a file you exported with your own `gh`: calendar time, never added to the range |
| `agentpace compare <plan-a> <plan-b>` | Two plans' P50, P80 and P90 side by side on the same data, with the difference: a scenario difference, not a proven saving |
| `agentpace convert task-master tasks.json --kind feature` | Print a task-master task file as a plan for `estimate`, leaving out tasks marked done or cancelled. It reads ids, links and statuses, counts subtask lists without reading them, never reads titles, and writes nothing |
| `agentpace ingest [path]` | Read local agent history into rows |
| `agentpace runs` | List recent runs and their references |
| `agentpace label <ref>` | Correct the kind or risk of a run |
| `agentpace share` | Preview exact rows, or write a file to contribute |
| `agentpace score [id]` | Score a recorded forecast against a session that started after it (`--session`) or against your own timed figure (`--actual`). With no id, see how your forecasts held up: those scored from a session and those scored from your own figure are rated apart, each once it has 5 scored forecasts |
| `agentpace remaining <id>` | Cut a recorded forecast at the time already elapsed in a session you name (`--session`) or at your own figure (`--elapsed`): the time left by P50, P80 and P90. Not a new forecast, and nothing is recorded |
| `agentpace turns` | Measure how long you wait between agent turns, from your own main sessions. Kept local, never shared |
| `agentpace plan-hint` | Print the note for a Claude Code `PreToolUse` hook on `ExitPlanMode`: when the plan or the conversation states or asks how long the work will take, it asks Claude for the measured P50, P80 and P90, not days, weeks or months of human-team time. It reads nothing, writes nothing, prints no estimate and always exits 0. Nothing runs it unless you install the opt-in [`agentpace-hooks`](plugins/agentpace-hooks/README.md) plugin or add such a hook yourself |

| Maintain | What it does |
|---|---|
| `agentpace backtest` | Regenerate the published evaluation |
| `agentpace validate` | Check data files: the bundled seed by default; contributors pass `data/runs` |
| `agentpace site` | Refresh the data inside the static page |
| `agentpace claims` | Rewrite every number between claim markers in this README and the portable prompt from the data and the backtest report. With `--check`, write nothing and exit 1 if any is stale |

Every command and flag is in the [CLI reference](docs/cli.md), with the output formats, the exit codes and the files agentpace keeps.

`agentpace ingest` reads Claude Code subagent transcripts from `~/.claude/projects` and keeps rows in `~/.agentpace`, on your machine. A second run reads only what changed. To log every run as it finishes, add the opt-in hook that [`/pace-log`](skills/pace-log/SKILL.md) shows or, in Claude Code 2.1.275 or later, install the opt-in [`agentpace-hooks`](plugins/agentpace-hooks/README.md) plugin, which runs that hook and `plan-hint`: `/plugin install agentpace-hooks --marketplace mohamedzhioua/agentpace`. Use one of the two, not both, or the ingest runs twice.

There is also a [leaderboard](https://mohamedzhioua.github.io/agentpace/) of median, P75 and P90 by model, kind and risk.

## Backtest: how often it is wrong

**Bottom line.** On <!-- claim:plan_sessions -->64<!-- /claim --> held-out sessions, the whole-session P80 covered <!-- claim:plan_p80 -->81% (CI 70% to 91%)<!-- /claim --> and the P90 covered <!-- claim:plan_p90 -->91% (CI 83% to 97%)<!-- /claim -->. For a single task, the P80 covered <!-- claim:task_p80 -->80.7% (CI 75.0% to 86.2%)<!-- /claim -->, but the median miss of its P50 is <!-- claim:task_mdape -->76%<!-- /claim -->, so plan on the range, never the middle. Calibration drifts from week to week: per-session P80 coverage ran from <!-- claim:weekly_p80 -->66% to 86%<!-- /claim -->.

Every number here comes from the published rows. `agentpace backtest` regenerates them, and CI fails if they drift. The headline scores Claude Code sessions, the population the method was chosen on. Codex is [scored on its own](docs/backtest.md#by-harness). The [full report](docs/backtest.md) has every split, every baseline and every loss.

Forecasts use only what is known before a run: model, kind and risk. Whole sessions are held out, so no run can leak into its own forecast. A session counts in the week it began, with every run it made later. These headline numbers come from the same time folds that chose the method, so treat them as slightly optimistic. Weeks after <!-- claim:selection_last_week -->2026-W45<!-- /claim --> form a locked holdout that never takes part in selection. Its status: <!-- claim:locked_status -->ok<!-- /claim -->. On <!-- claim:locked_sessions -->67<!-- /claim --> whole sessions from those weeks the P80 covered <!-- claim:locked_plan_p80 -->99%<!-- /claim --> and the P90 <!-- claim:locked_plan_p90 -->99%<!-- /claim -->; a single task's P80 covered <!-- claim:locked_task_p80 -->82.4% (CI 77.1% to 87.4%)<!-- /claim -->, and week by week it ran from <!-- claim:locked_weekly_p80 -->71% to 88%<!-- /claim -->. This is the forward test. Coverage above target is also a miss, on the cautious side: on those sessions the P50 covered <!-- claim:locked_plan_p50 -->78%<!-- /claim -->, and the P90 was typically <!-- claim:locked_plan_width -->3.3x<!-- /claim --> the P50. Every interval below is a 95% bootstrap interval that resamples whole sessions.

<details>
<summary>Every number, with intervals and baselines</summary>

**Whole sessions.** Each of <!-- claim:plan_sessions -->64<!-- /claim --> later sessions with at least 5 completed runs was predicted from sessions that began in earlier weeks. These sessions come from the weeks that chose the method; the forward test above scores plan totals on the weeks after them. Another test, with whole projects held out, is listed under "Where it falls short" below.

| Forecast | Target | Got |
|---|---:|---:|
| Session finished within P50 | 50% | <!-- claim:plan_p50 -->58% (CI 45% to 69%)<!-- /claim --> |
| Session finished within P80 | 80% | <!-- claim:plan_p80 -->81% (CI 70% to 91%)<!-- /claim --> |
| Session finished within P90 | 90% | <!-- claim:plan_p90 -->91% (CI 83% to 97%)<!-- /claim --> |

P80 and P90 coverage land near target, but with this few sessions the intervals are wide, and so are the ranges: P90 is typically <!-- claim:plan_width -->2.7x<!-- /claim --> P50, and the median error of the P50 is <!-- claim:plan_mdape -->67%<!-- /claim -->. The test also uses information a real forecast would not have, namely the session's actual task list and peak concurrency, and real dependencies are not recorded. So it tests the throughput model, not dependency planning. Pinball loss on whole sessions is <!-- claim:plan_pinball -->19210 (CI 12930 to 27060)<!-- /claim --> seconds, against <!-- claim:naive_plan_pinball -->36450<!-- /claim --> for a sum of medians.

**Single tasks.** On the time split, with each session counting equally:

| Method | P80 coverage (target 80%) | Pinball loss (lower is better) | Its pinball minus agentpace's |
|---|---:|---:|---:|
| agentpace (`<!-- claim:winner -->shrunk<!-- /claim -->`) | <!-- claim:task_p80 -->80.7% (CI 75.0% to 86.2%)<!-- /claim --> | <!-- claim:task_pinball -->981 (CI 802 to 1197)<!-- /claim --> | n/a |
| Fixed 3 minutes per round | n/a | <!-- claim:rounds_pinball -->1194<!-- /claim --> | <!-- claim:rounds_pinball_gap -->+36 to +410<!-- /claim --> |
| Global median | n/a | <!-- claim:median_pinball -->1628<!-- /claim --> | <!-- claim:median_pinball_gap -->+380 to +948<!-- /claim --> |
| Naive human-time guess | n/a | <!-- claim:human_pinball -->7326<!-- /claim --> | <!-- claim:human_pinball_gap -->+5576 to +7241<!-- /claim --> |

The human-time guess is a hand-written table, an assumption rather than a measurement. A difference interval wholly above zero means that baseline is worse at the 95% level.

**Calibration is not stable from week to week.** That P80 coverage pools <!-- claim:weeks_tested -->4<!-- /claim --> test weeks, and the pooled figure hides misses in both directions. Week by week it ran from <!-- claim:weekly_p80 -->66% to 86%<!-- /claim --> with each session counting equally, and from <!-- claim:weekly_p80_row -->78% to 94%<!-- /claim --> with each run counting equally. In the last of those weeks, <!-- claim:latest_week -->2026-W45<!-- /claim -->, it was <!-- claim:latest_week_p80 -->86%<!-- /claim --> per session and <!-- claim:latest_week_p80_row -->80%<!-- /claim --> per run, from only <!-- claim:latest_week_sessions -->18<!-- /claim --> sessions. Read the pooled P80 as an average over weeks, not a promise for any one week. The [week-by-week table](docs/backtest.md#time-split-week-by-week) has every fold.

![P80 coverage by method](https://raw.githubusercontent.com/mohamedzhioua/agentpace/main/docs/assets/backtest-coverage.svg)

</details>

**Where it falls short.**

- The median error on a single task is <!-- claim:task_mdape -->76%<!-- /claim -->. Use the range, not the middle.
- Pooled, P80 coverage is <!-- claim:task_p80_row -->89.8%<!-- /claim --> when each run counts equally rather than each session, so the ranges are too wide for the small, fast runs that dominate the row count.
- A global median beats agentpace on MAPE (<!-- claim:median_mape -->216%<!-- /claim --> against <!-- claim:task_mape -->436%<!-- /claim -->), and a sum of medians beats it on plan MAPE (<!-- claim:naive_plan_mape -->86%<!-- /claim --> against <!-- claim:plan_mape -->224%<!-- /claim -->), though that sum covers only <!-- claim:naive_plan_p80 -->5%<!-- /claim --> of sessions at P80. MAPE punishes the long tail of over-forecasts that honest ranges need.
- The report lists <!-- claim:loss_count -->17<!-- /claim --> places where a baseline won. That list is generated, so it cannot be edited out.
- On the project split, which runs over both harnesses and where the largest project, a <!-- claim:project_top_harness -->codex<!-- /claim --> one, holds <!-- claim:project_top_sessions -->137 of 298<!-- /claim --> held-out sessions, P80 coverage is <!-- claim:project_p80 -->83.4%<!-- /claim -->. The contributor split <!-- claim:contributor_split -->could not run (1 contributor)<!-- /claim -->.
- The whole-session numbers above hold out later weeks, not codebases. With whole projects held out instead (<!-- claim:project_plan_sessions -->138<!-- /claim --> sessions across <!-- claim:project_plan_projects -->14<!-- /claim --> projects, each predicted from every run outside its project, later weeks included), the P80 covered <!-- claim:project_plan_p80 -->87% (CI 81% to 92%)<!-- /claim --> and the P90 <!-- claim:project_plan_p90 -->95% (CI 91% to 98%)<!-- /claim -->, and the 95% interval for a sum of medians' pinball loss minus agentpace's is <!-- claim:project_plan_gap -->+7541 to +20270<!-- /claim -->; only an interval wholly above zero shows that baseline to be worse. It is a retrospective check on <!-- claim:contributors -->1<!-- /claim --> contributor's projects, and it never chooses the method. The [report](docs/backtest.md#whole-sessions-projects-held-out-oracle-structure) has each project on its own.
- The session-weighted design this project started with did not beat the simpler unweighted one, so the simpler one shipped. The selection rule was fixed before the first result. Scoring it on Claude Code sessions only was decided after a run with Codex rows pooled in had been seen, and that [pooled result](docs/backtest.md#pooled-for-the-record) is printed in the report.

## Privacy

agentpace never stores prompts, code or commit messages, and the rows you publish hold no content, file paths or repo names. Paths live in one local place, the ingest cache in `~/.agentpace/`, which is never shared. It holds two kinds: the path of each transcript, so the next ingest re-reads only what changed, and the project folder (for Codex, the working folder), which reaches a row only as a keyed hash.

- **What gets read.** From each transcript: timestamps, model ids, token counts, tool names, error flags and two metadata keys, plus the project folder as a hash input. JSON is decoded one line at a time, so other text passes through memory, but only those values are copied out. A test plants marker strings in every sensitive field and proves none reach any output.
- **What a row holds.** Only the fields in [schema/run.schema.json](schema/run.schema.json). Every string is an enum or a strict pattern, so free text has nowhere to land.
- **Who you are.** Keyed hashes under a random secret that never leaves your machine. No email, handle or hostname goes in, so nobody can reverse them by guessing names.
- **Nothing is sent.** There is no network code in this package at all, and a test fails if any is added. Contributing is a git push you run yourself. The site loads nothing from anywhere else.

Rows are not anonymous in every sense. They link to each other, they show roughly when you worked, and a pull request ties them to your GitHub account. `agentpace share` says so before it writes anything.

## Contribute your runs

Sharing is opt-in, and your rows join a public-domain dataset.

```bash
uv tool install agentpace    # or pipx install agentpace
agentpace ingest
agentpace share --dry-run    # prints the exact rows and writes nothing
```

Read the rows. If you are comfortable with them, clone your fork and write the file into it:

```bash
git clone https://github.com/<your-fork>/agentpace && cd agentpace
agentpace share --write      # adds or extends one file under data/runs, and still sends nothing
agentpace validate data/runs # the same checks CI runs
```

Then open a pull request with that one file. A data pull request dedicates your rows to the public domain under CC0-1.0. See [CONTRIBUTING.md](CONTRIBUTING.md).

The most useful thing you can do is contribute: the contributor split cannot run until a second person does.

## How it compares

Audited at the commits listed in [docs/DESIGN.md](docs/DESIGN.md).

| | agentpace | [agent-estimate](https://github.com/kiloloop/agent-estimate) | [claude-eta](https://github.com/MMMProd-Org/claude-eta) | [agent-estimation](https://github.com/ZhangHanDong/agent-estimation) | [web-dev-estimation](https://github.com/ecappa/web-dev-estimation) | [mythical-agent-month](https://github.com/MedAdemBHA/mythical-agent-month) |
|---|---|---|---|---|---|---|
| **Base** | Observed run durations | PERT tiers in minutes | Per-turn seconds | Tool-call rounds | Human time with multipliers | Size tables with PERT |
| **Numbers come from** | Published rows | Hand-set, with a small private sample | Your own hook data | Hand-set | Hand-set | One 398-run build, unpublished |
| **Output** | P50, P80, P90 | O/M/P and sigma | P50, P80 | Low to high | Mandatory range | Likely, range, plan |
| **Runs in repo** | Yes | No | No | No | No | No, a shape file only |
| **Multi-agent** | Graph simulation, learned throughput | Graph, wave planning | No | Waves | No | Critical path, default 1.8 |
| **Published check** | Time and project holdouts, regenerated by CI | Coverage audit, needs OACP files | Walk-forward: n=285, P80 76.8%, MdAPE 79% | None | Prompt evals | One holdout: -24% and -37% |
| **Runtime deps** | None | typer, pydantic, networkx, others | None | None | None | None |

Each of these does something better than agentpace:

- **agent-estimate** binds forecasts to receipts, so one issued after work started cannot score. It also forecasts token cost, and ships as a pip package and a GitHub Action.
- **claude-eta** gives live per-turn ETAs inside a session, evaluates itself walk-forward on your own history, and has consent-gated community sharing and a repair-loop detector.
- **agent-estimation** is the simplest and most teachable model here, and it needs no data at all.
- **web-dev-estimation** has the best skill structure, with batch and re-estimate modes that work from documents before any history exists.
- **mythical-agent-month** separates machine, human and waiting time, tracks usage budgets, and openly publishes its own held-out miss.

## Limitations

- **One person's workflow.** Every run comes from <!-- claim:contributors -->1<!-- /claim --> contributor, across <!-- claim:projects -->35<!-- /claim --> projects and <!-- claim:sessions -->436<!-- /claim --> sessions, from <!-- claim:first_week -->2026-W40<!-- /claim --> to <!-- claim:last_week -->2026-W50<!-- /claim -->. One project holds <!-- claim:top_project -->70%<!-- /claim --> of runs, and three sessions hold <!-- claim:top_sessions -->34%<!-- /claim -->. It includes heavy automated fan-out, so it may not resemble your setup.
- **Not a model speed ranking.** People send harder work to stronger models, so a slower row may just mean harder tasks.
- **`feature` means any implementation work.** Without reading prompts, metadata cannot separate features, bug fixes and refactors. Those kinds stay thin until people label runs.
- **Retries are not separated.** A run's duration includes any test-fix loop inside it. `retries` counts errored tool results, a proxy, because a real retry cannot be seen without reading content, and no field that describes what happened in a run (`retries`, `tool_calls`, `tokens`, `outcome`) ever predicts a duration. Codex upkeep sessions (`compact`) are skipped; nothing else is split out.
- **Pooled by kind, risk and model only.** A cell with fewer than 30 runs leans on broader cells, with a warning. Repository size is not recorded, and `size` is an edit count measured after the run, so neither can segment the published runs. Long integration work has no cell of its own. `risk` in the rows is the agent's role (review and research agents `low`, migration agents `high`, all else `normal`), and a plan's `risk` is read the same way, so marking a task `high` does not lengthen its range.
- **Two harnesses, still one person.** The published rows hold Claude Code subagent runs and, since 0.6.0, Codex turns, all from the same contributor. Codex is scored on its own, never in the headline. Each Codex exec session is a single turn, so the session effect and the parallelism factor learn nothing from Codex, and a Codex plan borrows Claude Code's session structure. Gemini CLI, OpenCode and Cline have experimental adapters: built from each tool's source, not yet verified on real sessions, with no published rows (`validate` rejects them until each adapter is verified; [how to verify one](docs/verify-adapter.md)), and problems go in an [issue](https://github.com/mohamedzhioua/agentpace/issues). Other harnesses have no adapter.
- **No human allowance, and short waits sit inside the clock.** The plan total is a forecast on the session clock, which counts agent runs and the gaps between them, each gap up to the idle cap (900 s in the published rows). So a wait on you shorter than that sits inside the total, a longer one is clipped at the cap, and no allowance for review, testing or decisions is added. Every estimate says so on its own lines and never derives the human part from agent time. `agentpace turns` measures your own wait per human turn from your main-session timestamps and keeps it on your machine. That is elapsed time, not effort, shown beside the range and never added to it.
- **Failed runs are under-counted.** Only runs with a clear completion signal train the estimator, so P90 may run low. Recorded runs that did not complete (failed or unknown), by harness: <!-- claim:not_completed_by_harness -->claude-code 28 of 5,184 (0.5%), codex 39 of 267 (14.6%)<!-- /claim -->. Those are harness outcomes, not task acceptance, and every estimate prints the counts for the rows it loaded. Counting every run that did not complete as longer than any completed run moves the mark that one run in ten exceeds: <!-- claim:p90_bound -->claude-code from 26 min to 27 min; codex has no such mark, because more than one run in ten did not complete<!-- /claim -->. The table below splits those runs by outcome and by tool activity, with the shortest, median and longest duration in each group. It is descriptive, not a diagnosis: a row keeps the outcome, never the reason, and the error text is never copied.
  <!-- claim:incomplete_breakdown -->
  | Harness | Group | Runs | Min | Median | Max |
  |---|---|---:|---:|---:|---:|
  | claude-code | zero-tool failures | 0 | - | - | - |
  | claude-code | failures with tool activity | 6 | 3 min | 25 min | 38 min |
  | claude-code | unknown outcome, zero-tool | 1 | 3 s | 3 s | 3 s |
  | claude-code | unknown outcome, with tool activity | 21 | 4 s | 12 min | 77 min |
  | codex | zero-tool failures | 10 | 3 s | 4 s | 6 s |
  | codex | failures with tool activity | 27 | 43 s | 9 min | 2.0 h |
  | codex | unknown outcome, zero-tool | 0 | - | - | - |
  | codex | unknown outcome, with tool activity | 2 | 4 min | 4 min | 5 min |
  <!-- /claim -->
- **Size is not used by default.** Stored size is measured after a run, so it would leak the answer into the forecast.
- **The transcript format is undocumented.** It may change, and Claude Code removes old transcripts, so run `agentpace ingest` regularly.
- **Dependencies are untested.** The whole-session test cannot see real dependencies.

## Development

```bash
PYTHONPATH=src python -m unittest discover -s tests -t .
```

The tests need nothing installed. The fit and the plan simulation are in [src/agentpace/estimate.py](src/agentpace/estimate.py); the token range is in [src/agentpace/tokens.py](src/agentpace/tokens.py), and the cut that `remaining` makes is in [src/agentpace/forecasts.py](src/agentpace/forecasts.py). The reasoning behind the design is in [docs/DESIGN.md](docs/DESIGN.md).

## License

Code: [MIT](LICENSE). Data: [CC0-1.0](data/LICENSE).
