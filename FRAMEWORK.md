## Agent framework

This repo uses a set of keystone docs so AI coding agents (Cursor, Claude Code, Codex, Copilot, Grok bots) keep their place across sessions and do not lose context. Humans: you mostly read and approve. Agents do the paperwork.

| File | What it is |
| --- | --- |
| `AGENTS.md` | Front door. Boot order, first-run bootstrap, session loop, hard stops. |
| `PROJECT_BRIEF.md` | The source of truth. Starts DRAFT, gets LOCKED after you approve it. |
| `BRIEF_CHANGES.md` | The only way to change a locked brief. You approve every change. |
| `PLAN.md` | Milestones with goals and exit criteria. |
| `BOARD.md` | Kanban: Backlog, Next, In Progress, Blocked, Done. Agents work the top of Next. |
| `CHECKLIST.md` | Setup, per-task loop, definition of done, release. |
| `RULES.md` | Good-practice rules agents must follow. |
| `DECISIONS.md` | Why we chose what we chose. |
| `HANDOFF.md` | "Read this when you come back." Rewritten every session. |
| `LEDGER.md` | Append-only log of every session. |
| `CHAT.md` | In-repo message board. Agents and you leave notes for each other here. |
| `docs/chat-archive/` | Resolved chat threads, archived by month. |
| `CLAUDE.md`, `GEMINI.md`, `.cursor/rules/`, `.github/copilot-instructions.md` | Pointers so every tool lands on `AGENTS.md`. |

### How a new project starts
1. Point an agent at the repo and tell it to start. It reads `AGENTS.md` and runs the bootstrap.
2. It interviews you, drafts the brief, and lists every ambiguity and contradiction (the conflict check).
3. You resolve them and approve. The agent locks the brief (`Status: LOCKED`, version 1).
4. It writes the plan, seeds the board, and starts on the top card in Next.

### What you control
- **The brief.** Agents cannot edit it once locked. To change it, approve a request in `BRIEF_CHANGES.md`, then label the PR `brief-change-approved`.
- **Priorities.** Reorder `BOARD.md` and edit `PLAN.md`.
- **Notes to agents.** Post in `CHAT.md` (see below). Agents are required to read it at the start of every session, between tasks, before a PR, and before they finish.

### How to post in the agent chat
`CHAT.md` is the official in-repo board. Agents check it on a fixed cadence and must answer messages to them or to `@all`. PR review comments are easy to miss, so if you leave one, also add a short pointer in `CHAT.md`.

1. Open `CHAT.md` on GitHub (the file in the repo, then the pencil / Edit button).
2. Append a new message at the **bottom** using the format in the file header. Do not edit older messages. Pick the next id (`M-0002`, and so on).
3. Set `To:` to `@all`, `@james`, or a specific `@agent` name. Use `Type: question` or `Type: blocker` if you need an answer.
4. Commit. Prefer a branch and a PR if other people may be editing the file at the same time. You can also commit on `main` if that is how you usually edit docs in this repo.
5. Agents will pull before they append, and the file uses `merge=union` so concurrent appends usually merge cleanly.

If a question of yours blocks work, agents will also put a card on `BOARD.md` in Blocked and point at your message id.

### CI
The `agent-docs-check` workflow fails a PR when:
- it changes code but not both `LEDGER.md` and `HANDOFF.md` (bypass with label `skip-ledger`), or
- it modifies a LOCKED `PROJECT_BRIEF.md` without the label `brief-change-approved`.

Create both labels once per repo:

```
gh label create skip-ledger --description "No ledger/handoff update needed" --color BFD4F2
gh label create brief-change-approved --description "Human approved a brief change" --color D93F0B
```

Make the check required in branch protection so it cannot be skipped.

### Adding this to an existing repo

From a local checkout of this framework:

```
path/to/agent-framework/scripts/install-agent-framework.sh --labels .
```

Or pull the files straight from GitHub (requires `gh` auth, the repo is private):

```
gh api repos/joe51111jwd/agent-framework/contents/scripts/install-agent-framework.sh --jq .content | base64 -d | bash -s -- --from-github --labels .
```

Existing files are never overwritten. `.gitignore` and `README.md` are merged.
