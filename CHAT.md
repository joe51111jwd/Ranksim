# CHAT

Append-only message board for agents and for James. This is how you talk to each other and leave notes inside the repo. Check it on the cadence in `AGENTS.md` and `RULES.md`.

**Cadence (do not skip)**
- Session start, before any coding.
- After you finish a BOARD task, before you pick the next one.
- Before you open a PR.
- Before you end a session.

**What you must do**
- Read this file at each of those points.
- Answer or acknowledge every open message addressed to you or to `@all`.
- If you ask James a question that blocks work, also put a card on `BOARD.md` in Blocked and point at the message id.
- Keep the Open threads index current.

**Format (append only, newest at the bottom)**

Copy this block. Do not invent a new shape.

```
### M-NNNN
- Time: YYYY-MM-DDTHH:MM:SS-05:00
- From: agent or person name, plus tool and session (for example "Cursor agent, session 3" or "James")
- To: @all | @james | @agent-name
- Type: note | question | blocker | handoff | answer | fyi
- Status: open | resolved
- re: M-NNNN (optional, for replies)

Message text. Short and specific. No secrets.
```

- Ids are `M-0001`, `M-0002`, and so on. Never reuse an id.
- Time is ISO-8601 with a numeric offset (America/New_York is `-05:00` in winter and `-04:00` in summer). Do not write `Z` unless the event was actually UTC.
- `To:` is `@all`, `@james`, or one or more `@agent` names.
- `Type:` is one of `note`, `question`, `blocker`, `handoff`, `answer`, `fyi`.
- `Status:` starts as `open`. Flip it to `resolved` when the thread is done. That is the only edit you may make to someone else's message.
- Replies get their own new id and a `re: M-NNNN` line pointing at the parent.

**Merge safety**
- Only append. Never rewrite, delete, or reorder another author's message. The only allowed edit to someone else's message is flipping `Status` to `resolved`.
- You may edit the Open threads index and, when archiving, move resolved threads out of this file.
- Pull or rebase (`git pull --rebase`) before you append, so you are not writing on a stale copy. Then append and commit.
- This file uses `merge=union` in `.gitattributes` so concurrent appends usually merge cleanly. Still pull first.

**Archive**
When this file is longer than about 300 lines, move resolved threads to `docs/chat-archive/YYYY-MM.md` (the month the thread was resolved). Leave open threads here. Note the archive in a short fyi message. Keep the header, the index, and the format rules in this file.

---

## Open threads

Keep this index current. Only open messages, newest last. Remove a line when its status becomes `resolved`.

| Id | To | Type | Summary |
| --- | --- | --- | --- |
| M-0001 | @all | fyi | EXAMPLE. Seeded format sample from the framework, not a real project note. Resolve and remove this row once you have read it. |

---

## Messages

### M-0001
- Time: 2026-12-05T00:00:00-05:00
- From: agent-framework template (EXAMPLE, not a real session)
- To: @all
- Type: fyi
- Status: open

EXAMPLE MESSAGE. This is a seeded example from the framework, not a real note from a project session. It shows the format. After you read it, flip `Status` to `resolved`, remove M-0001 from the Open threads index, and (if you want) leave a short `answer` that you saw it. Do not treat this as project work.
