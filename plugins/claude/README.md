# sylp-provenance for Claude Code

Local-first code provenance: records each prompt and tool-call boundary on your machine and links it to the file changes it caused, so you can ask "which prompt wrote this line?" and draft PR evidence from real history. Nothing is uploaded.

## What it does

Install it, work in Claude Code as usual, and ask Claude about the history in plain language. You do not run any scripts yourself.

- **Hooks** capture prompts and tool-call boundaries into a local SQLite database per repo under `~/.sylp-provenance/repos/`, created automatically on the first event.
- **MCP tools** (a stdio server declared in this plugin's manifest) that Claude calls for you:
  - `why`: the prompt, tool action and evidence label behind a file or a line.
  - `turn_diffs`: what each prompt changed, or everything changed since a given turn.
  - `blame`: git blame joined to the recorded prompt behind each line, exact matches only.
  - `pr_summary`: the prompts and diffs behind a branch, for a pull request.
- **Skills** (slash commands):
  - `/sylp-provenance:serve`: open a localhost dashboard to browse your history and add notes.
  - `/sylp-provenance:pr-evidence`: draft a per-file provenance summary for a pull request. It never opens a PR by itself.
  - `/sylp-provenance:demo`: try a synthetic throwaway session with no cost to your plan.

## Install

```
claude plugin marketplace add seanbenhur/sylp
claude plugin install sylp-provenance@sylp-provenance
```

## Support and privacy

Hook capture has run in live Claude Code sessions, and automated tests cover the recorder and adapters against fixtures. While installed, the plugin records prompts, the agent's replies, tool-call boundaries and snapshots of changed files from every repo you open. They are stored unencrypted in a local database under `~/.sylp-provenance`. Nothing is sent anywhere and the plugin makes no model calls. Uninstalling the plugin stops capture.

License: Apache-2.0 (see the repository root).
