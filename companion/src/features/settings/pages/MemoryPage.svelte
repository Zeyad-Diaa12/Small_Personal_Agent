<script lang="ts">
  // Facts SPA keeps about the user, and past chats (ADR-0018, ADR-0036). The user can add,
  // edit and delete facts, pause memory, or forget everything.
  import { onMount } from "svelte";
  import { core } from "../../../core/client.svelte";
  import Icon from "../../../ui/Icon.svelte";
  import Switch from "../controls/Switch.svelte";
  import { when } from "../format";
  import type { SettingsStore } from "../store.svelte";

  let { store }: { store: SettingsStore } = $props();
  const s = $derived(store.s);

  type Note = { id: number; text: string; created: string; source: "you" | "chat" | "learned"; category?: string };
  type Episode = { id: number; kind: string; tool: string; task_summary: string; lesson: string; created: string; uses: number; active: boolean };
  type Suggestion = { id: string; kind: string; summary: string; tainted: boolean; created: string };
  let notes = $state<Note[]>([]);
  let episodes = $state<Episode[]>([]);
  let suggestions = $state<Suggestion[]>([]);
  let chats = $state<number | null>(null);
  let confirmChats = $state(false);
  let confirmForget = $state(false);
  let draft = $state("");
  let filter = $state("");
  let editing = $state<{ id: number; text: string } | null>(null);
  let error = $state("");

  const shown = $derived(filter.trim()
    ? notes.filter((n) => n.text.toLowerCase().includes(filter.trim().toLowerCase()))
    : notes);

  async function loadNotes(): Promise<void> {
    notes = (await core.request("memory.list")).notes;
  }
  async function loadLearning(): Promise<void> {
    const [ep, sg] = await Promise.all([
      core.request("learning.episodes"),
      core.request("learning.suggestions"),
    ]);
    episodes = ep.episodes ?? [];
    suggestions = sg.suggestions ?? [];
  }
  async function loadChats(): Promise<void> {
    chats = (await core.request("chats.list")).chats.length;
  }

  $effect(() => {
    if (core.connected) {
      void loadNotes();
      void loadLearning();
      void loadChats();
    }
  });
  onMount(() => core.onEvent((m) => {
    if (m === "chats.changed") void loadChats();
    if (m === "memory.changed") void loadNotes();
    if (m === "learning.changed" || m === "learning.suggestion" || m === "learning.suggestion_resolved") {
      void loadLearning();
      void loadNotes();
    }
  }));

  async function run(call: () => Promise<unknown>): Promise<boolean> {
    error = "";
    try {
      await call();
      return true;
    } catch (e) {
      error = String((e as Error).message);
      return false;
    }
  }

  async function add(): Promise<void> {
    if (!draft.trim()) return;
    if (await run(() => core.request("memory.add", { text: draft }))) {
      draft = "";
      await loadNotes();
    }
  }

  async function saveEdit(): Promise<void> {
    const e = editing;
    if (!e) return;
    if (await run(() => core.request("memory.update", { id: e.id, text: e.text }))) {
      editing = null;
      await loadNotes();
    }
  }

  async function remove(id: number): Promise<void> {
    if (await run(() => core.request("memory.delete", { id }))) notes = notes.filter((x) => x.id !== id);
  }

  async function removeEpisode(id: number): Promise<void> {
    if (await run(() => core.request("learning.delete_episode", { id }))) {
      episodes = episodes.filter((x) => x.id !== id);
    }
  }

  async function decideSuggestion(id: string, approve: boolean): Promise<void> {
    const method = approve ? "learning.approve_suggestion" : "learning.dismiss_suggestion";
    if (await run(() => core.request(method, { id }))) {
      await loadLearning();
      await loadNotes();
    }
  }

  async function deleteChats(): Promise<void> {
    confirmChats = false;
    if (await run(() => core.request("chats.delete_all"))) await loadChats();
  }

  async function forgetEverything(): Promise<void> {
    confirmForget = false;
    if (await run(() => core.request("memory.forget_everything"))) {
      await loadNotes();
      await loadLearning();
    }
  }
</script>

<p class="note top">Everything here stays on this computer. Passwords, keys and card numbers are never saved.</p>

