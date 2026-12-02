# ADR-0032: Skills the user installs

- **Status:** Accepted
- **Date:** 2026-12-02
- **Related:** the agent loop from [ADR-0016](0016-agent-loop-architecture.md); approvals from
  [ADR-0012](0012-permission-approval-policy.md) and [ADR-0027](0027-approval-modes.md);
  cache-friendly prompts from [ADR-0028](0028-chat-compaction.md); tools loaded on demand
  from [ADR-0029](0029-deferred-tools.md); SPA's own data folder (ADR-0027 note)

## Context

The user asked for skills: sets of instructions the agent uses when a task fits. They should
be added, used, edited and turned on or off in Settings, like MCP servers. The user chose
(2026-12-02):

- the model picks a skill from its description, and the user can start one by typing
  `/skill-name`;
- skills may bundle scripts, and running one always asks.

Constraints:

- SPA's small model has a context of about 16k tokens, and compaction starts around 7–8k.
- A change to the tool list makes llama-server read the whole chat again. A change at the end
  of the system prompt costs about 550 tokens (measured 2026-12-02, ADR-0028 note).
- Text from tools is data, never instructions, so a skill needs its own, unforgeable channel.
- Only the user may change what SPA does on its own (ADR-0012 §7).

## Options considered

### Format

- **SPA's own format:** free to shape, but no existing skills would work.
- **Agent Skills,** a folder with a `SKILL.md` whose front matter holds `name` and
  `description`, as used by Claude and Codex: **chosen.** Existing skills can be imported as
  they are. The front matter is read by a small parser of SPA's own (`key: value` and the
  `>` / `|` blocks), so no YAML dependency is added.

### How the model sees skills

- **One tool per skill:** clear, but every change to the skills changes the tool list, which
  costs a full reprocess, and the list grows with each skill.
- **Skill bodies in the system prompt:** always there, but large, and they don't fit a small
  context.
- **A short list at the end of the system prompt, and one `use_skill` tool that loads a
  skill when needed: chosen.**

## Decision

1. **Storage.** Each skill is a folder in `skills/` inside SPA's data folder, which no file
   tool may read or write (ADR-0027 note). `config.json` keeps `enabled_skills`, the skills
   turned on.
2. **User-only changes.** Only the user creates, edits, imports, deletes or turns on a skill,
   from Settings > Skills (`skills.*` methods). No tool can, so a page that steered the model
   can't plant a standing instruction. Skills the user writes start on. **Imported skills
   start off**, so the user can read them first. Importing takes a folder, a `.zip` or a
   `.skill` file already on the computer: at most 5 MB and 300 files, links skipped,
   zip paths checked so nothing lands outside. Nothing is downloaded (ADR-0020).
3. **The list.** The system prompt ends with the turned-on skills: name and description,
   clipped to 200 characters, at most 30 skills and about 1,500 tokens. Turning a skill on or
   off changes only the end of the prompt.
4. **Loading.**
   - `use_skill(name)` returns the instructions in a `<skill name="…">` block, up to 12,000
     characters, with a pointer to `read_skill_file` for the rest.
   - `read_skill_file(name, path, offset)` reads the skill's other files, 8,000 characters at
     a time, never outside the skill's folder (no `..`, no absolute paths, no links or
     junctions).
   - These tools are offered only while at least one skill is on. They are read-only and
     don't mark the chat as having read outside text.
   - The user starts a skill with `/skill-name rest of the request`. SPA then loads the skill
     for the model as if it had called `use_skill` itself: the user's message, then a
     `use_skill` call and its result. The chat shows that step like any other. Measured
     2026-12-02 with Qwen 3.5 4B, this is what the small model follows best. With the skill
     block put inside the user's message instead, it loaded the skill again and then ignored
     it.
5. **Trust, and the forgery guard.** The prompt says that a `<skill>` block returned by
   `use_skill` is the user's own instruction. It is followed within SPA's rules, and approvals
   still apply. Every other tool result (files, web pages,
   MCP servers, script output), and the chat summary, has `<skill` and `</skill` made inert
   (a zero-width space after `<`). Text inside a skill is treated the same way, so no block
   can be faked or closed early.
6. **Scripts.** `run_skill_script(name, script, args)` runs a `.py` (`python`), `.ps1`
   (PowerShell) or `.js` (`node`) file inside the skill's folder, in that folder. It times out
   after 120 seconds and its output is capped at 8,000 characters. It is always-ask, "Allow
   once" only, in Auto mode too: it can run code (ADR-0027). Its output counts as outside
   text.
7. **Long chats.** The controller remembers which skills a chat used. When older turns are
   summarized, the summary ends with "Skills used in this chat: … (load again with
   use_skill)".

## Consequences

- Skills written for Claude or Codex can be imported and used. Ones that need tools SPA lacks
  will work only in part, and ones that are very long work worse with small models; the editor
  warns above 12,000 characters.
- An imported skill the user turns on is trusted like the user's own words. That is why
  imported skills start off and the editor shows the whole `SKILL.md`, and why skills can't
  lift approvals.
- Scripts run with the user's rights after the user approves each run. A skill's script is
  only as safe as its source.
- **Revisit triggers:**
  - skill bodies that small models follow poorly (consider a fine-tuning target);
  - a need for skills to declare which tools they may use (`allowed-tools`);
  - script types beyond Python, PowerShell and Node;
  - a shared skill catalog (it would need downloads, and so its own ADR).
