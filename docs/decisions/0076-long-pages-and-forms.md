# ADR-0076: Reading long pages and forms

- **Status:** Accepted
- **Date:** 2026-12-24
- **Deciders:** project owner
- **Related:** amends [ADR-0040](0040-browser-use.md) (the page reader) and
  [ADR-0069](0069-windows-as-data-and-filling-forms.md) (filling forms);
  [baseline of 0.4.0](../research/2026-12-22-baseline-0.4.0.md)

## Context

With the 4B model, SPA passes 45 of 60 browser runs. The failures are not spread out. Three tasks cause most of them:

- **A form below many buttons.** The reader stopped after the first 200 controls of a page and searched only those. The
  model could see the labels of the form in the page text and never got the numbers of its fields.
- **A suggestion list.** The text was typed, no suggestion was chosen, and the page ignored the field.
- **A field people can't see.** The reader listed a field that was off the page and hidden from screen readers, and the
  model filled it in.

Two desktop tasks fail for similar reasons: typing is refused in a window that takes keys but has no text field, and a window
shows no readable controls while its own dialog is open.

## Options considered

### Option A: raise the limit of 200
- Pros: one number.
- Cons: a list of 1,000 controls does not fit a small model's context, and every step would carry it.

### Option B: look at the whole page, show the 200 that matter (chosen)
- Pros: the model's list stays as short as today, and a search finds everything.
- Cons: the order needs rules, and looking at more of the page costs time.

### Option C: let the model scroll and read in parts
- Pros: like a person.
- Cons: this is what the 4B model fails at now, at 20 steps per try.

## Decision

1. **The reader looks at all controls a person could use, up to 2,000,** and shows the model at most 200: matches for its
   search first, then an open dialog, the form in use, what is on screen, then page order. It says how many there are:
   "Showing 200 of 343 controls. Use query to find others." If a page has more than 2,000, it says that the page was too long to
   check completely.
2. **Safety checks have no limit.** Card, password, sign-in and CAPTCHA fields are looked for on the whole page, in every shown frame
   and open shadow root, in a separate light pass. They count whether or not they are among the controls shown.
3. **A search matches words,** in any order. Controls that match all of them come first.
4. **Only what a person can see is listed.** Not a field that is hidden from screen readers, clipped to nothing, fully transparent or
   placed outside the page. A field that only needs scrolling is listed. A check box or file field drawn by its label stays
   usable through that label.
5. **Fields say more:** what the page expects in them, whether they are required, and the page's own error text.
6. **Filling answers per field:** filled, already right, refused with the page's reason, or not found with the closest names.
   Dates and numbers are compared with the value the page really holds. In a suggestion list, SPA chooses only an exact or a single
   match. Otherwise it returns the choices and the field counts as not filled.
7. **An element number that fits two elements fits none.** SPA reads the page again instead of taking the first.
8. **On the desktop,** SPA types into a window that takes keys without a text field only while that window is in front, checked right
   before the keys. When a window can't be read, SPA looks for its own open dialog.

## Consequences

- Long pages work without a longer prompt.
- Reading a very long page takes a little more time. The page's styles are read once per element, and full details only for the
  controls that are shown.
- Pages can still fool a rule about what is visible. The rule protects against fields nobody would fill in by hand. It is not a
  defence against a site the user chose to trust.
- **Revisit when** a page people really use has more than 2,000 controls, or if reading adds more than half a second to a step on a
  normal page.

## Notes on point 8 (2026-12-24)

What the recorded runs of 0.4.0 showed when the two desktop failures were fixed:

- **Two programs in one window.** Windows frames a Store app with a process of its own, and the app is another one. The
  old check compared the two and refused every key. Only that frame's own content now counts as the same program. A part
  of any other program that has the keyboard still stops the keys.
- **The keys are real ones, sent once.** Posted characters do not reach such apps. The window is in front already, so
  nothing comes forward. If SPA then sees no change, the call fails and says that the keys were sent. It never sends
  them again by itself.
- **The call names the window.** Without a field, nothing else says where the text belongs. The refusal gives the
  `window_id` to use.
- **A space or a line break** is refused while a button has the keyboard, because it would press that button.
- **The dialog was blamed on the window behind it.** A read of the dialog named the disabled main window as the one that
  waits, so the model went back and forth. A window that takes no input no longer counts as waiting.
- **A switch pressed again and again.** Part of a switch's name was enough to press it, and each press took back the one
  before. SPA now says so.

Added 2026-12-25, from a run with the real model that saved a file under a doubled name:

- **Typing over selected text.** When the selected text and the new text end the same way, cua-driver 0.71.1 types that end
  twice: `report.txt` over a selected `Untitled.txt` became `report.txt.txt`, every time, also in the Save As window of
  Windows. SPA now deletes the selected text itself right before the driver types. It does this only in a classic text field
  that has the keyboard, and never in a password or read-only field. **Revisit when** cua-driver is updated.
- **A field is shown with what it holds now.** For classic fields SPA showed the text the field was created with, so the model
  could not see the doubled name. SPA now asks the field. If the program does not answer within 0.2 seconds, SPA shows the old
  text and asks no further fields of that window. A password field still never shows its text.
- **A dialog whose main window kept the keyboard.** The text went to the window behind the dialog, and Enter then saved under
  the old name. SPA now brings the dialog to the front with the text. If the user turned that off, nothing is typed and SPA
  says why.
- **Text that went nowhere is a failure.** When no classic field of the window changed, SPA says that the text did not go in and
  that Enter must wait. It does not judge windows with a password field, or texts longer than it can read back.

## Notes on points 5 and 6: lists (2026-12-25)

The runs with the real model showed that a page's lists (`<select>`) worked with only one of the tools that can reach them:

- **Typing into a list chooses the option** that reads like the text. Before, it failed with a hint about another window, and
  the model gave up. If no single option fits, the answer names up to 20 options and the call that chooses one.
- **Pressing a list says what it offers.** The browser draws an open list outside the page, where SPA does not see it.
- **A choice that deletes or pays asks,** also through `browser_fill`, as it did through `browser_select`: a list may act as
  soon as something is chosen. Typing never chooses such an option, and an option can't be named by its hidden value.
- **A list is not named by its options.** One option with a word like "Delete" made SPA refuse the whole list.
- **The hint about another window** now appears only when the page does not answer. Only then can such a window be the cause.
- **In an app window, a fill names the lists it left alone,** with what they still show. A list without a choice is not empty:
  it shows words like "none chosen", so "Still empty" never mentioned it and the model skipped it. With more than four such
  lists SPA says nothing.
