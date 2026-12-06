<script lang="ts">
  // Default apps and sites (ADR-0044): for a kind of task, the app or website SPA uses when a
  // request fits it, so it does not ask which one. SPA can also save one in a chat when the user
  // agrees (shown there with Undo). Each row saves when its field loses focus.
  import { onMount } from "svelte";
  import { core } from "../../../core/client.svelte";
  import Icon from "../../../ui/Icon.svelte";
  import type { SettingsStore } from "../store.svelte";

  let _props: { store: SettingsStore } = $props();

  type Saved = { task: string; app: string; url: string; browser: string };
  type Row = { task: string; kind: "app" | "site"; app: string; url: string; browser: string; saved: Saved | null; status: string };

  let rows = $state<Row[]>([]);
  let browsers = $state<Record<string, string>>({});
  let newTask = $state("");
  let addError = $state("");

  const key = (t: string) => t.trim().toLowerCase();
  const row = (task: string, d: Saved | null): Row => ({
    task, kind: d?.url ? "site" : "app", app: d?.app ?? "", url: d?.url ?? "", browser: d?.browser ?? "", saved: d, status: "",
  });

  async function load(): Promise<void> {
    const r = await core.request<{ defaults: Saved[]; starter: string[]; browsers: Record<string, string> }>("defaults.list");
    browsers = r.browsers;
    const byKey = new Map(r.defaults.map((d) => [key(d.task), d]));
    const typing = new Map(rows.filter((x) => !x.saved && (x.app || x.url)).map((x) => [key(x.task), x]));
    const list = r.starter.map((t) => typing.get(key(t)) ?? row(byKey.get(key(t))?.task ?? t, byKey.get(key(t)) ?? null));
    for (const d of r.defaults) if (!r.starter.some((t) => key(t) === key(d.task))) list.push(row(d.task, d));
    for (const x of rows) if (!list.some((y) => key(y.task) === key(x.task))) list.push(x); // added, not saved yet
    rows = list;
  }

  $effect(() => { if (core.connected) void load(); });
  onMount(() => core.onEvent((m, p) => {
    if (m === "memory.changed" && ["default", "undone", "cleared"].includes(p.action)) void load();
  }));

  const same = (r: Row) => !!r.saved && r.saved.app === (r.kind === "app" ? r.app.trim() : "")
    && r.saved.url === (r.kind === "site" ? r.url.trim() : "") && r.saved.browser === (r.kind === "site" ? r.browser : "");

  async function save(r: Row): Promise<void> {
    const value = r.kind === "app" ? r.app.trim() : r.url.trim();
    if (same(r) || (!value && !r.saved)) return;
    try {
      if (!value) {
        await core.request("defaults.delete", { task: r.task });
        r.saved = null;
      } else {
        r.saved = await core.request<Saved>("defaults.set", r.kind === "app"
          ? { task: r.task, app: value } : { task: r.task, url: value, browser: r.browser });
      }
      r.status = "saved";
      setTimeout(() => { if (r.status === "saved") r.status = ""; }, 1800);
    } catch (e) {
      r.status = String((e as Error).message);
    }
  }

  function setKind(r: Row, kind: "app" | "site"): void {
    if (r.kind === kind) return;
    r.kind = kind;
    r.status = "";
    if ((kind === "app" ? r.app : r.url).trim()) void save(r);
  }

  async function remove(r: Row): Promise<void> {
    if (r.saved) await core.request("defaults.delete", { task: r.task }).catch(() => {});
    rows = rows.filter((x) => x !== r);
    void load();
  }

  function add(): void {
    const t = newTask.trim().replace(/\s+/g, " ");
    addError = !t ? "" : t.length > 40 ? "At most 40 characters." : rows.some((x) => key(x.task) === key(t)) ? "That task is already in the list." : "";
    if (!t || addError) return;
    rows.push(row(t, null));
    newTask = "";
  }
</script>

<p class="note top">When a request fits one of these, SPA uses it instead of asking which app. When you pick an app or site in a chat, SPA can offer to keep it here; that shows in the chat with Undo.</p>

