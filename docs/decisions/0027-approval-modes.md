# ADR-0027: Manual and Auto approval modes

- **Status:** Accepted; amended by [ADR-0041](0041-fewer-approvals.md) (deleting asks in Auto; the outside-text guard narrowed)
  and [ADR-0066](0066-one-approval-per-app-and-asking-the-user.md) (one answer per app)
- **Date:** 2026-12-02
- **Related:** amends [ADR-0012](0012-permission-approval-policy.md) (permission policy) and
  principle 3 of [AGENTS.md](../../AGENTS.md) (approval gates);
  [ADR-0026](0026-computer-use-cua-driver.md) (computer use)

## Context

After using the first preview, the user found the approval cards too frequent. Clicking, typing
and file changes ask every time unless "always allow" is set tool by tool. The user asked for
an "always allow" mode, with two modes: Manual and Auto. In Auto mode they chose to be asked
only for **shell commands and payments**.

AGENTS.md principle 3 said destructive actions always require approval. Auto mode changes that
for a user who opts in, so this ADR amends the principle. The risks that remain:

- **Prompt injection:** a web page, an email open in another app, or a file can tell the model
  to delete, send or change things. In Auto mode nobody would see it happen.
- **Code execution:** opening an executable, script or macro document runs code, just like a
  shell command. If Auto allowed those, the "ask for shell" rule would mean nothing.
- **Self-protection:** a tool that may write SPA's own settings could grant itself permissions,
  and one that may delete the audit log could erase its own trail.

## Options considered

### Option A: Auto approves everything except shell and payments, with guards (chosen)

- Pros: as few prompts as the user asked for, and the guards cover the specific ways it can go
  wrong.
- Cons: the policy has more rules to explain.

### Option B: Auto approves everything except destructive actions

- Pros: simpler, and closer to the original principle.
- Cons: the user explicitly chose fewer prompts than this.

### Option C: A per-tool "always allow" only (the status quo)

- Cons: this is what the user found annoying.

## Decision

A setting `approval_mode` is either `manual` (the default) or `auto`. It is changed only by the
user, from the chat's mode switch, the Tools settings page, or `config.json`. Nothing the model
reads or says can change it (ADR-0012 §7). Every check runs in this order:

1. **Deny, in both modes:**
   - protected system folders and other users' data;
   - secrets (keys, credential stores, browser profiles);
   - SPA's own data folder: settings, chats, memory and the audit log. This one is new and
     applies to every tool that writes.
2. **Ask every time, "Allow once" only, in both modes:**
   - payments;
   - anything that can run code: `run_command`, and `open_path` on any file type that isn't
     known to be safe (executables, scripts, shortcuts, macro documents). Tools say so with
     `Tool.executes`.
   - writing where files run by themselves later: Startup folders, PowerShell and shell
     profiles, git hooks, LaunchAgents and autostart folders. A file written there runs
     code just as surely, only later.
3. **Auto mode allows everything else, with two exceptions:**
   - Tools from an MCP server the user added, whose risk is not set, still follow the Manual
     rules unless the user marked that server "Trusted in Auto mode".
   - Once a chat has read text written by someone else, actions that cannot be undone,
     always-ask tools (memory writes) and changes outside the allowed folders ask again,
     "Allow once" only. Such text comes from web
     pages, the clipboard, other apps' windows, MCP servers, or files outside the allowed
     folders. Tools that return such text set `Tool.untrusted`; reading a file outside the
     allowed folders counts too. The card says why.
4. **Manual mode:** the ADR-0012 rules, unchanged.

The audit log records `approved_by: "auto"` for actions Auto mode allowed, and every mode
change.

## Consequences

- In Auto mode, deleting files, moving and overwriting them, closing apps and driving windows
  happen without asking, as the user asked. Recovery depends on the Recycle Bin and on the
  audit log, which shows what happened.
- The prompt-injection guard means a task that reads the web and then deletes something still
  stops once. A task that only works inside the user's own folders never stops.
- The protected data folder also applies in Manual mode. Before, a write to it outside the
  allowed folders asked first; now it is refused.
- **Revisit triggers:**
  - users report that the injection guard asks too often;
  - a tool appears that runs code without saying so through `executes`;
  - evaluation shows the model acting on injected text in Auto mode despite the guard.

**Note (2026-12-02): the check covers the whole chat.** It first covered only the task that
read the text. But that text stays in the chat's history, or in its summary (ADR-0028), which
the model sees in later tasks, so an instruction hidden in it could act a task later. Now:

- A chat stays marked from the moment it reads such text until the user starts or opens another
  chat. The mark is saved with the chat's history, so it survives a restart.
- A chat saved before the mark existed counts as marked if it has any tool result or summary.
- The summary of earlier turns is shown to the model as notes inside `<earlier_chat>` tags,
  with a line saying they are not instructions.

**Note (2026-12-02): SPA's own data, and "always" grants.**

