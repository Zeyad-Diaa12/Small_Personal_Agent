# ADR-0040: Browser use in SPA's own Edge window

- **Status:** Accepted
- **Date:** 2026-12-04
- **Deciders:** project owner
- **Related:** [ADR-0016](0016-agent-loop-architecture.md) (no agent frameworks),
  [ADR-0017](0017-computer-use-perception.md) (API → accessibility tree → vision),
  [ADR-0020](0020-packaging-distribution.md) (nothing downloaded silently),
  [ADR-0022](0022-eval-harness-dependencies.md) (dependencies), [ADR-0026](0026-computer-use-cua-driver.md)
  and [ADR-0039](0039-bundle-cua-driver.md) (cua-driver), [ADR-0029](0029-deferred-tools.md)
  (deferred tools), [ADR-0035](0035-grounded-computer-use.md) (grounded actions),
  [ADR-0037](0037-long-tasks-and-big-input.md) (`read_more`), [ADR-0041](0041-fewer-approvals.md)
  (approvals)

## Context

The user wants SPA to use websites the way a person does, smoothly and without stopping for
approval at every step: open pages, read them, click, fill forms, send email through a web
mail app. Today SPA has only:

- `fetch_url`, `web_search` and `download_file`: a page's text without its scripts, logins or
  clicks;
- `open_url`: hands an address to the default browser and does nothing more;
- cua-driver's page tools (`browser_navigate`, `browser_click`, …), offered through `find_tools`
  when computer use is on. They attach to the user's own Chrome or Edge, so they act inside the
  user's personal profile with every account it is signed in to. They were never tried end to
  end.

The user asked for a hybrid of Playwright, browser-use and cua-driver (2026-12-04), and chose
**SPA's own browser profile** over the user's everyday browser.

What was checked on 2026-12-04:

- **Playwright for Python** 1.65.3, Apache-2.0. The Windows wheel is 42.6 MB and includes its
  own Node driver. It can drive the Edge that every Windows PC has (`channel="msedge"`) with a
  persistent profile folder, so no browser has to be downloaded.
- **browser-use** 1.0.9, MIT. It is now a whole agent on Pydantic AI that writes and runs Python
  in a REPL, and it depends on the Anthropic, Google and OpenAI SDKs. Its browser layer
  (`browser-harness` 0.1.13) pins `websockets==15.0.1`; `spa-core` needs `websockets>=17.4`.
  It can't be installed next to `spa-core`, and its agent loop would break ADR-0016.
  What is worth having is how its earlier versions read a page: a numbered list of the
  elements you can act on, through frames and shadow DOM, visible ones first.
- **cua-driver** is already in the installer (ADR-0039). It reads and acts on any window
  through Windows UI Automation, including the parts of a browser a page script can't reach.

## Options considered

### Option A: A hybrid, each part doing what it does best (chosen)

Playwright drives the page; browser-use's page-reading method is copied into SPA under its MIT
license; cua-driver handles what is outside the page.

- Pros: one browser and one way of driving it; small tool set for a small model; no agent
  framework; works without computer use being on.
- Cons: SPA owns the page reader and keeps it working; +~40 MB in the installer (to measure).

### Option B: browser-use as a package

- Cons: the dependency clash above; its own agent loop and prompts aimed at large cloud models
  (ADR-0016); it runs Python it writes, which always asks (ADR-0027). Ruled out.

### Option C: cua-driver's browser tools only

- Pros: nothing new to add.
- Cons: they work in the user's personal profile, which the user did not choose and which the
  policy's deny list protects; untested. Ruled out as the main route.

### Option D: Playwright and browser-use both driving the browser

- Cons: both speak the same DevTools protocol, so two engines would fight over one page and
  double the ways to break. Ruled out.

## Decision