<section class="panel" aria-labelledby="defaults-title">
  <h2 id="defaults-title"><Icon name="play" size={14} /> Default apps</h2>
  <ul class="dlist">
    {#each rows as r (r.task)}
      <li class="drow" class:set={!!r.saved}>
        <span class="task">{r.task}{#if r.status === "saved"}<span class="ok"><Icon name="check" size={10} /> Saved</span>{/if}</span>
        <div class="seg small" role="radiogroup" aria-label="{r.task}: app or website">
          <button role="radio" aria-checked={r.kind === "app"} class:on={r.kind === "app"} onclick={() => setKind(r, "app")}>App</button>
          <button role="radio" aria-checked={r.kind === "site"} class:on={r.kind === "site"} onclick={() => setKind(r, "site")}>Website</button>
        </div>
        {#if r.kind === "app"}
          <input class="value" bind:value={r.app} maxlength={80} placeholder="An app's name, as in the Start menu"
            aria-label="{r.task} app" onblur={() => save(r)} onkeydown={(e) => { if (e.key === "Enter") (e.currentTarget as HTMLInputElement).blur(); }} />
        {:else}
          <input class="value" bind:value={r.url} maxlength={200} placeholder="https://…" spellcheck="false"
            aria-label="{r.task} website" onblur={() => save(r)} onkeydown={(e) => { if (e.key === "Enter") (e.currentTarget as HTMLInputElement).blur(); }} />
          <select bind:value={r.browser} aria-label="{r.task} browser" onchange={() => save(r)}>
            <option value="">Default browser</option>
            {#each Object.entries(browsers) as [id, name] (id)}<option value={id}>{name}</option>{/each}
          </select>
        {/if}
        <button class="ghost icon" title="Remove {r.task}" aria-label="Remove {r.task}" onclick={() => remove(r)}><Icon name="trash" size={12} /></button>
        {#if r.status && r.status !== "saved"}<small class="err">{r.status}</small>{/if}
      </li>
    {/each}
  </ul>
  <form class="inline add" onsubmit={(e) => { e.preventDefault(); add(); }}>
    <input bind:value={newTask} maxlength={40} placeholder="Another task, such as Podcasts" aria-label="New task name" />
    <button class="ghost" disabled={!newTask.trim()}><Icon name="plus" size={11} /> Add task</button>
  </form>
  {#if addError}<p class="note err">{addError}</p>{/if}
</section>

<p class="note">Leave a row empty and SPA asks which app each time. Forget everything under Memory &amp; chats clears these too.</p>

<style>
  .dlist { list-style: none; margin: 0; padding: 0; display: grid; gap: 6px; }
  /* The same columns on every row: task, app or website, the value, the browser, remove. */
  .drow {
    display: grid; grid-template-columns: 120px 148px minmax(0, 1fr) 140px 32px; align-items: center; gap: 8px;
    padding: 7px 10px; background: var(--paper); border: 2px solid var(--cream);
  }
  .drow.set { border-color: var(--line); background: #fff; }
  .drow:not(:has(select)) .value { grid-column: 3 / 5; }
  .drow .icon { grid-column: 5; }
  .drow .seg { justify-self: start; }
  .task { font-weight: 700; font-size: 13px; color: var(--navy); display: flex; align-items: baseline; gap: 6px; overflow-wrap: anywhere; }
  .ok { display: inline-flex; align-items: center; gap: 3px; font-size: 11px; font-weight: 700; color: var(--ok); }
  .value { min-width: 0; }
  .icon { width: 32px; padding: 0; display: grid; place-items: center; }
  .err { grid-column: 1 / -1; color: var(--dest); font-size: 12px; margin: 0; }
  .add { margin-top: 10px; }
  .add input { max-width: 260px; }
  @container (max-width: 600px) {
    .drow { grid-template-columns: minmax(0, 1fr) auto 32px; }
    .task { grid-column: 1; }
    .drow .seg { grid-column: 2; }
    .drow .icon { grid-column: 3; grid-row: 1; }
    .drow .value, .drow:not(:has(select)) .value { grid-column: 1 / -1; }
    .drow select { grid-column: 1 / -1; }
  }
</style>
