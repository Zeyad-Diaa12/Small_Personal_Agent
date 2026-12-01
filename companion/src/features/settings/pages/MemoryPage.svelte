<script lang="ts">
  // Notes SPA saved, which the user can delete (ADR-0018).
  import { core } from "../../../core/client.svelte";
  import Icon from "../../../ui/Icon.svelte";
  import { when } from "../format";
  import type { SettingsStore } from "../store.svelte";

  // Every page gets the store; notes are not settings, so this page loads its own.
  let _props: { store: SettingsStore } = $props();

  let notes = $state<any[]>([]);
  $effect(() => {
    if (core.connected) core.request("memory.list").then((r) => (notes = r.notes));
  });
</script>

<section class="panel flush">
  <ul class="rows">
    {#each notes as n (n.id)}
      <li><span class="mtext">{n.text}<small>{when(n.created)}</small></span>
        <button class="ghost" onclick={async () => { await core.request("memory.delete", { id: n.id }); notes = notes.filter((x) => x.id !== n.id); }}><Icon name="trash" size={12} /> Delete</button></li>
    {:else}
      <li class="empty">Nothing remembered yet. Ask SPA to “remember that…”, and it will ask you before saving. Secrets are never stored.</li>
    {/each}
  </ul>
</section>

<style>
  .mtext { flex: 1; display: flex; flex-direction: column; gap: 2px; }
  .mtext small { color: var(--muted); font-size: 11px; }
</style>
