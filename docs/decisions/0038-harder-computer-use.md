# ADR-0038: Computer use in harder windows: tabs, lists, dialogs and a harder suite

- **Status:** Accepted; amended by [ADR-0067](0067-using-the-real-mouse.md) (a real click for any
  control when a press changed nothing, and "Use my mouse")
- **Date:** 2026-12-04
- **Related:** extends [ADR-0035](0035-grounded-computer-use.md) (grounded computer use, the
  real-app suite) and [ADR-0026](0026-computer-use-cua-driver.md) (cua-driver, background
  input); [ADR-0012](0012-permission-approval-policy.md) (approvals unchanged);
  [experiment](../../experiments/2026-12-04-harder-computer-use/README.md)

## Context

ADR-0035's suite passed 18 of 18 runs, but its windows were simple: one page, no menus, no
dialogs. The user asked for computer use that is more flexible, and chose to make the suite
harder first and then fix what fails. The SPA Test Pad (`eval/src/spa_eval/fixtures/test_pad.ps1`)
got a second scene with what real apps make hard, and the suite six tasks in it:

- a File menu whose Save As opens a second, modal window;
- four tabs, whose controls show only when their tab is open;
- a list to pick from;
- a Clear button that asks Yes or No in a message box;
- an Install button that appears seconds after Check for updates;
- a task that copies an order number and a name from the note into a form.

On Qwen3.5-4B they passed **0 of 18** runs. The causes were SPA's and the driver's, not the
model's:

1. **Classic tabs and lists do not switch in the background.** cua-driver chooses a tab or a
   list item through UI Automation. On a classic Win32 tab control (WinForms uses it), the tab's
   header shows as chosen but its page stays, and a real click on that tab afterwards does
   nothing, because the control thinks it is already chosen. A list box item is not selected at
   all. A posted click or a posted key did not work either. Only a real click works: the window
   comes forward for a moment.
2. **A dialog opened by a click blocks the driver for minutes.** The driver clicks a button
   through UI Automation's Invoke, which waits for the button's handler, and that handler waits
   in the dialog until it closes. While it waits, the app's tree does not answer, and SPA's
   driver process answers no other call either, `list_windows` included: every call timed out
   after 60 seconds, and runs took 300 seconds. Starting the driver as a service did not help;
   its UI Automation build needs administrator rights.
3. **A status line was invisible.** A diff report listed numbered rows only, and a status line
   ("Saved order 4711 for Alex Doe") has no number. When rows were renumbered the report said
   only "The window changed a lot", so a run removed a fruit, did not see it, and removed two
   more.
4. Smaller ones: "Note" named both a tab and a text box; the model called `launch_app` for a
   window that was already open; and a small model kept sending keys to the main window that
   a dialog had disabled.

Building the suite also showed two problems in the suite itself: a Test Pad left open made the
model work in the wrong window, and during the warm-up ("reply with OK") the model read
another app's window and typed into it, which the suite approved.

## Options considered

### Option A: background input only, and record the limits
- **Pros:** never takes the user's focus.
- **Cons:** tabs and lists of every classic Windows app stay out of reach, and a dialog still
  blocks the driver.

### Option B: bring the window forward for every action
- **Pros:** real input works everywhere.
- **Cons:** takes the user's keyboard and pointer for every action; the driver itself warns
  against it.

### Option C: route each kind of control the way that works, and recover from a blocked driver (chosen)
- **Pros:** background input stays the default; real clicks only where background input does
  nothing; a blocked driver costs one step, not the task.
- **Cons:** more logic in SPA's adapter, tied to how classic controls and the driver behave
  today; it needs the real-app suite to stay honest.

## Decision

Option C, in `integrations/cua.py`, `integrations/cua_grounding.py`, the new
`integrations/win32_ui.py` and `integrations/mcp.py`.