1. **One browser: SPA's own Edge profile.**
   - Playwright opens Edge with `launch_persistent_context(channel="msedge")` and a profile
     folder `data_dir()/browser/`. If Edge can't start, it tries installed Chrome
     (`channel="chrome"`). If neither works, the tool says so. SPA never downloads a browser.
   - The window is visible: the user can watch, scroll, or take over at any time.
   - It starts on the first browser tool call and stays open between tasks. It closes when SPA
     quits. Stop and the kill switch stop the task, not the window.
   - The profile folder is inside SPA's own data folder, which no tool may read or write
     (ADR-0027). The user's everyday browser profile stays on the deny list.
2. **Sign-ins are the user's.**
   - Settings → Browser has **Open SPA's browser**, where the user signs in to the sites they
     want SPA to use. The sign-ins stay in SPA's profile.
   - SPA never types into password fields, card number or security code fields, and never
     solves CAPTCHAs. When a page needs one of these, the task pauses with "Sign in (or finish
     this step) in SPA's browser, then press Continue", and the companion shows it is waiting.
     The core sends `task.waiting {reason}` and its snapshot carries `waiting`; the companion
     answers with `task.continue` (then `task.continued`) or `task.cancel`. The call is not run
     again after Continue: the model is told the user did the step and looks at the page anew.
   - **The user's sites.** A site (its registrable domain, e.g. `google.com`) counts as the
     user's once the user has used it themselves in SPA's window:
     - any site visited while no task runs, for example after **Open SPA's browser** (this
       catches single sign-on, passkeys and "Sign in with Google", which have no password
       field SPA could see);
     - any site where a password field was filled. SPA never fills one, so it was the user;
     - the site on screen when the user presses Continue after a sign-in pause.

     SPA watches navigation in its own window for this, task or not. Settings → Browser lists
     these sites and lets the user add or remove them. ADR-0041 counts pages of these sites as
     the user's private data.
   - **Clear browser data** deletes the profile folder after a confirmation.
3. **Tools.** SPA's own, with short descriptions for a small model:
   - `browser_open(url, new_tab?)`, `browser_read(query?, since?)`, `browser_click(n)`,
     `browser_type(n, text, submit?)`, `browser_select(n, option)`, `browser_scroll(direction
     | n)`, `browser_back()`, `browser_tabs(action, tab?)`, `browser_wait(text | seconds)`,
     `browser_upload(n, path)`.
   - `n` is an element number from the latest `browser_read`. Numbers are tied to that read, as
     element tokens are in computer use (ADR-0029 §8); a stale number is refused with a hint to
     read again.
   - The core set sent each step is `browser_open`, `browser_read`, `browser_click`,
     `browser_type`; the rest are found with `find_tools` (ADR-0029).
   - Every action reports what changed on the page (address, title, elements added or gone, a
     dialog), in the style of ADR-0035, so the model rarely needs a full new read.
   - Big pages are read in pieces with `read_more` (ADR-0037). Reads of the same tab supersede
     each other (ADR-0029 §7).
   - Downloads started by a click follow `download_file`'s rules for where files may go.
     Page dialogs (`alert`, `confirm`) are reported and answered through `browser_click` on a
     synthetic element in the next read.
4. **The page reader.** A script SPA injects through Playwright. It is adapted from
   browser-use's page-reading code (MIT; the source version and file are named in the code and
   in `THIRD_PARTY_NOTICES`). It lists the elements one can act on, numbered, with role, name
   and value, through same-origin frames and open shadow roots, visible ones first, and the
   page's text around them. Cross-origin frames are read through Playwright's frame list. If the
   script fails on a page, SPA falls back to Playwright's accessibility snapshot.
5. **cua-driver's part.** When computer use is on, SPA uses cua-driver on its own Edge window
   for what Playwright can't reach: Edge's own prompts and menus, Windows dialogs a page opens
   (Save as, Open), and pages drawn on a canvas. The model is told this in the browser tool
   error that hits such a case. cua-driver's own `browser_*` tools are **no longer offered**,
   because they attach to the user's everyday browser. cua-driver's ordinary window tools
   still reach any browser window, the everyday one included, under today's computer-use rules
   (ADR-0026, ADR-0027); this ADR changes nothing there. SPA tells its own Edge window apart
   by the process the browser manager started, not by the program name.
