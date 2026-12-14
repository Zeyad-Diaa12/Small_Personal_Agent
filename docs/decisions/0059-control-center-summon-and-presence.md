# ADR-0059: The companion as control center: HUD, Summon and honest presence

- **Status:** Accepted
- **Date:** 2026-12-10
- **Deciders:** maintainer
- **Related:** [ADR-0013](0013-agent-event-contract.md), [ADR-0014](0014-companion-ui-tauri.md),
  [ADR-0017](0017-computer-use-perception.md), [ADR-0021](0021-character-design-direction.md),
  [ADR-0023](0023-companion-sprite-size.md), [ADR-0049](0049-chat-attachments.md),
  [ADR-0056](0056-adaptive-effort.md), [ADR-0057](0057-unrequested-copy-and-initiator.md)
- **Amends:** ADR-0013 (new events and fields), ADR-0017 (one text-only read of the selection
  at the user's keypress), ADR-0021 and ADR-0023 (new states and props), ADR-0049 (a third
  attachment kind)

## Context

Phase 6 of the roadmap makes the character the fastest way to use SPA. Three gaps stood out in
v0.3.1: the user cannot see what the running task is doing without opening the chat; starting a
task about something on screen means copying and pasting; and some companion states did not
match the core's real state (compaction showed nothing; a task the outcome check doubted still
looked "done"; approval cards did not say which model asked, local or cloud).

## Options considered

### Option A — a fuller chat window
- Pros: one place for everything.
- Cons: hides the character; no faster than today.

### Option B — a small HUD on the character, a summon hotkey, and a presence reducer
- Pros: glanceable; one keypress from any app; every look the character takes is derived from
  real events in one place.
- Cons: a global hotkey and reading another app's selection need care for privacy.

## Decision

Option B.

1. **Control Center HUD** next to the character: the running task and its last steps (from the
   agent snapshot's `steps`: tool, ok, verified, rung, duration), pending approvals, the active
   model and whether it is local or cloud, the memory SPA and its model use, the graphics
   memory in use on the computer, and what can be undone. CPU use is not shown: sampling it
   needs a running counter that the HUD has no need for yet.
2. **Global Summon** (`summon_shortcut`, default `Ctrl+Alt+Space`) brings the character to the
   cursor with a message box.
   - **Reading the selection is opt-in** (`summon_read_selection`, off by default). When on,
     the companion reads the selected text of the foreground window once, at the keypress, with
     UI Automation's `TextPattern` only: never the clipboard, never a synthetic copy, never a
     screenshot (ADR-0017). Password fields, private windows and the apps in
     `summon_excluded_apps` are never read; a read that takes too long is dropped.
   - **The selection is an attachment** (`kind: "selection"`, ADR-0049): at most one per
     message, at most 16,000 characters accepted by the core (the companion may read less; longer
     is cut, and the model is told), with the app
     name and window title (each at most 120 characters, stripped of quotes, angle brackets and
     line breaks). Its `meta` holds only app, title and length; the text never enters events,
     the audit log or the saved chat. The model sees it once, in the task's first message,
     inside `<selected_text source="…">`, made inert to SPA's own tags by `shield()`. A selection
     longer than one piece of the context is cut, never kept aside for `read_more`, whose results
     the saved chat would keep.
   - **Trust:** a selection is text written by others as far as SPA knows, and may be private,
     so the chat counts as tainted and private (ADR-0041). It is never the user's own words.
     The task's initiator is `summon` (ADR-0057).
3. **`presence.ts`**: one reducer in the companion turns core events into the character's
   state. Nothing else sets the character's look, and nothing is simulated (principle 6).
4. **New honest states and props**, drawn at 48×48 like the rest (ADR-0023): compacting (from
   the new `agent.compacting` event), thinking harder (from `agent.effort`, ADR-0056), unsure
   (a task whose `task.completed.outcome` is `unsure`), standby (ADR-0058) and a notice (an inbox
   item, ADR-0060).
5. **Event fields** (amends ADR-0013): `agent.compacting` while a summary is written;
   `task.completed.outcome` (`done` or `unsure`); `approval.requested.model_label`, `.cloud`
   and an optional `.preview` (up to 300 characters of the text the call would type or send).
6. **Consolidated Settings** with one `settings.patch` method that changes only the fields it
   names. New fields: `summon_shortcut`, `summon_read_selection`, `summon_excluded_apps`,
   `open_chat_on_approval` (off by default: approvals show in the HUD first).
7. **Dependency:** the companion's Windows build uses the `windows` crate (Microsoft, MIT or
   Apache-2.0) for UI Automation and the hotkey; it joins the dependency list (ADR-0022).

## Consequences

- One keypress starts a task about what the user is looking at, without the clipboard.
- A selection is a new way for outside text to reach the model; the taint rules (ADR-0041,
  ADR-0057) apply from the first step.
- Apps without UI Automation text support give no selection; Summon still opens and the HUD
  says the app does not share its selected text. The read starts at the focused control and
  checks a few of its parents in the same app, because in browsers and document apps the
  selection belongs to the document around the focus.
- **Revisit** if users want the selection kept in the saved chat, or if the HUD's polling of the
  snapshot costs measurable CPU.

**Note (2026-12-11, ADR-0062):** `companion.summon_shortcut` moved to
`companion.shortcuts.summon`, and the Summon key is edited in Settings → Shortcuts. An old value
is moved over when the settings load; `Alt+Space`, Windows-key and single-modifier combos become
the default. A new key is registered before the old one is released.

**Note (2026-12-11, Wave 2 zero-token HUD and post-task chips):** When Summon opens with an
opt-in text selection, deterministic code offers context chips (URL → Watch page, date/time →
Remind me, path → Watch folder, text → Find in allowed folders / Summarize locally); non-model
chips keep the local model in standby. After a task ends, at most one 0-token follow-up chip
(such as "Watch this" or "Check back in 10 min") may appear inside that task's own chat, never
pushed as a pop-up.
