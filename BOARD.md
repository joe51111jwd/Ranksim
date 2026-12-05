# BOARD

Kanban board. The work queue for every agent.

**Card format (one line each)**

`- T-NNN | P0-P3 | owner | CHECKLIST ref | title (milestone)`

- **ID:** `T-NNN`, never reused.
- **Priority:** P0 drop everything, P1 must have for the milestone, P2 should have, P3 nice to have.
- **Owner:** agent or person name, or `unassigned`.
- **CHECKLIST ref:** the task checklist in `CHECKLIST.md` (for example `CHECKLIST.md#t-001`) or item IDs (`C-001..C-004`).
- **Milestone:** the `PLAN.md` milestone it belongs to (`M1`).

**Rules**
1. Take the **top card in Next**. Move it to In Progress and set yourself as owner before you start.
2. Never work on something that is not on the board. Add a card (and a checklist item) first.
3. Every card must trace to a milestone in `PLAN.md`. If it cannot, it is scope creep: park it in Backlog and tell the user.
4. Blocked cards get a reason and what unblocks them on an indented line below. If the blocker is a question for James in `CHAT.md`, include the message id.
5. Done cards get the commit or PR reference. Do not move a card to Done until the definition of done in `CHECKLIST.md` is met.
6. Keep Next ordered by priority, then by dependency. Limit Next to about 5 cards and In Progress to one per agent.
7. Never delete cards. Done cards stay, so the history survives. Archive to `LEDGER.md` if the list gets long.

## Backlog
<!-- Ideas and later work. Not yet committed. -->
- T-005 | P3 | unassigned | CHECKLIST.md#t-005 | Example backlog card, delete when real cards exist (M2)

## Next
<!-- Ready to start, ordered. Top card is picked first. -->
- T-001 | P1 | unassigned | CHECKLIST.md#t-001 | Complete project setup checklist (M0)
- T-002 | P1 | unassigned | CHECKLIST.md#t-002 | <!-- FILL: first feature card --> (M1)

## In Progress
<!-- One card per agent. -->

## Blocked
<!-- Format:
- T-0NN | P1 | owner | ref | title (M1)
  - Blocked by: reason. Unblocks when: condition.
-->

## Done
<!-- Format:
- T-0NN | P1 | owner | ref | title (M1) | PR #12 or commit abc1234, YYYY-MM-DD
-->
