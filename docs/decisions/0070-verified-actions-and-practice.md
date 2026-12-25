# ADR-0070 — Task evidence, visual grounding and isolated practice

- Accepted on 2026-12-14 for the first three phases of the [harness review](../research/2026-12-14-small-model-harness.md).

## Context

An unrelated successful read could clear a pending operation. Alternating selections
escape consecutive repeat checks. Busy interfaces can still hide the relevant target.

## Decision

1. Keep bounded task evidence in RAM through folding. Use adapter observations and tool
   risk to preserve unresolved effects and break cycles. Derive checks in code, keep the
   existing permission and audit path and start fresh on each new task.
2. Prefer structured targets. Use the active model and existing image permissions for
   short-lived numbered visual hints. Keep original window coordinates and expire image
   access after the next decision. Windows can draw marks in memory via GDI+. Keep the
   structured observation when visual evidence is missing or unsafe.
3. Build offline practice fixtures under eval with synthetic temporary state and independent
   graders. Separate them from evaluation cases. No training, export or live accounts.

## Alternatives and consequences

Persistent history risks stale identifiers. Another resident model adds memory pressure.
Model-written checks can validate the wrong goal. Adapter evidence is narrower and testable.
Generic operations without a receipt can remain uncertain. No new dependencies. See
ADR-0015, ADR-0017, ADR-0019, ADR-0030, ADR-0046 and ADR-0069.

## Amendment (2026-12-14): a claim of done that no step backs

The 4B model pressed the button that opens a new message, then answered that the message was
sent. The judging model (ADR-0054) agreed with a chance of 0.79. Code now checks this kind of
claim:

- Each step records whether it could commit something: a press SPA marked as sending, paying
  or deleting (`commit_scope`), or any other tool that is not read-only.
- When the user's message asked SPA to send, reply, pay, order, book or post (a request, not a
  question such as "what did Dana send me?"), the final answer says it was done (English and
  Arabic words in `shared/intents.py`, negations excluded), and no step of the task could have
  done it, the model is told so once and continues. An answer that still says so
  starts with a line telling the user SPA did not send or submit anything in this task.
- A task without any tool step is only talk and is not checked.

## Amendment (2026-12-14): observing commit outcomes instead of always reporting unsure

Marking every finishing click (`send`, `delete`, `payment`) unconditionally `unconfirmed` caused
two opposite errors in practice: a rejected form submission (validation error shown while the
submit button stayed active) was left ambiguous instead of failing, while a completed submission
that briefly showed a disabled progress state still ended with stacked "not sure" warnings.

- Desktop (`cua/driver.py`, `cua/diffing.py`) and browser (`browser/interaction.py`) adapters now
  observe structural post-commit transitions after a finishing click (settling briefly when the
  button becomes disabled or a transient progress state is shown, without ever repeating the
  click).
- When a new validation error appears while the commit button remains enabled, the adapter raises
  `ToolFailed` with the observed error so the model can fix the problem instead of claiming
  success.
- When the adapter structurally observes completion without error (window or dialog closed, URL
  navigated, or commit button disappeared with filled fields cleared or confirmation text shown),
  it marks the result with `ToolText(..., confirmed=True)`. For MCP tools (`integrations/mcp.py`),
  a completed JSON-RPC response (`is_error=False`) with a concrete non-empty payload and no
  embedded failure flags (`successful`/`success`/`ok` false, non-empty `error`/`errors`, or
  `status: "failed"|"error"`) is likewise marked `confirmed=True`, while transport failures,
  timeouts, empty responses, and embedded-error payloads stay unconfirmed. `StepExecutor` clears
  `uncertain_effect` only for adapter-confirmed results.
- When an unconfirmed desktop or browser action has not yet been followed by a read-only
  observation, the controller nudges the model once to read the window or page before answering.
- The companion chat view avoids stacking a second fallback uncertainty banner when SPA's reply
  already carries an uncertainty or unbacked-claim notice.

## Amendment (2026-12-22): "sent" and "not sent" come from what a press did

SPA knew a browser press had committed only from the button's label, and a list of words can
never be complete. After a form with any other label had been posted, SPA told the model that
nothing was sent, and the model posted it again.

- While SPA presses a control or Enter in its browser (a click, Enter, an option picked from a
  list), it notes whether the page submitted a form by a method other than GET, in any frame or
  into a new tab, or sent a script request (fetch or XHR) other than GET, HEAD or OPTIONS. Only
  the word `submitted` or `requested` is kept: no address, body or field value. No waiting is
  added to a press.
- A form that got an error (HTTP 4xx or 5xx) or no answer is noted as `requested`: it left, but
  SPA cannot say the site took it.
- `submitted` makes the step a commit. `requested`, and `submitted` on a step that then failed,
  mark it "may have sent". Approvals, confirmation and verification are unchanged.
- The model is not sent back to check a claim when a step committed or may have sent, because
  going on is what repeats the action.
- SPA never says that nothing was sent. With no sign at all it says what it saw; with "may have
  sent" it says it could not confirm that it was sent. This replaces the sentence described above.
- In an app window SPA has no request to watch. A step there may have sent when it pressed a
  button or link (never a tab, list or tree item, menu, check box, radio button, combo box or
  field), or Enter with the cursor in a field, and an earlier step of the same task had put text
  or a choice into the same window (a fill, typing, a paste, a ticked box). Only such a press
  keeps the word `pressed` in the log. A press that failed or was refused counts as nothing. With nothing put into
  the window first, it counts as nothing too, so a press that only opens a blank editor is still
  checked.
- Such a step never becomes a commit. SPA does not ask it to be confirmed from the window: the
  rule that reads the window after a finishing click calls Cancel, Back and a saved draft done,
  because the form is gone, and that would drop the warning about a claim of sending.

Limits: a request sent after the page has settled is missed; a site that refuses a form on an
ordinary page still counts as submitted; any posted form counts, also a search; a page that sends a background request during a press counts as "may have
sent"; `browser_fill` and `browser_upload` are not watched.

Limits in app windows: any button counts, also Cancel, Next or Browse, and Enter counts in any
field, also a search box or a document, so the answer then only says that SPA could not confirm
it; text typed into a search box counts as put into the window; once one step may have sent,
the model is not sent back for the rest of the task; a press the app never answered counts; a
dialog that is its own window is not linked to the window behind it; a press at a screenshot
point, a menu item and `run_steps` are not noted; Enter is noted only where SPA knows which
field the cursor is in (after typing or clicking into one); a fill stopped to wait for the user
is not remembered.

## Amendment (2026-12-25): deleting is one operation per item

After a delete SPA could not confirm, every later delete in that window was refused as a possible
repeat, also for another item. In a run with the real model the app had answered "choose an item
first", and the right item could then no longer be removed.

- In SPA's browser, a delete button inside a row belongs to that row. Only a hash of the row's
  text is kept, for the length of the task.
- Elsewhere, a delete button means the list or tree item SPA chose last in that window, if the
  choice changed something. Another item can then be deleted. Coming back to the first one, also
  after a detour or after the app cleared the choice, stays blocked.
- Items are told apart by kind and name, so two items with the same name count as one. If SPA has
  not chosen an item, the block covers the button until it does. An item the app had chosen by
  itself is not known, and a name that changes looks like another item.
- Sending and paying stay one operation per window. Whether a delete asks the user first has not
  changed. This guard matters most where the user set a tool to "Never ask" (ADR-0051).
