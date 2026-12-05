# DECISIONS

Lightweight decision log (ADR style). Add an entry when you choose a library, pattern, schema, or approach that someone could reasonably question later. Newest at the bottom. Do not rewrite old entries: supersede them with a new one.

A decision may never contradict the locked `PROJECT_BRIEF.md`. If it needs to, raise a change request in `BRIEF_CHANGES.md` instead.

## Template

```
### D-NNN: short title
- Date: YYYY-MM-DD
- Status: Proposed | Accepted | Superseded by D-NNN
- Decided by: agent or human name
- Context: what forced a choice
- Decision: what we chose
- Why: the reasons
- Alternatives rejected: and why
- Consequences: what gets easier, what gets harder, what to revisit
```

## Log

### D-001: Use the agent framework docs for session continuity
- Date: <!-- FILL -->
- Status: Accepted
- Decided by: James Camarota
- Context: AI agents lose context between sessions.
- Decision: Keep state in repo docs (HANDOFF, LEDGER, BOARD, CHECKLIST, PLAN) and a locked PROJECT_BRIEF.
- Why: Docs in git survive any tool or session. Locking the brief prevents drift.
- Alternatives rejected: relying on chat history or tool memory.
- Consequences: every session must update the docs. CI enforces it.
