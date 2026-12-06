# ADR-0044: Default apps and sites for kinds of tasks

- **Status:** Accepted
- **Date:** 2026-12-06
- **Deciders:** project owner
- **Related:** [ADR-0012](0012-permission-approval-policy.md),
  [ADR-0028](0028-chat-compaction.md) (stable system prompt),
  [ADR-0036](0036-about-you-and-saved-facts.md) (profile, saved facts, Undo),
  [ADR-0041](0041-fewer-approvals.md), [ADR-0042](0042-browser-choice-and-sign-in.md)
  (the note on apps the user did not name)

## Context

"Play some music" started Spotify, which the model picked (reported 2026-12-06). SPA now asks
which app when the user did not name one (ADR-0042 note). Asking every time is tiring,
though. The user wants to set a default app once for a kind of task (music, email, …), in
Settings or by agreeing when SPA offers to keep a choice. After that, "play some music" goes
to their choice without a question.

How people actually do these tasks matters here. Music is often a website in a browser, such
as YouTube Music in Brave, and email is often Gmail in a browser. So a default has to be able
to point to a website as well as to an app.

## Options considered

### What a default can be
- **A. App or website** (a website optionally in a named browser).
  - Covers web apps like Gmail and YouTube Music.
  - It needs a browser field, and SPA has to tell apps and sites apart.
- **B. Apps only.**
  - Simpler, but it misses how the user actually listens to music and reads email.

### How SPA keeps a choice made in a chat
- **A. Ask, then save with Undo.** SPA asks whether to keep the choice, saves it when the user
  says yes, and the chat shows the change with Undo. This is the same policy as saved facts
  (ADR-0036): no card in a chat that read only the user's words, and a card once it has read
  text written by others.
- **B. Always a card.** Safer, but it adds a click for something the user just asked for.
- **C. Settings only.** SPA can't help keep the choice, so the user repeats themselves.

### Where to store defaults
- **A. In `memory.db`, next to the profile.**
  - SPA itself may save a default (only the user changes `config.json`, ADR-0012 §7).
  - Forget everything, pause and export already cover `memory.db`.
- **B. In `config.json`.**
  - A tool would then change settings, which ADR-0012 §7 rules out.

### Where to edit defaults
- **A. A "Default apps" page** under Your data.
- **B. A section of About you.** The page is already long.

## Decision

A in each case. The user chose these options on 2026-12-06.

1. **Format.** A default maps a task name to an app or a website:
   - The task name: at most 40 characters, one line, unique without regard to case.
   - An app: its Start-menu name, as `launch_app` takes it, at most 80 characters.
   - A website: an http(s) address of at most 200 characters, with an optional browser. The
     browser is one of those `open_url` accepts (Edge, Chrome, Brave, Firefox); with none, the
     default browser opens it.
   - The same secret check as profile fields applies, and there are at most 30 defaults.
2. **Starter tasks.** The page shows empty slots for Email, Music, Video, Notes, Chat,
   Calendar, Maps and Web browser. The user can add any other task name. Only defaults that
   are filled in are stored.
3. **Storage.** A `defaults` table in `memory.db`.
   - Forget everything deletes the defaults along with the profile and facts.
   - When "Use memory" is off, the defaults the user typed are still used, like the profile.
     SPA's tool for saving them is not offered while memory is off.
4. **In the prompt.** The filled-in defaults go at the end of the system prompt, before
   `<about_user>`:
   - as a short `<default_apps>` block, shielded like the profile;
   - with the rule: use the default when a request fits its task; the user's own words win;
     a request that fits no default still asks which app.

   Changing a default rewrites the system prompt, so the chat is read again once (ADR-0028),
   as when the profile changes.
5. **Keeping a choice.** The rule continues: when the user picks an app or site for a kind of
   task that has no default, SPA asks once whether to use it for that task from now on.
   - On yes, it calls `set_default_app(task, app | url, browser)`, a tool with the `memory`
     side effect, so the ADR-0036 policy applies.
   - The chat shows "Saved: Music → Spotify" with **Undo**.
   - Only the user removes a default, in Settings.
6. **The "did not name" guard** (ADR-0042 note) counts the apps in the defaults as named, so
   "play some music" with Music → Spotify starts Spotify without a question.
7. **API.**
   - `defaults.list`: the defaults and the starter tasks.
   - `defaults.set` and `defaults.delete`: changes from Settings.
   - Changes reach Settings and the chat as `memory.changed`.

## Consequences

- Vague requests get faster after the first time: one question, one "yes", then never again.
- Like profile edits, a changed default costs one re-read of the chat on local models.
- A web page could try to make SPA save a default. Once a chat has read outside text, saving
  asks with a card, and a saved default can only send the user to an app or site, never run
  anything new without the usual checks.
- **Revisit triggers:**
  - Users want more than one default per task, such as work email and home email.
  - Defaults should carry more than an app or site, such as an account, a playlist or a folder.
  - Small models keep ignoring the defaults in the prompt.
