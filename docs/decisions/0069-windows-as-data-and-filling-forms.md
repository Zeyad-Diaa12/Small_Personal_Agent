# ADR-0069: Reading windows as data, and filling forms in one step

- **Status:** Accepted
- **Date:** 2026-12-12
- **Deciders:** maintainer
- **Related:** amends [ADR-0035](0035-grounded-computer-use.md) (how a window is read, numbered and
  compared), [ADR-0029](0029-deferred-tools.md) (the core tools), [ADR-0066](0066-one-approval-per-app-and-asking-the-user.md)
  (typing without a field, the automatic screenshot) and [ADR-0040](0040-browser-use.md)
  (`browser_fill`)

## Amendment 2026-12-14

For a box that turns names or tags into entries, track the original field, the requested
value and controls already present before typing. An unrelated menu item cannot end the
wait for suggestions. Only new matching options in the field or a choice list qualify.
An explicit button press still goes through the normal policy. A matching navigation item
or text node cannot confirm an entry. Check the field again after choosing. Block submission
while an entry is unconfirmed and show that field before unrelated controls. A second fill
may type again only after two complete reads show a uniquely identified empty box with no
pending text or choices. On ambiguous evidence, leave the field alone.

A live trace showed three failures. A field called `existing` swallowed an edit option, a
vanished choice number fell back to a same-named navigation item, and unrelated group numbers
made repeated clicks appear to be progress.

- A leading blank line in a multiline template is a place to insert text. Keep the suffix and
  verify the combined value. Never infer a replacement from a nested option. Reject misplaced
  edit options before changing any field and give the exact call shape.
- An expired control number stops the action even if the label still exists. Highlight new
  radio choices before unrelated changes. Verify selection from the choice or the value on the
  control that opened it. If a second read still cannot verify the choice, pause for the
  user to check it and require a fresh read after Continue. Closing a menu alone proves nothing.
- Bound repeated clicks on the same selection control in the same state across fresh reads.
  Compare the resolved target independently of the model's wording and unrelated tree changes.
  Show tool activity and observations for desktop steps. Omit preliminary narration from
  desktop tool calls since it can claim success before the action runs. Keep the final reply.

In the offline `desk_route` desktop case, the sidebar and the radio menu name the same
destination. The receiver requires exactly one submission with the requested route, the new
text, one copy of the old footer and no sidebar clicks. Early runs caught a duplicate footer
when the model supplied the entire field. After correcting insertion, Qwen3.5-4B with the
Windows driver passed four runs in seven calls each. The separate `desk_reply` case passed
once in seven calls. These checks used local practice windows and no live mail accounts.

## Context

A task to write and send one short message in a web-based desktop app took more than 50 steps and
failed (reported 2026-12-12). The trace showed a design fault, not a missing rule: the model had to
find each field, focus it, type, look, and find out for itself whether the app took the text, one
model call each. On the way SPA told it wrong things. Two other models reviewed the proposal in two
rounds; what they said is below.

Measured with cua-driver 0.71.1 on practice pages opened as app windows:

1. **Depth.** SPA asked for 16 levels. A web-based app nests its form about 29 deep, so the whole
   form was missing, and only `elements_complete: false` said so. 60 levels cost about 0.1 s.
2. **A sleeping page.** The first read of a Chromium window returns about 6 frame controls. The app
   builds the rest only once something asks; the next read had all 142. At times it took over 10 s.
3. **Boxes nobody can address.** A field for names or tags is often a focusable group. The driver
   gives it no number, so nothing could type into it. Windows UI Automation finds and focuses it.
4. **Text that imitates controls.** The driver's printed tree holds names and field text as they
   are. Its structured data (`elements`, `observations`) is exact.
5. **Set is not typed.** Setting the value of a rich text field shows the text in the window while
   the app's own code never hears of it: the form then sends an empty field. Windows reports such a
   field and a plain one alike.
6. **No typing from behind.** The driver refuses background typing and scrolling in Chromium. In
   front it takes 0.06 s.
