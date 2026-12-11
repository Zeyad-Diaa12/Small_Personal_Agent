<script lang="ts">
  // Proactive Inbox (ADR-0060, ADR-0061): lists notices with honest source labels
  // (Local / Online · domain / MCP), unread styling, fixed actions, and watch proposals.
  import { onMount } from "svelte";
  import { core } from "../../core/client.svelte";
  import type { ProactiveItem } from "../../core/types";
  import Icon from "../../ui/Icon.svelte";
  import { openSettings } from "../../platform/window";
  import { requestSettingsTab } from "../updates/updates.svelte";
  import WatchProposalCard from "./WatchProposalCard.svelte";

  let {
    onopenchat,
  }: {
    onopenchat?: (chatId: string) => void;
  } = $props();

  let items = $state<ProactiveItem[]>([]);
  let showRead = $state(false);
  let loading = $state(false);
  let busyId = $state("");
  let error = $state("");

  async function load(): Promise<void> {
    if (!core.connected) return;
    loading = true;
    error = "";
    try {
      const res = await core.getInbox({ include_read: showRead, limit: 50 });
      const proposals: ProactiveItem[] = (res.proposals ?? []).map((w) => ({
        id: `proposal:${w.id}`,
        kind: "proposal",
        title: w.name,
        text: w.instruction || `Watch ${w.name}`,
        summary: w.instruction || `Proposed ${w.kind} watch`,
        watch_id: w.id,
        watch_name: w.name,
        watch: { ...w, proposed: true },
        level: w.level,
        read: false,
      }));
      items = [...proposals, ...(res.items ?? [])];
    } catch (e) {
      error = String((e as Error).message ?? e);
    } finally {
      loading = false;
    }
  }

  $effect(() => {
    showRead;
    if (core.connected) void load();
  });

  onMount(() =>
    core.onEvent((m) => {
      if (m === "notice.created" || m === "inbox.changed") void load();
    }),
  );

  function sourceLabel(item: ProactiveItem): string {
    if (item.source_label) return item.source_label;
    if (item.source_kind === "online") {
      return item.source_domain ? `Online · ${item.source_domain}` : "Online";
    }
    if (item.source_kind === "mcp") {
      return item.source_domain ? `MCP · ${item.source_domain}` : "MCP";
    }
    return "Local";
  }

  function sourceIcon(item: ProactiveItem): string {
    return item.source_kind === "online" ? "globe" : item.source_kind === "mcp" ? "plug" : "cpu";
  }

  function whenText(raw: string | number | undefined): string {
    if (!raw) return "";
    const d = typeof raw === "number" ? new Date(raw < 1e12 ? raw * 1000 : raw) : new Date(raw);
    if (Number.isNaN(d.getTime())) return String(raw);
    return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  }

  const isProposal = (item: ProactiveItem) => item.kind === "proposal" || Boolean(item.watch?.proposed);

  async function discuss(item: ProactiveItem): Promise<void> {
    if (busyId) return;
    busyId = item.id;
    error = "";
    try {
      const res = await core.openNotice(item.id);
      items = items.map((x) => (x.id === item.id ? { ...x, read: true } : x));
      if (!showRead) items = items.filter((x) => x.id !== item.id);
      onopenchat?.(res.chat_id);
    } catch (e) {
      error = String((e as Error).message ?? e);
    } finally {
      busyId = "";
    }
  }

  async function snooze(item: ProactiveItem): Promise<void> {
    if (busyId) return;
    busyId = item.id;
    error = "";
    try {
      await core.snoozeNotice(item.id, 60);
      items = items.filter((x) => x.id !== item.id);
    } catch (e) {
      error = String((e as Error).message ?? e);
    } finally {
      busyId = "";
    }
  }

  async function dismiss(item: ProactiveItem): Promise<void> {
    if (busyId) return;
    busyId = item.id;
    error = "";
    try {
      await core.dismissNotice(item.id);
      items = items.filter((x) => x.id !== item.id);
    } catch (e) {
      error = String((e as Error).message ?? e);
    } finally {
      busyId = "";
    }
  }

  function openWatchSettings(): void {
    requestSettingsTab("watches");
    void openSettings();
  }
</script>

