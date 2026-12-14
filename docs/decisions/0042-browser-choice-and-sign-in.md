# ADR-0042: Choosing SPA's browser, and signing in to sites

- **Status:** Accepted
- **Date:** 2026-12-05
- **Related:** amends [ADR-0040](0040-browser-use.md) §1 and §2; [ADR-0017](0017-computer-use-perception.md),
  [ADR-0018](0018-memory-design.md), [ADR-0020](0020-packaging-distribution.md),
  [ADR-0026](0026-computer-use-cua-driver.md), [ADR-0031](0031-remote-mcp-servers-and-secrets.md)

## Context

ADR-0040 gave SPA one browser: Microsoft Edge (else Chrome), driven by Playwright with SPA's
own profile. The first preview turned up three problems with that:

- **Google refuses sign-in in a browser that software controls.** Google's page reads "This
  browser or app may not be secure", so a user could not sign in to Gmail in SPA's window.
- **Users want their own browser.** A user who works in Brave asked SPA to "open Gmail in
  Brave". SPA opened it in its own Edge window and the model said it had used Brave.
- **The model did not know which way to act.** Asked to play a song on YouTube Music in
  Brave, it used SPA's browser. Asked what was on the screen, it listed window titles.

Two other ways were considered:
- **Driving the user's everyday profile.** The browser must be fully closed first, SPA would
  see every account the user is signed in to, and recent Chrome and Brave block automation of
  the default profile. Rejected.
- **Hiding the automation from Google** (removing automation flags, faking browser
  properties). That is detection evasion, it breaks whenever Google changes its checks, and
  SPA does not do it. Rejected.

## Decision

1. **The user picks SPA's browser** in Settings → Browser:
   - The choices are **Automatic** (Edge, else Chrome, as before), **Microsoft Edge**,
     **Google Chrome** and **Brave**.
   - Only browsers found on the computer are offered. SPA finds them through Windows' App Paths
     registration and never downloads a browser.
   - Edge and Chrome start through Playwright's channels. Brave starts from its own
     installed program.
2. **Each browser gets SPA's own profile**, never the user's everyday one:
   - The folders are `browser` (Edge, kept from ADR-0040), `browser-chrome` and
     `browser-brave`, all in SPA's data folder.
   - The own-data rule keeps them away from every tool (ADR-0018).
   - **Clear browser data** and the uninstaller's preferences choice remove all three.
3. **Sign in to a site.** The Browser page has a button that closes SPA's controlled window
   and opens the chosen browser **as a normal program**, with no automation, on SPA's profile:
   - It opens at the address the user typed, if any. Google and other sites then see an
     ordinary browser.
   - While that window is open, SPA's browser tools wait and say why.
   - When the user closes it, SPA uses the same profile, with its cookies, under Playwright
     again.
   - Sites may still refuse automated use after the sign-in. SPA says so, and for Gmail an MCP
     server with OAuth (ADR-0031) is the dependable route.
4. **Results name the real browser.** Every page SPA's browser opens says which browser it is
   in and that it is SPA's own window. The model cannot claim another browser.
5. **A browser the user names.** When the user asks for a browser that is not SPA's (for
   example "in Brave" while SPA's browser is Edge):
   - SPA opens the page in that browser with `open_url` and its `browser` argument.
   - It works in that window like any other app, by its controls (ADR-0017), with the user's
     own sign-ins.
   - With computer use off, SPA can open the page there but not work in it.
6. **One rule for which way to act**, in the prompt and kept short so 2B models follow it too:
   - a website: SPA's browser;
   - a browser the user names: that browser's window, through computer use;
   - an app: its controls as text;
   - a screenshot: only when the user asks what is on the screen, or the text does not show
     what is needed;
   - a command: only when nothing else fits.

## Consequences

- Users choose the browser they trust, and SPA's actions stay apart from their everyday
  profile.
- Google sign-in works through a normal window. Whether Google keeps the session for
  automated use is up to Google; SPA does not try to hide that it is automated.
- Three profiles may hold sign-ins. Clearing data and uninstalling remove all of them.
- Revisit if Playwright supports Brave by channel, or if sites stop accepting automated
  sessions signed in this way.

## Note (2026-12-05): routing check on every local model

The rule was checked on Qwen 3.5 2B, 4B and 9B and Gemma 4 E2B and E4B (Q4 GGUF, llama.cpp).
Each got SPA's real prompt and tools and eight requests; only the first tool call was compared,
and nothing ran.

