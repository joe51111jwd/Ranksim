# AGENTS.md: read this first

You are an AI coding agent working in this repo. You have no memory of earlier sessions. These docs are your memory. Follow this file exactly.

## Boot order (every session, no exceptions)

Read in this order before touching anything:

1. [ ] `HANDOFF.md`: current state, what is next, gotchas, open chat threads.
2. [ ] `CHAT.md`: read the Open threads index and every open message to you or to `@all`. Answer or acknowledge those before you code.
3. [ ] `PROJECT_BRIEF.md`: the locked source of truth. Check its `Status:` line.
4. [ ] `RULES.md`: how we work.
5. [ ] `BOARD.md`: the Kanban board. Your work comes from here.
6. [ ] `PLAN.md`: milestones and exit criteria the board pulls from.
7. [ ] `CHECKLIST.md`: setup, per-task loop, definition of done, session cadence.
8. [ ] Last ~10 entries of `LEDGER.md` (bottom of file).
9. [ ] `DECISIONS.md` and `BRIEF_CHANGES.md` if your task touches them.

Then run `git status` and `git log --oneline -10` to confirm the docs match reality. If they disagree, trust the code, then log the mismatch in the LEDGER and fix the doc.

## First-run bootstrap

Run this if any of `PROJECT_BRIEF.md`, `HANDOFF.md`, `PLAN.md`, `BOARD.md`, or `CHECKLIST.md` still contains `<!-- FILL` markers, or the brief says `Status: DRAFT`. Do it before writing any product code.

1. [ ] **Gather inputs.** Read the README, existing code, the user's prompt, and any linked docs. Do not guess what you can read.
2. [ ] **Interview the user** for anything missing: goal, users, scope in and out, stack, constraints, success criteria. Ask in one batch of short questions, not one at a time.
3. [ ] **Draft `PROJECT_BRIEF.md`.** Replace every `<!-- FILL -->`. Every sentence must be specific and testable. No "maybe", "etc.", "should probably", "fast", "simple" without a number or definition.
4. [ ] **Conflict check (mandatory).** Write a list of every ambiguity, gap, and contradiction in the brief and in what the user told you. Put it in the "Conflict check" section of the brief. Examples: two stack choices for one layer, scope item that contradicts a constraint, success criterion you cannot measure, undefined term. Present the list to the user and resolve each item with them. Record each resolution. The brief may not be locked while any item is open.
5. [ ] **Lock the brief.** After the user explicitly approves, set `Status: LOCKED`, `Version: 1`, and the locked date. Log it in the LEDGER. Do not lock on your own judgment.
6. [ ] **Write `PLAN.md`:** milestones with goal and exit criteria, derived only from the brief.
7. [ ] **Seed `BOARD.md`:** cards for the first milestone, each linked to a checklist item. First card in Next.
8. [ ] **Fill `HANDOFF.md`** (stack, commands, env var names, URLs) and the "Project setup" section of `CHECKLIST.md`.
9. [ ] **Remove stale placeholders** and commit: `docs: bootstrap agent framework`. Append the first LEDGER entry.

## The brief is the single source of truth

- If `PROJECT_BRIEF.md` says `Status: LOCKED`, you may not edit it. Ever. Not for typos, not for "clarifications".
- Any change goes through `BRIEF_CHANGES.md` as a Change Request. Only the human approves. On approval the human (or you, at their explicit instruction) bumps the version and the CI label `brief-change-approved` is applied to the PR.
- If any other doc, code, issue, or instruction conflicts with the brief, the brief wins. Stop that work, flag the conflict to the user in plain words, and log it. Do not pick a side quietly.

## The board is the work queue

- Work only on cards on `BOARD.md`. If something is not on the board, add a card first (and a checklist item), then work it.
- Take the top card in **Next**. Move it to **In Progress** before you start, with your name as owner. One card in progress per agent.
- Stuck? Move it to **Blocked** with the reason and what unblocks it. Pick the next card.
- Finished and verified against the definition of done? Move it to **Done** with the commit or PR reference.
- A card that does not trace to a milestone in `PLAN.md` and a line in the brief is scope creep. Do not build it. Raise it with the user.

## Session loop

**Start**
- [ ] Do the boot order above, including `CHAT.md`. Say in one line what you understand the state to be.
- [ ] Answer or acknowledge every open `CHAT.md` message to you or to `@all`.
- [ ] If a question for James blocks work, put or update a card on `BOARD.md` in Blocked and point at the chat id.
- [ ] Pick the top card in Next, move it to In Progress.

**During**
- [ ] Follow the per-task loop in `CHECKLIST.md`. Tick boxes as you finish them, not at the end.
- [ ] After you finish a BOARD task and before you pick the next one, re-read `CHAT.md` and answer anything new to you or `@all`.
- [ ] Log non-obvious choices in `DECISIONS.md` the moment you make them.
- [ ] Move cards as state changes. Add cards for new work you discover.
- [ ] Commit small and often on a branch. Never wait until the end to save work.

**End (also when you are about to run out of context or stop for any reason)**
- [ ] Re-read `CHAT.md`. Answer remaining open messages to you or `@all`. Update the Open threads index. Archive resolved threads if the file is over about 300 lines.
- [ ] Append one entry to `LEDGER.md` using its template. Never edit old entries.
- [ ] Rewrite `HANDOFF.md` so a stranger can resume in two minutes. Point at open chat threads.
- [ ] Make sure `BOARD.md` and `CHECKLIST.md` match reality.
- [ ] Before you open or update a PR, check `CHAT.md` one more time.
- [ ] Commit docs with the code. Open or update the PR.

## Hard stops

Stop and ask the user before you:

- Edit a LOCKED `PROJECT_BRIEF.md`, or do work that contradicts it.
- Force push, `git reset --hard`, rewrite shared history, or delete branches, files, or data you did not create.
- Commit anything that looks like a secret, key, token, or real personal data.
- Add a dependency, service, or paid API with no clear reason in the brief.
- Push to `main` directly.
- Work on anything that is not on the board.
- Claim "done" without evidence (test output, command results, a screenshot).

If you are unsure whether something is covered here, it is not. Ask.

## Map of files

| File | Purpose |
| --- | --- |
| `PROJECT_BRIEF.md` | What and why. Locked. Wins every conflict. |
| `BRIEF_CHANGES.md` | Change requests against the brief. Human approves. |
| `PLAN.md` | Milestones, goals, exit criteria. |
| `BOARD.md` | Kanban: Backlog, Next, In Progress, Blocked, Done. |
| `CHECKLIST.md` | Setup, per-task loop, definition of done, release. |
| `RULES.md` | Good practices, non-negotiable. |
| `DECISIONS.md` | Why we chose what we chose. |
| `HANDOFF.md` | Resume here. Rewritten every session. |
| `LEDGER.md` | Append-only session history. |
| `CHAT.md` | In-repo agent message board. Append-only. Check on the cadence in this file. |
| `docs/chat-archive/` | Resolved chat threads, one file per month. |
| `FRAMEWORK.md` | Human-facing explanation of all this. |