<div class="inbox">
  <div class="bar">
    <div class="filter" role="tablist" aria-label="Filter notices">
      <button type="button" role="tab" aria-selected={!showRead} class:on={!showRead} onclick={() => (showRead = false)}>
        Unread {#if core.unreadNotices > 0}<span class="cnt">{core.unreadNotices}</span>{/if}
      </button>
      <button type="button" role="tab" aria-selected={showRead} class:on={showRead} onclick={() => (showRead = true)}>
        All
      </button>
    </div>
    <button type="button" class="ghost sm" title="Manage watches in Settings" onclick={openWatchSettings}>
      <Icon name="bell" size={11} /> Watches
    </button>
    <button type="button" class="icon-btn" title="Refresh inbox" aria-label="Refresh inbox" onclick={load} disabled={loading}>
      <Icon name="refresh" size={11} />
    </button>
  </div>

  {#if error}
    <p class="err" role="alert">{error}</p>
  {/if}

  <div class="list" role="region" aria-label="Proactive notices">
    {#if loading && items.length === 0}
      <p class="empty">Loading inbox…</p>
    {:else if items.length === 0}
      <div class="empty-card">
        <Icon name="bell" size={18} />
        <b>All caught up</b>
        <p>Updates from your local folders, pages, and watches appear here quietly without interrupting you.</p>
        <button type="button" class="ghost sm" onclick={openWatchSettings}>Configure watches</button>
      </div>
    {:else}
      {#each items as item (item.id)}
        {#if isProposal(item)}
          <WatchProposalCard
            {item}
            onresolved={(id) => (items = items.filter((x) => x.id !== id))}
          />
        {:else}
          <article class="card" class:unread={!item.read}>
            <header class="chead">
              <span
                class="src"
                class:online={item.source_kind === "online"}
                class:mcp={item.source_kind === "mcp"}
              >
                <Icon name={sourceIcon(item)} size={10} />
                <span>{sourceLabel(item)}</span>
              </span>
              {#if item.watch_name}
                <span class="wname" title={item.watch_name}>{item.watch_name}</span>
              {/if}
              <span class="when">{whenText(item.created_at)}</span>
            </header>
            {#if item.title}
              <b class="title">{item.title}</b>
            {/if}
            <p class="body">{item.text || item.summary}</p>
            <div class="actions">
              <button
                type="button"
                class="primary sm"
                disabled={busyId !== ""}
                onclick={() => discuss(item)}
              >
                Discuss in new chat
              </button>
              <button
                type="button"
                class="ghost sm"
                disabled={busyId !== ""}
                onclick={() => snooze(item)}
              >
                Snooze 1h
              </button>
              <button
                type="button"
                class="ghost sm"
                disabled={busyId !== ""}
                onclick={() => dismiss(item)}
              >
                Dismiss
              </button>
            </div>
          </article>
        {/if}
      {/each}
    {/if}
  </div>
</div>

<style>
  .inbox {
    flex: 1;
    min-height: 0;
    display: flex;
    flex-direction: column;
    background: var(--paper);
  }
  .bar {
    display: flex;
    align-items: center;
    gap: 6px;
    padding: 8px 10px;
    background: var(--surface);
    border-bottom: 2px solid var(--line);
    flex: none;
  }
  .filter {
    display: inline-flex;
    border: 2px solid var(--navy);
    background: var(--surface-raised);
    margin-right: auto;
  }
  .filter button {
    border: 0;
    border-right: 2px solid var(--line);
    background: transparent;
    color: var(--navy);
    padding: 3px 9px;
    min-height: 24px;
    font-size: 11px;
    font-weight: 700;
    box-shadow: none;
  }
  .filter button:last-child {
    border-right: 0;
  }
  .filter button.on {
    background: var(--navy);
    color: var(--cream);
  }
  .cnt {
    padding: 0 4px;
    background: var(--gold);
    color: var(--navy);
    font-size: 10px;
    font-weight: 800;
  }
  .sm {
    min-height: 26px;
    padding: 2px 8px;
    font-size: 11px;
  }
  .icon-btn {
    width: 26px;
    height: 26px;
    min-height: 26px;
    padding: 0;
    display: grid;
    place-items: center;
    border: 2px solid var(--line);
    background: var(--surface-raised);
    color: var(--navy);
    box-shadow: none;
  }
  .icon-btn:hover:not(:disabled) {
    border-color: var(--navy);
    background: var(--gold-soft);
  }
  .list {
    flex: 1;
    min-height: 0;
    overflow-y: auto;
    padding: 10px 12px 14px;
    display: flex;
    flex-direction: column;
    gap: 9px;
    user-select: text;
    cursor: auto;
  }
  .list :global(button) {
    user-select: none;
  }
  .card {
    background: var(--surface-raised);
    border: 2px solid var(--line);
    padding: 9px 10px;
    display: flex;
    flex-direction: column;
    gap: 6px;
  }
  .card.unread {
    border-color: var(--navy);
    box-shadow: var(--shadow-sm);
  }
  .chead {
    display: flex;
    align-items: center;
    gap: 6px;
    min-width: 0;
  }
  .src {
    display: inline-flex;
    align-items: center;
    gap: 4px;
    padding: 1px 6px;
    font-size: 10px;
    font-weight: 800;
    background: var(--ok-soft);
    color: var(--ok);
    border: 1px solid var(--ok);
    flex: none;
  }
  .src.online {
    background: #e6f0fb;
    color: #1d4b82;
    border-color: #2f6f9f;
  }
  .src.mcp {
    background: var(--warn-soft);
    color: var(--warn-ink);
    border-color: var(--gold);
  }
  .wname {
    font-size: 11px;
    font-weight: 650;
    color: var(--muted);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    min-width: 0;
  }
  .when {
    margin-left: auto;
    font-size: 10.5px;
    color: var(--muted);
    font-variant-numeric: tabular-nums;
    flex: none;
  }
  .title {
    font-size: 12.5px;
    color: var(--navy);
  }
  .body {
    margin: 0;
    font-size: 12px;
    line-height: 1.45;
    color: var(--ink);
    overflow-wrap: anywhere;
  }
  .actions {
    display: flex;
    flex-wrap: wrap;
    gap: 5px;
    margin-top: 2px;
  }
  .empty {
    margin: 0;
    font-size: 12px;
    color: var(--muted);
  }
  .empty-card {
    margin: auto 0;
    padding: 20px 14px;
    background: var(--surface-raised);
    border: 2px solid var(--line);
    display: flex;
    flex-direction: column;
    align-items: center;
    text-align: center;
    gap: 7px;
    color: var(--navy);
  }
  .empty-card p {
    margin: 0;
    font-size: 12px;
    line-height: 1.45;
    color: var(--muted);
    max-width: 30ch;
  }
  .err {
    margin: 0;
    padding: 7px 12px;
    font-size: 11.5px;
    color: var(--dest-ink);
    background: var(--dest-soft);
    border-bottom: 2px solid var(--dest);
  }
</style>