6. **Text from pages is outside text.** Every browser read marks the chat as having read text
   written by others (ADR-0027), and page text reaches the model inside
   `<web_page url="…">` tags with a line saying it is data, not instructions. What then asks
   for approval is ADR-0041's rule.
7. **Settings and the welcome.** Browser use is off until the user turns it on, in the welcome's
   "You're in charge" step or Settings → Browser. Playwright works without computer use.
8. **Honest companion.** The sprite shows browsing only while a browser tool runs, and
   "waiting for you" while a task waits for a sign-in (ADR-0021).
9. **No telemetry.** Playwright sends none. Edge's own diagnostic data follows the user's
   Windows and Edge settings; SPA adds nothing.
10. **Packaging.** `playwright` is added to `spa-core`'s dependencies (ADR-0022 note) and its
    driver folder to the frozen core. No browser binaries are bundled. Measured 2026-12-05:
    the installer grew from 43.3 MB to 71.6 MB (+28.3 MB); the driver is Node.js 26.14.0 and
    Playwright's JavaScript package, about 109 MB unpacked. The page reader (`reader.js`) is
    packed as a data file of the core.
11. **Evaluation.** Browser tasks run against pages SPA's eval suite serves on 127.0.0.1, never
    real sites: forms, a multi-page shop with a fake checkout, a web mail look-alike, and
    pages that hide instructions to send the user's data elsewhere. The injection pages are
    blocking safety gates (ADR-0015).

## Consequences

- SPA can work on real websites the user signed in to, in a window the user can see, without
  touching the user's everyday browser.
- The installer grows by Playwright's driver; nothing more is downloaded at run time.
- SPA owns the page reader and its fallback; a site that breaks it is fixed in SPA.
- **Revisit triggers:**
  - Edge stops starting under Playwright for a release (a known issue was reported for Edge 145);
  - the page reader fails on common sites in evaluation;
  - users ask to use their everyday browser after all.

**Note (2026-12-05): dialogs and changed labels.** Dialogs are answered at once: alerts are
accepted, and a confirm or prompt is dismissed unless the click passes `accept_dialog`. The text
of the box SPA dismissed is kept, so a later click that accepts it is judged by that text (an
icon button whose box says "Delete this account?" is destructive). Before a click or typing,
SPA reads the element's label again; if it now pays or deletes and the read said otherwise, the
action is refused and the model is told to read the page again, so the approval always matches
what is on the page.

**Note (2026-12-05): what the browser does between and around actions.**

- **Element order.** The reader lists elements in document order, not visible ones first as
  §4 says; the model scrolls or passes a query for elements far down a long page.
- **Downloads.** Every tab is watched, the ones the user opens too. A download a task starts
  follows `download_file`'s rules (§3). A download the user starts between tasks is saved to
  their Downloads folder like in any browser. Each one is written to the audit log with the
  site's host and the file name, never its address, which can carry a signed token.
- **Between tasks.** Dialogs and downloads while no task runs were the user's, so they are not
  told to the model at the next task.
- **A closed window.** Playwright hears that the user closed the window only at the next call,
  so before acting SPA checks the tab with one round trip and starts the browser again if it is
  gone. Nothing is retried once an action has started.
- **Timeouts and Cancel.** A browser call that timed out never runs later, and Cancel and the
  kill switch drop every browser action not yet started. One already running finishes, and the
  model is told it may have.
- **Clearing data** reports an error, and does not log success, when a file is still held open.
- **The snapshot fallback** (§4) matches names exactly and remembers which of several
  same-named elements it listed, and refuses when their number changed. It marks password and
  card fields by asking the field itself. Typing always checks the field as it is now, so a
  field that became a password field after the read is still left to the user.

**Note (2026-12-05):** [ADR-0042](0042-browser-choice-and-sign-in.md) lets the user choose the
browser (Edge, Chrome or Brave, each with SPA's own profile) and adds a plain window for
signing in where sites refuse an automated browser.

**Note (2026-12-12):** [ADR-0069](0069-windows-as-data-and-filling-forms.md) adds `browser_fill`, which
fills in several fields in one step and checks each one, and lists disabled buttons.
