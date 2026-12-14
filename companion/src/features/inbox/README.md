# `companion/src/features/inbox/`

Proactive Inbox and quarantined Routine-to-Watch proposal cards (ADR-0060, ADR-0061):

- `ProactiveInbox.svelte` — lists proactive notices with honest source labels (`Local` / `Online · domain` / `MCP`), unread styling, and fixed actions (`Discuss in new chat`, `Snooze 1h`, `Dismiss`).
- `WatchProposalCard.svelte` — renders quarantined Routine-to-Watch proposals that only the user can approve (`Create watch` / `Not now`).