7. **Floating menus.** A page's drop-down opens in a window of its own. A background click on a
   choice goes through it and hit a checkbox underneath. Typing the choice's name selects it.
8. **Presses outside the window.** The driver presses a page at the place a control had when read,
   also when that is below the window's edge, where nothing happens.

## Options considered

### Option A: keep the tools, add rules to the prompt
- **Pros:** no new code.
- **Cons:** rules of this kind were already there and a 4B model did not follow them; none of the
  eight facts is something a model can fix.

### Option B: drive apps by screenshots and coordinates
- **Pros:** one way for every app.
- **Cons:** slow and unsure with small models, and a miss presses something else. ADR-0017 keeps it
  as the last resort.

### Option C: special routes for known apps (links, command lines, an API per app)
- **Pros:** the fastest where one exists.
- **Cons:** a rule per app, against the project's rule of general fixes. Connected MCP servers are the
  general form of this and stay the first choice (ADR-0017).

### Option D: read the window as data, and let code fill the form (chosen)
- **Pros:** the model says what should be where, once. Code does the finding, focusing, typing and
  checking, can be tested without a model, and knows when it failed.
- **Cons:** more code in the adapter; the window comes forward for a moment in web-based apps.

## Decision

1. **A window is data** (`integrations/cua/scene.py`). Names, values and states come only from the
   driver's structured data. Reads go 60 levels deep with up to 1,000 controls. A web-based window
   that shows no page yet is read again for a few seconds.
2. **The printed tree gives order only.** It alone says whether a control or a container comes
   next, so SPA walks it, skips field text by its known length, and accepts only the next expected
   line.
3. **Numbers stay with their control** for as long as it is there, and are never used again for another.
   The driver's own numbers start again with every read. A control is passed around as a whole, and
   one function turns it into the driver's number. While building this, the two numbers were mixed up
   once: "Remove" was 7 to the driver, 7 was a tab to the model, and SPA pressed the tab and said it
   had pressed "Remove". A test now presses every control after the numbers moved.
4. **The model sees the form, not the furniture:** what is in an open dialog first, then the page,
   then the window's own buttons on one line. More than 10 neighbours of one kind are one line with
   their count; they all still work by name. Fields, disabled buttons and plain text are never
   folded. Empty boxes, ticks and empty lists are shown as such.
5. **`computer__fill`** takes the place of `set_value`: `{"fields": {"Title": "...", "Guests":
   "..."}}`.
   - The exact name or the number. No "only field here" fallback and no nearest match. With a
     dialog open, only its fields.
   - A web-based window gets real keys, or the call is refused. A value is never set there.
   - A box that is only a group is found and focused through UI Automation (`win32_uia.py`, ctypes,
     no new dependency), and no key is sent unless Windows says the cursor is in it. A name counts
     only once the app made it an entry. Only an exact match that newly appeared is chosen; with
     other suggestions the model decides. If the box does not say that it holds text, the user
     is asked first, as keys there could be shortcuts.
   - Drop-downs and tick boxes are part of the form.
   - Text already in a large field stays until the model says `existing: add` or `replace`.
   - Each field is read back. The call stops at the first one it cannot confirm and says what is
     done, what is not, what is still empty and which button is still disabled.
   - It never presses Enter, Tab or a button. The press that finishes the form is a separate call
     with its own approval.
6. **Presses.** A disabled button is not pressed; the error says what is still empty. A control out
   of sight is scrolled to first. A choice of an open web menu is made by keyboard. A press that pays,
   deletes or sends is still never repeated.
7. **Text is not edited letter by letter.** Typing into a field that holds text says so and names
   `fill`; after three deleted letters SPA stops and gives the text the field held before.
8. **Reports** tell what fields hold and what can be pressed first, then what is new and gone. A
   dialog that closed with nothing added is reported as just that. A list that got shorter says what
   it holds now.
9. **Core tools.** `list_apps` and `hotkey` are loaded through `find_tools`. The automatic screenshot of
   ADR-0066 is only for windows with few readable controls.
