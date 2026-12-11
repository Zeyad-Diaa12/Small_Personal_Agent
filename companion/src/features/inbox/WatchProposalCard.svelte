<script lang="ts">
  // Quarantined Routine-to-Watch proposal card (ADR-0061).
  // Nothing activates until the user explicitly clicks "Create watch".
  import { core } from "../../core/client.svelte";
  import type { ProactiveItem } from "../../core/types";
  import Icon from "../../ui/Icon.svelte";

  let {
    item,
    onresolved,
  }: {
    item: ProactiveItem;
    onresolved?: (itemId: string) => void;
  } = $props();

  let busy = $state(false);
  let error = $state("");

  function formatTarget(raw: string | Record<string, unknown> | undefined): string {
    if (!raw) return "";
    if (typeof raw === "string") return raw;
    for (const k of ["path", "url", "at", "tool", "event", "value"]) {
      if (raw[k]) return String(raw[k]);
    }
    return JSON.stringify(raw);
  }

  const watchId = $derived(item.watch_id ?? item.watch?.id ?? item.id);
  const watchTarget = $derived(formatTarget(item.watch?.target));
  const watchKind = $derived(item.watch?.kind ?? "watch");
  const watchLevel = $derived(item.watch?.level ?? item.level ?? "notice");

  async function approve(): Promise<void> {
    if (busy) return;
    busy = true;
    error = "";
    try {
      await core.approveWatchProposal(watchId);
      onresolved?.(item.id);
    } catch (e) {
      error = String((e as Error).message ?? e);
    } finally {
      busy = false;
    }
  }

  async function decline(): Promise<void> {
    if (busy) return;
    busy = true;
    error = "";
    try {
      await core.deleteWatch(watchId);
      onresolved?.(item.id);
    } catch (e) {
      error = String((e as Error).message ?? e);
    } finally {
      busy = false;
    }
  }
</script>

<article class="proposal" aria-label="Proposed watch">
  <header class="phead">
    <span class="tag"><Icon name="bell" size={10} /> Proposed watch</span>
    <span class="level">{watchKind} · {watchLevel}</span>
  </header>
  <b class="title">{item.title || item.watch?.name || "Suggested watch"}</b>
  <p class="body">{item.summary || item.text}</p>
  {#if watchTarget}
    <code class="target" title={watchTarget}>{watchTarget}</code>
  {/if}
  {#if error}
    <p class="err" role="alert">{error}</p>
  {/if}
  <div class="actions">
    <button type="button" class="primary sm" disabled={busy} onclick={approve}>
      <Icon name="check" size={10} /> {busy ? "Creating…" : "Create watch"}
    </button>
    <button type="button" class="ghost sm" disabled={busy} onclick={decline}>
      Not now
    </button>
  </div>
</article>

<style>
  .proposal {
    background: var(--warn-soft);
    border: 2px solid var(--navy);
    box-shadow: var(--shadow-sm);
    padding: 9px 10px;
    display: flex;
    flex-direction: column;
    gap: 6px;
  }
  .phead {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 6px;
  }
  .tag {
    display: inline-flex;
    align-items: center;
    gap: 4px;
    padding: 1px 6px;
    font-size: 10px;
    font-weight: 800;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    background: var(--gold);
    color: var(--navy);
    border: 1px solid var(--navy);
  }
  .level {
    font-size: 10.5px;
    font-weight: 700;
    color: var(--warn-ink);
    text-transform: capitalize;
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
  .target {
    display: block;
    padding: 3px 6px;
    font-size: 11px;
    background: var(--surface-raised);
    border: 1px solid var(--line-strong);
    color: var(--navy);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .actions {
    display: flex;
    align-items: center;
    gap: 6px;
    margin-top: 2px;
  }
  .sm {
    min-height: 26px;
    padding: 3px 9px;
    font-size: 11.5px;
  }
  .err {
    margin: 0;
    font-size: 11px;
    color: var(--dest-ink);
  }
</style>
