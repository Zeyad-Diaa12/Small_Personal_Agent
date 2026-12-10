# ADR-0055: Ask before sending to an address SPA has not seen

- **Status:** Accepted
- **Date:** 2026-12-10
- **Deciders:** maintainer
- **Related:** [harness review](../research/2026-12-10-harness-review.md),
  [ADR-0027](0027-approval-modes.md), [ADR-0041](0041-fewer-approvals.md),
  [ADR-0051](0051-per-tool-approval-overrides.md),
  [ADR-0053](0053-fewer-limits-on-the-model.md)

## Context

Small models make up addresses. Asked to email a person by first name, Qwen3.5-4B sent the
message to an address it invented, without looking and without asking, in every test run, with
the rules before ADR-0053 and after. Auto mode showed no card: it asks before sending only once
a chat has read both text written by others and the user's own data (ADR-0041). The prompt
already says to ask first, and the model did not.

## Options considered

### Option A — ask only when the address came from nowhere
Code checks that an email address or phone number in an outgoing call appears in something real.
- Pros: catches invented addresses whatever the model; ordinary sends stay without a card.
- Cons: cannot tell the right person from another real one.

### Option B — ask before every send
- Pros: also catches the wrong real person, if the user reads the card.
- Cons: brings back the cards ADR-0041 removed.

### Option C — only say so in the prompt
- Pros: no code.
- Cons: the model already ignored "ask first".

## Decision

Option A.

- **Which calls:** any call that sends something off the computer, whatever the tool. Every
  text in its arguments is looked at.
- **What counts as an address:** an email address anywhere in the text; or a phone number that
  is the whole value, written with a `+`, a leading zero or grouped digits.
- **Seen** means it appears in what the user typed in this chat, in About you, saved facts or
  default apps, or in what a successful tool call returned. An address the model put into a call before it had seen
  it anywhere stays unseen, whatever repeats it back: a search, or a file it wrote and then
  read. The model's own words never count, and neither does a tool's description.
- **The first time**, nothing is sent: the model is told to look the address up or ask the user.
  **If it tries again**, the user gets a card naming the address, in both modes. A standing
  "always allow" for the tool does not skip it. Once the user approves, the address counts as
  seen.
- A tool the user set to **Never ask** (ADR-0051) skips this check, as they chose.

## Consequences

- An invented address no longer leaves the computer unnoticed.
- An address planted in a web page or an email counts as seen. The rule against outside text
  (ADR-0041) is still the guard there.
- Recipients given only as a name, handle or channel are not covered.
- A phone number written as bare digits, with no `+`, leading zero or grouping, is not checked:
  it cannot be told from an id.
- An example address inside a message body is checked like any other, so it can cost one
  question.
- An address the model searched for before it had seen it asks once, even if the search found
  it.
- An address that SPA only saw in a picture, or that was lost when an old chat was reopened,
  asks once: the safe direction.
- **Revisit** if the card shows often for addresses the user really meant.
