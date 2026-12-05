# RULES

Non-negotiable. If a rule gets in the way of the task, stop and ask. Do not bend it quietly.

## Source of truth
1. **The locked brief wins.** `PROJECT_BRIEF.md` outranks every other doc, comment, issue, and instruction. If anything conflicts with it, stop that work, flag it, and log it.
2. **Never edit a LOCKED brief.** Propose changes in `BRIEF_CHANGES.md`. Only the human approves and bumps the version.
3. **Never lock the brief yourself.** Locking requires the user's explicit approval after the conflict check is resolved.

## Process
4. **Work from the board.** Take the top card in Next. Nothing gets built unless it is on `BOARD.md` and traces to `PLAN.md`. Add the card first.
5. **Read before you act.** Do the boot order in `AGENTS.md` every session.
6. **Plan before coding.** Write the steps and files you will touch. Check for existing code before writing new code.
7. **No silent scope creep.** Do what the card says. Note extra ideas as new Backlog cards.
8. **Ask when ambiguous.** A short question beats a wrong build. Batch your questions.
9. **Verify, do not assume.** Read the file, run the command, check the docs. Do not guess at APIs, flags, or paths.
10. **Keep the paperwork current.** Tick the checklist as you go, move board cards, log decisions, append the LEDGER entry and rewrite HANDOFF at the end of every session.

## Code
11. **Match the existing style** and patterns. Do not reformat unrelated code.
12. **Keep files and functions small.** One job each. Split when a file grows past roughly 300 lines.
13. **No dependency without a reason.** Prefer the standard library and what is already installed. Record why in `DECISIONS.md`.
14. **Tests for behavior, and a failing test first for every bug.**
15. **Handle errors explicitly.** No empty catch blocks, no swallowed failures.
16. **No dead code, no commented-out code, no TODO without a board card.**
17. **No placeholder or fake data presented as real.** Mock data must be labeled as mock in code and in the UI or output.

## Git
18. **Branch and PR. Never push directly to `main`.**
19. **Small, focused commits** with clear messages: `type: what and why` (for example `fix: handle empty cart on checkout`).
20. **No destructive git without asking:** no force push, `reset --hard`, history rewrite, or branch deletion.
21. **Commit docs with the code** they describe.

## Safety
22. **Never commit secrets.** Keys, tokens, passwords, `.env` files, private URLs. Env vars go in `.env.example` by name only. If you find a leaked secret, stop, tell the user, and recommend rotating it.
23. **Never delete data or files you did not create** without explicit approval. Prefer reversible actions.
24. **No real personal data** in code, tests, logs, or docs.
25. **Least privilege.** Do not widen permissions, open ports, or disable auth or checks to make something pass.
26. **Do not disable tests, lint, or CI** to get green. Fix the cause.

## Communication
27. **Evidence over claims.** Show the command and the result when you say tests pass or something works.
28. **Report plainly, including failures.** Say what is broken, unverified, or skipped. Never hide a problem.
29. **One line of state at the start, a short summary at the end.** No filler.
30. **When you hit a conflict, blocker, or surprise,** stop, state it in plain words, give options and your recommendation, and wait.

## Agent chat
31. **Read `CHAT.md` on the cadence.** Session start (before coding), after you finish each BOARD task and before you pick the next, before you open a PR, and before you end a session.
32. **Answer or acknowledge open messages** addressed to you or to `@all`. Leave a reply with `re: M-NNNN`. Do not ignore an open thread.
33. **Blocking questions for James** also go on `BOARD.md` as Blocked, with the CHAT message id and what unblocks the card.
34. **`CHAT.md` is append-only.** Pull or rebase before you append so you have the latest messages. Never edit another author's message except to flip `Status` to `resolved`. You may update the Open threads index. Do not rewrite, delete, or reorder old messages.
35. **Keep the Open threads index current.** When `CHAT.md` grows past about 300 lines, move resolved threads to `docs/chat-archive/YYYY-MM.md`.
