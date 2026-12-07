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

  type Status = {
    running: boolean; channel: string | null; name: string | null; signing_in: boolean;
    installed: { id: string; name: string }[]; user_sites: string[];
  };
  let status = $state<Status | null>(null);
  let busy = $state<"" | "open" | "clear" | "signin">("");
  let signInAt = $state("");
  // Refreshed while the sign-in window is open, so the page notices when the user closes it.
  let poll: ReturnType<typeof setInterval> | undefined;
  $effect(() => {
    clearInterval(poll);
    if (status?.signing_in) poll = setInterval(refresh, 2000);
    return () => clearInterval(poll);
  });

  async function signIn(e: SubmitEvent): Promise<void> {
    e.preventDefault();
    busy = "signin";
    message = null;
    try {
      const at = signInAt.trim();
      status = await core.request("browser.sign_in", { url: at && !at.includes("://") ? `https://${at}` : at });
      message = { text: `${status?.name ?? "The browser"} is open as a normal window. Sign in there, then close it: SPA uses those sign-ins after that.`, bad: false };
    } catch (err) {
      message = { text: String((err as Error).message ?? err), bad: true };
    } finally {
      busy = "";
    }
  }
  let message = $state<{ text: string; bad: boolean } | null>(null);
  let confirmClear = $state(false);

  // Sites signed in on SPA's profile (ADR-0050): only the site and how many cookies, never a value.
  type Sites = { browser: string; sites: { site: string; cookies: number }[] };
  let sites = $state<Sites | null>(null);
  let sitesError = $state("");
  let signingOut = $state("");
  async function loadSites(): Promise<void> {
    try {
      sites = await core.request("browser.sites");
      sitesError = "";
    } catch (err) {
      sitesError = String((err as Error).message ?? err);
    }
  }
  async function signOut(site: string): Promise<void> {
    signingOut = site;
    try {
      sites = await core.request("browser.sign_out", { site });
      sitesError = "";
    } catch (err) {
      sitesError = String((err as Error).message ?? err);
    } finally {
      signingOut = "";
    }
  }
  // When the sign-in window closes, the list shows the new sign-in.
  let wasSigningIn = false;
  $effect(() => {
    const now = status?.signing_in === true;
    if (wasSigningIn && !now) loadSites();
    wasSigningIn = now;
  });

  async function refresh(): Promise<void> {
    try {
      status = await core.request("browser.status");
    } catch {
      status = null;
    }
  }

  onMount(() => {
    refresh();
    loadSites();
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
      if (kind === "clear") loadSites();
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
      <small>SPA opens pages in its own window of the browser you pick, reads them as text and clicks and types for you. It uses its own profile there, so your everyday browsing is not touched.</small>
    </div>
    <Switch on={s.browser_use === true} set={(v) => (s.browser_use = v)} label="Let SPA use websites" />
  </div>
  <div class="field">
    <div class="lbl">
      <label for="browser-pick"><b>Browser</b></label>
      <small>Only browsers on this computer are listed. Each one gets SPA's own profile, so you sign in once per browser.</small>
    </div>
    <select id="browser-pick" value={s.browser ?? "auto"} onchange={(e) => (s.browser = e.currentTarget.value)}>
      <option value="auto">Automatic (Edge, else Chrome)</option>
      {#each status?.installed ?? [] as b (b.id)}<option value={b.id}>{b.name}</option>{/each}
      {#if s.browser && s.browser !== "auto" && status && !status.installed.some((b) => b.id === s.browser)}
        <option value={s.browser} disabled>{s.browser} (not installed)</option>
      {/if}
    </select>
  </div>
  <div class="field">
    <div class="lbl">
      <b>SPA's browser window</b>
      <small>Watch what SPA does, or use a site yourself. SPA never types passwords or card details: when a page needs them, it waits for you.</small>
    </div>
    <div class="side">
      <span class="chip" class:ok={status?.running || status?.signing_in}>{status?.signing_in ? "open to sign in" : status?.running ? `open${status.name ? ` · ${status.name}` : ""}` : "closed"}</span>
      <button class="ghost" onclick={() => run("open")} disabled={!savedOn || busy !== "" || status?.signing_in}>
        <Icon name="monitor" size={12} /> {busy === "open" ? "Opening…" : "Open"}
      </button>
    </div>
  </div>
  {#if !savedOn}<p class="note">Turn on the switch and save to use SPA's browser.</p>{/if}
</section>

<section class="panel">
  <h2><Icon name="shield" size={14} /> Sign in to a site</h2>
  <p class="note top">
    Some sites, Google among them, refuse to sign in while software controls the browser. This opens your chosen
    browser as a normal window on SPA's profile. Sign in there and close it; SPA then uses those sign-ins. A site may
    still refuse automated use later. For Gmail, an MCP connection is the dependable way.
  </p>
  <form class="add" onsubmit={signIn}>
    <input bind:value={signInAt} placeholder="accounts.google.com (optional)" aria-label="Site to sign in to" maxlength="2048" disabled={!savedOn} />
    <button class="primary" disabled={!savedOn || busy !== "" || status?.signing_in}>
      {busy === "signin" ? "Opening…" : status?.signing_in ? "Window open" : "Open to sign in"}
    </button>
  </form>
  {#if message}<p class="note" class:err={message.bad}>{message.text}</p>{/if}
</section>

<section class="panel">
  <h2><Icon name="globe" size={14} /> Signed in on SPA's browser</h2>
  <p class="note top">
    Sites that keep a sign-in or cookies in SPA's own profile{sites?.browser ? ` in ${sites.browser}` : ""}, separate from
    your everyday browser. SPA never reads what they hold. Sign out of one here.
  </p>
  <ul class="signed">
    {#each sites?.sites ?? [] as item (item.site)}
      <li>
        <span class="site">{item.site}</span>
        <small>{item.cookies} {item.cookies === 1 ? "cookie" : "cookies"}</small>
        <span class="grow"></span>
        <button class="ghost" disabled={signingOut !== "" || status?.signing_in} onclick={() => signOut(item.site)}>
          {signingOut === item.site ? "Signing out…" : "Sign out"}
        </button>
      </li>
    {:else}
      <li class="none">{sites ? "No sites yet." : sitesError ? "" : "Looking…"}</li>
    {/each}
  </ul>
  {#if sitesError}<p class="note err">{sitesError}</p>{/if}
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
  .signed { list-style: none; margin: 8px 0 4px; padding: 0; display: flex; flex-direction: column; gap: 4px; max-height: 240px; overflow-y: auto; }
  .signed li { display: flex; align-items: center; gap: 8px; padding: 4px 4px 4px 8px; background: var(--cream); font-size: 12.5px; }
  .signed li.none { background: none; color: var(--muted); padding-left: 0; }
  .signed .site { color: var(--ink); font-weight: 600; overflow-wrap: anywhere; }
  .signed small { color: var(--muted); white-space: nowrap; }
  .signed .grow { flex: 1; }
  .signed button { padding: 3px 8px; font-size: 11.5px; white-space: nowrap; }
</style>
