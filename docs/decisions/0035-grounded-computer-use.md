# ADR-0035: Grounded computer use: labels, action reports, screenshot fallback and a real-app suite

- **Status:** Accepted; amended by [ADR-0066](0066-one-approval-per-app-and-asking-the-user.md) (a label that is not there, and text that did not go in)
- **Date:** 2026-12-03
- **Related:** extends [ADR-0026](0026-computer-use-cua-driver.md) (cua-driver),
  [ADR-0029](0029-deferred-tools.md) (tool catalog), [ADR-0030](0030-vision.md) (vision),
  [ADR-0017](0017-computer-use-perception.md) (API → accessibility tree → vision),
  [ADR-0015](0015-evaluation-framework.md) (evaluation), [ADR-0022](0022-eval-harness-dependencies.md)
  (dependencies)

## Context

On 2026-12-03 the real core (Qwen 3.5 4B Q4_K_M on an RTX 4060 laptop GPU, cua-driver 0.71.1,
Manual approvals answered "this task") was given five small tasks in Calculator and Notepad.
**Two of five passed.** Both Notepad tasks (type a line, read it back) worked. The three
Calculator tasks failed, and all for the same reason:

- **Row numbers were mixed up with labels.** The tree was right (`[35] Button "Seven"`,
  `[33] Button "Five"`), but the model clicked rows by number and pressed 7, 8, ×, 4, 5, = for
  "37 × 24". In another task it pressed `[4] "Close Calculator"` when it meant the history button.
- **Actions said nothing useful.** Every click returned "Sent, effect not verified: Performed UIA
  Invoke on [35]". The model could not see that it had pressed the wrong button until it read
  the whole window again (about 2 KB each time), and two tasks ran out of their 20 steps.
- **Missing window arguments.** `type_text` was called without `pid` and `window_id` right after
  a read of the only window in use, and failed.
- When the window approach failed, the model reached for `run_command` (with an invented
  folder); the approval card stopped it.

The accessibility tree is not the problem: the window was read correctly every time. The
problem is how a small model addresses what it read, and what it learns after acting.

cua-driver 0.71 offers what is needed: **diff reads** (`since: <snapshot_id>` returns only the
`+`/`~`/`-` rows that changed), and a `capture_id` that ties pixel coordinates to one exact
screenshot.

## Options considered

### Option A: a bigger model only
- **Pros:** no code.
- **Cons:** the 9B needs T2 hardware (ADR-0003), and the same addressing mistake costs a bigger
  model steps too. It doesn't fix the silent action results.

### Option B: send only `run_steps` with role and name targets
- **Pros:** the driver matches by name itself.
- **Cons:** the nested step format is hard for a 4B model; it never chose `run_steps` in the
  test even though the prompt suggested it. Single actions are still needed.

### Option C: SPA grounds each action (chosen)
SPA resolves a control's label against the window's latest read, reports what each action hit
and what changed, fills in the window, and offers screenshot coordinates only when the model
has really seen the screenshot.
- **Pros:** works with the existing tools and every model; fewer full reads, so fewer steps and
  tokens.
- **Cons:** one extra driver read (a diff) after each action, about 100–300 ms; SPA parses the
  driver's Markdown rows, which a driver update could change (pinned by tests).

## Decision

Option C, in `integrations/cua.py`.

1. **Act by label.** Every control action (`click`, `double_click`, `right_click`, `type_text`,
   `set_value`, `press_key`, `scroll`) takes `label` as well as `element_index`. SPA looks the
   label up in that window's latest read:
   - The order is an exact name (case and spaces ignored), then an exact automation id, then a
     name that is unique when matched as a prefix.
   - Several matches with the same name prefer one that can be acted on; if it is still
     ambiguous, the action fails and lists the candidates with their numbers.
   - If `label` and `element_index` disagree, the label wins when it matches exactly one control,
     and the report says so. The model reads labels more reliably than it counts rows.
   - The prompt asks for labels first; numbers stay for controls without a name.
2. **Every action reports what it did.** After a control action or `invoke_menu`, SPA:
   - names the control it acted on: `Clicked [35] Button "Seven".`
   - waits briefly and reads the window again as a diff against the read the action came from,
     and appends the changed rows (`Display is 7`), or "The window did not change.";
   - clips that report to 1,200 characters, and keeps the new snapshot, so the next action uses
     current numbers. `run_steps` keeps its own `observe`.