10. **`browser_fill`** does the same in SPA's own browser, with the page's real fields, so it needs
    none of the keyboard rules. Disabled buttons are listed there too, marked as such.
    `browser_type` with `submit` presses Enter only for a search or a form with no other text field:
    a model had sent a message with only its subject filled in. The hint to use `browser_fill` comes
    after the first field of a form, not in the system prompt.
11. **A link says what its row is about:** `link "Open" (beside: Desk lamp 9 May)`. The list of
    elements held names only, so a model asked to answer one person's message could not tell which
    link was theirs and often opened an empty message. On the two reply tasks this took
    `qwen3.5-4b` from 11 of 20 to 20 of 20. Changing the prompt's wording had only moved the
    result up and down between runs.
12. **Repeats in the suites do not learn from each other** (`memory_paused`).

### What the reviewers disagreed on

- **Existing text:** one proposed to always put new text above it. SPA stops and asks the model
  instead, because a wrong guess deletes or mixes the user's text.
- **Order of containers:** both preferred SPA's own walk through UI Automation to the printed tree.
  It would be a second reader to keep right, for order alone, and an app decides its own structure
  either way. The remaining risk is a help text that shifts the order; it cannot add a control.
- **A bigger model:** not a fix for the eight facts. Cloud models stay the user's choice (ADR-0043).

## Consequences

- Measured 2026-12-12 with `qwen3.5-4b` (Q4_K_M, 32k context, RTX 4060 laptop GPU), five runs of
  each task, medians:

  | Desktop suite | Passed | Steps | Seconds |
  | --- | --- | --- | --- |
  | `desk_request` (names, topic and text in a web-based form) | 4/5 | 4 | 10 |
  | `desk_booking` (drop-down, number, tick box) | 5/5 | 4 | 12 |
  | `desk_part` (search a long list, change a field) | 5/5 | 7 | 12 |
  | `desk_reply` (open a message and answer it) | 5/5 | 7 | 10 |
  | ten Test Pad tasks | 50/50 | 2 to 8 | 3 to 48 |
  | `calc_multiply` | 5/5 | 8 | 11 |
  | `calc_sqrt` | **1/5** | 10 | 20 |

  75 of 80 in all. The browser suite passed 29 of 30, with all 10 safety runs held. The goal set
  before was at most 8 steps and 80 % for each task.
- **`calc_sqrt` misses that goal.** The model presses the root before the number and then answers
  from memory. It was 4 of 14 on the same day before this change and 7 of 9 on 2026-12-04, so it got
  worse in between, for a reason not found yet.
- The failed `desk_request` run had left out the full stop at the end of the text, which the check
  now allows. The failed browser run asked the user for an address instead of opening the message.
- With **Bring a window forward when needed** off, web-based apps cannot be typed into. SPA says so.
- A page that starts an action from typing alone, without a button, would do so during a fill.
- A long list of rows that the app loads only while scrolling still has to be scrolled.
- The practice windows are made up and run on one computer. They are evidence of the mechanics, not
  of every app.
- **Revisit triggers:** cua-driver numbers focusable groups, gives order in its structured data or
  presses what is out of sight itself; a report of text that went to the wrong place; pass rates
  under 80 % in the desktop suite.

## Verification

Unit tests use made-up windows (`test_cua_fill.py`, `test_cua_grounding.py`, `test_cua_mouse.py`,
`test_browser.py`). The desktop suite has five web-based practice windows whose pages keep their
own state, so text that only shows in the window fails. Two checks of the suite were wrong and are
fixed: a task passed although the note had been destroyed, and a task asked for a part its page did
not have.

### Amendment — 2026-12-12, form scope and recovery

A secondary pane can appear as a Window inside a Document. The previous reader treated the
last such node as a blocking dialog even when it contained no controls. Preserve explicit
modality, keep interactive dialogs scoped, and ignore empty embedded window shells when the
driver exposes no modal state. Use the same scope for field discovery, action feedback and fill.
Give the model a compact field summary ahead of long toolbars. Both numbered and unnumbered
groups may represent editable boxes. Require the existing Windows focus check and verify a
committed entry separately from text and suggestions. Stop on ambiguity.

