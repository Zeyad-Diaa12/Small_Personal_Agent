# Experiment: Settings UI mockup

- **Date:** 2026-12-01
- **Status:** Done
- **Owner:** maintainers
- **Related:** [ADR-0003](../../docs/decisions/0003-target-hardware-tiers.md),
  [ADR-0011](../../docs/decisions/0011-tool-description-format.md),
  [ADR-0012](../../docs/decisions/0012-permission-approval-policy.md),
  [ADR-0013](../../docs/decisions/0013-agent-event-contract.md),
  [ADR-0014](../../docs/decisions/0014-companion-ui-tauri.md),
  [ADR-0017](../../docs/decisions/0017-computer-use-perception.md),
  [ADR-0018](../../docs/decisions/0018-memory-design.md),
  [ADR-0020](../../docs/decisions/0020-packaging-distribution.md),
  [ADR-0021](../../docs/decisions/0021-character-design-direction.md), Q-002

## Question / hypothesis

What are SPA's user-facing settings, and how should they be grouped? The accepted ADRs
imply many settings, but none lists them in one place. A clickable mockup should show:

1. the full settings inventory, each traced to the ADR it comes from;
2. which rows are **rules** (shown, locked) and which are **real choices**;
3. settings the ADRs imply but do not define (gaps to settle before the real UI).

A result that would change a decision: a setting that contradicts an ADR, or a gap that
needs its own ADR before Phase 3 (companion) or the agent core can be built.

## Setup

- Hardware: any machine with a current browser.
- Software: one static file, [`settings-mockup.html`](settings-mockup.html). Plain HTML, CSS
  and JavaScript, no dependencies, no build step, no remote fonts, scripts or images. A
  Content-Security-Policy `<meta>` tag (`default-src 'none'`) blocks any network request.
- Data: all sample data is fake and generic (`example.com` hosts, `~/Documents/...` paths,
  task numbers). Model sizes for Qwen3.5-4B (2.7 GB) and Qwen3.5-9B (5.7 GB) at Q4_K_M come
  from [2026-12-01-newer-model-candidates](../2026-12-01-newer-model-candidates/README.md).
  The Qwen3.5-2B size (≈1.3 GB) and its repository name are estimates. Phase 1 did not
  measure them.
- How to reproduce: open the file in a browser.

```
start experiments/2026-12-01-settings-ui-mockup/settings-mockup.html   # Windows
open  experiments/2026-12-01-settings-ui-mockup/settings-mockup.html   # macOS
```

Nothing is saved. Reloading resets the mockup.

**This mockup commits to no framework or technology.** The real UI will be built with Tauri
and TypeScript ([ADR-0014](../../docs/decisions/0014-companion-ui-tauri.md)). Where the
settings window lives (inside the companion process or as its own window) is not decided.
Treat the markup and code here as throwaway. The **inventory and the gaps** are what this
experiment delivers.

## Metrics

Not a measurement experiment. "Success" is qualitative:

- every setting traces to an ADR, or is listed as a gap;
- every rule that an ADR says cannot be loosened is shown locked and cannot be changed;
- every control that weakens protection asks for an explicit confirmation.

## Results

### Layout

A small desktop window (1000×680 max) with eight sections in a left sidebar. The title bar
holds the agent status and the **kill switch**, so stop/resume is reachable from every page.
The status bar shows whether anything can leave the device (local vs. external indicator).
Locked rules appear as dark navy "fact" boxes with a lock icon, so users can tell rules from
options at a glance.

Visual style: cream, dark navy, warm brown and gold, with 8×8 pixel icons, square
"pixel" borders and monospace headings, to match the companion. The companion preview uses
an original 16×16 placeholder figure. It does not depend on the real sprites.

### Settings inventory

Legend: **Choice** = the user can change it. **Rule** = shown for transparency, cannot be
changed. **Action** = a one-off command. **Guarded** = needs an explicit confirmation
(checkbox, or typing a word) because it weakens protection or deletes data.

#### Tools & MCP servers

