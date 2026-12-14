# ADR-0029: Large tool sets, loaded on demand

- **Status:** Accepted
- **Date:** 2026-12-02
- **Related:** extends [ADR-0026](0026-computer-use-cua-driver.md) (computer use through
  cua-driver) and [ADR-0011](0011-tool-description-format.md) (tool descriptions); every tool
  still goes through [ADR-0012](0012-permission-approval-policy.md); the context budget is that
  of [ADR-0016](0016-agent-loop-architecture.md) and [ADR-0028](0028-chat-compaction.md)

## Context

ADR-0026 offered 13 of cua-driver's tools and hid the rest. The user asked for all of them,
without flooding the context. cua-driver 0.71.1 has 63 tools. Their descriptions and schemas
together are about 105k characters, roughly 35k tokens, more than twice a 16k context. Even
SPA's own short descriptions for all of them would cost several thousand tokens on every step.

A computer-use task also reads the same window again and again. Each read stays in the
conversation, so ten reads of a window cost ten trees, though only the newest is useful.

## Options considered

### Option A: A small core set, the rest loaded on demand by a finder tool (chosen)

- Pros: the model sees about 10 computer-use tools per step; every other tool stays one call
  away; each loaded tool is still a real tool with its own risk, policy check and audit entry.
- Cons: one extra step when the model needs a tool outside the core set; a small model must
  learn to call the finder.

### Option B: Send every tool every step

- Cons: does not fit in the context.

### Option C: One generic "call any cua-driver tool by name" tool

- Pros: one spec.
- Cons: the policy would see one tool with one risk; per-tool risks, grants and audit entries
  are lost. Rejected for that reason (ADR-0012).

### Option D: Pick tools for the model by embedding search over the request

- Cons: needs an embedding model; wrong guesses are invisible to the model. Kept as a later
  option if the catalog grows a lot.

## Decision

**Amendment 2026-12-12.** Keep large external catalogs within the same deferred tool mechanism.
Use deterministic word matching over names, groups and descriptions for discovery. Show the
namespaces available to search, require qualification for ambiguous short names, and offer
corrections to invalid calls without executing guesses. Keep the active tools and loaded
definitions subject to the existing policy and context budgets.

**Amendment 2026-12-13.** Page long listings at complete tool boundaries. Match service and
action terms together and show required arguments so the next call needs less guesswork.
Use the same catalog for discovery and execution after task-specific exclusions. When a call
fails validation give a bounded field path and schema guidance. Never repair and execute
arguments on the model's behalf.

1. **Deferred tools.** A `Tool` can be marked `deferred`, with a `group` for the catalog.
   Deferred tools are known to the controller and the policy, but their specs are not sent
   to the model until it loads them.
2. **`find_tools`.** Whenever any tool is deferred, the controller adds a read-only
   `find_tools` tool:
   - with no arguments it lists the deferred tools by group, one line each (capped at
     3,500 characters);
   - `query` filters the list by words in the name, group or description;
   - `load: [names]` makes those tools available for the rest of the chat (see the note
     below). Short names (`zoom` for `computer__zoom`) work too.
   Loading changes nothing about permissions. A new chat starts with nothing loaded.
3. **cua-driver's catalog** (`integrations/cua_tools.py`):
   - Every tool SPA knows has a hand-written risk, a short description (at most about 200
     characters), the arguments the model may set, and a group.
   - The **core set**, sent every step: `list_apps`, `list_windows`, `get_window_state`,
     `run_steps`, `click`, `type_text`, `set_value`, `press_key`, `hotkey`, `scroll`.
   - All other known tools are deferred.
   - A tool SPA has never seen (from a newer driver) is deferred with risk *unknown*, so it
     asks in Manual mode and is treated as untrusted in Auto mode (ADR-0027). Its description
     is the driver's first sentence, clipped.
4. **Held back** (never offered to the model, shown in Settings with the reason):

   | Tool | Why |
   |---|---|
   | `set_config` | could turn telemetry or update checks back on |
   | `check_for_update` | a network call; SPA never updates the driver |
   | `install_ffmpeg`, `install_extension` | download or install software |
   | `start_recording`, `stop_recording` | write screen captures to disk (ADR-0017) |
   | `replay_trajectory` | re-runs recorded actions |