3. **The window in use is the default.** `pid` and `window_id` become optional on reads and
   control actions. When they are missing, SPA uses the window read last; with none read yet,
   the call fails with "find the window with list_windows first".
4. **Screenshot fallback** (ADR-0017 step 3, ADR-0030):
   - When the model can see images, `click`, `double_click`, `right_click` and `drag` also take
     `x`, `y` in pixels of the window's latest screenshot.
   - SPA accepts coordinates only after a screenshot of that window went to the model, and passes
     the driver that screenshot's `capture_id`, so a click lands on what the model saw or is
     refused.
   - A read with very few controls (three or fewer that can be acted on) says so. With vision it
     suggests looking at a screenshot; without vision it says that this window needs a model that
     can see images.
   - Screenshots are still never stored (ADR-0017, ADR-0030).
5. **A real-app suite** in `eval/`:
   - `spa-eval desktop` starts the real core on a scratch data folder with the local model and
     cua-driver, and gives it tasks in Calculator and in the **SPA Test Pad**, a small window the
     suite draws itself (a note box and a form).
   - It never uses an everyday editor. Windows 11 Notepad reopens the user's own documents, which
     would put their names, and possibly their contents, in front of the model. This was found
     while building the suite.
   - It approves only window actions, and only for the task, and rejects everything else.
   - It checks the result in the app itself through `cua-driver call`, with telemetry and
     update checks off, not only in the model's answer.
   - The results record tools, errors, steps and time, never window titles or lists.
   - It needs a desktop, so it is run by hand before a release, not in CI.
   - `websockets` (already locked through `spa-core`) becomes a direct dependency of `spa-eval`.

6. **`run_steps` is no longer sent every step** (a change to ADR-0029's core set). In the suite,
   every form run that ran out of steps was the model retrying `run_steps` with steps it does not
   take, while single actions now report what they did. It is still loaded through `find_tools`.

Approvals, risks, the private-window rules and the kill switch are unchanged (ADR-0012,
ADR-0026, ADR-0027).

## Consequences

- A small model can address controls the way it reads them, sees each action's effect
  immediately, and needs fewer full reads.
- An action costs one more driver call. A window that is slow to update can report "did not
  change" for an action that is still in progress; the report says the model can read again.
- SPA depends on the shape of the driver's Markdown rows and on `since`. A driver that drops
  either loses label lookup or the diff, not the action itself (the index path still works);
  tests pin the format.
- **Revisit triggers:** the real-app suite falls below its last score after a driver update; the
  driver adds its own label addressing for single actions; a fine-tuned model (Q-002) addresses
  rows reliably on its own.

## Note (2026-12-04)

[ADR-0038](0038-harder-computer-use.md) extends §2 and §5: reports also show changed plain text
(a status line) and compare two full reads when rows were renumbered; classic tabs and list items get a
real click; buttons are pressed with Space; a driver call that hangs restarts the driver; and the suite
has six harder Test Pad tasks.

## Note (2026-12-05)

Typing actions (`type_text`, `set_value`) match a label only against fields (Edit, Document,
ComboBox). In a chat app, "prompt" matched just a "Send prompt" button and the text went
there. A label no field has means the window's only field, and the result says so; with
several fields the error names them.

## Note (2026-12-11)

Window reads compact rows (dropping `id=` on named rows, `actions=[invoke]` and the
`element_token` header, and clipping long values), list any `Document` subtree before the
window frame, and return up to 32,000 characters for text-only reads so overflow goes to
`read_more` (ADR-0037) instead of being dropped at 6,000 characters. Reads with a screenshot
stay capped at a 6,000-character row boundary with a `query` note.

## Note (2026-12-12): a search never changes what SPA remembers

`query` is no longer passed to cua-driver. The driver returned only the matching rows, SPA kept
only those, and the next action by label failed or reached another control. SPA now always reads
and keeps the whole window and filters only what it shows the model, whole words first. A field
whose text has several lines is also kept as one row: the driver prints that text as it is, so
the field was lost, and a line of its text could pass for a control. Two
gaps stay: a text that imitates the end of a row, and change reports, which the driver makes by
comparing lines, so a line of a field's text can still appear there as a control. Reading the
driver's structured elements instead of its text would close both.

## Note (2026-12-12): windows as data

[ADR-0069](0069-windows-as-data-and-filling-forms.md) closes both gaps: windows are read from the driver's
structured data, reports compare controls instead of lines, and numbers stay with their control. It
also replaces `set_value` with `fill`, which has no "only field" fallback.
