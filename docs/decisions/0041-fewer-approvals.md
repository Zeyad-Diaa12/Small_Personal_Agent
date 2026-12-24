# ADR-0041: Fewer approvals: Auto asks for payments, deleting and the user's data

- **Status:** Accepted; amended by [ADR-0066](0066-one-approval-per-app-and-asking-the-user.md) (one answer per app) and [ADR-0073](0073-approval-floors-sensitive-files-and-what-spa-keeps.md) (reads outside the allowed folders)
- **Date:** 2026-12-04
- **Deciders:** project owner
- **Related:** amends [ADR-0027](0027-approval-modes.md) (approval modes) and principle 3 of
  [AGENTS.md](../../AGENTS.md); [ADR-0012](0012-permission-approval-policy.md) (policy),
  [ADR-0036](0036-about-you-and-saved-facts.md) (About you and saved facts),
  [ADR-0040](0040-browser-use.md) (browser use)

## Context

The user finds SPA far from autonomous: it stops for approval too often. They want it to ask
only for the very risky things, **payments and deleting**. Everything else should run once
the user has allowed it in Settings, sending email included (2026-12-04).

ADR-0027 lists "the injection guard asks too often" as a revisit trigger. That guard is the
main source of prompts. Once a chat has read text written by someone else, it asks before
anything irreversible, every change outside the allowed folders, and every call that sends
data off the PC, typing into most apps included. Browser use (ADR-0040) reads a web page at
its first step, so under that rule nearly every later step would ask.

The guard exists because a page, an email or a file can hide instructions. The harm it
prevents is SPA sending the user's own data to a stranger. A chat that has only read public
web pages has nothing of the user's to leak. The user chose (2026-12-04) to keep a guard, but
one that **asks only when SPA would send something from the user's PC**.

## Options considered

### Option A: Ask for payments and deleting; ask to send only when the user's data could go with it (chosen)

- Pros: browsing and everyday sending run freely; the case the guard was built for still asks.
- Cons: deciding "could carry the user's data" needs rules (below). A paraphrase of an About
  you value isn't recognised.

### Option B: Keep ADR-0027's guard

- Cons: browsing stops at almost every step; the user rejected this for browsing.

### Option C: No guard (only payments and deleting ask)

- Cons: a hidden instruction in any page could make SPA send the user's files to a stranger
  without anyone seeing. The user did not choose this.

## Decision

Checks run in this order. Items not mentioned keep ADR-0027's rules.

1. **Deny, in both modes:** unchanged (system folders, secrets and browser profiles, SPA's own
   data folder).
2. **Ask every time, "Allow once" only, in both modes:**
   - payments;
   - **deleting** and the other destructive actions: any call whose effective risk is
     `destructive` (deleting or overwriting files, emptying the Recycle Bin, closing an app with
     unsaved work). New for Auto mode.
   - running code, and writing where files run by themselves later: unchanged.
   - **In the browser** (ADR-0040), a click whose target looks like a payment or a deletion:
     - payment: the element's name or its form's submit button matches a payment word ("pay",
       "buy", "place order", "purchase", "subscribe", "donate", "checkout", and the Arabic
       equivalents), or the page has payment fields (`autocomplete="cc-*"`, a known payment
       provider's frame);
     - deletion: the element's name matches a deletion word ("delete", "remove", "erase",
       "trash", "discard", and the Arabic equivalents).
     - The word lists live in one data file. A false alarm only asks once.