- Every model chose the right way for web research (English and Arabic), a website in SPA's
  browser, and "what is on my screen".
- For "play a song on YouTube Music in Brave", four models first called `launch_app` or SPA's
  browser. Three changes fixed four of five:
  - `open_url` names sites as examples and says how a named browser is set;
  - `launch_app` says websites go to `open_url`;
  - starting a browser with `launch_app` returns the `open_url` call that opens a site in it.

  The rule's line now says "never launch_app".
- "Make a .txt file with my shopping list" went straight to `write_file` on four models, even
  with the tool saying to ask first. The new-file check (ADR-0027 note) is what makes SPA ask,
  in both modes.

## Note (2026-12-05): search page

`html.duckduckgo.com` began answering SPA with a check for people instead of results, so
every `web_search` and `research` call said "No results". SPA now searches DuckDuckGo's lite
page (`lite.duckduckgo.com/lite/`), its official page for simple clients. A check page is
reported as such, with the way on for the user (search in SPA's browser and answer it there);
SPA never takes it for no results and does not try to get past it.

## Note (2026-12-05): named browsers, and downloads in the same step

- **A site the user asked for.** When the user's words ask for a website (they name a browser,
  give a web address, or say "website" or "site") and the model calls `launch_app` for an app
  that is not a browser (Qwen 3.5 2B started a desktop app with the site's name), the first
  such call is not run. The model is told to open the site with `open_url`, in the named
  browser if there is one, or to call `launch_app` again if the user really meant the app.
  This holds for any site; the tool descriptions no longer name example sites. Tools can give this kind of one-time hint from the user's own words
  (`steer`); the policy adds it only to calls it would allow or ask about, never to one it
  denies.
- **An app the user did not name (2026-12-06).** "Play some music" started Spotify, which the
  model picked. Now, when no word of the app's name is in what the user typed in the chat, the
  first `launch_app` call is not run: the model is told to ask which app they want, and to
  call again only if they named it in other words or told it to choose. The system prompt
  adds: never pick an app, website, file or person the user did not name; ask one short
  question with a few choices. On the local models, Qwen 3.5 4B and Gemma 4 E4B then ask
  which app; Qwen 3.5 2B still drifts, but the guard keeps it from starting an app. The card for
  starting a program now says "it starts a program on this computer" instead of "sensitive
  action".
- **Download links.** Clicking a link marked as a download now waits up to 30 s for the file
  to be saved before the click returns, so the result says what was downloaded. Before, the
  note arrived one step late, with the next call.

## Note (2026-12-07): signing in during a task

[ADR-0050](0050-sign-ins-during-a-task.md) offers the normal window from the task itself when a
page asks for a sign-in, and treats the first sign-in field (an account name, a passkey or a
one-time code) like a password field. The same ADR hides sign-in codes and tokens in addresses
and lists the sites signed in on SPA's profile in Settings > Browser.

## Note (2026-12-07): "in the browser" means SPA's browser

In real runs of a 0.2.0 report ("open a site in the browser and search it", in Arabic), Qwen 3.5
2B started Edge as a program, ran a web search, or opened the site and then searched the web
instead of the site. With browser use on:

- **The rule's line** says a website, or anything "in the browser", goes to SPA's browser with
  `browser_open`, not `launch_app` or `web_search`, and that a site is searched with its own
  search box.
- **One-time steers** (`steer`, from the user's own words) send these calls to `browser_open`
  instead, once each:
  - `launch_app` of any app, browsers included, when the user asked for a site or said
    "browser" and named no browser other than SPA's;
  - `open_url` when the user named no other browser;
  - `web_search` and `research` when the user said "browser".

  These read only the user's latest message, so a site asked for earlier in the chat, or a
  default app's name, does not steer a later request. A browser the user names other than
  SPA's still goes to `open_url`. With browser use off, nothing changes.
- The word lists for "browser" are in `shared/intents.py` (English and Arabic).
- **Note (2026-12-14):** the other way round, `browser_open` is steered to `open_url` once when
  the user's latest message names a browser other than SPA's, or asks for their own browser
  ("my browser", also misspelled, or "متصفحي"). Told "use mail from inside <browser>", a small
  and a large model both opened SPA's browser first.
- **Checked** with the routing check on all five local models: every "in the browser" request,
  in English and Arabic, reached `browser_open`, two of them after one steer. In three real
  runs of the reported request on Qwen 3.5 2B, all three used SPA's browser, but none finished
  the search on the site: the model went to a search engine instead, or stopped to ask.
