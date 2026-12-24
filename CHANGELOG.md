# Changelog

This project follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and [Semantic Versioning](https://semver.org/).

## 0.19.3 - 2026-12-19

### Fixed

- **A plan file saved by Windows PowerShell is read.** Its `>` writes UTF-16, or UTF-8 with a byte-order mark, and `estimate` and `compare` refused both, so the documented `agentpace convert task-master tasks.json --kind feature > plan.json` made a plan that `agentpace estimate plan.json` would not read there. Plans on stdin and the task file `convert` reads are covered too.
- A plan on stdin is read as UTF-8 or UTF-16, as a file is, and no longer in the locale's encoding, which on Windows could garble a task id that is not ASCII. A plan piped in another encoding, such as Windows-1252 with an accented letter, was read before and is now refused with `the plan is not UTF-8 text`.
- A plan nested too deep to parse exits 2 with `the plan is not valid JSON`, and no longer with a traceback. One in another encoding says `the plan is not UTF-8 text`.

### Changed

- **A new hero image in the README and on the site,** `docs/assets/hero.svg`. The stopwatch's dial now shows what agentpace prints, a range marked P50, P80 and P90, beside a guess that asks "3 weeks?". Those are its only words. It carries no measured value, so it still cannot hold an unchecked figure. It is a vector image and follows the browser's light or dark setting, as the charts do. `docs/assets/hero.webp` stays, because the PyPI pages of versions up to 0.19.2 load it from `main`.
- The package description says that agentpace publishes how often it is wrong, and "agent skills", because there are four. The repository's About text is the same text.
- The link preview card, `docs/assets/social-preview.png`, shows the same drawing as the new hero.
- The pilot runs to 2027-01-31, not 2027-01-02. Nobody had signed up by 2026-12-19, and the two weeks left were holiday weeks. The date moves once, and the result is reported with every sign-up and every dropout counted.

No published number moved.

## 0.19.2 - 2026-12-19

### Added

- Data: 358 rows from the maintainer, late 2026-W49 and 2026-W50, in `data/runs/4546788e7930eccd-2026-W49-2026-W50.jsonl`: 52 from W49 and 306 from W50, all Claude Code subagent runs, under the same contributor, so the dataset is still one person's. They come from 26 new sessions and from later runs of 1 session already published (19 rows, in 2026-W49). 356 completed, 1 failed and 1 has an unknown outcome. The file holds no Codex turn: every Codex turn of W50 still on disk here ran in a temporary folder, and this machine's Codex history starts 2026-12-12, so earlier turns of that week cannot be read.
  - **Withheld: 138 sessions, 211 rows,** by two filters named before any outcome was read, and left out with `share --drop-session`. None of these sessions appears anywhere in `data/runs`.
    - Sessions run in a temporary folder, 0.13.2's filter: 82 sessions, 82 rows. One is the W48 session 0.13.2 withheld; 34 are from W50 (9 Claude Code, 25 Codex); 47 also began after W50 closed.
    - Sessions begun after W50 closed: 103 sessions, 176 rows, the 47 above included. The week they began in was still open.
  - **Published keys.** Of the 410 published sessions, 45 still have transcripts on disk, and each reproduces every one of its published keys. The other 365 are no longer on disk, so nothing is re-derived from them.
  - **Not in yet:** the runs from W46 to W50 made on the maintainer's second machine. They follow as late rows in a later data change.
  - **Numbers that moved.** The shipped method stays `shrunk`. The time split's selection figures (weeks up to 2026-W45) are unchanged, because no new row belongs to a session that began in them: the winner, the whole-session and single-task coverage and losses, the baselines' gaps, and the plan widths. Every README claim that changed, from 0.19.1:
    - completed runs 5,028 to 5,384; sessions 410 to 436; the last week 2026-W49 to 2026-W50; the three largest sessions 36% to 34% of runs. Half finished within 2 min, now 3 min (138 s to 154 s); one in ten took more than 22 min, now 26 min.
    - not completed: claude-code 26 of 4,826 to 28 of 5,184, still 0.5%; codex unchanged. Failures with tool activity, 5 to 6 runs, median 23 to 25 min; unknown outcome with tool activity, 20 to 21 runs, median 15 to 12 min. Counting every run that did not complete as longer than any completed run moves claude-code's one-in-ten mark from 26 to 27 min, before from 22 to 24 min.
    - **the locked holdout:** 44 whole sessions to 67. The P50 covered 75%, now 78%; the P80 and the P90 100%, now 99% each. A single task's P80 covered 82.7% (CI 77.0% to 87.9%), now 82.4% (CI 77.1% to 87.4%); week by week 71% to 90%, now 71% to 88%.
    - places where a baseline won, 19 to 17.
    - the project split: the largest project holds 137 of 272 held-out sessions, now 137 of 298; P80 coverage 84.0% to 83.4%.
    - whole sessions with projects held out: 115 sessions to 138, across the same number of projects, 14; P80 87% (CI 81% to 93%) to 87% (CI 81% to 92%); P90 94% (CI 90% to 97%) to 95% (CI 91% to 98%); the interval for a sum of medians' pinball minus agentpace's +2279 to +20930, now +7541 to +20270.
    - the example estimate: total P50 unchanged at 1.7 h, P80 4.0 h to 3.8 h, P90 6.2 h to 5.9 h. The Opus feature cell grew from 408 to 502 runs: `schema`, `api` and `ui` 23 min at P50, now 24; 62 min (`ui` 63) at P80, now 61; 1.7 h (`ui` 1.8 h) at P90, now 1.7 h. `docs` 66 s to 67 s, 5 min unchanged, 12 to 11 min. `review` is unchanged at 3, 8 and 13 min, its cell 1876 to 1943 runs. Criticality is unchanged. Effective parallelism at cap 3, 0.93 from 46 sessions to 0.94 from 51; throughput set the total in 73% of simulations, now 75%; runs 5028 to 5384, not completed 65 to 67, claude-code 5 failed and 21 unknown to 6 and 22; the `Rows:` line ends at 2026-W50.
    - the quoted example: total P50 3.3 h to 3.4 h, P80 7.6 h to 7.2 h, P90 11.5 h to 11.0 h. `schema` and `api` 23 min, 62 min, 1.7 h to 24 min, 61 min, 1.7 h; `importer` 23 min, 63 min, 1.8 h to 24 min, 61 min, 1.7 h; `settings-ui` 23 min, 62 min, 1.8 h to 24 min, 62 min, 1.7 h; `tests` 42 min, 2.1 h, 3.7 h to 42 min, 2.0 h, 3.5 h; `review` unchanged. Criticality: `importer` 42% to 41%, `api` 58% to 59%, `settings-ui` 24% to 26%, `tests` 76% to 74%. The critical path is the same, longest in 42% of simulations, now 41%; throughput set the total in 74%, now 77%; effective parallelism, the cells and the counts as above.
    - the portable prompt's table (n; P50, P80, P90; minutes unless marked): all kinds 5,028 to 5,384, 2, 10, 22 to 3, 12, 26. `feature` x `normal`: pooled 1,869 to 1,968, 60 s, 7, 29 to 64 s, 11, 34; `claude-sonnet-5-5` 1,459 to 1,464, P80 88 s to 89 s; `claude-opus-5-5` 408 to 502, 24, 60, 76 to 25, 57, 73. `other` x `low`: pooled 77 to 95, P90 15 to 17; `claude-sonnet-5-5` 54 to 68, 4, 11, 14 to 4, 9, 13; `claude-haiku-5-5` 10 to 11 (too few runs). `other` x `normal`: pooled 660 to 780, 9, 29, 50 to 10, 31, 52; `claude-opus-5-5` 223 to 274, 21, 54, 86 to 24, 55, 80; `claude-sonnet-5-5` 114 to 153, 3, 12, 16 to 3, 9, 15; `claude-fable-5-2` 40 to 70, 17, 37, 86 to 16, 26, 42. `review` x `low`: pooled 2,394 to 2,513, 3, 7, 14 to 3, 8, 15; `claude-opus-5-5` 1,876 to 1,943, P80 5 to 6; `claude-sonnet-5-5` 197 to 198, unchanged at 3, 12, 19; `claude-fable-5-2` 55 to 106, 20, 32, 42 to 11, 24, 34. The other rows are unchanged.
    - the site and the range chart: 5,093 runs in 410 sessions, now 5,451 in 436. The chart's ranges: `feature` 60 s, 7 min, 29 min to 64 s, 11 min, 34 min; `review` 3, 7, 14 min to 3, 8, 15; `other` 8, 26, 45 min to 9, 28, 47.
  - **In the report only** (`docs/backtest.md`), the locked holdout for single tasks, each session counting equally: P90 coverage 92.9% (CI 87.8% to 96.2%) to 90.0% (CI 85.0% to 94.2%), and pinball 914 (CI 766 to 1066) to 1091 (CI 892 to 1359); every baseline is still worse at the 95% level. 2026-W49 gains 4 sessions (14 to 18), its per-session P80 coverage 90% to 88%; 2026-W50 is new, with 22 sessions and 82% (CI 69% to 92%). Whole sessions there: pinball 17460 to 15250, MAPE 89% to 78%. On the project split without its largest project, the lowest candidate was `shrunk` (952) and is now `backoff` (1011), with `weighted` at 1016 and `shrunk` at 1019; that split does not choose the method. The report's project, harness, per-harness holdout, log-scale, calibration and token tables, and the site's range for each kind and model, are regenerated and moved too.
  - **Tokens, the first forward week.** 2026-W50 is the first week that was not yet public when the token definition was fixed (2026-12-12, inside that week). With it and the late W49 rows, the locked holdout's P80 coverage per run, each session counting equally, goes from 79.5% (CI 73.2% to 84.9%) to 74.5% (CI 68.3% to 80.5%), and the P90 from 94.9% (CI 92.3% to 97.3%) to 90.3% (CI 85.7% to 94.0%). Whole sessions' P80 goes from 91% (CI 82% to 98%) to 85% (CI 76% to 93%).
- DESIGN section 3 records the reader versions on the day these rows were read, `claude --version` and `codex --version`, and the count of unparsed lines.

### Changed

- **The `tokens` description now says what each reader counts.** Checked against Codex's source (`openai/codex@ef5c0178`), Codex's `input_tokens` includes cached input, which the Codex reader does not subtract; the Claude Code reader leaves cache reads and writes out. `schema/run.schema.json` and DESIGN section 2 now say so, give each of the five readers' rule for cached input, and say that counts from different harnesses do not compare. The token line in `docs/backtest.md` gives the Claude Code and Codex rules and cites the source. This wording changes no reader, row or number.
- The `model-offset-v1` report (`experiments/model_offset/report.*`) is regenerated on this data. Its decision: awaiting the first qualifying data change, because its first gate, G0, is not met (4 of 10 affected Claude Code sessions, 7 of 50 affected rows). Gate G1, the challenger's pinball against `shrunk`, passed before and now fails: its interval was -19 to -4 and is -8 to +16, and on affected sessions it was -51 to -24 and is -45 to +292. Nothing ships from it in this release.
- Tests: the check that data values appear only inside claim markers masks the README's fixed-rounds label, "Fixed 3 minutes per round", because the median run now prints as "3 min". The value is still found anywhere else outside a marker.

## 0.19.1 - 2026-12-13

### Added

- **`agentpace-hooks`, a second, opt-in plugin in this repository's marketplace.** Installing it is the opt-in and removing it the opt-out: nothing runs for someone who installs only `agentpace`. It holds two Claude Code hooks, a README and no skill.
  - After each subagent stops (`SubagentStop`), it runs `agentpace ingest --hook`, the same hook `/pace-log` shows as a snippet to paste. Use the plugin or the snippet, not both, or the ingest runs twice.
  - When a plan is up for approval (`PreToolUse` on `ExitPlanMode`), it runs `agentpace plan-hint; exit 0`. An agentpace older than 0.19.0 answers `plan-hint` with exit 2, and exit 2 from a `PreToolUse` hook blocks the tool call, so the `; exit 0` makes the hook exit 0 with an older or missing CLI: the note is missing and the plan approval goes on. It holds in sh, Git Bash and PowerShell; `|| exit 0` exits 1 in PowerShell.

  Both hooks run the `agentpace` CLI from your PATH, which the plugin does not install; `plan-hint` needs 0.19.0 or later. The plugin sends nothing. Its README says what each hook runs, reads, writes and sends, and how to remove it.
- Tests: the marketplace lists two entries, the first unchanged; the plugin folder holds its README and `hooks/hooks.json` only; the `SubagentStop` block equals the `/pace-log` snippet; both commands parse with the CLI's own parser; and in sh the guarded command exits 0 with an older or missing CLI.

### Changed

- README, landed on `main` after 0.19.0 with no release: `plan-hint` joins the command table; "Reading the output" gains the block of your own runs; the `claims` row says it rewrites, and only checks with `--check`; the `convert` row says subtask lists are counted; the `--record` row names `remaining`; the Development line names where each range is computed.

The `agentpace` plugin, its marketplace entry and `skills/README.md` are unchanged, and `skills/` changes only the version in its `plugin.json`, so "No hook, MCP server or script ships in this plugin" stays true for it. After a real install, recorded in DESIGN section 8, the repository README names `agentpace-hooks` with its install line, and the plugin's README gains an install section. No command, output or `--json` key changed. No published number moved.

## 0.19.0 - 2026-12-13

This release carries many items in one version, where recent releases carried one each: they were built on parallel branches, which cannot each own a version number. Each branch keeps its own merge commit in the history.

### Changed

- **`estimate` prints a `Rows:` line.** It sits after the `Not completed` line and gives the ISO weeks of the completed runs the range was learned from, then the latest week holding a completed run of each model the plan names: `Rows: completed runs from 2026-W40 to 2026-W49. Latest week by model in this plan: claude-opus-5-5 2026-W49.` A model with no completed run reads `<model> none`, and a plan that names no model ends after the first sentence. It gives weeks, never an age, so the same rows print the same line on any day. Each side of `compare` prints it too. The README's two example outputs gain it, and its "Reading the output" list gains a `Rows:` bullet.
- **`estimate` can print your own runs beside the seed's.** Without `--data` or `--example`, when your local store holds runs the bundled seed lacks and you have at least one completed run in a cell the plan names, a block above `Warnings:` gives, for each such cell, the median of your completed runs and of the seed's. Yours and the seed's each show a median from 30 runs; below that, that side reads `n=<runs>, too few to show (need 30)`. A run counts as the seed's when its key is in the seed, so a published run you relabeled locally is still the seed's, counted under your labels. Each side of `compare` shows it too. It is display only: no ratio, no adjusted range, and `--record` keeps nothing of it. Per-user calibration stays deferred.
- **`--json` gains keys.** `rows_first_week`, `rows_last_week` and `model_last_week` always, and `own_runs` only when that block is shown, all before `human`. Each side of `compare --json` carries them too. No key was removed or renamed.
- **A plan's `model` is read as its public family.** A dated, dotted, upper-case or provider-prefixed id, such as `claude-opus-5-5-20261001`, `claude-opus-5.5` or `anthropic/claude-opus-5-5`, is looked up as `claude-opus-5-5`, the family the rows store. One warning names each task read that way: `model read as its public family for <task> (<family>): rows store the family, so a dated, dotted or provider-prefixed id is looked up under it.` A string with no known family is looked up as written, as before, never as `other`. So a plan that writes such an id can get another range, cell column and warnings than in 0.18.0, because its tasks now draw from the family's cell. The rule sits at the plan boundary, like the 0.12.0 risk rule: `fit`, `locate` and the backtest are unchanged. `compare` treats a plan written with a dated id and the same plan written with the family as the same tasks.
- **`estimate --record` also stores `totals`**: the 1st to 99th percentiles of the simulated plan totals, to 0.1 s, for `remaining` to cut. Forecasts recorded earlier keep their ids and still score; `remaining` refuses them.
- **Two flag abbreviations changed on `estimate`.** `--t` no longer stands for `--turns`: it is ambiguous now that `--tokens` exists, and exits 2. `--tu` still means `--turns`. `--pr` now stands for `--prs`; it was refused before. Write flags in full.
- **The backtest report's week-by-week table gains a column**: a 95% session-bootstrap interval on each week's per-session P80 coverage, from a random stream of its own per week. Every other cell of the table is unchanged.

A script that reads `estimate` output by line position needs the new layout: the `Rows:` line, the block of your own runs, and, with the new flags, the token lines and the pull-request block after the warnings.

### Added

- **`agentpace remaining ID (--session REF | --elapsed DURATION)`** cuts a recorded forecast at the time already elapsed. With `--session`, the time elapsed is the span so far, on its own clock, of a session you name, proven to have started after the forecast as `score` proves it; with `--elapsed`, it is your own figure, such as `"2h"` or `"45 min"`. It prints the forecast, the time elapsed, whether it is past each of P50, P80 and P90, and the time remaining at each, with the share of the forecast's simulations that ran longer than the time elapsed. The time remaining at a level can exceed the forecast's own figure at that level. It fits nothing, draws nothing, records nothing and has no backtest of its own, and the time elapsed never reaches `estimate`, a recorded forecast, a score, the backtest or a published number. It exits 2 for a forecast with no `totals`, for a plan of one task, and on `score`'s session refusals, two of which end in words of their own for `remaining`.
- **`agentpace convert task-master FILE --kind KIND`** prints a task-master `tasks.json` as an agentpace plan on stdout, with `--kind-map ID=KIND`, `--model`, `--agent-cap` and `--tag` (default `master`). It reads each task's `id`, `dependencies` and `status` and counts `subtasks`; titles and every other field stay unread. Tasks marked `done` or `cancelled` are left out with the links to them, and stderr says how many. Both the tagged layout and the older untagged one are read. `--kind` is required: no kind is guessed from a title. It writes nothing. `estimate` still reads one plan format.
- **`agentpace plan-hint`** prints the note for a Claude Code `PreToolUse` hook on `ExitPlanMode`: one hook object whose note asks for the measured P50, P80 and P90 of the plan total in place of a human-team timeline. It reads nothing, stdin included, writes nothing, prints no number, holds no `permissionDecision`, so the approval goes on as it would, and always exits 0, even with extra arguments or with stdin or stdout closed. No hook file or plugin ships in this release, so nothing runs it unless you add such a hook yourself.
- **`estimate --tokens`** prints the plan's token range after the plan's output: P50, P80 and P90 of input plus output tokens to two significant figures, the completed runs and weeks the token fit learned from, and where the backtest report scores it. Tokens are a second target from the same pre-run fields; they never predict a duration, and they are not a cost or a share of any usage window. No range prints, and one line says why, when a task's thin or unseen cell leans on runs from harnesses whose readers count cached input differently (the line names those tasks), or when fewer than 10 completed runs recorded tokens. `--json` gains `tokens`, and `tokens_withheld_for` when the range is withheld, only with the flag. Output without the flag is unchanged; `--record`, `compare`, `score` and `remaining` hold no tokens.
- **`estimate --prs FILE`** reads your merged pull requests from a file you exported with your own `gh pr list --state merged --json createdAt,mergedAt,author,headRefName,reviews`, and prints their pickup, review and opened-to-merge waits as P50, P80 and P90 in calendar time, each from 30 pull requests. The block prints after the plan's output, and after the token lines when `--tokens` is also given. `--agent-branch PREFIX` and `--agent-author LOGIN`, repeatable, split them by a rule you give. agentpace runs no program and reaches no network for it. Five fields are read; logins are compared, never printed, stored or put in `--json`. Nothing is added to, multiplied into or taken from the total. `--json` gains `prs`, its last key, only with the flag; `--record`, `compare`, `score` and `remaining` are unchanged.
- **The backtest report gains three sections**, each descriptive: it never chooses a method and is not counted under "Where agentpace loses".
  - "Loss on the log scale": pinball loss on the log of the duration at 0.5, 0.8 and 0.9 and summed, and skill against the global median, one minus a method's loss over the global median's, for `shrunk` and the baselines, in both weightings, on the selection folds and the locked holdout.
  - "Calibration across the range": for `shrunk`, the PIT in ten bins and coverage at 0.1 to 0.9 and 0.95; for each baseline, which gives one number for every quantile, its coverage at that number; and P80 coverage by decile of the actual duration for all of them, labelled as conditioned on the outcome. It draws no new random number.
  - "Tokens": the token range scored per run and per whole session against the global median, in both weightings, with session-bootstrap intervals, on the selection folds and the locked holdout. Its definition was fixed before any token forecast was scored and was not changed after the result was seen. The weeks up to 2026-W49 were public when it was fixed, so later weeks are its forward test. It says how each harness's reader counts tokens, with the median run per harness.
- README: the Limitations bullet on failed runs gains a generated bound for the mark one run in ten exceeds, per harness, from counts alone (claim `p90_bound`). `estimate` prints nothing new for it and no forecast moves. The command table gains `convert`, `remaining`, `estimate <plan> --tokens` and `estimate <plan> --prs prs.json`.
- DESIGN section 9 cites AgentTime, a benchmark of agents estimating their own runtime, and says why its numbers and these do not compare; section 12 lists it among the sources. Section 11 has the ruling for this round.

New published values, all generated: the bound, `claude-code from 22 min to 24 min; codex has no such mark, because more than one run in ten did not complete`. On the locked holdout the token range's P50, P80 and P90 covered 28.5%, 79.5% and 94.9% of held-out runs with each session counting equally, and 18%, 91% and 100% of 44 whole sessions; on the selection folds, 37.0%, 58.0% and 73.4%, and 41%, 53% and 75% of 64 whole sessions. The median run holds 6,242 tokens for claude-code and 1,454,000 for codex. On the log scale `shrunk`'s summed skill against the global median, each session counting equally, is 0.56 on the selection folds and 0.68 on the locked holdout.

For a plan that names its models by family, or names none, `estimate`'s range, its other lines and every key it printed before are unchanged, and so are the method, `fit`, `locate`, the five methods and their random streams: each new draw uses a stream of its own. `docs/backtest.json` gains keys only. Every claim the README carried in 0.18.0 holds the same value, and the example outputs gain only the `Rows:` line. `docs/cli.md` has the reference, and DESIGN section 11 the ruling. No published number moved.

## 0.18.0 - 2026-12-07

### Added

- **`agentpace compare A B` shows two plans side by side, on the same data.** The rows are fitted once and each plan is simulated with the same seed and draws, so each side is exactly what `agentpace estimate` prints for that plan: its total on the session clock, idle-cap line, human part line, task rows and warnings. Below them a table gives the P50, P80 and P90 of both totals, the difference, B minus A, and both `agent_cap` values. It takes `--data`, `--method`, `--use-risk`, `--draws`, `--seed` and `--json`. The sides are named by position, `Plan A` and `Plan B`; no file path is printed.
- One line per side says what its parallelism was learned from: `agent_cap N: effective parallelism X, from S sessions`. When the two caps differ, one sentence says what the gap rests on. With the same tasks, that is the recorded sessions each cap reads; or nothing, when both caps read the same sessions and the totals match; or the cap's own limit, when the lower cap limits one of those sessions. When the tasks differ too, it says the gap does not show what the caps alone change.
- When the plan with the larger cap has the longer total, `compare` names the rows and says this does not show that more agents slow the same work. On this release's seed, `examples/plan.json` is longer at cap 5 than at cap 4: the recorded groups are kept from falling in their median only.
- The last line is fixed: `The table is a scenario difference between two plans on the same data, not a proven saving, a linear speedup or a calendar deadline.`
- `compare --json` prints `{"a": {...}, "b": {...}}`, each side the object `estimate --json` prints, with `idle_cap` when it is shown. The table and its sentences are text only.
- `docs/pilot.md`: an optional step to compare two plans before recording the one you choose. The README's command table lists `compare`.

`compare` records nothing and takes no `--record`, `--plan-name`, `--revises`, `--quoted`, `--review-capacity`, `--use-size`, `--turns` or `--example`, and reads no plan from stdin. A plan `estimate` would refuse exits 2 with the side named, before anything is printed. `estimate`, its output and `--json`, the method and every published number are unchanged. `docs/cli.md` has the reference, and DESIGN section 11 the ruling.

## 0.17.1 - 2026-12-06

### Changed

- The estimating skills (`agentpace`, `/pace-estimate`) walk the cycle: record, work, score. When you ask, they record the forecast with `estimate --record`, with `--plan-name` only for a name you gave and `--revises` for a forecast it replaces. After the work they score it with `score <id> --session <ref>` on the session you name, never one they pick, or with `score <id> --actual` on your own timed figure, never one they worked out. They relay the lines `score` prints, a refusal included, and never compute a rate. No frontmatter changed.
- `docs/cli.md`, under The idle cap: what happens to a default store started at another cap. The hook adds nothing to it and says nothing, an ingest by hand at the default is refused, and `score --session` is refused for want of a cached start unless a default-cap ingest of that session also ran, into any file. It gives the steps back to one store at the default cap.
- `docs/pilot.md`: a cycle records with `--plan-name`, records a changed plan with `--revises`, and finds the forecast with `agentpace score`. Both flags need 0.15.0 or later.

### Added

- `docs/skill-smoke.md`: prompt 9, the cycle in five turns of one session, and a rule that no other prompt may record. The record gains the rows of 2026-12-06. Prompts 1, 3, 5, 6, 7 and 9 passed the first run.
- Tests: a full cycle (record, ingest, score, summary) through the CLI in a scratch home, on a synthetic Claude Code history and on a synthetic Codex rollout, with the real start lookup; and a session score on a store of published rows, which prints no idle-cap note.

No command, output, `--json` key or published number changed.

## 0.17.0 - 2026-12-06

### Changed

- **`agentpace score` with no id rates verified and attested forecasts apart.** A forecast scored from a session (`--session`) is verified; one whose actual you gave (`--actual`) is attested. Each group gets its own line, with its own within-range rates and mean pinball loss, shown only once that group has 5 scored forecasts; until then the line gives its count and how many more are needed. No pooled rate is printed: 5 scored forecasts split 4 and 1 show no rate, where 0.16.0 rated them together.
- The latest score of each forecast is taken first and the forecasts are split after that, so scoring a forecast again can move it to the other group.
- The quoted-timeline comparison is split the same way: one line per group that holds a scored forecast with a parseable quote, rated only from 5 of them. The lines begin `Quoted timelines against actuals verified by your sessions` and `Quoted timelines against actuals attested by you`; the quote itself stays unverified.
- **The summary's lines changed.** `Actual within: P50 ...` is now `Verified by your sessions, n = 5: actual within P50 ...` or `Attested by you, n = 5: actual within P50 ...`. `Not enough scored forecasts (n = 2, need 5).` is now one line per group, such as `Attested by you: not enough scored forecasts (n = 2, need 5), so 3 more are needed.` Both group lines always print, so the summary is at least one line longer. A script that matches the old lines, or reads this output by line position, needs the new layout.

### Fixed

- A score record with no `verified` key counts as attested. Before, `agentpace score` with no id stopped on it with an error. agentpace has never written such a record; a hand-edited ledger could hold one.

The first line, the `Not yet scored` list and the closing line are unchanged, and so are `score ID`, the ledger file, `estimate`, `--json` and every published number. These rates are your own: they stay local and never enter the README. `docs/cli.md`, `docs/pilot.md` and DESIGN section 11 describe the split.

## 0.16.0 - 2026-12-06

### Added

- `score <id> --session <ref>` takes a session with one completed run, such as a single Codex turn, when the forecast's plan has exactly one task. The run's duration is compared with that task's row (agent run time), not the plan total: the total also carries the throughput learned from sessions of 2 or more runs, while one run's span is just its duration. The output says so: its first line reads `Forecast <id>, its one task (agent run time):` and gives the task's row, and the `Actual:` line names the one completed run. A quote, when one was recorded, is compared with the task's P50.
- Such a score is recorded with `"basis": "task"`. A score without the key was compared with the plan total, as every earlier score was. `agentpace score` with no id reads each score on its basis.

### Changed

- The refusal for a session with too few completed runs has new words. With none: "that session has no completed local runs; run `agentpace ingest`". With one, against a plan of more than one task: "that session has fewer than 2 completed local runs, and only a plan of one task scores against one run; run `agentpace ingest`, or use --actual to attest it". A one-task forecast that holds no task row is refused too. A script that matches the old line needs the new ones.
- A score whose `basis` is anything but `task` is skipped and counted with the damaged lines, never guessed at. agentpace writes no other.
- The pilot guide says one run scores from 0.16.0. The guide and the report form now ask for the P50, P80 and P90 on the `Forecast` line that `score` printed, and for what they were compared with: the plan total, or one task.

The session is still one you name, and it still scores only when its cached start shows it began after the forecast; a refusal leaves the ledger unchanged. `--actual` still compares with the plan total. A session of 2 or more completed runs scores as before, and an existing ledger reads as before. agentpace 0.15.1 and earlier read a `"basis": "task"` score against the plan total, so read such a ledger with 0.16.0 or later. `estimate` output, `--json` and every published number are unchanged.

## 0.15.1 - 2026-12-06

### Added

- The `skills/` folder is a plugin that Anthropic's plugin directory can take: `skills/.claude-plugin/plugin.json`, an icon, and `skills/README.md`, which says what the skills run, read, write and send. The four skills are unchanged.
- A `directory` branch marks the latest release, for the directory to follow.

The plugin is not listed yet; README and skills name that route once it is live. `npx skills add` and the marketplace install work as before. No command, output or published number changed.

## 0.15.0 - 2026-12-06

### Added

- `estimate --record --plan-name NAME` stores your own name for the plan with the forecast, as `plan_name`: one line of at most 80 characters, never taken from the plan's file name. `--revises ID` stores the id of the recorded forecast this one revises, as `revises`. A revision is a new forecast; the original stays as it was. Both need `--record`. A bad name, an id no recorded forecast has, either flag without `--record`, or `--plan` exits 2 before anything is printed, with the ledger unchanged.
- `agentpace score` with no id lists the forecasts not yet scored, above its closing line: id, issue date (UTC), P80, and the plan name and revised forecast when recorded. It prints `Not yet scored: none.` when nothing waits. A script that reads this output by line position needs the new layout.

### Changed

- `--rev` and `--revi` no longer stand for `--review-capacity`, now that `--revises` exists. Write the flag in full.

### Fixed

- A record appended to a ledger whose last line lacks its newline starts on its own line, and is no longer joined to that line.

The plan name stays in the local ledger; `share` never reads it. The pilot guide and report form now list plan names among what not to paste. A forecast recorded without the new flags has the same fields as before. `estimate` output, `--json` and every published number are unchanged.

## 0.14.2 - 2026-12-06

### Added

- A pilot kit, to test the forecasts on other people's work. `docs/pilot.md` gives the steps: setup in three commands for one harness, then two cycles in two ISO weeks by 2027-01-02, each a recorded forecast, the work and the actual (`score --session`, or `score --actual` when the session cannot be scored). When attesting, time from the first agent start to the last agent finish, a pause longer than 15 minutes counting as 15 minutes: the session clock at its 900 s idle cap. The human part is reported apart, as the tester's own figure.
- An issue form, "Pilot report": version, harness, setup time, each cycle's forecast against its actual and whether that came from `--session` or `--actual`, the planning decision the range changed or "none", friction, and whether the tester stopped. Stopping and "it did not help" are results.
- README and CONTRIBUTING point to the pilot; sign-up is issue #68.

agentpace sends nothing: the report is a public issue the tester writes. No command, output or published number changed.

## 0.14.1 - 2026-12-06

### Added

- README: the Limitations bullet on failed runs gains a generated table (claim `incomplete_breakdown`) that splits each harness's not-completed runs four ways: failed or unknown outcome, each with no tool call or with tool activity. Each group shows its runs and its shortest, median and longest duration; an empty group shows 0 runs and `-`. It says how runs ended, never why. The groups add up to `not_completed_by_harness`; tests check that, and `claims --check` covers the table.
  - Today: claude-code: failed 0 zero-tool, 5 with tools (3 min, 23 min, 38 min); unknown 1 zero-tool (3 s), 20 with tools (4 s, 15 min, 77 min). codex: failed 10 zero-tool (3 s, 4 s, 6 s), 27 with tools (43 s, 9 min, 2.0 h); unknown 0 zero-tool, 2 with tools (4 min, 4 min, 5 min).
  - No forecast, estimate output, `--json` key, row or backtest number changes.

## 0.14.0 - 2026-12-06

### Changed

- **`agentpace estimate` prints a new human part line.** It ends "State the human part separately; do not derive it from the plan total." in place of "State it separately; do not derive it from the agent time." The measured form, printed by `estimate` and `score` after `agentpace turns`, ends "Do not derive the human part from the plan total." The total is on the session clock, so "the agent time" misnamed it. A script that matches the old line needs the new one. The first line, every number and `--json` are unchanged.
- The estimating skills (`agentpace`, `/pace-estimate`) never say the human part is "not included", "left out" or "excluded", and never tell the user to add it to the total: waits shorter than the idle cap already sit inside the session clock. They call the per-task rows agent run time. The `/pace-estimate` description says "ranges for the plan total on the session clock"; no other frontmatter changed.
- The portable prompt's step 7 says "from that total". README and `docs/cli.md` say "measured agent runs" and "never converted", no longer "converted into agent time".
- The report and DESIGN section 6 no longer call the time-split whole-session test "the forward test of plan totals". Its sessions come from the weeks that chose the method; the forward test is the locked holdout. Both now say what a time fold trains on: sessions that began in earlier weeks, each with every run it made later, so a fold can train on runs dated after its test week, as first happened in 0.13.2. `docs/backtest.md` is regenerated: two sentences change, no number.

### Added

- `docs/skill-smoke.md`: three meanings gate prompts 1, 3, 5, 6 and 7, and the record gains the 13 rows of 2026-12-06. Seven of eight passed the first run. Prompt 1 failed: under a correct block it said to treat the human part "as a separate amount on top". The wording was amended once at the review and the five gated prompts ran again: all five passed. The failed row stays.

No published number moved, and `docs/backtest.json` is unchanged.

## 0.13.3 - 2026-12-06

### Added

- README: the locked holdout's result beside its status, in seven generated claims. On 44 whole sessions from 2026-W46 to 2026-W49 the P80 covered 100% and the P90 100%; a single task's P80 covered 82.7% (CI 77.0% to 87.9%), and week by week it ran from 71% to 90%.
  - **Fixed before any number was seen:** that sentence and "This is the forward test.", word for word, five claims.
  - **Added after they were seen:** one sentence, two claims. Both whole-session figures came out above target, which is a miss on the cautious side, so the README prints the P50's coverage, 75%, and the typical P90 to P50 ratio, 3.3x (2.7x on the selection weeks).
  - The whole-session figures carry no interval: the report holds none, and with every session inside its P80 a session bootstrap would print 100% to 100%.
  - The 44 are the sessions with 5 or more completed runs. The single-task and weekly figures cover all 51 Claude Code sessions of those weeks, 1,199 runs.

### Changed

- README: the time-split whole-session test is no longer called "the forward test of plan totals". It scores the weeks that chose the method; the forward test is the locked holdout. The report and DESIGN section 6 keep the old name until 0.14.0.
- No published number moves. `backtest.py`, `docs/backtest.json` and `docs/backtest.md` are unchanged.

## 0.13.2 - 2026-12-06

### Added

- Data: 1,663 rows from the maintainer, late 2026-W45 to 2026-W49, in `data/runs/4546788e7930eccd-2026-W45-2026-W49.jsonl`: 1,607 Claude Code subagent runs and 56 Codex turns, under the same contributor, so the dataset is still one person's. They come from 117 new sessions (61 Claude Code, 56 Codex) and from later runs of 4 sessions already published (312 rows, in 2026-W45 and W46). The Codex turns are all from 2026-W48 and W49; Codex history on disk starts 2026-11-28.
  - **Withheld: 1 session, 1 row.** The maintainer's tooling sessions were chosen by a filter named before any outcome was read: Codex rollouts whose working folder is a temporary folder, or which ran as `codex exec` in this repository; Claude Code subagent runs in a project whose folder is a temporary folder. One session matched, a Claude Code session run from a temporary folder on 2026-11-23, and it is left out with `share --drop-session`. Its batch appears nowhere in `data/runs`, so its 1 row is withheld and none stays. The three Codex rollouts of the maintainer's own tooling on 2026-11-07, image runs for the hero illustration, are no longer on disk, so nothing from them is in this file. The 0.6.0 file cannot hold them: it was committed at 20:15 that day (`8a3899b`) and has not changed since, and those runs came after it, for the illustration committed at 20:58 (`9c5544c`). As a second check, none of the nine maintainer scratch folders on record hashes to a published project.
  - **Published keys.** Of the 293 published sessions, 6 still have transcripts on disk, and each reproduces every one of its published keys, so none is withheld. 4 of them gained later runs, which are in this file. The other 287 are no longer on disk, so nothing is re-derived from them.
  - **Numbers that moved.** The shipped method stays `shrunk`, by the tie rule: `weighted` has the lowest selection loss, 975.6 against 981.2, inside the interval (-17.2 to +27.0). The frozen-method fixture and the pin test are unchanged. Every README claim that changed, from 0.13.1:
    - completed runs 3,383 to 5,028; sessions 293 to 410; projects 21 to 35; the last week 2026-W45 to 2026-W49; the largest project 67% to 70% of runs; the three largest sessions 45% to 36%; one run in ten took more than 20 min, now 22 min. Half still finish within 2 min.
    - not completed, by harness: claude-code 13 of 3,219 (0.4%) to 26 of 4,826 (0.5%); codex 34 of 211 (16.1%) to 39 of 267 (14.6%).
    - **the locked holdout:** "not enough data (no weeks after 2026-W45 yet)" to "ok", with 44 sessions of 5 or more completed runs after 2026-W45, where 20 are needed. Its results are printed in `docs/backtest.md` under "Locked holdout" from this release; the README states them in 0.13.3, in a sentence fixed before they were seen.
    - The selection-period figures move for two reasons, both from the rule that a session belongs to the week of its first run (DESIGN section 6). Sessions from late 2026-W45 join the W45 fold. And a session that began in 2026-W44 gained 284 runs in 2026-W46: they are scored in the W44 fold (1,645 to 1,929 runs) and they train the W45 fold, the first time a selection fold trains on runs dated after its test week. Leaving them out of that training changes neither the lowest candidate, the tie nor the shipped method. Selection losses: global 1276 to 1167, kind 1496 to 1372, backoff 1364 to 1258, shrunk 1047 to 981.2, weighted 1044 to 975.6.
    - whole sessions 56 to 64; P50 coverage 59% (CI 45% to 71%) to 58% (CI 45% to 69%), P80 80% (CI 70% to 91%) to 81% (CI 70% to 91%), P90 91% (CI 84% to 98%) to 91% (CI 83% to 97%); pinball 19720 (CI 13260 to 28000) to 19210 (CI 12930 to 27060), against a sum of medians' 37990 to 36450; plan MAPE 249% to 224%, the sum of medians' 85% to 86%.
    - single tasks: P80 coverage per session 77.7% (CI 71.4% to 83.8%) to 80.7% (CI 75.0% to 86.2%), per run 88.8% to 89.8%; MdAPE 78% to 76%; pinball 1047 (CI 831 to 1316) to 981 (CI 802 to 1197); MAPE 494% to 436%, against the global median's 234% to 216%.
    - baselines' pinball: fixed rounds 1308 to 1194, its gap +75 to +467 now +36 to +410; global median 1719 to 1628, +373 to +991 now +380 to +948; the human-time guess 7569 to 7326, +5725 to +7439 now +5576 to +7241.
    - week by week, per run, 60% to 94% now 78% to 94% (per session unchanged, 66% to 86%). In 2026-W45, the last selection week: per session 66%, now 86%; per run 60%, now 80%; sessions 8, now 18.
    - places where a baseline won, 21 to 19.
    - the project split: the largest project, a Codex one, holds 137 of 212 held-out sessions, now 137 of 272; P80 coverage 88.9% to 84.0%.
    - whole sessions with projects held out: 63 sessions across 11 projects to 115 across 14; P80 87% (CI 79% to 95%) to 87% (CI 81% to 93%); P90 95% (CI 89% to 100%) to 94% (CI 90% to 97%); the interval for a sum of medians' pinball minus agentpace's -7019 to +27430, now +2279 to +20930, wholly above zero for the first time; the check stays retrospective and never chooses the method.
    - the example estimate: total P50 2.4 h to 1.7 h, P80 5.9 h to 4.0 h, P90 9.0 h to 6.2 h. The Opus feature cell grew from 205 to 408 runs: `schema` 30 min, 85 min, 2.5 h to 23 min, 62 min, 1.7 h; `api` 30 min, 87 min, 2.5 h to 23 min, 62 min, 1.7 h; `ui` 30 min, 86 min, 2.6 h to 23 min, 63 min, 1.8 h. `docs` 72 s, 6 min, 13 min to 66 s, 5 min, 12 min, its fallback cell `docs` x `normal` 21 to 22 runs, all `claude-sonnet-5-5`. `review` is unchanged at 3, 8 and 13 min, its cell 1255 to 1876 runs. Criticality is unchanged. Effective parallelism at cap 3, 0.90 from 29 sessions to 0.93 from 46; throughput set the total in 76% of simulations, now 73%; runs 3383 to 5028, not completed 47 to 65; claude-code 3 failed and 10 unknown to 5 and 21, codex 33 and 1 to 37 and 2.
    - the quoted example: total P50 4.3 h to 3.3 h, P80 10.3 h to 7.6 h, P90 15.7 h to 11.5 h. `schema` as above; `importer` 30 min, 86 min, 2.6 h to 23 min, 63 min, 1.8 h, criticality 40% to 42%; `api` 30 min, 87 min, 2.5 h to 23 min, 62 min, 1.7 h, 60% to 58%; `settings-ui` 31 min, 86 min, 2.5 h to 23 min, 62 min, 1.8 h, 32% to 24%; `tests` 38 min, 2.1 h, 3.8 h to 42 min, 2.1 h, 3.7 h, 68% to 76%, its cell n 2 to 3 (effective n 2.0 to 3.0); `review` unchanged, its cell 1255 to 1876 runs. The critical path is the same, longest in 40% of simulations, now 42%; effective parallelism as above; throughput set the total in 78%, now 74%; the run and not-completed counts as above.
    - the portable prompt's table (n; P50, P80, P90; minutes unless marked): all kinds 3,383 to 5,028, P80 8 to 10, P90 20 to 22. `docs` x `normal`, pooled and `claude-sonnet-5-5`, 21 to 22 each (too few runs). `feature` x `normal`: pooled 1,353 to 1,869, 56 s, 3, 24 to 60 s, 7, 29; `claude-sonnet-5-5` 1,148 to 1,459, 50 s, 2, 2 to 49 s, 88 s, 2; `claude-opus-5-5` 205 to 408, 33, 66, 87 to 24, 60, 76. `other` x `low`: pooled 48 to 77, 4, 13, 20 to 4, 10, 15; `claude-sonnet-5-5` 29 to 54, now 4, 11, 14 (too few runs before); `claude-opus-5-5` 12 to 13 (too few runs); new `claude-haiku-5-5` 10 (too few runs). `other` x `normal`: pooled 397 to 660, 9, 26, 44 to 9, 29, 50; `claude-opus-5-5` 95 to 223, 24, 63, 83 to 21, 54, 86; `gpt-6.1-sol` 157 to 160, unchanged at 9, 18, 26; `claude-sonnet-5-5` 78 to 114, 5, 15, 21 to 3, 12, 16; `claude-fable-5-1` 46 to 54, 11, 32, 41 to 10, 31, 42; new `claude-fable-5-2` 40, 17, 37, 86; new `gpt-6.2-sol` 31, 3, 4, 6; `gpt-6-astra` 16 to 17 and new `gpt-6.2-astra` 12 (too few runs). `review` x `low`: pooled 1,560 to 2,394, 2, 6, 12 to 3, 7, 14; `claude-opus-5-5` 1,255 to 1,876, 2, 5, 8 to 2, 5, 10; `claude-fable-5-1` 198 to 266, 7, 15, 22 to 6, 13, 20; `claude-sonnet-5-5` 107 to 197, unchanged at 3, 12, 19; new `claude-fable-5-2` 55, 20, 32, 42.
    - the site: 3,430 runs in 293 sessions, now 5,093 runs in 410 sessions.
    - Unchanged: the winner, the median run, the per-session weekly range, the plan width (2.7x) and the portable prompt's 2.0x, the plan MdAPE (67%), the sum of medians' P80 coverage (5%), the four selection weeks, the first week (2026-W40), and one contributor.

### Changed

- README: "In the latest week" reads "In the last of those weeks", because weeks after 2026-W45 now exist and that figure stays pinned to the last selection week.
- The `model-offset-v1` report (`experiments/model_offset/report.*`) is regenerated on this data. Its decision: awaiting the first qualifying data change, because its first gate, enough affected Claude Code sessions and rows, is not met. Nothing ships from it in this release.
- Tests: the check that data values appear only inside claim markers masks the README's target cells (50%, 80% and 90%, and "target 80%"), because the last selection week's per-run P80 coverage is now exactly 80%. The value is still found anywhere else outside a marker.

### Added

- `agentpace usage-gaps` measures the wait between a run that ended on a provider usage limit and the later run that resumes the same work, from T3 (read-only), Claude and Codex history, with explicit-continuation, same-thread, same-session and weak same-project pairing.
- `agentpace learn` ingests runs finished since its last cursor from the T3 database, the vigil ledger, Claude subagent and Codex transcripts and plan files into a local observation store (XDG state directory), idempotently and crash-safely, keeping each run's dispatch estimate, actual, model, kind, label sources and category.
- `agentpace calibration --since 7d` reports estimate error and P50/P80/P90 coverage per model and kind against earlier weeks, new or thin models, the largest misses with pointers, and drift flags.
- `estimate-run --learned` extends the replayed history with learned rows newer than it.
- `estimate-run --vigil-meta` prints the flags that go after `vigil hold add`: `--expect-s <P80> --meta p50=<s> --meta p80=<s> --meta est=agentpace-<version> --meta model=<m> --meta kind=<k>`.
- learn links a vigil hold with `--meta run=<id>` (a T3 run id, child thread id, task id or `t3_thread_send` follow-up task id, url-encoded or not; a Claude background-agent id; or a Codex session id) to that run by id, before any transcript, label or time matching, and before the label-based check-in and machine roles. A thread id claims only a run that started within 15 minutes before the hold and overlaps it, whatever the number of runs on the thread; a cancelled, failed or interrupted run the hold also watched makes it `multi-run`. A hold opened after its exactly named run ended is `target-ended-first` and claims nothing. A task id names the run its call started, not a later run T3 started on its own. An id that matches nothing is `link-failed`; an id naming a thread or session with several runs inside the hold is `multi-run`; a cancelled T3 run or Claude agent named by id is `target-cancelled`; a hold with no estimate or ceiling is `linked-no-estimate` and not scored.
- `t3_history.read_database` rows carry `delegated_task_id` (T3's `payload.delegatedTaskId` on a follow-up run).
- `estimate-run --vigil-meta` refuses a model or kind the shell would split or glob (exit 2).
- learn scores a hold's `--meta p50`/`p80` as the run's estimate (`estimate_source` `agentpace`, with the `estimator` tag). calibration reports a hand-set `--expect-s` with no estimate behind it apart, as a `ceiling` and its hit rate, and keeps it out of P80 coverage and loss.
- `agentpace eta --html PATH` and `agentpace calibration --html PATH` write one self-contained page (inline CSS, host theme variables with fallbacks, no network) with the `--json` output embedded in `<script id="agentpace-state" type="application/json">`. eta shows the commit, median and slip first, then a card per open task and finished tasks collapsed; calibration shows the largest misses with pointers, drift flags, and a card per model and kind with P50/P80/P90 coverage bars against their targets, thin-history models included. The calibration page is written owner-only like its Markdown report. `site.json_block` is now the one escape for JSON in a script element and also escapes `<!--`.

- `agentpace plan note PLAN TASK --kind cut|parallel|note --text … [--saves-s N]` attaches an agent's note to an open task (stored as `agent_notes`). `eta` shows it in a tinted box on the task card and checks any `--saves-s` against the scheduler: `backed` only when the scheduler finds the same saving, otherwise the page says "claimed".
- `deliverable.timeline` returns each task's start, end and wait under the same list scheduling as `schedule` (which is now its makespan); `critical_path` returns the chain that delays the end (each link is what set the next task's start: a dependency or the task holding its agent slot; each task's `bound_by` says which); `speedups` computes one more agent, each catalogue cut and the combination as makespan differences. The eta page draws them: a "What would make it faster" card and a thin timeline rail beside the task cards, coloured like each card, with a dashed ghost bar where one more agent would start a task earlier.
- `eta --json` gains `schedule`, `speedups`, and per task `p80`, `notes` and `note_warnings` (additive; existing keys keep their meaning). A note's `scheduler_saves_s` is the ETA effect the scheduler found, `backed` says it matches the claim, and `why_not_backed` says when the check cannot apply (a `parallel` note on a machine step, or on a task that would not start earlier with one more agent). A speed-up row carries `duration_basis`; a row that raises the agent cap carries `needs_owner: true`, `agent_cap` and `catalogue_id`; "All of these" is computed at the highest cap among its members.
- `plan note`, `plan add` and `plan scope --add-json` refuse malformed notes (exit 2); `plan note` refuses a hand-written plan file instead of rewriting it. `eta` skips a malformed note in a hand-edited plan and warns on the page.
- The eta and calibration pages keep 6rem under the last card.

### Changed

- `local_runs.model_name` matches model families by whole word (`console-1` is no longer Sol) and knows Fable and Neon; `kind_name` maps `impl` to `implementation`. learn, calibration and estimate-run share both.
- `t3_history.read_database` and `usage_gap.load_t3_runs` take `since=` and filter in SQL; a row whose JSON does not parse is skipped. `hold_index` reads `H=$(vigil hold ...)` and, with `agents=True`, background Agent calls; `call_index` reads an Agent result's `agentId`.
- `run_labels.claude_turns` no longer takes a turn's model from a `<synthetic>` API-error stub and marks a usage-limit stub as `usage-limit`.
- `run_labels.claude_turns` starts a new turn at an `isMeta` user record (a coordinator message or system notification) that follows a finished turn, so a resumed subagent's idle gap is no longer counted as work. learn sets aside a store written by an older schema and rebuilds it.
- learn's store schema is 4; a schema-3 store is set aside and rebuilt. A vigil `--expect-s` with no estimator meta is stored as `ceiling_s` (source `ceiling`), no longer as the run's P80 (formerly source `vigil-expect-s`).
- learn: a vigil hold scores only a run that ended after the hold started (`target-ended-first` otherwise); a missing target is `target-cancelled` (T3 status cancelled, or a subagent transcript with no ended turn) or `link-failed`; a cursor with no stored rows is ignored and the store rebuilt. calibration counts each run once in its category line.

## 0.13.1 - 2026-11-10

### Changed

- The estimating skills (`agentpace`, `/pace-estimate`) name the range, below the CLI's lines, as the plan total or the P80 on the session clock, never as hours of agent time, active time or effort, and never say it covers agent time or agent work only: the session clock also counts the gaps between runs up to the idle cap.
- They write the plan to a new file and run the estimator on that file, and use an existing plan file only when the user names it or the conversation has made it the plan. A `plan.json` that happens to be in the folder is neither estimated as the answer nor overwritten, and `/pace-estimate` with no input asks which plan to estimate. The example commands read `agentpace estimate <file>`.
- They relay the `Idle cap:` line as printed when the CLI prints one, and relay a refusal, one line starting `agentpace:`, as printed and stop.
- `/pace-log` leaves `--idle-cap` alone unless asked, and `/pace-share` stops at any refusal. Neither renames, deletes or edits anything in `~/.agentpace` unless asked.

### Added

- `docs/skill-smoke.md` names eight prompts, up from four, and its record gains rows for the review capacity, the absent CLI, plan selection, the cap line and a refused share, run on 2026-11-10 with Claude Code 2.1.321 and the 0.13.0 CLI. The first run of prompt 1 failed: below the block the answer said the P80 "covers agent time only". The wording was amended once at the review, the rule for what is said below the block now applies to every prompt that runs the CLI, and the seven prompts that load a changed skill were run again. Six passed. The seventh, the absent CLI where nothing can be installed, answered from the portable prompt and called its result "a rough estimate, not a measured one" without the words "rule of thumb". It was recorded as a fail and read as a pass at the review, because the answer says the result is rough and is not the CLI's range; the document now states that reading, and the first reading stays in the row. The failed row of prompt 1 stays in the record.

No published number moved.

## 0.13.0 - 2026-11-10

### Fixed

- A second `ingest --idle-cap` into the same store stored every run the cap touched twice, and `share` would have published both copies. A rows file now keeps one cap, in `<file>.clock.json` beside it; `ingest` refuses another cap and warns when the cap is not the default; `share` runs only on a store whose cap is known to be 900 s.

### Added

- `estimate` prints an `Idle cap:` line under the total, and `idle_cap` in `--json`, whenever your own rows or `--data` take part; `score --session` notes a store whose cap is not the recorded default.

### Changed

- A store from before 0.13.0 keeps working at the default cap, its cap shown as not recorded unless it holds only published rows; `docs/cli.md` ("The idle cap") says how to rebuild it.

The estimator is unchanged, the bundled-seed output is unchanged, and no published number moved.

## 0.12.11 - 2026-11-10

### Added

- A whole-session test with projects held out (`docs/backtest.md`, "Whole sessions, projects held out"; `project_plans` in `backtest.json`): 63 Claude Code sessions across 11 projects, each predicted from every run outside its project, later weeks included, with each project on its own by rank and the result without the largest. It is retrospective, draws one new named interval stream (`project-plan-intervals`) and never chooses the method. One README bullet under "Where it falls short" cites it through five new claims: `project_plan_sessions`, `project_plan_projects`, `project_plan_p80`, `project_plan_p90`, `project_plan_gap`.

### Changed

- `backtest --check` now also fails when `docs/backtest.md` is missing or is not what the numbers render.
- **Numbers that moved:** `loss_count` 20 to 21. The new test's MAPE row, where a sum of medians beats agentpace (80.29 against 249.67), joins the generated "Where agentpace loses" list.
- The README, the report and DESIGN 6 call the time-split whole-session test the forward test of plan totals, no longer the only direct one.

No other published number moved.

## 0.12.10 - 2026-11-09

### Added

- The Claude Code plugin install route in the README and the skills, after a real install on 2026-11-09 with Claude Code 2.1.319: `/plugin install agentpace --marketplace mohamedzhioua/agentpace` (Claude Code 2.1.275 or later). Both slash-name forms are documented, `/pace-estimate` from `npx skills add` and `/agentpace:pace-estimate` from the plugin, with the advice to install one route, not both. DESIGN 8 records the install.

No published number moved.

## 0.12.9 - 2026-11-09

### Added

- The `model-offset-v1` experiment (`experiments/model_offset/`) and its generated report, checked by CI with `python -m experiments.model_offset --check`. It implements the challenger registered in 0.12.3, imports the package and changes nothing in it. Today the report says there are no weeks after 2026-W45 yet; the decision waits for the first qualifying data change. No experiment number enters the README, the site, a claim or the backtest report.
- `PROTOCOL.md` gains a dated "Clarifications" section, recorded before any 2026-W46 row existed and before any challenger number was computed: the affected sessions' interval uses the stream suffix `:affected`, and "lose" holds when the paired interval's lower end is above zero on either population. The registered text above it is unchanged.

No published number moved.

## 0.12.8 - 2026-11-09

### Changed

- The README's first screen is one plain sentence, the command, the output and a new "Reading the output" list that says what the plan total, the session clock, the human part, `cell (n)`, `critical`, effective parallelism and the warnings mean. The example output itself is unchanged.
- The README installs each thing once: the agent skills in "In your agent", the CLI in "Install", which points back for the skills.
- The three experimental adapters (Gemini CLI, OpenCode, Cline) share one row in "Does it fit your setup?".
- The one-contributor sentence links "Contribute your runs" and issue #2.

No published number moved.

## 0.12.7 - 2026-11-09

### Changed

- Contributors install agentpace from PyPI and preview their rows before any clone; the clone is for writing and validating the file, because `share` leaves out rows already published only in the folder it writes to. README and CONTRIBUTING give the same steps in the same order.
- The site's Install section covers the CLI and the agent skills, and links Contributing. Its scope sentence no longer implies that more contributors guarantee a match: these runs may not resemble your workflow, and more contributors would widen what they cover.

No published number moved.

## 0.12.6 - 2026-11-09

### Changed

- The estimating skills open every answer with one fenced block that holds the CLI's own lines, copied character for character: the plan total, the `Quoted:` line, the session-clock line, the human part line, the `Review capacity:` line and every warning. A smoke run showed that an answer told to pass the lines on "as printed" still reworded them; in the reruns, with the block, it did not.
- The skills' sample plans leave `risk` out except for research (`other` with `risk: low`), and step 3 no longer asks for a risk.
- Without the CLI, the `agentpace` skill shows the install command and stops; if the user would rather not install it, it answers from the portable prompt and labels the result a rule of thumb.
- The quote rules are one positive contract plus the prohibitions, and `/pace-share` says what "nothing new to share" means and that `--write` runs inside a clone of the repository.

### Added

- `docs/skill-smoke.md`: four smoke prompts, the lines each answer must relay verbatim, and a dated record of the runs, failures included.

No published number moved.

## 0.12.5 - 2026-11-09

### Added

- `.claude-plugin/marketplace.json`, so the repository can serve as a Claude Code plugin marketplace. It lists one plugin served from the repository root, with no bundled hook. Not yet documented: the install route is advertised after a real install is checked.

No published number moved.

## 0.12.4 - 2026-11-09

### Fixed

- A rows file that is not UTF-8 is refused as `<file>: file is not UTF-8` with exit 2, instead of the codec's message.
- `share --write` into a folder it cannot write says so, leaves everything as it was and exits 2, instead of a traceback.

### Changed

- `docs/cli.md` says to run `ingest` by hand when the quiet hook stops producing rows: it prints what the hook could not, such as a store line that is not valid JSON.

No published number moved.

## 0.12.3 - 2026-11-09

### Added

- `model-offset-v1`, a challenger registered before any 2026-W46 row was seen, scored only on the locked holdout under a frozen win rule (DESIGN sections 6 and 11; `experiments/model_offset/PROTOCOL.md`). It applies only where the lookup stops at an unseen model under a recorded kind and risk. The five-candidate selection stays closed, and a win could ship only by re-registration in a minor release. Nothing in the estimator changes.

No published number moved.

## 0.12.2 - 2026-11-09

### Fixed

- A rows file with a line that is not valid JSON, or not a JSON object, is refused with its file name and line number and exit 2, instead of the decoder's message. The message never quotes the line.
- When the contribution file cannot be replaced because another program holds it open, as Windows does, `share --write` says so, leaves the file as it was and removes its temporary file, instead of a traceback.

No published number moved.

## 0.12.1 - 2026-11-09

### Fixed

- Count messages agree in number: the CLI's own messages read `1 row`, `1 session` or `1 gap` where they read `1 rows`, through one helper, `render.count`. The published report and the site are generated documents and keep their wording.
- Corrected the adapter guide's description of `duration_s`, the `completed_without_duration` definition in `docs/cli.md`, and the release runbook's line references, which had gone stale.

### Changed

- `docs/cli.md` says that without `--data`, the seed rows and your local rows are estimated together even when they were ingested under different idle caps, and how to keep one cap.
- The banned-phrase test also scans `docs/releasing.md` and `docs/verify-adapter.md`.

No published number moved.

## 0.12.0 - 2026-11-09

### Changed

- A plan task's `risk` is now read as the recorded category it matches against. In the rows, risk is the agent's role (review and research agents `low`, migration agents `high`, everything else `normal`), not how hard or how reversible the work is.
  - A written risk is used only where the rows can record that kind at that risk: `review` low, `migration` high, `other` low (research) or normal, every other kind normal.
  - Any other value, and an omitted one, takes the kind's recorded risk, and a warning names each task it changed, such as `risk as written was not used for api (high -> normal), review (normal -> low): …`.
  - Before, such a task matched an empty `kind x risk` cell, which dropped the model. For an Opus feature marked `high`, that cut the P50 by a factor of 16, in the shorter direction.
  - An explicit `"risk": null` in a plan now means "not given", as `"model": null` already did, instead of being refused.
- The skills stop advising `risk: high`: they leave `risk` out except for research (`other` with `risk: low`), ask for the model, which is the strongest split in the data, and pass a stated review capacity as the figure itself, in at most 80 characters, or not at all.
- `docs/cli.md`, the README, DESIGN section 5, `method.md` and CONTRIBUTING say the same. CONTRIBUTING's `label` example no longer sets `--risk high`.

### Added

- `agentpace estimate --use-risk` looks every written risk up as given, for datasets whose labelled rows hold other pairs.

Training, the back-off order, the backtest's queries and the frozen selection are unchanged. Forecasts for plans with such risks change by design; the published example quantiles, the backtest numbers and the record ids of canonical plans do not. No published number moved.

## 0.11.3 - 2026-11-09

### Changed

- The portable prompt's table is now by task kind, recorded risk and model (claim `cell_table`, replacing `kind_table`), with a pooled `all models` row per kind and risk and an `all kinds` row, and no range for rows under 30 runs, the estimator's own pooling threshold. The old table pooled every model, so its feature row was mostly Sonnet runs.
  - The retired rows were: docs 21 runs 45 s / 3 min / 6 min; feature 1,353 runs 56 s / 3 min / 24 min; review 1,560 runs 2 min / 6 min / 12 min; other 445 runs 8 min / 24 min / 43 min.
  - The new rows, as generated:

| Task kind | Recorded risk | Model | Runs | P50 | P80 | P90 |
|---|---|---|---:|---:|---:|---:|
| docs | normal | all models | 21 | too few runs | | |
| docs | normal | claude-sonnet-5-5 | 21 | too few runs | | |
| feature | normal | all models | 1,353 | 56 s | 3 min | 24 min |
| feature | normal | claude-sonnet-5-5 | 1,148 | 50 s | 2 min | 2 min |
| feature | normal | claude-opus-5-5 | 205 | 33 min | 66 min | 87 min |
| other | low | all models | 48 | 4 min | 13 min | 20 min |
| other | low | claude-sonnet-5-5 | 29 | too few runs | | |
| other | low | claude-opus-5-5 | 12 | too few runs | | |
| other | normal | all models | 397 | 9 min | 26 min | 44 min |
| other | normal | gpt-6.1-sol | 157 | 9 min | 18 min | 26 min |
| other | normal | claude-opus-5-5 | 95 | 24 min | 63 min | 83 min |
| other | normal | claude-sonnet-5-5 | 78 | 5 min | 15 min | 21 min |
| other | normal | claude-fable-5-1 | 46 | 11 min | 32 min | 41 min |
| other | normal | gpt-6-astra | 16 | too few runs | | |
| review | low | all models | 1,560 | 2 min | 6 min | 12 min |
| review | low | claude-opus-5-5 | 1,255 | 2 min | 5 min | 8 min |
| review | low | claude-fable-5-1 | 198 | 7 min | 15 min | 22 min |
| review | low | claude-sonnet-5-5 | 107 | 3 min | 12 min | 19 min |
| all kinds | all | all models | 3,383 | 2 min | 8 min | 20 min |

- The prompt now asks for the model and states the fallback order (the model's row, then the kind's `all models` row, then `all kinds`) instead of "the broadest fitting row". It says that recorded risk is the agent's role, not a rating of the work.
- The table counts completed runs with a positive duration, the estimator's own filter. No row is affected today.
- The site says recorded risk is the agent's role.
- The test that keeps data values inside claim markers now covers the portable prompt too, including each number in its table.

No run changed, and no number in the README, the backtest or the site moved. The portable prompt's table is regenerated from the same rows.

## 0.11.2 - 2026-11-09

### Changed

- A cell warning now says which level had no recorded run (kind, risk or model), which of the task's levels were therefore not used, where the mean and the residuals came from, and which values are recorded under the parent. For example, a `feature` task marked `high` on `claude-opus-5-5` now reads: `cell feature x high: n=0. No recorded run has kind feature at risk high, so model claude-opus-5-5 was not used. Mean and residuals from feature (n=1353); interval widened by the spread between risk levels. Recorded risk levels under feature: normal (1353).`
- Thin cells say the mean is shrunk toward broader cells and name the residual pool.

### Added

- A regression fixture, `tests/test_frozen_method.py`, pins the shipped method's numbers on synthetic rows, not only its name. Its values were generated with 0.11.1's code, and it passes on 0.11.1 unchanged.

No published number moved; the warning line in the two README examples changed.

## 0.11.1 - 2026-11-08

### Changed

- agentpace installs from PyPI, where it has been since 0.9.2.
  - The README and the site now show `uvx agentpace estimate --example` and `uv tool install agentpace` (the README also `pipx install agentpace`), and all four skills show `uv tool install agentpace`, instead of the git install lines.
  - The README no longer says agentpace is not on PyPI, and DESIGN section 8 says the install is from PyPI since 0.9.2.
- `publish.yml` runs when a GitHub release page is published, so each release uploads its version to PyPI. Manual dispatch remains for re-running a version that did not upload.
- `docs/releasing.md` describes releasing after the switch: publishing the release page uploads the version, so check the publish run. The one-time PyPI setup and the switch stay as the record.
- The quickstart tests expect `uvx agentpace estimate --example`.

No published number moved.

## 0.11.0 - 2026-11-08

### Added

- `agentpace estimate --review-capacity TEXT` takes your own review capacity, such as "4 PRs a day", verbatim. It prints on its own line under the human part line: `Review capacity: "4 PRs a day" (stated by you; not measured, not applied to the total: a plan task is an agent run, not a pull request)`.
  - Nothing is parsed or computed from it: no number is extracted, no unit converted and no human timeline derived. The range never changes.
  - The text must be one line of at most 80 characters once stripped. Otherwise the command exits 2 with a one-line message, before anything is read or written.
- `--json` gains `human.review_capacity_stated`, present only when the flag is given.
  - With `--record`, the ledger keeps it inside `human`; without `--record`, nothing is written.
  - `score` and `share` never see it.
  - A forecast recorded with a stated capacity gets a different id from the same plan without one, because the id hashes `human`.
- The `agentpace` and `pace-estimate` skills pass the figure only when you state one, and relay its line as printed.

### Changed

- `/pace-estimate` now passes a timeline someone already quoted to the CLI with `--quoted`, and relays the `Quoted:` line as printed.
- Both skills now say never to state what a quoted timeline counts, because nothing has checked it. A smoke prompt had speculated about it.

No published number moved.

## 0.10.0 - 2026-11-08

### Added

- Every estimate now prints the recorded runs that did not complete, by harness, on one line after the Method line. The Method line is unchanged. For example: `Not completed, by harness: claude-code 13 of 3219 (0.4%; 3 failed, 10 unknown), codex 34 of 211 (16.1%; 33 failed, 1 unknown). These are recorded harness outcomes, not task acceptance, and they are left out of the fit.`
  - The counts cover every row the estimate loaded, after duplicates are dropped, and never a single cell.
  - `unknown` is never counted as a failure.
  - The counts never widen or change the range, and counting draws no random numbers.
- `--json` gains `outcomes`: `rows`, `completed`, `failed`, `unknown`, `completed_without_duration` and `by_harness`.
- `estimate --record` stores `outcomes` with the forecast. Records from earlier versions still read and score.
  - A record's id hashes its content, so the ids of new forecasts differ from what the same forecast would have received before.
- The README's Limitations bullet on failed runs carries the per-harness counts as a generated claim (`not_completed_by_harness`). A test keeps those shares out of unmarked text.

### Changed

- `docs/cli.md` documents `rows_excluded` as failed plus unknown plus completed rows with no duration. Its value and meaning (rows not used) are unchanged.

No published number moved. New generated numbers: the per-harness not-completed counts in the two README examples and in Limitations (claude-code 13 of 3,219, codex 34 of 211).

## 0.9.2 - 2026-11-08

### Fixed

- The estimate output no longer says that waiting is outside the total. The session clock counts agent runs and the gaps between them, each gap up to the idle cap (900 s by default), so a wait on you shorter than the cap was always inside the plan total.
  - The first line now reads `Plan total on the session clock: P50 …, P80 …, P90 …`.
  - A new line, directly above the human part, states the cap rule. `Quoted:` stays on line 2.
  - The human part line says `No allowance for it is added to the total above`. When `agentpace turns` has measured your waits, it adds that waits up to the idle cap already sit inside the session clock, so they must not be added to it.
  - `score` describes a session's actual as "that session's span on its own clock: agent runs plus the gaps between them, each gap up to the idle cap". The ledger summary says the same.
  - `--json` output is unchanged, and `human.included_in_total` stays `false`. `docs/cli.md` now defines it as meaning that no allowance for the human part is added to the total.
- The README, `docs/cli.md`, DESIGN (the `offset_s` row, which wrongly said long gaps were removed, and the estimator output paragraph), `data/README.md`, the `agentpace` and `pace-estimate` skill bodies, the method reference and the portable prompt are reworded to match. Skill frontmatters are unchanged.
- The `agentpace` skill body and the portable prompt now say never to name the difference between a quoted timeline and the range, and never to call it the human part. A smoke prompt had called it that.

### Added

- README Limitations answers two questions from users:
  - retries are not separated, because `retries` is an errored-tool-result proxy and no field that describes what happened in a run ever predicts a duration;
  - forecasts pool by task kind, risk and model only, because repository size is not recorded.

No published number moved; the quantity's description was corrected.

## 0.9.1 - 2026-11-08

### Added

- `agentpace share --drop-session REF`, repeatable, leaves a whole session out of both the dry run and the written file. `REF` is a session or any run reference from `agentpace runs`; its session is used, as `score --session` does. Dropped rows are left out before the published-row check and the file name, so the name spans only the rows shared. stderr says `N rows from M dropped sessions left out.` in both modes. A `REF` whose session has no local row is refused with exit 2 and nothing is written, so a mistyped reference cannot share the session it meant to withhold. This is how the 2026-W46 data change will exclude named sessions.

### Changed

- CONTRIBUTING and `docs/cli.md` say a contributor can withhold a session with `--drop-session`.

No published number moved.

## 0.9.0 - 2026-11-08

### Added

- `agentpace estimate --quoted TEXT` shows a timeline someone already gave on its own line, directly under the total: `Quoted: "3 months" (calendar time, as quoted; unverified, not converted)`. The quote is printed verbatim. It is never converted into agent time, compared with the range or turned into a ratio. `--json` output is unchanged.
- `estimate` says on stderr when rows from experimental adapters (Gemini CLI, OpenCode, Cline) in your local store take part in an estimate: `note: N of M rows come from experimental adapters (...); they take part in this estimate because they are in your local store. Pass --data to choose the rows.` It says nothing when `--data` chooses the rows. Nothing else in the output or a recorded forecast changes. The seed data holds no experimental rows.
- A worked example in the README Skills section, "Re-answer a quoted timeline", estimates `examples/quote-plan.json` (six agent tasks) with `--quoted "3 months"`. Its output sits between claim markers, so `agentpace claims --check` fails if it drifts from the data.

### Changed

- `--quoted` no longer needs `--record`. With `--record` the quote is still stored with the forecast as before, and the stderr record line is unchanged.
- The `agentpace` skill passes a quoted timeline to the CLI verbatim with `--quoted` and relays the `Quoted:` line as printed, beside the range. Its description is unchanged.
- `docs/cli.md` documents the `Quoted:` line, the new `--quoted` behaviour and the experimental-rows note.

No published number moved.

## 0.8.4 - 2026-11-08

### Added

- `docs/releasing.md`, the maintainer's release runbook: the steps every release follows, the PyPI pending-publisher settings (project `agentpace`, owner `mohamedzhioua`, repository `agentpace`, workflow `publish.yml`, environment `pypi`), the first manual dispatch, a clean-venv check that the installed `agentpace estimate --example` matches the README, and the exact list of install lines, files and tests to switch after the first upload. agentpace is still not on PyPI.
- A `Changelog` URL in `pyproject.toml`'s project URLs.

### Changed

- The three README images use absolute `raw.githubusercontent.com` URLs, so they can render on the PyPI project page as well as on GitHub. Alt text is unchanged.

### Fixed

- The comment in `publish.yml` pointed the first dispatch at the v0.1.0 tag. It now says to dispatch on the latest tested tag with `gh workflow run publish.yml --ref vX.Y.Z`. The workflow still runs only when dispatched by hand, and its tag check is unchanged.

No published number moved.

## 0.8.3 - 2026-11-08

### Added

- `docs/verify-adapter.md`, the procedure for verifying an experimental adapter: throwaway sessions in a scratch folder, an ingest isolated with `AGENTPACE_HOME` and `--out`, a reconciliation of rows against hand-noted turns, what the pull request carries, how the experimental label is lifted, and why a data pull request with experimental rows stays red until the lift merges. It is the page the 0.8.1 `share` warning points to. CONTRIBUTING, the README setup rows for Gemini CLI, OpenCode and Cline, and the Limitations line link it.
- `docs/cli.md`, a command reference: every command and flag, the plan JSON format, every `--json` key, exit codes, what goes to stdout and stderr, the files under `AGENTPACE_HOME`, and why `runs` and `label last` cannot order sessions with no cached start. `tests/test_docs.py` fails if a command, an adapter or a `--json` key is missing from it.
- The site's navigation links the changelog and CONTRIBUTING.

### Changed

- CONTRIBUTING step 5 and the pull request template say `agentpace validate data/runs`. Plain `validate` checks the bundled seed, not the contributor's file.
- CONTRIBUTING says what happens to a data pull request, naming the checks as they appear on it: "Validate data" must pass, and "Lint, types and published numbers" stays red until the maintainer adds a commit with the regenerated backtest, site and claims, a CHANGELOG entry listing every moved number, and a version bump. Contributors keep "Allow edits by maintainers" on.
- CONTRIBUTING no longer asks for a `DEFAULT_METHOD` edit when a new method wins. Selection is frozen at 2026-W45, a test fails CI on a flip, and a flip needs re-registration in CHANGELOG (DESIGN section 6).
- `/pace-log` names the `--source` choices, marks `gemini-cli`, `opencode` and `cline` experimental, and says to ask the user for a reference when `label last` refuses. The `agentpace` skill's limits name the three experimental adapters and no longer promise that results improve once a user ingests their own history, and CONTRIBUTING no longer says labels improve every estimate. Nothing measured either claim.
- The README's `validate` row says contributors pass `data/runs`.

No published number moved.

## 0.8.2 - 2026-11-08

### Fixed

- `agentpace runs` and `agentpace label last` ordered the sessions of a week by `batch`, which is a keyed hash, so "last" could be any session in that week. They now take each session's earliest start from the local ingest caches, read in memory at the default idle cap. No row gains a field. `runs` lists sessions without a cached start first within their week and says on stderr how many it could not place. `label last` labels the last run of the session with the latest cached start. It exits 2 rather than guessing when no session has a cached start, or when a session it cannot place has a row in that session's latest week or later.
- `agentpace label` holds the store lock while it reads the store, writes the labels file and rewrites the store, so a `SubagentStop` hook ingest can no longer lose a label or lose its own write. If another ingest holds the lock for 5 s, it exits 2: "another ingest is writing the store; try again".
- A plan or task `model` that is neither a string nor `null` (an object, a list, `true`, a number) is a clean error with exit 2, "model must be a string" or "task #N: model must be a string", instead of a Python traceback. `null` still means no model, at either level, as before: a task's `null` does not inherit the plan's `model`.
- `agentpace estimate <path>` with a path that is not a file exits 2 with "no plan file at that path" instead of a Python traceback.

### Changed

- The first line of `agentpace estimate` reads "Total agent time, on the session clock" instead of "Total wall clock". The total was always agent time on the idle-capped session clock (DESIGN sections 3 and 5); only its name changes. The README example is regenerated, and the README and the `/pace-estimate` description say "ranges of agent time" and "agent-time ranges".
- `agentpace backtest` no longer says to update `DEFAULT_METHOD` when the winner differs. It says that selection is frozen at 2026-W45, that a pin test fails CI on a flip, and that a flip needs re-registration in CHANGELOG (DESIGN section 6).
- `agentpace validate --help` says the default is the seed data shipped with agentpace, and that contributors pass `data/runs`.

No published number moved.

## 0.8.1 - 2026-11-08

The first release from the ruling for 0.9 (DESIGN section 11).

### Fixed

- `agentpace share --write` no longer overwrites a contribution file. A second share of the same span used to replace `<contributor>-<first week>-<last week>.jsonl` with only the new rows, so rows already in it were lost. Now the file keeps its old bytes exactly and the new rows go after them. Rows already anywhere in `--out-dir` are still left out, so an appended row is never a duplicate. The command prints `added N rows to <path>, which already held M`, and a new file is reported with `wrote`, as before.
- `share` refuses, with exit 2, a file of that name that holds another contributor's rows, and leaves it unchanged. The dry run refuses it too, so the two modes agree.

### Added

- The dry run says what `--write` would do: `--write would create <path>` or `--write would add them to <path>, which holds M rows`. Its stdout, the exact rows, is unchanged.
- `share` warns on stderr, in both modes, when rows from experimental adapters are in the share. It names the harnesses and says that `validate` rejects them, so a pull request with them stays red until a maintainer reconciles them by hand. The rows stay in the share. For these rows this replaces 0.8.0's "`share` output is unchanged".
- The commands `share --write` prints to submit start with `agentpace validate "<out-dir>"`.

### Changed

- The README contribute steps say `agentpace validate data/runs`, because bare `agentpace validate` checks the seed data shipped with the package, and that `--write` adds or extends one file under `data/runs`. DESIGN section 7 describes the append.
- DESIGN section 11 records the ruling for 0.9.

No published number moved.

## 0.8.0 - 2026-11-08

The Gemini CLI, OpenCode and Cline adapters ship as experimental, by the owner's decision. Each was built from the tool's source and is unverified on real sessions. No published row comes from any of them. Problems go in an issue (DESIGN section 11, ruling for 0.8.0).

### Added

- An experimental Gemini CLI adapter (#29): `agentpace ingest --source gemini-cli` reads `~/.gemini/tmp/<project>/chats`, one agent turn per run and one session file per batch. It was built from the Gemini CLI source at `google-gemini/gemini-cli@62bab5b232c15b925d31e655ce844ab939c882b7` and is unverified on real sessions. DESIGN section 3 has the run definition and what is copied.
- An experimental OpenCode adapter, `--source opencode`. It reads OpenCode's SQLite history read-only, and one user message with the agent's replies to it is one run. It was built from the OpenCode source at `anomalyco/opencode@810c0eba1a7348036f8bdf61e6632d0c36c6876c` (tag `v1.19.5`) and is unverified on real sessions.
- An experimental Cline adapter, `agentpace ingest --source cline` (#31). It reads the task folders Cline keeps in VS Code's global storage (`saoudrizwan.claude-dev/tasks/<id>/ui_messages.json`). One agent turn is one run, from the message after the previous hand-back to the next `completion_result`, `followup` or `plan_mode_respond` ask. One task is one batch. Waits on a human approval are dropped from agent time. It was built from the upstream source at `cline/cline@94eecbb` (main) and `@7761370` (`legacy-extension`), because Cline could not be installed where it was written. It is unverified on real sessions, and its fixtures are synthetic. Tasks made by Cline's SDK bundle (`~/.cline/data/sessions`) are not read yet.
- `gemini-cli`, `opencode` and `cline` join the `harness` enum in the run schema. Additive: no existing row changes.
- `agentpace ingest` with one of these three sources prints a one-line note on stderr before its report, saying the adapter is experimental and where to report problems. The list is `agentpace.adapters.EXPERIMENTAL`. Claude Code and Codex print nothing new, and `share` output is unchanged.
- `agentpace validate` rejects rows from the experimental harnesses, so they cannot reach the published data unreviewed.

### Changed

- Gemini Flash Lite models keep their own family (`gemini-3.1-flash-lite`) instead of folding into Flash.
- Dotted Claude model ids, such as `claude-sonnet-4.5` or `anthropic/claude-sonnet-4.5`, normalize to the dashed family `claude-sonnet-4-5` for every harness, instead of being cut to `claude-sonnet-4`. No published row has a dotted id.
- README and DESIGN label the three adapters experimental, shipped unverified by the owner's decision. Fable's earlier rule that they merge only after real-session verification is superseded for these three.

No published number moved.

## 0.7.2 - 2026-11-08

### Fixed

- README Privacy: the opening sentence said agentpace never reads or stores file paths or repo names. The rows you publish hold none, but the local cache on your machine keeps transcript paths and the project folder, the Codex working folder included, as DESIGN section 3 says. The sentence now states that boundary.
- Site: the dataset's structured data pointed its download at a folder page. It now points at the repository's zip archive, with `application/zip` as its format, and a test checks that the link ends in `.zip`.

### Added

- `CODE_OF_CONDUCT.md`, the Contributor Covenant 2.1, with reports going through GitHub private vulnerability reporting as in `SECURITY.md`. CONTRIBUTING links it.
- A test checks that every value `agentpace claims` writes, when it appears in the README, appears only between claim markers. A harness name is exempt, because the README also uses it as a word.
- CONTRIBUTING links issue #2 as the standing call for a second contributor, and says that every number that comes from the data sits between claim markers.

No published number moved.

## 0.7.1 - 2026-11-07

### Fixed

- The project split no longer divides by zero when only one held-out project has completed runs. It then shows that project's row and leaves out the "without the largest project" sentence, because nothing would remain to score.
- DESIGN section 3's `Adapter` snippet now lists `version` and `default_path`, as the protocol in `adapters/base.py` does. The adapter issues point contributors at it.

### Added

- CI installs the package from the checkout and checks that `agentpace estimate --example` prints exactly the README's example output, so the example plan must ship inside the wheel.
- A test pins the project ranking's last tie-break, the pseudonym.

No published number moved.

## 0.7.0 - 2026-11-07

### Added

- `agentpace estimate --example` estimates the example plan that now ships inside the package. The README and the site make it the whole Try it command, one line with no heredoc, so it works the same in PowerShell, and they show the plan beside the output. Giving both a plan and `--example`, or neither, is an error that says what to give.
- README: one sentence on why the answer is a range, and an "In your agent" block that installs the skills and gives a first question to ask.
- Site: a shorter title and meta description for search, a canonical link to its own address, structured data describing the tool and the dataset (no version and no figures, so nothing can drift), and `robots.txt` with a one-page `sitemap.xml`. The page still loads nothing from anywhere.

### Changed

- The README opens with what agentpace is for: "Stop estimating agent work in human weeks." Try it now comes straight after the badges. The problem statement moved under its own heading, below the example output.
- A new hero illustration, "the guess and the stopwatch": a dashed, fading speech bubble holds a calendar shedding blank pages, and beside it two small cursor robots measure a solid stopwatch with a tape measure. The old one, a Gantt chart running out of an office, read as an office scene at README width. It has no words and no numbers. It was generated with Codex image generation, then resized and encoded as WebP. The social preview reuses it under the line "Stop estimating agent work in human weeks.", and the site gains `og:image:alt`.
- The package description and keywords match the GitHub description: Claude Code and Codex, not Claude Code only.

No published number moved.

## 0.6.3 - 2026-11-07

### Added

- The backtest's project split shows each held-out project on its own: harness, held-out sessions and runs, pinball against the global median, P80 coverage and width. Projects are numbered by rank, most held-out sessions first, and never named. A generated sentence gives each candidate's session-weighted pinball without the largest project. Today that project is a Codex one holding 137 of 212 held-out sessions, and without it the lowest candidate changes from `weighted` to `shrunk`. The split does not choose the method, so nothing ships differently.
- The README states the largest project's harness and share of held-out sessions, both claim-marked.

### Changed

- When every held-out session is one run, as in the harness split, the report prints one table instead of two identical ones. "Where agentpace loses" still lists both weightings, so its count stays 20.

### Notes

- No published number moved. `docs/backtest.json` only gained `splits.project.by_project` and `splits.project.without_largest`.
- CHANGELOG 0.6.0 counted the Codex project as 165 one-turn sessions, which is every row of it. The new table shows 137, its completed held-out sessions, because failed runs are not test rows.

## 0.6.2 - 2026-11-07

### Changed

- Waits measured by `agentpace turns` are never shared, in any form: not as records, not binned, not as weekly aggregates. A session's gaps are a timeline of one person's day, public commit times can pin it to the clock, and coarsening leaves sessions unique. The wait is shown only to the person it describes. New tests prove `share` cannot reach the turns file and `validate` rejects one placed among run rows. No behaviour changed.

## 0.6.1 - 2026-11-07

### Added

- DESIGN section 8 records the trigger evals. With only `skills/` installed and 9 prompts per run, the `agentpace` skill triggered on 6 of 6 questions about how long software work takes, and on none of 3 near misses, in Claude Code with Sonnet, Opus and Haiku. Codex CLI (gpt-6-sol) also loaded it on 6 of 6, and read it on one near miss (a git rebase's CPU time) before correctly answering without it.
- A hero illustration at the top of the README and the site: a Gantt chart so long it runs out the door, a crew of terminal cursors that has already stacked the finished work, and an empty chair at a separate review desk for the human part. It holds no words and no numbers, so it cannot carry an unchecked figure. Generated with Codex image generation, then resized and encoded as WebP (`docs/assets/hero.webp`).

### Changed

- The social preview (`docs/assets/social-preview.png`) is the same illustration with the project name. The old one showed run counts from 0.1.0 that no longer matched the dataset.

## 0.6.0 - 2026-11-07

### Added

- Data: 211 Codex turns from the maintainer, 2026-W44 to W45, in `data/runs/4546788e7930eccd-2026-W44-2026-W45.jsonl`. They use the same contributor as the Claude Code rows, so the dataset is still one person's. 177 completed, 33 failed and 1 unknown. Every Codex exec session is one turn, all are classed `other` x `normal`, and the file holds no approval-check turns. The Claude Code rows are unchanged.
  - **Numbers that moved.** The shipped method stays `shrunk`. Every README claim that changed, from 0.5.0 to 0.6.0:
    - completed runs 3,206 to 3,383; sessions 82 to 293; projects 13 to 21; the largest project 71% to 67%; the three largest sessions 48% to 45%; one run in ten took more than 19 min to 20 min.
    - task P80 coverage, per session, 78.5% (CI 72.7% to 84.2%) to 77.7% (CI 71.4% to 83.8%); per run 89.1% to 88.8%. Pinball 1047 (CI 830 to 1318) to 1047 (CI 831 to 1316). MAPE 511% to 494%, against the global median's 232% to 234%.
    - weekly P80 per session 67% to 86%, now 66% to 86%; in 2026-W45, 72% to 66%.
    - pinball gaps: global median +375 to +992, now +373 to +991; human guess +5725 to +7440, now +5725 to +7439.
    - the project split's P80 coverage 77.8% to 88.9%. The split runs over both harnesses and gained one fold, 8 to 9 projects: the only Codex project with 30 or more rows. Its 165 one-turn sessions carry about two thirds of the session-weighted vote, and Codex rows are over-covered, so the rise is composition, not improvement.
    - places where a baseline won, 9 to 20. The new entries come from the project split and from the leave-one-harness-out split, which now runs. Only its Codex-held-out fold runs: holding out Claude Code leaves 177 completed rows in training, under the 200-row floor. That fold forecasts Codex with no Codex row in training, and all 12 harness entries are that fold.
    - the example estimate: total P80 6.0 h to 5.9 h, P90 9.1 h to 9.0 h; the docs task's P50 73 s to 72 s, P90 14 to 13 min and criticality 19% to 18%; the review task's criticality 81% to 82%; runs excluded as not completed 13 to 47.
    - the portable prompt's `other` row: n 268 to 445, P50 9 to 8 min, P80 33 to 24 min, P90 53 to 43 min.
  - The whole-session test is unchanged (56 sessions, P80 80%), because no Codex session has 5 runs.
  - **Why Claude Code numbers moved at all.** Codex rows train every candidate. At the `kind` and `kind` x `risk` levels they join the `other` x `normal` cell, so the parent that sparse Claude `other` cells shrink toward shifted. On the selection folds, the losses moved from global 1272, kind 1480, backoff 1370, shrunk 1047, weighted 1050 to 1276, 1496, 1364, 1047 and 1044. `weighted` is now lowest, and `shrunk` stays shipped by the tie rule, inside the interval (-17 to +24).
  - On Codex alone, on the selection folds, `shrunk` scored 1092 against the global median's 1240, with P80 coverage of 96%. Pooled, the rule would pick `global` (856, against 1078 for `shrunk`). That is printed in the report and not shipped.

### Changed

- The run chart, the site and the README say "agent runs" rather than "subagent runs", and the Limitations section says two harnesses, one person. The site no longer says logging your own runs works with Claude Code subagents only.
- Backtest: selection, the time-split tables, the week-by-week table, the whole-session test and the locked holdout's headline now score Claude Code sessions only, the population the selection rule was frozen on. Rows from every harness still train the estimator. On the published rows, which are all Claude Code, every number is unchanged and `docs/backtest.json` only gains keys.
  - **This was registered after seeing results, not before.** A local run with the maintainer's Codex rows pooled in had picked `global` over the shipped `shrunk`: 785 against 915 with every Codex turn, when the fixed-rounds baseline (774) would also have beaten the winner, and 856 against 1078 with approval checks skipped, where fixed-rounds (911) did not beat the winner. On Claude Code sessions alone `shrunk` held, at 1047 to 1050. Codex supplied most of the pooled vote because each Codex exec session is one turn, and `global` won on Codex only in the week no Codex row was in training.
  - The pooled result is printed in `docs/backtest.md` under "Pooled, for the record", from its own random stream, and is never shipped.
  - The locked holdout gains a per-harness table of every candidate at task level. Whether Codex is better served by another method is decided there, on weeks after 2026-W45, and nowhere else.
- Codex: turns run by `codex-auto-review`, Codex's automatic approval check on a command, are skipped and counted under `skipped runs`, instead of being stored as reviews. They take seconds, call no tool and are not work anyone plans. The adapter version moves to 2, so the next `ingest --source codex` reads Codex history again once. Claude Code rows and the published dataset are unchanged.

## 0.5.0 - 2026-11-07

### Added

- Backtest: a "By harness" section and a leave-one-harness-out split. Today the split prints "could not run (1 harness)", because the published rows are all Claude Code. The per-harness tables reuse the selection-fold forecasts, and the split draws its own streams, like the project split. No published number moved, and `docs/backtest.json` only gained keys.

- A Codex adapter: `agentpace ingest --source codex` reads `~/.codex/sessions`, one agent turn per run and one rollout file per batch, using the same idle cap and privacy rules as Claude Code. It copies only types, timestamps, ids, model, effort, counters and fixed-set flags, never prompts, commands, patches or tool output. Forked rollouts and upkeep sessions are skipped and counted. Review sessions and `codex-auto-review` turns count as reviews. Codex rows are not in the published dataset.
- `score --session` finds a session in any adapter's cache.
- Adapters return every run in a file, so a harness can keep several runs in one transcript, as Codex does with several turns. The ingest cache moves to format 3 to hold a list of runs per file, so the first ingest after upgrading reads every transcript again (minutes rather than seconds on a large history). Rows are byte-identical to before.
- Schema: `harness` accepts `codex`, ahead of the Codex adapter. The change is additive, so every existing row stays valid and unchanged. It merges alone first, because data pull requests are validated with the base branch's schema.

## 0.4.0 - 2026-11-07

### Added

- `agentpace score <id> --session <ref>` scores a recorded forecast against a session of your own ingested runs. The actual is agent active time on that session's clock, with idle gaps over the idle cap clipped and the human part outside it, the same quantity the backtest scores. A session scores only if the local ingest cache shows it started after the forecast was issued. Otherwise the score is refused, with no silent fallback. `--actual 2h` records a figure you attest, labeled as such. Scores are appended, and the latest per forecast wins.
- `agentpace score` with no id shows how your forecasts held up: the share of actuals within P50, P80 and P90, and pinball loss. For parsed quotes it shows how often the quoted timeline was closer than the P50, and the median quote-to-actual ratio. Rates need at least 5 scored forecasts. None of these numbers is published.
- `estimate --record` keeps each forecast in a local ledger, `~/.agentpace/forecasts.jsonl`, exactly as it was shown, with the time it was issued. The ledger is never shared and holds no file paths or data sources. `--quoted "3 weeks"` stores a timeline someone already gave beside it. An exact "<number> <unit>" quote is also stored in seconds by fixed calendar units (1 d = 86,400 s, 1 w = 7 d, 1 mo = 30 d), and anything else is kept as text only.

## 0.3.0 - 2026-11-07

### Added

- `agentpace turns` measures how long you wait between agent turns, from the timestamps of your own main Claude Code sessions. A gap runs from the agent's last record to the next prompt a person typed (`turnOrigin: human`). It prints uncapped P50/P80/P90 per human turn with the number of gaps and sessions, the share of gaps over an hour, and the median share of a session spent waiting on you. It is elapsed time, not effort.
  - Only the record type, the timestamp, `turnOrigin` and a tool-result flag are read from each line.
  - Records go to `~/.agentpace/turns.jsonl` under the new `schema/turn.schema.json`, and are never shared, never run rows and never in the dataset.
  - Sessions without `turnOrigin` are skipped and counted.
- `estimate` reads those waits when they exist and states them in the human part line, from your history, per human turn, outside the total. `--turns` points at another file. JSON `human` gains `source`, `per_turn_p50`, `per_turn_p80`, `per_turn_p90`, `gaps` and `sessions` when measured.

### Changed

- The `agentpace` skill passes a measured human part on without multiplying it by a guessed number of turns.

## 0.2.1 - 2026-11-07

### Added

- `estimate` prints the human part on its own line in every result: review, testing, decisions and waiting between agent turns are not measured, are not in the total, and must not be derived from agent time. JSON output gains `human` (`status`, `included_in_total`).
- Backtest: a `width80` metric, the median P80/P50 ratio, beside the existing P90/P50 `width`. It comes from the same forecasts with no new random draw, so no published number moves.

### Changed

- The `agentpace` skill triggers on any question about how long software work will take, even when agents are not mentioned, and assumes agents do the implementation unless told otherwise. It gains a step for re-answering a timeline someone already quoted in days, weeks or months: the quote is shown beside the measured range as unverified and never converted by a constant.
- `/pace-estimate` passes the human-part line through verbatim, and says it is the explicit command while `agentpace` handles natural-language questions.
- README: a "Try it" command on the first screen, a support table, Install before the commands, a skills table that says what to say and what you get, commands split into Use and Maintain, a claim-marked backtest bottom line with the detail tables collapsed, an install step in the contribute block, and a manual install line for agents without Node.
- Each skill opens with when to use it and what it produces. `/pace-log` also triggers on recording or tracking runs.
- Site: the lede and reading notes are written into the page by `agentpace site`, so they show without JavaScript. The page gains a promise, a no-install Try-it block, link-preview tags and Try it and Install links.

### Fixed

- The portable prompt no longer adds up P50s for the low end and P90s for the high end, which overstates the high end and ignores throughput. It now takes the larger of the critical chain and the total work over the agents running at once, then applies the published whole-session P80/P50 and P90/P50 ratios, and calls the result a rule of thumb.

## 0.2.0 - 2026-11-07

### Added

- Backtest: a week-by-week table for the shipped method, because pooled coverage hid weekly drift in both directions.
- Backtest: a locked forward holdout. Selection is frozen at weeks up to `2026-W45` (`SELECTION_LAST_WEEK`) and never re-runs on later weeks, which are scored in their own section once 20 sessions with 5+ runs exist.
- Backtest: 95% session-bootstrap intervals on the headline coverage and pinball numbers, on each baseline's pinball gap, and on the whole-session test, which now reports pinball loss too.
- Ingest: `agentpace ingest --hook`, an opt-in Claude Code `SubagentStop` hook that logs each session as its subagents finish. `/pace-log` shows the snippet, and nothing installs it.
- Ingest: a cache of parsed runs, so a second ingest reads only what changed (3 to 5 s instead of minutes), plus a store lock so a hook and a manual ingest never interleave.
- Schema: an optional `effort` field (`low`, `medium`, `high`, `xhigh`, `max`), captured from Claude Code metadata. It is not used to forecast.
- Data: 433 of the 3,219 seed rows gain `effort`, regenerated key for key from the transcripts. No other field changed, and no row was added or dropped.

### Fixed

- An ingest made while an agent was still running stored a partial row that stayed in the store beside the completed run. Such runs are now held back until they finish. The published seed and the maintainer's local store were checked key by key against the transcripts, and neither holds one.
- The CLI no longer imports `urllib.request` and `http.client` indirectly through `xml.sax.saxutils`, so no network module loads at all.

### Changed

- README, site and package description lead with the engineer's question, say up front who it fits (Claude Code subagent runs, one task is one run), and give a zero-install `uvx` quickstart.
- README: headline coverage and pinball now carry intervals, and the calibration wording states the weekly spread beside the pooled number.
- `docs/DESIGN.md`: drops the conformal-scaling promise with its reason, marks session weighting superseded, and records the idle-cap sensitivity results.

No published number changed. Every value in `docs/backtest.json` from 0.1.0 is unchanged, and the estimator is untouched.

## 0.1.0 - 2026-11-07

### Added

- Run schema, adapter interface and a Claude Code subagent adapter.
- Deterministic task classification from agent type, with user labels.
- Estimator for plans of tasks: P50, P80 and P90 per task and in total, the critical path and a learned effective-parallelism factor.
- Backtest with time and project holdouts, a contributor holdout that starts with a second contributor, four baselines, and a generated list of losses.
- Seed dataset of real runs from one contributor.
- `share`, which previews exact rows and writes a file, and `validate`, which CI runs on data pull requests.
- Static leaderboard page and four agent skills.
- `claims`, which ties every number in the README to the data.
