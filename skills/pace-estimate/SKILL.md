---
name: pace-estimate
description: Estimates a plan of coding-agent tasks as P50/P80/P90 ranges for the plan total on the session clock, with a critical path and the human part stated separately, using the agentpace CLI. Use when the user runs /pace-estimate or asks for a timed estimate of a specific task list or plan file. Natural-language "how long will this take" questions are the agentpace skill's job.
license: MIT
compatibility: Requires Python 3.10+ and the agentpace CLI.
---

# Estimate a plan

**Use when** the user runs `/pace-estimate` or `/agentpace:pace-estimate`, the explicit command, with a plan file or a task list. Natural-language questions belong to the `agentpace` skill.

**Produces** P50/P80/P90 for the whole plan and each task, the critical path, effective parallelism, the human part line and every warning.

The plan to estimate: $ARGUMENTS

1. Run `agentpace --version`. If it fails, show this command and stop, because installing is the user's call: `uv tool install agentpace`
2. If the user named a JSON plan file, use it as given. If there is no input, ask which plan or task list to estimate: a plan file that happens to be in the folder, `plan.json` included, is not the answer. Otherwise break the work into tasks and write a plan to a new file, never over an existing one, with this shape:

   ```json
   {
     "agent_cap": 3,
     "model": "claude-opus-5-5",
     "tasks": [
       { "id": "api", "kind": "feature" },
       { "id": "review", "kind": "review", "depends_on": ["api"] }
     ]
   }
   ```

   Kinds: `feature`, `bugfix`, `refactor`, `migration`, `tests`, `docs`, `review`, `other`; `feature` is implementation work of any kind, and research is `other` with `risk: low`. Leave `risk` out otherwise: in the rows it is the agent's role, not how hard the work is, so `high` buys nothing. Set `model` whenever you know it; it is the strongest split in the data.
3. Run `agentpace estimate <file>`. If the conversation already holds a timeline in days, weeks or months, add `--quoted "<quote>"` in the words it was given. Only if the user stated their own review capacity, such as "4 PRs a day", add `--review-capacity "<figure>"` with their words verbatim: the figure itself, in at most 80 characters; otherwise leave the flag off and repeat their figure as theirs.
4. Start the answer with one fenced code block, tagged `text`, holding the CLI's own lines copied character for character: the `Plan total on the session clock:` line, the `Quoted:` line as printed when there is one, the `Idle cap:` line as printed when there is one, the session-clock line and the human part line, the `Review capacity:` line as printed when there is one, and the whole `Warnings:` block, heading included, when the output has one. Nothing inside the block is reworded, shortened, merged, rounded or re-ordered; whatever you want to say about a line goes below the block. Below it, name the numbers as the CLI does, "the plan total on the session clock" or "the P80 on the session clock", never as hours of agent time, active time or effort: the session clock also counts waits between runs up to the idle cap. Never say the total or its P80 is, or covers, agent time or agent work only, not even to set it against the human part. Never say the human part is "not included", "left out" or "excluded", and never tell the user to add it to the total or to count it on top: no allowance for it is added, and waits shorter than the idle cap already sit inside the session clock, so adding it would count those waits twice. If you show the per-task rows, call them agent run time, not the session clock. If the CLI refuses instead of answering, with one line starting `agentpace:`, relay that line as printed and stop. Then name the critical path and the effective parallelism. Do not derive a number for the human part from the total, and never turn the review capacity into a timeline. Never convert the quote, compare it with the range, say what the difference between them is, or say what the quote counts: it is calendar time, as quoted, and nothing has checked it. Never reduce the result to one number.
5. Only when the user asks to check later how the range held up, or says yes when you offer it, run the same command with `--record`, plus `--plan-name "<name>"` only for a short name the user gave or agreed to (one line, at most 80 characters, never a file name), and `--revises <id>` when it replaces a forecast already recorded. Relay the `recorded forecast <id> in <path>` line as printed. After the work, score it with `agentpace score <id> --session <ref>` on the session the user names, never one you pick, not even the latest one, or with `agentpace score <id> --actual "<their figure>"` when they timed it themselves: their own figure, never one you worked out. Relay the score's lines as printed; if it refuses, relay the `agentpace:` line as printed and stop.
