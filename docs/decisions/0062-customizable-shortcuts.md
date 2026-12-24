# ADR-0062: Customizable shortcuts

- **Status:** Accepted
- **Date:** 2026-12-11
- **Deciders:** maintainer
- **Related:** [ADR-0012](0012-permission-approval-policy.md), [ADR-0014](0014-companion-ui-tauri.md),
  [ADR-0051](0051-per-tool-approval-overrides.md),
  [ADR-0059](0059-control-center-summon-and-presence.md)
- **Amends:** ADR-0059 (`companion.summon_shortcut` moves to `companion.shortcuts.summon`),
  ADR-0051 (`Ctrl+Alt+Shift+K` is the default stop key, no longer a fixed one)

## Context

SPA has two global keys: Summon, which the user could already change, and the kill switch
`Ctrl+Alt+Shift+K`, which was fixed. When another app holds a key, Windows refuses it. A fixed
stop key that another app already holds leaves the user with no stop key, and SPA showed the
failure as a red message inside the chat. The Summon editor also released the old key before it
tried the new one, so a failed change could leave no key at all. The in-app keys (`Ctrl+K` for
Settings search, `Esc` to close a panel, `Tab` to complete a `/` command, Enter to send) were
fixed too, and spread across three pages.

## Options considered

### Option A — keep the stop key fixed; only move the Summon editor
- Pros: nothing new to keep safe.
- Cons: a user whose stop key is taken by another app has no way to fix it.

### Option B — every SPA action rebindable, the stop key with guard rails
- Pros: one Shortcuts page; a taken key can be fixed in one click; the stop key keeps working.
- Cons: the stop key needs extra rules so it can never end up empty or released early.

## Decision

Option B.

1. **One settings block.** `companion.shortcuts` holds `summon` (default `Ctrl+Alt+Space`),
   `stop_all` (default `Ctrl+Alt+Shift+K`), `search_settings` (`Ctrl+K`), `close_panel` (`Esc`),
   `complete_command` (`Tab`) and `send_with` (`enter` or `ctrl_enter`). `""` means not set; it
   is refused for `stop_all`. An old `summon_shortcut` is moved into `shortcuts.summon` when the
   settings load; an old value the new rules refuse (for example `Alt+Space`, a Windows-key or a
   single-modifier combo) becomes the default.
2. **One key grammar.** Modifiers in the order `Ctrl`, `Alt`, `Shift`, joined with `+`, then one
   key named from `KeyboardEvent.code` (`A`, `0`, `F5`, `Space`, `Esc`, `Up`, `BracketLeft` …).
   No Windows key. The companion's Rust `shortcuts::check` holds the full rule set (no
   Windows-reserved combos, keys that work everywhere need two of Ctrl, Alt and Shift, no F12 for
   them, in-app keys need a modifier or an F-key, no text-editing keys); the core checks only the
   structure and accepts everything the companion accepts. Both share one table of test cases.
   An action's own default always passes, which is how `Esc` and `Tab` exist.
3. **Register before release.** Every change to a global key is staged first: the new key is
   registered while the old one stays live. Only after the core has saved it does the companion
   switch to the new key and release the old one; on failure the staged key is released and the
   old one keeps working. No two actions ever share a key.
4. **Stop everything always has a key when one can be had.** It can't be turned off. The
   companion keeps the stop key in a small cache file (`shortcuts.json` in SPA's data folder) so
   it is live at startup before the core runs. It tries the cached key, then the default, then a
   free key it finds by trying a few others; a key found this way is used for this session only
   and is never saved as the user's choice. The core's saved value wins once it is read.
5. **Taken keys are explained, not hidden.** A key another app holds is reported with a short
   code (`taken`, `refused`, `invalid`, `in_use_by_spa`), never the library's error text, together
   with up to three free keys SPA found on this PC. A startup failure shows as a notice above the
   character and in Settings, never as a chat message.
6. **ADR-0012 §6 still holds.** Whatever the key state, the tray's "Stop the agent" item and the
   Stop buttons in the chat, the HUD and the character menu stay. There is no task gate and no
   press-to-confirm: a successful registration is the proof that the key works.

## Consequences

- A user whose stop or Summon key is taken by another app can pick a free one in one click.
- The tray label and every place that names the stop key read the live key.
- The core config stays the source of truth; the companion caches only the stop key.
- **Revisit** if more global actions are added (each is one table row plus a handler branch), or
  if macOS or Linux need a different modifier set (ADR-0005).
