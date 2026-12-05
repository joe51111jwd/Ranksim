# Copilot instructions

Read `AGENTS.md` first and follow it. It defines the boot order, the board, the session loop, and the hard stops.

Critical rules:
- `PROJECT_BRIEF.md` is the source of truth. If it says `Status: LOCKED`, never edit it. Use `BRIEF_CHANGES.md`. If anything conflicts with it, stop and flag it.
- Work only from `BOARD.md`. Add a card before doing anything not on it.
- Branch and PR. No pushes to `main`. No force push or `reset --hard`. Never commit secrets.
- Show evidence (test output) before claiming done.
- Read `CHAT.md` on the cadence: session start (before coding), after each BOARD task, before a PR, and before ending a session. Answer or acknowledge open messages to you or `@all`.
- End every session: check `CHAT.md` and answer messages to you or `@all`, append `LEDGER.md`, rewrite `HANDOFF.md` (include open chat threads), update `BOARD.md` and `CHECKLIST.md`.