<section class="panel">
  <div class="field">
    <div class="lbl">
      <b>Use memory</b>
      <small>SPA saves facts when you ask (“remember that…”) and uses them in later chats. When off, it does neither; About you still counts.</small>
    </div>
    {#if s}<Switch on={!s.memory_paused} set={(v) => (s.memory_paused = !v)} label="Use memory" />{/if}
  </div>
  {#if s}
    <div class="field">
      <div class="lbl">
        <b>Learn from tasks</b>
        <small>After new workflows, corrections, or error recoveries, SPA distills reusable lessons locally—skipping quick lookups and tasks it already learned. Skill drafts always wait for your approval.</small>
      </div>
      <select bind:value={s.learning_mode} aria-label="Learn from tasks mode">
        <option value="auto">Learn with notice (ask after web/app content)</option>
        <option value="suggest">Always ask before learning</option>
        <option value="off">Off</option>
      </select>
    </div>
  {/if}
  <p class="note how">In Learn with notice mode, SPA saves quietly with a chat notice and Undo, and only asks for approval if the task read outside content or edits a fact you added.</p>
</section>

{#if suggestions.length}
  <section class="panel flush">
    <div class="panel-top pad">
      <h2><Icon name="brain" size={14} /> Pending review <span class="count">{suggestions.length}</span></h2>
    </div>
    <ul class="rows">
      {#each suggestions as sg (sg.id)}
        <li>
          <span class="mtext">
            {sg.summary}
            <small>{sg.kind === "error_fix" ? "Error fix" : sg.kind === "task_lesson" ? "Task lesson" : "Memory update"}{sg.tainted ? " · Read outside content" : ""} · {when(sg.created)}</small>
          </span>
          <button class="primary" onclick={() => decideSuggestion(sg.id, true)}>Approve</button>
          <button class="ghost" onclick={() => decideSuggestion(sg.id, false)}>Dismiss</button>
        </li>
      {/each}
    </ul>
  </section>
{/if}

<section class="panel flush">
  <div class="panel-top pad">
    <h2><Icon name="brain" size={14} /> Facts about you <span class="count">{notes.length}</span></h2>
    {#if notes.length > 6}
      <input class="filter" bind:value={filter} placeholder="Filter" aria-label="Filter facts" />
    {/if}
  </div>
  <ul class="rows">
    {#each shown as n (n.id)}
      <li>
        {#if editing?.id === n.id}
          <input class="edit" bind:value={editing.text} maxlength="300" aria-label="Edit fact"
            onkeydown={(e) => { if (e.key === "Enter") void saveEdit(); if (e.key === "Escape") editing = null; }} />
          <button class="ghost" onclick={() => (editing = null)}>Cancel</button>
          <button class="primary" onclick={saveEdit}>Save</button>
        {:else}
          <span class="mtext">{n.text}<small>{n.source === "you" ? "Added by you" : n.source === "learned" ? "Learned from a task" : "Saved in a chat"}{n.category && n.category !== "fact" ? ` · ${n.category}` : ""} · {when(n.created)}</small></span>
          <button class="ghost icon" onclick={() => (editing = { id: n.id, text: n.text })} aria-label="Edit">Edit</button>
          <button class="ghost icon" onclick={() => remove(n.id)} aria-label="Delete"><Icon name="trash" size={12} /></button>
        {/if}
      </li>
    {:else}
      <li class="empty">{filter ? "No fact matches." : "No facts yet. Add one below, or tell SPA “remember that I'm vegetarian”."}</li>
    {/each}
  </ul>
  <form class="add pad" onsubmit={(e) => { e.preventDefault(); void add(); }}>
    <input bind:value={draft} maxlength="300" placeholder="Add a fact, e.g. I'm allergic to peanuts" aria-label="New fact" />
    <button class="ghost" type="submit" disabled={!draft.trim()}><Icon name="plus" size={11} /> Add</button>
  </form>
</section>

<section class="panel flush">
  <div class="panel-top pad">
    <h2><Icon name="bolt" size={14} /> Learned fixes & lessons <span class="count">{episodes.length}</span></h2>
  </div>
  <ul class="rows">
    {#each episodes as ep (ep.id)}
      <li>
        <span class="mtext">
          {ep.lesson}
          <small>{ep.kind === "lesson" ? "Lesson · " : "Fix · "}{ep.tool ? `${ep.tool} · ` : ""}{ep.active ? `used ${ep.uses}×` : "inactive"} · {when(ep.created)}</small>
        </span>
        <button class="ghost icon" onclick={() => removeEpisode(ep.id)} aria-label="Delete lesson"><Icon name="trash" size={12} /></button>
      </li>
    {:else}
      <li class="empty">No learned lessons or fixes yet. As you complete tasks, SPA records reusable takeaways and error fixes here.</li>
    {/each}
  </ul>
</section>

<section class="panel">
  <h2><Icon name="chat" size={14} /> Chats</h2>
  <div class="field">
    <div class="lbl">
      <b>{chats === null ? "…" : chats === 1 ? "1 chat" : `${chats} chats`}</b>
      <small>What you and SPA said, and the steps it took, so you can go back to a conversation from the chat's list. Long tool output is cut short.</small>
    </div>
    {#if confirmChats}
      <span class="confirm">
        <button class="ghost" onclick={() => (confirmChats = false)}>Keep</button>
        <button class="danger" onclick={deleteChats}>Delete all</button>
      </span>
    {:else}
      <button class="ghost" onclick={() => (confirmChats = true)} disabled={!chats}><Icon name="trash" size={12} /> Delete all chats</button>
    {/if}
  </div>
  {#if confirmChats}<p class="note warn">This deletes every chat for good. Facts and About you stay.</p>{/if}
  <div class="field">
    <div class="lbl">
      <b>Forget everything</b>
      <small>Deletes every fact and everything under About you. Chats stay.</small>
    </div>
    {#if confirmForget}
      <span class="confirm">
        <button class="ghost" onclick={() => (confirmForget = false)}>Keep</button>
        <button class="danger" onclick={forgetEverything}>Forget</button>
      </span>
    {:else}
      <button class="ghost" onclick={() => (confirmForget = true)}><Icon name="trash" size={12} /> Forget everything</button>
    {/if}
  </div>
  {#if confirmForget}<p class="note warn">This can't be undone.</p>{/if}
  {#if error}<p class="note err" role="alert">{error}</p>{/if}
</section>

<style>
  .mtext { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 2px; overflow-wrap: anywhere; }
  .mtext small { color: var(--muted); font-size: 11px; }
  .count { font-size: 11px; font-weight: 700; color: var(--navy); padding: 1px 7px; background: var(--cream); font-variant-numeric: tabular-nums; }
  .filter { width: 170px; }
  .edit { flex: 1; min-width: 0; }
  .icon { padding: 4px 8px; }
  .add { margin-top: 0; padding-top: 10px; padding-bottom: 12px; border-top: 2px solid var(--cream); }
  .pad { padding-left: 18px; padding-right: 18px; }
  .how { margin: 10px 0 0; }
  .confirm { display: flex; gap: 6px; }
  .note.warn { color: var(--dest-ink); }
  .note.err { color: var(--dest); }
</style>
