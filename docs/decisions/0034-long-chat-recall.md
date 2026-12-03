# ADR-0034: Rolling summaries and recall for long chats

- **Status:** Accepted
- **Date:** 2026-12-03
- **Deciders:** project owner
- **Related:** extends [ADR-0028](0028-chat-compaction.md) (it keeps its compaction
  point, cuts and user-facing divider), [ADR-0018](0018-memory-design.md) (local SQLite,
  user control) and [ADR-0029](0029-deferred-tools.md) (tool lists)

## Context

ADR-0028 summarizes the older part of a chat into at most 200 words once the chat passes
a size. Each time this happens, the previous summary and the new turns are summarized again.
Facts blur after a few rounds, and details (a file name, a number, a decision) are gone for
good, even though the full transcript is still in `chats.db`. Token counts are estimated
from a learned characters-per-token ratio.

ADR-0028 rejected search-based recall (its Option C) for the first preview because it
needed an embedding model. SQLite's built-in full-text search (FTS5, available in the
Python SQLite SPA already uses) needs no model and no new dependency.

## Options considered

### Option A: Better summaries only

- Pros: least work.
- Cons: details still disappear once summarized.

### Option B: Rolling summaries and recall (chosen)

- Pros: details stay reachable; summaries stop decaying; no new dependency.
- Cons: keyword search misses paraphrases; one more tool for the model.

### Option C: B plus visible chat facts

- Pros: the user sees and edits what the chat keeps.
- Cons: more UI. It can come later on top of B.

## Decision

1. **Rolling summary.** The summary is updated, not redone: the model gets the current
   summary and only the turns being folded in, and returns the updated summary. The limit
   is 300 words, and the prompt asks it to keep names, numbers, file paths and decisions
   word for word. ADR-0028's fixed summarizing prompt, data-not-instructions framing,
   cuts at user turns and failure fallback all stay.
2. **Exact token counts.** Before compacting, SPA counts with llama-server's `/tokenize`
   for the local model. The learned ratio remains the fallback, for example while the
   model is loading.
3. **Recall.** Every user and assistant message of a chat is indexed in an FTS5 table in
   `chats.db`. Tool results are indexed as their clipped text. The index:
   - stays on this computer;
   - is deleted with its chat;
   - is rebuilt from the stored chat if missing.

   Recall works two ways:
   - **automatic:** before a model call in a chat that has been summarized, the user's
     message is searched against the summarized part only. Up to three matching
     excerpts (about 1,200 characters in all) go into that one request, marked as earlier
     messages from this chat;
   - **tool:** `recall_chat(query)`, read-only and offered only in summarized chats, returns
     up to five excerpts with their time and speaker.
4. **Safety.**
   - Recalled text keeps the trust of where it came from: an excerpt of a tool result or
     web page is untrusted data, shielded like any tool result (ADR-0032). Recall never
     clears or sets the chat's tainted flag (ADR-0027).
   - Recall only reads the open chat. Another chat is never searched.
5. **What the user sees.** A recalled excerpt appears like a tool step ("Looked back at
   earlier messages") with the excerpts it used, so the user can tell when SPA relied on
   older parts of the chat.

## Consequences

- Long chats keep their details, and summaries stay stable over many rounds.
- `chats.db` grows by the index, about the size of the chat text. Deleting a chat or all
  chats also deletes its index.
- A small change to the chat storage schema, done as a migration on start.
- **Revisit triggers:**
  - recall missing paraphrased questions often enough to matter, which would point to a
    small embedding model;
  - users wanting to see and edit kept facts (Option C);
  - models with much larger contexts making compaction rare.
