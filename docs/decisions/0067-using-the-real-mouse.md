# ADR-0067: Using the real mouse

- **Status:** Accepted; §2 and §4 ("Use my mouse") removed by
  [ADR-0071](0071-spas-own-pointer.md) on 2026-12-14
- **Date:** 2026-12-12
- **Related:** amends [ADR-0038](0038-harder-computer-use.md) §1 and §2 (when SPA clicks for real)
  and [ADR-0026](0026-computer-use-cua-driver.md) (background input);
  [ADR-0054](0054-routing-and-outcome-check.md) (retry only where nothing can happen twice);
  [ADR-0066](0066-one-approval-per-app-and-asking-the-user.md) (approvals, unchanged)

## Context

The user reported that SPA never seems to use the mouse. That is true by design: cua-driver acts in
the background through accessibility calls and posted messages, and the pointer stays where it is.
SPA's activity log for 2026-12-02 to 2026-12-12 showed two things:

- no click in it was made with the real mouse;
- 8 of 15 clicks that the driver reported as sent changed nothing in the window. Six of those were
  on plain text, which a person would simply click with the mouse.

SPA clicked for real only on classic tabs and lists, on other tabs that did not switch, and when the
driver said it had no background route. A button that ignored a background press stayed ignored.

Measured with the real driver on 2026-12-12 (125 % display scale):

- A click with `delivery_mode: "foreground"` brings the window forward, sends real input at the
  control and puts the pointer and the focus back, in 0.2 s. The pointer **jumps**, so there is
  nothing to watch.
- `get_window_state` with `tree_format: "elements"` gives each control's rectangle in physical screen
  pixels, in 0.08 s. Asked in a session of its own, it leaves the model's control numbers valid.
- SPA's own process sees scaled positions, so moving the pointer needs a per-monitor DPI context.
- A real click lands on whatever window is on top. An always-on-top window, SPA's own companion
  included, stays there when the target comes forward.

## Options considered

### Option A: keep background input, explain it better
- **Pros:** never disturbs the user.
- **Cons:** controls that ignore background input stay out of reach, and the user can't see SPA work.

### Option B: always use the real mouse
- **Pros:** works like a person; everything can be watched.
- **Cons:** the PC can't be used meanwhile; about a second more per action; rejected as the default
  by ADR-0038.

### Option C: background first with one real click when nothing happened, plus an optional mouse mode (chosen)
- **Pros:** fixes the gap for everyone and gives the watching to those who want it.
- **Cons:** a press whose effect SPA can't see may be repeated once (see Consequences).

## Decision

1. **One real click when a press changed nothing.** For any control a click presses, SPA looks at the
   window a second time, later than usual, and then clicks it once for real. This needs **Bring a
   window forward when needed** (or **Use my mouse**) to be on. SPA does not do it:
   - when the name says it pays, deletes, sends, shares or grants access, or when it has no name;
   - for text fields, disabled controls, title and scroll bars, whole pages, and points of a
     screenshot outside mouse mode;
   - when a dialog opened, the target position cannot be verified, or an always-on-top window
     covers the control. This also applies to controls previously learned to need a real click.

   A control that only a real click moved gets one at once for as long as SPA runs. If the real click
   changes nothing either, the report says so and SPA does not press again.
2. **"Use my mouse"** (`computer_mouse`, **off by default**, Settings > Computer use). For clicks,
   double-clicks, right-clicks and drags SPA brings the window to the front, glides the pointer to
   the control or point in 0.25 to 0.7 s and clicks there for real, once. The window stays in front.
   For typing and scrolling the pointer goes to the field and the text goes in as before; for keys
   only the window comes forward. Turning it on also allows the window to come forward.
   - **The position is never guessed.** SPA asks the driver for it right before each move and uses it
     only when number, role and name match, or when one control alone has that role and name.
     A position check runs again after the glide. If the control moved or a window covered it
     during the glide, SPA cancels the click.
   - **The user's hand wins.** SPA waits until the pointer rests. If the user moves it during the
     glide, SPA lets go, does not click, and tells the model so.
   - Approvals, private windows and the stop key work as before. A watch can't drive windows at all
     (ADR-0060), so it can't move the mouse either.
3. **The report tells the truth:** "with the mouse" and "with a real click" appear only when one was
   sent.
4. `integrations/win32_mouse.py` moves the pointer and never presses; cua-driver presses.
   `win32_ui.py` still only reads.
5. The driver's `scope` argument is hidden from the model and removed from `run_steps`: with
   `desktop` it would act on the whole screen, past SPA's window checks.

## Consequences

- On the SPA Test Pad with the real driver, mouse mode switched tabs, answered a message box, chose a
  list item and removed it, and clicked a point of a screenshot, at about 1.2 s per click. A test
  window whose button reacts only to the real pointer worked through the retry, and its "Delete row"
  button was not pressed again.
- **Accepted risk:** a press whose effect is slower than about a second, or never shows in the window's
  text, is repeated once. The names in §1 keep that away from actions that matter most, but a name
  can mislead.
- In mouse mode the PC is not comfortable to use meanwhile; the setting says so.
- An open drop-down list of a WinForms app still can't be read, with or without the mouse. Setting
  its value directly works.
- `run_steps` and menu choices keep background input; in mouse mode the window only comes forward for
  a menu choice.
- **Revisit triggers:** a report of something done twice; cua-driver gliding the real pointer itself;
  users asking to choose the speed.

## Amendment (2026-12-14): "Use my mouse" removed

[ADR-0071](0071-spas-own-pointer.md) gives SPA a pointer of its own that shows where it acts
without touching the user's mouse, and the user decided that "Use my mouse" will not be used.
§2 and §4 no longer apply: the `computer_mouse` setting, the `--mouse` eval option and
`integrations/win32_mouse.py` are gone, and SPA never moves the user's pointer. §1 stands, with
**Bring a window forward when needed** as the only switch for the real click; §3 and §5 stand.