5. **Running code still asks** (ADR-0027). These count as running code
   (`integrations/code_hosts.py`):
   - `run_script`, always;
   - `launch_app` given a shell, a terminal, an interpreter or script host (by name or by a
     word of its name, such as "Python 3.13"), a path, or a non-web URL;
   - keyboard input (`type_text`, `set_value`, `press_key`, `hotkey`) and double-clicks aimed
     at a program that runs what it is given: shells and interpreters, the Run dialog, Start
     search, File Explorer and Task Manager. Windows itself is asked which program owns the
     window;
   - the Windows key alone or with R, X, S or Q (Run, the power-user menu, search).

   `run_steps` is checked step by step. Its steps may only use the driver's action tools
   (click, typing, keys, scroll, drag, cursor) and the reads `get_window_state` and `zoom`.
   SPA refuses any other step itself, whatever the driver accepts, and strips hidden
   arguments (such as `screenshot_out_file`) from each step.

   Apps can still reach code through their own menus; Auto mode trusts those GUI actions
   (ADR-0027), and the activity log shows every one.
6. **Privacy** (ADR-0017 §3):
   - List outputs pass through the private-window filter.
   - Targets named in `run_steps` steps (app or window) are checked like ids.
   - A full-screen read (`get_desktop_state`) is refused while a private window is visible.
   - Screenshots stay off: SPA forces `include_screenshot` off and caps tree size and depth.
     Until the model can see images (ADR-0030), image results carry a note saying so.
7. **Superseded reads.** A tool may name a *supersede key* for a call. Within a task, a newer
   result with the same key replaces the older result with a one-line note. For cua-driver,
   reads of the same window (`get_window_state`) and of the browser page supersede each other.
   (Note, 2026-12-05: cua-driver's browser group is now held back, since web pages go through
   SPA's own browser, [ADR-0040](0040-browser-use.md) §5. Its deferred tools are in the
   `browser` group, and `browser_read` supersedes older page reads.)
8. **Element tokens.** cua-driver 0.71 addresses a control as `element_token`
   (`"<snapshot_id>:<N>"`). The model still passes a plain `element_index`; SPA builds the
   token from the newest snapshot of that window. With an older driver SPA passes
   `snapshot_id` as before.

## Consequences

- All of cua-driver is usable while a step carries about 10 computer-use specs.
- Measured on 2026-12-02 with cua-driver 0.71.1 (56 tools offered):
  - The core set plus `find_tools` is about 6,900 characters of specs. Offering all 56 with
    SPA's short descriptions would be about 28,800, and the driver's own descriptions about
    105,000.
  - Qwen 3.5 4B, Auto mode, "use Calculator to work out 23 times 4": 12 steps, right answer.
    The first step's prompt was 4,771 tokens. Each re-read of the window added about 300
    tokens net instead of about 1,200, because the older read was replaced.
- Store apps such as Calculator show their window under `ApplicationFrameHost`, so
  `list_windows` filtered by the app's name finds nothing. SPA then returns the windows whose
  title matches the name.
- A model that never calls `find_tools` simply works with the core set.
- The catalog needs updating when cua-driver adds tools; until then new tools are deferred and
  ask (Manual) or are treated as untrusted (Auto).
- **Revisit triggers:**
  - other MCP servers grow large enough to need deferring (the mechanism is generic);
  - models stop finding tools reliably through the finder;
  - cua-driver changes its addressing again.

**Note (2026-12-02): loaded tools stay for the chat.** llama-server reuses the part of a request
it has already read only while the start of the request stays the same, and the tool list comes
first. Measured with Qwen 3.5 4B and Gemma 4 E4B: adding one tool to the list made the server
read the whole request again (about 4,500 tokens). So:

- A loaded tool stays loaded until the chat changes, at most 16 (the oldest goes first). Before,
  every new task dropped it, and the next task was read again from the start.
- Loaded tools go at the end of the list, in load order.
- SPA's built-in tools are not deferred. Hiding the rarely used ones would save about 300 tokens
  per request, but each load would cost a full re-read of the chat, which takes far longer on a
  computer without a GPU.
- Replacing an older window snapshot with a stub costs a re-read of what follows it (about 1,600
  tokens in the probe). It stays, because a stale snapshot can mislead the model about which
  control is which.

**Note (2026-12-03, ADR-0035):** `computer__run_steps` left the core set. A 4B model looped on
its step format in the real-app suite; it is loaded through `find_tools` like the other
deferred tools.

**Note (2026-12-05):** `computer__get_desktop_state` joined the core set. Asked what was on the
screen, a model listed window titles, since the screenshot had to be found first. Without
vision it says the model cannot see images and offers to read the windows.

**Note (2026-12-12, ADR-0069):** `computer__list_apps` and `computer__hotkey` left the core set, and
`computer__fill` takes the place of `set_value` in it.
