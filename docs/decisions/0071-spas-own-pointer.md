# ADR-0071 — SPA's own pointer for computer use

- Status: Accepted
- Date: 2026-12-14
- Related: amends [ADR-0067](0067-using-the-real-mouse.md) §2 and §4 ("Use my mouse" removed);
  ADR-0014, ADR-0021, ADR-0023, ADR-0026, ADR-0059, ADR-0069

## Context

During computer use SPA presses controls in the background (ADR-0026). The user sees a window
change but not where SPA acted. The only visible pointer was the user's own mouse, moved by
**Use my mouse** (ADR-0067), and the user asked on 2026-12-14 that SPA use a cursor of its own.

The driver's cursor overlay was turned off on 2026-12-05 (ADR-0026 note): it glided to a point
the driver guessed while the input went to the control, and on one PC it stopped short of it.
Since ADR-0069 SPA knows each control's rectangle on the screen (`elements[].frame`, physical
screen pixels, checked against `window_bounds` on 2026-12-14).

## Options

- **A. The driver's agent cursor.** cua-driver 0.71.1 can draw a cursor per session
  (`set_agent_cursor_enabled`, `move_cursor` with window scope, `set_agent_cursor_motion`,
  `set_agent_cursor_theme`), without moving the real pointer. It needs the overlay on and a
  session on every call. It is drawn by a third-party process with its own look and motion, and
  it is the overlay that was turned off for pointing at the wrong place.
- **B. A pointer the companion draws.** A small window of the companion shows SPA's pixel-art
  pointer and glides it to the centre of the control SPA is about to press, from the rectangle
  SPA already has. The core sends one event per real action.
- **C. Only the real mouse.** Keep **Use my mouse** as the only visible pointer. It takes the
  user's mouse away and brings windows to the front.
- **B and remove "Use my mouse".** With a pointer of its own SPA has no reason left to move the
  user's mouse, and the user said on 2026-12-14 that it will not be used.

## Decision

**B, and "Use my mouse" is removed.** Presence belongs to the companion (ADR-0021, ADR-0059),
it is drawn from bundled assets (ADR-0014, ADR-0023), and it moves only on a real event
(AGENTS.md §3.6).

1. **Event.** Right before the driver presses, types into, or scrolls a control it found in
   the last read, the core sends `computer.pointer` with the window's `pid` and `window_id`,
   the control's screen rectangle from that read and the kind of action (`click`, `type`,
   `scroll`). A control without a rectangle gets no pointer. No field value, label or window
   title goes with it. After the action the core sends `computer.pointer` with
   `phase: "done"` and whether it worked.
2. **Window.** The companion draws an original 10×16 pixel arrow at ×2 in SPA's gold and navy,
   with a small badge while typing or scrolling. It sits in a small window (64×64 logical
   pixels; Windows may make it wider, which nobody sees) that is transparent, always on top,
   not in the taskbar, ignores the mouse (`set_ignore_cursor_events`), never takes the focus
   (`WS_EX_NOACTIVATE`, shown without activation) and is left out of screen captures
   (`WDA_EXCLUDEFROMCAPTURE`), so a screenshot the model sees never shows it. It glides to the
   control in about 0.3 s, shows a gold ring when the action worked and a red one when it
   failed, and hides about 1.5 s after the last action. Positions are physical pixels, so a
   scaled screen works.
3. **Setting.** **Show SPA's pointer** in Settings > Computer use, on by default
   (`computer_pointer`).
4. **Not used for anything else.** The pointer window is never a target, never part of a read,
   and never a reason to press. The driver lists every window whatever its style, so the core
   leaves "SPA pointer" of `spa-companion.exe` out of window lists, as it does private windows.
   A click-through window does not count as covering a control for a real click. The driver's
   overlay stays off (`--no-overlay`).
5. **"Use my mouse" is removed** (amends ADR-0067 §2 and §4, decided by the user on
   2026-12-14). SPA's pointer is the way to watch it work, so SPA never moves the user's mouse:
   the `computer_mouse` setting, the `--mouse` eval option and `integrations/win32_mouse.py` are
   gone, and an old `computer_mouse` in `config.json` is ignored. ADR-0067 §1, one real click
   when a press changed nothing, stays as it is.
## Consequences

- The user sees where SPA acts, and SPA never takes the user's mouse.
- A pointer that does not move means SPA did not act; one that moves always has an action
  behind it.
- One more window in the companion; it costs nothing while hidden.
- Checked on 2026-12-14 on a 125 % screen against a throwaway window: the tip landed on the
  control's centre, that window kept the focus, the point under the arrow belonged to the window
  below, and a screen capture showed the control without the arrow.
- Revisit if a later driver offers an overlay that takes SPA's rectangles exactly, or if the
  pointer window ever shows up in a read or a capture.
