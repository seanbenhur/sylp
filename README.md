# Sylp provenance: see how your code came to be

Local-first code provenance for AI coding agents. Click a change and see the prompt and tool action behind it. One recorder with adapters for Claude Code, Codex CLI, Cursor CLI and Antigravity. Everything stays on your machine; nothing is uploaded.

## What it looks like

![Summary of a recorded session: prompts, tool calls, changes and commits](examples/screenshot-summary.svg)

![Graph: every recorded change connected to the prompt and tool window behind it](examples/screenshot-graph.svg)

![Thread: the prompt, agent reply, diff and evidence label for one change](examples/screenshot-thread.svg)

![Per-turn diffs: what each prompt changed, with notes on a turn or file change](examples/screenshot-turns.svg)

![Blame: who wrote each line, git blame joined to the recorded prompt behind it](examples/screenshot-blame.svg)

These screenshots are of the synthetic demo fixture ([examples/history.html](examples/history.html)), not a live agent session.

## A real run: fixing a bug in openclaw/openclaw

![Provenance graph from a live Claude Code session in a clone of openclaw/openclaw](examples/openclaw-run-graph.svg)

This is the exported `history.html` for a clone of [openclaw/openclaw](https://github.com/openclaw/openclaw), rendered from the real capture database of six live Claude Code sessions, with the repository name shown under the title. The sessions reproduced and fixed a CLI bug; the graph shows the prompts, the Bash, Read and Edit tool windows around them (including edits to `models-cli.ts` and its test), and the git commits found at render time.

What this screenshot does and does not show:

- It shows the prompt and tool-call record from real sessions.
- It lists 13 recorded changes, none of them a diff of the `models-cli` edits. They come from a later session in which a branch switch changed files, and the page labels them "ambiguous" or "capture gap" rather than tool-linked. The edits to `models-cli.ts` earlier in the graph have no diff here: the repo has over 66000 files and the per-event snapshot stopped at its 2000-file cap, before the recorder diffed declared files past the cap (now fixed and covered by a fixture test; not re-run live on openclaw).
- The commit at the top of the graph was made outside the recorded sessions.
- Token counts and cost are not exposed by host hooks, so none are shown.

The page is one static file written locally. Nothing is uploaded.

## Install

**Claude Code** (native install, no clone):

1. Add the marketplace: `claude plugin marketplace add seanbenhur/sylp`
2. Install the plugin: `claude plugin install sylp-provenance@sylp-provenance`
3. Restart `claude` so the hooks load.

Or, from inside a Claude Code session:

1. `/plugin marketplace add seanbenhur/sylp`
2. `/plugin install sylp-provenance@sylp-provenance`

**Cursor CLI** (`agent`): Cursor has no install command for local plugins, so copy the plugin folder once:

1. `git clone https://github.com/seanbenhur/sylp.git ~/sylp` (or `git -C ~/sylp pull` if you already have it)
2. `mkdir -p ~/.cursor/plugins/local && cp -R ~/sylp/plugins/cursor ~/.cursor/plugins/local/sylp-provenance`
3. Restart `agent` so the hooks load.

**Codex CLI**:

1. `git clone https://github.com/seanbenhur/sylp.git ~/sylp` (or `git -C ~/sylp pull` if you already have it)
2. `python3 ~/sylp/install.py --host codex --marketplace`
3. In `codex`, run `/plugins` to enable sylp-provenance and `/hooks` to trust its hooks.

**Antigravity** (CLI, IDE and App share one hook format):

1. `git clone https://github.com/seanbenhur/sylp.git ~/sylp` (or `git -C ~/sylp pull` if you already have it)
2. `agy plugin install ~/sylp/plugins/antigravity`
3. Restart Antigravity so the hooks load.

No per-repo setup: once the plugin is enabled, its hooks record every repo you open in that host, each into its own database under `~/.sylp-provenance/repos/`.

### Install with your agent

Paste this prompt into your agent (Claude Code, Cursor, Codex or Antigravity) and it will install the plugin for its own host and verify:

```text
Install the sylp provenance plugin (https://github.com/seanbenhur/sylp) for your host, then verify the install.

1. Detect which host you are and use the matching path:
   - Claude Code: run `claude plugin marketplace add seanbenhur/sylp` then `claude plugin install sylp-provenance@sylp-provenance`.
   - Cursor CLI (agent): `git clone https://github.com/seanbenhur/sylp.git ~/sylp` (or `git -C ~/sylp pull`), then `mkdir -p ~/.cursor/plugins/local && cp -R ~/sylp/plugins/cursor ~/.cursor/plugins/local/sylp-provenance`.
   - Antigravity: `git clone https://github.com/seanbenhur/sylp.git ~/sylp` (or `git -C ~/sylp pull`), then `agy plugin install ~/sylp/plugins/antigravity`.
   - Codex CLI: `git clone https://github.com/seanbenhur/sylp.git ~/sylp` (or `git -C ~/sylp pull`), then `python3 ~/sylp/install.py --host codex --marketplace`.
2. Verify without starting any agent session: run `python3 -m unittest discover -s ~/sylp/tests -v` (clone first if needed); 62 checks should pass. For Claude Code, clone the repo anywhere just for the tests. Confirm the plugin files landed where your host expects them.
3. Do NOT run a live recorded prompt as part of this install; that would spend my plan quota. Do not send anything anywhere; the plugin stores data locally and unencrypted.
4. Tell me exactly what you installed and which files you changed, and remind me to restart the CLI so the hooks load.
```

## Features

Install the plugin, open any repo in your agent and work as usual. The hooks record in the background and you ask your agent about the history in plain language. You do not run any scripts yourself.

- **Why is this line here?** Ask your agent. It answers from recorded evidence (the prompt, the tool action and an evidence label), and says plainly when there is no recorded session.
- **Per-turn diffs**: what each prompt changed, per file, or everything changed since a given turn.
- **Line-level blame**: git blame joined to the prompt behind each line. A line is linked to a prompt only when its content exactly matches a recorded change; other lines say why there is no match.
- **PR evidence**: a per-file provenance summary for a pull request, with an option to leave prompt text out. It never opens a PR by itself.
- **Live dashboard**: a localhost-only page that updates while your agent works, with a summary, a graph of every change connected to its prompt and tool window, a thread view per change, per-turn diffs and blame. You can add notes on a turn or change in it. Nothing is uploaded.
- **Four hosts, one recorder**: Claude Code, Codex CLI, Cursor CLI and Antigravity. See the note on what has been run live below.

### MCP tools

The plugin's MCP server gives your agent four tools. You ask in plain language and the agent calls them.

| Tool | Use it to |
| --- | --- |
| `why` | Find the prompt, tool action and evidence label behind a file or a line. |
| `turn_diffs` | See what each prompt changed, or everything changed since a given turn. |
| `blame` | See who wrote each line, joined to the recorded prompt behind it. |
| `pr_summary` | Draft the prompts and diffs behind a branch for a pull request. |

### Skills

| Skill | Use case |
| --- | --- |
| `serve` (Claude Code, Cursor: `/sylp-provenance:serve`; Codex, Antigravity: `serve-dashboard`) | Open the live dashboard to browse and annotate your history. |
| `pr-evidence` | Draft a provenance summary to attach to a pull request. |
| `demo` | Try the plugin on a synthetic throwaway session, with no cost to your agent plan. A pre-rendered example is at [examples/history.html](examples/history.html). |

## Using the map

The graph in the dashboard is the map of your repository's history. Open it with the `serve` skill, or ask your agent to open the dashboard.

How to read it:

- **Left lane, the conversation.** Blue dots are prompts, grey dots are tool windows (the Bash, Read and Edit calls the agent made after that prompt), and green dots are recorded changes to a file. Lines connect each change to the tool window and prompt behind it.
- **Right lane, git commits.** Commits are read from git when the page is rendered, with their git author. A commit inside a tool window is shown as possibly agent-made, not proven. A commit made outside any recorded session says so.
- **Click a green change** to open its thread: the prompt, the agent's reply, the diff and the evidence label.
- **Below the graph**, per-turn diffs show what each prompt changed, blame joins each line to the prompt behind it, and the file filter finds one file's threads.

If a change has no recorded evidence, the map says so. It does not guess.

## Using it as memory

Your history stays in a local database under `~/.sylp-provenance`, one per repository, so it survives closed sessions and new agent chats. That makes it a memory of why the code is the way it is. Ask your agent in plain language:

- "Why is this line here?" or "Why does `retry.py` look like this?" The agent calls `why` and answers from the recorded prompt and tool action.
- "What changed since turn 5?" or "What did my last prompt change?" The agent calls `turn_diffs`.
- "Who wrote this function, me or the agent?" The agent calls `blame`.
- "Summarize what went into this branch." The agent calls `pr_summary`.

Start a new session on a repo you worked on last week and ask these before you change anything. The agent gets the earlier prompts and decisions from the record instead of rereading the code and guessing.

Add notes for what the record cannot know, such as why you rejected an approach. In the dashboard, add a note on a turn or a change. From the command line, run `recorder.py note add --turn N --text "..."` or `recorder.py note list`. Notes are stored locally with the rest of the history.

What the memory holds: prompts, the agent's final reply, tool-call boundaries and file snapshots. It does not hold the agent's full transcript, and files changed outside a recorded session have no entry.

## Commands

**`export-pr <base> [head] [--repo .] [--out PATH] [--include-prompts]`**

Writes a redacted Markdown provenance file for the PR range `base..head`. Default `--out`
is `sylp-provenance.md` at the repo root; parent directories are created if needed.

Per changed file: evidence label, tool, and the recorded change/turn reference when known, or
a clear "no recorded prompt" line for files with no recorded evidence. Builds on the existing
`pr_summary()` logic, which already matches recorded snapshots to git blobs exactly and flags
files without recorded evidence; reuses its honest wording that evidence labels describe
recorded association, not proven authorship.

Redaction is the default: NO prompt text and NO notes in the output. With `--include-prompts`,
include prompt text and notes (truncated the way `pr_summary` does today). The file header
states whether prompt text is included.

Prints the written path to stdout.

**`init-action [--repo .] [--force]`**

Writes `.github/workflows/sylp-provenance.yml`: a GitHub Actions workflow that on
`pull_request` (opened, `synchronize`) checks out the PR head, reads the committed
`sylp-provenance.md`, and posts it as ONE pull request comment via
`actions/github-script`, updating an existing comment from the same workflow instead of
duplicating (matching an HTML comment marker).

Fork PRs: when `github.event.pull_request.head.repo.full_name != github.repository` the token
is read-only, so DO NOT comment; append the file content to the job summary
(`$GITHUB_STEP_SUMMARY`) instead. Uses separate steps with `if:` conditions for the same-repo
and fork cases.

If `sylp-provenance.md` is missing from the checkout, handle gracefully: the comment or
summary says no provenance file was committed.

Refuses to overwrite an existing workflow file unless `--force`. Prints the written path and
a short next-steps note: `run export-pr before pushing, commit the provenance file and the
workflow`.

The workflow is fixture-tested and has not yet been exercised by a live CI run.

## How it works

Each host's lifecycle hooks send prompt and tool-call boundaries to a small stdlib-Python recorder, which stores them with content-addressed snapshots in SQLite. A change is linked to a prompt only on an exact content match; what cannot be matched is labeled, never guessed. Evidence labels: **tool-linked** (an Edit/Write tool named the file and it changed inside that window), **associated**, **ambiguous**, **unattributed**, **capture gap**.

## What it records

While installed, the plugin runs hooks in your agent host. They capture each prompt, the agent's final reply, tool-call boundaries and snapshots of the files that change, and store them unencrypted in a local database under `~/.sylp-provenance`. Nothing is sent anywhere and the plugin makes no model calls.

Live-verified on Claude Code. Codex CLI, Cursor CLI and Antigravity support is tested against fixtures and has not been run in a live session yet.

## Tests

Python 3.10+ and git, no dependencies:

```sh
python3 -m unittest discover -s tests -v
```

To verify end to end inside a real host, give your agent the agent-readable skill at [skills/sylp-provenance-test/SKILL.md](skills/sylp-provenance-test/SKILL.md), which has per-host install variants. It installs into a scratch repo, runs one small recorded prompt, reports pass or fail, and states the quota cost first and waits for your go-ahead.

License: Apache-2.0.

