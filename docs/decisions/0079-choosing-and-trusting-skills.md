# ADR-0079: Choosing and trusting skills

- **Status:** Accepted
- **Date:** 2026-12-24
- **Deciders:** project owner
- **Related:** amends [ADR-0032](0032-skills.md) (skills) and [ADR-0048](0048-skill-drafting-and-patching.md) (drafts and quality
  numbers); [ADR-0041](0041-fewer-approvals.md) (outside text);
  [ADR-0075](0075-one-end-for-every-task.md) (how a task ends)

## Context

A small model has to notice by itself that one line in a list of skills fits the request, and then load that skill. It often does not.
The list also stops after 30 skills or 6,000 characters without a word to the user, so a skill further down can never be chosen.

A skill's text is the one text from a tool that the model follows like the user's own words. That is right for a skill the user wrote. A
skill imported from the internet was written by someone else, and today SPA treats both the same.

Skills written for other agents carry more fields than SPA reads: `metadata`, `compatibility` and `allowed-tools`.

## Options considered

### Option A: sort the list for each message, best match first
- Pros: no extra text.
- Cons: the list is part of the system prompt. A changed order makes the local model read the whole chat again for every message.

### Option B: compare meanings with an embedding model
- Pros: finds matches without a word in common.
- Cons: one more model to download and keep in memory.

### Option C: code scores the words and adds a note to the message (chosen)
- Pros: fast, on the device, easy to test, and the prompt before it stays the same.
- Cons: a message that shares no word with the skill is not matched. Triggers written by the author help.

## Decision

1. **Code picks the skill.** It compares the message with the name, the triggers and the description of every skill that is turned on, in
   English and Arabic, and adds a note with the best one or two to the message. With no clear match there is no note. The model still decides.
2. **The list keeps its order.** A skill that does not fit in the list can still be found by the note or by typing `/name`. Settings says which
   skills are not in the list, and why.
3. **More of the format is read:** `metadata` with `triggers`, `compatibility`, and `allowed-tools`. SPA still reads this without a YAML
   library and never needs these fields.
4. **`allowed-tools` can only take tools away.** While such a skill is in use, SPA offers and runs only the named tools and its own helpers (ask
   the user, read more, use a skill, read a skill's file). Common names from other agents are translated. Unknown names are ignored, and Settings
   and the model are told. The list never replaces an approval.
5. **An imported skill is outside text until the user trusts it.** Until then the model sees only its name, and loading it counts as having read
   text from outside, with the questions that follow from that. Its scripts always ask, as before.
6. **Trust belongs to the exact files.** The user gives it in Settings after seeing them. A change made in SPA by the user keeps it. Any other change
   ends it. The mark is kept in SPA's settings, not in the skill's folder.
7. **Quality numbers use how tasks really end:** a finished task counts for the skill, a failed one against it. A task the user stopped,
   or one that ended with a question, does not count.

## Consequences

- The right skill is suggested without the model having to look for it.
- Scoring words has limits. We measure it with 60 skills, 40 messages that need one and 20 that need none: at least 90% right, and no
  suggestion where none is needed.
- Skills imported before this change are not trusted until the user looks at them once.
- **Revisit when** SPA has an embedding model for another reason.

**Note (2026-12-24, from review):**

- **A tool outside `allowed-tools` is refused when it is called. The list of tools sent to the model
  stays the same.** A changed list would make the local model read the whole chat again, the cost that
  ruled out Option A. So "offers" in decision 4 means that the tool search neither finds nor loads
  such a tool, and a call to it is refused before any approval or card.
- **An unchecked skill is matched by its name only.** Its description and triggers are its author's
  words, and they would choose when the skill is suggested.
- **A learned reflex ([ADR-0061](0061-approved-local-routines-and-reflex.md)) belongs to the files it was
  learned from.** It is used only while the skill has those files and every step is within
  `allowed-tools`. After a change the message goes to the model, and three clean runs teach the reflex
  again. A reflex saved before this change takes the skill's present files.
