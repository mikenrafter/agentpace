# The pilot

agentpace gives a P50/P80/P90 range for a plan of coding-agent work. Every published run behind it comes from one person so far. This pilot asks whether the range helps anyone else plan their own work.

Sign up on [issue #68](https://github.com/mohamedzhioua/agentpace/issues/68).

## What it is

- **Two cycles, in two different weeks, by 2027-01-31.** A cycle is a forecast, the work, then the actual. Then you send one short report.
- **agentpace sends nothing; the report is a public issue you write.** Forecasts, scores and rows stay in `~/.agentpace`. You report only the numbers the CLI printed.
- **Contributing runs is a separate step, and optional.** It goes through `/pace-share`, which previews every row first and writes a file only after you say yes ([the skill](../skills/pace-share/SKILL.md), and [Contribute your runs](../CONTRIBUTING.md#contribute-your-runs)). The pilot does not need it.
- **"It did not help" is a result.** So is stopping after one cycle, or before any. Report it and say why.

## Setup

Three commands for one harness.

```bash
uv tool install agentpace
agentpace ingest
# Codex: agentpace ingest --source codex
npx skills add mohamedzhioua/agentpace
```

1. Install the CLI. `pipx install agentpace` works too. An older install upgrades with `uv tool upgrade agentpace`.
2. Ingest your history. `agentpace ingest` reads Claude Code subagent runs. For Codex, run `agentpace ingest --source codex`; if you use both, run both. It copies out timestamps, model ids and counts, never content.
3. Optional: the skills, so your agent can run the CLI for you. In Claude Code you can install the plugin instead, `/plugin install agentpace --marketplace mohamedzhioua/agentpace`. Install one route, not both. See [In your agent](../README.md#in-your-agent).

To log each Claude Code subagent run as it finishes, you can add the opt-in hook from [`/pace-log`](../skills/pace-log/SKILL.md). Without it, run `agentpace ingest` after the work.

## One cycle

1. **Write the plan as a task list**, before you start. It is a small JSON file in the [plan format](cli.md#plan-json): task ids, their kinds and their dependencies, and how many agents run at once. It holds no durations.
2. **Record a forecast.**

   ```bash
   agentpace estimate plan.json --record --plan-name "billing API"
   ```

   It prints the range, then `recorded forecast <id> in <path>` on stderr. Note the id. The plan name is yours to choose, one line of at most 80 characters, so you can tell your forecasts apart; it stays in your local ledger, so never paste it into the report. `--plan-name` and `--revises` need agentpace 0.15.0 or later; upgrade an older install with `uv tool upgrade agentpace`. If someone already gave a timeline for this work, pass it on as given: `agentpace estimate plan.json --record --plan-name "billing API" --quoted "2 weeks"`. It is shown beside the range as quoted and kept with the forecast.

   If the plan changes before the work starts, record the new plan as a revision: `agentpace estimate plan.json --record --plan-name "billing API" --revises <id>`, with the id of the forecast it revises. It is a new forecast with its own id, and the original stays in the ledger as it was. Score the one whose plan matches the work you did.

   **Optional: compare two plans.** If you are choosing between two plans, such as the same tasks at another `agent_cap`, or with fewer tasks, write both and run `agentpace compare plan.json plan-b.json` (agentpace 0.18.0 or later). It prints each plan's range as `estimate` does, then the plan totals on the session clock side by side with their difference, from the same data. The difference is a scenario difference, not a proven saving. `compare` records nothing, so record the plan you choose as above. If the comparison changed your choice, that is a planning decision the report asks for.
3. **Do the work** as you normally would, with Claude Code, Codex or both, in a session started after you recorded the forecast. Note the first agent's start, the last one's finish and any pause over 15 minutes, in case it cannot be scored.
4. **Put the session in the store.** Run `agentpace ingest` (`--source codex` for Codex), unless the hook already did.
5. **Find the forecast and the session.** `agentpace score` with no id lists the forecasts not yet scored, with their id, issue date, P80, plan name and the forecast each revises. A revision and the forecast it revises carry the same name here, so tell them apart by `revises <id>`; the one you do not score stays listed, and that is expected. `agentpace runs` lists your latest runs with their references. Any run reference from the session you worked in will do.
6. **Score the forecast.**

   ```bash
   agentpace score <id> --session <ref>
   ```

   The actual is the span of that session's completed runs on the session clock. It fits only when that one session held all of this plan's work and nothing else. From agentpace 0.16.0, a plan of one task can score against a session of one completed run, such as a single Codex turn; that run's duration is then compared with the task's row, not the plan total, and the `Forecast` line of the output says so. An older install refuses a session of one run: upgrade it with `uv tool upgrade agentpace`. A plan of more than one task needs 2 or more completed runs. It is refused when the session has too few completed runs, began before the forecast, or has no cached start to prove it began after. When the session cannot be scored this way, time the work yourself and attest it:

   ```bash
   agentpace score <id> --actual "95 min"
   ```

   Use `--actual` for a plan of more than one task done in a session with one run, work spread over several sessions, or work the store did not log, such as work in Claude Code's main conversation with no subagent. The duration is a number and a unit: `min`, `h`, `d`, `w` or `mo`. Scoring the same id again records a new score, and the latest one counts.

### What to time when attesting with `--actual`

Time from the first agent start to the last agent finish, counting no pause beyond 15 minutes. A pause longer than 15 minutes counts as 15 minutes. That is the session clock and its 900 s idle cap, the same clock the plan total on the session clock is measured on.

It is not calendar time. Review, testing and decisions after the agents finish are the human part. The range adds no allowance for it. Report it separately, in the report, as your own figure. Never fold it into the actual.

## The second cycle

Do the same with another plan in a different ISO week. `date +%G-W%V` prints the current one on macOS and Linux.

Then run `agentpace score` with no id. It shows how your scored forecasts held up. Forecasts scored with `--session` and forecasts scored with `--actual` are rated apart, and each group says when it has too few to rate. After two cycles each says five are needed; that is expected.

## Report

Open a [pilot report](https://github.com/mohamedzhioua/agentpace/issues/new?template=pilot-report.yml). If you stopped after one cycle, or before any, the form still fits.

For each cycle it asks:

- the forecast as `agentpace score` printed it: the P50, P80 and P90 on its `Forecast` line;
- what those numbers are: the plan total on the session clock, or, when that line reads `its one task (agent run time)`, the one task's row a one-run score is compared with;
- the actual, and where it came from: `--session` or `--actual`;
- the ISO week.

It also asks for your setup time, the planning decision the range changed (scope, how many agents, when to start), or "none" and why, what got in the way, and whether you stopped.

**Paste only the numbers the CLI printed.** Never paste prompts, code, task ids, plan names, file paths, your `~/.agentpace/secret` file, or the forecast ledger `~/.agentpace/forecasts.jsonl`. The ledger holds your plans; it stays on your machine.

## Words

The range is the plan total on the session clock: agent runs and the gaps between them, each gap up to the idle cap. The per-task rows are agent run time. A one-run score is compared with its one task's row, so call those numbers the task's row, not the plan total. No allowance for the human part is added to the total. Please use the same words in the report, so every report reads the numbers the same way.
