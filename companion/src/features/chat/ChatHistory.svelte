<script lang="ts">
  // Past chats, inside the chat panel: search, grouped by when they were last used, and a
  // menu per chat (open, rename, delete). Chats are kept by the core, on this computer only.
  import { onMount, tick } from "svelte";
  import { core } from "../../core/client.svelte";
  import { matchesCombo, shortcuts } from "../../platform/shortcuts.svelte";
  import Icon from "../../ui/Icon.svelte";

  let { onback }: { onback: () => void } = $props();

  type Chat = { id: string; title: string; created: string; updated: string; messages: number };
  let chats = $state<Chat[]>([]);
  let loaded = $state(false);
  let query = $state("");
  let menuFor = $state<string | null>(null);
  let renaming = $state<string | null>(null);
  let draft = $state("");
  let confirming = $state<string | null>(null);
  let error = $state("");

  async function load(): Promise<void> {
    try {
      chats = (await core.request("chats.list")).chats;
    } catch (e) {
      error = String((e as Error).message);
    } finally {
      loaded = true;
    }
  }

  onMount(() => {
    load();
    return core.onEvent((m) => {
      if (m === "chats.changed" || m === "task.completed" || m === "task.failed") load();
    });
  });

  async function act(fn: () => Promise<unknown>): Promise<boolean> {
    error = "";
    try {
      await fn();
      return true;
    } catch (e) {
      error = String((e as Error).message);
      return false;
    }
  }

  async function open(id: string): Promise<void> {
    menuFor = null;
    if (id === core.chatId || (await act(() => core.request("chats.open", { id })))) onback();
  }
  async function startNew(): Promise<void> {
    if (await act(() => core.request("chats.new"))) onback();
  }
  async function startRename(c: Chat): Promise<void> {
    menuFor = null;
    renaming = c.id;
    draft = c.title;
    await tick();
    document.getElementById(`rename-${c.id}`)?.focus();
  }
  async function saveRename(id: string): Promise<void> {
    const title = draft.trim();
    renaming = null;
    if (title) await act(() => core.request("chats.rename", { id, title }));
  }
  async function remove(id: string): Promise<void> {
    confirming = null;
    await act(() => core.request("chats.delete", { id }));
    await load();
  }

  const DAY = 86_400_000;
  function group(updated: string): string {
    const d = new Date(updated);
    const start = new Date();
    start.setHours(0, 0, 0, 0);
    if (+d >= +start) return "Today";
    if (+d >= +start - DAY) return "Yesterday";
    if (+d >= +start - 6 * DAY) return "This week";
    return "Earlier";
  }
  function when(updated: string): string {
    const d = new Date(updated);
    return group(updated) === "Today" || group(updated) === "Yesterday"
      ? d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })
      : d.toLocaleDateString([], { month: "short", day: "numeric" });
  }

  const groups = $derived.by(() => {
    const q = query.trim().toLocaleLowerCase();
    const out = new Map<string, Chat[]>();
    for (const c of chats) {
      if (q && !c.title.toLocaleLowerCase().includes(q)) continue;
      const g = group(c.updated);
      out.set(g, [...(out.get(g) ?? []), c]);
    }
    return [...out.entries()];
  });
</script>

<svelte:window
  onkeydown={(e) => { if (matchesCombo(e, shortcuts.value("close_panel")) && (menuFor || renaming || confirming)) { e.stopPropagation(); menuFor = renaming = confirming = null; } }}
  onclick={(e) => { if (menuFor && !(e.target as HTMLElement | null)?.closest(".ic, .menu")) menuFor = null; }}
/>