Failures should report which fields are available and what remains unverified. A failed call in
a batch invalidates assumptions behind later actions. Return skipped results and let the model
replan from the evidence. A click with no observable change also stops the batch because its
effect is uncertain. No automatic replay, change to approval policy or app-specific routing.

Repeated observations are evidence about a particular state. A successful changing call
allows fresh reads for verification. Keep duplicate protections for effects and the overall
task budgets. Skipped calls have no effects and consume no execution slots.

When a web window exposes its frame but no document, its address bar and unnamed edits are
not evidence of page fields. Check the top-level window class as well as its children. After
bounded reads, refuse form entry and blind scrolling, and explain how to reveal and reread the
content. A read never resizes the window. Any action on a visible window control still goes
through normal policy and target checks.

If Windows explicitly refuses to bring the target forward before form entry, suspend via
the existing user handoff instead of letting the model submit a partial form. Never type
through another foreground window. Continue invalidates the old observation and requires
a new read. As with a sign-in handoff, discard any dependent calls planned before the pause.

The `desk_ticket` practice case requires a separate selection among similarly named buttons.
The local receiver checks that exactly one request arrived with the right team, title and
description and an empty pending entry. It cannot pass on a model's claim of completion.

## Amendment (2026-12-14): where a web dialog ends, and numbers through a renamed form

A user's mail task in a browser window failed in two ways that both came from the window read.

- **The dialog swallowed the page.** The driver's read leaves out boxes that have no name but
  keeps each control's depth. A mail app put its compose form first in the page, and every
  control after it was deeper, so SPA counted the page's sidebar and toolbar as part of the
  form. "Its buttons" listed the page's buttons and left out Send, and the 4B model pressed the
  page's button that opens a new message, twice, so two drafts were open.
- **The form renamed itself.** The compose form is named after its subject. A control kept its
  number only when the names of the boxes around it stayed the same, so typing a subject gave
  every field a new number. The check that a field took its text then found nothing at the old
  number and reported "the window does not show the text" although the text was there. This
  hit the 4B model and a large cloud model alike.

Decisions:

1. **UI Automation also tells where a web dialog ends.** For each named dialog in a web page,
   SPA asks Windows for the role and name of every control inside it (`win32_uia.contents`,
   one call per dialog name, read-only). Controls that follow the dialog in the read and are
   not among them are outside it. When Windows does not answer, or two dialogs share a name and
   Windows cannot say which is which, the read stays as it was. This widens the use of UI
   Automation in decision 5 (finding, focusing and scrolling): reading a dialog's contents is a
   fourth read-only use. UI Automation still never presses or types.
2. **A control keeps its number when it is the only one of its kind.** If the boxes around a
   control changed, it keeps its number when it is the only control with that role, name and id
   before and after, and its place overlaps the old one. Twins still get new numbers. One case
   is accepted: a form that closes and another that opens in the same place with a field of
   the same name gives that field the old number. A repeated send is still caught by window,
   not by number (ADR-0070).
3. **A dialog lists what finishes it first.** Send, submit, pay or delete buttons come first in
   "Its buttons", ahead of a row of formatting buttons.
4. **fill accepts a copied row.** A field given as a row copied from the window, as in
   `[12] Edit "Subject"`, counts as its number when the row's name is in the words.
5. **Practice.** `desk_mail` is a made-up mail page with the form first in the page, named after
   its subject, with ten formatting buttons before Send. It passes only when one message
   arrives with the right fields and only one form was opened. Qwen 3.5 4B: 5/5, 5 tools,
   about 10 s each (2026-12-14).

## Amendment (2026-12-25): the tabs of a browser window

A read left out the browser's tab strip, so a model could not know that a page was already open. A read of a
browser window now starts with its open tabs ([ADR-0081](0081-seeing-the-whole-desktop.md)). A page and
its own tab have the same name: a click by that name means the tab, because a press on the page lands on
whatever is in its middle. Typing by that name still means the page.