3. **Auto mode allows everything else**, with these exceptions:
   - MCP tools whose risk is not set, on a server not marked "Trusted in Auto mode": unchanged.
   - After outside text, memory changes ask: unchanged (ADR-0036). A hidden instruction saved
     to memory would act in every later chat.
   - **Sending after outside text asks only when the user's data could go with it.** A call that
     sends data off the PC (`Tool.sends_off`, typing into an app that isn't local, every
     `browser_open` to an address and `browser_type`) asks when the chat
     has read text written by others **and** one of these holds (asking as described below):
     - the chat has read the user's private data: a file (inside or outside the allowed
       folders), a document or archive, the clipboard, another chat through recall, an app's
       window through computer use, a result from an MCP server the user added (they mostly
       reach the user's own accounts), or a page of one of **the user's sites** in SPA's
       browser (ADR-0040 §2). Tools say so with a new `Tool.private` flag (per call, like
       `sends`). The mark is kept with the chat like the outside-text mark;
     - the call's arguments contain an About you value or a saved fact (ADR-0036): the text,
       compared case-insensitively, for values of 4 characters or more;
     - the call uploads a file (`browser_upload`).

     Even then, these never ask: text the user wrote in this chat (typed exactly as they wrote
     it), clicks, scrolling, and opening a link that is on the current page.

     **One ask per site or app per task (the user's choice, 2026-12-04).** The card shows the
     text and offers "Allow once" or "Allow <site> for this task" (for a page: its registrable
     domain, e.g. `google.com`; for another app: ADR-0027's `typing:<app>` grant, kept). The
     task grant covers typing and opening addresses on that site or in that app only, is never
     saved as "always", and ends with the task. Uploading a file still asks every time.
   - The rules "after outside text, anything irreversible asks" and "after outside text,
     changes outside the allowed folders ask" are **dropped**. Deleting always asks now
     (item 2), so the first is covered; the second protected no data of the user's.
4. **Manual mode:** ADR-0012's rules. The narrowed sending rule in item 3 applies here too, in
   place of ADR-0027's sending and typing notes.
5. **The welcome asks for the mode.** The "You're in charge" step offers Manual and Auto,
   with what each asks for. Manual stays the default until the user picks.

The audit log records which rule asked, or `approved_by: "auto"`, for every action, as before.

## Consequences

- In Auto mode, browsing and typing into apps run without asking, unless the chat has read
  both outside text and the user's own data. Then the first typing into each site or app in a
  task asks once. Sending email from a web mail app the user signed in to always meets that
  case, so it asks once per task.
- Deleting now asks in Auto mode too. Moving files and writing outside the allowed folders no
  longer ask, even after outside text.
- What is still open: a model that paraphrases an About you value ("lives in the capital") is
  not caught by the text match; a public page can still steer what SPA does with public
  information.
- AGENTS.md principle 3 is updated to say this.
- **Revisit triggers:**
  - evaluation shows a page getting the user's data sent despite the rule;
  - the payment or deletion word match misses real buttons, or asks too often.

**Note (2026-12-05): tightened after the branch review.**

- **A site grant names the host, not the registrable domain.** "Allow mail.google.com for this
  task" no longer covers docs.google.com, where anyone can publish a form. A leading `www.` is
  dropped. The password card names the host and says when it is not one of the user's sites.
- **Consent buttons count as sending.** Clicking a button named Allow, Authorize, Grant access
  or Share (and the Arabic words) hands account data to someone. It asks under the same rule as
  typing: only after outside text and the user's data, once per site per task.
- **The user's own words come only from what they typed as instructions.** Folded steps, notes
  and recalled excerpts also ride in user messages; they no longer count, so a file's text that
  was folded into the chat cannot be typed into a page without asking.
- **The list of the user's sites cannot be flooded.** The user's own browsing adds at most 10 new
  sites a minute. Once the list is full (200 sites) every site counts as the user's, so SPA asks
  more, not less.
- **Payment and delete words** gained "submit order", "order now", "book now", "إتمام الشراء",
  "إتمام الطلب", and Arabic words with a joined "and", preposition or article ("وحذف",
  "تأكيد الحذف"). A select option is judged like a button, and accepting a confirm box is judged
  by the box's text when the button has no name.

**Note (2026-12-05): frames.** A field or button inside another site's frame belongs to that
site: the site grant and the card name the frame's host, and the chat counts as private when
the page or any of its frames is one of the user's sites. The "known payment provider's frame"
of item 2 is now checked: a page holding a frame from a provider on the list in
`policy/danger.py` (Stripe, PayPal, Braintree, Adyen, Checkout.com, Square, Klarna, Google
Pay, Paymob, PayTabs, HyperPay, Fawry) is a payment page.

**Note (2026-12-05): one grant per search site.** `web_search`, `fetch_url` and the new
`research` name the site they send to (DuckDuckGo, or the page's host), so after outside text
and the user's data the card offers "this task" for that site instead of asking for every
query. A search made only of the user's own words does not ask.