1. **A real click for classic tabs and list items.** On 2026-12-04 the user chose a real click
   in front when a background action visibly changes nothing. Classic tabs and lists get it at
   once, because a background try first makes the later real click do nothing:
   - A click on a `TabItem` or `ListItem` in a window that holds a classic tab control or list
     box (`SysTabControl32`, `LISTBOX`, read from the window manager) is sent as a real click,
     in front, from the start.
   - Another tab that does not switch in the background is clicked again in front, once.
   - The report says so: "with a real click, the window in front for a moment".
   - **Settings > Computer use > Bring a window forward when needed** turns it off (on by
     default). When it is off, SPA tells the model to tell the user, instead of clicking in
     vain.
   - Approvals do not change: the same action, approved the same way.
2. **Buttons are pressed with Space,** posted to the button's own window, instead of an
   Invoke. A dialog the button opens then opens without blocking the driver; when the window
   looks unchanged because a dialog now waits in front of it, SPA names that dialog. When a button
   has no window of its own (modern XAML apps), or Space showed no change on it before, SPA
   clicks it the usual way.
3. **A driver call that hangs restarts the driver:**
   - Its calls get 20 seconds, not 60.
   - When one times out, `McpManager.restart` starts that one server again; the user's own
     servers are not touched. It is recorded in the audit log.
   - The model gets what is waiting: the dialog's title and window id and its classic controls
     (text, fields, buttons, the focused one and the default one), read from the window
     manager without UI Automation, plus how to answer it by keys. A password field never
     shows its text; a private window is not described.
   - A window read the app does not answer gets the same note.
4. **Keys go to the waiting dialog:** `type_text`, `press_key` and `hotkey` sent to a window
   that a dialog of the same app has disabled go to that dialog, and the report says so.
5. **Reports show what the action did:**
   - Changed plain text (a status line) is reported with the changed controls.
   - When the driver sends a full read because rows were renumbered, SPA compares the two reads
     itself: controls gone, controls new, and new text. A read that says "no change" keeps the
     rows and their numbers, and an empty read is never reported as every control gone.
   - A label that names several controls prefers the role the action means: a click means the
     tab, typing means the text box.
   - `set_value` without a control is refused by SPA with the fields the window has, instead
     of the driver's "requires an admitted element target", which a small model repeated.
6. **The prompt** says that a window the user names is usually open already, that controls on
   another tab show once the tab is clicked, and that a dialog is a window of its own.
7. **The suite** (`spa-eval desktop`):
   - has the six harder tasks in the Test Pad's `full` scene; the simple scene is unchanged;
   - refuses to start while a Test Pad is open;
   - runs its warm-up before computer use is turned on, and approves nothing in it;
   - in Test Pad tasks approves only window actions on the Test Pad's own process, one at a time;
   - with `--trace`, prints each tool call and the start of its result; window lists are never
     printed.

## Consequences

- Over three suite runs on Qwen3.5-4B the new tasks passed 50 of 54 runs (from 0 of 18), and
  ADR-0035's tasks 48 of 54 (18 of 18 there). The remaining failures are the model repeating a
  refused call or reporting success that the window contradicts
  ([experiment](../../experiments/2026-12-04-harder-computer-use/README.md)).
- Tabs and lists of classic Windows apps work. The window comes forward for about a second when
  they are clicked; the user can turn that off.
- A dialog no longer stops computer use: SPA describes it and the model answers it by keys.
  One blocked call still costs 20 seconds.
- SPA reads class names, texts and focus from the window manager (Windows only); it never sends
  input that way.
- Space is a different input than a click. A button that reacts to clicks only falls back to
  the usual click after one try.
- **Revisit triggers:**
  - cua-driver chooses classic tabs and list items in the background, or stops blocking on a
    dialog's Invoke;
  - the suite shows Space pressing a button the model did not mean, or a real click landing on
    the wrong window;
  - users find the window coming forward disruptive (then ask first, or turn it off by default).

**Note (2026-12-05): apps with no background route.** cua-driver cannot type into some apps
(Electron ones, such as VS Code-based editors) without the window in front, and only SPA
chooses how input goes in, so a model retried the same call until its steps ran out. When the
driver answers that it has no background route, SPA sends that action once more with the window
in front, if Settings allows it, and the report says so.
