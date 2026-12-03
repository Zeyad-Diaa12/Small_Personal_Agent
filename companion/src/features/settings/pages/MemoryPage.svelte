<script lang="ts">
  // Notes SPA saved, and past chats, which the user can delete (ADR-0018).
  import { onMount } from "svelte";
  import { core } from "../../../core/client.svelte";
  import Icon from "../../../ui/Icon.svelte";
  import { when } from "../format";
  import type { SettingsStore } from "../store.svelte";

  // Every page gets the store; notes and chats are not settings, so this page loads its own.
  let _props: { store: SettingsStore } = $props();

  let notes = $state<any[]>([]);
  let chats = $state<number | null>(null);
  let confirmAll = $state(false);
  let error = $state("");

  async function loadChats(): Promise<void> {
    chats = (await core.request("chats.list")).chats.length;
  }

  $effect(() => {
    if (core.connected) {
      core.request("memory.list").then((r) => (notes = r.notes));
      loadChats();
    }
  });
  onMount(() => core.onEvent((m) => { if (m === "chats.changed") loadChats(); }));

  async function deleteAll(): Promise<void> {
    confirmAll = false;
    error = "";
    try {
      await core.request("chats.delete_all");
      await loadChats();
    } catch (e) {
      error = String((e as Error).message);
    }
  }
</script>

<p class="note top">Deleting chats removes their transcripts. Activity log entries remain in the local log.</p>

<section class="panel">
  <h2><Icon name="chat" size={14} /> Chats</h2>
  <div class="field">
    <div class="lbl">
      <b>{chats === null ? "…" : chats === 1 ? "1 chat" : `${chats} chats`}</b>
      <small>What you and SPA said, and the steps it took, so you can go back to a conversation from the chat's list. Long tool output is cut short. Kept only on this computer.</small>
    </div>
    {#if confirmAll}
      <span class="confirm">
        <button class="ghost" onclick={() => (confirmAll = false)}>Keep</button>
        <button class="danger" onclick={deleteAll}>Delete all</button>
      </span>
    {:else}
      <button class="ghost" onclick={() => (confirmAll = true)} disabled={!chats}><Icon name="trash" size={12} /> Delete all chats</button>
    {/if}
  </div>
  {#if confirmAll}<p class="note warn">This deletes every chat for good. Saved notes below stay.</p>{/if}
  {#if error}<p class="note err">{error}</p>{/if}
</section>

<section class="panel flush">
  <h2 class="pad"><Icon name="brain" size={14} /> Saved notes</h2>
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
  .confirm { display: flex; gap: 6px; }
  .note.warn { color: #6e2a1f; }
  .note.err { color: var(--dest); }
</style>