| Setting | Kind | Source |
|---|---|---|
| Enable or disable each server (built-in or MCP) | Choice | ADR-0011, AGENTS.md §3.5 |
| Add an MCP server; its tools are discovered on connect | Action | ADR-0011 |
| Per tool: risk shown (read-only / reversible / sensitive / destructive / unknown), marked "declared" when it comes from the SPA block | Rule (display) | ADR-0011 |
| Per tool: override the risk level; **lowering it is guarded** | Choice, guarded | ADR-0011 ("users can override risk per tool"), ADR-0012 §7 |
| Per tool: data egress (no / yes → host / unknown) | Rule (display) | ADR-0011 `data_egress` |
| Per tool: Allow / Ask / Deny | Choice | ADR-0012 §1–2 |
| "Allow" locked for destructive tools, money tools and unknown-risk tools | Rule | ADR-0012 §1–2 |
| "Allow" for a sensitive tool needs a scope (folder, site or app) and is guarded; it creates a grant. Input tools (computer use) only get a per-app grant for the current task | Choice, guarded | ADR-0012 §2, ADR-0017 §4 |
| Only the user can grant permission or change risk; MCP annotations are hints | Rule | ADR-0011, ADR-0012 §7 |

#### Permissions & approvals

| Setting | Kind | Source |
|---|---|---|
| Pending approvals: action, exact arguments, risk, what will change, whether and where data leaves | Display | ADR-0012 §4 |
| Approval choices: Approve / Edit / Reject / Pause / Cancel | Action | ADR-0012 §4 |
| Requests never time out into approval; each approval is valid only for its request | Rule | ADR-0012 §4, ADR-0013 |
| Default for read-only (run and log, or ask every time) | Choice (tighten only) | ADR-0012 §1 |
| Default for reversible (run inside allowed areas, or ask every time) | Choice (tighten only) | ADR-0012 §1 |
| Defaults for sensitive, destructive, unknown and money | Rule | ADR-0012 §1 |
| Hard limits: never types passwords, card or bank details, ID numbers | Rule | ADR-0012 §1 |
| Allowed folders, sites and apps (add/remove); system folders and other users' data refused | Choice + Rule | ADR-0012 §3 |
| Standing grants listed in one place, each revocable | Choice | ADR-0012 §2 |
| Audit log: every call, decision and result, with approver (you / standing grant / policy); filter; export | Display + Action | ADR-0012 §5 |
| Audit log never leaves the device unless exported | Rule | ADR-0012 §5 |
| Kill switch: stop now / resume, global shortcut, companion action | Action + Rule | ADR-0012 §6 |

#### Models

| Setting | Kind | Source |
|---|---|---|
| Detected hardware tier, with override (Auto / T1 / T2 / T3); choosing above the detected tier is guarded | Choice, guarded | ADR-0003 |
| Memory budget per tier shown (≤ ~2.5 / ~5 / ~10 GB for all of SPA) | Rule (display) | ADR-0003 |
| Main model list (Qwen3.5-2B / 4B / 9B, Q4_K_M GGUF) with size, tier fit, budget share | Display | ADR-0004, ADR-0007, Phase 1 experiments |
| Download only after confirming; dialog shows file, size, source, destination, checksum check; guarded when the model exceeds the tier budget | Action, guarded | ADR-0020 §3, ADR-0009 |
| Use an existing model file | Action | ADR-0020 §3 |
| Switch active model; remove a model (guarded) | Choice | ADR-0020 |
| Helper models: embedding model (memory), vision model (computer use), both "not chosen yet" | Display | ADR-0018 §2, ADR-0017 §1 |
| Works fully offline after setup | Rule | ADR-0020 §3 |

#### Computer use

| Setting | Kind | Source |
|---|---|---|
| Enable computer use (off until turned on) | Choice | ADR-0017 (default is a gap, see below) |
| Perception ladder shown: tool/API → accessibility tree → vision | Display | ADR-0017 §1 |
| Vision fallback toggle; off by default on T1, turning it on there is guarded | Choice, guarded | ADR-0017 §1 |
| Allowed apps (same list as Permissions → Allowed areas → Apps) | Choice | ADR-0017 §3, ADR-0012 §3 |
| Sensitive windows hidden by default (password managers, banking, private browsing); turning one off is guarded; custom exclusions can be added | Choice, guarded | ADR-0017 §3 |
| Screenshots processed in memory, never stored or sent | Rule | ADR-0017 §3 |
| Input actions are sensitive and ask; companion shows "computer use" state; kill switch always works | Rule | ADR-0017 §4 |
| Allowing an input tool (`computer.click`, `computer.type_text`) grants it for **one app, for the current task only**, behind a confirmation; no standing grant | Choice, guarded | ADR-0017 §4 |

#### Memory

