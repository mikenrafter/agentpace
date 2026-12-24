# agentpace plugin

agentpace estimates how long software work will take when coding agents do it. This folder is the agentpace plugin. It holds four skills:

- `agentpace` answers questions about how long agent work will take.
- `pace-estimate` turns a plan into a range, from `/pace-estimate`.
- `pace-log` records your own agent runs on this machine, from `/pace-log`.
- `pace-share` previews the rows you could give to the open dataset, from `/pace-share`.

## What it runs

The skills run the `agentpace` CLI from your PATH. The plugin does not install it. You install it from PyPI:

```
uv tool install agentpace
```

or `pipx install agentpace`. If the CLI is missing, a skill shows the install command and installs nothing unless you ask.

## What it reads and writes

The CLI reads your local agent history: timestamps, model ids, token and tool counts. It never stores prompts, code or commit messages. What it keeps stays under `~/.agentpace`: rows, labels, a random secret, forecasts you ask it to record, and a cache holding the paths of the transcripts and project folders it read.

`agentpace` and `/pace-estimate` write the plan to a new JSON file in your workspace, never over an existing file. If you want to check a forecast later, `estimate --record` adds it to a ledger under `~/.agentpace`, and `score` adds the result.

`/pace-log` shows an opt-in hook snippet. It never edits your settings itself.

`/pace-share` previews the rows first. It writes a local file only after you say yes. It sends nothing.

## What it sends

Nothing is sent anywhere by the plugin or the CLI, which has no network code. Contributing rows is a git push: the CLI prints the commands, and the skill runs them only if you ask. No hook, MCP server or script ships in this plugin: it holds the four skills, this README, a manifest and an icon.

## Licence

The code is MIT. The dataset is CC0, in the main repository.

See the [main README](https://github.com/mohamedzhioua/agentpace#readme) for the method, the data and how often the estimates are wrong.
