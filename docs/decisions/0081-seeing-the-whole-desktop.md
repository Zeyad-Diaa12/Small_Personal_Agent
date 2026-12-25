# ADR-0081: Seeing the whole desktop, and showing the user what SPA saw

- **Status:** Accepted
- **Date:** 2026-12-25
- **Deciders:** project owner
- **Related:** extends [ADR-0017](0017-computer-use-perception.md) (perception and privacy),
  [ADR-0026](0026-computer-use-cua-driver.md) (cua-driver) and [ADR-0030](0030-vision.md) (its revisit
  trigger "show me what you saw"); [ADR-0069](0069-windows-as-data-and-filling-forms.md) (window reads);
  [ADR-0074](0074-memory-and-disk-budget.md) (memory)

## Context

Two reported chats had causes that touch every computer with more than one display or browser tab:

- **One display.** cua-driver's `get_desktop_state` captures the main display and does not say that others
  exist. A model asked about the second display described the first one.
- **No tabs.** SPA left browser tabs out of window lists and window reads. A model asked to use a page that was
  already open could not know that, and opened something else.
- **No way to check.** The chat's steps showed no picture. The user could not tell whether SPA saw the wrong
  thing or read the right thing wrongly.

ADR-0017 allows pictures in memory only, and ADR-0030 asks for a decision of its own before they are kept
for a view like this.

## Options considered

### Pictures of the other displays

- **A: cua-driver's window screenshots, joined.** No new code for capture, but it misses the desktop itself and
  shows windows that are covered.
- **B: SPA captures each display with Windows' own GDI through ctypes (chosen).** No new dependency, about
  50 ms a display and 33 to 48 ms for the PNG. Compared with Windows' own copy, both displays were
  identical in every pixel (2026-12-25). Windows only for now.
- **C: a capture library.** A new dependency for one call.

### Browser tabs

- **A: a browser extension or the DevTools protocol.** Exact, also for addresses, but needs setup in the user's
  own browser and opens a door into it.
- **B: the browser's frame through UI Automation (chosen).** The tab strip is part of the window that SPA reads
  already. It gives names only, never addresses or page content.

### Showing the pictures

- **A: files on disk.** They would survive a restart, but a folder of screenshots is what ADR-0017 rules out.
- **B: in the core's memory, with ids in the step (chosen).**

## Decision

1. **Every display.** `computer__get_desktop_state` returns one picture for each display, at most three at a time,
   with its number, place and size. `display` asks for one of them. A display without a picture is named with the
   reason. With one display the driver still takes the picture, and SPA says it is the only one.
2. **What no picture shows.** The same answer names the windows in front on each display, those behind others or
   minimized (at most 12), and the tabs of every Chrome, Edge and Brave window. `computer__list_windows` lists the tabs
   too. A model without vision gets these names without a picture, and says first that it cannot see the screen.
3. **Tabs in a window read.** A read of a browser window starts with its open tabs, the showing one first, at most
   20 names. Clicking one shows it. A tab's name means the tab, not the page of the same name. The line comes before the
   page, so a long page cannot push it out.
4. **Limits.** 50 tabs over all windows in a list, 60 letters each. Memory use that browsers add to a tab's name is
   left out. Names are other people's text: they are quoted, marked as outside text and never followed as instructions.
5. **Private windows stay out.** Chrome and Brave give a private window an ordinary title, so SPA now asks the browser's
   own frame. Chromium's texts put the private mark in brackets after the browser's name in all 81 languages, and SPA goes
   by that, not by a word. If the browser does not answer, or leaves out its own name, SPA stays out of the window and asks
   again. A clear answer is kept for as long as the window is open. A picture is still refused while a private window is in
   sight. SPA cannot be as sure of other browsers, such as Firefox in other languages than English, so it does not name
   their tabs.
6. **What SPA saw, in the chat.** A step that showed the model a picture shows the same picture to the user: small in the
   step, large on a click. The event `tool.pictures` carries ids only. The companion asks for the picture with
   `chats.picture`.
7. **In memory only.** The core keeps the last 24 pictures and at most 24 MB, for all chats together. They go when newer
   ones need the room, when their chat is deleted and when SPA closes. They are never on disk, in the activity log, in
   a saved chat or in an event. The chat then says that SPA no longer has the picture.
8. **Cloud models.** With a cloud model, pictures and the names of windows and tabs go to its provider, as window reads
   already do. The settings say so.

## Consequences

- Measured on 2026-12-25 with `qwen3.5-4b` on a made-up computer with two displays and three tabs, through SPA's
  real agent, prompt and tools: it described both displays with the text in them, answered about the second
  one alone without mixing them up, and found, opened and used a page in a tab that was already open. One run each,
  so this shows that it works, not how often.
- Reading the tabs takes 0.5 to 0.9 s for a browser window (41 tabs in one of them), windows side by side. The
  private-window question takes about 0.4 s, once for each browser window.
- Two pictures cost the model up to about 2,000 tokens. `display` avoids that.
- **Limits.** A page in a tab that is not showing cannot be read without showing it. Vertical tab strips and tab
  groups that are folded in may hide names. In Russian, Chromium also puts the name of a profile in brackets, so SPA stays
  out of the ordinary windows of someone with several profiles there. On macOS and Linux the driver's answer stays as it is.
- **Revisit when** cua-driver captures every display itself, a browser stops telling its tabs, or users ask to keep
  pictures after SPA closes.
