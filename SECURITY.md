# Security

## Report a problem

Please report privacy or security problems through [GitHub private vulnerability reporting](https://github.com/mohamedzhioua/agentpace/security/advisories/new), not in a public issue. Do not paste the sensitive value itself.

This matters most for anything that could put a prompt, code, a file path, a repo name or a commit message into a row or an output.

## Published data

If you find personal data in `data/runs/`, report it privately. If you contributed rows and want them removed, open an issue naming your `contributor` hash, and they will be removed from the current tree. Git history and copies others have made cannot be recalled, which is why `agentpace share --dry-run` shows the exact rows first.

## What agentpace promises

- Network requests are confined to T3 thread panels. The integration sends the estimate and an
  on-disk HTML path to the loopback server using the thread-scoped token provided by T3. The
  writer ignores redirects, and the dataset commands run offline.
- Rows hold only the fields in `schema/run.schema.json`.
- Your local secret stays in `~/.agentpace/secret`. Keep it private. Anyone who has it can check guesses about your session and project names against published hashes.
