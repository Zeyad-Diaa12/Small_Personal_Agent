<script lang="ts">
  import { onMount, tick } from "svelte";
  import { core } from "../../core/client.svelte";
  import type { WatchItem } from "../../core/types";
  import { proposalItem, reviewForChat } from "../inbox/proposal";
  import WatchProposalCard from "../inbox/WatchProposalCard.svelte";

  let { chatId, canOpen, restoreFocus }: {
    chatId: string;
    canOpen: boolean;
    restoreFocus: () => void;
  } = $props();

  let pending = $state<WatchItem[]>([]);
  let queued = $state<string[]>([]);
  let busy = $state(false);
  let result = $state("");
  let dialog = $state<HTMLDialogElement>();
  let anchor = $state<HTMLDivElement>();
  let sequence = 0;
  const announced = new Set<string>();
  const next = $derived(queued.map(id => pending.find(w => w.id === id)).find(Boolean));
  const current = $derived((canOpen || busy) ? next : undefined);

  async function refresh() {
    const request = ++sequence;
    try {
      const { watches } = await core.request<{watches: WatchItem[]}>("watches.list", {status: "proposed"});
      if (sequence !== request || busy) return;
      pending = watches.filter(w => reviewForChat(w, chatId)).reverse();
      queued = queued.filter(id => pending.some(w => w.id === id));
    } catch {
      // A reconnect refreshes the authoritative pending list.
    }
  }

  $effect(() => { if (core.connected) void refresh(); });
  onMount(() => core.onEvent((method, params) => {
    if (method === "watch.proposed" && reviewForChat(params.watch, chatId)) {
      const watch: WatchItem = params.watch;
      // A status refresh can finish before the event. Still offer the first live review.
      if (announced.has(watch.id)) return;
      announced.add(watch.id);
      ++sequence;
      pending = [...pending.filter(w => w.id !== watch.id), watch];
      if (!document.hidden) queued = [...queued, watch.id];
      result = "";
    } else if (method === "inbox.changed" || method === "watch.status" || method === "settings.changed") {
      void refresh();
    }
  }));

  function finish(id: string, message?: string) {
    ++sequence;
    queued = queued.filter(key => key !== id);
    if (message) {
      pending = pending.filter(w => w.id !== id);
      result = message;
    }
    void tick().then(() => {
      if (!current) restoreFocus();
      void refresh();
    });
  }

  $effect(() => {
    if (!dialog || !anchor || !current) return;
    const box = dialog;
    const parent = anchor.parentElement!;
    function position() {
      const {left, top, width, height} = parent.getBoundingClientRect();
      Object.assign(box.style, {
        left: `${left}px`, top: `${top}px`, width: `${width}px`, height: `${height}px`,
      });
    }
    position();
    const observer = new ResizeObserver(position);
    observer.observe(parent);
    window.addEventListener("resize", position);
    box.showModal();
    box.querySelector<HTMLElement>(".card")?.focus();
    return () => {
      observer.disconnect();
      window.removeEventListener("resize", position);
      box.close();
    };
  });
</script>

<div class="review-anchor" bind:this={anchor}>
  {#if result || (pending.length && !current)}
    <div class="receipt" role="status">
      <span>{result || (pending.length === 1 ? pending[0].name : `${pending.length} pending automations`)}</span>
      {#if pending.length && !current}
        <button type="button" disabled={!canOpen} onclick={() => queued = pending.map(w => w.id)}>Review</button>
      {/if}
      {#if result}
        <button type="button" aria-label="Dismiss confirmation" onclick={() => result = ""}>×</button>
      {/if}
    </div>
  {/if}
  {#if current}
    {@const watch = current}
    <dialog bind:this={dialog} aria-label="Review proposed automation"
      onkeydown={e => { if (e.key === "Escape") e.stopPropagation(); }}
      oncancel={e => { e.preventDefault(); if (!busy) finish(watch.id); }}>
      <div class="card" tabindex="-1">
        {#key watch.review_token}
          <WatchProposalCard item={proposalItem(watch)}
            onlater={() => finish(watch.id)}
            onbusy={value => busy = value}
            onresolved={(_, message) => finish(watch.id, message)} />
        {/key}
      </div>
    </dialog>
  {/if}
</div>

<style>
  .review-anchor { flex: none; }
  dialog { position: fixed; margin: 0; padding: 14px; border: 0; max-width: none; max-height: none;
    background: rgb(21 28 48 / .46); box-sizing: border-box; }
  dialog[open] { display: grid; place-items: center; }
  dialog::backdrop { background: transparent; }
  .card { width: min(100%, 370px); max-height: 100%; min-height: 0; outline: none; }
  .receipt { display: flex; align-items: center; gap: 6px; font-size: 12px; padding: 6px 10px;
    background: var(--warn-soft); border-block: 1px solid var(--line); color: var(--navy); }
  .receipt span { flex: 1; max-height: 4em; overflow-y: auto; overflow-wrap: anywhere; }
  .receipt button { font-size: 12px; min-height: 26px; padding: 3px 7px; }
</style>