| Setting | Kind | Source |
|---|---|---|
| Pause memory (save nothing new) | Choice | ADR-0018 §6 |
| Encrypt memory at rest (key in the OS keychain) | Choice | ADR-0018 §5 |
| Approve or discard proposed workflows (procedural memory) | Action | ADR-0018 §4 |
| Sensitive topics (health, finances, other people's private data), off by default; enabling is guarded | Choice, guarded | ADR-0018 §5 |
| Browse by kind (facts & preferences, past tasks, workflows), search, edit, delete | Choice | ADR-0018 §1, §6 |
| Editing rejects text that looks like a secret | Rule | ADR-0018 §5 |
| "Forget everything about X" (shows what will be deleted, guarded) | Action, guarded | ADR-0018 §6 |
| Export all; delete all (type DELETE to confirm) | Action, guarded | ADR-0018 §6 |
| Secrets never stored; working memory not listed (lives only during a task) | Rule | ADR-0018 §1, §5 |

#### Privacy & connection

| Setting | Kind | Source |
|---|---|---|
| No telemetry, no analytics, no crash reports | Rule | AGENTS.md §3.2, ADR-0020 §4 |
| Where processing happens: model, memory, screen perception, audit log (all local); enabled tools that send data out; automatic network requests | Display | AGENTS.md §3.1, §3.4, ADR-0011 `data_egress`, ADR-0020 §4 |
| Data locations (settings, memory, logs, models), open folder | Display + Action | ADR-0020 §6 |
| Companion connection: 127.0.0.1 only, random port, 128-bit token, origin check, rate and size limits, rejected attempts count | Rule (display) | ADR-0013 |

#### Companion

| Setting | Kind | Source |
|---|---|---|
| Show / hide | Choice | ADR-0021 §7 |
| Size ×2 / ×3 (integer scale only, nearest-neighbour) | Choice | ADR-0021 §2 |
| Reduced motion | Choice | ADR-0021 §7 |
| Position (corner, or drag) | Choice | **no ADR**, see gaps |
| Approval prompt is noticeable but never blocks; animations follow real events only; no CPU used when hidden | Rule | ADR-0021 §7, ADR-0014, AGENTS.md §3.6 |

#### Updates

| Setting | Kind | Source |
|---|---|---|
| Installed version, labelled as an unsigned preview where that applies | Display | ADR-0020 §5 |
| Check now; install (signed, verified, user clicks) or later | Action | ADR-0020 §4 |
| Automatic update check on/off (the only automatic network request; no usage data) | Choice | ADR-0020 §4 |
| No silent updates | Rule | ADR-0020 §4 |
| Model updates | **not defined**, see gaps | |

### Gaps and open questions found

Settings the ADRs imply but do not define. None of these is in
[open-questions.md](../../docs/decisions/open-questions.md) today (the only open question
is Q-002, the base model). Each needs a decision before the real settings UI is built. Most
are small enough to settle in the ADR or code that first needs them.

1. **Kill-switch shortcut.** ADR-0012 §6 requires a global shortcut but names none. The
   mockup shows a placeholder (`Ctrl+Alt+Shift+S`). Is it user-configurable? What if it
   clashes with another app?
2. **Can per-risk defaults be changed?** ADR-0012 says "default behavior" but not whether
   the user may change it. The mockup allows **tightening only** (read-only and reversible
   can be set to "ask every time"). Loosening is never offered.
3. **Per-tool Allow/Ask/Deny vs. grant scopes.** ADR-0012 §2 defines grants (once / for this
   task / always for a folder, site or app), not a per-tool policy switch. The mockup models
   per-tool "Allow" for sensitive tools as a scoped "always allow" grant. "Deny" (a tool
   that never runs, even if asked) is not in any ADR. It may be the same as disabling the
   tool.
4. **Allowlists for sites and apps.** ADR-0012 §3 says network destinations and apps "follow
   the same allowlist idea", without a format or default. Also open: whether the apps list
   in ADR-0012 and the computer-use allowed apps in ADR-0017 are **one list** (the mockup
   assumes yes) and how "reversible inside allowed areas" applies to sites.
5. **Who may lower a tool's risk, and how far?** ADR-0011 lets users override risk per tool.
   Should lowering a `destructive` tool to `read_only` be allowed at all? The mockup allows
   it behind a confirmation. A stricter option: only allow raising risk, or lowering by one
   step.
6. **Audit log retention, size and export format.** ADR-0012 §5 does not define how long
   the log is kept, how big it may grow, or what format export uses (JSON Lines is the
   obvious candidate). Can the user delete log entries?
7. **Computer-use default.** ADR-0017 does not say whether computer use is on or off
   after install. The mockup has it off, in line with least privilege.
8. **Vision on T1.** ADR-0017 says vision is "available on T2/T3; off by default on T1",
   which can mean "not available on T1" or "available but off". The mockup allows it on T1
   behind a warning.
9. **Screenshot exception.** ADR-0017 says screenshots are never stored or transmitted
   "unless the user explicitly allows it". The mockup offers no such switch. If one is ever
   needed (bug reports?), it should be a per-use approval, not a standing setting.
10. **Data locations and model folder.** ADR-0020 §6 says "OS-appropriate per-user
    folders" but not the exact paths, or whether users can move the model folder to
    another drive (models are several GB).
11. **Update-check details.** ADR-0020 §4: how often, the default (the mockup assumes on),
    and exactly what the request contains (version, OS?). "No usage data" needs a precise
    definition.
12. **Model updates.** No ADR says how a new version of an installed model (new quant, new
    fine-tune) is offered. The mockup treats it like a new download that needs confirmation.
13. **Model and tier at first run.** ADR-0020 §3 says SPA "shows which models it proposes".
    Which model per tier is proposed depends on Q-002. The sample data uses the Phase 1
    leading candidates (2B → T1, 4B → T2, 9B → T3). The 9B model (5.7 GB) exceeds the
    ADR-0003 T2 memory budget (≤ ~5 GB for all of SPA), and the mockup shows that warning.
    The [model-candidates experiment](../2026-12-01-newer-model-candidates/README.md) calls
    the 9B a "T3/upper-T2 option" because it fits an 8 GB GPU. Whether "fits a tier" means
    the ADR-0003 budget or the available VRAM should be stated once, in ADR-0003 or Q-002.
14. **Memory retention.** ADR-0018 has no retention or expiry setting (for example, "forget
    past tasks after 90 days") and no per-kind pause.
15. **Sensitive memory categories.** ADR-0018 names health, finances and other people's
    private data as examples ("etc."). The full list is not defined, nor how SPA detects them.
16. **Companion position.** No ADR covers placement (corner, free drag, multiple monitors,
    always on top). The mockup offers four corners plus drag.
17. **Reduced motion vs. OS setting.** ADR-0021 requires a reduced-motion mode, but not
    whether it follows the OS accessibility setting by default. The mockup says it follows
    the OS until the user changes it.
18. **Approval surface.** Where approvals appear (settings window, companion bubble, system
    notification) is not defined. ADR-0021 only says it is noticeable and never blocks.
19. **Connection token.** ADR-0013 makes the token mandatory but does not say whether it is
    rotated each start or whether the user can regenerate it. The mockup shows it read-only.
20. **Telemetry opt-in.** AGENTS.md allows telemetry only with explicit opt-in. No ADR
    defines any opt-in feature, so the mockup states "no telemetry" as a rule. Adding any
    opt-in (for example, crash reports) would need its own ADR.
21. **Standing grants for input actions.** ADR-0012 §2 allows "always allow" for a
    sensitive tool in one app, but ADR-0017 §4 only lets the user grant input actions per app
    **for the current task**. The mockup follows ADR-0017 (the more specific rule) and offers
    no standing grant for clicking or typing. The two ADRs should say this explicitly.

## Conclusion

The eight-section structure (Tools & MCP, Permissions, Models, Computer use, Memory,
Privacy & connection, Companion, Updates) covers every user-facing setting the ADRs imply,
and fits a small desktop window. Splitting **rules** (locked, shown for transparency) from
**choices** makes the security model visible without making it configurable. About half of
the rows are rules.

The mockup follows every accepted ADR. Where two ADRs overlap (gap 21), it applies the
more specific, stricter rule. The other gaps are details the ADRs left open, not
conflicts. Gaps 2–5 (how the permission
policy is configured) matter most and should be settled together, probably as an amendment
or follow-up to ADR-0012, before the agent core implements the policy check.

Confidence: medium. This is one designer's reading of the ADRs. It has not been tried with
users.

## Follow-ups

- [ ] Decide gaps 2–5 and 21 (permission configuration) in an ADR-0012 follow-up before the
      policy check is implemented.
- [ ] Pick the kill-switch shortcut (gap 1) when the companion shell is built (Phase 3).
- [ ] Revisit the Models section once Q-002 is decided.
- [ ] Try the mockup with a few users. Can they tell locked rules from choices?
