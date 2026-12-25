# integrations/cua/

Computer use through `cua-driver` (ADR-0017, ADR-0026, ADR-0029, ADR-0035, ADR-0038, ADR-0039,
ADR-0069, ADR-0071):
- `constants.py` — protocol constants, argument docs, timeout/size limits, `CuaUnavailable`.
- `schema.py` — argument sanitization (`prepare`), `slim_schema`, `clip`, image decoding, step
  normalization.
- `predicates.py` — SPA policy predicates (`sends`, `sends_to`, `executes`, `reads`, `writes`,
  `supersedes`, `private_target`).
- `scene.py` — a window as data: its controls in order, numbers that stay, what changed, the open
  dialog, and the text the model reads. Long trees lead with the active form. The dialog
  scope is shared by reading, resolving targets and filling; Windows says where a web
  dialog ends (`close_dialogs`). No driver calls.
- `filling.py` — `computer__fill` reads each field back. A pending choice stays unconfirmed
  until the box shows the selected item. Button choices require a separate checked action.
- `diffing.py` — what an action did, in words: windows that opened, dialogs that closed, hangs.
- `popups.py` — a window that shows nothing (ADR-0076): SPA reads the window its program opened over
  it instead and says which one that is, or describes it through its classic controls when UI
  Automation cannot. Another program's window is only named. One more look for what opens late,
  no loop.
- `window_keys.py` — keys into a window that takes them but has no text field (ADR-0076). Only when
  the call names it and it is in front with the keyboard in it, asked again right before the keys;
  never a web page, a terminal or a window of SPA's. Keys without a visible effect are a failure.
- `focus_text.py` — text for the field that has the keyboard, when the call names none (ADR-0076):
  a dialog whose main window kept the keyboard comes to the front first, and text that changed no
  field is a failure, so nobody presses Enter on what was there before.
- `own_browser.py` — SPA's own browser as computer use sees it: the driver's answers about its window
  are hidden before SPA makes anything of them, and a picture is dropped while the browser shows one
  of the user's saved details (ADR-0077). Not knowing whose window it is counts as SPA's.
- `driver.py` — `CuaDriver` MCP adapter, label/coordinate grounding, and delivery fallbacks.
  Its results say which window a call acted in, whether text or a choice went in, and whether a
  button or Enter in a field was pressed, so a claim of sending is not sent back to be redone
  (ADR-0070).
  Before each press, typing or scroll on a control with a known place it tells the companion
  where (`computer.pointer`, a rectangle and a kind of action only, ADR-0071).
  If only a web window's frame is readable, the agent gets recovery instructions. Form filling
  and blind scrolling stop. A foreground denial during fill waits for the user and requires
  a fresh window read before more actions.
- `__init__.py` — binary discovery (`bundled_driver`, `find_driver`), `status()`, and public
  facade re-exports.
