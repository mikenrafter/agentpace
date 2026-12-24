# agentpace-hooks plugin

This plugin turns on two Claude Code hooks that run the agentpace CLI. It is opt-in: installing it is the yes, and removing it turns both hooks off. It holds no skill. It holds this README and `hooks/hooks.json`, nothing else. The four skills are in the separate `agentpace` plugin.

## Install

In Claude Code 2.1.275 or later: `/plugin install agentpace-hooks --marketplace mohamedzhioua/agentpace`. From a shell: `claude plugin install agentpace-hooks --marketplace mohamedzhioua/agentpace`. It installs the two hooks only; the four skills are in the `agentpace` plugin, installed the same way.

## What runs

- After each subagent stops (`SubagentStop`): `agentpace ingest --hook`. It logs that session's finished runs in your local store, usually in about a second.
- When Claude asks you to approve a plan (`PreToolUse` on `ExitPlanMode`): `agentpace plan-hint; exit 0`. It hands Claude one note: if the plan or the conversation states or asks how long the work will take, give the measured agentpace range for the plan, not days, weeks or months of human-team time. It prints no number. It never approves or rejects the plan.

Both hooks run the `agentpace` CLI from your PATH. The plugin does not install it. You install it from PyPI:

```
uv tool install agentpace
```

or `pipx install agentpace`. `plan-hint` needs agentpace 0.19.0 or later. Run `agentpace ingest` once by hand first, so the hook starts from a warm cache.

The `; exit 0` is there because Claude Code blocks the tool call when a `PreToolUse` hook exits 2, and an agentpace older than 0.19.0 answers `plan-hint` with exit 2, an unknown command. With `; exit 0` the hook always exits 0, so an older or missing CLI never blocks a plan approval: the note is just missing. It works the same in each shell Claude Code runs hooks in: `sh` on macOS and Linux, Git Bash on Windows, and PowerShell on Windows without Git Bash. `|| exit 0` does not work in PowerShell.

## What it reads and writes

`ingest --hook` reads only the transcript path from the hook's input, never the agent's last message. From the transcripts it reads timestamps, model ids, token and tool counts. It never stores prompts, code or commit messages. What it keeps stays under `~/.agentpace`: rows, a random secret it makes on first use, and a cache holding the paths of the transcripts and project folders it read. It always exits quietly, so it cannot block or interrupt an agent. Runs still going are held back until a later pass finds them finished. Because the hook cannot report problems, run `agentpace ingest` by hand if runs stop appearing: it prints what went wrong.

`plan-hint` reads nothing, not even the hook's input, so the plan stays unread. It writes nothing and records nothing.

## What it sends

Nothing is sent anywhere by the plugin or the CLI, which has no network code.

## Use this plugin or the pasted hook, not both

`/pace-log` shows the same `SubagentStop` hook as a snippet to paste into `~/.claude/settings.json`. Use one of the two. If you pasted the snippet, remove it from your settings before you install this plugin, or the ingest runs twice after each subagent.

## Remove it

```
claude plugin uninstall agentpace-hooks@agentpace
```

or `/plugin uninstall agentpace-hooks@agentpace` in a session. To keep it installed but off, use `claude plugin disable agentpace-hooks@agentpace`. Your rows under `~/.agentpace` stay where they are.

## Licence

The code is MIT. See the [main README](https://github.com/mohamedzhioua/agentpace#readme) for the method, the data and how often the estimates are wrong.