<div class="history">
  <div class="bar">
    <button class="ghost back" onclick={onback} aria-label="Back to the chat"><Icon name="chevron" size={12} /> Chat</button>
    <b>Chats</b>
    <button class="primary new" onclick={startNew} disabled={core.busy} title={core.busy ? "Wait for the current task to finish" : "Start a new chat"}><Icon name="plus" size={11} /> New</button>
  </div>
  <label class="search">
    <Icon name="search" size={12} />
    <input bind:value={query} placeholder="Search chats" aria-label="Search chats" />
  </label>
  {#if error}<p class="err" role="alert">{error}</p>{/if}

  <div class="list">
    {#if loaded && chats.length === 0}
      <p class="empty">No chats yet. Your conversations will be kept here, on this computer.</p>
    {:else if loaded && groups.length === 0}
      <p class="empty">No chat matches “{query}”.</p>
    {/if}
    {#each groups as [name, items] (name)}
      <h3>{name}</h3>
      <ul>
        {#each items as c (c.id)}
          {@const active = c.id === core.chatId}
          <li class:active>
            {#if renaming === c.id}
              <form class="rename" onsubmit={(e) => { e.preventDefault(); saveRename(c.id); }}>
                <input id="rename-{c.id}" bind:value={draft} maxlength="80" aria-label="Chat title" onblur={() => saveRename(c.id)} />
              </form>
            {:else if confirming === c.id}
              <div class="confirm" role="alertdialog" aria-label="Delete this chat?">
                <span>Delete “{c.title}”? This cannot be undone.</span>
                <span class="row">
                  <button class="ghost" onclick={() => (confirming = null)}>Keep</button>
                  <button class="danger" onclick={() => remove(c.id)}>Delete</button>
                </span>
              </div>
            {:else}
              <button class="row-main" onclick={() => open(c.id)} disabled={core.busy && !active} aria-current={active ? "true" : undefined}>
                <span class="title">{c.title}</span>
                <small>{active ? "Open now · " : ""}{c.messages} {c.messages === 1 ? "message" : "messages"} · {when(c.updated)}</small>
              </button>
              <button class="ic" aria-label="More for {c.title}" aria-expanded={menuFor === c.id} onclick={() => (menuFor = menuFor === c.id ? null : c.id)}><Icon name="more" size={13} /></button>
              {#if menuFor === c.id}
                <div class="menu" role="menu">
                  <button role="menuitem" onclick={() => open(c.id)} disabled={core.busy && !active}><Icon name="chat" size={12} /> Open</button>
                  <button role="menuitem" onclick={() => startRename(c)}><Icon name="tools" size={12} /> Rename</button>
                  <button role="menuitem" class="del" onclick={() => { menuFor = null; confirming = c.id; }} disabled={core.busy && active}><Icon name="trash" size={12} /> Delete</button>
                </div>
              {/if}
            {/if}
          </li>
        {/each}
      </ul>
    {/each}
  </div>
</div>

<style>
  .history { flex: 1; min-height: 0; display: flex; flex-direction: column; background: var(--paper); }
  .bar { display: flex; align-items: center; gap: 8px; padding: 10px 12px 6px; }
  .bar b { flex: 1; text-align: center; font-size: 13px; letter-spacing: 0.08em; text-transform: uppercase; color: var(--navy); }
  .back { padding: 4px 8px; font-size: 12px; display: inline-flex; gap: 4px; align-items: center; }
  .back :global(svg) { rotate: 90deg; }
  .new { padding: 4px 10px; font-size: 12px; display: inline-flex; gap: 5px; align-items: center; }
  .search { display: flex; align-items: center; gap: 6px; margin: 4px 12px 6px; padding: 0 8px; background: #fff; box-shadow: inset 0 0 0 2px var(--line); color: var(--muted); }
  .search:focus-within { box-shadow: inset 0 0 0 2px var(--navy); }
  .search input { flex: 1; border: 0; outline: 0; background: transparent; padding: 7px 0; font: inherit; font-size: 12.5px; color: var(--ink); }
  .err { margin: 0 12px 6px; font-size: 12px; color: var(--dest); }
  .list { flex: 1; min-height: 0; overflow-y: auto; padding: 0 12px 12px; }
  .empty { margin: 18px 4px; font-size: 12.5px; color: var(--muted); line-height: 1.5; }
  h3 { margin: 12px 2px 4px; font-size: 10.5px; letter-spacing: 0.1em; text-transform: uppercase; color: var(--muted); }
  ul { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 4px; }
  li { position: relative; display: flex; align-items: stretch; background: #fff; box-shadow: inset 0 0 0 2px var(--line); }
  li.active { box-shadow: inset 0 0 0 2px var(--navy), inset 4px 0 0 var(--gold); }
  .row-main { flex: 1; min-width: 0; display: flex; flex-direction: column; align-items: flex-start; gap: 2px; padding: 8px 6px 8px 12px; border: 0; background: transparent; text-align: left; color: var(--ink); box-shadow: none; }
  .row-main:hover:not(:disabled) { background: var(--gold-soft); box-shadow: none; }
  .row-main:active:not(:disabled) { transform: none; }
  .row-main:disabled { opacity: 0.55; }
  .title { width: 100%; font-size: 13px; font-weight: 700; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .row-main small { font-size: 11px; color: var(--muted); font-variant-numeric: tabular-nums; }
  .ic { width: 30px; flex: none; padding: 0; display: grid; place-items: center; border: 0; background: transparent; color: var(--muted); box-shadow: none; }
  .ic:hover, .ic[aria-expanded="true"] { background: var(--cream); color: var(--navy); box-shadow: none; }
  .ic:active:not(:disabled) { transform: none; }
  .menu {
    position: absolute; right: 4px; top: calc(100% - 4px); z-index: 4; min-width: 134px; display: flex; flex-direction: column;
    background: var(--surface-raised); border: 2px solid var(--navy); box-shadow: var(--shadow-pop); padding: 2px;
  }
  .menu button { display: flex; align-items: center; justify-content: flex-start; gap: 8px; padding: 7px 10px; border: 0; background: transparent; font-size: 12.5px; text-align: left; color: var(--ink); box-shadow: none; }
  .menu button:hover:not(:disabled) { background: var(--gold-soft); box-shadow: none; }
  .menu button:active:not(:disabled) { transform: none; }
  .menu button:disabled { opacity: 0.45; }
  .menu .del { color: var(--dest); }
  .rename { flex: 1; display: flex; padding: 4px; }
  .rename input { flex: 1; padding: 6px 8px; font: inherit; font-size: 13px; border: 0; outline: 0; box-shadow: inset 0 0 0 2px var(--navy); }
  .confirm { flex: 1; display: flex; flex-direction: column; gap: 6px; padding: 8px 10px; background: var(--dest-soft); font-size: 12px; color: var(--dest-ink); }
  .confirm .row { display: flex; gap: 6px; justify-content: flex-end; }
  .confirm button { padding: 4px 10px; font-size: 12px; }
</style>
