<script lang="ts">
  // SPA's own browser (ADR-0040): on/off, the window where the user signs in, the user's
  // sites, and clearing the browser's data. The switch and the sites save with the Save bar;
  // opening the window and clearing data happen right away.
  import { onMount } from "svelte";
  import { core } from "../../../core/client.svelte";
  import Icon from "../../../ui/Icon.svelte";
  import Switch from "../controls/Switch.svelte";
  import type { SettingsStore } from "../store.svelte";

  let { store }: { store: SettingsStore } = $props();
  const s = $derived(store.s);

  type Status = { running: boolean; channel: string | null; user_sites: string[] };
  let status = $state<Status | null>(null);
  let busy = $state<"" | "open" | "clear">("");
  let message = $state<{ text: string; bad: boolean } | null>(null);
  let confirmClear = $state(false);

  async function refresh(): Promise<void> {
    try {
      status = await core.request("browser.status");
    } catch {
      status = null;
    }
  }

  onMount(() => {
    refresh();
    return core.onEvent((m) => {
      if (m === "settings.changed") refresh();
    });
  });

  async function run(kind: "open" | "clear"): Promise<void> {
    busy = kind;
    message = null;
    try {
      await core.request(kind === "open" ? "browser.open_window" : "browser.clear_data");
      message = { text: kind === "open" ? "SPA's browser is open. Sign in there, then close it or leave it open." : "Sign-ins, cookies and history in SPA's browser are deleted.", bad: false };
      confirmClear = false;
    } catch (err) {
      message = { text: String((err as Error).message ?? err), bad: true };
    } finally {
      busy = "";
      refresh();
    }
  }

  // The same cleaning as the core: a host name, lower case, without "www.".
  function siteKey(text: string): string {
    const t = text.trim().toLowerCase();
    try {
      return new URL(t.includes("://") ? t : `https://${t}`).hostname.replace(/^www\./, "").replace(/\.$/, "");
    } catch {
      return "";
    }
  }
  let newSite = $state("");
  const newKey = $derived(siteKey(newSite));
  const newOk = $derived(/^[a-z0-9.-]+\.[a-z0-9-]{2,}$/.test(newKey) && !(s.user_sites ?? []).includes(newKey));
  function addSite(e: SubmitEvent): void {
    e.preventDefault();
    if (!newOk) return;
    s.user_sites = [...(s.user_sites ?? []), newKey];
    newSite = "";
  }
  // The window opens only once browser use is saved on: the core checks the saved setting.
  const savedOn = $derived(store.original ? JSON.parse(store.original).browser_use === true : false);
</script>

<section class="panel">
  <div class="field">
    <div class="lbl">
      <b>Let SPA use websites</b>
      <small>SPA opens pages in its own Edge window, reads them as text and clicks and types for you. Your everyday browser is not touched.</small>
    </div>
    <Switch on={s.browser_use === true} set={(v) => (s.browser_use = v)} label="Let SPA use websites" />
  </div>
  <div class="field">
    <div class="lbl">
      <b>SPA's browser</b>
      <small>Sign in here to the sites you want SPA to use. SPA never types passwords or card details: when a page needs them, it waits for you.</small>
    </div>
    <div class="side">
      <span class="chip" class:ok={status?.running}>{status?.running ? `open${status.channel ? ` · ${status.channel === "msedge" ? "Edge" : "Chrome"}` : ""}` : "closed"}</span>
      <button class="primary" onclick={() => run("open")} disabled={!savedOn || busy !== ""}>
        <Icon name="monitor" size={12} /> {busy === "open" ? "Opening…" : "Open SPA's browser"}
      </button>
    </div>
  </div>
  {#if !savedOn}<p class="note">Turn on the switch and save to open SPA's browser.</p>{/if}
  {#if message}<p class="note" class:err={message.bad}>{message.text}</p>{/if}
</section>

<section class="panel">
  <h2><Icon name="person" size={14} /> Your sites</h2>
  <p class="note top">
    Sites you use yourself in SPA's browser are added here on their own. SPA treats their pages as your own data: after
    reading text written by others, it asks before sending anything to them, in Auto mode too.
  </p>
  <ul class="tags">
    {#each s.user_sites ?? [] as site, i (site)}
      <li class="mine">{site}<button class="x" aria-label={`Remove ${site}`} title="Remove" onclick={() => s.user_sites.splice(i, 1)}><Icon name="close" size={10} /></button></li>
    {:else}
      <li class="none">None yet.</li>
    {/each}
  </ul>
  <form class="add" onsubmit={addSite}>
    <input bind:value={newSite} placeholder="mail.example.com" aria-label="Site to add" maxlength="253" />
    <button class="primary" disabled={!newOk}>Add site</button>
  </form>
</section>

<section class="panel">
  <h2><Icon name="trash" size={14} /> Clear browser data</h2>
  <p class="note top">Deletes the sign-ins, cookies and history in SPA's browser. You'll need to sign in again. Your sites list above stays.</p>
  <div class="row-end">
    {#if confirmClear}
      <button class="ghost" onclick={() => (confirmClear = false)} disabled={busy !== ""}>Keep</button>
      <button class="danger" onclick={() => run("clear")} disabled={busy !== ""}>{busy === "clear" ? "Clearing…" : "Delete sign-ins and history"}</button>
    {:else}
      <button class="ghost" onclick={() => (confirmClear = true)}>Clear browser data…</button>
    {/if}
  </div>
</section>

<p class="note">Every page SPA opens and every click is in the activity log.</p>

<style>
  .side { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; justify-content: flex-end; }
  .side button { display: inline-flex; gap: 6px; align-items: center; white-space: nowrap; }
  .chip { font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.05em; padding: 3px 8px; background: var(--cream); color: var(--muted); white-space: nowrap; }
  .chip.ok { background: #e3f1e5; color: var(--ok); }
  .note.err { color: var(--dest); }
  .tags { list-style: none; margin: 8px 0 4px; padding: 0; display: flex; flex-wrap: wrap; gap: 6px; }
  .tags li { font-size: 12px; padding: 3px 8px; background: var(--cream); color: var(--ink); white-space: nowrap; }
  .tags li.mine { display: inline-flex; align-items: center; gap: 4px; padding-right: 3px; }
  .tags li.none { background: none; color: var(--muted); padding-left: 0; }
  .x { display: inline-grid; place-items: center; width: 18px; height: 18px; padding: 0; border: 0; background: none; color: var(--muted); cursor: pointer; }
  .x:hover, .x:focus-visible { color: var(--dest); }
</style>