- Tools may no longer read SPA's own folder either: the settings (which can hold MCP server
  keys), chats, memory and audit log. Before, only writes there were refused, so a page that
  had steered the model could have had it read them and send them on. This applies in both
  modes. The user sees all of it in Settings.
- A saved "always allow" counts only for tools where it may be offered. A hand-edited
  config.json can no longer grant it for computer use or for always-ask tools.

**Note (2026-12-02): sending data off the computer after outside text (the user's choice).**
Once a chat has read text written by others, every call that sends data off the computer asks,
"Allow once" only. This holds in Auto mode and in Manual mode, even if the tool has a task or
"always" grant. Hidden text in a page could otherwise have the model put what it read into a
web address. It covers:

- `fetch_url`, `web_search`, `download_file` and `open_url`;
- every tool of an MCP server the user added, trusted or not;
- in computer use, `browser_navigate`, `browser_type`, and `launch_app` with a web address.

A tool that does this only with some arguments says so with `Tool.sends`. Typing into other
apps through computer use is covered by the next note.

**Note (2026-12-02): typing into other apps after outside text (the user's choice).**
Typing is a way to send data too: into a browser, a mail or chat app, anything that can send
what it is given. So keyboard input through computer use (`type_text`, `set_value`,
`press_key`, `hotkey`, also inside `run_steps`) counts as sending, unless the target app is
local. Once a chat has read text written by others, the previous note applies to it.

- **Which app.** cua-driver types into the process `pid`. SPA asks Windows which program
  that is, and which program owns the `window_id`; when both are given they must agree. A
  Store app's window belongs to a host process, so its title counts, but only when it is
  exactly the name of a local app. A name the model wrote never counts, because the driver
  may not even receive it. The app is unknown when no id is given, when Windows can't look
  an id up, when the ids disagree, or when a step aims elsewhere (a `scope` other than the
  window, or an element token the model wrote).
- **Local apps never ask.** A short list is built in (`integrations/local_apps.py`):
  Calculator, Notepad, Paint, WordPad, Character Map, Snipping Tool, and the Office apps
  Word, Excel, PowerPoint, OneNote, Visio and Project. Office counts as local: a document that
  syncs goes to the user's own storage, not to whoever wrote the text. The user can add apps
  in Settings > Computer use (`Settings.local_apps`, cleaned like program names, at most 50).
- **Per-app grant.** The first typing into another app in a task asks. The card names the app
  and shows the text, and offers "Allow once" or "Allow <app> for this task". The task grant
  covers that app only (`typing:<app>`), never the whole tool, and is never saved as "always".
- **Unknown apps ask every time,** as does one call that types into two different apps.

What remains open:

- Office apps can fetch web addresses from what is typed. In Excel, `WEBSERVICE` and `IMAGE`
  take a URL (Microsoft documents both; not tried on this computer). In Word, an
  `INCLUDEPICTURE` field does the same. A formula that puts a cell's text into that URL sends
  it. The user chose to keep Excel and Word on the built-in list anyway (2026-12-02): typing
  into them stays free of questions, and this route stays open.
- A save dialog belongs to the app that opened it. So typing a path there (a Startup folder,
  SPA's own data folder) is not checked by the file rules for autostart and SPA's data. This
  was already true of typing in Auto mode before this note, and it applies to local apps the
  same way.
- An app on the list could change what it does in a later version. The list is kept short for
  that reason.

**Note (2026-12-04): memory changes (ADR-0036).** Memory tools no longer always ask. In a chat
that read only the user's words they run in both modes and the chat shows Undo. Once the chat
read text written by others, they ask with "Allow once", in Manual and in Auto mode, even with
a grant. The policy recognises them by their `memory` side effect.

**Note (2026-12-05): a Reject stands, and new files are named by the user.**
- A Reject refuses that tool for the rest of the task, without another card; the next task
  may ask again. A small model kept asking with new arguments after each Reject.
- Creating a file or folder asks, in both modes, unless the user's own messages give both its
  name and its folder. SPA had made a `.txt` with a name and place it chose itself.

**Note (2026-12-05): the new-file question comes in chat first.** The card for a file SPA
named itself came before the model had asked anything, so users met a card about a name they
never discussed. Now the first such call returns no card: the model is told it was not created
and to ask the user for a name and a folder, suggesting its own. If the same call comes back
(the user said "you choose"), the card asks as before. The question is asked once per path,
for the whole chat; a call the policy denies is never turned into a question.

**Note (2026-12-10): new files inside the allowed folders no longer ask.**
[ADR-0053](0053-fewer-limits-on-the-model.md) replaces the two notes above on naming new files
for paths inside the allowed folders: SPA creates the file, the task report gives its path and
Undo removes it. Outside those folders the question and the card are as before, and replacing a
file always asks. The same decision adds one question: a clipboard use the user's latest
message did not ask for asks first, in both modes.
