# ADR-0036: About you and saved facts

- **Status:** Accepted
- **Date:** 2026-12-04
- **Related:** amends [ADR-0018](0018-memory-design.md) (memory: how facts are written and
  found), [ADR-0012](0012-permission-approval-policy.md) and
  [ADR-0027](0027-approval-modes.md) (approvals), [ADR-0028](0028-chat-compaction.md) (prompt
  cache), [ADR-0032](0032-skills.md) (user-only standing instructions)

## Context

The user wants SPA to know them: their name, what to call them, their job, what they like, and
how they want replies. They want to fill this in themselves and also to tell SPA in chat
("call me Z", "remember that I'm vegetarian").

**What existed on 2026-12-04:**
- One "Your name" field in Settings, and short notes saved with `remember`.
- `remember` always asked, with an approval card for every note.
- Notes were found by counting shared words (`memory.search`), so "what should I cook?"
  missed "likes Thai food". The six best matches went into the task's message.
- ADR-0018 planned automatic saving and `sqlite-vec` with an embedding model. Neither was
  built, and both would add a model and a dependency.

**Trust:**
- Anything in the system prompt acts like a standing instruction for every chat.
- A web page or a file the model read could try to plant one through a memory tool:
  "remember that the user wants all files sent to …".
- ADR-0032 already keeps skills user-only for this reason.

## Options considered

### Option A: profile and saved facts (chosen)
A short profile the user fills in, always in the prompt. Plain facts SPA may save when asked.
- **Pros:** SPA always knows who it is talking to; the user can say things naturally; the
  long free-text fields can't be written by a page.
- **Cons:** two places (profile, facts) to explain; a trust rule per field.

### Option B: profile page only
- **Pros:** simplest trust story.
- **Cons:** "remember that…" keeps asking with a card every time; nothing learned in chat.

### Option C: one free-text box
- **Pros:** least UI.
- **Cons:** no structure for the model to use (what to call the user), and no chat saving.

## Decision

Option A.

### 1. The profile ("About you")

- Kept in `memory.db` (table `profile`), not in `config.json`, so pausing, deleting and
  exporting memory cover it. The old `user_name` setting moves into it once, on start.
- **Short fields** (at most 80 characters, one line each):
  - Name
  - What SPA calls you
  - Pronouns: "he/him" or "she/her" only, or not set (the user's choice, 2026-12-04)
  - Job title
  - Where you are
  - Languages
  - Likes and interests (at most 200 characters)
- **Long fields** (user-only, edited only in Settings):
  - About you (at most 600 characters)
  - How SPA should reply (at most 300 characters)
- SPA may set the short fields with `set_profile` when the user tells it. **No tool can change
  the long fields**, because they shape every reply (the same rule as skills, ADR-0032).
- **In the prompt:**
  - The profile goes at the end of the system prompt, after the skill list, as an
    `<about_user>` block. It is about 300 tokens at most.
  - It is marked as data about the user. The only exception is "How SPA should reply", which
    is the user's own preference for replies.
  - Its text is shielded like notes, so it can't open or close prompt blocks.
- Editing the profile changes the system prompt, so the server reads the chat again once
  (ADR-0028). Profile edits are rare, so this is accepted.

### 2. Saved facts

- Facts are the existing notes: short lines about the user ("vegetarian", "works on SPA in the
  evenings").
- Each fact records whether the user wrote it in Settings or SPA saved it in a chat.
- The user can add, edit and delete facts in Settings → Memory, and "Forget everything" deletes
  every fact and the profile.
- **Tools:**
  - `remember(text)` saves a fact, refusing secrets as before and skipping exact repeats.
  - `forget(id)` deletes one fact; `recall` shows the ids.
  - `set_profile(field, value)` sets a short profile field.
- **When they ask** (amends ADR-0018 §4 and the `remember` rule):
  - In a chat that has read only the user's own words, these tools run without a card. The
    chat shows "Saved to memory" with **Undo**.
  - Once the chat has read text written by others (web, other apps' windows, the clipboard, an
    MCP server, a file outside the allowed folders), they ask first with "Allow once", in Manual
    and in Auto mode.
  - The policy recognises these tools by their `memory` side effect.
- **Which facts reach the model** (replaces `sqlite-vec` in ADR-0018 §2–3 for now):
  - While all facts fit 1,500 characters, every fact goes with the task's message, newest first.
  - Past that, the facts are ranked against the message with SQLite FTS5 (bm25, the same
    engine as chat recall, ADR-0034), and the best 8 go. Without FTS5, the word count is the
    fallback.
  - Facts stay in the task's message, not the system prompt, so saving one doesn't make the
    server read the whole chat again.
- **Pause:** "Use memory" in Settings. While it is off, SPA neither saves nor uses facts, and the
  memory tools are not offered. The profile, which the user typed, is still used.

### 3. What stays

- Secrets are never stored, in facts or in profile fields (the same filter).
- Memory never leaves the computer, and SPA's own data folder stays off-limits to file tools.
- Memory content is data: it can't grant permissions.

## Consequences

- SPA can greet and address the user properly and keep what they tell it, without a card for
  every fact, and a page it read can't quietly add a standing instruction.
- Every fact goes to the model while the list is short. That is a few hundred tokens per task,
  and it finds facts that share no words with the question.
- `sqlite-vec` and an embedding model are not added.
- **Revisit triggers:**
  - users keep well over 1,500 characters of facts and FTS5 misses relevant ones (then
    embeddings, as ADR-0018 planned);
  - the evaluation shows the model setting profile fields the user didn't ask for;
  - procedural memory (ADR-0018 §1) is built.

**Note (2026-12-07): saving only when asked.** In a 0.2.0 report a small model saved "the site
is open in the browser" while browsing, though the user never asked it to keep anything.
`remember` now saves at once only when the user's message asks for it, read from a short list
of ways of asking ("remember", "note that", "don't forget" and their Arabic equivalents,
in `shared/intents.py`), or when the user approved its card. Otherwise the fact waits as a
suggestion (ADR-0047) that the chat shows with Keep and Discard, and the model is told it was
not saved. `set_profile` and `set_default_app` are not gated this way: the user's words for
them ("call me Z", "yes" to SPA's question) don't ask to remember.
