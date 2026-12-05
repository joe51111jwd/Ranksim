# CHECKLIST

Tick boxes as you finish each item, in the same commit as the work. Do not tick what you did not verify.

**Rules for this file**
- Add task-specific checklists under "Task checklists" for every board card. Give each item an ID (for example `C-012`) so board cards can link to it.
- Never claim a task or the project is done with unticked boxes unless each one has a written reason next to it (for example `- [ ] N/A: no database in this project`).
- If an item is not applicable, say why. Do not silently delete items.

## 0. Session cadence
Do these every session, not once.

**Session start (before any coding)**
- [ ] Read `CHAT.md`. Review the Open threads index.
- [ ] Answer or acknowledge every open message to you or to `@all` (append a reply with `re: M-NNNN`).
- [ ] If a question for James blocks work, put or update a card on `BOARD.md` in Blocked, with the message id.

**Between tasks (after finishing a BOARD card, before picking the next)**
- [ ] Re-read `CHAT.md` for new messages.
- [ ] Answer or acknowledge anything new to you or `@all`.
- [ ] Update the Open threads index if status changed.

**Before opening a PR**
- [ ] Re-read `CHAT.md` and answer or acknowledge open messages to you or `@all`.

**End of session**
- [ ] Re-read `CHAT.md`. Answer remaining open messages to you or `@all`.
- [ ] Update the Open threads index.
- [ ] Archive resolved threads if `CHAT.md` is over about 300 lines (`docs/chat-archive/YYYY-MM.md`).
- [ ] Point to open threads in `HANDOFF.md`.

## 1. Project setup
Done once, early. Fill what applies.

**Repo hygiene**
- [ ] Brief is `Status: LOCKED` with conflict check resolved
- [ ] `PLAN.md` and `BOARD.md` seeded from the brief
- [ ] `main` is protected: PR required, CI must pass
- [ ] Labels exist: `skip-ledger`, `brief-change-approved`
- [ ] `.gitignore` covers deps, build output, env files, OS and editor junk
- [ ] `.env.example` lists every env var by name with no real values
- [ ] `README.md` explains what it is, how to install, run, test, deploy
- [ ] `LICENSE` chosen (or marked private)

**Tooling**
- [ ] Package manager and runtime version pinned (`.nvmrc`, `.python-version`, lockfile committed)
- [ ] Linter and formatter configured, with one command to run both
- [ ] Test runner configured, with at least one passing test
- [ ] Type checking on, if the language supports it
- [ ] CI runs lint, tests, and build on every PR
- [ ] `agent-docs-check` workflow is passing
- [ ] Secrets live in the host's secret store, not in the repo
- [ ] `HANDOFF.md` key facts filled in (commands, env var names, URLs)

## 2. Per-task loop
Copy this under "Task checklists" for each board card, or follow it in your head and tick the card's items.

- [ ] **Understand:** card is in In Progress, traces to a milestone and the brief, acceptance criteria are clear. Ask if not.
- [ ] **Plan:** write the steps and files you will touch (in the card's checklist or the PR description). Check for existing code to reuse.
- [ ] **Branch:** work on a branch, not `main`.
- [ ] **Implement:** smallest change that meets the criteria. Match existing style. No unrelated edits.
- [ ] **Test:** add or update tests (bug fix means a test that failed first). Run tests, lint, type check. Keep the output.
- [ ] **Review your diff:** read `git diff` as a reviewer. Remove debug code, stray files, secrets.
- [ ] **Docs:** update README, `.env.example`, `HANDOFF.md`, `DECISIONS.md` where affected.
- [ ] **Chat:** re-read `CHAT.md` before you pick the next card or open a PR. Answer messages to you or `@all`.
- [ ] **Board:** move the card, add follow-up cards.
- [ ] **Ledger:** append the entry.
- [ ] **Commit and PR** with a clear message and the PR template filled in.

## 3. Definition of done
Before you say "done", "finished", or "complete", all of these are true:

- [ ] Every acceptance criterion on the card is met, and you checked each one
- [ ] The work matches `PROJECT_BRIEF.md` (no conflicts, no scope creep)
- [ ] Tests pass, lint passes, build passes. Evidence (command and output summary) is in the PR or LEDGER
- [ ] New behavior has tests, including at least one failure or edge case
- [ ] You ran it for real (not only unit tests) where that is possible, and saw it work
- [ ] No placeholder, mock, or fake data is presented as real
- [ ] No secrets, debug logs, commented-out code, or stray TODOs without a card
- [ ] Docs match the code: README, `.env.example`, `HANDOFF.md`
- [ ] `BOARD.md` and this checklist are up to date
- [ ] `CHAT.md` checked; open messages to you or `@all` answered or acknowledged; Open threads index current
- [ ] `LEDGER.md` entry appended, `HANDOFF.md` rewritten (including open chat threads)
- [ ] All boxes above are ticked, or each unticked one has a written reason

## 4. Pre-merge and release
- [ ] CI is green, including `agent-docs-check`
- [ ] `CHAT.md` checked and messages to you or `@all` answered or acknowledged
- [ ] PR description says what, why, how it was tested, and links the board card
- [ ] No unresolved review comments
- [ ] Brief unchanged, or the change was approved (label `brief-change-approved`)
- [ ] Migrations reviewed and reversible, or rollback plan written
- [ ] New env vars set in every environment, names added to `.env.example` and `HANDOFF.md`
- [ ] Version bumped and changelog updated, if the project has them
- [ ] Deployed to staging or preview and smoke tested
- [ ] Production deploy done, smoke tested, monitoring checked
- [ ] Milestone exit criteria in `PLAN.md` checked off
- [ ] Rollback steps known and written in `HANDOFF.md`

## 5. Task checklists
<!-- Agents: add one subsection per board card here. Format:

### T-001: card title (milestone M1)
- [ ] C-001 first concrete step
- [ ] C-002 second concrete step
-->
