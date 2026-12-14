# ADR-0066: One approval per app, asking the user, and computer use that notices when nothing happened

- **Status:** Accepted
- **Date:** 2026-12-12
- **Deciders:** maintainer
- **Related:** ADR-0011, ADR-0017, ADR-0051, ADR-0054, ADR-0055, ADR-0056, ADR-0063
- **Amended by:** [ADR-0069](0069-windows-as-data-and-filling-forms.md) (the automatic screenshot is
  only for windows with few readable controls; typing without a field needs the cursor confirmed)
- **Amendments:** ADR-0012 and ADR-0026 (what a task grant covers), ADR-0027 (the `typing:` grant,
  the one-time question), ADR-0035 (labels, numbers and reports), ADR-0041 (one answer per app),
  ADR-0053 (an app the user did not name)

## Context

A task that had to work in an app's window got stuck for its whole run (reported 2026-12-12). The
audit log shows six general faults, none of them about that app:

1. **A silent wrong press.** The model gave a label that was not on the screen and the number of
   something else. SPA pressed the number and did not say so, again and again.
2. **Text typed nowhere, reported as typed.** `type_text` without a field went to the window. The
   driver said "not verified", nothing changed, and the model told the user the text was in.
3. **A dialog nobody noticed.** It opened inside the page of a web-based app, so SPA went on
   looking for the controls behind it. No screenshot was taken, though the model can see.
4. **No way to ask.** The prompt told the model to ask. It wrote "I need to ask the user" eight
   times and still acted, because every tool does something and none of them asks. Told that the
   user had not named the app, it made the same call again, which then went ahead.
5. **A guessed window.** `launch_app` did not say which window it opened.
6. **A card for every click.** SPA typed without naming the window, so the policy could not tell
   the app and offered only "Allow once". Grants covered one tool, so clicking and typing asked
   separately. A user who answers thirty cards stops reading them, which is not safer.

## Options considered

1. **Tell users to switch to Auto mode.** No new code, but it gives up approval everywhere to fix
   it in one place.
2. **A larger prompt.** Cheap. The model already ignored the rule that was there.
3. **Let code settle what a call means before the policy sees it, grant per app, and give the
   model a tool that asks.** More code in the driver. Each part can be tested without a model.

## Decision

Option 3.

### One answer for an app

- Before the policy check, SPA fills in the window, the control and the app a call means, from what
  it last read. The app is the program Windows reports, never a name from the model or the page.
- The first card asks to **let SPA work in that app for this task**. "Allow for this task" is its
  main button. The grant (`app:<program>`) covers clicking, typing, keys, scrolling, dragging and
  menus in that app until the task ends. There is still no "always" (ADR-0026). A no covers the
  whole app too.
- Some presses finish something, and ask each time even with that grant:

  | Kind | When |
  | --- | --- |
  | Send | A control or menu item named send, post, publish, submit, share or transfer (English and Arabic); Enter, except in a search or address field; a line break typed into a field that is not a document. Not for apps that keep text on this computer. |
  | Delete | A control named delete, remove and similar; the Delete key outside a known field. Also in Auto mode. |
  | Pay | A control named pay, buy, place order and similar. In every mode. |
  | Unknown | A point of a screenshot, or Alt with a letter, because SPA cannot tell what it presses. Not for apps that keep text on this computer. |

- Before a press that sends, SPA points the model once to fields that are still empty. The card
  for it lists what the window's fields hold, with "(empty)" where nothing is.
- Names match whole words, on controls that act or have short names, so a list row that mentions
  "send" does not ask. A false alarm asks once more; a miss would send without asking.
- The grant also answers the question of ADR-0041 about typing into an app that can send after
  outside text was read: the card says so when that applies.
- Code hosts, protected windows, unseen addresses and watch runs keep their rules. So does
  `run_steps`, which may act in several places: it keeps its own card and its `typing:` grant.

### Pressing and typing what was meant

- A label nothing has, next to the number of a control with an unrelated name, presses nothing.
  The error names what the number is and what is there. A number alone, or beside a control with
  no name or a similar one, works as before.
- Text needs a field. Without one SPA uses the field used last, else the only one; with several it
  lists them. A whole web page is not a field, nor is a button. The label of a group means the
  field in it.
- Text the driver could not verify and the window does not show is checked again, typed once more
  with the window in front when the user allows that, and otherwise reported as **not** typed. A
  field that never shows its text to Windows is not typed into twice: the result says SPA could
  not check it.
- A dialog inside a page is named first in the window's read, with its fields and buttons.
- A call classified as a submission and any text containing a line break get a single attempt.
  An unchanged field can also mean that a message went out and the app cleared the field.
- When an action changes nothing and the model can see, SPA can add one screenshot until something
  changes. Automatic capture checks a fresh, unfiltered tree and the response for the same window.
  Password flags from either the text or structured elements suppress the image. Incomplete reads
  also suppress it. Screenshots are never stored (ADR-0030).
- `launch_app` waits up to five seconds and returns the window's ids. It does not return the title,
  which the app writes.

### Asking

- `ask_user(question, choices)` ends the task with the question as SPA's answer. The choices are
  buttons in the chat and the HUD; any other answer can be typed. The task counts as *asked*: no
  celebration, no outcome check, no reflection.
- **Amendment 2026-12-13.** The model can request answer buttons only for values supported
  by the user's words, saved information supplied for this task, or exact installed app names
  returned by app discovery. Filter before logging, displaying or saving a question. A model's
  earlier answers and arbitrary tool output supply no evidence. Omit placeholder answers such
  as Other. When no choices qualify, the normal text input takes the answer. A replay only
  restores buttons on events marked as checked by the core.
- When the model's words say it should ask the user but it calls something else, the next result
  points it to `ask_user`, once per task. Tasks a watch starts do not get the tool: nobody is
  there to answer.
- An app the user did not name is still a question first (ADR-0053). If the model insists, a card
  now asks, even for a tool the user always allows. "Never ask" for that tool (ADR-0051) and Auto
  mode skip the card.
- An email address in a request no longer counts as a website.
- One empty reply in a task is asked for again instead of ending it.

## Consequences

- Writing and sending something in one app takes two cards: the app, and the send. Checked with
  `qwen3.5-4b` on a simulated compose window (2026-12-12, one run of six requests): all four sends
  reached the named recipient with two cards each, and the vague requests got a question and no
  card. Once it asked which app to use although the request named it. An earlier run left the
  recipient empty and called it sent, which is why a send now checks for empty fields first.
- Within one task and one app, SPA can press a control whose name gives no hint that it finishes
  something. The user accepted that app for that task, sees each step and can stop it.
- Single-letter shortcuts some apps use to send or delete are not recognised. They need the cursor
  outside a text field, where SPA rarely types.
- `ask_user` is sent with every request, so about 500 characters less are left for the chat and
  for tools loaded later.

## Verification

Unit tests use a fake driver and neutral windows (`test_cua_apps.py`, `test_ask_user.py`,
`test_modes.py`). Computer use with everyday apps stays out of tests.
