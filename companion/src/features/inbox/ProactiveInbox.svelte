<script lang="ts">
  // Proactive Inbox (ADR-0060, ADR-0061): lists notices with honest source labels
  // (Local / Online · domain / MCP), unread styling, fixed actions, and watch proposals.
  import { onMount } from "svelte";
  import { core } from "../../core/client.svelte";
  import type { ProactiveItem } from "../../core/types";
  import { proposalItem } from "./proposal";
  import Icon from "../../ui/Icon.svelte";
  import { openSettings } from "../../platform/window";
  import { requestSettingsTab } from "../updates/updates.svelte";
  import AskLaterReviewCard from "./AskLaterReviewCard.svelte";
  import WatchProposalCard from "./WatchProposalCard.svelte";

  let {
    onopenchat,
  }: {
    onopenchat?: (chatId: string) => void;
  } = $props();

  let items = $state<ProactiveItem[]>([]);
  let bundleBanner = $state<{ title: string; count: number; item_ids: string[] } | null>(null);
  let showRead = $state(false);
  let loading = $state(false);
  let busyId = $state("");
  let summarizingId = $state("");
  let summaryNote = $state<Record<string, string>>({});
  let reviewOpenId = $state("");
  let actionNote = $state<Record<string, string>>({});
  let error = $state("");

  let nextBefore = $state<string | null>(null);
  let generation = 0;
  async function load(before?: string): Promise<void> {
    if (!core.connected) return;
    const current = ++generation;
    loading = true;
    error = "";
    try {
      const res = await core.getInbox({ include_read: showRead, limit: 50, before });
      if (generation !== current) return;
      nextBefore = res.next_before ?? null;
      const proposals = (res.proposals ?? []).map(proposalItem);
      items = [...(before ? items : proposals), ...(res.items ?? [])];
    } catch (e) {
      error = String((e as Error).message ?? e);
    } finally {
      if (current === generation) loading = false;
    }
  }

  $effect(() => {
    showRead;
    if (core.connected) void load();
  });

  onMount(() =>
    core.onEvent((m, p) => {
      if (m === "notice.created" && (p as { item?: { bundled?: boolean; title?: string; bundled_count?: number; item_ids?: string[] } })?.item?.bundled) {
        const b = (p as { item: { title?: string; bundled_count?: number; item_ids?: string[] } }).item;
        bundleBanner = {
          title: b.title || `${b.bundled_count ?? 2} updates while you were away`,
          count: b.bundled_count ?? (b.item_ids?.length ?? 2),
          item_ids: Array.isArray(b.item_ids) ? b.item_ids : [],
        };
      }
      if (m === "notice.created" || m === "inbox.changed" || m === "watch.proposed") void load();
    }),
  );

  async function dismissBundle(): Promise<void> {
    if (!bundleBanner || busyId) return;
    const ids = bundleBanner.item_ids;
    busyId = "bundle";
    error = "";
    try {
      for (const id of ids) {
        await core.dismissNotice(id).catch(() => {});
      }
      bundleBanner = null;
      await load();
    } catch (e) {
      error = String((e as Error).message ?? e);
    } finally {
      busyId = "";
    }
  }

  function previewBody(item: ProactiveItem): string {
    // Display minimization (ADR-0060 Wave 2): never expose raw MCP/email excerpts before Open.
    if (item.source_kind === "mcp") {
      return [item.invitation, item.hud_subtitle || item.source_label, item.match_reason]
        .filter(Boolean).join(" · ") || "New MCP update (open to read)";
    }
    return item.text || item.summary || "";
  }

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

  async function summarize(item: ProactiveItem): Promise<void> {
    if (busyId || summarizingId) return;
    summarizingId = item.id;
    error = "";
    try {
      const res = await core.summarizeNotice(item.id);
      if (res.summarized && res.summary) {
        items = items.map((x) =>
          x.id === item.id ? { ...x, summary: res.summary, text: res.summary } : x,
        );
        summaryNote = { ...summaryNote, [item.id]: item.source_kind === "mcp"
          ? `Local summary · ${res.summary}` : "Summarized locally." };
      } else {
        summaryNote = {
          ...summaryNote,
          [item.id]: res.why || "Model is in standby — open in chat to wake it.",
        };
      }
    } catch (e) {
      error = String((e as Error).message ?? e);
    } finally {
      summarizingId = "";
    }
  }

  async function undoStoppedItem(item: ProactiveItem): Promise<void> {
    if (!item.undo_key || !item.chat_id || busyId) return;
    busyId = item.id;
    error = "";
    try {
      const res = await core.undoTask(item.undo_key, item.chat_id);
      const skipped = res.skipped?.length
        ? ` Skipped: ${res.skipped.map((s) => `${s.path} (${s.why})`).join("; ")}.`
        : "";
      actionNote = {
        ...actionNote,
        [item.id]: `Reversed ${res.undone} change${res.undone === 1 ? "" : "s"}.${skipped}`,
      };
      if (!res.skipped?.length) {
        items = items.map((x) => (x.id === item.id ? { ...x, undo_key: null } : x));
      }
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
    <button type="button" class="ghost sm" title="Manage automations in Settings" onclick={openWatchSettings}>
      <Icon name="bell" size={11} /> Automations
    </button>
    <button type="button" class="icon-btn" title="Refresh inbox" aria-label="Refresh inbox" onclick={() => load()} disabled={loading}>
      <Icon name="refresh" size={11} />
    </button>
  </div>

  {#if error}
    <p class="err" role="alert">{error}</p>
  {/if}

  <div class="list" role="region" aria-label="Proactive notices">
    {#if bundleBanner}
      <article class="card bundle-banner" aria-label="Quiet hours summary">
        <header class="chead">
          <span class="bundled-pill">{bundleBanner.count} grouped</span>
          <span class="when">Quiet hours summary</span>
        </header>
        <b class="title">{bundleBanner.title}</b>
        <div class="actions">
          {#if bundleBanner.item_ids.length > 0}
            <button type="button" class="ghost sm" disabled={busyId !== ""} onclick={dismissBundle}>
              Dismiss all ({bundleBanner.item_ids.length})
            </button>
          {/if}
          <button type="button" class="ghost sm" onclick={() => (bundleBanner = null)}>
            Hide summary
          </button>
        </div>
      </article>
    {/if}
    {#if loading && items.length === 0}
      <p class="empty">Loading inbox…</p>
    {:else if items.length === 0}
      <div class="empty-card">
        <Icon name="bell" size={18} />
        <b>All caught up</b>
        <p>Reminders, updates and proposals from your automations appear here.</p>
        <button type="button" class="ghost sm" onclick={openWatchSettings}>Manage automations</button>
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
              {#if item.bundled}
                <span class="bundled-pill">{item.bundled_count ?? 2} grouped</span>
              {/if}
              {#if item.watch_name}
                <span class="wname" title={item.watch_name}>{item.watch_name}</span>
              {/if}
              <span class="when">{whenText(item.created_at)}</span>
            </header>
            {#if item.title}
              <b class="title">{item.title}</b>
            {/if}
            <p class="body">{previewBody(item)}</p>
            {#if item.wait_reason}
              <p class="sum-note">Delivery · {item.wait_reason.replaceAll("_", " ").replaceAll(",", ", ")}</p>
            {/if}
            {#if summaryNote[item.id]}
              <p class="sum-note" role="status">{summaryNote[item.id]}</p>
            {/if}
            {#if actionNote[item.id]}
              <p class="sum-note" role="status">{actionNote[item.id]}</p>
            {/if}
            {#if item.ask_later && item.ask_later.status === "pending" && reviewOpenId === item.id}
              <AskLaterReviewCard
                item={item.ask_later}
                onresolved={() => {
                  reviewOpenId = "";
                  void load();
                }}
              />
            {/if}
            <div class="actions">
              {#if item.ask_later && item.ask_later.status === "pending"}
                <button
                  type="button"
                  class="primary sm"
                  disabled={busyId !== "" || summarizingId !== ""}
                  onclick={() => (reviewOpenId = reviewOpenId === item.id ? "" : item.id)}
                >
                  {reviewOpenId === item.id ? "Hide review" : "Review & Run"}
                </button>
              {/if}
              {#if item.undo_key && item.chat_id}
                <button
                  type="button"
                  class="ghost sm"
                  disabled={busyId !== "" || summarizingId !== ""}
                  onclick={() => undoStoppedItem(item)}
                >
                  Undo changes
                </button>
              {/if}
              <button
                type="button"
                class={item.ask_later?.status === "pending" ? "ghost sm" : "primary sm"}
                disabled={busyId !== "" || summarizingId !== "" || item.analysis_pending}
                onclick={() => discuss(item)}
              >
                {item.analysis_pending ? "Awaiting result" : item.chat_id ? "Open chat" : "Discuss in new chat"}
              </button>
              {#if !item.bundled && !item.task_result && item.analysis_pending === undefined}
                <button
                  type="button"
                  class="ghost sm"
                  disabled={busyId !== "" || summarizingId !== ""}
                  title="Summarize with the warm local model (never wakes standby)"
                  onclick={() => summarize(item)}
                >
                  {summarizingId === item.id ? "Summarizing…" : "Summarize"}
                </button>
              {/if}
              <button
                type="button"
                class="ghost sm"
                disabled={busyId !== "" || summarizingId !== "" || item.analysis_pending}
                onclick={() => snooze(item)}
              >
                Snooze 1h
              </button>
              <button
                type="button"
                class="ghost sm"
                disabled={busyId !== "" || summarizingId !== ""}
                onclick={() => dismiss(item)}
              >
                Dismiss
              </button>
            </div>
          </article>
        {/if}
      {/each}
      {#if nextBefore}
        <button type="button" class="ghost" disabled={loading} onclick={() => load(nextBefore ?? undefined)}>Load older updates</button>
      {/if}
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
  .bundled-pill {
    font-size: 10px;
    font-weight: 700;
    padding: 1px 6px;
    background: var(--cream);
    border: 1px solid var(--navy);
    color: var(--navy);
  }
  .sum-note {
    margin: 4px 0 0;
    font-size: 11px;
    color: var(--muted);
  }
</style>
